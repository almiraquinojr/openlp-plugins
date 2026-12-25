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
from datetime import datetime
from unittest.mock import patch

import pytest
from PyQt5 import QtCore, QtWidgets, sip

from openlp.core.db.manager import DBManager
from openlp.core.lib.formattingtags import FormattingTags
from openlp.plugins.songs.lib.db import Author, Song, init_schema

from songselect import songselectplugin  # noqa: F401 - it has the default settings
from songselect.lib import browserkeys, cclinumbersdialog, lyricswindow
from songselect.lib.browserkeys import COPY_LINK, COPY_PAGE
from songselect.lib.cclinumbers import (ALL_SONGS, WITHOUT_NUMBER_OR_COPYRIGHT, author_names, has_other_authors,
                                        is_same_title, read_link, read_page, save_authors, search_url, songs_to_check)
from songselect.lib.cclinumbersdialog import CcliNumbersDialog
from songselect.lib.lyricswindow import lyrics_html

LINK = 'https://songselect.ccli.com/songs/{number}/{title}'
XML = ("<?xml version='1.0' encoding='UTF-8'?>\n<song version=\"1.0\"><lyrics>"
       '<verse type="v" label="1"><![CDATA[{text}]]></verse></lyrics></song>')

# What Ctrl+A and Ctrl+C give on a song's page
PAGE = '''Sign Out
Home
Free Worship Apps

Search SongSelect

Search Title, Artist, Lyric, or a combination

{title}
BASED ON RECORDING
Album
Some Album
Artist
A Band

Add to WorshipTools
Song Number
{number}
Click To Copy
Default Key
G
Lyrics Click To Copy
Verse 1
A line of the song
Authors
{authors}
Themes
PraiseWorship
Translations
Otra (Spanish)
Catalogues
Some Music
Writer, A. N.
Copyrights Click To Copy
{copyright}
Administrators
Some Publishing

\u00a9 2026 CCLI, LLC. All Rights Reserved.
Support
'''


def page(number, title, authors='Writer', copyright='\u00a9 2016 Some Music; Other Music'):
    return PAGE.format(number=number, title=title, authors=authors, copyright=copyright)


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


@pytest.mark.parametrize('line_end', ['\n', '\r\n'])
def test_read_page(line_end):
    details = read_page(page(7, 'My Song', 'Ann One, Bob Two, Jr.,  Cy\u00a0Three').replace('\n', line_end))
    assert (details.ccli_number, details.title) == ('7', 'My Song')
    assert details.authors == ['Ann One', 'Bob Two Jr.', 'Cy Three']
    assert details.copyright == '\u00a9 2016 Some Music; Other Music'


def test_read_page_without_search_hint():
    """Not every browser copies the hint in the search box. A title can start like it."""
    text = page(7, 'Search Me, O God').replace('Search Title, Artist, Lyric, or a combination\n', '')
    assert read_page(text).title == 'Search Me, O God'


def test_read_page_without_copyright():
    """The copyright of the website is not that of the song"""
    assert read_page(page(7, 'My Song', copyright='')).copyright == ''
    assert read_page(page(7, 'My Song', copyright='').replace('Administrators\nSome Publishing\n', '')).copyright == ''
    assert read_page(page(7, 'My Song', copyright='Public Domain')).copyright == 'Public Domain'


def test_read_part_of_a_page():
    details = read_page('My Song\nSong Number\n7\nClick To Copy')
    assert (details.ccli_number, details.title, details.authors, details.copyright) == ('7', 'My Song', [], '')


@pytest.mark.parametrize('text', ['', 'Song Number', 'My Song\nAuthors\nWriter', 'The Song Number 7 is here'])
def test_other_text_is_not_a_page(text):
    assert read_page(text) is None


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
    dialog.browser_tab.cancel()
    sip.delete(dialog)


@pytest.fixture(autouse=True)
def no_real_keys():
    """The tests never press keys in the browser of whoever runs them. There is no browser, unless a test has one"""
    with patch.object(browserkeys, 'send_keys', side_effect=AssertionError), \
            patch.object(browserkeys, 'activate_browser', return_value=False):
        yield


def copy_text(text):
    QtWidgets.QApplication.clipboard().setText(text)
    QtWidgets.QApplication.processEvents()


def copy(number, title):
    copy_text(LINK.format(number=number, title=title))


