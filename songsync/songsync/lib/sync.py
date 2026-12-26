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
first pulls the server's changes since the last sync, then pushes local songs that are new or edited. In between,
the user can review the local changes and hold back or discard some of them.

When a song was edited both locally and on the server since the last sync, it is a conflict: the sync leaves
it alone, and the user later chooses a version with :meth:`SyncEngine.resolve`.

A song deleted here is deleted on the server too, when the server supports it (``deletions`` in ``/health``'s
``features``); the server keeps its last version, so :meth:`SyncEngine.restore` can bring it back everywhere.
"""
import ipaddress
import json
import logging
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from urllib.parse import urlsplit

import requests

from openlp.core.common.registry import Registry
from openlp.plugins.songs.lib import delete_song
from openlp.plugins.songs.lib.db import Song
from openlp.plugins.songs.lib.openlyricsxml import OpenLyrics

from .db import SongLink

log = logging.getLogger(__name__)

CLIENT_NAME = 'openlp-songsync'
PROTOCOL_VERSION = 1
SYNC_ENDPOINT = '/api/songs/sync'
CHANGES_ENDPOINT = '/api/songs/changes'
HEALTH_ENDPOINT = '/health'
SONGS_ENDPOINT = '/api/songs'
DELETIONS = 'deletions'
REQUEST_TIMEOUT = 30
# For the checks when OpenLP starts and closes, which must not keep OpenLP waiting when the server is out of reach.
CHECK_TIMEOUT = 5
# What SyncClient.check_status() finds.
SERVER_ONLINE = 'online'
SERVER_TOKEN_REJECTED = 'token rejected'
# A push is sent in batches no larger than these, well under the server's 10 MB limit on a request.
PUSH_MAX_SONGS = 200
PUSH_MAX_BYTES = 4 * 1024 * 1024
# Host names that only resolve on a local network.
LOCAL_SUFFIXES = ('.local', '.lan', '.home', '.internal', '.home.arpa')


def is_unencrypted_internet_url(url):
    """
    Whether ``url`` is plain ``http://`` to a host that is not this computer or on the local network, so the API
    token and the songs would cross the internet unencrypted.
    """
    parts = urlsplit(url.strip())
    if parts.scheme.lower() != 'http' or not parts.hostname:
        return False
    host = parts.hostname.lower()
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        # A name without dots (a computer on the network) or with a local suffix is local.
        return host != 'localhost' and '.' in host and not host.endswith(LOCAL_SUFFIXES)
    # Private, loopback, link-local and shared (carrier-grade NAT, VPN) addresses are not global.
    return address.is_global


def server_error(response):
    """The ``error`` message of a server's JSON reply, or its HTTP status when it has none."""
    try:
        message = response.json().get('error')
    except (ValueError, AttributeError):
        message = None
    return message if isinstance(message, str) and message else f'HTTP {response.status_code}'


def push_batches(payloads, max_songs=PUSH_MAX_SONGS, max_bytes=PUSH_MAX_BYTES):
    """
    Split song payloads into batches of at most ``max_songs`` songs and about ``max_bytes`` of JSON. A song larger
    than ``max_bytes`` goes in a batch of its own.
    """
    batch, size = [], 0
    for payload in payloads:
        payload_size = len(json.dumps(payload).encode('utf-8'))
        if batch and (len(batch) >= max_songs or size + payload_size > max_bytes):
            yield batch
            batch, size = [], 0
        batch.append(payload)
        size += payload_size
    if batch:
        yield batch


class SyncError(Exception):
    """
    Raised when a sync cannot be completed. The message is safe to show to the user.
    """


