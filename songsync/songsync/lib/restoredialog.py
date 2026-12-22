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
The window for bringing back songs deleted on any computer.
"""
from datetime import datetime

import qtawesome as qta
from PyQt5 import QtCore, QtGui, QtWidgets

from openlp.core.common.i18n import translate
from openlp.core.lib.ui import critical_error_message_box

from .reportdialog import format_time
from .sync import SyncError


def _deleted_at(song):
    """When the server recorded a song's deletion, in local time, or None."""
    try:
        return datetime.fromisoformat(song.get('received_at') or '').astimezone().replace(tzinfo=None)
    except ValueError:
        return None


class RestoreDialog(QtWidgets.QDialog):
    """
    Lists songs deleted on the server and restores the selected ones with ``restore(song)``, which raises
    :class:`~.sync.SyncError` when it cannot.
    """
    def __init__(self, parent, songs, restore):
        super().__init__(parent)
        self.songs = list(songs)
        self.restore = restore
        self.restored = []
        self.setObjectName('RestoreDialog')
        self.setWindowFlags(self.windowFlags() & ~QtCore.Qt.WindowContextHelpButtonHint)
        self.setWindowTitle(translate('SongSyncPlugin.RestoreDialog', 'Restore Deleted Songs'))
        self.resize(720, 460)
        layout = QtWidgets.QVBoxLayout(self)
        self.info_label = QtWidgets.QLabel(translate(
            'SongSyncPlugin.RestoreDialog', 'Songs deleted on any computer. A restored song comes back here now, and '
            'on the other computers at their next sync.'), self)
        self.info_label.setWordWrap(True)
        layout.addWidget(self.info_label)

        self.song_tree = QtWidgets.QTreeWidget(self)
        self.song_tree.setObjectName('song_tree')
        self.song_tree.setRootIsDecorated(False)
        self.song_tree.setUniformRowHeights(True)
        self.song_tree.setSelectionMode(QtWidgets.QAbstractItemView.ExtendedSelection)
        self.song_tree.setHeaderLabels([translate('SongSyncPlugin.RestoreDialog', 'Song'),
                                        translate('SongSyncPlugin.RestoreDialog', 'Deleted by'),
                                        translate('SongSyncPlugin.RestoreDialog', 'Deleted')])
        # Same reasoning as the sync log: match the labels' font on scaled Windows screens.
        label_font = QtWidgets.QApplication.font(self.info_label)
        self.song_tree.setFont(label_font)
        self.song_tree.header().setFont(label_font)
        self.song_tree.header().setMinimumHeight(QtGui.QFontMetrics(label_font).height() + 10)
        header = self.song_tree.header()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(0, QtWidgets.QHeaderView.Stretch)
        self.song_tree.setColumnWidth(1, 140)
        self.song_tree.setColumnWidth(2, 130)
        layout.addWidget(self.song_tree, 1)

        self.button_box = QtWidgets.QDialogButtonBox(self)
        self.restore_button = self.button_box.addButton(translate('SongSyncPlugin.RestoreDialog', 'Restore'),
                                                        QtWidgets.QDialogButtonBox.ActionRole)
        self.restore_button.setIcon(qta.icon('mdi.restore', color='#5aa2ea'))
        self.restore_button.setDefault(True)
        self.restore_button.clicked.connect(self.restore_selected)
        self.close_button = self.button_box.addButton(QtWidgets.QDialogButtonBox.Close)
        self.close_button.clicked.connect(self.accept)
        layout.addWidget(self.button_box)

        self.song_tree.itemSelectionChanged.connect(self.update_buttons)
        self.show_songs()

    def show_songs(self):
        self.song_tree.clear()
        for song in self.songs:
            item = QtWidgets.QTreeWidgetItem([song.get('title') or '', song.get('pushed_by') or '',
                                              format_time(_deleted_at(song))])
            item.setData(0, QtCore.Qt.UserRole, song['uuid'])
            self.song_tree.addTopLevelItem(item)
        if not self.songs:
            item = QtWidgets.QTreeWidgetItem([translate('SongSyncPlugin.RestoreDialog', 'No deleted songs.')])
            item.setFlags(QtCore.Qt.ItemIsEnabled)
            self.song_tree.addTopLevelItem(item)
        self.update_buttons()

    def selected_songs(self):
        uuids = {item.data(0, QtCore.Qt.UserRole) for item in self.song_tree.selectedItems()}
        return [song for song in self.songs if song['uuid'] in uuids]

    def update_buttons(self):
        self.restore_button.setEnabled(bool(self.selected_songs()))

    def restore_selected(self):
        errors = []
        for song in self.selected_songs():
            try:
                self.restore(song)
            except SyncError as error:
                errors.append(str(error))
                continue
            self.restored.append(song)
            self.songs.remove(song)
        self.show_songs()
        if errors:
            critical_error_message_box(translate('SongSyncPlugin.RestoreDialog', 'Could Not Restore'),
                                       '\n'.join(errors), self)
