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
The small window with a song's lyrics that stays on top of the browser, to compare them with a song on SongSelect.
"""
import html
import re

from PyQt5 import QtCore, QtGui, QtWidgets

from openlp.core.common.i18n import translate
from openlp.core.display.render import remove_tags
from openlp.plugins.songs.lib import VerseType
from openlp.plugins.songs.lib.openlyricsxml import SongXML

from .browserkeys import IS_SUPPORTED, keep_inactive

# Where a verse is split over slides: [---], or [--}{--] for a split that is only used when needed
SLIDE_SPLIT = re.compile(r'\s*\[--(?:-|\}\{--)\]\s*')
MARGIN = 24


def lyrics_html(song):
    """
    A song's lyrics as HTML, with the name of each verse above it.

    :param song: The OpenLP song.
    """
    verses = []
    for attributes, text in SongXML().get_verses(song.lyrics):
        name = '{name} {label}'.format(name=VerseType.translated_name(attributes.get('type') or 'o'),
                                       label=attributes.get('label') or '').strip()
        text = remove_tags(SLIDE_SPLIT.sub('\n', text), can_remove_chords=True).strip()
        verses.append('<p><b>{name}</b><br>{text}</p>'.format(name=html.escape(name),
                                                              text=html.escape(text).replace('\n', '<br>')))
    return ''.join(verses)


class LyricsWindow(QtWidgets.QWidget):
    """
    Shows a song on top of all other windows. It never takes the keyboard, so the browser stays the active window.
    """
    # The user closed the window
    closed = QtCore.pyqtSignal()

    def __init__(self, parent):
        super().__init__(parent, QtCore.Qt.Tool | QtCore.Qt.WindowStaysOnTopHint |
                         QtCore.Qt.WindowDoesNotAcceptFocus | QtCore.Qt.WindowTitleHint |
                         QtCore.Qt.WindowCloseButtonHint | QtCore.Qt.CustomizeWindowHint)
        self.setObjectName('songselect_lyrics_window')
        self.setAttribute(QtCore.Qt.WA_ShowWithoutActivating)
        # macOS hides such windows when another application is active
        self.setAttribute(QtCore.Qt.WA_MacAlwaysShowToolWindow)
        self._is_placed = False
        self.resize(320, 460)
        layout = QtWidgets.QVBoxLayout(self)
        self.authors_label = QtWidgets.QLabel(self)
        self.authors_label.setTextFormat(QtCore.Qt.PlainText)
        self.authors_label.setWordWrap(True)
        layout.addWidget(self.authors_label)
        self.missing_label = QtWidgets.QLabel(self)
        self.missing_label.setTextFormat(QtCore.Qt.PlainText)
        self.missing_label.setWordWrap(True)
        font = self.missing_label.font()
        font.setBold(True)
        self.missing_label.setFont(font)
        layout.addWidget(self.missing_label)
        self.lyrics_edit = QtWidgets.QTextEdit(self)
        self.lyrics_edit.setReadOnly(True)
        layout.addWidget(self.lyrics_edit, 1)
        self.status_label = QtWidgets.QLabel(self)
        self.status_label.setTextFormat(QtCore.Qt.PlainText)
        self.status_label.setWordWrap(True)
        layout.addWidget(self.status_label)
        copy_buttons = QtWidgets.QHBoxLayout()
        copy_buttons.addStretch(1)
        self.copy_page_button = QtWidgets.QPushButton(translate('SongSelectPlugin', 'Copy Page'), self)
        self.copy_page_button.setToolTip(translate(
            'SongSelectPlugin', "Use the number, copyright and authors on the song's page that is open in the browser"))
        self.copy_link_button = QtWidgets.QPushButton(translate('SongSelectPlugin', 'Copy Link'), self)
        self.copy_link_button.setToolTip(translate(
            'SongSelectPlugin', "Use only the number of the song's page that is open in the browser"))
        for button in (self.copy_page_button, self.copy_link_button):
            button.setVisible(IS_SUPPORTED)
            copy_buttons.addWidget(button)
        layout.addLayout(copy_buttons)
        buttons = QtWidgets.QHBoxLayout()
        buttons.addStretch(1)
        self.use_button = QtWidgets.QPushButton(translate('SongSelectPlugin', 'Use It Anyway'), self)
        self.use_button.hide()
        buttons.addWidget(self.use_button)
        self.new_authors_button = QtWidgets.QPushButton(translate('SongSelectPlugin', "Use SongSelect's Authors"), self)
        self.new_authors_button.hide()
        buttons.addWidget(self.new_authors_button)
        self.keep_authors_button = QtWidgets.QPushButton(translate('SongSelectPlugin', 'Keep Mine'), self)
        self.keep_authors_button.hide()
        buttons.addWidget(self.keep_authors_button)
        self.title_button = QtWidgets.QPushButton(translate('SongSelectPlugin', 'Title Only'), self)
        self.title_button.setToolTip(translate('SongSelectPlugin', 'Search again without the authors'))
        buttons.addWidget(self.title_button)
        self.skip_button = QtWidgets.QPushButton(translate('SongSelectPlugin', 'Skip Song'), self)
        buttons.addWidget(self.skip_button)
        layout.addLayout(buttons)

    def show_song(self, title, authors, missing, lyrics):
        """
        Show another song.

        :param lyrics: The lyrics as HTML.
        """
        self.setWindowTitle(title)
        self.show_details(authors, missing)
        self.lyrics_edit.setHtml(lyrics)

    def show_details(self, authors, missing):
        """
        Show the details of the song above its lyrics.

        :param authors: The names of its authors.
        :param missing: Which details it does not have.
        """
        self.authors_label.setText(authors)
        self.authors_label.setVisible(bool(authors))
        self.missing_label.setText(missing)

    def show_status(self, text, needs_confirmation, asks_authors):
        """
        Show a message below the lyrics.

        :param needs_confirmation: Whether the user has to confirm that the right song was copied.
        :param asks_authors: Whether the user has to choose between two lists of authors.
        """
        size = self.size()
        self.status_label.setText(text)
        buttons = {self.use_button: needs_confirmation, self.new_authors_button: asks_authors,
                   self.keep_authors_button: asks_authors, self.copy_page_button: IS_SUPPORTED and not asks_authors,
                   self.copy_link_button: IS_SUPPORTED and not asks_authors, self.title_button: not asks_authors,
                   self.skip_button: not asks_authors}
        # First hide, then show: the window grows at once to fit all buttons that are visible, and stays that wide
        for button, is_visible in sorted(buttons.items(), key=lambda item: item[1]):
            button.setVisible(is_visible)
        self.layout().activate()
        if self.isVisible() and self.size() != size:
            self.keep_on_screen()

    def keep_on_screen(self):
        """
        Move the window back if it has grown over the right or bottom edge of its screen.
        """
        area = self.screen().availableGeometry()
        frame = self.frameGeometry()
        self.move(max(area.left(), min(frame.left(), area.right() + 1 - frame.width())),
                  max(area.top(), min(frame.top(), area.bottom() + 1 - frame.height())))

    def place(self, geometry):
        """
        Put the window where it was the last time, or else in the bottom right corner of the screen OpenLP is on.

        :param geometry: What :meth:`saveGeometry` gave then, or empty.
        """
        if self._is_placed:
            return
        self._is_placed = True
        if geometry and self.restoreGeometry(geometry):
            return
        screen = self.parentWidget().screen() or QtGui.QGuiApplication.primaryScreen()
        corner = screen.availableGeometry().bottomRight() - QtCore.QPoint(MARGIN, MARGIN)
        frame = self.frameGeometry()
        frame.moveBottomRight(corner)
        self.move(frame.topLeft())

    @property
    def is_placed(self):
        """Whether the window has been shown, so that its place is worth remembering."""
        return self._is_placed

    def showEvent(self, event):
        super().showEvent(event)
        keep_inactive(int(self.winId()))

    def closeEvent(self, event):
        super().closeEvent(event)
        if event.spontaneous():
            self.closed.emit()