class Change(object):
    """What happened to a song in a sync: the ``kind`` of a :class:`LogEntry`."""
    RECEIVED_NEW = 'received_new'
    RECEIVED_UPDATE = 'received_update'
    RECEIVED_DELETE = 'received_delete'
    RECEIVED_RESTORE = 'received_restore'
    SENT_NEW = 'sent_new'
    SENT_UPDATE = 'sent_update'
    SENT_DELETE = 'sent_delete'
    SENT_RESTORE = 'sent_restore'
    CONFLICT = 'conflict'
    RETRY = 'retry'
    FAILED = 'failed'
    HELD = 'held'
    DISCARDED = 'discarded'

    RECEIVED = (RECEIVED_NEW, RECEIVED_UPDATE, RECEIVED_DELETE, RECEIVED_RESTORE)
    SENT = (SENT_NEW, SENT_UPDATE, SENT_DELETE, SENT_RESTORE)


class Stage(object):
    """What a sync is busy with, for the ``progress(stage, done, total)`` callback of :meth:`SyncEngine.run`."""
    CONNECTING = 'connecting'
    RECEIVING = 'receiving'
    COMPARING = 'comparing'
    PREPARING = 'preparing'
    SENDING = 'sending'
    REFRESHING = 'refreshing'


def no_progress(stage, done=0, total=0):
    """The progress callback when nobody is watching."""


class Choice(object):
    """How to resolve a :class:`Conflict`."""
    KEEP_MINE = 'mine'
    KEEP_THEIRS = 'theirs'
    KEEP_BOTH = 'both'


class Decision(object):
    """What to do with a :class:`LocalChange`."""
    SEND = 'send'
    HOLD = 'hold'
    DISCARD = 'discard'


@dataclass
class LogEntry:
    """One line of the sync log."""
    kind: str
    title: str
    computer: str = ''
    edited: datetime = None


@dataclass
class Conflict:
    """
    A song changed on this computer and on another one since the last sync. Either change may be a deletion:
    ``local_deleted`` (then ``local_xml`` is None) or :attr:`remote_deleted`.
    """
    uuid: str
    title: str
    local_xml: str
    local_modified: datetime
    remote: dict
    local_deleted: bool = False

    @property
    def remote_deleted(self):
        return self.remote.get('deleted') is True

    @property
    def remote_computer(self):
        return self.remote.get('pushed_by') or ''

    @property
    def remote_modified(self):
        return parse_timestamp(self.remote.get('last_modified'))


@dataclass
class LocalChange:
    """
    A song added, edited or deleted on this computer since the last sync, for the user to review before it is sent.

    ``kind`` is the :class:`Change` that sending it makes. ``local_xml`` is None for a deleted song, and ``remote``,
    the server's song dict, is None when the server does not have the song.
    """
    uuid: str
    title: str
    kind: str
    local_xml: str = None
    local_modified: datetime = None
    remote: dict = None

    @property
    def can_discard(self):
        """Whether there is something to go back to: the server's version or, for a new song, not having it."""
        return self.kind == Change.SENT_NEW or self.remote is not None


@dataclass
class SyncReport:
    """
    What a sync did. ``cancelled`` means the user cancelled when reviewing the local changes: the server's changes
    were received, but nothing was sent or discarded.
    """
    entries: list = field(default_factory=list)
    conflicts: list = field(default_factory=list)
    cursor: int = 0
    cancelled: bool = False

    def count(self, *kinds):
        return sum(1 for entry in self.entries if entry.kind in kinds)

    @property
    def library_changed(self):
        return bool(self.count(*Change.RECEIVED, Change.DISCARDED))


@dataclass
class Pending:
    """
    What a sync would do, found without changing anything: see :meth:`SyncEngine.pending`.

    ``incoming`` counts the server's changes this computer does not have yet, ``outgoing`` the songs added, edited
    or deleted here since the last sync.
    """
    incoming: int = 0
    outgoing: int = 0

    def __bool__(self):
        return bool(self.incoming or self.outgoing)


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


