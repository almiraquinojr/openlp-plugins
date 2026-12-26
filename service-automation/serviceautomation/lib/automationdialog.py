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
The window to choose when an item starts, and what happens when it ends.
"""
from datetime import datetime

from PyQt5 import QtCore, QtWidgets

from openlp.core.common.i18n import translate
from openlp.core.lib.ui import create_button_box

from .clock import next_moment, propose_time
from .ending import MAX_SECONDS, Action, actions_for, ensure_ending, get_ending, get_start, has_own_end, set_start


def action_text(action):
    return {
        Action.Nothing: translate('ServiceAutomationPlugin', 'Do nothing'),
        Action.Next: translate('ServiceAutomationPlugin', 'Go to the next item'),
        Action.Item: translate('ServiceAutomationPlugin', 'Go to this item:'),
        Action.Again: translate('ServiceAutomationPlugin', 'Play it again'),
        Action.Blank: translate('ServiceAutomationPlugin', 'Blank the screen'),
        Action.Theme: translate('ServiceAutomationPlugin', 'Show only the theme'),
    }[action]


class AutomationDialog(QtWidgets.QDialog):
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
        self.setObjectName('automation_dialog')
        self.setWindowTitle(translate('ServiceAutomationPlugin', 'Automation for "{title}"').format(
            title=self.item.get_display_title()))
        self.setMinimumWidth(440)
        self.main_layout = QtWidgets.QVBoxLayout(self)
        self.add_start()
        # Empty when OpenLP is not told when the item ends
        self.buttons = {}
        self.end_group = QtWidgets.QGroupBox(translate('ServiceAutomationPlugin', 'When it ends'), self)
        self.main_layout.addWidget(self.end_group)
        if actions_for(self.item):
            self.add_end(items, default_seconds)
        else:
            label = QtWidgets.QLabel(translate(
                'ServiceAutomationPlugin', 'Nothing can be chosen here, as OpenLP is not told when a presentation ends.'
            ), self.end_group)
            label.setWordWrap(True)
            QtWidgets.QVBoxLayout(self.end_group).addWidget(label)
        self.main_layout.addStretch()
        self.button_box = create_button_box(self, 'button_box', ['cancel', 'ok'])
        self.main_layout.addWidget(self.button_box)

    def add_start(self):
        """
        Add the part about when the item starts.
        """
        self.start_group = QtWidgets.QGroupBox(translate('ServiceAutomationPlugin', 'Start'), self)
        self.main_layout.addWidget(self.start_group)
        layout = QtWidgets.QVBoxLayout(self.start_group)
        self.check_box = QtWidgets.QCheckBox(translate('ServiceAutomationPlugin', 'Start by itself at:'), self)
        self.time_edit = QtWidgets.QTimeEdit(self)
        self.time_edit.setDisplayFormat(QtCore.QLocale.system().timeFormat(QtCore.QLocale.ShortFormat))
        row = QtWidgets.QHBoxLayout()
        row.addWidget(self.check_box)
        row.addWidget(self.time_edit)
        row.addStretch()
        layout.addLayout(row)
        self.hint_label = QtWidgets.QLabel(self)
        self.hint_label.setWordWrap(True)
        self.hint_label.setAlignment(QtCore.Qt.AlignLeft | QtCore.Qt.AlignTop)
        # Keeps room for two lines, also while it is empty, so that the rest does not move
        self.hint_label.setMinimumHeight(2 * self.hint_label.fontMetrics().lineSpacing())
        layout.addWidget(self.hint_label)
        start = get_start(self.item)
        self.time_edit.setTime(QtCore.QTime.fromString(start or propose_time(datetime.now()), 'HH:mm'))
        self.check_box.setChecked(start is not None)
        self.time_edit.setEnabled(self.check_box.isChecked())
        self.check_box.toggled.connect(self.time_edit.setEnabled)
        self.check_box.toggled.connect(self.show_hint)
        self.time_edit.timeChanged.connect(self.show_hint)
        self.show_hint()

    def add_end(self, items, default_seconds):
        """
        Add the part about what happens when the item ends.
        """
        layout = QtWidgets.QVBoxLayout(self.end_group)
        ending = get_ending(self.item)
        is_new = ending is None or ending.action == Action.Nothing
        self.item_combo_box = QtWidgets.QComboBox(self)
        self.item_combo_box.setSizeAdjustPolicy(QtWidgets.QComboBox.AdjustToMinimumContentsLengthWithIcon)
        chosen_index = None
        for number, item in enumerate(items, start=1):
            if item is not self.item:
                if not is_new and get_ending(item) and get_ending(item).id == ending.target:
                    chosen_index = self.item_combo_box.count()
                self.item_combo_box.addItem(f'{number}. {item.get_display_title()}', item)
        if not is_new and ending.action == Action.Item and chosen_index is None:
            # Not another item instead, which would be kept when the user only came to change the start
            chosen_index = self.item_combo_box.count()
            self.item_combo_box.addItem(translate('ServiceAutomationPlugin', 'an item that was removed'), None)
        self.item_combo_box.setCurrentIndex(chosen_index or 0)
        for action in actions_for(self.item):
            button = QtWidgets.QRadioButton(action_text(action), self)
            self.buttons[action] = button
            if action == Action.Item:
                row = QtWidgets.QHBoxLayout()
                row.addWidget(button)
                row.addWidget(self.item_combo_box, 1)
                layout.addLayout(row)
                button.setEnabled(self.item_combo_box.count() > 0)
                self.item_combo_box.activated.connect(lambda _, target=button: target.setChecked(True))
                self.item_combo_box.setEnabled(button.isEnabled())
            else:
                layout.addWidget(button)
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
        layout.addSpacing(8)
        layout.addLayout(row)
        self.buttons[Action.Nothing].toggled.connect(self.seconds_spin_box.setDisabled)
        chosen = Action.Nothing if is_new or ending.action not in self.buttons else ending.action
        self.buttons[chosen].setChecked(True)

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
        Keep the choices.
        """
        set_start(self.item, self.chosen_time())
        if self.buttons:
            ending = ensure_ending(self.item)
            ending.action = next(action for action, button in self.buttons.items() if button.isChecked())
            target = self.item_combo_box.currentData()
            if ending.action != Action.Item:
                ending.target = None
            elif target is not None:
                ending.target = ensure_ending(target).id
            ending.seconds = self.seconds_spin_box.value()
        super().accept()
