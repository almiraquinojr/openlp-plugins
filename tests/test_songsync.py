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
Tests for the SongSync community plugin.
"""
from datetime import datetime
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
import requests

from openlp.core.common.registry import Registry
from openlp.core.db.manager import DBManager
from openlp.core.lib.plugin import PluginStatus
from openlp.plugins.songs.lib.db import Song, init_schema as init_songs_schema
from openlp.plugins.songs.lib.openlyricsxml import OpenLyrics

from songsync.lib.db import SongLink, init_schema as init_links_schema
from songsync.lib.sync import (CHANGES_ENDPOINT, HEALTH_ENDPOINT, SYNC_ENDPOINT, Change, Choice, SyncClient,
                               SyncEngine, SyncError, copy_title, song_to_payload)
from songsync.lib.settingstab import SongSyncTab
from songsync.songsyncplugin import SongSyncPlugin, instance_name

OPENLYRICS_PATH = Path(__file__).parent / 'resources' / 'openlyrics'


class FakeServer(object):
    """
    An in-memory server following the same rules as server/ (protocol v1).
    """
    def __init__(self, page_size=2):
        self.songs = {}
        self.revision = 0
        self.page_size = page_size

    def push(self, songs, instance=''):
        results = []
        for song in songs:
            stored = self.songs.get(song['uuid'])
            if stored is None:
                status = 'created'
            elif stored['openlyrics'] == song['openlyrics'] and stored['title'] == song['title']:
                status = 'unchanged'
            elif song.get('base_revision') == stored['revision']:
                status = 'updated'
            else:
                status = 'conflict'
            if status in ('created', 'updated'):
                self.revision += 1
                stored = dict(song, revision=self.revision, pushed_by=instance or None)
                stored.pop('base_revision', None)
                self.songs[song['uuid']] = stored
            results.append({'uuid': song['uuid'], 'status': status, 'revision': stored['revision']})
        return {'results': results, 'cursor': self.revision}

    def changes(self, since):
        while True:
            page = sorted((s for s in self.songs.values() if s['revision'] > since),
                          key=lambda s: s['revision'])[:self.page_size]
            if not page:
                return
            for song in page:
                yield dict(song), song['revision']
            since = page[-1]['revision']


class FakeClient(object):
    """What a :class:`SyncClient` does, talking to a :class:`FakeServer` under one computer's name."""
    def __init__(self, server, instance):
        self.server = server
        self.instance = instance

    def push(self, songs):
        return self.server.push(songs, self.instance)

    def changes(self, since):
        return self.server.changes(since)


class Instance(object):
    """One OpenLP install: its own songs database and SongSync link database."""
    def __init__(self, folder, name, server):
        folder.mkdir(parents=True, exist_ok=True)
        with patch('openlp.core.db.manager.init_url', return_value='sqlite://'):
            self.songs = DBManager('songs', None, session=init_songs_schema(f'sqlite:///{folder / name}-songs.sqlite'))
            self.links = DBManager('songsync', None,
                                   session=init_links_schema(f'sqlite:///{folder / name}-links.sqlite'))
        self.server = server
        self.name = name
        self.cursor = 0
        self.engine = SyncEngine(self.songs, self.links, FakeClient(server, name))

    def add_song(self, file_name):
        return OpenLyrics(self.songs).xml_to_song((OPENLYRICS_PATH / file_name).read_text(encoding='utf-8'))

    def edit(self, song, title, when):
        song.title = title
        song.last_modified = when
        self.songs.save_object(song)

    def titles(self):
        return sorted(song.title for song in self.songs.get_all_objects(Song))

    def sync(self):
        report = self.engine.run(self.cursor)
        self.cursor = report.cursor
        return report

    def song(self):
        """The only song in the library."""
        (song,) = self.songs.get_all_objects(Song)
        return song


@pytest.fixture
def server():
    return FakeServer()


@pytest.fixture
def instance_a(settings, temp_folder, server):
    return Instance(Path(temp_folder), 'a', server)


@pytest.fixture
def instance_b(settings, temp_folder, server):
    return Instance(Path(temp_folder), 'b', server)


# Plugin

def test_about_text():
    """The about text is a non-empty string"""
    assert SongSyncPlugin.about()


