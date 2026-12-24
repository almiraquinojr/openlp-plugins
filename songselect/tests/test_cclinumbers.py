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
Tests for finding missing CCLI numbers, with a real song database.
"""
from unittest.mock import patch

import pytest
from PyQt5 import QtCore, QtWidgets, sip

from openlp.core.db.manager import DBManager
from openlp.core.lib.formattingtags import FormattingTags
from openlp.plugins.songs.lib.db import Author, Song, init_schema

from songselect.lib import cclinumbersdialog
from songselect.lib.cclinumbers import is_same_title, read_link, search_url, songs_without_number
from songselect.lib.cclinumbersdialog import CcliNumbersDialog
from songselect.lib.lyricswindow import lyrics_html

LINK = 'https://songselect.ccli.com/songs/{number}/{title}'
XML = ("<?xml version='1.0' encoding='UTF-8'?>\n<song version=\"1.0\"><lyrics>"
       '<verse type="v" label="1"><![CDATA[{text}]]></verse></lyrics></song>')


@pytest.mark.parametrize('text, number, title', [
    ('https://songselect.ccli.com/songs/7070345/build-my-life', '7070345', 'build my life'),
    (' https://songselect.ccli.com/songs/7070345/build-my-life/viewlyrics\n', '7070345', 'build my life'),
    ('https://songselect.ccli.com/Songs/7070345/build-my-life?a=b#c', '7070345', 'build my life'),
    ('https://songselect.ccli.com/songs/7070345', '7070345', ''),
    ('https://songselect.ccli.com/songs/1/gl%C3%B3ria', '1', 'glória')])
def test_read_link(text, number, title):
    link = read_link(text)
    assert (link.ccli_number, link.title) == (number, title)


@pytest.mark.parametrize('text', [
    '', '7070345', 'https://songselect.ccli.com/search/results?search=a', 'https://example.com/songs/1/a',
    'https://example.com/?u=https://songselect.ccli.com/songs/1/a', 'See https://songselect.ccli.com/songs/1/a',
    'https://songselect.ccli.com/songs/1/a and more', 'https://songselect.ccli.com.example.com/songs/1/a'])
def test_other_text_is_not_a_link(text):
    assert read_link(text) is None


def test_search_url():
    assert search_url('Rock & Roll + 100%') == \
        'https://songselect.ccli.com/search/results?search=Rock%20%26%20Roll%20%2B%20100%25'


@pytest.mark.parametrize('link_title, titles, same', [
    ('build my life', ('Build my Life',), True),
    ('10000 reasons bless the lord', ('10.000 Reasons (Bless the Lord)',), True),
    ('at the cross love ran red', ('At the Cross',), True),
    ('beautiful savior', ('Beautiful Saviour', None), True),
    ('gloria', ('Glória',), True),
    ('how great is our god', ('Quão grande é o meu Deus', 'How Great Is Our God'), True),
    ('graves into gardens', ('Build my Life', ''), False),
    ('', ('Build my Life',), False)])
def test_is_same_title(link_title, titles, same):
    assert is_same_title(link_title, *titles) is same


@pytest.fixture
def manager(settings, tmp_path):
    manager = DBManager('songs', init_schema, db_file_path=tmp_path / 'songs.sqlite')
    author = Author(display_name='Writer')
    for title, number, temporary in (('Second', '', False), ('First', None, False), ('Third', ' ', False),
                                     ('Numbered', '5', False), ('Temporary', None, True)):
        song = Song(title=title, lyrics=XML.format(text=title + ' words'), search_title=title, search_lyrics='words',
                    ccli_number=number, temporary=temporary)
        if title == 'First':
            song.add_author(author, 'words')
            song.add_author(author, 'music')
        manager.save_object(song)
    yield manager
    manager.session.close()


@pytest.fixture
def open_url():
    with patch.object(cclinumbersdialog.QtGui.QDesktopServices, 'openUrl', return_value=True) as open_url:
        yield open_url


@pytest.fixture
def dialog(manager, open_url):
    # What was copied before the window opened is not used
    QtWidgets.QApplication.clipboard().setText(LINK.format(number=99, title='first'))
    dialog = CcliNumbersDialog(None, manager)
    yield dialog
    sip.delete(dialog)


def copy(number, title):
    QtWidgets.QApplication.clipboard().setText(LINK.format(number=number, title=title))
    QtWidgets.QApplication.processEvents()


def number_of(manager, title):
    return manager.get_object_filtered(Song, Song.title == title).ccli_number


def current(dialog):
    return dialog.song_list.currentItem().text(0)


def test_songs_are_listed(dialog):
    items = [dialog.song_list.topLevelItem(row) for row in range(dialog.song_list.topLevelItemCount())]
    assert [(item.text(0), item.text(1)) for item in items] == [('First', 'Writer'), ('Second', ''), ('Third', '')]
    assert '3' in dialog.status_label.text() and dialog.saved_count == 0


def test_song_added_just_now(manager):
    """OpenLP only gives songs a sort key when it reads them from the database"""
    song = Song(title='Added', lyrics='words', search_title='added', search_lyrics='words')
    manager.save_object(song)
    assert not hasattr(song, 'sort_key')
    assert [song.title for song in songs_without_number(manager)] == ['Added', 'First', 'Second', 'Third']


def test_copied_links_are_saved(dialog, manager, open_url):
    dialog.search_button.click()
    open_url.assert_called_once_with(QtCore.QUrl(search_url('First')))
    before = manager.get_object_filtered(Song, Song.title == 'First').lyrics
    copy(11, 'first')
    song = manager.get_object_filtered(Song, Song.title == 'First')
    assert (song.ccli_number, song.lyrics) == ('11', before)
    # On to the next song, which the browser's second go at the same link is not for
    assert current(dialog) == 'Second' and open_url.call_args[0][0] == QtCore.QUrl(search_url('Second'))
    dialog.on_clipboard_changed()
    assert not number_of(manager, 'Second') and dialog.use_button.isHidden()
    copy(12, 'second')
    copy(13, 'third')
    assert (number_of(manager, 'Second'), number_of(manager, 'Third')) == ('12', '13')
    assert dialog.saved_count == 3 and open_url.call_count == 3
    # A saved number can be corrected
    dialog.song_list.setCurrentItem(dialog.song_list.topLevelItem(0))
    copy(14, 'first')
    assert number_of(manager, 'First') == '14'


def test_other_text_is_ignored(dialog, manager):
    QtWidgets.QApplication.clipboard().setText('first')
    assert dialog.saved_count == 0 and current(dialog) == 'First'


def test_other_title_needs_confirmation(dialog, manager):
    copy(21, 'something-else')
    assert not number_of(manager, 'First') and not dialog.use_button.isHidden()
    assert 'something else' in dialog.status_label.text()
    dialog.use_button.click()
    assert number_of(manager, 'First') == '21' and dialog.use_button.isHidden()
    # Choosing another song forgets the link
    copy(22, 'something-else')
    dialog.song_list.setCurrentItem(dialog.song_list.topLevelItem(2))
    assert dialog.use_button.isHidden()


def test_number_in_use_needs_confirmation(dialog, manager):
    copy(5, 'first')
    assert not number_of(manager, 'First') and 'Numbered' in dialog.status_label.text()
    dialog.use_button.click()
    assert number_of(manager, 'First') == '5'


def test_search_next_is_remembered(dialog, settings, open_url):
    dialog.next_check_box.click()
    assert settings.value('songselect/search next song') is False
    copy(31, 'first')
    assert current(dialog) == 'Second'
    open_url.assert_not_called()


def test_skip(dialog, open_url):
    for title in ('Second', 'Third', 'First'):
        dialog.skip_button.click()
        assert current(dialog) == title and open_url.call_args[0][0] == QtCore.QUrl(search_url(title))


def test_song_deleted_meanwhile(dialog, manager):
    manager.delete_object(Song, dialog.song_list.topLevelItem(0).data(0, QtCore.Qt.UserRole))
    copy(41, 'first')
    assert dialog.saved_count == 0 and 'could not be saved' in dialog.status_label.text()


def test_saving_fails(dialog, manager):
    with patch.object(manager, 'save_object', side_effect=OSError):
        copy(51, 'first')
    assert dialog.saved_count == 0 and 'could not be saved' in dialog.status_label.text()


def test_browser_does_not_open(dialog, open_url):
    open_url.return_value = False
    with patch.object(QtWidgets.QMessageBox, 'warning') as warning:
        dialog.search_button.click()
    assert search_url('First') in warning.call_args[0][2]


def test_closed_window_ignores_links(dialog, manager):
    dialog.done(0)
    copy(61, 'first')
    assert not number_of(manager, 'First')


def test_nothing_missing(manager, open_url):
    for song in manager.get_all_objects(Song):
        song.ccli_number = str(song.id)
        manager.save_object(song)
    dialog = CcliNumbersDialog(None, manager)
    assert not dialog.search_button.isEnabled() and 'All songs' in dialog.status_label.text()
    copy(71, 'first')
    assert dialog.saved_count == 0
    dialog.done(0)


# The lyrics window

def test_lyrics_html(settings):
    text = 'One & [G]two\n[--}{--]\nthree\n[---]\n{st}four{/st} <five>'
    FormattingTags.load_tags()
    assert lyrics_html(Song(lyrics=XML.replace('{text}', text))) == \
        '<p><b>Verse 1</b><br>One &amp; two<br>three<br>four &lt;five&gt;</p>'


def test_lyrics_that_cannot_be_read(settings):
    assert lyrics_html(Song(lyrics='not XML')) == ''


def test_lyrics_follow_the_song(dialog):
    window = dialog.lyrics_window
    assert window.isHidden()
    dialog.search_button.click()
    assert window.isVisible() and window.windowTitle() == 'First' and window.authors_label.text() == 'Writer'
    assert 'First words' in window.lyrics_edit.toPlainText()
    copy(81, 'first')
    assert window.windowTitle() == 'Second' and 'Second words' in window.lyrics_edit.toPlainText()
    assert 'Saved 81' in window.status_label.text() and window.authors_label.isHidden()
    window.skip_button.click()
    assert window.windowTitle() == 'Third' and current(dialog) == 'Third'
    dialog.done(0)
    assert window.isHidden()


def test_confirm_in_lyrics_window(dialog, manager):
    dialog.search_button.click()
    copy(82, 'something-else')
    window = dialog.lyrics_window
    assert not window.use_button.isHidden() and 'something else' in window.status_label.text()
    window.use_button.click()
    assert number_of(manager, 'First') == '82' and window.use_button.isHidden()


def test_lyrics_window_can_be_closed(dialog, settings):
    dialog.search_button.click()
    dialog.lyrics_window.closed.emit()
    assert dialog.lyrics_window.isHidden() and settings.value('songselect/show lyrics') is False
    dialog.search_button.click()
    assert dialog.lyrics_window.isHidden()
    dialog.lyrics_check_box.click()
    assert dialog.lyrics_window.isVisible()


def test_lyrics_window_place_is_remembered(dialog, manager, settings):
    dialog.search_button.click()
    dialog.lyrics_window.setGeometry(50, 60, 300, 350)
    dialog.done(0)
    other = CcliNumbersDialog(None, manager)
    other.search_button.click()
    assert other.lyrics_window.geometry() == QtCore.QRect(50, 60, 300, 350)
    other.done(0)
