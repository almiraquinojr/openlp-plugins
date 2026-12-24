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
The window that fills in missing CCLI numbers, from the links the user copies in the browser.
"""
import logging
import time

from PyQt5 import QtCore, QtGui, QtWidgets

from openlp.core.common.i18n import translate
from openlp.core.common.registry import Registry
from openlp.plugins.songs.lib.db import Song

from .cclinumbers import (is_same_title, other_song_with_number, read_link, save_number, search_url,
                          songs_without_number)
from .lyricswindow import LyricsWindow, lyrics_html

log = logging.getLogger(__name__)

# Browsers can put one copied link on the clipboard more than once. The repeats must not go to the next song.
REPEAT_SECONDS = 2


class CcliNumbersDialog(QtWidgets.QDialog):
    """
    Lists the songs without a CCLI number and searches SongSelect for them in the browser. When the user copies the link
    of a song there, its number is saved to the selected song.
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
        # The link that needs the user's confirmation, and the last one saved with when that was
        self._held = None
        self._last_saved = (None, 0)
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
            'SongSelectPlugin', 'Search for a song, and copy the link of the right one in your browser: right-click '
            'its title and copy the link address, or copy the address of its page. Its CCLI number is then saved to '
            'the song selected here.'), self)
        steps.setWordWrap(True)
        layout.addWidget(steps)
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
        layout.addLayout(status_layout)
        self.next_check_box = QtWidgets.QCheckBox(
            translate('SongSelectPlugin', 'Search for the &next song when a number is saved'), self)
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
        self.search_button.clicked.connect(self.search)
        self.skip_button = self.button_box.addButton(translate('SongSelectPlugin', 'S&kip Song'),
                                                     QtWidgets.QDialogButtonBox.ActionRole)
        self.skip_button.clicked.connect(self.on_skip_clicked)
        self.button_box.rejected.connect(self.reject)
        layout.addWidget(self.button_box)
        self.search_button.setDefault(True)
        self.lyrics_window.use_button.clicked.connect(self.on_use_clicked)
        self.lyrics_window.skip_button.clicked.connect(self.on_skip_clicked)
        self.lyrics_window.closed.connect(lambda: self.lyrics_check_box.setChecked(False))

    def load_songs(self):
        for song in songs_without_number(self.manager):
            # An author can be there twice, for the words and for the music
            authors = ', '.join(dict.fromkeys(author.display_name for author in song.authors))
            item = QtWidgets.QTreeWidgetItem([song.title, authors, ''])
            item.setToolTip(0, song.title)
            item.setToolTip(1, authors)
            item.setData(0, QtCore.Qt.UserRole, song.id)
            self.song_list.addTopLevelItem(item)
        has_songs = self.song_list.topLevelItemCount() > 0
        self.search_button.setEnabled(has_songs)
        self.skip_button.setEnabled(has_songs)
        if has_songs:
            self.song_list.setCurrentItem(self.song_list.topLevelItem(0))
            self.show_status(self.songs_left_text())
        else:
            self.show_status(translate('SongSelectPlugin', 'All songs have a CCLI number.'))

    def _items(self):
        return [self.song_list.topLevelItem(row) for row in range(self.song_list.topLevelItemCount())]

    def songs_left_text(self):
        count = sum(not item.text(2) for item in self._items())
        return translate('SongSelectPlugin', 'Songs without a number: {count}.').format(count=count)

    def show_status(self, text, held=None):
        """
        Show a message below the list.

        :param text: The message.
        :param held: The link that is only used if the user says so, if the message is about one.
        """
        self._held = held
        self.status_label.setText(text)
        self.use_button.setVisible(held is not None)
        self.lyrics_window.show_status(text, held is not None)
        if held is not None:
            # The user is in the browser: flash OpenLP in the taskbar
            QtWidgets.QApplication.alert(self)

    def on_song_changed(self, current, _previous):
        song = self.manager.get_object(Song, current.data(0, QtCore.Qt.UserRole)) if current else None
        if song is not None:
            self.lyrics_window.show_song(song.title, current.text(1), lyrics_html(song))
        # A link that was held was for the song selected before
        if self._held is not None:
            self.show_status(self.songs_left_text())

    def on_lyrics_toggled(self, is_checked):
        self.settings.setValue('songselect/show lyrics', is_checked)
        if is_checked:
            self.show_lyrics()
        else:
            self.lyrics_window.hide()

    def show_lyrics(self):
        """
        Show the lyrics of the selected song on top of the browser, if the user wants that.
        """
        if self.lyrics_check_box.isChecked() and self.song_list.currentItem() is not None:
            self.lyrics_window.place(self.settings.value('songselect/lyrics window'))
            self.lyrics_window.show()

    def search(self):
        """
        Search SongSelect for the selected song.
        """
        item = self.song_list.currentItem()
        if item is None:
            return
        url = search_url(item.text(0))
        if not QtGui.QDesktopServices.openUrl(QtCore.QUrl(url)):
            QtWidgets.QMessageBox.warning(
                self, self.windowTitle(),
                translate('SongSelectPlugin', 'The browser could not be opened. Go to {url} yourself: links you copy '
                                              'are still used.').format(url=url))
        self.show_lyrics()

    def select_next(self):
        """
        Select the next song without a number, from the top again after the last.

        :return: Whether there is another one.
        """
        items = self._items()
        current = self.song_list.indexOfTopLevelItem(self.song_list.currentItem())
        for item in items[current + 1:] + items[:max(current, 0)]:
            if not item.text(2):
                self.song_list.setCurrentItem(item)
                return True
        return False

    def on_skip_clicked(self):
        if self.select_next():
            self.search()

    def on_clipboard_changed(self):
        """
        Use the link that was copied, if it is one of a song on SongSelect.
        """
        link = read_link(self.clipboard.text())
        item = self.song_list.currentItem()
        if link is None or item is None:
            return
        number, saved_at = self._last_saved
        if link.ccli_number == number and time.monotonic() - saved_at < REPEAT_SECONDS:
            return
        song_id = item.data(0, QtCore.Qt.UserRole)
        song = self.manager.get_object(Song, song_id)
        other = other_song_with_number(self.manager, link.ccli_number, song_id)
        if other is not None:
            self.show_status(translate(
                'SongSelectPlugin', 'Not saved to "{title}": "{other}" has number {number} already.').format(
                    title=item.text(0), other=other.title, number=link.ccli_number), link)
        elif song is not None and not is_same_title(link.title, song.title, song.alternate_title):
            self.show_status(translate(
                'SongSelectPlugin', 'Not saved to "{title}": the link is of "{other}", number {number}.').format(
                    title=item.text(0), other=link.title or '?', number=link.ccli_number), link)
        else:
            self.use_link(link)

    def on_use_clicked(self):
        self.use_link(self._held)

    def use_link(self, link):
        """
        Save a link's number to the selected song, and go on to the next one.
        """
        item = self.song_list.currentItem()
        try:
            is_saved = save_number(self.manager, item.data(0, QtCore.Qt.UserRole), link.ccli_number)
        except Exception:
            log.exception('Could not save the CCLI number of %s', item.text(0))
            is_saved = False
        if not is_saved:
            self.show_status(translate('SongSelectPlugin', 'The number of "{title}" could not be saved.').format(
                title=item.text(0)))
            QtWidgets.QApplication.alert(self)
            return
        self._last_saved = (link.ccli_number, time.monotonic())
        self.saved_count += 1
        item.setText(2, link.ccli_number)
        self.show_status(translate('SongSelectPlugin', 'Saved {number} to "{title}".').format(
            number=link.ccli_number, title=item.text(0)) + ' ' + self.songs_left_text())
        if self.select_next() and self.next_check_box.isChecked():
            self.search()

    def done(self, result):
        self.clipboard.dataChanged.disconnect(self.on_clipboard_changed)
        if self.lyrics_window.is_placed:
            self.settings.setValue('songselect/lyrics window', self.lyrics_window.saveGeometry())
        self.lyrics_window.hide()
        super().done(result)