@patch('songsync.songsyncplugin.DBManager')
def test_plugin_init(MockedDBManager, settings, state):
    """The plugin opens its link database, registers its State service and starts inactive"""
    plugin = SongSyncPlugin()

    MockedDBManager.assert_called_once()
    assert MockedDBManager.call_args.args[0] == 'songsync'
    assert plugin.name == 'songsync'
    assert Registry().get('song_sync_plugin') is plugin
    assert plugin.status == PluginStatus.Inactive
    assert settings.value('songsync/cursor') == 0


@patch('songsync.songsyncplugin.DBManager')
def test_sync_songs_without_songs_plugin(MockedDBManager, settings, state):
    """Syncing needs the songs plugin's manager"""
    plugin = SongSyncPlugin()

    with pytest.warns(UserWarning), pytest.raises(SyncError):
        plugin.sync_songs()


def _sync(settings, server_url, cursor_server, server_id, known_id, server_revision=9, link=None):
    """Run plugin.sync_songs() against a mocked client and engine; return (engine mock, link)."""
    Registry().register('songs_manager', MagicMock())
    link = link or SongLink(song_id=1, uuid='u', server_revision=4, local_modified=datetime(2026, 1, 1))
    settings.setValue('songsync/server url', server_url)
    settings.setValue('songsync/cursor server', cursor_server)
    settings.setValue('songsync/server id', known_id)
    settings.setValue('songsync/cursor', 5)
    with patch('songsync.songsyncplugin.DBManager') as MockedDBManager, \
            patch('songsync.songsyncplugin.SyncClient') as MockedClient, \
            patch('songsync.songsyncplugin.SyncEngine') as MockedEngine:
        MockedDBManager.return_value.get_all_objects.return_value = [link]
        MockedClient.return_value.server_info.return_value = (server_id, server_revision)
        MockedEngine.return_value.run.return_value = MagicMock(cursor=9)
        SongSyncPlugin().sync_songs()
    return MockedEngine.return_value, link


def test_sync_songs_saves_cursor(settings, state):
    """A sync with the same server starts from the saved cursor and saves the new one with the server's id"""
    engine, link = _sync(settings, 'https://songs.example.org/', 'https://songs.example.org', 'id-1', 'id-1')

    engine.run.assert_called_once_with(5)
    assert link.server_revision == 4
    assert settings.value('songsync/cursor') == 9
    assert settings.value('songsync/server id') == 'id-1'
    assert settings.value('songsync/last sync') != ''


def test_sync_songs_new_server_starts_over(settings, state):
    """Pointing at a different server resets the cursor and every link's server state, but keeps UUIDs"""
    engine, link = _sync(settings, 'https://new.example.org', 'https://old.example.org', 'id-2', 'id-1')

    engine.run.assert_called_once_with(0)
    assert (link.uuid, link.server_revision, link.local_modified) == ('u', None, None)
    assert settings.value('songsync/cursor server') == 'https://new.example.org'
    assert settings.value('songsync/server id') == 'id-2'


def test_sync_songs_reset_server_starts_over(settings, state):
    """A server at the same URL with a new id (its data was reset or replaced) also starts over"""
    engine, link = _sync(settings, 'https://songs.example.org', 'https://songs.example.org', 'id-2', 'id-1')

    engine.run.assert_called_once_with(0)
    assert (link.uuid, link.server_revision, link.local_modified) == ('u', None, None)
    assert settings.value('songsync/server id') == 'id-2'


def test_sync_songs_adopts_first_server_id(settings, state):
    """With no id stored yet (synced before ids existed), the same URL carries on and the id is saved"""
    engine, link = _sync(settings, 'https://songs.example.org', 'https://songs.example.org', 'id-1', '')

    engine.run.assert_called_once_with(5)
    assert link.server_revision == 4
    assert settings.value('songsync/server id') == 'id-1'


def test_sync_songs_server_behind_cursor_starts_over(settings, state):
    """A server whose latest revision is below our cursor lost data, even when no id was stored yet"""
    engine, link = _sync(settings, 'https://songs.example.org', 'https://songs.example.org', 'id-2', '',
                         server_revision=4)

    engine.run.assert_called_once_with(0)
    assert (link.uuid, link.server_revision, link.local_modified) == ('u', None, None)
    assert settings.value('songsync/server id') == 'id-2'


def test_sync_songs_server_without_id(settings, state):
    """A server that reports neither id nor revision is recognised by its URL alone"""
    engine, link = _sync(settings, 'https://songs.example.org', 'https://songs.example.org', None, 'id-1',
                         server_revision=None)

    engine.run.assert_called_once_with(5)
    assert link.server_revision == 4
    assert settings.value('songsync/server id') == ''


