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
Tests for the SongSync server's computer tokens and admin pages.
"""
import re
import sqlite3
import uuid

import pytest

from test_server import STRONG_TOKEN, bearer, load_server

ADMIN_PASSWORD = 'admin-password-' + 'p' * 10
SONG = '<song xmlns="http://openlyrics.info/namespace/2009/song"><properties><titles><title>A</title></titles>' \
       '</properties><lyrics><verse name="v1"><lines>la</lines></verse></lyrics></song>'


def server(monkeypatch, tmp_path, **settings):
    settings.setdefault('token', STRONG_TOKEN)
    settings.setdefault('local_testing', False)
    settings.setdefault('admin_password', ADMIN_PASSWORD)
    return load_server(monkeypatch, tmp_path / 'songs.sqlite', **settings)


def db_of(client):
    return client.server.connect()


def csrf_of(response):
    return re.search(r'name="csrf"\s+value="([^"]+)"', response.get_data(as_text=True)).group(1)


def sign_in(client, password=ADMIN_PASSWORD):
    form = client.get('/admin/login')
    return client.post('/admin/login', data={'csrf': csrf_of(form), 'password': password})


def add_on_page(client, name):
    page = client.get('/admin')
    return client.post('/admin/computers', data={'csrf': csrf_of(page), 'name': name})


def token_on(response):
    return re.search(r'<code id="token">([^<]+)</code>', response.get_data(as_text=True)).group(1)


def push(client, token, instance='Main hall'):
    song = {'uuid': str(uuid.uuid4()), 'title': 'A', 'openlyrics': SONG}
    return client.post('/api/songs/sync', json={'instance': instance, 'songs': [song]}, headers=bearer(token))


# Computer tokens and the API


def test_computer_token_can_sync(monkeypatch, tmp_path):
    """A computer token works for the API, and only its hash is stored"""
    client = server(monkeypatch, tmp_path)
    _, token = client.server.add_computer_token(db_of(client), 'Main hall')

    assert token.startswith('ss_') and len(token) > 40
    assert client.get('/api/songs', headers=bearer(token)).status_code == 200
    stored = db_of(client).execute('SELECT token_hash FROM tokens').fetchone()[0]
    assert token not in stored and len(stored) == 64


def test_revoked_token_is_refused(monkeypatch, tmp_path):
    """A revoked token stops working at once, and counts as a wrong token"""
    client = server(monkeypatch, tmp_path)
    db = db_of(client)
    _, token = client.server.add_computer_token(db, 'Main hall')
    token_id = db.execute('SELECT id FROM tokens').fetchone()[0]

    assert client.server.revoke_computer_token(db, token_id) == 'Main hall'

    assert client.get('/api/songs', headers=bearer(token)).status_code == 401
    assert client.server.failed_auths.count('127.0.0.1', 900) == 1


def test_made_up_computer_token_is_refused(monkeypatch, tmp_path):
    client = server(monkeypatch, tmp_path)

    assert client.get('/api/songs', headers=bearer('ss_' + 'x' * 43)).status_code == 401


def test_shared_token_still_syncs_by_default(monkeypatch, tmp_path):
    client = server(monkeypatch, tmp_path)

    assert client.get('/api/songs', headers=bearer(STRONG_TOKEN)).status_code == 200


def test_shared_token_sync_can_be_turned_off(monkeypatch, tmp_path):
    """With shared token sync off, only computer tokens work"""
    client = server(monkeypatch, tmp_path, shared_token_sync='off')
    _, token = client.server.add_computer_token(db_of(client), 'Main hall')

    assert client.get('/api/songs', headers=bearer(STRONG_TOKEN)).status_code == 401
    assert client.get('/api/songs', headers=bearer(token)).status_code == 200


def test_use_is_recorded(monkeypatch, tmp_path):
    """A token's last use, and which token each push came with, are recorded"""
    client = server(monkeypatch, tmp_path)
    _, token = client.server.add_computer_token(db_of(client), 'Main hall')

    assert push(client, token).status_code == 200
    assert push(client, STRONG_TOKEN, instance='Office').status_code == 200

    db = db_of(client)
    assert db.execute('SELECT last_used_at FROM tokens').fetchone()[0] is not None
    pushes = db.execute('SELECT instance, token_name FROM syncs ORDER BY id').fetchall()
    assert [tuple(row) for row in pushes] == [('Main hall', 'Main hall'), ('Office', None)]
    assert db.execute("SELECT value FROM meta WHERE key = 'shared_token_last_used'").fetchone() is not None


