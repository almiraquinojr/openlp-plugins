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
The entry in the menu of the service items, and showing what was chosen in the list.
"""
import html

from openlp.core.common.i18n import translate
from openlp.core.common.mixins import RegistryProperties
from openlp.core.lib.ui import create_widget_action

from .ending import Action, actions_for, get_ending
from .endingdialog import EndingDialog


class ServiceList(RegistryProperties):
    """
    Adds to OpenLP's service manager.
    """
    def __init__(self, icon, on_changed):
        """
        :param icon: The icon for the menu.
        :param on_changed: Called when the user chose something.
        """
        self.icon = icon
        self.on_changed = on_changed
        self.action = None

    def add(self):
        manager = self.service_manager
        self.action = create_widget_action(manager.menu, text=translate('AutoAdvancePlugin', '&When It Ends...'),
                                           icon=self.icon, triggers=self.on_choose)
        # create_widget_action() puts it at the end
        manager.menu.removeAction(self.action)
        manager.menu.insertAction(manager.auto_play_slides_menu.menuAction(), self.action)
        manager.menu.aboutToShow.connect(self.on_menu)
        original_repaint = manager._repaint_service_list

        def repaint():
            result = original_repaint()
            self.show_endings()
            return result
        manager._repaint_service_list = repaint
        self.show_endings()

    def remove(self):
        manager = self.service_manager
        manager.menu.aboutToShow.disconnect(self.on_menu)
        manager.menu.removeAction(self.action)
        self.action.deleteLater()
        self.action = None
        # Uncovers the class's own method
        del manager._repaint_service_list
        manager.repaint_service_list(manager.find_service_item()[0], -1)

    def on_menu(self):
        item = self.service_manager.get_service_item()
        self.action.setVisible(bool(item) and bool(actions_for(item)))

    def on_choose(self, checked=False):
        manager = self.service_manager
        position = manager.find_service_item()[0]
        if position == -1:
            return
        items = [entry['service_item'] for entry in manager.service_items]
        dialog = EndingDialog(self.main_window, items, position, manager.settings.value('core/loop delay'))
        if dialog.exec():
            manager.repaint_service_list(position, -1)
            manager.set_modified()
            self.on_changed()
        dialog.deleteLater()

    def describe(self, item, items):
        """
        :return: A few words on what happens when an item ends, or None.
        """
        ending = get_ending(item)
        if ending is None or ending.action not in actions_for(item):
            return None
        if ending.action == Action.Item:
            for number, target in enumerate(items, start=1):
                if get_ending(target) and get_ending(target).id == ending.target:
                    return f'{number}. {target.get_display_title()}'
            return translate('AutoAdvancePlugin', 'an item that was removed')
        return {
            Action.Next: translate('AutoAdvancePlugin', 'next'),
            Action.Again: translate('AutoAdvancePlugin', 'again'),
            Action.Blank: translate('AutoAdvancePlugin', 'blank'),
            Action.Theme: translate('AutoAdvancePlugin', 'theme'),
        }.get(ending.action)

    def show_endings(self):
        """
        Show what happens next behind the title of each item.
        """
        manager = self.service_manager
        items = [entry['service_item'] for entry in manager.service_items]
        tree = manager.service_manager_list
        for position, item in enumerate(items[:tree.topLevelItemCount()]):
            text = self.describe(item, items)
            if text is None:
                continue
            row = tree.topLevelItem(position)
            row.setText(0, f'{item.get_display_title()}  \u2192 {text}')
            tip = '<strong>{label}</strong> {text}'.format(
                label=translate('AutoAdvancePlugin', 'When it ends:'), text=html.escape(text))
            row.setToolTip(0, '<br>'.join(part for part in (row.toolTip(0), tip) if part))
