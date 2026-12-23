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
Tests for the SongSync server's song history and the Changes page that shows it.
"""
import re
import sqlite3
import uuid

import pytest

from test_server import STRONG_TOKEN, _push, basic_auth, load_server


def lyrics(*verses, order='', author='John Newton', extra=''):
    """An OpenLyrics song with the given (name, lines) verses; ``|`` breaks a line"""
    body = ''.join(f'<verse name="{name}"><lines>{text.replace("|", "<br/>")}</lines></verse>' for name, text in verses)
    return ('<?xml version="1.0" encoding="UTF-8"?><song xmlns="http://openlyrics.info/namespace/2009/song">'
            f'<properties><titles><title>T</title></titles><authors><author>{author}</author></authors>'
            f'<verseOrder>{order}</verseOrder>{extra}</properties><lyrics>{body}</lyrics></song>')


FIRST = lyrics(('v1', 'Amazing grace|That saved a soul like me'), ('v2', 'I once was lost'), order='v1 v2')


@pytest.fixture
def client(monkeypatch, tmp_path):
    return load_server(monkeypatch, tmp_path / 'songs.sqlite')


def page(client, path='/changes'):
    return client.get(path).get_data(as_text=True)


def edited_page(client, new_xml, old_xml=FIRST, **push):
    song_uuid = str(uuid.uuid4())
    _push(client, song_uuid, xml=old_xml)
    assert _push(client, song_uuid, base=1, xml=new_xml, **push)['status'] == 'updated'
    return page(client)


def test_edit_shows_the_changed_words(client):
    text = edited_page(client, lyrics(('v1', 'Amazing grace|That saved a wretch like me'), ('v2', 'I once was lost'),
                                      order='v1 v2 v1'))

    assert '</strong> edited 1 song ' in text
    assert 'Verse 1, line 2' in text and 'Verse 1, Verse order' in text
    assert 'That saved a <del>soul</del> <ins>wretch</ins> like me' in text
    assert 'v1 v2 <ins>v1</ins>' in text
    assert 'I once was lost' not in text


def test_edit_shows_title_authors_and_whole_verses(client):
    text = edited_page(client, lyrics(('v1', 'Amazing grace|That saved a soul like me'), ('c', 'My chains are gone'),
                                      order='v1 v2', author='J. Newton'), title='Amazing Grace (new)')

    assert 'Amazing Grace <ins>(new)</ins>' in text
    assert '<del>John</del> <ins>J.</ins> Newton' in text
    assert 'Chorus, added' in text and '<ins>My chains are gone</ins>' in text
    assert 'Verse 2, removed' in text and '<del>I once was lost</del>' in text


def test_rewritten_line_is_shown_whole(client):
    text = edited_page(client, lyrics(('v1', 'Amazing grace|Something else entirely'), ('v2', 'I once was lost'),
                                      order='v1 v2'))

    assert '<p><del>That saved a soul like me</del></p><p><ins>Something else entirely</ins></p>' in text


def test_edit_of_other_details_says_so(client):
    text = edited_page(client, FIRST.replace('</properties>', '<copyright>Public</copyright></properties>'))

    assert 'Other details changed' in text and 'class="edits"' not in text


@pytest.mark.parametrize('bad', ['<song', '<!DOCTYPE song [<!ENTITY a "b">]><song>&a;</song>', 'x' * 200_001])
def test_lyrics_that_cannot_be_compared(client, bad):
    text = edited_page(client, bad)

    assert 'The lyrics can&#x27;t be compared' in text


def test_song_text_is_escaped(client):
    text = edited_page(client, lyrics(('v1', '&lt;script&gt;x()&lt;/script&gt;'), ('&lt;i&gt;', 'y')),
                       title='<b>title', instance='<u>PC')

    assert '<script>x' not in text and '&lt;script&gt;x()' in text
    assert '<b>title' not in text and '<u>PC' not in text and '<i>' not in text


def test_add_delete_restore_and_conflict(client):
    song_uuid = str(uuid.uuid4())
    _push(client, song_uuid, xml=FIRST)
    _push(client, song_uuid, base=1, deleted=True)
    _push(client, song_uuid, base=2, xml=FIRST)
    _push(client, song_uuid, base=1, title='Mine', xml=FIRST)

    text = page(client)

    assert re.findall(r'</strong> (.*?) <span', text) == ['had a conflict on 1 song', 'restored 1 song',
                                                          'deleted 1 song', 'added 1 song']
    assert '2 verses' in text and 'Not stored' in text
    assert 'Mine' not in text


def test_history_keeps_both_versions(client):
    edited = FIRST.replace('soul', 'wretch')
    edited_page(client, edited, title='New title')

    rows = client.server.connect().execute('SELECT * FROM song_history ORDER BY id').fetchall()

    assert [(row['sync_id'], row['action'], row['old_title'], row['title']) for row in rows] == [
        (1, 'added', None, 'Amazing Grace'), (2, 'edited', 'Amazing Grace', 'New title')]
    assert [(row['old_openlyrics'], row['new_openlyrics']) for row in rows] == [(None, FIRST), (FIRST, edited)]


def test_summary_lists_everything_a_push_did(client):
    edited, deleted = str(uuid.uuid4()), str(uuid.uuid4())
    _push(client, edited, xml=FIRST)
    _push(client, deleted, xml=FIRST)
    songs = [{'uuid': edited, 'title': 'Renamed', 'openlyrics': FIRST, 'base_revision': 1},
             {'uuid': deleted, 'deleted': True, 'base_revision': 2},
             {'uuid': str(uuid.uuid4()), 'title': 'New', 'openlyrics': FIRST},
             {'uuid': str(uuid.uuid4()), 'title': 'Newer', 'openlyrics': FIRST}]
    client.post('/api/songs/sync', json={'songs': songs})

    text = page(client)

    assert '<strong>Unnamed computer</strong> edited 1 song, added 2 and deleted 1 ' in text


def test_big_push_links_to_a_page_with_every_song(client):
    songs = [{'uuid': str(uuid.uuid4()), 'title': f'Song {number:02}', 'openlyrics': FIRST} for number in range(12)]
    client.post('/api/songs/sync', json={'songs': songs})

    text, whole = page(client), page(client, '/changes/1')

    assert 'Song 09' in text and 'Song 10' not in text
    assert '<a href="/changes/1">Show all 12 songs</a>' in text
    assert 'Song 11' in whole and 'Show all' not in whole
    assert client.get('/changes/2').status_code == 404


def test_pushes_that_changed_nothing_are_hidden(client):
    song_uuid = str(uuid.uuid4())
    _push(client, song_uuid, xml=FIRST)
    _push(client, song_uuid, base=1, xml=FIRST, instance='Idle')

    text = page(client)

    assert 'Idle' not in text and 'are hidden (1)' in text
    assert '<strong>Idle</strong> changed nothing' in page(client, '/changes?all=1')


def test_pushes_from_before_the_history_show_their_totals(monkeypatch, tmp_path):
    client = load_server(monkeypatch, tmp_path / 'songs.sqlite')
    song_uuid = str(uuid.uuid4())
    _push(client, song_uuid, xml=FIRST)
    db = sqlite3.connect(tmp_path / 'songs.sqlite')
    db.execute('DROP TABLE song_history')
    db.execute('UPDATE syncs SET created = 3, updated = 2')
    db.commit()
    db.close()

    client = load_server(monkeypatch, tmp_path / 'songs.sqlite')
    old = page(client)
    _push(client, song_uuid, base=1, xml=FIRST.replace('soul', 'wretch'))

    assert 'updated 2 songs and added 3' in old and 'from before the server kept the details' in old
    assert '<del>soul</del> <ins>wretch</ins>' in page(client)


def test_push_page_needs_the_same_login(monkeypatch, tmp_path):
    client = load_server(monkeypatch, tmp_path / 'songs.sqlite', token=STRONG_TOKEN, local_testing=False)

    assert client.get('/changes/1').status_code == 401
    assert client.get('/changes/1', headers=basic_auth(STRONG_TOKEN)).status_code == 404
