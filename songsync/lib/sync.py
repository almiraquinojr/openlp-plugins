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

When a song was edited both locally and on the server since the last sync, it is a conflict: the sync leaves
it alone, and the user later chooses a version with :meth:`SyncEngine.resolve`. Deleted songs are not synced.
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


class Change(object):
    """What happened to a song in a sync: the ``kind`` of a :class:`LogEntry`."""
    RECEIVED_NEW = 'received_new'
    RECEIVED_UPDATE = 'received_update'
    SENT_NEW = 'sent_new'
    SENT_UPDATE = 'sent_update'
    CONFLICT = 'conflict'
    RETRY = 'retry'
    FAILED = 'failed'

    RECEIVED = (RECEIVED_NEW, RECEIVED_UPDATE)
    SENT = (SENT_NEW, SENT_UPDATE)


class Choice(object):
    """How to resolve a :class:`Conflict`."""
    KEEP_MINE = 'mine'
    KEEP_THEIRS = 'theirs'
    KEEP_BOTH = 'both'


@dataclass
class LogEntry:
    """One line of the sync log."""
    kind: str
    title: str
    computer: str = ''
    edited: datetime = None


@dataclass
class Conflict:
    """A song edited on this computer and on another one since the last sync."""
    uuid: str
    title: str
    local_xml: str
    local_modified: datetime
    remote: dict

    @property
    def remote_computer(self):
        return self.remote.get('pushed_by') or ''

    @property
    def remote_modified(self):
        return parse_timestamp(self.remote.get('last_modified'))


@dataclass
class SyncReport:
    """What a sync did."""
    entries: list = field(default_factory=list)
    conflicts: list = field(default_factory=list)
    cursor: int = 0

    def count(self, *kinds):
        return sum(1 for entry in self.entries if entry.kind in kinds)

    @property
    def library_changed(self):
        return bool(self.count(*Change.RECEIVED))


def parse_timestamp(value):
    """Parse an ISO 8601 timestamp from the server, or return None."""
    if not value:
        return None
    try:
        return datetime.fromisoformat(value).replace(tzinfo=None)
    except ValueError:
        return None