def test_one_active_token_per_name(monkeypatch, tmp_path):
    """A name can have one active token; after revoking it, the name can be used again"""
    client = server(monkeypatch, tmp_path)
    db = db_of(client)
    client.server.add_computer_token(db, 'Main hall')

    with pytest.raises(ValueError, match='already has a token'):
        client.server.add_computer_token(db, 'main  HALL')
    client.server.revoke_computer_token(db, 1)
    _, token = client.server.add_computer_token(db, 'Main hall')

    assert client.get('/api/songs', headers=bearer(token)).status_code == 200


@pytest.mark.parametrize('name', ['', '   ', 'x' * 61, 'bell\x07here'])
def test_bad_computer_names_are_refused(monkeypatch, tmp_path, name):
    client = server(monkeypatch, tmp_path)

    with pytest.raises(ValueError):
        client.server.add_computer_token(db_of(client), name)


def test_command_line_manages_tokens(monkeypatch, tmp_path, capsys):
    """python app.py token add|list|revoke"""
    client = server(monkeypatch, tmp_path)

    assert client.server.main(['token', 'add', 'Main hall']) == 0
    token = capsys.readouterr().out.splitlines()[-1]
    assert client.get('/api/songs', headers=bearer(token)).status_code == 200

    assert client.server.main(['token', 'list']) == 0
    listing = capsys.readouterr().out
    assert 'Main hall' in listing and 'active' in listing and token not in listing

    assert client.server.main(['token', 'revoke', 'main hall']) == 0
    assert client.get('/api/songs', headers=bearer(token)).status_code == 401
    assert client.server.main(['token', 'revoke', 'Main hall']) == 1
    assert client.server.main(['token', 'nonsense']) == 2


# Settings


def test_no_admin_pages_without_a_password(monkeypatch, tmp_path):
    client = server(monkeypatch, tmp_path, admin_password='')

    assert client.get('/admin').status_code == 404
    assert client.get('/admin/login').status_code == 404
    assert client.post('/admin/login', data={'password': ''}).status_code == 404


def test_refuses_short_admin_password(monkeypatch, tmp_path):
    with pytest.raises(SystemExit, match='SONGSYNC_ADMIN_PASSWORD is shorter'):
        server(monkeypatch, tmp_path, admin_password='short')


def test_refuses_admin_password_same_as_token(monkeypatch, tmp_path):
    with pytest.raises(SystemExit, match='same as SONGSYNC_TOKEN'):
        server(monkeypatch, tmp_path, admin_password=STRONG_TOKEN)


# Admin sign-in


def test_admin_pages_need_sign_in(monkeypatch, tmp_path):
    """Without signing in, the pages send you to the sign-in, and nothing can be changed"""
    client = server(monkeypatch, tmp_path)

    for path in ('/admin', '/', '/changes', '/admin/computers/1/revoke'):
        response = client.get(path)
        assert response.status_code == 302 and response.headers['Location'].endswith('/admin/login')
    assert client.post('/admin/computers', data={'name': 'Sneaky'}).status_code == 303
    assert db_of(client).execute('SELECT COUNT(*) FROM tokens').fetchone()[0] == 0


