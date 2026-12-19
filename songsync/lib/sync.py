# -*- coding: utf-8 -*-

##########################################################################
# OpenLP - Open Source Lyrics Projection                                 #
# ---------------------------------------------------------------------- #
# Copyright (c) 2008-2024 OpenLP Developers                              #
# ---------------------------------------------------------------------- #
# This program is free software: you can redistribute it and/or modify   #
# it under the terms of the GNU General Public License as published by   #
# the Free Software Foundation, either version 3 of the License, or      #
# (at your option) any later version.                                    #
#                                                                        #
# This program is distributed in the hope that it will be useful,        #
# but WITHOUT ANY WARRANTY; without even the implied warranty of         #
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the          #
# GNU General Public License for more details.                           #
#                                                                        #
# You should have received a copy of the GNU General Public License      #
# along with this program.  If not, see <https://www.gnu.org/licenses/>. #
##########################################################################
"""
Two-way sync between the OpenLP song library and a SongSync server (protocol v1).

Songs travel as OpenLyrics XML and are identified by a UUID stored in the plugin's own database. Each sync
first pulls the server's changes since the last sync, then pushes local songs that are new or edited.

When a song was edited both locally and on the server since the last sync, the version with the later
``last_modified`` wins. Deleted songs are not synced.
"""
import logging
import uuid
from dataclasses import dataclass, field
from datetime import datetime

import requests

from openlp.plugins.songs.lib.db import Song
from openlp.plugins.songs.lib.openlyricsxml import OpenLyrics

from .db import SongLink

log = logging.getLogger(__name__)

CLIENT_NAME = 'openlp-songsync'
PROTOCOL_VERSION = 1
SYNC_ENDPOINT = '/api/songs/sync'
CHANGES_ENDPOINT = '/api/songs/changes'
HEALTH_ENDPOINT = '/health'
REQUEST_TIMEOUT = 30


class SyncError(Exception):
    """
    Raised when a sync cannot be completed. The message is safe to show to the user.
    """


@dataclass
class SyncReport:
    """What a sync did."""
    pulled_new: int = 0
    pulled_updated: int = 0
    pushed_created: int = 0
    pushed_updated: int = 0
    kept_local: list = field(default_factory=list)
    took_server: list = field(default_factory=list)
    rejected: list = field(default_factory=list)
    failed: list = field(default_factory=list)
    cursor: int = 0

    @property
    def library_changed(self):
        return bool(self.pulled_new or self.pulled_updated or self.took_server)


def parse_timestamp(value):
    """Parse an ISO 8601 timestamp from the server, or return None."""
    if not value:
        return None
    try:
        return datetime.fromisoformat(value).replace(tzinfo=None)
    except ValueError:
        return None


def song_to_payload(song, openlyrics, link):
    """
    Convert one song into the dictionary pushed to the server.

    :param song: A :class:`~openlp.plugins.songs.lib.db.Song`.
    :param openlyrics: An :class:`~openlp.plugins.songs.lib.openlyricsxml.OpenLyrics` converter.
    :param link: The song's :class:`~.db.SongLink`.
    :return: A JSON-serialisable dict.
    """
    return {
        'uuid': link.uuid,
        'title': song.title,
        'last_modified': song.last_modified.isoformat() if song.last_modified else None,
        'openlyrics': openlyrics.song_to_xml(song),
        'base_revision': link.server_revision,
    }


class SyncClient(object):
    """
    Talks to a SongSync server over HTTP.
    """
    def __init__(self, server_url, api_token, version):
        self.server_url = server_url.strip().rstrip('/')
        self.api_token = api_token.strip()
        self.version = version

    def _request(self, method, endpoint, **kwargs):
        if not self.server_url:
            raise SyncError('No server URL is set. Enter one in Settings > SongSync.')
        headers = {'User-Agent': f'{CLIENT_NAME}/{self.version}'}
        if self.api_token:
            headers['Authorization'] = f'Bearer {self.api_token}'
        try:
            response = requests.request(method, self.server_url + endpoint, headers=headers,
                                        timeout=REQUEST_TIMEOUT, **kwargs)
            response.raise_for_status()
        except requests.exceptions.RequestException as error:
            log.exception('SongSync request failed')
            raise SyncError(f'Could not sync with {self.server_url}: {error}') from error
        try:
            return response.json()
        except ValueError as error:
            raise SyncError(f'The server at {self.server_url} did not reply with JSON.') from error

    def server_info(self):
        """
        Ask the server for its ID, which changes when its data is reset or replaced, and its latest revision.

        :return: ``(server_id, revision)``; either is None when the server does not report it.
        """
        reply = self._request('GET', HEALTH_ENDPOINT)
        if not isinstance(reply, dict):
            return None, None
        server_id, revision = reply.get('server_id'), reply.get('revision')
        server_id = server_id if isinstance(server_id, str) and server_id else None
        revision = revision if isinstance(revision, int) and not isinstance(revision, bool) else None
        return server_id, revision

    def push(self, songs):
        """
        Send songs to the server.

        :param list songs: Song payloads from :func:`song_to_payload`.
        :return: The server's reply, with a ``results`` entry per song.
        """
        body = {'client': CLIENT_NAME, 'version': self.version, 'protocol': PROTOCOL_VERSION, 'songs': songs}
        return self._request('POST', SYNC_ENDPOINT, json=body)

    def changes(self, since):
        """
        Yield every song the server changed after revision ``since``, oldest first, with the cursor after it.

        :param int since: The cursor from the previous sync (0 for everything).
        :return: An iterator of ``(song dict, cursor)``.
        """
        more = True
        while more:
            reply = self._request('GET', CHANGES_ENDPOINT, params={'since': since})
            if not isinstance(reply.get('songs'), list) or not isinstance(reply.get('cursor'), int):
                raise SyncError(f'The server at {self.server_url} sent an invalid list of changes.')
            for song in reply['songs']:
                yield song, song['revision']
            more = bool(reply.get('more')) and reply['cursor'] > since
            since = reply['cursor']


