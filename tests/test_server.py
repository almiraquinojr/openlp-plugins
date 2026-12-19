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
Tests for the SongSync test server's server id.
"""
import importlib.util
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