def test_tokens_do_not_open_the_admin_pages(monkeypatch, tmp_path):
    """Neither the shared token nor a computer token gets past the admin sign-in"""
    client = server(monkeypatch, tmp_path)
    _, token = client.server.add_computer_token(db_of(client), 'Main hall')

    assert client.get('/admin', headers=bearer(STRONG_TOKEN)).status_code == 302
    assert sign_in(client, password=STRONG_TOKEN).status_code == 401
    assert sign_in(client, password=token).status_code == 401


def test_wrong_passwords_lock_out_the_address(monkeypatch, tmp_path):
    """20 wrong passwords lock the address out, even for the right password"""
    client = server(monkeypatch, tmp_path)
    csrf = csrf_of(client.get('/admin/login'))

    for _ in range(20):
        assert client.post('/admin/login', data={'csrf': csrf, 'password': 'wrong'}).status_code == 401

    assert client.post('/admin/login', data={'csrf': csrf, 'password': ADMIN_PASSWORD}).status_code == 429
    assert client.get('/admin/login').status_code == 429


def test_sign_in_cookie_is_locked_down(monkeypatch, tmp_path):
    client = server(monkeypatch, tmp_path)

    response = sign_in(client)

    assert response.status_code == 303 and response.headers['Location'].endswith('/admin')
    cookie = response.headers['Set-Cookie']
    assert 'songsync_admin=' in cookie
    assert 'HttpOnly' in cookie and 'SameSite=Strict' in cookie and 'Secure' in cookie


def test_admin_pages_cannot_be_framed_or_cached(monkeypatch, tmp_path):
    client = server(monkeypatch, tmp_path)
    sign_in(client)

    for path in ('/admin', '/admin/login', '/', '/changes'):
        response = client.get(path, follow_redirects=True)
        assert "frame-ancestors 'none'" in response.headers['Content-Security-Policy']
        assert "script-src 'nonce-" in response.headers['Content-Security-Policy']
        assert response.headers['X-Frame-Options'] == 'DENY'
        assert response.headers['Cache-Control'] == 'no-store'


def test_forms_need_their_csrf_value(monkeypatch, tmp_path):
    """A form posted without the page's own value (as from another site) changes nothing"""
    client = server(monkeypatch, tmp_path)
    sign_in(client)
    db = db_of(client)
    client.server.add_computer_token(db, 'Main hall')

    assert client.post('/admin/computers', data={'name': 'Sneaky'}).status_code == 400
    assert client.post('/admin/computers', data={'name': 'Sneaky', 'csrf': 'guess'}).status_code == 400
    assert client.post('/admin/computers/1/revoke', data={'csrf': 'guess'}).status_code == 400
    rows = db.execute('SELECT name, revoked_at FROM tokens').fetchall()
    assert [tuple(row) for row in rows] == [('Main hall', None)]


def test_add_computer_shows_its_token_once(monkeypatch, tmp_path):
    client = server(monkeypatch, tmp_path)
    sign_in(client)

    response = add_on_page(client, 'Youth room laptop')

    assert response.status_code == 200
    token = token_on(response)
    assert client.get('/api/songs', headers=bearer(token)).status_code == 200
    listing = client.get('/admin').get_data(as_text=True)
    assert 'Youth room laptop' in listing and token not in listing


def test_add_computer_reports_a_bad_name(monkeypatch, tmp_path):
    client = server(monkeypatch, tmp_path)
    sign_in(client)

    response = add_on_page(client, '')

    assert response.status_code == 400
    assert 'Enter a name for the computer.' in response.get_data(as_text=True)


def test_revoke_on_the_page(monkeypatch, tmp_path):
    client = server(monkeypatch, tmp_path)
    sign_in(client)
    token = token_on(add_on_page(client, 'Main hall'))

    confirm = client.get('/admin/computers/1/revoke')
    assert 'Revoke Main hall?' in confirm.get_data(as_text=True)
    response = client.post('/admin/computers/1/revoke', data={'csrf': csrf_of(confirm)})

    assert response.status_code == 303
    assert client.get('/api/songs', headers=bearer(token)).status_code == 401