def get_song(manager, title):
    return manager.get_object_filtered(Song, Song.title == title)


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
    assert [song.title for song in songs_to_check(manager)] == ['Added', 'First', 'Second', 'Third']


def test_copied_links_are_saved(dialog, manager, open_url):
    dialog.search_button.click()
    open_url.assert_called_once_with(QtCore.QUrl(search_url('First', ['Writer'])))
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


@pytest.mark.parametrize('authors, words', [
    (['Ann One'], 'Song%20Ann%20One'), (['Ann One', 'Bob Two', 'Cy Three'], 'Song%20Ann%20One%20Bob%20Two'),
    (['Author Unknown'], 'Song'), ([], 'Song')])
def test_search_url_with_authors(settings, authors, words):
    assert search_url('Song', authors).endswith('?search=' + words)


def test_search_title_only(dialog, open_url):
    for button in (dialog.title_button, dialog.lyrics_window.title_button):
        dialog.search_button.click()
        assert open_url.call_args[0][0] == QtCore.QUrl(search_url('First', ['Writer']))
        button.click()
        assert open_url.call_args[0][0] == QtCore.QUrl(search_url('First'))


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
    for title, authors in (('Second', []), ('Third', []), ('First', ['Writer'])):
        dialog.skip_button.click()
        assert current(dialog) == title and open_url.call_args[0][0] == QtCore.QUrl(search_url(title, authors))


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
    assert search_url('First', ['Writer']) in warning.call_args[0][2]


def test_closed_window_ignores_links(dialog, manager):
    dialog.done(0)
    copy(61, 'first')
    assert not number_of(manager, 'First')


def test_nothing_missing(manager, open_url):
    for song in manager.get_all_objects(Song):
        song.ccli_number = str(song.id)
        manager.save_object(song)
    dialog = CcliNumbersDialog(None, manager)
    assert not dialog.search_button.isEnabled() and 'no such songs' in dialog.status_label.text()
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
    """It is back the next time, unless the user turns it off with the check box"""
    dialog.search_button.click()
    dialog.lyrics_window.closed.emit()
    assert dialog.lyrics_window.isHidden() and not dialog.lyrics_check_box.isChecked()
    assert settings.value('songselect/show lyrics') is True
    dialog.search_button.click()
    assert dialog.lyrics_window.isHidden()
    dialog.lyrics_check_box.click()
    assert dialog.lyrics_window.isVisible()
    dialog.lyrics_check_box.click()
    assert dialog.lyrics_window.isHidden() and settings.value('songselect/show lyrics') is False


def test_lyrics_window_does_not_grow_for_hidden_buttons(dialog):
    dialog.search_button.click()
    window = dialog.lyrics_window
    width = window.width()
    window.show_status('Saved', False, True)
    QtWidgets.QApplication.processEvents()
    assert window.width() == max(width, window.minimumSizeHint().width())


def test_lyrics_window_stays_on_the_screen(dialog):
    """Buttons can be wider in another language"""
    dialog.search_button.click()
    window = dialog.lyrics_window
    width = window.width()
    window.new_authors_button.setText('W' * 25)
    window.show_status('Saved', False, True)
    assert window.width() > width
    assert window.frameGeometry().right() <= window.screen().availableGeometry().right()


def test_lyrics_window_place_is_remembered(dialog, manager, settings):
    dialog.search_button.click()
    dialog.lyrics_window.setGeometry(50, 60, 420, 350)
    dialog.done(0)
    other = CcliNumbersDialog(None, manager)
    other.search_button.click()
    assert other.lyrics_window.geometry() == QtCore.QRect(50, 60, 420, 350)
    other.done(0)


# Copying the whole page

def test_page_fills_in_what_is_missing(dialog, manager):
    """The same authors are not asked about"""
    copy_text(page(91, 'First', 'WRITER'))
    song = get_song(manager, 'First')
    assert (song.ccli_number, song.copyright) == ('91', '\u00a9 2016 Some Music; Other Music')
    assert [(author.author.display_name, author.author_type) for author in song.authors_songs] == \
        [('Writer', 'words'), ('Writer', 'music')]
    assert current(dialog) == 'Second' and dialog.new_authors_button.isHidden()
    # This one has no authors
    copy_text(page(92, 'Second', 'Ann One, Writer'))
    song = get_song(manager, 'Second')
    assert set(author_names(song)) == {'Ann One', 'Writer'} and current(dialog) == 'Third'
    assert len(manager.get_all_objects(Author, Author.display_name == 'Writer')) == 1


