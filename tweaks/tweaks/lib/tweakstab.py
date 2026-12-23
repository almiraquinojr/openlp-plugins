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
The settings tab for the Tweaks community plugin.
"""
import html

from PyQt5 import QtWidgets

from openlp.core.common.i18n import translate
from openlp.core.lib.settingstab import SettingsTab

# As in the last release
README_URL = 'https://github.com/almiraquinojr/openlp-plugins/blob/main/tweaks/README.md'


class TweaksTab(SettingsTab):
    """
    Lets the user choose the tweaks.
    """
    def __init__(self, parent, title, visible_title, icon_path, tweaks):
        """
        :param tweaks: The ``Tweak`` objects to show. The other parameters are those of ``SettingsTab``.
        """
        self.tweaks = tweaks
        super().__init__(parent, title, visible_title, icon_path)

    def setup_ui(self):
        self.setObjectName('TweaksTab')
        super().setup_ui()
        self.tweaks_group_box = QtWidgets.QGroupBox(self.left_column)
        self.tweaks_group_box.setObjectName('tweaks_group_box')
        self.tweaks_layout = QtWidgets.QVBoxLayout(self.tweaks_group_box)
        self.check_boxes = {}
        self.description_labels = {}
        for tweak in self.tweaks:
            check_box = QtWidgets.QCheckBox(self.tweaks_group_box)
            check_box.setObjectName(f'{tweak.key} check box')
            label = QtWidgets.QLabel(self.tweaks_group_box)
            label.setWordWrap(True)
            label.setOpenExternalLinks(True)
            # In line with the check box's text
            style = check_box.style()
            label.setIndent(style.pixelMetric(QtWidgets.QStyle.PM_IndicatorWidth) +
                            style.pixelMetric(QtWidgets.QStyle.PM_CheckBoxLabelSpacing))
            self.tweaks_layout.addWidget(check_box)
            self.tweaks_layout.addWidget(label)
            self.check_boxes[tweak.key] = check_box
            self.description_labels[tweak.key] = label
        self.left_layout.addWidget(self.tweaks_group_box)
        self.left_layout.addStretch()
        self.right_layout.addStretch()

    def retranslate_ui(self):
        self.tweaks_group_box.setTitle(translate('TweaksPlugin.TweaksTab', 'Tweaks to Apply'))
        for tweak in self.tweaks:
            self.check_boxes[tweak.key].setText(tweak.title())
            self.description_labels[tweak.key].setText('{description} <a href="{url}#{section}">{more}</a>'.format(
                description=html.escape(tweak.description()), url=README_URL, section=tweak.readme_section,
                more=translate('TweaksPlugin.TweaksTab', 'Learn more')))

    def load(self):
        for tweak in self.tweaks:
            self.check_boxes[tweak.key].setChecked(self.settings.value(tweak.setting()))

    def save(self):
        for tweak in self.tweaks:
            self.settings.setValue(tweak.setting(), self.check_boxes[tweak.key].isChecked())
        self.settings_form.register_post_process('tweaks_config_updated')