def test_instance_name_setting(settings, state):
    """The instance name is the one set, trimmed"""
    settings.setValue('songsync/instance name', '  Church ')

    assert instance_name(settings) == 'Church'


def test_instance_name_defaults_to_host_name(settings, state):
    """With no name set, the computer's host name is used"""
    with patch('songsync.songsyncplugin.socket.gethostname', return_value='DESKTOP-1'):
        assert instance_name(settings) == 'DESKTOP-1'


def test_sync_songs_pushes_under_instance_name(settings, state):
    """The client is created with this computer's name"""
    settings.setValue('songsync/instance name', 'Office')
    with patch('songsync.songsyncplugin.SyncClient') as MockedClient:
        MockedClient.return_value.server_info.return_value = ('id-1', 9)
        _sync_with_client(settings)

    assert MockedClient.call_args.args[3] == 'Office'


def _sync_with_client(settings):
    Registry().register('songs_manager', MagicMock())
    settings.setValue('songsync/server url', 'https://songs.example.org')
    with patch('songsync.songsyncplugin.DBManager'), patch('songsync.songsyncplugin.SyncEngine') as MockedEngine:
        MockedEngine.return_value.run.return_value = MagicMock(cursor=0)
        SongSyncPlugin().sync_songs()


def test_settings_tab_saves_instance_name(settings, state):
    """The settings tab loads and saves the instance name"""
    settings.setValue('songsync/instance name', 'Home')
    tab = SongSyncTab(None, 'SongSync')
    tab.load()
    assert tab.instance_name_edit.text() == 'Home'

    tab.instance_name_edit.setText(' Church ')
    tab.save()

    assert settings.value('songsync/instance name') == 'Church'


# HTTP client

def test_song_to_payload():
    """A song becomes a dict with its UUID, base revision, ISO timestamp and OpenLyrics XML"""
    song = MagicMock(id=7, title='Amazing Grace', last_modified=datetime(2026, 12, 1, 9, 30))
    openlyrics = MagicMock(**{'song_to_xml.return_value': '<song/>'})
    link = SongLink(song_id=7, uuid='abc', server_revision=3)

    assert song_to_payload(song, openlyrics, link) == {
        'uuid': 'abc', 'title': 'Amazing Grace', 'last_modified': '2026-12-01T09:30:00', 'openlyrics': '<song/>',
        'base_revision': 3}


def test_request_without_server_url():
    """Nothing is sent when no server URL is set"""
    with patch('songsync.lib.sync.requests.request') as mocked_request:
        with pytest.raises(SyncError):
            SyncClient('  ', 'token', '0.2.0').push([])
    mocked_request.assert_not_called()


def test_push_sends_songs_with_token():
    """Pushing posts the songs to the sync endpoint with a bearer token"""
    with patch('songsync.lib.sync.requests.request') as mocked_request:
        mocked_request.return_value.json.return_value = {'results': []}

        result = SyncClient('https://songs.example.org/', ' secret ', '0.2.0', 'Church').push([{'uuid': 'u'}])

    assert result == {'results': []}
    method, url = mocked_request.call_args.args
    kwargs = mocked_request.call_args.kwargs
    assert (method, url) == ('POST', 'https://songs.example.org' + SYNC_ENDPOINT)
    assert kwargs['headers']['Authorization'] == 'Bearer secret'
    assert kwargs['json']['songs'] == [{'uuid': 'u'}]
    assert kwargs['json']['instance'] == 'Church'


def test_changes_follows_pages():
    """changes() keeps requesting from the last cursor while the server says there is more"""
    replies = [{'songs': [{'uuid': 'a', 'revision': 1}], 'cursor': 1, 'more': True},
               {'songs': [{'uuid': 'b', 'revision': 2}], 'cursor': 2, 'more': False}]
    with patch('songsync.lib.sync.requests.request') as mocked_request:
        mocked_request.return_value.json.side_effect = replies

        result = list(SyncClient('https://songs.example.org', '', '0.2.0').changes(0))

    assert [(song['uuid'], cursor) for song, cursor in result] == [('a', 1), ('b', 2)]
    assert [call.kwargs['params'] for call in mocked_request.call_args_list] == [{'since': 0}, {'since': 1}]
    assert mocked_request.call_args.args == ('GET', 'https://songs.example.org' + CHANGES_ENDPOINT)