def test_unknown_author_is_replaced(dialog, manager):
    song = get_song(manager, 'Third')
    song.add_author(Author(display_name='Author Unknown'), '')
    manager.save_object(song)
    dialog.song_list.setCurrentItem(dialog.song_list.topLevelItem(2))
    copy_text(page(93, 'Third', 'Ann One'))
    assert author_names(get_song(manager, 'Third')) == ['Ann One']


def test_copyright_is_kept(dialog, manager):
    song = get_song(manager, 'First')
    song.copyright = 'Mine'
    manager.save_object(song)
    copy_text(page(94, 'First'))
    assert get_song(manager, 'First').copyright == 'Mine'


@pytest.mark.parametrize('use_window', [False, True])
def test_use_other_authors(dialog, manager, open_url, use_window):
    dialog.search_button.click()
    copy_text(page(95, 'First', 'Ann One, Bob Two'))
    buttons = dialog.lyrics_window if use_window else dialog
    # The number is saved, and the next song waits for the answer
    assert number_of(manager, 'First') == '95' and author_names(get_song(manager, 'First')) == ['Writer']
    assert current(dialog) == 'First' and open_url.call_count == 1 and not buttons.new_authors_button.isHidden()
    assert 'Yours: Writer\nSongSelect: Ann One, Bob Two' in buttons.status_label.text()
    buttons.new_authors_button.click()
    assert set(author_names(get_song(manager, 'First'))) == {'Ann One', 'Bob Two'}
    assert dialog.song_list.topLevelItem(0).text(1) == ', '.join(author_names(get_song(manager, 'First')))
    assert current(dialog) == 'Second' and open_url.call_count == 2
    assert buttons.new_authors_button.isHidden() and buttons.keep_authors_button.isHidden()


@pytest.mark.parametrize('answer', ['keep', 'other song'])
def test_keep_authors(dialog, manager, answer):
    copy_text(page(96, 'First', 'Ann One'))
    if answer == 'keep':
        dialog.lyrics_window.keep_authors_button.click()
    else:
        dialog.song_list.setCurrentItem(dialog.song_list.topLevelItem(1))
    assert author_names(get_song(manager, 'First')) == ['Writer']
    assert current(dialog) == 'Second' and dialog.new_authors_button.isHidden()


def test_page_of_another_song_then_authors(dialog, manager):
    copy_text(page(97, 'Something Else', 'Ann One'))
    assert not number_of(manager, 'First') and 'Something Else' in dialog.status_label.text()
    dialog.use_button.click()
    assert number_of(manager, 'First') == '97'
    assert dialog.use_button.isHidden() and not dialog.new_authors_button.isHidden()


def test_changing_authors_is_a_change_of_the_song(manager):
    """SongSync goes by the time a song was changed, and authors that stay keep what they wrote"""
    song = get_song(manager, 'First')
    song.last_modified = datetime(2020, 1, 1)
    manager.save_object(song)
    assert save_authors(manager, song.id, ['Writer', 'Ann One'])
    song = get_song(manager, 'First')
    assert song.last_modified.year > 2020
    assert sorted((author.author.display_name, author.author_type) for author in song.authors_songs) == \
        [('Ann One', ''), ('Writer', 'music'), ('Writer', 'words')]
    assert not save_authors(manager, 999, ['Writer'])


def test_has_other_authors(manager):
    song = get_song(manager, 'First')
    song.add_author(Author(display_name='Jos\u00e9 Two'), '')
    assert not has_other_authors(song, ['Jose Two', 'writer']) and not has_other_authors(song, [])
    assert has_other_authors(song, ['Writer'])


def test_filter(dialog, manager):
    def titles():
        return [dialog.song_list.topLevelItem(row).text(0) for row in range(dialog.song_list.topLevelItemCount())]
    copy_text(page(98, 'First'))
    dialog.filter_combo_box.setCurrentIndex(dialog.filter_combo_box.findData(WITHOUT_NUMBER_OR_COPYRIGHT))
    assert titles() == ['Numbered', 'Second', 'Third']
    dialog.filter_combo_box.setCurrentIndex(dialog.filter_combo_box.findData(ALL_SONGS))
    assert titles() == ['First', 'Numbered', 'Second', 'Third']
    # Goes on where it was: the first song is done
    assert current(dialog) == 'Numbered' and '3' in dialog.status_label.text()
    # Its number is not replaced without asking
    copy_text(page(99, 'Numbered'))
    assert number_of(manager, 'Numbered') == '5' and not dialog.use_button.isHidden()
    copy_text(page(5, 'Another Title'))
    assert get_song(manager, 'Numbered').copyright and current(dialog) == 'Second'


