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
The window that takes the place of OpenLP's own SongSelect window.
"""
import logging
from pathlib import Path

from PyQt5 import QtCore, QtGui, QtWidgets

from openlp.core.common.i18n import translate
from openlp.core.common.registry import Registry

from .downloads import DownloadFolder, import_download, is_in_library

log = logging.getLogger(__name__)

SONGSELECT_URL = 'https://songselect.ccli.com/'
SCAN_INTERVAL = 1000


def default_folder():
    """The user's Downloads folder."""
    return QtCore.QStandardPaths.writableLocation(QtCore.QStandardPaths.DownloadLocation) or str(Path.home())


class SongSelectDialog(QtWidgets.QDialog):
    """
    Opens SongSelect in the browser, lists the songs as they are downloaded, and imports the ticked ones.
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
        self.folder = DownloadFolder(self.settings.value('songselect/download folder') or default_folder())
        self.imported_count = 0
        self._shown = None
        # What the user ticked or unticked, and the files that could not be imported, by path and time
        self._ticks = {}
        self._failed = set()
        self.setup_ui()
        self.timer = QtCore.QTimer(self)
        self.timer.setInterval(SCAN_INTERVAL)
        self.timer.timeout.connect(self.refresh)
        self.refresh()
        self.timer.start()

    def setup_ui(self):
        self.setObjectName('songselect_browser_dialog')
        self.setWindowTitle(translate('SongSelectPlugin', 'CCLI SongSelect'))
        self.resize(640, 460)
        layout = QtWidgets.QVBoxLayout(self)
        steps = QtWidgets.QLabel(translate(
            'SongSelectPlugin', 'Sign in to SongSelect in your browser and download the lyrics or ChordPro of the '
            'songs you want. They appear here as soon as they are downloaded.'), self)
        steps.setWordWrap(True)
        layout.addWidget(steps)
        self.open_button = QtWidgets.QPushButton(translate('SongSelectPlugin', '&Open SongSelect in Browser'), self)
        self.open_button.clicked.connect(self.on_open_clicked)
        layout.addWidget(self.open_button, 0, QtCore.Qt.AlignLeft)
        self.song_list = QtWidgets.QTreeWidget(self)
        self.song_list.setRootIsDecorated(False)
        self.song_list.setSelectionMode(QtWidgets.QAbstractItemView.NoSelection)
        self.song_list.setHeaderLabels([translate('SongSelectPlugin', 'Song'), translate('SongSelectPlugin', 'CCLI'),
                                        translate('SongSelectPlugin', 'Status')])
        header = self.song_list.header()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(0, QtWidgets.QHeaderView.Stretch)
        header.setSectionResizeMode(1, QtWidgets.QHeaderView.ResizeToContents)
        header.setSectionResizeMode(2, QtWidgets.QHeaderView.ResizeToContents)
        self.song_list.itemChanged.connect(self.on_item_changed)
        layout.addWidget(self.song_list, 1)
        folder_layout = QtWidgets.QHBoxLayout()
        self.folder_label = QtWidgets.QLabel(self)
        self.folder_label.setTextFormat(QtCore.Qt.PlainText)
        self.folder_label.setWordWrap(True)
        folder_layout.addWidget(self.folder_label, 1)
        self.folder_button = QtWidgets.QPushButton(translate('SongSelectPlugin', 'Change &Folder...'), self)
        self.folder_button.clicked.connect(self.on_folder_clicked)
        folder_layout.addWidget(self.folder_button)
        layout.addLayout(folder_layout)
        self.button_box = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.Close, self)
        self.import_button = self.button_box.addButton(translate('SongSelectPlugin', '&Import'),
                                                       QtWidgets.QDialogButtonBox.ActionRole)
        self.import_button.clicked.connect(self.on_import_clicked)
        self.button_box.rejected.connect(self.reject)
        layout.addWidget(self.button_box)
        # Enter opens the browser until there is something to import
        self.open_button.setDefault(True)

    def refresh(self):
        """
        Show the downloads, when they changed.
        """
        try:
            downloads = self.folder.scan()
            folder_text = translate('SongSelectPlugin', 'Looking for downloads in {folder}')
        except OSError:
            downloads = []
            folder_text = translate('SongSelectPlugin', 'Cannot read {folder}. Choose the folder your browser saves '
                                                        'downloads in.')
        self.folder_label.setText(folder_text.format(folder=self.folder.folder))
        keys = [self._key(download) for download in downloads]
        if keys == self._shown:
            return
        if self._shown is not None and set(keys) - set(self._shown):
            # The user is in the browser: flash OpenLP in the taskbar
            QtWidgets.QApplication.alert(self)
        self._shown = keys
        self.show_downloads(downloads)

    @staticmethod
    def _key(download):
        return str(download.path), download.modified

    def show_downloads(self, downloads):
        """
        Fill the list. New songs are ticked; the ones OpenLP has already are not, so that importing them again is the
        user's choice.
        """
        self.song_list.blockSignals(True)
        self.song_list.clear()
        listed = set()
        for download in downloads:
            key = self._key(download)
            is_new = False
            if key in self._failed:
                status = translate('SongSelectPlugin', 'Could not be imported')
            elif is_in_library(self.manager, download.ccli_number):
                status = translate('SongSelectPlugin', 'Already in OpenLP')
            elif download.ccli_number in listed:
                status = translate('SongSelectPlugin', 'Older download')
            else:
                status = translate('SongSelectPlugin', 'New')
                is_new = True
            listed.add(download.ccli_number)
            item = QtWidgets.QTreeWidgetItem([download.title, download.ccli_number, status])
            item.setToolTip(0, str(download.path))
            item.setData(0, QtCore.Qt.UserRole, download)
            item.setFlags(QtCore.Qt.ItemIsEnabled | QtCore.Qt.ItemIsUserCheckable)
            is_ticked = self._ticks.get(key, is_new)
            item.setCheckState(0, QtCore.Qt.Checked if is_ticked else QtCore.Qt.Unchecked)
            self.song_list.addTopLevelItem(item)
        self.song_list.blockSignals(False)
        self.update_import_button()

    def ticked_downloads(self):
        items = [self.song_list.topLevelItem(row) for row in range(self.song_list.topLevelItemCount())]
        return [item.data(0, QtCore.Qt.UserRole) for item in items if item.checkState(0) == QtCore.Qt.Checked]

    def update_import_button(self):
        has_ticked = bool(self.ticked_downloads())
        self.import_button.setEnabled(has_ticked)
        (self.import_button if has_ticked else self.open_button).setDefault(True)

    def on_item_changed(self, item, _column):
        self._ticks[self._key(item.data(0, QtCore.Qt.UserRole))] = item.checkState(0) == QtCore.Qt.Checked
        self.update_import_button()

    def on_open_clicked(self):
        if not QtGui.QDesktopServices.openUrl(QtCore.QUrl(SONGSELECT_URL)):
            QtWidgets.QMessageBox.warning(
                self, self.windowTitle(),
                translate('SongSelectPlugin', 'The browser could not be opened. Go to {url} yourself: songs you '
                                              'download are still found.').format(url=SONGSELECT_URL))

    def on_folder_clicked(self):
        folder = QtWidgets.QFileDialog.getExistingDirectory(
            self, translate('SongSelectPlugin', 'Folder your browser saves downloads in'), str(self.folder.folder))
        if folder:
            self.settings.setValue('songselect/download folder', folder)
            self.folder = DownloadFolder(folder)
            self.refresh()

    def on_import_clicked(self):
        """
        Import the ticked songs. The files stay where they are.
        """
        failed = []
        for download in self.ticked_downloads():
            key = self._key(download)
            self._ticks.pop(key, None)
            if import_download(self.manager, download):
                self._failed.discard(key)
                self.imported_count += 1
            else:
                self._failed.add(key)
                failed.append(download.title)
        self._shown = None
        self.refresh()
        if failed:
            QtWidgets.QMessageBox.warning(
                self, self.windowTitle(),
                translate('SongSelectPlugin', 'These songs could not be imported:') + '\n\n' + '\n'.join(failed))

    def done(self, result):
        self.timer.stop()
        super().done(result)