@pytest.mark.parametrize('reply, expected', [({'status': 'ok', 'server_id': 'id-1', 'revision': 3}, ('id-1', 3)),
                                             ({'status': 'ok'}, (None, None)),
                                             ({'server_id': 7, 'revision': '3'}, (None, None)),
                                             ({'server_id': '', 'revision': True}, (None, None)),
                                             (['not', 'a', 'dict'], (None, None))])
def test_server_info(reply, expected):
    """server_info() reads the id and latest revision from the health endpoint; missing or bad values are None"""
    with patch('songsync.lib.sync.requests.request') as mocked_request:
        mocked_request.return_value.json.return_value = reply

        result = SyncClient('https://songs.example.org', '', '0.2.0').server_info()

    assert result == expected
    assert mocked_request.call_args.args == ('GET', 'https://songs.example.org' + HEALTH_ENDPOINT)


def test_changes_rejects_bad_reply():
    """A malformed changes reply is a SyncError"""
    with patch('songsync.lib.sync.requests.request') as mocked_request:
        mocked_request.return_value.json.return_value = {'songs': 'nope'}
        with pytest.raises(SyncError):
            list(SyncClient('https://songs.example.org', '', '0.2.0').changes(0))


def test_connection_error():
    """A network failure is reported as a SyncError"""
    with patch('songsync.lib.sync.requests.request',
               side_effect=requests.exceptions.ConnectionError('refused')):
        with pytest.raises(SyncError, match='refused'):
            SyncClient('https://songs.example.org', '', '0.2.0').push([])


def test_non_json_reply():
    """A reply that is not JSON is reported as a SyncError"""
    with patch('songsync.lib.sync.requests.request') as mocked_request:
        mocked_request.return_value.json.side_effect = ValueError('bad json')
        with pytest.raises(SyncError, match='JSON'):
            SyncClient('https://songs.example.org', '', '0.2.0').push([])


# Two-way sync between instances

def test_first_sync_pushes_everything_once(instance_a, server):
    """Every song gets a UUID and is pushed once; an unchanged library pushes nothing next time"""
    instance_a.add_song('Amazing Grace.xml')
    instance_a.add_song('What a friend we have in Jesus.xml')

    first = instance_a.sync()
    second = instance_a.sync()

    assert first.count(Change.SENT_NEW) == 2
    assert len(server.songs) == 2
    assert len({link.uuid for link in instance_a.links.get_all_objects(SongLink)}) == 2
    assert second.entries == []


def test_new_instance_receives_songs(instance_a, instance_b):
    """An empty install gets every song from the server"""
    instance_a.add_song('Amazing Grace.xml')
    instance_a.add_song('What a friend we have in Jesus.xml')
    instance_a.sync()

    report = instance_b.sync()

    assert report.count(Change.RECEIVED_NEW) == 2
    assert {entry.computer for entry in report.entries} == {'a'}
    assert instance_b.titles() == instance_a.titles()
    assert instance_b.sync().entries == []


def test_same_local_ids_do_not_overwrite(instance_a, instance_b, server):
    """Songs that share a local id on two installs stay separate songs"""
    instance_a.add_song('Amazing Grace.xml')
    instance_b.add_song('What a friend we have in Jesus.xml')

    instance_a.sync()
    instance_b.sync()
    instance_a.sync()

    assert len(server.songs) == 2
    assert instance_a.titles() == instance_b.titles() == ['Amazing Grace', 'What A Friend We Have In Jesus']


def test_edit_reaches_other_instance(instance_a, instance_b):
    """An edit replaces the song on the other install instead of adding a copy"""
    song = instance_a.add_song('Amazing Grace.xml')
    instance_a.sync()
    instance_b.sync()

    instance_a.edit(song, 'Amazing Grace (edited)', datetime(2030, 1, 1))
    assert instance_a.sync().count(Change.SENT_UPDATE) == 1
    report = instance_b.sync()

    assert report.count(Change.RECEIVED_UPDATE) == 1
    assert instance_b.titles() == ['Amazing Grace (edited)']


def test_pulled_update_does_not_duplicate_authors(instance_a, instance_b):
    """Applying a server version replaces the song's authors rather than adding to them"""
    song = instance_a.add_song('What a friend we have in Jesus.xml')
    instance_a.sync()
    instance_b.sync()
    authors_before = len(instance_b.songs.get_all_objects(Song)[0].authors_songs)

    instance_a.edit(song, 'What A Friend (edited)', datetime(2030, 1, 1))
    instance_a.sync()
    instance_b.sync()

    assert authors_before > 0
    assert len(instance_b.songs.get_all_objects(Song)[0].authors_songs) == authors_before