def test_names_are_escaped_on_the_page(monkeypatch, tmp_path):
    client = server(monkeypatch, tmp_path)
    sign_in(client)
    client.server.add_computer_token(db_of(client), '<script>alert(1)</script>')

    page = client.get('/admin').get_data(as_text=True)

    assert '<script>alert(1)</script>' not in page
    assert '&lt;script&gt;alert(1)&lt;/script&gt;' in page


def test_shared_token_use_is_shown(monkeypatch, tmp_path):
    """The computers page names the computers still pushing with the shared token"""
    client = server(monkeypatch, tmp_path)
    push(client, STRONG_TOKEN, instance='Office PC')
    sign_in(client)

    page = client.get('/admin').get_data(as_text=True)

    assert 'The shared token was last used' in page and 'Office PC' in page


def test_unrecorded_shared_token_is_not_called_unused(monkeypatch, tmp_path):
    """Right after an update nothing is recorded yet: the page must not suggest turning the shared token off"""
    client = server(monkeypatch, tmp_path)
    sign_in(client)

    page = client.get('/admin').get_data(as_text=True)

    assert 'SONGSYNC_SHARED_TOKEN_SYNC=off' not in page
    assert 'has not been used since this server version started' in page


def test_overview_is_behind_the_admin_sign_in(monkeypatch, tmp_path):
    """With admin pages, the shared token no longer opens the overview; signing in does"""
    client = server(monkeypatch, tmp_path)

    for path in ('/', '/changes'):
        assert client.get(path, headers=bearer(STRONG_TOKEN)).status_code == 302
    sign_in(client)
    assert 'Songs' in client.get('/').get_data(as_text=True)
    page = client.get('/changes').get_data(as_text=True)
    assert 'Changes' in page and 'href="/admin"' in page


def test_idle_sessions_end(monkeypatch, tmp_path):
    """30 minutes without a request signs the admin out"""
    client = server(monkeypatch, tmp_path)
    sign_in(client)
    start = client.server.time.time()

    monkeypatch.setattr(client.server.time, 'time', lambda: start + 31 * 60)

    assert client.get('/admin').status_code == 302


def test_sign_out(monkeypatch, tmp_path):
    client = server(monkeypatch, tmp_path)
    sign_in(client)

    response = client.post('/admin/logout', data={'csrf': csrf_of(client.get('/admin'))})

    assert response.status_code == 303
    assert client.get('/admin').status_code == 302


def test_changing_the_password_signs_everyone_out(monkeypatch, tmp_path):
    """A cookie signed in under the old password is not accepted after a restart with a new one"""
    client = server(monkeypatch, tmp_path)
    sign_in(client)
    cookie = client.get_cookie('songsync_admin').value

    restarted = server(monkeypatch, tmp_path, admin_password='another-password-' + 'q' * 10)
    restarted.set_cookie('songsync_admin', cookie)

    assert restarted.get('/admin').status_code == 302


def test_old_databases_get_the_tokens_table(monkeypatch, tmp_path):
    """A database from before computer tokens gains the table and column on start"""
    path = tmp_path / 'songs.sqlite'
    db = sqlite3.connect(path)
    db.executescript('CREATE TABLE songs (uuid TEXT PRIMARY KEY, title TEXT NOT NULL, last_modified TEXT, '
                     'openlyrics TEXT NOT NULL, revision INTEGER NOT NULL UNIQUE, received_at TEXT NOT NULL); '
                     'CREATE TABLE syncs (id INTEGER PRIMARY KEY AUTOINCREMENT, received_at TEXT NOT NULL, '
                     'client TEXT, version TEXT, song_count INTEGER NOT NULL, created INTEGER NOT NULL, '
                     'updated INTEGER NOT NULL, unchanged INTEGER NOT NULL, conflicts INTEGER NOT NULL);')
    db.close()

    client = server(monkeypatch, tmp_path)
    _, token = client.server.add_computer_token(db_of(client), 'Main hall')

    assert push(client, token).status_code == 200
