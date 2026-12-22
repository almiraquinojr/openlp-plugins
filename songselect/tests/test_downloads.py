# -*- coding: utf-8 -*-

##########################################################################
# OpenLP - Open Source Lyrics Projection                                 #
# ---------------------------------------------------------------------- #
# Copyright (c) 2008 OpenLP Developers                                   #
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
Tests for finding and importing the songs downloaded from SongSelect.
"""
import os
import time
from pathlib import Path
from unittest.mock import patch

import pytest

from openlp.core.common.registry import Registry
from openlp.core.db.manager import DBManager
from openlp.plugins.songs.lib import upgrade
from openlp.plugins.songs.lib.db import Song, init_schema

from songselect.lib import downloads
from songselect.lib.downloads import Download, DownloadFolder, import_download, is_in_library

RESOURCES = Path(__file__).parent / 'resources'
CHORDPRO = ('{title: Chord Song}\n{artist: Someone Else}\n{comment: Verse 1}\n[G]Line one [C]of the verse\n'
            '[D]Line two\n\nCCLI Song # 7654321\n© 2020 Someone\nCCLI License # 999\n')


@pytest.fixture
def manager(settings, tmp_path):
    """A real, empty song database"""
    manager = DBManager('songs', init_schema, db_file_path=tmp_path / 'songs.sqlite', upgrade_mod=upgrade)
    yield manager
    manager.session.close()
    manager.session.get_bind().dispose()


def lyrics(title='Test', number='11'):
    return '{title}\n\n\nVerse 1\nA line\n\n\nSomeone\nCCLI Song #{number}\n© 2023 Us\nCCLI License #22\n'.format(
        title=title, number=number)


def test_text_download():
    text = downloads.read_text(RESOURCES / 'TestSong2023.txt')
    download = Download(Path('a.txt'), 0, text)
    assert '\r' not in text
    assert (download.title, download.ccli_number, download.is_chordpro) == ('Test Song', '123456', False)
    assert download.is_song


def test_chordpro_download():
    download = Download(Path('a.txt'), 0, CHORDPRO)
    assert (download.title, download.ccli_number, download.is_chordpro) == ('Chord Song', '7654321', True)


@pytest.mark.parametrize('line, number', [
    ('CCLI Song # 0000001', '0000001'), ('CCLI-Liednummer: 2672885', '2672885'), ('CCLI Song #42', '42')])
def test_ccli_number(line, number):
    """The song's number is found in any language, and not taken for the licence number below it"""
    assert Download(Path('a.txt'), 0, 'Title\n\n' + line + '\nCCLI License # 99\n').ccli_number == number


@pytest.mark.parametrize('text', ['', 'Shopping list\nmilk\n', 'Our CCLI licence is 1234\n'])
def test_other_text_files_are_not_songs(text):
    assert not Download(Path('a.txt'), 0, text).is_song


def test_read_text_encodings(tmp_path):
    path = tmp_path / 'song.txt'
    for encoding in ('utf-8', 'utf-8-sig', 'cp1252'):
        path.write_bytes('Canção\r\n© 2020'.encode(encoding))
        assert downloads.read_text(path) == 'Canção\n© 2020'


def test_scan(tmp_path):
    """Recent SongSelect files are listed, newest first; everything else is ignored"""
    now = time.time()
    for name, text, age in [('old.txt', lyrics('Old'), 25 * 3600), ('first.txt', lyrics('First'), 60),
                            ('second.TXT', lyrics('Second'), 5), ('notes.txt', 'notes', 5), ('empty.txt', '', 5),
                            ('song.txt.crdownload', lyrics('Unfinished'), 5),
                            ('big.txt', lyrics('Big') + 'x' * downloads.MAX_SIZE, 5)]:
        (tmp_path / name).write_text(text, encoding='utf-8')
        os.utime(tmp_path / name, (now - age, now - age))
    (tmp_path / 'folder.txt').mkdir()

    assert [download.title for download in DownloadFolder(tmp_path).scan()] == ['Second', 'First']


def test_scan_reads_only_changed_files(tmp_path):
    path = tmp_path / 'song.txt'
    path.write_text('Title\n')    # Not finished yet
    folder = DownloadFolder(tmp_path)
    assert folder.scan() == []
    path.write_text(lyrics('Title'), encoding='utf-8')
    assert [download.title for download in folder.scan()] == ['Title']
    with patch.object(downloads, 'read_text') as read_text:
        assert len(folder.scan()) == 1
    read_text.assert_not_called()


def test_scan_missing_folder(tmp_path):
    with pytest.raises(OSError):
        DownloadFolder(tmp_path / 'missing').scan()


@pytest.mark.parametrize('name, number, copyright', [
    ('TestSong2023.txt', '123456', '© 2023 OpenLP Music'), ('TestSong.txt', '0000000', '© 2011 OpenLP Programmer')])
def test_import_lyrics(manager, name, number, copyright):
    """Both of SongSelect's text layouts end up as a complete song"""
    path = RESOURCES / name
    assert not is_in_library(manager, number)
    assert import_download(manager, Download(path, 0, downloads.read_text(path)))

    song = manager.get_all_objects(Song)[0]
    assert song.title == 'Test Song' and song.ccli_number == number
    assert song.copyright.startswith(copyright)
    assert sorted(author.display_name for author in song.authors) == ['Author One', 'Author Two']
    assert 'Line Four Verse Two' in song.lyrics and song.lyrics.count('<verse ') == 2
    assert is_in_library(manager, number)


def test_import_chordpro(manager):
    """The CCLI number is kept, which OpenLP's own importer drops"""
    assert import_download(manager, Download(Path('a.txt'), 0, CHORDPRO))
    song = manager.get_all_objects(Song)[0]
    assert (song.title, song.ccli_number) == ('Chord Song', '7654321')
    assert 'Line one' in song.lyrics and 'CCLI' not in song.lyrics


@pytest.mark.parametrize('text', ['Title only\nCCLI Song # 5\n', '{title: No verses}\nCCLI Song # 5\n'])
def test_import_incomplete_song(manager, text):
    assert not import_download(manager, Download(Path('a.txt'), 0, text))
    assert manager.get_all_objects(Song) == []


def test_import_error(manager):
    with patch.object(downloads.LyricsImport, 'do_import_txt_file', side_effect=ValueError):
        assert not import_download(manager, Download(Path('a.txt'), 0, lyrics()))
    assert Registry().get('settings') is not None