class SyncEngine(object):
    """
    Runs one two-way sync.
    """
    def __init__(self, songs_manager, link_manager, client):
        self.songs_manager = songs_manager
        self.link_manager = link_manager
        self.client = client
        self.openlyrics = OpenLyrics(songs_manager)

    def run(self, cursor):
        """
        Pull the server's changes after ``cursor``, then push local changes.

        :param int cursor: The cursor saved by the previous sync.
        :return: A :class:`SyncReport`; save its ``cursor`` for the next sync.
        """
        report = SyncReport(cursor=cursor)
        links = self._link_all_songs()
        # Includes tombstones, so songs deleted here are recognised and not imported again.
        by_uuid = {link.uuid: link for link in self.link_manager.get_all_objects(SongLink)}
        for remote, revision in self.client.changes(cursor):
            self._apply_remote(remote, links, by_uuid, report)
            report.cursor = revision
        self._push(links, report)
        return report

    def _link_all_songs(self):
        """
        Give every local song a link (and a UUID). Links whose song was deleted become tombstones.

        :return: A dict of song id to link, for songs that exist.
        """
        songs = {song.id: song for song in self.songs_manager.get_all_objects(Song)}
        links = {}
        changed = []
        for link in self.link_manager.get_all_objects(SongLink):
            if link.song_id is None:
                continue
            song = songs.get(link.song_id)
            if song is not None and song.create_date == link.song_created:
                links[song.id] = link
            else:
                # Deleted here, or its id now belongs to a different song.
                link.song_id = None
                changed.append(link)
        if changed:
            self.link_manager.save_objects(changed)
        new_links = [SongLink(song_id=song.id, song_created=song.create_date, uuid=str(uuid.uuid4()))
                     for song in songs.values() if song.id not in links]
        if new_links:
            self.link_manager.save_objects(new_links)
            links.update((link.song_id, link) for link in new_links)
        return links

    def _apply_remote(self, remote, links, by_uuid, report):
        title = remote.get('title', '')
        link = by_uuid.get(remote['uuid'])
        if link is None:
            song = self._import(remote['openlyrics'])
            if song is None:
                report.failed.append(title)
                return
            link = SongLink(song_id=song.id, song_created=song.create_date, uuid=remote['uuid'],
                            server_revision=remote['revision'], local_modified=song.last_modified)
            self.link_manager.save_object(link)
            links[song.id] = link
            by_uuid[link.uuid] = link
            report.pulled_new += 1
            return
        if link.server_revision == remote['revision'] or link.song_id is None:
            # Already in step (usually our own earlier push coming back), or deleted on this install.
            return
        song = self.songs_manager.get_object(Song, link.song_id)
        edited_locally = link.server_revision is not None and song.last_modified != link.local_modified
        if edited_locally:
            remote_time = parse_timestamp(remote.get('last_modified'))
            if remote_time is None or (song.last_modified and song.last_modified >= remote_time):
                # Keep the local edit; pushing it against this revision replaces the server's version.
                link.server_revision = remote['revision']
                self.link_manager.save_object(link)
                report.kept_local.append(song.title)
                return
        local_title = song.title
        song = self._import(remote['openlyrics'], song)
        if song is None:
            report.failed.append(title)
            return
        if edited_locally:
            report.took_server.append(local_title)
        else:
            report.pulled_updated += 1
        link.server_revision = remote['revision']
        link.local_modified = song.last_modified
        self.link_manager.save_object(link)

    def _import(self, xml, song=None):
        """Create a song from OpenLyrics XML, or replace ``song``'s content with it."""
        if song is not None:
            # xml_to_song only fills in what the XML has, adds to existing authors, songbook entries and topics,
            # and keeps an existing title (making the incoming one the alternate title). Clear them first.
            song.title = ''
            song.alternate_title = ''
            song.comments = ''
            song.copyright = ''
            song.ccli_number = ''
            song.authors_songs = []
            song.songbook_entries = []
            song.topics = []
        try:
            imported = self.openlyrics.xml_to_song(xml, update_song_id=song.id if song else None)
        except Exception:
            log.exception('SongSync could not import a song from the server')
            imported = None
        if imported is None:
            # Undo the clearing above so a later commit does not save a half-emptied song.
            self.songs_manager.session.rollback()
        return imported

    def _push(self, links, report):
        payloads, by_uuid = [], {}
        for song in self.songs_manager.get_all_objects(Song):
            link = links[song.id]
            if link.server_revision is not None and song.last_modified == link.local_modified:
                continue
            payloads.append(song_to_payload(song, self.openlyrics, link))
            by_uuid[link.uuid] = (song, link)
        if not payloads:
            return
        reply = self.client.push(payloads)
        for result in reply.get('results', []):
            song, link = by_uuid.get(result.get('uuid'), (None, None))
            if link is None:
                continue
            status = result.get('status')
            if status == 'conflict':
                # The server changed since we pulled; the next sync pulls that version and decides again.
                report.rejected.append(song.title)
                continue
            link.server_revision = result['revision']
            link.local_modified = song.last_modified
            self.link_manager.save_object(link)
            if status == 'created':
                report.pushed_created += 1
            elif status == 'updated':
                report.pushed_updated += 1