def deletion_payload(link):
    """The dictionary pushed to the server to delete a song."""
    return {
        'uuid': link.uuid,
        'title': link.title or '',
        'deleted': True,
        'last_modified': datetime.now().replace(microsecond=0).isoformat(),
        'base_revision': link.server_revision,
    }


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
    def __init__(self, server_url, api_token, version, instance='', timeout=REQUEST_TIMEOUT):
        self.server_url = server_url.strip().rstrip('/')
        self.api_token = api_token.strip()
        self.version = version
        self.instance = instance
        self.timeout = timeout
        # Optional protocol features of the server, from server_info().
        self.features = set()
        # Makes the HTTP call. Replaced during a sync, to keep the UI alive while waiting for the server.
        self.run_call = lambda call: call()

    @property
    def supports_deletions(self):
        return DELETIONS in self.features

    def _request(self, method, endpoint, raw=False, **kwargs):
        if not self.server_url:
            raise SyncError('No server URL is set. Enter one in Settings > SongSync.')
        headers = {'User-Agent': f'{CLIENT_NAME}/{self.version}'}
        if self.api_token:
            headers['Authorization'] = f'Bearer {self.api_token}'
        try:
            response = self.run_call(lambda: requests.request(method, self.server_url + endpoint, headers=headers,
                                                              timeout=self.timeout, **kwargs))
            response.raise_for_status()
        except requests.exceptions.RequestException as error:
            log.exception('SongSync request failed')
            if getattr(error.response, 'status_code', None) == 429:
                # Too many requests, or too many with a wrong API token: the server says which, and for how long.
                raise SyncError(f'The server at {self.server_url} is refusing requests for now: '
                                f'{server_error(error.response)}') from error
            raise SyncError(f'Could not sync with {self.server_url}: {error}') from error
        if raw:
            return response.text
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
        features = reply.get('features')
        self.features = {feature for feature in features if isinstance(feature, str)} \
            if isinstance(features, list) else set()
        server_id, revision = reply.get('server_id'), reply.get('revision')
        server_id = server_id if isinstance(server_id, str) and server_id else None
        revision = revision if isinstance(revision, int) and not isinstance(revision, bool) else None
        return server_id, revision

    def check_status(self):
        """
        Find out whether the server is up and accepts this computer's API token, for the status in Settings.

        ``/health`` needs no token, so the token is tried on a request for changes the server has none of yet.

        :return: ``SERVER_ONLINE`` or ``SERVER_TOKEN_REJECTED``.
        :raises SyncError: When the server is out of reach or does not reply as a SongSync server.
        """
        _server_id, revision = self.server_info()
        try:
            self._request('GET', CHANGES_ENDPOINT, params={'since': revision or 0, 'limit': 1})
        except SyncError as error:
            response = getattr(error.__cause__, 'response', None)
            if response is not None and response.status_code in (401, 403):
                return SERVER_TOKEN_REJECTED
            raise
        return SERVER_ONLINE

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
            params = {'since': since}
            if self.supports_deletions:
                params['include_deleted'] = 1
            reply = self._request('GET', CHANGES_ENDPOINT, params=params)
            if not isinstance(reply.get('songs'), list) or not isinstance(reply.get('cursor'), int):
                raise SyncError(f'The server at {self.server_url} sent an invalid list of changes.')
            for song in reply['songs']:
                yield song, song['revision']
            more = bool(reply.get('more')) and reply['cursor'] > since
            since = reply['cursor']

    def list_songs(self):
        """Every song on the server, deleted ones included, without lyrics."""
        reply = self._request('GET', SONGS_ENDPOINT)
        if not isinstance(reply, list):
            raise SyncError(f'The server at {self.server_url} sent an invalid list of songs.')
        return reply

    def song_xml(self, song_uuid):
        """The OpenLyrics XML the server stores for a song, deleted or not."""
        return self._request('GET', f'{SONGS_ENDPOINT}/{song_uuid}', raw=True)


