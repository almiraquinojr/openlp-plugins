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
The window to choose what happens when an item ends.
"""
from PyQt5 import QtCore, QtWidgets

from openlp.core.common.i18n import translate
from openlp.core.lib.ui import create_button_box

from .ending import MAX_SECONDS, Action, actions_for, ensure_ending, get_ending, has_own_end


def action_text(action):
    return {
        Action.Nothing: translate('ServiceAutomationPlugin', 'Do nothing'),
        Action.Next: translate('ServiceAutomationPlugin', 'Go to the next item'),
        Action.Item: translate('ServiceAutomationPlugin', 'Go to this item:'),
        Action.Again: translate('ServiceAutomationPlugin', 'Play it again'),
        Action.Blank: translate('ServiceAutomationPlugin', 'Blank the screen'),
        Action.Theme: translate('ServiceAutomationPlugin', 'Show only the theme'),
    }[action]


class EndingDialog(QtWidgets.QDialog):
    """
    Lets the user choose for one item.
    """
    def __init__(self, parent, items, position, default_seconds):
        """
        :param parent: The parent window.
        :param items: All ``ServiceItem`` objects of the service.
        :param position: Which of them this is about.
        :param default_seconds: How long to show the last slide, when nothing was chosen before.
        """
        super().__init__(parent, QtCore.Qt.WindowSystemMenuHint | QtCore.Qt.WindowTitleHint |
                         QtCore.Qt.WindowCloseButtonHint)
        self.item = items[position]
        ending = get_ending(self.item)
        is_new = ending is None or ending.action == Action.Nothing
        self.setObjectName('ending_dialog')
        self.setWindowTitle(translate('ServiceAutomationPlugin', 'When "{title}" Ends').format(
            title=self.item.get_display_title()))
        self.setMinimumWidth(420)
        self.main_layout = QtWidgets.QVBoxLayout(self)
        self.buttons = {}
        self.item_combo_box = QtWidgets.QComboBox(self)
        self.item_combo_box.setSizeAdjustPolicy(QtWidgets.QComboBox.AdjustToMinimumContentsLengthWithIcon)
        for number, item in enumerate(items, start=1):
            if item is not self.item:
                self.item_combo_box.addItem(f'{number}. {item.get_display_title()}', item)
                if not is_new and get_ending(item) and get_ending(item).id == ending.target:
                    self.item_combo_box.setCurrentIndex(self.item_combo_box.count() - 1)
        for action in actions_for(self.item):
            button = QtWidgets.QRadioButton(action_text(action), self)
            self.buttons[action] = button
            if action == Action.Item:
                row = QtWidgets.QHBoxLayout()
                row.addWidget(button)
                row.addWidget(self.item_combo_box, 1)
                self.main_layout.addLayout(row)
                button.setEnabled(self.item_combo_box.count() > 0)
                self.item_combo_box.activated.connect(lambda _, target=button: target.setChecked(True))
                self.item_combo_box.setEnabled(button.isEnabled())
            else:
                self.main_layout.addWidget(button)
        self.seconds_spin_box = QtWidgets.QSpinBox(self)
        self.seconds_spin_box.setSuffix(translate('ServiceAutomationPlugin', ' s'))
        ends_itself = has_own_end(self.item)
        self.seconds_spin_box.setRange(0 if ends_itself else 1, MAX_SECONDS)
        self.seconds_spin_box.setValue((0 if ends_itself else default_seconds) if is_new else ending.seconds)
        self.seconds_label = QtWidgets.QLabel(
            translate('ServiceAutomationPlugin', 'Wait after the end:') if ends_itself else
            translate('ServiceAutomationPlugin', 'Time on the last slide:'), self)
        self.seconds_label.setBuddy(self.seconds_spin_box)
        row = QtWidgets.QHBoxLayout()
        row.addWidget(self.seconds_label)
        row.addWidget(self.seconds_spin_box)
        row.addStretch()
        self.main_layout.addSpacing(8)
        self.main_layout.addLayout(row)
        self.main_layout.addStretch()
        self.button_box = create_button_box(self, 'button_box', ['cancel', 'ok'])
        self.main_layout.addWidget(self.button_box)
        self.buttons[Action.Nothing].toggled.connect(self.seconds_spin_box.setDisabled)
        chosen = Action.Nothing if is_new or ending.action not in self.buttons else ending.action
        self.buttons[chosen].setChecked(True)

    def accept(self):
        """
        Keep the choice.
        """
        ending = ensure_ending(self.item)
        ending.action = next(action for action, button in self.buttons.items() if button.isChecked())
        ending.target = ensure_ending(self.item_combo_box.currentData()).id if ending.action == Action.Item else None
        ending.seconds = self.seconds_spin_box.value()
        super().accept()