# Copying for the user

@pytest.fixture
def pressed(qapp):
    """The keys that are pressed with Ctrl, which is let go each time. Letters, and otherwise key codes"""
    pressed = []

    def send_keys(keys):
        key = keys[1][0]
        assert keys == [(0x11, True), (key, True), (key, False), (0x11, False)]
        pressed.append(chr(key) if key != browserkeys.KEY_F6 else 'F6')
    with patch.object(browserkeys, 'IS_SUPPORTED', True), patch.object(browserkeys, 'KEY_DELAY', 5), \
            patch.object(browserkeys, 'send_keys', side_effect=send_keys):
        yield pressed


@pytest.mark.parametrize('program, keys, expected', [
    ('chrome.exe', COPY_PAGE, ['F6', 'A', 'C']), ('firefox.exe', COPY_PAGE, ['A', 'C']),
    ('chrome.exe', COPY_LINK, ['L', 'C'])])
def test_keys_in_a_browser(pressed, qtbot, program, keys, expected):
    with patch.object(browserkeys, 'active_program', return_value=program), \
            patch.object(browserkeys, 'activate_browser', return_value=True):
        assert browserkeys.copy_in_browser(keys)
        qtbot.waitUntil(lambda: len(pressed) == len(expected), timeout=2000)
    assert pressed == expected


def test_keys_only_go_to_a_browser(pressed, qtbot):
    with patch.object(browserkeys, 'activate_browser', return_value=False):
        assert not browserkeys.copy_in_browser(COPY_PAGE)
    # The user goes to another program just after the click
    with patch.object(browserkeys, 'activate_browser', return_value=True), \
            patch.object(browserkeys, 'active_program', return_value='winword.exe'):
        assert browserkeys.copy_in_browser(COPY_PAGE)
        qtbot.wait(60)
    assert pressed == []


def test_keys_on_other_systems():
    with patch.object(browserkeys, 'IS_SUPPORTED', False), patch.object(browserkeys, 'send_keys') as send_keys:
        assert not browserkeys.copy_in_browser(COPY_PAGE)
    send_keys.assert_not_called()


@pytest.fixture
def press_keys():
    with patch.object(cclinumbersdialog, 'copy_in_browser', return_value=True) as press_keys:
        yield press_keys


def test_copy_buttons(dialog, manager, press_keys):
    window = dialog.lyrics_window
    window.copy_page_button.click()
    press_keys.assert_called_once_with(COPY_PAGE)
    assert dialog.copy_timer.isActive()
    copy_text(page(101, 'First'))
    assert number_of(manager, 'First') == '101' and not dialog.copy_timer.isActive()
    window.copy_link_button.click()
    press_keys.assert_called_with(COPY_LINK)
    copy(102, 'second')
    assert number_of(manager, 'Second') == '102' and not dialog.copy_timer.isActive()


def test_copy_without_browser(dialog, press_keys):
    press_keys.return_value = False
    dialog.lyrics_window.copy_page_button.click()
    assert 'in your browser first' in dialog.lyrics_window.status_label.text() and not dialog.copy_timer.isActive()


def test_page_button_copies_the_address(dialog, manager, press_keys, qtbot):
    """With the address bar active, Ctrl+A selects the address: say so, and do not use only the number"""
    dialog.copy_timer.setInterval(50)
    dialog.lyrics_window.copy_page_button.click()
    copy(103, 'first')
    qtbot.waitUntil(lambda: 'No song was copied' in dialog.status_label.text(), timeout=2000)
    assert not number_of(manager, 'First')
    # Copying it again by hand works
    copy(104, 'first')
    assert number_of(manager, 'First') == '104'


# What is missing

def test_missing_details(dialog, manager):
    label = dialog.lyrics_window.missing_label
    assert label.text() == 'Missing: CCLI number, copyright'
    # The line is right while the user is asked about the authors
    copy_text(page(111, 'First', 'Ann One'))
    assert current(dialog) == 'First' and label.text() == 'Nothing is missing'
    dialog.keep_authors_button.click()
    assert current(dialog) == 'Second' and label.text() == 'Missing: CCLI number, copyright, authors'
    copy(112, 'second')
    dialog.song_list.setCurrentItem(dialog.song_list.topLevelItem(1))
    assert label.text() == 'Missing: copyright, authors'


