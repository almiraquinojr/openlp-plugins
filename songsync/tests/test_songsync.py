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
import json as json_module
from datetime import datetime
from pathlib import Path
from unittest.mock import ANY, MagicMock, patch

import pytest
import requests
from PyQt5 import QtTest

from openlp.core.common.registry import Registry
from openlp.core.db.manager import DBManager
from openlp.core.lib.plugin import PluginStatus
from openlp.plugins.songs.lib.db import Song, init_schema as init_songs_schema
from openlp.plugins.songs.lib.openlyricsxml import OpenLyrics

from songsync.lib.db import SongLink, init_schema as init_links_schema
from songsync.lib.sync import (CHANGES_ENDPOINT, CHECK_TIMEOUT, HEALTH_ENDPOINT, REQUEST_TIMEOUT, SERVER_ONLINE,
                               SERVER_TOKEN_REJECTED, SYNC_ENDPOINT, Change, Choice, Decision, Pending, SyncClient,
                               SyncEngine, SyncError, copy_title, is_unencrypted_internet_url, push_batches,
                               song_to_payload)
from songsync.lib.settingstab import (STATUS_CHECKING, STATUS_ICONS, STATUS_NOT_SET, STATUS_OFFLINE, STATUS_ONLINE,
                                      STATUS_TOKEN_REJECTED, SongSyncTab)
from songsync.songsyncplugin import PendingChanges, SongSyncPlugin, instance_name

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
            deleting = song.get('deleted') is True
            if stored is None:
                status = 'unchanged' if deleting else 'created'
            elif deleting and stored['deleted']:
                status = 'unchanged'
            elif (not deleting and not stored['deleted'] and stored['openlyrics'] == song['openlyrics'] and
                  stored['title'] == song['title']):
                status = 'unchanged'
            elif song.get('base_revision') == stored['revision']:
                status = 'updated'
            else:
                status = 'conflict'
            if status in ('created', 'updated'):
                self.revision += 1
                if deleting:
                    stored = dict(stored, revision=self.revision, pushed_by=instance or None, deleted=True)
                else:
                    stored = dict(song, revision=self.revision, pushed_by=instance or None, deleted=False)
                    stored.pop('base_revision', None)
                self.songs[song['uuid']] = stored
            results.append({'uuid': song['uuid'], 'status': status,
                            'revision': stored['revision'] if stored else None,
                            'title': stored['title'] if stored and (deleting or status == 'conflict') else
                            song.get('title')})
        return {'results': results, 'cursor': self.revision}

    def changes(self, since, include_deleted=True):
        while True:
            page = sorted((s for s in self.songs.values() if s['revision'] > since and
                           (include_deleted or not s['deleted'])),
                          key=lambda s: s['revision'])[:self.page_size]
            if not page:
                return
            for song in page:
                yield dict(song), song['revision']
            since = page[-1]['revision']


class FakeClient(object):
    """What a :class:`SyncClient` does, talking to a :class:`FakeServer` under one computer's name."""
    def __init__(self, server, instance, supports_deletions=True):
        self.server = server
        self.instance = instance
        self.supports_deletions = supports_deletions

    def push(self, songs):
        return self.server.push(songs, self.instance)

    def changes(self, since):
        return self.server.changes(since, self.supports_deletions)

    def list_songs(self):
        return [{key: value for key, value in song.items() if key != 'openlyrics'}
                for song in self.server.songs.values()]

    def song_xml(self, song_uuid):
        return self.server.songs[song_uuid]['openlyrics']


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

    def sync(self, review=None):
        report = self.engine.run(self.cursor, review=review)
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
    """The plugin opens its link database, registers its State service and starts active"""
    plugin = SongSyncPlugin()

    MockedDBManager.assert_called_once()
    assert MockedDBManager.call_args.args[0] == 'songsync'
    assert plugin.name == 'songsync'
    assert Registry().get('song_sync_plugin') is plugin
    assert plugin.status == PluginStatus.Active
    assert not plugin.icon_path.isNull() and plugin.icon is plugin.icon_path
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

    engine.run.assert_called_once_with(5, ANY, ANY)
    assert link.server_revision == 4
    assert settings.value('songsync/cursor') == 9
    assert settings.value('songsync/server id') == 'id-1'
    assert settings.value('songsync/last sync') != ''


def test_sync_songs_new_server_starts_over(settings, state):
    """Pointing at a different server resets the cursor and every link's server state, but keeps UUIDs"""
    engine, link = _sync(settings, 'https://new.example.org', 'https://old.example.org', 'id-2', 'id-1')

    engine.run.assert_called_once_with(0, ANY, None)
    assert (link.uuid, link.server_revision, link.local_modified) == ('u', None, None)
    assert settings.value('songsync/cursor server') == 'https://new.example.org'
    assert settings.value('songsync/server id') == 'id-2'


def test_sync_songs_reset_server_starts_over(settings, state):
    """A server at the same URL with a new id (its data was reset or replaced) also starts over"""
    engine, link = _sync(settings, 'https://songs.example.org', 'https://songs.example.org', 'id-2', 'id-1')

    engine.run.assert_called_once_with(0, ANY, None)
    assert (link.uuid, link.server_revision, link.local_modified) == ('u', None, None)
    assert settings.value('songsync/server id') == 'id-2'


