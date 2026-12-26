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
The entries in the menu of the service items, and showing what was chosen in the list.
"""
import html

from openlp.core.common.i18n import translate
from openlp.core.common.mixins import RegistryProperties
from openlp.core.lib.ui import create_widget_action

from .automationdialog import AutomationDialog
from .clock import show_time
from .countdown import fill_item, get_countdown, make_item
from .countdowndialog import CountdownDialog
from .ending import Action, actions_for, get_ending, get_start


class ServiceList(RegistryProperties):
    """
    Adds to OpenLP's service manager.
    """
    def __init__(self, icon, countdown_icon, on_changed):
        """
        :param icon: The menu's icon for the automation of an item.
        :param countdown_icon: The icon for the button and the menu of countdowns.
        :param on_changed: Called when the user chose for an item.
        """
        self.icon = icon
        self.countdown_icon = countdown_icon
        self.on_changed = on_changed
        self.action = None
        self.edit_action = None
        self.add_action = None

    def add(self):
        manager = self.service_manager
        self.action = create_widget_action(manager.menu, text=translate('ServiceAutomationPlugin', 'Au&tomation...'),
                                           icon=self.icon, triggers=self.on_choose)
        self.edit_action = create_widget_action(
            manager.menu, text=translate('ServiceAutomationPlugin', 'Edit &Countdown...'), icon=self.countdown_icon,
            triggers=self.on_edit_countdown)
        for action in (self.edit_action, self.action):
            # create_widget_action() puts it at the end
            manager.menu.removeAction(action)
            manager.menu.insertAction(manager.auto_play_slides_menu.menuAction(), action)
        manager.menu.aboutToShow.connect(self.on_menu)
        text = translate('ServiceAutomationPlugin', 'Add Countdown')
        self.add_action = manager.toolbar.add_toolbar_action(
            'addCountdown', text=text, icon=self.countdown_icon, triggers=self.on_add_countdown,
            tooltip=translate('ServiceAutomationPlugin', 'Add a countdown to the service.'))
        # It was put at the end, where it would be hidden first when there is little room
        manager.toolbar.removeAction(self.add_action)
        manager.toolbar.insertAction(manager.toolbar.actions['theme_label'], self.add_action)
        original_repaint = manager._repaint_service_list

        def repaint():
            result = original_repaint()
            self.show_choices()
            return result
        manager._repaint_service_list = repaint
        self.show_choices()

    def remove(self):
        manager = self.service_manager
        manager.menu.aboutToShow.disconnect(self.on_menu)
        for action in (self.edit_action, self.action):
            manager.menu.removeAction(action)
            action.deleteLater()
        manager.toolbar.removeAction(self.add_action)
        del manager.toolbar.actions['addCountdown']
        self.add_action.deleteLater()
        self.action = self.edit_action = self.add_action = None
        # Uncovers the class's own method
        del manager._repaint_service_list
        manager.repaint_service_list(manager.find_service_item()[0], -1)

    def on_menu(self):
        item = self.service_manager.get_service_item()
        self.action.setVisible(bool(item))
        self.edit_action.setVisible(bool(item) and get_countdown(item) is not None)

    def on_choose(self, checked=False):
        manager = self.service_manager
        position = manager.find_service_item()[0]
        if position == -1:
            return
        items = [entry['service_item'] for entry in manager.service_items]
        dialog = AutomationDialog(self.main_window, items, position, manager.settings.value('core/loop delay'))
        if dialog.exec():
            manager.repaint_service_list(position, -1)
            manager.set_modified()
            self.on_changed()
        dialog.deleteLater()

    def on_add_countdown(self, checked=False):
        dialog = CountdownDialog(self.main_window, self.theme_manager.get_theme_names())
        if dialog.exec():
            self.service_manager.add_service_item(make_item(dialog.countdown(), dialog.theme()))
        dialog.deleteLater()

    def on_edit_countdown(self, checked=False):
        manager = self.service_manager
        position = manager.find_service_item()[0]
        if position == -1:
            return
        item = manager.service_items[position]['service_item']
        dialog = CountdownDialog(self.main_window, self.theme_manager.get_theme_names(), get_countdown(item),
                                 item.theme)
        if dialog.exec():
            fill_item(item, dialog.countdown(), dialog.theme())
            manager.repaint_service_list(position, -1)
            manager.set_modified()
            # Only does something when it is live: it starts again with the new time
            manager.live_controller.replace_service_manager_item(item)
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
            return translate('ServiceAutomationPlugin', 'an item that was removed')
        return {
            Action.Next: translate('ServiceAutomationPlugin', 'next'),
            Action.Again: translate('ServiceAutomationPlugin', 'again'),
            Action.Blank: translate('ServiceAutomationPlugin', 'blank'),
            Action.Theme: translate('ServiceAutomationPlugin', 'theme'),
        }.get(ending.action)

    def show_choices(self):
        """
        Show when an item starts before its title, and what happens next behind it.
        """
        manager = self.service_manager
        items = [entry['service_item'] for entry in manager.service_items]
        tree = manager.service_manager_list
        for position, item in enumerate(items[:tree.topLevelItemCount()]):
            row = tree.topLevelItem(position)
            tips = [row.toolTip(0)] if row.toolTip(0) else []
            text = item.get_display_title()
            start, end = get_start(item), self.describe(item, items)
            if start is not None:
                text = f'{show_time(start)}  {text}'
                tips.append('<strong>{label}</strong> {time}'.format(
                    label=translate('ServiceAutomationPlugin', 'Starts at:'), time=html.escape(show_time(start))))
            if end is not None:
                text = f'{text}  \u2192 {end}'
                tips.append('<strong>{label}</strong> {text}'.format(
                    label=translate('ServiceAutomationPlugin', 'When it ends:'), text=html.escape(end)))
            if start is not None or end is not None:
                row.setText(0, text)
                row.setToolTip(0, '<br>'.join(tips))