class SyncEngine(object):
    """
    Runs one two-way sync.
    """
    def __init__(self, songs_manager, link_manager, client):
        self.songs_manager = songs_manager
        self.link_manager = link_manager
        self.client = client
        self.openlyrics = OpenLyrics(songs_manager)

    def run(self, cursor, progress=no_progress, review=None):
        """
        Pull the server's changes after ``cursor``, then push local changes.

        :param int cursor: The cursor saved by the previous sync.
        :param progress: Called as ``progress(stage, done, total)``, see :class:`Stage`. ``total`` is 0 when unknown.
        :param review: Called before anything is sent, when there is something to send, with a list of
            :class:`LocalChange`. Returns a dict of song UUID to :class:`Decision` (a song left out is held back), or
            None to send nothing. Without it everything is sent.
        :return: A :class:`SyncReport`; save its ``cursor`` for the next sync.
        """
        report = SyncReport(cursor=cursor)
        links = self._link_all_songs()
        # Includes tombstones, so songs deleted here are recognised and not imported again.
        by_uuid = {link.uuid: link for link in self.link_manager.get_all_objects(SongLink)}
        progress(Stage.RECEIVING, 0, 0)
        # The server sends its changes in pages and does not say how many there are.
        for done, (remote, revision) in enumerate(self.client.changes(cursor), start=1):
            self._apply_remote(remote, links, by_uuid, report)
            report.cursor = revision
            progress(Stage.RECEIVING, done, 0)
        if report.conflicts:
            # Stop short of the first unresolved conflict, so the next sync fetches it again if the user decides
            # later. Changes after it are fetched again too, and skipped as already applied.
            report.cursor = min(conflict.remote['revision'] for conflict in report.conflicts) - 1
        skip = {conflict.uuid for conflict in report.conflicts}
        pairs = [(song, links[song.id]) for song in self.songs_manager.get_all_objects(Song)
                 if links[song.id].uuid not in skip and self._needs_push(song, links[song.id])]
        if self.client.supports_deletions:
            pairs += [(None, link) for link in self.link_manager.get_all_objects(SongLink)
                      if link.song_id is None and not link.deleted and link.server_revision is not None and
                      link.uuid not in skip]
        if review is not None and pairs:
            pairs = self._review(pairs, review, report, progress)
        self._push(pairs, report, progress)
        return report

    def _review(self, pairs, review, report, progress):
        """
        Let the user decide about each ``(song, link)`` pair that would be sent, and discard what they reject.

        :return: The pairs to send.
        """
        progress(Stage.COMPARING)
        changes = self._local_changes(pairs)
        decisions = review(changes)
        if decisions is None:
            report.cancelled = True
            return []
        to_send = []
        for (song, link), change in zip(pairs, changes):
            decision = decisions.get(link.uuid, Decision.HOLD)
            if decision == Decision.SEND:
                to_send.append((song, link))
            elif decision == Decision.DISCARD:
                self._discard(song, link, change, report)
            else:
                report.entries.append(LogEntry(Change.HELD, change.title, self.client.instance,
                                               change.local_modified))
        return to_send

    def _local_changes(self, pairs):
        """Describe ``(song, link)`` pairs that would be sent as :class:`LocalChange`, with the server's versions."""
        known = {link.uuid: link.server_revision for _song, link in pairs if link.server_revision is not None}
        remotes = {}
        if known:
            # The server's list of changes has the lyrics too, in far fewer requests than asking song by song.
            for remote, _revision in self.client.changes(min(known.values()) - 1):
                if remote['uuid'] in known and remote.get('deleted') is not True:
                    remotes[remote['uuid']] = remote
        changes = []
        for song, link in pairs:
            remote = remotes.get(link.uuid)
            if song is None:
                title = link.title or (remote or {}).get('title', '')
                changes.append(LocalChange(link.uuid, title, Change.SENT_DELETE, remote=remote))
            else:
                kind = Change.SENT_NEW if link.server_revision is None else Change.SENT_UPDATE
                changes.append(LocalChange(link.uuid, song.title, kind, self.openlyrics.song_to_xml(song),
                                           song.last_modified, remote))
        return changes

    def _discard(self, song, link, change, report):
        """Undo a change made here: go back to the server's version or, for a song it never had, delete it."""
        if not change.can_discard:
            raise ValueError('There is no version to go back to')
        entry = LogEntry(Change.DISCARDED, change.title, self.client.instance, change.local_modified)
        if change.kind == Change.SENT_NEW:
            self._delete_song(song)
            self.link_manager.delete_object(SongLink, link.id)
        else:
            # Updates the song in place or, when it was deleted here, creates it again.
            song = self._import(change.remote['openlyrics'], song)
            if song is None:
                entry.kind = Change.FAILED
            else:
                link.song_id, link.song_created, link.title = song.id, song.create_date, song.title
                link.server_revision = change.remote['revision']
                link.local_modified = song.last_modified
                self.link_manager.save_object(link)
        report.entries.append(entry)

    def pending(self, cursor, local=True):
        """
        Count what a sync from ``cursor`` would receive and, with ``local``, send. Changes nothing, here or on the
        server.

        Server changes this computer is already in step with, such as its own earlier pushes, are not counted.

        :param int cursor: The cursor saved by the previous sync.
        :param bool local: Also count the songs added, edited or deleted here.
        :return: A :class:`Pending`.
        """
        pending = Pending()
        links, gone = self._match_links({song.id: song for song in self.songs_manager.get_all_objects(Song)})
        by_uuid = {link.uuid: link for link in self.link_manager.get_all_objects(SongLink)}
        for remote, _revision in self.client.changes(cursor):
            if self._is_news(remote, by_uuid.get(remote['uuid']), gone):
                pending.incoming += 1
        if local:
            pending.outgoing = sum(1 for song in self.songs_manager.get_all_objects(Song)
                                   if song.id not in links or self._needs_push(song, links[song.id]))
            if self.client.supports_deletions:
                pending.outgoing += sum(1 for link in self.link_manager.get_all_objects(SongLink)
                                        if (link.song_id is None or link in gone) and not link.deleted and
                                        link.server_revision is not None)
        return pending

    def _is_news(self, remote, link, gone):
        """Whether pulling ``remote`` would change anything here. ``gone`` are links whose song was deleted here."""
        deleted = remote.get('deleted') is True
        if link is None:
            return not deleted
        if link.server_revision == remote['revision']:
            return False
        if link.song_id is None or link in gone:
            # A song deleted here: only a restore or an edit there (a conflict) is news.
            return self.client.supports_deletions and not deleted
        return True

    def resolve(self, conflict, choice):
        """
        Apply the user's choice for a conflict, on this computer and on the server.

        ``KEEP_MINE`` sends this computer's side (its version, or its deletion) over the server's; ``KEEP_THEIRS``
        takes the server's side (its version, or its deletion) here; ``KEEP_BOTH`` (only when neither side is a
        deletion) takes the server's version and keeps this computer's as a new song.

        :param conflict: A :class:`Conflict` from :attr:`SyncReport.conflicts`.
        :param choice: One of :class:`Choice`.
        :return: A :class:`SyncReport` of what was received and sent.
        :raises SyncError: When the song is gone, cannot be imported, or changed on the server again.
        """
        report = SyncReport()
        link = self.link_manager.get_object_filtered(SongLink, SongLink.uuid == conflict.uuid)
        song = self.songs_manager.get_object(Song, link.song_id) if link and link.song_id else None
        if link is None or (song is None and not conflict.local_deleted):
            raise SyncError(f'"{conflict.title}" is no longer in the song library.')
        remote = conflict.remote
        if choice == Choice.KEEP_BOTH and (conflict.local_deleted or conflict.remote_deleted):
            raise ValueError('A deleted song cannot be kept twice')
        if choice == Choice.KEEP_MINE:
            # Sending against the server's current revision replaces its side with ours.
            link.server_revision = remote['revision']
            self.link_manager.save_object(link)
            self._push([(song, link)], report)
        elif choice in (Choice.KEEP_THEIRS, Choice.KEEP_BOTH):
            if choice == Choice.KEEP_BOTH:
                self._keep_copy(conflict, report)
            if conflict.remote_deleted:
                self._delete_here(song, link, remote, report)
            elif conflict.local_deleted:
                self._restore_here(remote, link, report)
            else:
                title = song.title
                if self._import(remote['openlyrics'], song) is None:
                    raise SyncError(f'Could not import the server\'s version of "{title}".')
                link.server_revision = remote['revision']
                link.local_modified = song.last_modified
                link.title = song.title
                self.link_manager.save_object(link)
                report.entries.append(LogEntry(Change.RECEIVED_UPDATE, remote.get('title') or title,
                                               conflict.remote_computer, conflict.remote_modified))
        else:
            raise ValueError(f'Unknown choice: {choice}')
        if report.count(Change.RETRY):
            raise SyncError(f'"{conflict.title}" changed on the server again. Sync again to compare the new version.')
        return report

    def deleted_songs(self):
        """
        Songs deleted on the server that are not in this library, newest deletion first, for restoring.

        :return: A list of the server's song dicts (``uuid``, ``title``, ``pushed_by``, ``received_at``, ...).
        """
        if not self.client.supports_deletions:
            raise SyncError('This SongSync server does not keep deleted songs.')
        here = {link.uuid for link in self.link_manager.get_all_objects(SongLink) if link.song_id is not None}
        songs = [song for song in self.client.list_songs()
                 if isinstance(song, dict) and song.get('deleted') and song.get('uuid') not in here]
        return sorted(songs, key=lambda song: song.get('received_at') or '', reverse=True)

    def restore(self, remote):
        """
        Bring back a song deleted on the server: import its last version here and send it again, so every
        computer gets it back on its next sync.

        :param remote: One of :meth:`deleted_songs`.
        :return: A :class:`SyncReport`.
        :raises SyncError: When it cannot be imported, or the server's copy changed meanwhile.
        """
        report = SyncReport()
        link = self.link_manager.get_object_filtered(SongLink, SongLink.uuid == remote['uuid'])
        if link is None:
            link = SongLink(uuid=remote['uuid'], deleted=True)
        before = (link.song_id, link.song_created, link.title, link.deleted, link.server_revision,
                  link.local_modified)
        song = self._import(self.client.song_xml(remote['uuid']))
        if song is None:
            raise SyncError(f'Could not import "{remote.get("title", "")}" from the server.')
        link.song_id, link.song_created, link.title = song.id, song.create_date, song.title
        link.deleted = False
        link.server_revision = remote['revision']
        self.link_manager.save_object(link)
        self._push([(song, link)], report)
        if report.count(Change.RETRY):
            # Undo: the song stays deleted here, as it was.
            self.songs_manager.delete_object(Song, song.id)
            (link.song_id, link.song_created, link.title, link.deleted, link.server_revision,
             link.local_modified) = before
            self.link_manager.save_object(link)
            raise SyncError(f'"{song.title}" changed on the server meanwhile. Sync, then try again.')
        for entry in report.entries:
            if entry.kind in Change.SENT:
                entry.kind = Change.SENT_RESTORE
        return report

    def _delete_song(self, song):
        """Delete a song from the library."""
        if 'songs_manager' in Registry().service_list and Registry().get('songs_manager') is self.songs_manager:
            # As OpenLP's own Delete: also removes the song's audio files and tells the library.
            delete_song(song.id)
        else:
            self.songs_manager.delete_object(Song, song.id)

    def _delete_here(self, song, link, remote, report):
        """Delete a song here because it was deleted on the server."""
        title = song.title
        self._delete_song(song)
        link.song_id = None
        link.deleted = True
        link.server_revision = remote['revision']
        self.link_manager.save_object(link)
        report.entries.append(LogEntry(Change.RECEIVED_DELETE, title, remote.get('pushed_by') or '',
                                       parse_timestamp(remote.get('last_modified'))))

    def _restore_here(self, remote, link, report, kind=Change.RECEIVED_RESTORE):
        """Import the server's version of a song deleted here, as a new song linked to the same UUID."""
        song = self._import(remote['openlyrics'])
        if song is None:
            raise SyncError(f'Could not import the server\'s version of "{remote.get("title", "")}".')
        link.song_id, link.song_created, link.title = song.id, song.create_date, song.title
        link.deleted = False
        link.server_revision = remote['revision']
        link.local_modified = song.last_modified
        self.link_manager.save_object(link)
        report.entries.append(LogEntry(kind, song.title, remote.get('pushed_by') or '',
                                       parse_timestamp(remote.get('last_modified'))))

    def _keep_copy(self, conflict, report):
        """Save this computer's version of a conflicting song as a new song, named after this computer, and send it."""
        copy = self._import(conflict.local_xml)
        if copy is None:
            raise SyncError(f'Could not keep a copy of "{conflict.title}".')
        copy.title = copy_title(conflict.title, self.client.instance, conflict.remote.get('title', ''))
        self.songs_manager.save_object(copy)
        link = SongLink(song_id=copy.id, song_created=copy.create_date, uuid=str(uuid.uuid4()), title=copy.title)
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
        links, gone = self._match_links(songs)
        changed = [link for link in links.values() if link.title != songs[link.song_id].title]
        for link in changed:
            link.title = songs[link.song_id].title
        for link in gone:
            link.song_id = None
        changed += gone
        if changed:
            self.link_manager.save_objects(changed)
        new_links = [SongLink(song_id=song.id, song_created=song.create_date, uuid=str(uuid.uuid4()), title=song.title)
                     for song in songs.values() if song.id not in links]
        if new_links:
            self.link_manager.save_objects(new_links)
            links.update((link.song_id, link) for link in new_links)
        return links

    def _match_links(self, songs):
        """
        Pair the links with the local songs ``songs`` (a dict of song id to song), changing nothing.

        :return: ``(links, gone)``: a dict of song id to link for the songs that have one, and the links whose song
            was deleted here, or whose id now belongs to a different song, and which are not tombstones yet.
        """
        links = {}
        gone = []
        for link in self.link_manager.get_all_objects(SongLink):
            if link.song_id is None:
                continue
            song = songs.get(link.song_id)
            if song is not None and song.create_date == link.song_created:
                links[song.id] = link
            else:
                gone.append(link)
        return links, gone

    def _apply_remote(self, remote, links, by_uuid, report):
        title = remote.get('title', '')
        computer = remote.get('pushed_by') or ''
        edited = parse_timestamp(remote.get('last_modified'))
        deleted = remote.get('deleted') is True
        link = by_uuid.get(remote['uuid'])
        if link is None:
            if deleted:
                # Deleted before this computer ever had it.
                return
            song = self._import(remote['openlyrics'])
            if song is None:
                report.entries.append(LogEntry(Change.FAILED, title, computer, edited))
                return
            link = SongLink(song_id=song.id, song_created=song.create_date, uuid=remote['uuid'],
                            server_revision=remote['revision'], local_modified=song.last_modified, title=song.title)
            self.link_manager.save_object(link)
            links[song.id] = link
            by_uuid[link.uuid] = link
            report.entries.append(LogEntry(Change.RECEIVED_NEW, title, computer, edited))
            return
        if link.server_revision == remote['revision']:
            # Already in step (usually our own earlier push coming back).
            return
        if link.song_id is None:
            self._apply_to_deleted(remote, link, links, report)
            return
        song = self.songs_manager.get_object(Song, link.song_id)
        if link.server_revision is not None and song.last_modified != link.local_modified:
            # Changed here and on another computer: the user decides.
            report.conflicts.append(Conflict(link.uuid, song.title, self.openlyrics.song_to_xml(song),
                                             song.last_modified, remote))
            report.entries.append(LogEntry(Change.CONFLICT, song.title, computer, edited))
            return
        if deleted:
            self._delete_here(song, link, remote, report)
            del links[song.id]
            return
        song = self._import(remote['openlyrics'], song)
        if song is None:
            report.entries.append(LogEntry(Change.FAILED, title, computer, edited))
            return
        report.entries.append(LogEntry(Change.RECEIVED_UPDATE, title, computer, edited))
        link.server_revision = remote['revision']
        link.local_modified = song.last_modified
        link.title = song.title
        self.link_manager.save_object(link)

    def _apply_to_deleted(self, remote, link, links, report):
        """A server change to a song deleted on this computer."""
        if not self.client.supports_deletions:
            # The server cannot learn of the deletion: keep the song deleted here only, as before deletions synced.
            return
        if remote.get('deleted') is True:
            link.deleted = True
            link.server_revision = remote['revision']
            self.link_manager.save_object(link)
            return
        if not link.deleted and link.server_revision is not None:
            # Deleted here (not sent yet) and changed on another computer: the user decides.
            report.conflicts.append(Conflict(link.uuid, link.title or remote.get('title', ''), None, None, remote,
                                             local_deleted=True))
            report.entries.append(LogEntry(Change.CONFLICT, link.title or remote.get('title', ''),
                                           remote.get('pushed_by') or '',
                                           parse_timestamp(remote.get('last_modified'))))
            return
        # The server had our deletion, and another computer has since restored or changed the song.
        try:
            self._restore_here(remote, link, report)
        except SyncError:
            report.entries.append(LogEntry(Change.FAILED, remote.get('title', ''), remote.get('pushed_by') or '',
                                           parse_timestamp(remote.get('last_modified'))))
            return
        links[link.song_id] = link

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

    def _push(self, pairs, report, progress=no_progress):
        """
        Send ``(song, link)`` pairs to the server and log the outcome of each. A pair whose song is None sends the
        link's song as deleted.
        """
        if not pairs:
            return
        by_uuid = {link.uuid: (song, link) for song, link in pairs}
        payloads = []
        for song, link in pairs:
            payloads.append(deletion_payload(link) if song is None else song_to_payload(song, self.openlyrics, link))
            progress(Stage.PREPARING, len(payloads), len(pairs))
        # In batches, so a large library stays under the server's request size limit. Each batch's outcome is
        # saved before the next is sent, so a failed batch leaves the earlier ones recorded.
        done = 0
        progress(Stage.SENDING, done, len(pairs))
        for batch in push_batches(payloads):
            self._record_push(self.client.push(batch), by_uuid, report)
            done += len(batch)
            progress(Stage.SENDING, done, len(pairs))

    def _record_push(self, reply, by_uuid, report):
        """Save and log the server's result for each song of one pushed batch."""
        for result in reply.get('results', []):
            song, link = by_uuid.get(result.get('uuid'), (None, None))
            if link is None:
                continue
            if song is None and not link.title and isinstance(result.get('title'), str):
                # A song deleted before its title was recorded: the server knows it.
                link.title = result['title']
            title = link.title if song is None else song.title
            edited = datetime.now().replace(microsecond=0) if song is None else song.last_modified
            status = result.get('status')
            if status == 'conflict':
                # The server changed since we pulled; the next sync fetches that version and finds the conflict.
                report.entries.append(LogEntry(Change.RETRY, title, self.client.instance, edited))
                continue
            link.server_revision = result.get('revision')
            if song is None:
                link.deleted = True
            else:
                link.local_modified = song.last_modified
                link.title = song.title
            self.link_manager.save_object(link)
            if status in ('created', 'updated'):
                kind = Change.SENT_DELETE if song is None else \
                    Change.SENT_NEW if status == 'created' else Change.SENT_UPDATE
                report.entries.append(LogEntry(kind, title, self.client.instance, edited))