def copy_title(title, instance, other_title=''):
    """
    The title for this computer's copy of a song when keeping both versions of a conflict: the title followed by
    this computer's name in brackets, unless it already ends that way. "(copy)" is added when that still matches
    the other version's title, so the two songs can be told apart.

    :param str title: This computer's title for the song.
    :param str instance: This computer's name ('' for none).
    :param str other_title: The other version's title.
    """
    title = title.strip()
    suffix = f'({instance.strip() or "copy"})'
    if not title.casefold().endswith(suffix.casefold()):
        title = f'{title} {suffix}'.strip()
    if title.casefold() == other_title.strip().casefold():
        title = f'{title} (copy)'
    return title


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
    def __init__(self, server_url, api_token, version, instance=''):
        self.server_url = server_url.strip().rstrip('/')
        self.api_token = api_token.strip()
        self.version = version
        self.instance = instance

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
        body = {'client': CLIENT_NAME, 'version': self.version, 'protocol': PROTOCOL_VERSION,
                'instance': self.instance, 'songs': songs}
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
        if report.conflicts:
            # Stop short of the first unresolved conflict, so the next sync fetches it again if the user decides
            # later. Changes after it are fetched again too, and skipped as already applied.
            report.cursor = min(conflict.remote['revision'] for conflict in report.conflicts) - 1
        skip = {conflict.uuid for conflict in report.conflicts}
        self._push([(song, links[song.id]) for song in self.songs_manager.get_all_objects(Song)
                    if links[song.id].uuid not in skip and self._needs_push(song, links[song.id])], report)
        return report

    def resolve(self, conflict, choice):
        """
        Apply the user's choice for a conflict, on this computer and on the server.

        :param conflict: A :class:`Conflict` from :attr:`SyncReport.conflicts`.
        :param choice: One of :class:`Choice`.
        :return: A :class:`SyncReport` of what was received and sent.
        :raises SyncError: When the song is gone, cannot be imported, or changed on the server again.
        """
        report = SyncReport()
        link = self.link_manager.get_object_filtered(SongLink, SongLink.uuid == conflict.uuid)
        song = self.songs_manager.get_object(Song, link.song_id) if link and link.song_id else None
        if song is None:
            raise SyncError(f'"{conflict.title}" is no longer in the song library.')
        remote = conflict.remote
        if choice == Choice.KEEP_MINE:
            # Sending against the server's current revision replaces its version with ours.
            link.server_revision = remote['revision']
            self.link_manager.save_object(link)
            self._push([(song, link)], report)
        elif choice in (Choice.KEEP_THEIRS, Choice.KEEP_BOTH):
            if choice == Choice.KEEP_BOTH:
                self._keep_copy(conflict, report)
            title = song.title
            if self._import(remote['openlyrics'], song) is None:
                raise SyncError(f'Could not import the server\'s version of "{title}".')
            link.server_revision = remote['revision']
            link.local_modified = song.last_modified
            self.link_manager.save_object(link)
            report.entries.append(LogEntry(Change.RECEIVED_UPDATE, remote.get('title') or title,
                                           conflict.remote_computer, conflict.remote_modified))
        else:
            raise ValueError(f'Unknown choice: {choice}')
        if report.count(Change.RETRY):
            raise SyncError(f'"{conflict.title}" changed on the server again. Sync again to compare the new version.')
        return report

    def _keep_copy(self, conflict, report):
        """Save this computer's version of a conflicting song as a new song, named after this computer, and send it."""
        copy = self._import(conflict.local_xml)
        if copy is None:
            raise SyncError(f'Could not keep a copy of "{conflict.title}".')
        copy.title = copy_title(conflict.title, self.client.instance, conflict.remote.get('title', ''))
        self.songs_manager.save_object(copy)
        link = SongLink(song_id=copy.id, song_created=copy.create_date, uuid=str(uuid.uuid4()))
        self.link_manager.save_object(link)
        self._push([(copy, link)], report)

    @staticmethod
    def _needs_push(song, link):
        """A song needs sending when the server has never had it or it was edited since it was last sent."""
        return link.server_revision is None or song.last_modified != link.local_modified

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
        computer = remote.get('pushed_by') or ''
        edited = parse_timestamp(remote.get('last_modified'))
        link = by_uuid.get(remote['uuid'])
        if link is None:
            song = self._import(remote['openlyrics'])
            if song is None:
                report.entries.append(LogEntry(Change.FAILED, title, computer, edited))
                return
            link = SongLink(song_id=song.id, song_created=song.create_date, uuid=remote['uuid'],
                            server_revision=remote['revision'], local_modified=song.last_modified)
            self.link_manager.save_object(link)
            links[song.id] = link
            by_uuid[link.uuid] = link
            report.entries.append(LogEntry(Change.RECEIVED_NEW, title, computer, edited))
            return
        if link.server_revision == remote['revision'] or link.song_id is None:
            # Already in step (usually our own earlier push coming back), or deleted on this install.
            return
        song = self.songs_manager.get_object(Song, link.song_id)
        if link.server_revision is not None and song.last_modified != link.local_modified:
            # Edited here and on another computer: the user decides.
            report.conflicts.append(Conflict(link.uuid, song.title, self.openlyrics.song_to_xml(song),
                                             song.last_modified, remote))
            report.entries.append(LogEntry(Change.CONFLICT, song.title, computer, edited))
            return
        song = self._import(remote['openlyrics'], song)
        if song is None:
            report.entries.append(LogEntry(Change.FAILED, title, computer, edited))
            return
        report.entries.append(LogEntry(Change.RECEIVED_UPDATE, title, computer, edited))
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

    def _push(self, pairs, report):
        """Send ``(song, link)`` pairs to the server and log the outcome of each."""
        if not pairs:
            return
        by_uuid = {link.uuid: (song, link) for song, link in pairs}
        reply = self.client.push([song_to_payload(song, self.openlyrics, link) for song, link in pairs])
        for result in reply.get('results', []):
            song, link = by_uuid.get(result.get('uuid'), (None, None))
            if link is None:
                continue
            status = result.get('status')
            if status == 'conflict':
                # The server changed since we pulled; the next sync fetches that version and finds the conflict.
                report.entries.append(LogEntry(Change.RETRY, song.title, self.client.instance, song.last_modified))
                continue
            link.server_revision = result['revision']
            link.local_modified = song.last_modified
            self.link_manager.save_object(link)
            if status in ('created', 'updated'):
                kind = Change.SENT_NEW if status == 'created' else Change.SENT_UPDATE
                report.entries.append(LogEntry(kind, song.title, self.client.instance, song.last_modified))
