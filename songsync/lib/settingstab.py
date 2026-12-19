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
import socket

from PyQt5 import QtWidgets

from openlp.core.common.i18n import translate
from openlp.core.lib.settingstab import SettingsTab


class SongSyncTab(SettingsTab):
    """
    Lets the user set this computer's name, the sync server URL and the API token, and turn the checks when OpenLP
    starts and closes on or off.
    """
    def setup_ui(self):
        self.setObjectName('SongSyncTab')
        super(SongSyncTab, self).setup_ui()
        self.server_group_box = QtWidgets.QGroupBox(self.left_column)
        self.server_group_box.setObjectName('server_group_box')
        self.server_layout = QtWidgets.QFormLayout(self.server_group_box)
        self.instance_name_label = QtWidgets.QLabel(self.server_group_box)
        self.instance_name_edit = QtWidgets.QLineEdit(self.server_group_box)
        self.instance_name_edit.setObjectName('instance_name_edit')
        self.instance_name_edit.setMaxLength(100)
        self.server_layout.addRow(self.instance_name_label, self.instance_name_edit)
        self.instance_name_hint = QtWidgets.QLabel(self.server_group_box)
        self.instance_name_hint.setObjectName('instance_name_hint')
        self.instance_name_hint.setWordWrap(True)
        self.server_layout.addRow('', self.instance_name_hint)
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
        self.auto_group_box = QtWidgets.QGroupBox(self.left_column)
        self.auto_group_box.setObjectName('auto_group_box')
        self.auto_layout = QtWidgets.QVBoxLayout(self.auto_group_box)
        self.check_on_start_check_box = QtWidgets.QCheckBox(self.auto_group_box)
        self.check_on_start_check_box.setObjectName('check_on_start_check_box')
        self.auto_layout.addWidget(self.check_on_start_check_box)
        self.check_on_close_check_box = QtWidgets.QCheckBox(self.auto_group_box)
        self.check_on_close_check_box.setObjectName('check_on_close_check_box')
        self.auto_layout.addWidget(self.check_on_close_check_box)
        self.left_layout.addWidget(self.auto_group_box)
        self.left_layout.addStretch()
        self.right_layout.addStretch()

    def retranslate_ui(self):
        self.server_group_box.setTitle(translate('SongSyncPlugin.SongSyncTab', 'Sync Server'))
        self.instance_name_label.setText(translate('SongSyncPlugin.SongSyncTab', 'This computer:'))
        self.instance_name_edit.setPlaceholderText(socket.gethostname())
        self.instance_name_hint.setText(translate('SongSyncPlugin.SongSyncTab',
                                                  'A name such as Church, Home or Office. The server and other '
                                                  'computers show it next to the songs this computer sends.'))
        self.server_url_label.setText(translate('SongSyncPlugin.SongSyncTab', 'Server URL:'))
        self.server_url_edit.setPlaceholderText('https://songs.example.org')
        self.api_token_label.setText(translate('SongSyncPlugin.SongSyncTab', 'API token:'))
        self.last_sync_label.setText(translate('SongSyncPlugin.SongSyncTab', 'Last sync:'))
        self.auto_group_box.setTitle(translate('SongSyncPlugin.SongSyncTab', 'Automatic Checks'))
        self.check_on_start_check_box.setText(translate('SongSyncPlugin.SongSyncTab',
                                                        'When OpenLP starts, offer to sync changes from the server'))
        self.check_on_close_check_box.setText(translate('SongSyncPlugin.SongSyncTab',
                                                        'When OpenLP closes, offer to sync changes from here or the '
                                                        'server'))

    def load(self):
        self.instance_name_edit.setText(self.settings.value('songsync/instance name'))
        self.server_url_edit.setText(self.settings.value('songsync/server url'))
        self.api_token_edit.setText(self.settings.value('songsync/api token'))
        last_sync = self.settings.value('songsync/last sync')
        self.last_sync_value.setText(last_sync or translate('SongSyncPlugin.SongSyncTab', 'Never'))
        self.check_on_start_check_box.setChecked(self.settings.value('songsync/check on start'))
        self.check_on_close_check_box.setChecked(self.settings.value('songsync/check on close'))

    def save(self):
        self.settings.setValue('songsync/instance name', self.instance_name_edit.text().strip())
        self.settings.setValue('songsync/server url', self.server_url_edit.text().strip())
        self.settings.setValue('songsync/api token', self.api_token_edit.text().strip())
        self.settings.setValue('songsync/check on start', self.check_on_start_check_box.isChecked())
        self.settings.setValue('songsync/check on close', self.check_on_close_check_box.isChecked())
