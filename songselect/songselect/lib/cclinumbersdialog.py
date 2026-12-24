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
The window that fills in missing CCLI numbers, copyrights and authors, from what the user copies in the browser.
"""
import logging
import time

from PyQt5 import QtCore, QtGui, QtWidgets

from openlp.core.common.i18n import translate
from openlp.core.common.registry import Registry
from openlp.plugins.songs.lib.db import Song

from .browserkeys import COPY_LINK, COPY_PAGE, BrowserTab, copy_in_browser
from .cclinumbers import (ALL_SONGS, WEBSITE, WITHOUT_NUMBER, WITHOUT_NUMBER_OR_COPYRIGHT, author_names, has_authors,
                          has_other_authors, is_same_title, other_song_with_number, read_link, read_page,
                          save_authors, save_details, search_url, songs_to_check)
from .lyricswindow import LyricsWindow, lyrics_html

log = logging.getLogger(__name__)

# Browsers can put one copied text on the clipboard more than once. The repeats must not go to the next song.
REPEAT_SECONDS = 2
# How long the browser gets to copy, in milliseconds
COPY_TIME = 2500


class CcliNumbersDialog(QtWidgets.QDialog):
    """
    Lists the songs without a CCLI number and searches SongSelect for them in the browser. When the user copies the link
    of a song there, its number is saved to the selected song. When the user copies the whole page of a song, its
    copyright is saved too if OpenLP has none, and the user is asked about the authors if they are different.
    """
    def __init__(self, parent, manager):
        """
        :param parent: OpenLP's main window.
        :param manager: The Songs plugin's database manager.
        """
        super().__init__(parent, QtCore.Qt.WindowSystemMenuHint | QtCore.Qt.WindowTitleHint |
                         QtCore.Qt.WindowCloseButtonHint)
        self.manager = manager
        self.settings = Registry().get('settings')
        self.saved_count = 0
        # The details that need the user's confirmation, and the authors the user is asked about
        self._held = None
        self._new_authors = None
        # The songs that were looked up, and the last text that was used with when that was
        self._done = set()
        self._last_copy = ('', 0)
        # What the browser was told to copy, until it did
        self._copying = None
        self.copy_timer = QtCore.QTimer(self)
        self.copy_timer.setSingleShot(True)
        self.copy_timer.setInterval(COPY_TIME)
        self.copy_timer.timeout.connect(self.on_nothing_copied)
        self.browser_tab = BrowserTab(self, WEBSITE)
        self.browser_tab.failed.connect(self.open_new_tab)
        self.lyrics_window = LyricsWindow(self)
        self.setup_ui()
        self.load_songs()
        self.clipboard = QtWidgets.QApplication.clipboard()
        self.clipboard.dataChanged.connect(self.on_clipboard_changed)

    def setup_ui(self):
        self.setObjectName('songselect_ccli_numbers_dialog')
        self.setWindowTitle(translate('SongSelectPlugin', 'Find Missing CCLI Numbers'))
        self.resize(680, 520)
        layout = QtWidgets.QVBoxLayout(self)
        steps = QtWidgets.QLabel(translate(
            'SongSelectPlugin', 'Search for a song, open the right one in your browser and copy the whole page: press '
            'Ctrl+A and then Ctrl+C. Its CCLI number, copyright and authors are then used for the song selected here. '
            'For only the number, copy the link of the song.'), self)
        steps.setWordWrap(True)
        layout.addWidget(steps)
        self.filter_combo_box = QtWidgets.QComboBox(self)
        self.filter_combo_box.addItem(translate('SongSelectPlugin', 'Songs without a CCLI number'), WITHOUT_NUMBER)
        self.filter_combo_box.addItem(translate('SongSelectPlugin', 'Songs without a CCLI number or copyright'),
                                      WITHOUT_NUMBER_OR_COPYRIGHT)
        self.filter_combo_box.addItem(translate('SongSelectPlugin', 'All songs'), ALL_SONGS)
        self.filter_combo_box.currentIndexChanged.connect(self.load_songs)
        layout.addWidget(self.filter_combo_box, 0, QtCore.Qt.AlignLeft)
        self.song_list = QtWidgets.QTreeWidget(self)
        self.song_list.setRootIsDecorated(False)
        self.song_list.setHeaderLabels([translate('SongSelectPlugin', 'Song'),
                                        translate('SongSelectPlugin', 'Authors'),
                                        translate('SongSelectPlugin', 'CCLI')])
        header = self.song_list.header()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(0, QtWidgets.QHeaderView.Stretch)
        header.setSectionResizeMode(1, QtWidgets.QHeaderView.Stretch)
        header.setSectionResizeMode(2, QtWidgets.QHeaderView.ResizeToContents)
        self.song_list.currentItemChanged.connect(self.on_song_changed)
        layout.addWidget(self.song_list, 1)
        status_layout = QtWidgets.QHBoxLayout()
        self.status_label = QtWidgets.QLabel(self)
        self.status_label.setTextFormat(QtCore.Qt.PlainText)
        self.status_label.setWordWrap(True)
        status_layout.addWidget(self.status_label, 1)
        self.use_button = QtWidgets.QPushButton(translate('SongSelectPlugin', '&Use It Anyway'), self)
        self.use_button.setAutoDefault(False)
        self.use_button.clicked.connect(self.on_use_clicked)
        self.use_button.hide()
        status_layout.addWidget(self.use_button)
        self.new_authors_button = QtWidgets.QPushButton(
            translate('SongSelectPlugin', "Use SongSelect's &Authors"), self)
        self.keep_authors_button = QtWidgets.QPushButton(translate('SongSelectPlugin', 'Keep &Mine'), self)
        for button, on_clicked in ((self.new_authors_button, self.on_new_authors_clicked),
                                   (self.keep_authors_button, self.on_keep_authors_clicked)):
            button.setAutoDefault(False)
            button.clicked.connect(on_clicked)
            button.hide()
            status_layout.addWidget(button)
        layout.addLayout(status_layout)
        self.next_check_box = QtWidgets.QCheckBox(
            translate('SongSelectPlugin', 'Search for the &next song when one is done'), self)
        self.next_check_box.setChecked(self.settings.value('songselect/search next song'))
        self.next_check_box.toggled.connect(
            lambda is_checked: self.settings.setValue('songselect/search next song', is_checked))
        layout.addWidget(self.next_check_box)
        self.lyrics_check_box = QtWidgets.QCheckBox(
            translate('SongSelectPlugin', 'Show the &lyrics on top of the browser'), self)
        self.lyrics_check_box.setChecked(self.settings.value('songselect/show lyrics'))
        self.lyrics_check_box.toggled.connect(self.on_lyrics_toggled)
        layout.addWidget(self.lyrics_check_box)
        self.button_box = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.Close, self)
        self.search_button = self.button_box.addButton(translate('SongSelectPlugin', '&Search in Browser'),
                                                       QtWidgets.QDialogButtonBox.ActionRole)
        self.search_button.clicked.connect(lambda: self.search())
        self.title_button = self.button_box.addButton(translate('SongSelectPlugin', 'Search &Title Only'),
                                                      QtWidgets.QDialogButtonBox.ActionRole)
        self.title_button.clicked.connect(lambda: self.search(title_only=True))
        self.skip_button = self.button_box.addButton(translate('SongSelectPlugin', 'S&kip Song'),
                                                     QtWidgets.QDialogButtonBox.ActionRole)
        self.skip_button.clicked.connect(self.on_skip_clicked)
        self.button_box.rejected.connect(self.reject)
        layout.addWidget(self.button_box)
        self.search_button.setDefault(True)
        self.lyrics_window.use_button.clicked.connect(self.on_use_clicked)
        self.lyrics_window.new_authors_button.clicked.connect(self.on_new_authors_clicked)
        self.lyrics_window.keep_authors_button.clicked.connect(self.on_keep_authors_clicked)
        self.lyrics_window.copy_page_button.clicked.connect(lambda: self.copy_in_browser(COPY_PAGE))
        self.lyrics_window.copy_link_button.clicked.connect(lambda: self.copy_in_browser(COPY_LINK))
        self.lyrics_window.title_button.clicked.connect(lambda: self.search(title_only=True))
        self.lyrics_window.skip_button.clicked.connect(self.on_skip_clicked)
        self.lyrics_window.closed.connect(self.on_lyrics_closed)

    def load_songs(self):
        self.song_list.blockSignals(True)
        self.song_list.clear()
        for song in songs_to_check(self.manager, self.filter_combo_box.currentData()):
            item = QtWidgets.QTreeWidgetItem()
            item.setData(0, QtCore.Qt.UserRole, song.id)
            self.show_song(item, song)
            self.song_list.addTopLevelItem(item)
        self.song_list.blockSignals(False)
        has_songs = self.song_list.topLevelItemCount() > 0
        self.search_button.setEnabled(has_songs)
        self.title_button.setEnabled(has_songs)
        self.skip_button.setEnabled(has_songs)
        if has_songs:
            items = self._items()
            self.song_list.setCurrentItem(next((item for item in items if not self._is_done(item)), items[0]))
            self.show_status(self.songs_left_text())
        else:
            self.lyrics_window.hide()
            self.show_status(translate('SongSelectPlugin', 'There are no such songs.'))

    @staticmethod
    def show_song(item, song):
        """
        Show a song's details in its row.
        """
        for column, text in enumerate((song.title, ', '.join(author_names(song)), song.ccli_number or '')):
            item.setText(column, text)
            item.setToolTip(column, text)

    def _items(self):
        return [self.song_list.topLevelItem(row) for row in range(self.song_list.topLevelItemCount())]

    def _is_done(self, item):
        return item.data(0, QtCore.Qt.UserRole) in self._done

    def _current_song(self):
        item = self.song_list.currentItem()
        return self.manager.get_object(Song, item.data(0, QtCore.Qt.UserRole)) if item else None

    def songs_left_text(self):
        count = sum(not self._is_done(item) for item in self._items())
        return translate('SongSelectPlugin', 'Songs left: {count}.').format(count=count)

    def show_status(self, text, held=None, new_authors=None):
        """
        Show a message below the list.

        :param text: The message.
        :param held: The details that are only used if the user says so, if the message is about those.
        :param new_authors: The authors that are only used if the user says so, if the message is about those.
        """
        self._held = held
        self._new_authors = new_authors
        self.status_label.setText(text)
        self.use_button.setVisible(held is not None)
        self.new_authors_button.setVisible(new_authors is not None)
        self.keep_authors_button.setVisible(new_authors is not None)
        self.lyrics_window.show_status(text, held is not None, new_authors is not None)
        if held is not None or new_authors is not None:
            # The user is in the browser: flash OpenLP in the taskbar
            QtWidgets.QApplication.alert(self)

    @staticmethod
    def missing_text(song):
        """
        What a song does not have yet of the details that SongSelect has.
        """
        missing = []
        if not (song.ccli_number or '').strip():
            missing.append(translate('SongSelectPlugin', 'CCLI number'))
        if not (song.copyright or '').strip():
            missing.append(translate('SongSelectPlugin', 'copyright'))
        if not has_authors(song):
            missing.append(translate('SongSelectPlugin', 'authors'))
        if not missing:
            return translate('SongSelectPlugin', 'Nothing is missing')
        return translate('SongSelectPlugin', 'Missing: {details}').format(details=', '.join(missing))

    def on_song_changed(self, _current, _previous):
        song = self._current_song()
        if song is not None:
            self.lyrics_window.show_song(song.title, ', '.join(author_names(song)), self.missing_text(song),
                                         lyrics_html(song))
        # What was asked was about the song selected before
        if self._held is not None or self._new_authors is not None:
            self.show_status(self.songs_left_text())

    def on_lyrics_toggled(self, is_checked):
        self.settings.setValue('songselect/show lyrics', is_checked)
        if is_checked:
            self.show_lyrics()
        else:
            self.lyrics_window.hide()

    def on_lyrics_closed(self):
        """
        Keep the lyrics away until this window is opened again. Only the check box turns them off for good.
        """
        self.lyrics_check_box.blockSignals(True)
        self.lyrics_check_box.setChecked(False)
        self.lyrics_check_box.blockSignals(False)
        self.lyrics_window.hide()

    def show_lyrics(self):
        """
        Show the lyrics of the selected song on top of the browser, if the user wants that.
        """
        if self.lyrics_check_box.isChecked() and self.song_list.currentItem() is not None:
            self.lyrics_window.place(self.settings.value('songselect/lyrics window'))
            self.lyrics_window.show()

    def search(self, title_only=False):
        """
        Search SongSelect for the selected song.

        :param title_only: Leave out the authors, for when they are wrong: SongSelect does not show the song then.
        """
        item = self.song_list.currentItem()
        if item is None:
            return
        song = self._current_song()
        url = search_url(item.text(0), author_names(song) if song and not title_only else ())
        if not self.browser_tab.open(url):
            self.open_new_tab(url)
        self.show_lyrics()

    def open_new_tab(self, url):
        """
        Open a page in a new tab, for when SongSelect is not in the one that is open.
        """
        if not QtGui.QDesktopServices.openUrl(QtCore.QUrl(url)):
            QtWidgets.QMessageBox.warning(
                self, self.windowTitle(),
                translate('SongSelectPlugin', 'The browser could not be opened. Go to {url} yourself: what you '
                                              'copy is still used.').format(url=url))

    def select_next(self):
        """
        Select the next song that is not done, from the top again after the last.

        :return: Whether there is another one.
        """
        items = self._items()
        current = self.song_list.indexOfTopLevelItem(self.song_list.currentItem())
        for item in items[current + 1:] + items[:max(current, 0)]:
            if not self._is_done(item):
                self.song_list.setCurrentItem(item)
                return True
        return False

    def on_skip_clicked(self):
        if self.select_next():
            self.search()

    def copy_in_browser(self, what):
        """
        Copy in the browser for the user. What it copies is then used as if the user did it.

        :param what: COPY_PAGE or COPY_LINK.
        """
        if self.browser_tab.is_busy:
            # The page is about to change
            return
        if copy_in_browser(what):
            self._copying = what
            self.copy_timer.start()
        else:
            self.show_status(translate('SongSelectPlugin', 'Click on the page in your browser first, and try again.'))

    def on_nothing_copied(self):
        self._copying = None
        self.show_status(translate('SongSelectPlugin', 'No song was copied. Open the page of the song, click on an '
                                                       'empty part of it, and try again.'))

    def on_clipboard_changed(self):
        """
        Use what was copied, if it is the link or the page of a song on SongSelect.
        """
        if self.browser_tab.is_busy:
            # That was not the user
            return
        text = self.clipboard.text()
        details = read_link(text) or read_page(text)
        item = self.song_list.currentItem()
        if details is None or item is None:
            return
        if self._copying == COPY_PAGE and read_link(text):
            # The address bar was active, and not the page: the timer tells the user
            return
        self._copying = None
        self.copy_timer.stop()
        last_text, copied_at = self._last_copy
        self._last_copy = (text, time.monotonic())
        if text == last_text and time.monotonic() - copied_at < REPEAT_SECONDS:
            return
        problem = self.find_problem(item, details)
        if problem:
            self.show_status(translate('SongSelectPlugin', 'Not saved to "{title}": {problem}').format(
                title=item.text(0), problem=problem), held=details)
        else:
            self.use_details(details)

    def find_problem(self, item, details):
        """
        Why these details may be of another song than the selected one, or None.
        """
        song = self._current_song()
        old_number = (song.ccli_number or '').strip() if song else ''
        if song is None or old_number == details.ccli_number:
            return None
        other = other_song_with_number(self.manager, details.ccli_number, song.id)
        if other is not None:
            return translate('SongSelectPlugin', '"{other}" has number {number} already.').format(
                other=other.title, number=details.ccli_number)
        # A number that was saved just now can be corrected
        if old_number and not self._is_done(item):
            return translate('SongSelectPlugin', 'it has number {old}, and you copied number {number}.').format(
                old=old_number, number=details.ccli_number)
        if not is_same_title(details.title, song.title, song.alternate_title):
            return translate('SongSelectPlugin', 'you copied "{other}", number {number}.').format(
                other=details.title or '?', number=details.ccli_number)
        return None

    def on_use_clicked(self):
        self.use_details(self._held)

    def use_details(self, details):
        """
        Save the details to the selected song. Go on to the next one, or ask about the authors first.
        """
        item = self.song_list.currentItem()
        if not self._save(item, save_details, details):
            return
        self._done.add(item.data(0, QtCore.Qt.UserRole))
        song = self._current_song()
        self.show_song(item, song)
        self.lyrics_window.show_details(item.text(1), self.missing_text(song))
        if has_other_authors(song, details.authors):
            self.show_status(translate(
                'SongSelectPlugin', 'Saved {number} to "{title}". Its authors are different.\nYours: {yours}\n'
                'SongSelect: {theirs}').format(number=details.ccli_number, title=song.title, yours=item.text(1),
                                               theirs=', '.join(details.authors)), new_authors=details.authors)
        else:
            self.go_on(translate('SongSelectPlugin', 'Saved {number} to "{title}".').format(
                number=details.ccli_number, title=song.title))

    def on_new_authors_clicked(self):
        item = self.song_list.currentItem()
        if self._save(item, save_authors, self._new_authors):
            self.show_song(item, self._current_song())
            self.go_on(translate('SongSelectPlugin', 'Changed the authors of "{title}".').format(title=item.text(0)))

    def on_keep_authors_clicked(self):
        self.go_on(translate('SongSelectPlugin', 'Kept the authors of "{title}".').format(
            title=self.song_list.currentItem().text(0)))

    def _save(self, item, save, value):
        """
        Save something to a song, and tell the user if that does not work.

        :param save: The function that saves it.
        :return: Whether it was saved.
        """
        try:
            is_saved = save(self.manager, item.data(0, QtCore.Qt.UserRole), value)
        except Exception:
            log.exception('Could not save the details of %s', item.text(0))
            is_saved = False
        if is_saved:
            self.saved_count += 1
        else:
            self.show_status(translate('SongSelectPlugin', '"{title}" could not be saved.').format(title=item.text(0)))
            QtWidgets.QApplication.alert(self)
        return is_saved

    def go_on(self, text):
        """
        Go on to the next song.

        :param text: What happened to this one.
        """
        self.show_status(text + ' ' + self.songs_left_text())
        if self.select_next() and self.next_check_box.isChecked():
            self.search()

    def done(self, result):
        self.copy_timer.stop()
        self.clipboard.dataChanged.disconnect(self.on_clipboard_changed)
        self.browser_tab.cancel()
        if self.lyrics_window.is_placed:
            self.settings.setValue('songselect/lyrics window', self.lyrics_window.saveGeometry())
        self.lyrics_window.hide()
        super().done(result)
