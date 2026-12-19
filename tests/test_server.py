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
Tests for the SongSync test server.
"""
import importlib.util
import sqlite3
import uuid
from pathlib import Path

APP_PATH = Path(__file__).resolve().parents[1] / 'server' / 'app.py'


def load_server(monkeypatch, db_path):
    """Import a fresh copy of server/app.py using the database at ``db_path``."""
    monkeypatch.setenv('SONGSYNC_DB', str(db_path))
    monkeypatch.setenv('SONGSYNC_TOKEN', '')
    spec = importlib.util.spec_from_file_location('songsync_server_app', APP_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.app.test_client()


def test_health_reports_server_id(monkeypatch, tmp_path):
    """/health includes the server id and the latest revision"""
    reply = load_server(monkeypatch, tmp_path / 'songs.sqlite').get('/health').get_json()

    assert reply['status'] == 'ok'
    assert reply['protocol'] == 1
    assert len(reply['server_id']) == 36
    assert reply['revision'] == 0


def test_server_id_survives_restart(monkeypatch, tmp_path):
    """Restarting on the same database keeps its id"""
    first = load_server(monkeypatch, tmp_path / 'songs.sqlite').get('/health').get_json()['server_id']
    second = load_server(monkeypatch, tmp_path / 'songs.sqlite').get('/health').get_json()['server_id']

    assert first == second


def test_new_database_gets_new_server_id(monkeypatch, tmp_path):
    """A new database (for example after deleting the Docker volume) gets a new id"""
    first = load_server(monkeypatch, tmp_path / 'a.sqlite').get('/health').get_json()['server_id']
    second = load_server(monkeypatch, tmp_path / 'b.sqlite').get('/health').get_json()['server_id']

    assert first != second


def test_push_records_instance(monkeypatch, tmp_path):
    """The pushing computer's name is kept with the song and the push, and returned in the changes feed"""
    client = load_server(monkeypatch, tmp_path / 'songs.sqlite')
    song_uuid = str(uuid.uuid4())
    song = {'uuid': song_uuid, 'title': 'Amazing Grace', 'openlyrics': '<song/>', 'base_revision': None}

    client.post('/api/songs/sync', json={'client': 'test', 'instance': 'Church', 'songs': [song]})
    changes = client.get('/api/songs/changes?since=0').get_json()
    page = client.get('/').get_data(as_text=True)

    assert changes['songs'][0]['pushed_by'] == 'Church'
    assert page.count('Church') == 2


def test_old_database_gets_new_columns(monkeypatch, tmp_path):
    """A database from before instance names gets the new columns and keeps its songs"""
    db_path = tmp_path / 'songs.sqlite'
    db = sqlite3.connect(db_path)
    db.executescript("""
        CREATE TABLE songs (uuid TEXT PRIMARY KEY, title TEXT NOT NULL, last_modified TEXT,
                            openlyrics TEXT NOT NULL, revision INTEGER NOT NULL UNIQUE, received_at TEXT NOT NULL);
        CREATE TABLE syncs (id INTEGER PRIMARY KEY AUTOINCREMENT, received_at TEXT NOT NULL, client TEXT,
                            version TEXT, song_count INTEGER NOT NULL, created INTEGER NOT NULL,
                            updated INTEGER NOT NULL, unchanged INTEGER NOT NULL, conflicts INTEGER NOT NULL);
        INSERT INTO songs VALUES ('6f1c3e4e-0000-4000-8000-000000000001', 'Old', NULL, '<song/>', 1, 'then');
    """)
    db.close()

    changes = load_server(monkeypatch, db_path).get('/api/songs/changes?since=0').get_json()

    assert [(song['title'], song['pushed_by']) for song in changes['songs']] == [('Old', None)]


def _push(client, song_uuid, base=None, deleted=False, title='Amazing Grace', xml='<song/>', instance='Church'):
    song = {'uuid': song_uuid, 'base_revision': base}
    if deleted:
        song['deleted'] = True
    else:
        song.update(title=title, openlyrics=xml)
    return client.post('/api/songs/sync', json={'instance': instance, 'songs': [song]}).get_json()['results'][0]


def test_health_lists_deletions(monkeypatch, tmp_path):
    assert load_server(monkeypatch, tmp_path / 's.sqlite').get('/health').get_json()['features'] == ['deletions']


def test_deletion_keeps_song_for_restoring(monkeypatch, tmp_path):
    """A deletion is a new revision; the song keeps its lyrics, and only clients asking for deletions see it"""
    client = load_server(monkeypatch, tmp_path / 's.sqlite')
    song_uuid = str(uuid.uuid4())
    _push(client, song_uuid, xml='<song>v1</song>')

    result = _push(client, song_uuid, base=1, deleted=True, instance='Home')

    assert (result['status'], result['revision'], result['title']) == ('updated', 2, 'Amazing Grace')
    (listed,) = client.get('/api/songs').get_json()
    assert (listed['deleted'], listed['pushed_by'], listed['title']) == (True, 'Home', 'Amazing Grace')
    assert client.get(f'/api/songs/{song_uuid}').get_data(as_text=True) == '<song>v1</song>'
    assert client.get('/api/songs/changes?since=0').get_json()['songs'] == []
    (change,) = client.get('/api/songs/changes?since=0&include_deleted=1').get_json()['songs']
    assert change['deleted'] is True


def test_deletion_rules(monkeypatch, tmp_path):
    """Deleting needs the current revision, deleting twice changes nothing, unknown songs are ignored"""
    client = load_server(monkeypatch, tmp_path / 's.sqlite')
    song_uuid = str(uuid.uuid4())
    _push(client, song_uuid)
    _push(client, song_uuid, base=1, title='Edited')

    assert _push(client, song_uuid, base=1, deleted=True)['status'] == 'conflict'
    assert _push(client, song_uuid, base=2, deleted=True)['status'] == 'updated'
    assert _push(client, song_uuid, base=2, deleted=True)['status'] == 'unchanged'
    unknown = _push(client, str(uuid.uuid4()), deleted=True)
    assert (unknown['status'], unknown['revision']) == ('unchanged', None)


def test_restore_by_pushing_again(monkeypatch, tmp_path):
    """Pushing a deleted song against its deletion revision brings it back"""
    client = load_server(monkeypatch, tmp_path / 's.sqlite')
    song_uuid = str(uuid.uuid4())
    _push(client, song_uuid)
    _push(client, song_uuid, base=1, deleted=True)

    assert _push(client, song_uuid, base=1)['status'] == 'conflict'
    result = _push(client, song_uuid, base=2, instance='Office')

    assert (result['status'], result['revision']) == ('updated', 3)
    (listed,) = client.get('/api/songs').get_json()
    assert (listed['deleted'], listed['pushed_by']) == (False, 'Office')
    assert len(client.get('/api/songs/changes?since=2').get_json()['songs']) == 1


def test_deletion_needs_no_lyrics_but_a_song_does(monkeypatch, tmp_path):
    client = load_server(monkeypatch, tmp_path / 's.sqlite')
    song_uuid = str(uuid.uuid4())

    bad = client.post('/api/songs/sync', json={'songs': [{'uuid': song_uuid, 'title': 'x'}]})
    odd = client.post('/api/songs/sync', json={'songs': [{'uuid': song_uuid, 'deleted': 'yes'}]})

    assert bad.status_code == odd.status_code == 400