def _make_conflict(instance_a, instance_b):
    """A edits a song and syncs; B edits the same song and syncs. Returns B's report."""
    instance_a.add_song('Amazing Grace.xml')
    instance_a.sync()
    instance_b.sync()
    instance_a.edit(instance_a.song(), 'Edited on A', datetime(2030, 1, 2))
    instance_b.edit(instance_b.song(), 'Edited on B', datetime(2030, 1, 1))
    instance_a.sync()
    return instance_b.sync()


def test_conflict_is_left_for_the_user(instance_a, instance_b, server):
    """A song edited on both installs is neither replaced nor sent, and is found again by the next sync"""
    report = _make_conflict(instance_a, instance_b)

    (conflict,) = report.conflicts
    assert (conflict.title, conflict.remote['title'], conflict.remote_computer) == ('Edited on B', 'Edited on A', 'a')
    assert [(entry.kind, entry.computer) for entry in report.entries] == [(Change.CONFLICT, 'a')]
    assert instance_b.titles() == ['Edited on B']
    assert [song['title'] for song in server.songs.values()] == ['Edited on A']
    assert report.cursor == conflict.remote['revision'] - 1
    assert len(instance_b.sync().conflicts) == 1


def test_resolve_keep_mine(instance_a, instance_b, server):
    """Keeping this computer's version sends it to the server, and other installs receive it"""
    report = _make_conflict(instance_a, instance_b)

    result = instance_b.engine.resolve(report.conflicts[0], Choice.KEEP_MINE)

    assert result.count(Change.SENT_UPDATE) == 1
    assert [song['title'] for song in server.songs.values()] == ['Edited on B']
    assert instance_b.sync().conflicts == []
    assert instance_a.sync().count(Change.RECEIVED_UPDATE) == 1
    assert instance_a.titles() == ['Edited on B']


def test_resolve_keep_theirs(instance_a, instance_b, server):
    """Keeping the other version replaces the local song and sends nothing"""
    report = _make_conflict(instance_a, instance_b)

    result = instance_b.engine.resolve(report.conflicts[0], Choice.KEEP_THEIRS)

    assert [entry.kind for entry in result.entries] == [Change.RECEIVED_UPDATE]
    assert instance_b.titles() == ['Edited on A']
    assert instance_b.sync().entries == []
    assert server.revision == 2


def test_resolve_keep_both(instance_a, instance_b, server):
    """Keeping both takes the other version and keeps this one as a new song named after this computer"""
    report = _make_conflict(instance_a, instance_b)

    result = instance_b.engine.resolve(report.conflicts[0], Choice.KEEP_BOTH)
    instance_a.sync()

    assert result.count(Change.SENT_NEW) == 1
    assert instance_b.titles() == instance_a.titles() == ['Edited on A', 'Edited on B (b)']
    assert instance_b.sync().entries == []


@pytest.mark.parametrize('title, instance, other, expected', [
    ('Amazing Grace', 'Church', 'Amazing Grace', 'Amazing Grace (Church)'),
    ('What A Friend (Church)', 'Church', 'What A Friend', 'What A Friend (Church)'),
    ('What A Friend (church) ', 'Church', 'Other', 'What A Friend (church)'),
    ('Holy (Church)', 'Church', 'holy (church)', 'Holy (Church) (copy)'),
    ('Holy', '', 'Holy!', 'Holy (copy)'),
])
def test_copy_title(title, instance, other, expected):
    """The kept copy is named after this computer once, and never takes the other version's title"""
    assert copy_title(title, instance, other) == expected


def test_resolve_keep_both_title_already_named(instance_a, instance_b):
    """A title that already ends with this computer's name is not given it twice"""
    report = _make_conflict(instance_a, instance_b)
    instance_b.edit(instance_b.song(), 'Edited (b)', datetime(2030, 1, 1))
    report.conflicts[0].title = 'Edited (b)'
    report.conflicts[0].local_xml = OpenLyrics(instance_b.songs).song_to_xml(instance_b.song())

    instance_b.engine.resolve(report.conflicts[0], Choice.KEEP_BOTH)

    assert instance_b.titles() == ['Edited (b)', 'Edited on A']


