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
The settings tab for the SongSync community plugin.
"""
from PyQt5 import QtWidgets

from openlp.core.common.i18n import translate
from openlp.core.lib.settingstab import SettingsTab


class SongSyncTab(SettingsTab):
    """
    Lets the user set the sync server URL and API token.
    """
    def setup_ui(self):
        self.setObjectName('SongSyncTab')
        super(SongSyncTab, self).setup_ui()
        self.server_group_box = QtWidgets.QGroupBox(self.left_column)
        self.server_group_box.setObjectName('server_group_box')
        self.server_layout = QtWidgets.QFormLayout(self.server_group_box)
        self.server_url_label = QtWidgets.QLabel(self.server_group_box)
        self.server_url_edit = QtWidgets.QLineEdit(self.server_group_box)
        self.server_url_edit.setObjectName('server_url_edit')
        self.server_layout.addRow(self.server_url_label, self.server_url_edit)
        self.api_token_label = QtWidgets.QLabel(self.server_group_box)
        self.api_token_edit = QtWidgets.QLineEdit(self.server_group_box)
        self.api_token_edit.setObjectName('api_token_edit')
        self.api_token_edit.setEchoMode(QtWidgets.QLineEdit.Password)
        self.server_layout.addRow(self.api_token_label, self.api_token_edit)
        self.last_sync_label = QtWidgets.QLabel(self.server_group_box)
        self.last_sync_value = QtWidgets.QLabel(self.server_group_box)
        self.last_sync_value.setObjectName('last_sync_value')
        self.server_layout.addRow(self.last_sync_label, self.last_sync_value)
        self.left_layout.addWidget(self.server_group_box)
        self.left_layout.addStretch()
        self.right_layout.addStretch()

    def retranslate_ui(self):
        self.server_group_box.setTitle(translate('SongSyncPlugin.SongSyncTab', 'Sync Server'))
        self.server_url_label.setText(translate('SongSyncPlugin.SongSyncTab', 'Server URL:'))
        self.server_url_edit.setPlaceholderText('https://songs.example.org')
        self.api_token_label.setText(translate('SongSyncPlugin.SongSyncTab', 'API token:'))
        self.last_sync_label.setText(translate('SongSyncPlugin.SongSyncTab', 'Last sync:'))

    def load(self):
        self.server_url_edit.setText(self.settings.value('songsync/server url'))
        self.api_token_edit.setText(self.settings.value('songsync/api token'))
        last_sync = self.settings.value('songsync/last sync')
        self.last_sync_value.setText(last_sync or translate('SongSyncPlugin.SongSyncTab', 'Never'))

    def save(self):
        self.settings.setValue('songsync/server url', self.server_url_edit.text().strip())
        self.settings.setValue('songsync/api token', self.api_token_edit.text().strip())