def test_unknown_author_is_missing(manager):
    song = Song(ccli_number='1', copyright='Mine')
    song.add_author(Author(display_name='Author Unknown'), '')
    assert CcliNumbersDialog.missing_text(song) == 'Missing: authors'


# Searching in the same tab

class Browser(object):
    """A browser with one tab, that does what the keys tell it"""
    def __init__(self, address):
        self.address = address
        self.typed = ''
        self.is_active = True

    def send_keys(self, keys):
        clipboard = QtWidgets.QApplication.clipboard()
        letters = [chr(key) for key, is_down in keys if is_down and key != browserkeys.KEY_CONTROL]
        if letters == ['L']:
            self.typed = self.address
        elif letters == ['C']:
            clipboard.setText(self.typed)
        elif letters == ['V']:
            self.typed = clipboard.text()
        elif letters == [chr(browserkeys.KEY_ENTER)]:
            self.address = self.typed
        return True


@pytest.fixture
def browser():
    browser = Browser(LINK.format(number=1, title='some-song'))
    with patch.object(browserkeys, 'IS_SUPPORTED', True), patch.object(browserkeys, 'KEY_DELAY', 5), \
            patch.object(browserkeys, 'activate_browser', return_value=True), \
            patch.object(browserkeys, 'active_program',
                         side_effect=lambda: 'chrome.exe' if browser.is_active else ''), \
            patch.object(browserkeys, 'send_keys', side_effect=browser.send_keys), \
            patch.object(lyricswindow, 'keep_inactive'):   # Needs the real Windows
        yield browser


def wait_for_tab(dialog, qtbot):
    qtbot.waitUntil(lambda: not dialog.browser_tab.is_busy, timeout=2000)


def test_search_in_same_tab(dialog, manager, browser, open_url, qtbot):
    copy_text('Something of mine')
    dialog.search_button.click()
    wait_for_tab(dialog, qtbot)
    assert browser.address == search_url('First', ['Writer'])
    open_url.assert_not_called()
    # The address of the tab was not used as a link the user copied, and the clipboard is as it was
    assert dialog.saved_count == 0 and dialog.use_button.isHidden()
    assert QtWidgets.QApplication.clipboard().text() == 'Something of mine'
    # Going on to the next song does the same
    copy(121, 'first')
    wait_for_tab(dialog, qtbot)
    assert number_of(manager, 'First') == '121' and browser.address == search_url('Second')
    assert dialog.saved_count == 1 and dialog.use_button.isHidden() and current(dialog) == 'Second'


@pytest.mark.parametrize('address', ['https://example.com/', 'https://example.com/?a=https://songselect.ccli.com/',
                                     'https://songselect.ccli.com.example.com/', ''])
def test_other_tabs_are_left_alone(dialog, browser, open_url, qtbot, address):
    """Not even when an address of SongSelect was copied before"""
    copy_text(search_url('Old'))
    browser.address = address
    dialog.search_button.click()
    wait_for_tab(dialog, qtbot)
    assert browser.address == address
    open_url.assert_called_once_with(QtCore.QUrl(search_url('First', ['Writer'])))


def test_browser_goes_away(dialog, browser, open_url, qtbot):
    dialog.search_button.click()
    browser.is_active = False
    wait_for_tab(dialog, qtbot)
    open_url.assert_called_once_with(QtCore.QUrl(search_url('First', ['Writer'])))


def test_skip_quickly(dialog, browser, open_url, qtbot):
    """Only the last search counts"""
    dialog.skip_button.click()
    dialog.skip_button.click()
    qtbot.waitUntil(lambda: browser.address == search_url('Third'), timeout=2000)
    wait_for_tab(dialog, qtbot)
    open_url.assert_not_called()


def test_copy_button_while_the_page_changes(dialog, browser, press_keys):
    dialog.search_button.click()
    dialog.lyrics_window.copy_page_button.click()
    press_keys.assert_not_called()


def test_close_while_the_page_changes(dialog, browser, open_url, qtbot):
    copy_text('Something of mine')
    address = browser.address
    dialog.search_button.click()
    dialog.done(0)
    qtbot.wait(60)
    assert browser.address == address and QtWidgets.QApplication.clipboard().text() == 'Something of mine'
    open_url.assert_not_called()
