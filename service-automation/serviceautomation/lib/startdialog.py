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
The window to choose when an item starts.
"""
from datetime import datetime, timedelta

from PyQt5 import QtCore, QtWidgets

from openlp.core.common.i18n import translate
from openlp.core.lib.ui import create_button_box

from .ending import get_start, set_start
from .schedule import next_moment

# The time that is proposed is a multiple of this, in minutes
STEP = 5


class StartDialog(QtWidgets.QDialog):
    """
    Lets the user choose the time for one item.
    """
    def __init__(self, parent, item):
        """
        :param parent: The parent window.
        :param item: The ``ServiceItem``.
        """
        super().__init__(parent, QtCore.Qt.WindowSystemMenuHint | QtCore.Qt.WindowTitleHint |
                         QtCore.Qt.WindowCloseButtonHint)
        self.item = item
        self.setObjectName('start_dialog')
        self.setWindowTitle(translate('ServiceAutomationPlugin', 'Start "{title}"').format(
            title=item.get_display_title()))
        self.setMinimumWidth(360)
        self.main_layout = QtWidgets.QVBoxLayout(self)
        self.check_box = QtWidgets.QCheckBox(translate('ServiceAutomationPlugin', 'Start by itself at:'), self)
        self.time_edit = QtWidgets.QTimeEdit(self)
        self.time_edit.setDisplayFormat(QtCore.QLocale.system().timeFormat(QtCore.QLocale.ShortFormat))
        row = QtWidgets.QHBoxLayout()
        row.addWidget(self.check_box)
        row.addWidget(self.time_edit)
        row.addStretch()
        self.main_layout.addLayout(row)
        self.hint_label = QtWidgets.QLabel(self)
        self.hint_label.setWordWrap(True)
        self.main_layout.addWidget(self.hint_label)
        self.main_layout.addStretch()
        self.button_box = create_button_box(self, 'button_box', ['cancel', 'ok'])
        self.main_layout.addWidget(self.button_box)
        start = get_start(item)
        if start is None:
            now = datetime.now()
            proposal = now + timedelta(minutes=STEP - now.minute % STEP)
            start = proposal.strftime('%H:%M')
        self.time_edit.setTime(QtCore.QTime.fromString(start, 'HH:mm'))
        self.check_box.setChecked(get_start(item) is not None)
        self.time_edit.setEnabled(self.check_box.isChecked())
        self.check_box.toggled.connect(self.time_edit.setEnabled)
        self.check_box.toggled.connect(self.show_hint)
        self.time_edit.timeChanged.connect(self.show_hint)
        self.show_hint()

    def chosen_time(self):
        """
        :return: The time, such as '09:55', or None.
        """
        return self.time_edit.time().toString('HH:mm') if self.check_box.isChecked() else None

    def show_hint(self):
        """
        Say how long it takes, so that a time that is over for today stands out.
        """
        if not self.check_box.isChecked():
            self.hint_label.setText('')
            return
        now = datetime.now()
        minutes = int((next_moment(self.chosen_time(), now) - now).total_seconds()) // 60
        self.hint_label.setText(translate(
            'ServiceAutomationPlugin', 'That is in {hours} h {minutes} min. OpenLP has to be open with this service.'
        ).format(hours=minutes // 60, minutes=minutes % 60))

    def accept(self):
        """
        Keep the choice.
        """
        set_start(self.item, self.chosen_time())
        super().accept()
