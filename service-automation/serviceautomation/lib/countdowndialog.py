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
The window to make or change a countdown.
"""
from datetime import datetime

from PyQt5 import QtCore, QtWidgets

from openlp.core.common.i18n import UiStrings, translate
from openlp.core.lib.ui import create_button_box

from .clock import propose_time
from .countdown import MAX_SECONDS, Countdown

DEFAULT_SECONDS = 5 * 60


class CountdownDialog(QtWidgets.QDialog):
    """
    Lets the user choose the text, the time and the theme.
    """
    def __init__(self, parent, themes, countdown=None, theme=None):
        """
        :param parent: The parent window.
        :param themes: The names of all themes.
        :param countdown: The ``Countdown`` to change, or None for a new one.
        :param theme: The name of its theme, or None.
        """
        super().__init__(parent, QtCore.Qt.WindowSystemMenuHint | QtCore.Qt.WindowTitleHint |
                         QtCore.Qt.WindowCloseButtonHint)
        self.setObjectName('countdown_dialog')
        self.setWindowTitle(translate('ServiceAutomationPlugin', 'Countdown'))
        self.setMinimumWidth(360)
        if countdown is None:
            countdown = Countdown(translate('ServiceAutomationPlugin', 'We start in'),
                                  until=propose_time(datetime.now()))
        self.text_edit = QtWidgets.QLineEdit(countdown.text, self)
        self.until_button = QtWidgets.QRadioButton(translate('ServiceAutomationPlugin', 'Until:'), self)
        self.time_edit = QtWidgets.QTimeEdit(self)
        self.time_edit.setDisplayFormat(QtCore.QLocale.system().timeFormat(QtCore.QLocale.ShortFormat))
        self.time_edit.setTime(QtCore.QTime.fromString(countdown.until or propose_time(datetime.now()), 'HH:mm'))
        self.for_button = QtWidgets.QRadioButton(translate('ServiceAutomationPlugin', 'For:'), self)
        minutes, seconds = divmod(countdown.seconds or DEFAULT_SECONDS, 60)
        self.minutes_spin_box = QtWidgets.QSpinBox(self)
        self.minutes_spin_box.setRange(0, MAX_SECONDS // 60 - 1)
        self.minutes_spin_box.setSuffix(translate('ServiceAutomationPlugin', ' min'))
        self.minutes_spin_box.setValue(minutes)
        self.seconds_spin_box = QtWidgets.QSpinBox(self)
        self.seconds_spin_box.setRange(0, 59)
        self.seconds_spin_box.setSuffix(translate('ServiceAutomationPlugin', ' s'))
        self.seconds_spin_box.setValue(seconds)
        self.theme_combo_box = QtWidgets.QComboBox(self)
        self.theme_combo_box.setSizeAdjustPolicy(QtWidgets.QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.theme_combo_box.addItem(UiStrings().Default, None)
        # Also one that this computer does not have, so that it is kept
        for name in [*themes, *([theme] if theme and theme not in themes else [])]:
            self.theme_combo_box.addItem(name, name)
        self.theme_combo_box.setCurrentIndex(max(self.theme_combo_box.findData(theme), 0) if theme else 0)
        layout = QtWidgets.QGridLayout(self)
        layout.addWidget(QtWidgets.QLabel(translate('ServiceAutomationPlugin', 'Text above the time:'), self), 0, 0)
        layout.addWidget(self.text_edit, 0, 1, 1, 3)
        layout.addWidget(self.until_button, 1, 0)
        layout.addWidget(self.time_edit, 1, 1)
        layout.addWidget(self.for_button, 2, 0)
        layout.addWidget(self.minutes_spin_box, 2, 1)
        layout.addWidget(self.seconds_spin_box, 2, 2)
        layout.addWidget(QtWidgets.QLabel(translate('ServiceAutomationPlugin', 'Theme:'), self), 3, 0)
        layout.addWidget(self.theme_combo_box, 3, 1, 1, 3)
        layout.setColumnStretch(3, 1)
        layout.setRowStretch(4, 1)
        self.button_box = create_button_box(self, 'button_box', ['cancel', 'ok'])
        layout.addWidget(self.button_box, 5, 0, 1, 4)
        self.until_button.toggled.connect(self.on_kind_changed)
        for spin_box in (self.minutes_spin_box, self.seconds_spin_box):
            spin_box.valueChanged.connect(self.on_kind_changed)
        (self.until_button if countdown.until else self.for_button).setChecked(True)
        self.on_kind_changed()

    def on_kind_changed(self):
        is_until = self.until_button.isChecked()
        self.time_edit.setEnabled(is_until)
        self.minutes_spin_box.setEnabled(not is_until)
        self.seconds_spin_box.setEnabled(not is_until)
        self.button_box.button(QtWidgets.QDialogButtonBox.Ok).setEnabled(is_until or self.duration() > 0)

    def duration(self):
        return self.minutes_spin_box.value() * 60 + self.seconds_spin_box.value()

    def theme(self):
        """
        :return: The name of the chosen theme, or None.
        """
        return self.theme_combo_box.currentData()

    def countdown(self):
        """
        :return: What the user chose, as a new ``Countdown``.
        """
        text = self.text_edit.text().strip()
        if self.until_button.isChecked():
            return Countdown(text, until=self.time_edit.time().toString('HH:mm'))
        return Countdown(text, self.duration())