def test_sync_songs_adopts_first_server_id(settings, state):
    """With no id stored yet (synced before ids existed), the same URL carries on and the id is saved"""
    engine, link = _sync(settings, 'https://songs.example.org', 'https://songs.example.org', 'id-1', '')

    engine.run.assert_called_once_with(5, ANY, ANY)
    assert link.server_revision == 4
    assert settings.value('songsync/server id') == 'id-1'


def test_sync_songs_server_behind_cursor_starts_over(settings, state):
    """A server whose latest revision is below our cursor lost data, even when no id was stored yet"""
    engine, link = _sync(settings, 'https://songs.example.org', 'https://songs.example.org', 'id-2', '',
                         server_revision=4)

    engine.run.assert_called_once_with(0, ANY, None)
    assert (link.uuid, link.server_revision, link.local_modified) == ('u', None, None)
    assert settings.value('songsync/server id') == 'id-2'


def test_sync_songs_server_without_id(settings, state):
    """A server that reports neither id nor revision is recognised by its URL alone"""
    engine, link = _sync(settings, 'https://songs.example.org', 'https://songs.example.org', None, 'id-1',
                         server_revision=None)

    engine.run.assert_called_once_with(5, ANY, ANY)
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


def test_settings_tab_saves_automatic_checks(settings, state):
    """The checks when OpenLP starts and closes are on by default and can be turned off"""
    tab = SongSyncTab(None, 'SongSync')
    tab.load()
    assert tab.check_on_start_check_box.isChecked() and tab.check_on_close_check_box.isChecked()

    tab.check_on_start_check_box.setChecked(False)
    tab.save()

    assert settings.value('songsync/check on start') is False
    assert settings.value('songsync/check on close') is True