def test_resolve_when_server_changed_again(instance_a, instance_b, server):
    """Keeping this computer's version fails cleanly when the server's copy changed after the sync"""
    report = _make_conflict(instance_a, instance_b)
    instance_a.edit(instance_a.song(), 'Edited on A again', datetime(2030, 1, 3))
    instance_a.sync()

    with pytest.raises(SyncError, match='changed on the server again'):
        instance_b.engine.resolve(report.conflicts[0], Choice.KEEP_MINE)
    assert [song['title'] for song in server.songs.values()] == ['Edited on A again']


def test_resolve_deleted_song(instance_a, instance_b):
    """A conflict whose song was deleted meanwhile cannot be resolved"""
    report = _make_conflict(instance_a, instance_b)
    instance_b.songs.delete_object(Song, instance_b.song().id)

    with pytest.raises(SyncError, match='no longer in the song library'):
        instance_b.engine.resolve(report.conflicts[0], Choice.KEEP_THEIRS)


def test_push_conflict_is_reported(instance_a, server):
    """A push the server rejects as a conflict is reported and left for the next sync"""
    song = instance_a.add_song('Amazing Grace.xml')
    instance_a.sync()
    link = instance_a.links.get_all_objects(SongLink)[0]
    server.songs[link.uuid]['openlyrics'] = '<changed elsewhere/>'
    server.songs[link.uuid]['revision'] = 99
    instance_a.edit(song, 'Edited', datetime(2030, 1, 1))

    with patch.object(server, 'changes', return_value=iter([])):
        report = instance_a.sync()

    assert [(entry.kind, entry.title) for entry in report.entries] == [(Change.RETRY, 'Edited')]
    assert instance_a.links.get_all_objects(SongLink)[0].server_revision == 1


def test_song_deleted_locally_stays_deleted(instance_a, instance_b):
    """A song deleted on one install is not imported back there, and other installs keep it"""
    song = instance_a.add_song('Amazing Grace.xml')
    instance_a.sync()
    instance_b.sync()

    instance_a.songs.delete_object(Song, song.id)
    report = instance_a.sync()
    instance_a.sync()

    assert report.count(Change.RECEIVED_NEW) == 0
    assert instance_a.titles() == []
    assert [link.song_id for link in instance_a.links.get_all_objects(SongLink)] == [None]
    assert instance_b.titles() == ['Amazing Grace']


def test_reused_song_id_gets_new_uuid(instance_a, server):
    """A new song that reuses a deleted song's id is synced as a new song, not as an edit of the old one"""
    song = instance_a.add_song('Amazing Grace.xml')
    instance_a.sync()
    old_id = song.id
    instance_a.songs.delete_object(Song, old_id)

    new_song = instance_a.add_song('What a friend we have in Jesus.xml')
    new_song.create_date = datetime(2031, 1, 1)
    instance_a.songs.save_object(new_song)
    report = instance_a.sync()

    assert new_song.id == old_id
    assert (report.count(Change.SENT_NEW), report.count(Change.SENT_UPDATE)) == (1, 0)
    assert sorted(s['title'] for s in server.songs.values()) == ['Amazing Grace', 'What A Friend We Have In Jesus']


def test_pulled_update_replaces_title(instance_a, instance_b):
    """The server's title replaces the local one instead of becoming its alternate title"""
    song = instance_a.add_song('Amazing Grace.xml')
    instance_a.sync()
    instance_b.sync()

    instance_a.edit(song, 'New Title', datetime(2030, 1, 1))
    instance_a.sync()
    instance_b.sync()

    song_b = instance_b.songs.get_all_objects(Song)[0]
    assert (song_b.title, song_b.alternate_title) == ('New Title', '')


def test_failed_update_leaves_song_untouched(instance_a, instance_b, server):
    """When the server's XML cannot be imported, the local song keeps its content"""
    instance_a.add_song('Amazing Grace.xml')
    instance_a.sync()
    instance_b.sync()
    remote = next(iter(server.songs.values()))
    remote['openlyrics'] = '<song><nothing/></song>'
    remote['revision'] = server.revision = server.revision + 1

    report = instance_b.sync()

    assert [(entry.kind, entry.title) for entry in report.entries] == [(Change.FAILED, 'Amazing Grace')]
    instance_b.songs.session.expire_all()
    assert instance_b.titles() == ['Amazing Grace']