def _wait_until(condition, timeout_ms=5000):
    """Process Qt events until ``condition()`` holds, so signals from other threads are delivered."""
    for _ in range(timeout_ms // 10):
        if condition():
            return
        QtTest.QTest.qWait(10)
    raise AssertionError('timed out')


@pytest.mark.parametrize('result, expected, details', [
    (SERVER_ONLINE, STATUS_ONLINE, ''),
    (SERVER_TOKEN_REJECTED, STATUS_TOKEN_REJECTED, ''),
    (SyncError('<refused>'), STATUS_OFFLINE, '<p>&lt;refused&gt;</p>')])
def test_settings_tab_shows_server_status(settings, state, result, expected, details):
    """Showing the tab checks the server in the form, unsaved, with the short timeout, and shows what it found"""
    tab = SongSyncTab(None, 'SongSync')
    tab.load()
    tab.server_url_edit.setText('https://songs.example.org')
    tab.api_token_edit.setText('secret')
    with patch('songsync.lib.settingstab.SyncClient') as MockedClient:
        MockedClient.return_value.check_status.side_effect = [result]
        tab.tab_visible()
        assert tab.status == STATUS_CHECKING and not tab.check_button.isEnabled()
        _wait_until(lambda: tab.status != STATUS_CHECKING)

    assert tab.status == expected
    assert tab.status_text.toolTip() == details
    assert tab.check_button.isEnabled()
    assert MockedClient.call_args.args[:2] == ('https://songs.example.org', 'secret')
    assert MockedClient.call_args.kwargs['timeout'] == CHECK_TIMEOUT


@pytest.mark.parametrize('status', STATUS_ICONS)
def test_settings_tab_status_icons_exist(settings, state, status):
    """Every status has an icon qtawesome can draw and a text"""
    tab = SongSyncTab(None, 'SongSync')
    tab.show_status(status)

    assert not tab.status_icon.pixmap().isNull()
    assert tab.status_text.text()


def test_settings_tab_status_without_server_url(settings, state):
    """With no server URL nothing is checked"""
    tab = SongSyncTab(None, 'SongSync')
    tab.load()
    with patch('songsync.lib.settingstab.SyncClient') as MockedClient:
        tab.tab_visible()

    assert tab.status == STATUS_NOT_SET
    MockedClient.assert_not_called()


def test_settings_tab_status_shows_only_latest_check(settings, state):
    """An answer to an older check, such as one for a URL since edited, is ignored"""
    tab = SongSyncTab(None, 'SongSync')
    tab.server_url_edit.setText('https://songs.example.org')
    with patch('songsync.lib.settingstab.threading.Thread'):
        tab.check_server()
        tab.check_server()
    tab.on_status_checked(1, STATUS_OFFLINE, 'old')
    assert tab.status == STATUS_CHECKING

    tab.on_status_checked(2, STATUS_ONLINE, '')
    assert tab.status == STATUS_ONLINE


def test_settings_tab_rechecks_after_edits(settings, state):
    """Editing the URL or token checks again once typing stops"""
    tab = SongSyncTab(None, 'SongSync')
    tab.server_url_edit.textEdited.emit('https://songs.example.org')
    assert tab.check_timer.isActive()
    tab.api_token_edit.textEdited.emit('secret')
    assert tab.check_timer.isActive()


# Pending changes, as the plugin finds them

def _pending(settings, server_id='id-1', server_revision=9, cursor_server='https://songs.example.org', **kwargs):
    """Run plugin.pending_changes() against a mocked client and engine; return (result, client mock, engine)."""
    Registry().register('songs_manager', MagicMock())
    settings.setValue('songsync/server url', 'https://songs.example.org')
    settings.setValue('songsync/cursor server', cursor_server)
    settings.setValue('songsync/server id', 'id-1')
    settings.setValue('songsync/cursor', 5)
    with patch('songsync.songsyncplugin.DBManager'), \
            patch('songsync.songsyncplugin.SyncClient') as MockedClient, \
            patch('songsync.songsyncplugin.SyncEngine') as MockedEngine:
        MockedClient.return_value.server_info.return_value = (server_id, server_revision)
        MockedEngine.return_value.pending.return_value = Pending(incoming=2, outgoing=1)
        result = SongSyncPlugin().pending_changes(**kwargs)
    return result, MockedClient, MockedEngine.return_value


def test_pending_changes_checks_from_cursor_with_short_timeout(settings, state):
    """The check starts from the saved cursor and gives up quickly when the server does not answer"""
    result, MockedClient, engine = _pending(settings, local=False)

    assert result == PendingChanges(incoming=2, outgoing=1)
    engine.pending.assert_called_once_with(5, False)
    assert MockedClient.call_args.kwargs['timeout'] == CHECK_TIMEOUT


def test_pending_changes_server_changed(settings, state):
    """A different or reset server needs a full sync, without counting"""
    result, _client, engine = _pending(settings, server_id='id-2')

    assert result == PendingChanges(server_changed=True) and result
    engine.pending.assert_not_called()


def test_pending_changes_quiet_when_unreachable(settings, state):
    """A server out of reach means nothing to offer"""
    Registry().register('songs_manager', MagicMock())
    settings.setValue('songsync/server url', 'https://songs.example.org')
    with patch('songsync.songsyncplugin.DBManager'), patch('songsync.songsyncplugin.SyncClient') as MockedClient:
        MockedClient.return_value.server_info.side_effect = SyncError('offline')
        assert not SongSyncPlugin().pending_changes()


def test_pending_changes_without_server_url(settings, state):
    """Nothing is checked before a server is set"""
    Registry().register('songs_manager', MagicMock())
    with patch('songsync.songsyncplugin.DBManager'), patch('songsync.songsyncplugin.SyncClient') as MockedClient:
        assert not SongSyncPlugin().pending_changes()
    MockedClient.assert_not_called()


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


def test_client_timeout():
    """Requests wait REQUEST_TIMEOUT seconds unless the client was given a shorter timeout"""
    with patch('songsync.lib.sync.requests.request') as mocked_request:
        mocked_request.return_value.json.return_value = {}
        SyncClient('https://songs.example.org', '', '0.2.0').server_info()
        SyncClient('https://songs.example.org', '', '0.2.0', timeout=CHECK_TIMEOUT).server_info()

    assert [call.kwargs['timeout'] for call in mocked_request.call_args_list] == [REQUEST_TIMEOUT, CHECK_TIMEOUT]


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


def _http_reply(status_code, json=None):
    response = requests.Response()
    response.status_code = status_code
    response._content = b'{}' if json is None else json_module.dumps(json).encode()
    return response


def test_check_status_online():
    """The server is online when /health answers and the token is accepted on a request for changes"""
    with patch('songsync.lib.sync.requests.request') as mocked_request:
        mocked_request.side_effect = [_http_reply(200, {'status': 'ok', 'revision': 7}),
                                      _http_reply(200, {'songs': [], 'cursor': 7, 'more': False})]

        assert SyncClient('https://songs.example.org', 'secret', '0.2.0').check_status() == SERVER_ONLINE

    health, changes = mocked_request.call_args_list
    assert health.args == ('GET', 'https://songs.example.org' + HEALTH_ENDPOINT)
    assert changes.args == ('GET', 'https://songs.example.org' + CHANGES_ENDPOINT)
    assert changes.kwargs['params'] == {'since': 7, 'limit': 1}
    assert changes.kwargs['headers']['Authorization'] == 'Bearer secret'


@pytest.mark.parametrize('status_code', [401, 403])
def test_check_status_token_rejected(status_code):
    """A server that is up but refuses the token says so"""
    with patch('songsync.lib.sync.requests.request') as mocked_request:
        mocked_request.side_effect = [_http_reply(200, {'status': 'ok'}), _http_reply(status_code)]

        assert SyncClient('https://songs.example.org', 'wrong', '0.2.0').check_status() == SERVER_TOKEN_REJECTED


@pytest.mark.parametrize('replies', [[requests.exceptions.ConnectionError('refused')],
                                     [_http_reply(500)],
                                     [_http_reply(200, {'status': 'ok'}), _http_reply(500)]])
def test_check_status_unreachable(replies):
    """A server out of reach, or failing, is a SyncError"""
    with patch('songsync.lib.sync.requests.request') as mocked_request:
        mocked_request.side_effect = replies
        with pytest.raises(SyncError):
            SyncClient('https://songs.example.org', '', '0.2.0').check_status()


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


def _shared_song(instance_a, instance_b):
    """Amazing Grace, added on A and synced to B."""
    song = instance_a.add_song('Amazing Grace.xml')
    instance_a.sync()
    instance_b.sync()
    return song


def test_deletion_reaches_other_instance(instance_a, instance_b, server):
    """A song deleted on one install is deleted on the server and on the other install, and stays deleted"""
    song = _shared_song(instance_a, instance_b)

    instance_a.songs.delete_object(Song, song.id)
    sent = instance_a.sync()
    received = instance_b.sync()

    assert [(entry.kind, entry.title, entry.computer) for entry in sent.entries] == \
        [(Change.SENT_DELETE, 'Amazing Grace', 'a')]
    assert [stored['deleted'] for stored in server.songs.values()] == [True]
    assert [(entry.kind, entry.title, entry.computer) for entry in received.entries] == \
        [(Change.RECEIVED_DELETE, 'Amazing Grace', 'a')]
    assert instance_a.titles() == instance_b.titles() == []
    assert instance_a.sync().entries == instance_b.sync().entries == []
    assert [link.deleted for link in instance_b.links.get_all_objects(SongLink)] == [True]


def test_deletion_named_by_server_when_title_unknown(instance_a, instance_b):
    """A song deleted before its title was recorded here is logged with the server's title"""
    song = _shared_song(instance_a, instance_b)
    for link in instance_a.links.get_all_objects(SongLink):
        link.title = None
        instance_a.links.save_object(link)
    instance_a.songs.delete_object(Song, song.id)

    report = instance_a.sync()

    assert [(entry.kind, entry.title) for entry in report.entries] == [(Change.SENT_DELETE, 'Amazing Grace')]
    assert [link.title for link in instance_a.links.get_all_objects(SongLink)] == ['Amazing Grace']


def test_deleted_song_never_seen_is_ignored(instance_a, instance_b):
    """An install that never had a song does not import its deletion"""
    song = instance_a.add_song('Amazing Grace.xml')
    instance_a.sync()
    instance_a.songs.delete_object(Song, song.id)
    instance_a.sync()

    report = instance_b.sync()

    assert report.entries == [] and instance_b.titles() == []


def test_deletion_without_server_support(instance_a, instance_b, server):
    """With a server that does not keep deletions, a deleted song stays deleted here only"""
    song = _shared_song(instance_a, instance_b)
    instance_a.engine.client.supports_deletions = False
    instance_b.engine.client.supports_deletions = False

    instance_a.songs.delete_object(Song, song.id)
    report = instance_a.sync()
    instance_b.edit(instance_b.song(), 'Edited on B', datetime(2030, 1, 1))
    instance_b.sync()
    instance_a.sync()

    assert report.entries == []
    assert [stored['deleted'] for stored in server.songs.values()] == [False]
    assert instance_a.titles() == []
    assert instance_b.titles() == ['Edited on B']


def test_deleted_there_edited_here_is_a_conflict(instance_a, instance_b, server):
    """A song deleted on another install but edited here is left for the user"""
    song = _shared_song(instance_a, instance_b)
    instance_a.songs.delete_object(Song, song.id)
    instance_a.sync()
    instance_b.edit(instance_b.song(), 'Edited on B', datetime(2030, 1, 1))

    report = instance_b.sync()

    (conflict,) = report.conflicts
    assert conflict.remote_deleted and not conflict.local_deleted
    assert instance_b.titles() == ['Edited on B']


def test_deleted_there_keep_mine_restores_everywhere(instance_a, instance_b, server):
    """Keeping the edited song undeletes it on the server, and the deleting install gets it back"""
    song = _shared_song(instance_a, instance_b)
    instance_a.songs.delete_object(Song, song.id)
    instance_a.sync()
    instance_b.edit(instance_b.song(), 'Edited on B', datetime(2030, 1, 1))
    report = instance_b.sync()

    instance_b.engine.resolve(report.conflicts[0], Choice.KEEP_MINE)
    back = instance_a.sync()

    assert [stored['deleted'] for stored in server.songs.values()] == [False]
    assert [(entry.kind, entry.title) for entry in back.entries] == [(Change.RECEIVED_RESTORE, 'Edited on B')]
    assert instance_a.titles() == ['Edited on B']
    assert instance_a.sync().entries == []


def test_deleted_there_keep_theirs_deletes_here(instance_a, instance_b, server):
    """Accepting the deletion removes the song here"""
    song = _shared_song(instance_a, instance_b)
    instance_a.songs.delete_object(Song, song.id)
    instance_a.sync()
    instance_b.edit(instance_b.song(), 'Edited on B', datetime(2030, 1, 1))
    report = instance_b.sync()

    result = instance_b.engine.resolve(report.conflicts[0], Choice.KEEP_THEIRS)

    assert [entry.kind for entry in result.entries] == [Change.RECEIVED_DELETE]
    assert instance_b.titles() == []
    assert instance_b.sync().entries == []


def test_deleted_here_edited_there_is_a_conflict(instance_a, instance_b, server):
    """A song deleted here before syncing, while another install edited it, is left for the user"""
    song = _shared_song(instance_a, instance_b)
    instance_b.edit(instance_b.song(), 'Edited on B', datetime(2030, 1, 1))
    instance_b.sync()
    instance_a.songs.delete_object(Song, song.id)

    report = instance_a.sync()

    (conflict,) = report.conflicts
    assert conflict.local_deleted and conflict.local_xml is None and conflict.title == 'Amazing Grace'
    assert [stored['deleted'] for stored in server.songs.values()] == [False]

    instance_a.engine.resolve(conflict, Choice.KEEP_THEIRS)
    assert instance_a.titles() == ['Edited on B']
    assert instance_a.sync().entries == []


def test_deleted_here_edited_there_keep_deleted(instance_a, instance_b, server):
    """Keeping the deletion deletes the song on the server and then on the other install"""
    song = _shared_song(instance_a, instance_b)
    instance_b.edit(instance_b.song(), 'Edited on B', datetime(2030, 1, 1))
    instance_b.sync()
    instance_a.songs.delete_object(Song, song.id)
    report = instance_a.sync()

    result = instance_a.engine.resolve(report.conflicts[0], Choice.KEEP_MINE)
    received = instance_b.sync()

    assert [entry.kind for entry in result.entries] == [Change.SENT_DELETE]
    assert [entry.kind for entry in received.entries] == [Change.RECEIVED_DELETE]
    assert instance_a.titles() == instance_b.titles() == []


def test_keep_both_refused_for_deletions(instance_a, instance_b):
    song = _shared_song(instance_a, instance_b)
    instance_a.songs.delete_object(Song, song.id)
    instance_a.sync()
    instance_b.edit(instance_b.song(), 'Edited on B', datetime(2030, 1, 1))
    report = instance_b.sync()

    with pytest.raises(ValueError):
        instance_b.engine.resolve(report.conflicts[0], Choice.KEEP_BOTH)


def test_restore_deleted_song(instance_a, instance_b, server):
    """A deleted song is listed, restored here with its last version, and comes back on the other install"""
    song = _shared_song(instance_a, instance_b)
    instance_a.songs.delete_object(Song, song.id)
    instance_a.sync()
    instance_b.sync()

    (deleted,) = instance_b.engine.deleted_songs()
    result = instance_b.engine.restore(deleted)
    back = instance_a.sync()

    assert (deleted['title'], deleted['pushed_by']) == ('Amazing Grace', 'a')
    assert [(entry.kind, entry.title) for entry in result.entries] == [(Change.SENT_RESTORE, 'Amazing Grace')]
    assert instance_b.titles() == instance_a.titles() == ['Amazing Grace']
    assert [(entry.kind, entry.computer) for entry in back.entries] == [(Change.RECEIVED_RESTORE, 'b')]
    assert instance_b.engine.deleted_songs() == []
    assert instance_b.sync().entries == []


def test_restore_list_skips_songs_still_here(instance_a, instance_b):
    """A song deleted elsewhere but still in this library (not synced yet) is not offered for restoring"""
    song = _shared_song(instance_a, instance_b)
    instance_a.songs.delete_object(Song, song.id)
    instance_a.sync()

    assert instance_b.engine.deleted_songs() == []
    assert [s['title'] for s in instance_a.engine.deleted_songs()] == ['Amazing Grace']


def test_restore_needs_server_support(instance_a):
    instance_a.engine.client.supports_deletions = False

    with pytest.raises(SyncError, match='does not keep deleted songs'):
        instance_a.engine.deleted_songs()


def test_restore_twice_is_harmless(instance_a, instance_b, server):
    """Two installs restoring the same song end up with one song each, the same one"""
    song = _shared_song(instance_a, instance_b)
    instance_a.songs.delete_object(Song, song.id)
    instance_a.sync()
    instance_b.sync()
    (deleted,) = instance_b.engine.deleted_songs()
    instance_a.engine.restore(instance_a.engine.deleted_songs()[0])

    instance_b.engine.restore(deleted)

    assert instance_a.titles() == instance_b.titles() == ['Amazing Grace']
    assert instance_a.sync().entries == instance_b.sync().entries == []


def test_restore_when_server_changed_meanwhile(instance_a, instance_b, server):
    """Restoring against an out-of-date list fails, and leaves the song deleted here"""
    song = _shared_song(instance_a, instance_b)
    instance_a.songs.delete_object(Song, song.id)
    instance_a.sync()
    instance_b.sync()
    (deleted,) = instance_b.engine.deleted_songs()
    instance_a.engine.restore(instance_a.engine.deleted_songs()[0])
    instance_a.edit(instance_a.song(), 'Restored and edited on A', datetime(2030, 1, 1))
    instance_a.sync()

    with pytest.raises(SyncError, match='changed on the server meanwhile'):
        instance_b.engine.restore(deleted)

    assert instance_b.titles() == []
    assert [(link.song_id, link.deleted) for link in instance_b.links.get_all_objects(SongLink)] == [(None, True)]
    report = instance_b.sync()
    assert [entry.kind for entry in report.entries] == [Change.RECEIVED_RESTORE]
    assert instance_b.titles() == ['Restored and edited on A']


def test_link_database_gains_new_columns(temp_folder):
    """A link database from before deletions synced gets the title and deleted columns"""
    import sqlite3
    path = Path(temp_folder) / 'old-links.sqlite'
    db = sqlite3.connect(path)
    db.execute('CREATE TABLE song_links (id INTEGER PRIMARY KEY, song_id INTEGER, song_created DATETIME, '
               'uuid VARCHAR(36) NOT NULL, server_revision INTEGER, local_modified DATETIME)')
    db.execute("INSERT INTO song_links (song_id, uuid) VALUES (1, 'u')")
    db.commit()
    db.close()

    with patch('openlp.core.db.manager.init_url', return_value='sqlite://'):
        links = DBManager('songsync', None, session=init_links_schema(f'sqlite:///{path}'))

    (link,) = links.get_all_objects(SongLink)
    assert (link.uuid, link.title, link.deleted) == ('u', None, False)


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


# Checking for changes (when OpenLP starts and closes)

def test_pending_ignores_own_pushes(instance_a):
    """Right after a sync nothing is pending, although the server's revisions are past the saved cursor"""
    instance_a.add_song('Amazing Grace.xml')
    instance_a.add_song('What a friend we have in Jesus.xml')
    instance_a.sync()
    assert instance_a.server.revision > instance_a.cursor

    pending = instance_a.engine.pending(instance_a.cursor)

    assert (pending.incoming, pending.outgoing) == (0, 0)
    assert not pending


def test_pending_counts_other_computers_changes(instance_a, instance_b):
    """Songs added, edited or deleted on another computer are incoming, and checking does not apply them"""
    song = _shared_song(instance_a, instance_b)
    instance_a.add_song('What a friend we have in Jesus.xml')
    instance_a.edit(song, 'New Title', datetime(2030, 1, 1))
    instance_a.sync()

    pending = instance_b.engine.pending(instance_b.cursor)

    assert (pending.incoming, pending.outgoing) == (2, 0)
    assert instance_b.titles() == ['Amazing Grace']
    assert instance_b.sync().count(Change.RECEIVED_NEW, Change.RECEIVED_UPDATE) == 2


def test_pending_counts_local_changes_without_saving(instance_a, instance_b):
    """New, edited and deleted songs here are outgoing; checking neither links new songs nor marks deletions"""
    song = _shared_song(instance_a, instance_b)
    instance_b.add_song('What a friend we have in Jesus.xml')
    instance_b.sync()
    instance_a.sync()
    instance_a.songs.delete_object(Song, song.id)
    instance_a.edit(instance_a.songs.get_all_objects(Song)[0], 'Edited', datetime(2030, 1, 1))
    instance_a.add_song('Amazing Grace.xml')
    links_before = [(link.uuid, link.song_id) for link in instance_a.links.get_all_objects(SongLink)]

    pending = instance_a.engine.pending(instance_a.cursor)

    assert (pending.incoming, pending.outgoing) == (0, 3)
    assert [(link.uuid, link.song_id) for link in instance_a.links.get_all_objects(SongLink)] == links_before
    assert instance_a.sync().count(Change.SENT_NEW, Change.SENT_UPDATE, Change.SENT_DELETE) == 3


def test_pending_without_local_changes(instance_a):
    """With local=False only the server is checked"""
    instance_a.add_song('Amazing Grace.xml')

    pending = instance_a.engine.pending(0, local=False)

    assert (pending.incoming, pending.outgoing) == (0, 0)
    assert instance_a.links.get_all_objects(SongLink) == []


def test_pending_ignores_what_would_change_nothing(instance_a, instance_b, server):
    """A song deleted before this computer had it, or deleted here and there, is not news"""
    song = _shared_song(instance_a, instance_b)
    instance_a.add_song('What a friend we have in Jesus.xml')
    instance_a.sync()
    (new_song,) = [s for s in instance_a.songs.get_all_objects(Song) if s.id != song.id]
    instance_a.songs.delete_object(Song, new_song.id)
    instance_b.songs.delete_object(Song, instance_b.song().id)
    instance_a.songs.delete_object(Song, song.id)
    instance_a.sync()

    pending = instance_b.engine.pending(instance_b.cursor, local=False)

    assert pending.incoming == 0


def test_pending_counts_restore_of_song_deleted_here(instance_a, instance_b, server):
    """A song deleted everywhere and then restored on another computer is incoming"""
    song = _shared_song(instance_a, instance_b)
    instance_a.songs.delete_object(Song, song.id)
    instance_a.sync()
    instance_b.sync()
    (remote,) = instance_a.engine.deleted_songs()
    instance_a.engine.restore(remote)

    pending = instance_b.engine.pending(instance_b.cursor)

    assert (pending.incoming, pending.outgoing) == (1, 0)


# Plain HTTP warning

@pytest.mark.parametrize('url, unencrypted', [
    ('http://songs.example.org', True),
    ('HTTP://songs.example.org:8080/', True),
    ('http://93.184.216.34:8080', True),
    ('http://100.101.102.103', False),
    ('https://songs.example.org', False),
    ('http://localhost:8080', False),
    ('http://127.0.0.1:8080', False),
    ('http://[::1]:8080', False),
    ('http://192.168.1.20:8080', False),
    ('http://10.0.0.5', False),
    ('http://172.16.4.2', False),
    ('http://church-pc:8080', False),
    ('http://church-pc.local:8080', False),
    ('', False),
    ('songs.example.org', False)])
def test_is_unencrypted_internet_url(url, unencrypted):
    """Only plain http:// to a host outside this computer and the local network is flagged"""
    assert is_unencrypted_internet_url(url) is unencrypted


def test_settings_tab_warns_about_plain_http(settings, state):
    """The settings show a warning while the URL is http:// to a server on the internet"""
    settings.setValue('songsync/server url', 'http://songs.example.org')
    tab = SongSyncTab(None, 'SongSync')
    tab.load()
    assert not tab.unencrypted_warning.isHidden()

    tab.server_url_edit.setText('https://songs.example.org')
    assert tab.unencrypted_warning.isHidden()

    tab.server_url_edit.setText('http://192.168.1.20:8080')
    assert tab.unencrypted_warning.isHidden()


# Rate limits

def test_rate_limited_reply_names_the_reason():
    """A 429 from the server is reported with the server's own explanation"""
    response = requests.Response()
    response.status_code = 429
    response._content = b'{"error": "too many attempts with a wrong API token, try again later"}'
    with patch('songsync.lib.sync.requests.request') as mocked_request:
        mocked_request.return_value.raise_for_status.side_effect = requests.HTTPError(response=response)
        with pytest.raises(SyncError, match='refusing requests for now: too many attempts with a wrong API token'):
            SyncClient('https://songs.example.org', 'secret', '0.2.0').push([])


# Push batches

def test_push_batches_by_count_and_size():
    """Batches hold at most max_songs songs and about max_bytes of JSON; a larger song goes alone"""
    small, big = {'x': 'a' * 10}, {'x': 'b' * 100}

    assert [len(batch) for batch in push_batches([small] * 5, max_songs=2)] == [2, 2, 1]
    assert list(push_batches([small, small, big, small], max_bytes=60)) == [[small, small], [big], [small]]
    assert list(push_batches([])) == []


def test_sync_pushes_in_batches(instance_a, server):
    """A library larger than one batch is pushed in several requests, and every song arrives"""
    instance_a.add_song('Amazing Grace.xml')
    instance_a.add_song('What a friend we have in Jesus.xml')
    with patch('songsync.lib.sync.push_batches', lambda payloads: push_batches(payloads, max_songs=1)), \
            patch.object(instance_a.engine.client, 'push', wraps=instance_a.engine.client.push) as spied_push:
        report = instance_a.sync()

    assert spied_push.call_count == 2
    assert report.count(Change.SENT_NEW) == 2
    assert len(server.songs) == 2


def test_failed_batch_keeps_earlier_batches(instance_a, server):
    """When a later batch fails, the songs of earlier batches stay recorded as sent"""
    instance_a.add_song('Amazing Grace.xml')
    instance_a.add_song('What a friend we have in Jesus.xml')
    real_push = instance_a.engine.client.push
    calls = []

    def push(songs):
        calls.append(songs)
        if len(calls) > 1:
            raise SyncError('offline')
        return real_push(songs)

    with patch('songsync.lib.sync.push_batches', lambda payloads: push_batches(payloads, max_songs=1)), \
            patch.object(instance_a.engine.client, 'push', side_effect=push):
        with pytest.raises(SyncError):
            instance_a.sync()

    sent = [link for link in instance_a.links.get_all_objects(SongLink) if link.server_revision]
    assert len(server.songs) == 1
    assert len(sent) == 1


# Progress

def test_run_reports_progress(instance_a, instance_b):
    """A sync says how many songs it received so far, and how many it has sent of those to send"""
    from songsync.lib.sync import Stage
    instance_a.add_song('Amazing Grace.xml')
    instance_a.add_song('What a friend we have in Jesus.xml')
    sent, received = MagicMock(), MagicMock()

    instance_a.engine.run(0, sent)
    instance_b.engine.run(0, received)

    assert [call.args for call in sent.call_args_list] == [
        (Stage.RECEIVING, 0, 0), (Stage.PREPARING, 1, 2), (Stage.PREPARING, 2, 2),
        (Stage.SENDING, 0, 2), (Stage.SENDING, 2, 2)]
    assert [call.args for call in received.call_args_list] == [
        (Stage.RECEIVING, 0, 0), (Stage.RECEIVING, 1, 0), (Stage.RECEIVING, 2, 0)]


# Reviewing local changes before they are sent

def _decide(decision, seen=None):
    """A review that makes the same decision for every song, and adds the changes it was shown to ``seen``."""
    def review(changes):
        if seen is not None:
            seen.extend(changes)
        return {change.uuid: decision for change in changes}
    return review


def test_review_shows_both_versions(instance_a, instance_b, server):
    """An edited song comes with the server's version and this computer's; a new one has no server version"""
    song = _shared_song(instance_a, instance_b)
    instance_a.edit(song, 'Test edit', datetime(2030, 1, 1))
    instance_a.add_song('What a friend we have in Jesus.xml')
    seen = []

    report = instance_a.sync(_decide(Decision.SEND, seen))

    edited, new = sorted(seen, key=lambda change: change.kind, reverse=True)
    assert (edited.kind, edited.title, edited.remote['title']) == (Change.SENT_UPDATE, 'Test edit', 'Amazing Grace')
    assert 'Test edit' in edited.local_xml and 'Test edit' not in edited.remote['openlyrics']
    assert (new.kind, new.remote) == (Change.SENT_NEW, None)
    assert edited.can_discard and new.can_discard
    assert report.count(*Change.SENT) == 2


def test_review_not_shown_without_changes(instance_a, instance_b):
    """Nothing to send: nothing to review"""
    _shared_song(instance_a, instance_b)
    review = MagicMock()

    instance_a.sync(review)

    review.assert_not_called()


def test_discard_edit_restores_server_version(instance_a, instance_b, server):
    """A discarded edit is undone in place, never reaches the server, and is not offered again"""
    song = _shared_song(instance_a, instance_b)
    song_id, lyrics, revision = song.id, song.lyrics, server.revision
    song.lyrics = song.lyrics.replace('Amazing', 'Testing')
    instance_a.edit(song, 'Test edit', datetime(2030, 1, 1))

    report = instance_a.sync(_decide(Decision.DISCARD))

    assert [(entry.kind, entry.title) for entry in report.entries] == [(Change.DISCARDED, 'Test edit')]
    assert (instance_a.song().id, instance_a.song().title, instance_a.song().lyrics) == \
        (song_id, 'Amazing Grace', lyrics)
    assert server.revision == revision
    assert not instance_a.engine.pending(instance_a.cursor)
    assert instance_a.sync().entries == instance_b.sync().entries == []


def test_discarded_song_can_be_edited_again(instance_a, instance_b):
    """After a discard, a later edit syncs as usual"""
    song = _shared_song(instance_a, instance_b)
    instance_a.edit(song, 'Test edit', datetime(2030, 1, 1))
    instance_a.sync(_decide(Decision.DISCARD))

    instance_a.edit(instance_a.song(), 'Real edit', datetime(2030, 1, 2))
    instance_a.sync(_decide(Decision.SEND))
    instance_b.sync()

    assert instance_b.titles() == ['Real edit']


def test_discard_new_song_deletes_it(instance_a, instance_b, server):
    """A discarded new song is deleted here, leaving no trace to sync"""
    _shared_song(instance_a, instance_b)
    instance_a.add_song('What a friend we have in Jesus.xml')

    instance_a.sync(_decide(Decision.DISCARD))

    assert instance_a.titles() == ['Amazing Grace']
    assert len(server.songs) == 1
    assert len(instance_a.links.get_all_objects(SongLink)) == 1
    assert instance_a.sync().entries == []


def test_discard_deletion_brings_song_back(instance_a, instance_b, server):
    """A discarded deletion restores the song under the same UUID, and it stays on the server"""
    song = _shared_song(instance_a, instance_b)
    (song_uuid,) = server.songs
    instance_a.songs.delete_object(Song, song.id)
    seen = []

    instance_a.sync(_decide(Decision.DISCARD, seen))

    assert [(change.kind, change.title, change.local_xml) for change in seen] == \
        [(Change.SENT_DELETE, 'Amazing Grace', None)]
    assert instance_a.titles() == ['Amazing Grace']
    assert not server.songs[song_uuid]['deleted']
    (link,) = instance_a.links.get_all_objects(SongLink)
    assert (link.uuid, link.song_id) == (song_uuid, instance_a.song().id)
    assert instance_a.sync().entries == []


def test_held_change_is_offered_again(instance_a, instance_b, server):
    """A change held back stays here, is not sent, and the next sync offers it again"""
    song = _shared_song(instance_a, instance_b)
    revision = server.revision
    instance_a.edit(song, 'Not ready', datetime(2030, 1, 1))

    held = instance_a.sync(_decide(Decision.HOLD))
    assert [entry.kind for entry in held.entries] == [Change.HELD]
    assert (server.revision, instance_a.titles()) == (revision, ['Not ready'])

    assert instance_a.sync(_decide(Decision.SEND)).count(Change.SENT_UPDATE) == 1


def test_each_song_gets_its_own_decision(instance_a, server):
    """Only the songs chosen are sent; one the review leaves out is held back"""
    sent = instance_a.add_song('Amazing Grace.xml')
    instance_a.add_song('What a friend we have in Jesus.xml')

    report = instance_a.sync(lambda changes: {change.uuid: Decision.SEND for change in changes
                                              if change.title == sent.title})

    assert [song['title'] for song in server.songs.values()] == ['Amazing Grace']
    assert (report.count(Change.SENT_NEW), report.count(Change.HELD)) == (1, 1)


def test_cancelled_review_sends_nothing(instance_a, instance_b, server):
    """Cancelling keeps what was received, and sends and discards nothing"""
    song = _shared_song(instance_a, instance_b)
    instance_b.add_song('What a friend we have in Jesus.xml')
    instance_b.sync()
    revision = server.revision
    instance_a.edit(song, 'Test edit', datetime(2030, 1, 1))

    report = instance_a.sync(lambda _changes: None)

    assert report.cancelled
    assert [entry.kind for entry in report.entries] == [Change.RECEIVED_NEW]
    assert server.revision == revision
    assert 'Test edit' in instance_a.titles()
    assert instance_a.engine.pending(instance_a.cursor).outgoing == 1


def test_conflicts_are_not_reviewed(instance_a, instance_b):
    """A song in conflict is decided in the conflict window, not in the review"""
    _make_conflict(instance_a, instance_b)
    review = MagicMock()

    report = instance_b.sync(review)

    assert len(report.conflicts) == 1
    review.assert_not_called()


def test_no_discard_when_server_lost_the_song(instance_a, instance_b, server):
    """A change cannot be discarded without a server version to go back to"""
    song = _shared_song(instance_a, instance_b)
    instance_a.edit(song, 'Test edit', datetime(2030, 1, 1))
    server.songs.clear()
    seen = []

    instance_a.sync(_decide(Decision.HOLD, seen))

    assert [change.can_discard for change in seen] == [False]
