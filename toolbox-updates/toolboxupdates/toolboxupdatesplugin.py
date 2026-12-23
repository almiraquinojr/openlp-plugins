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
Toolbox Updates community plugin.

OpenLP 3.1.x loads it from ``<data folder>/contrib/plugins/toolboxupdates/``, so it works with an official build without
rebuilding OpenLP. It uses relative imports so the folder can live anywhere the loader finds it.

It looks for updates of the plugins from its own repository once a day, as OpenLP does for its web remote, and asks
before it downloads them. They are installed when OpenLP has closed.
"""
import atexit
import logging
from datetime import date

import qtawesome as qta
from PyQt5 import QtCore, QtWidgets

from openlp.core.common.applocation import AppLocation
from openlp.core.common.httputils import get_proxy_settings
from openlp.core.common.i18n import translate
from openlp.core.common.settings import Settings
from openlp.core.lib.plugin import Plugin, PluginStatus, StringContent
from openlp.core.lib.ui import create_action
from openlp.core.state import State
from openlp.core.ui.icons import UiIcons
from openlp.core.ui.style import is_ui_theme_dark
from openlp.core.version import get_version

from .lib.updates import Updater, usual_backup_folder
from .lib.updatesdialog import UpdatesDialog, is_busy, run_call

log = logging.getLogger(__name__)

__version__ = '0.1.1'

# How long to leave OpenLP alone after it started, and between tries when another window is open, in milliseconds
START_DELAY = 2000
# How long to wait for the thread of a check to end, in milliseconds
THREAD_DELAY = 50

# Settings.value() raises KeyError for unknown keys, and State reads the status while the plugin is constructed
Settings.extend_default_settings({
    'toolbox_updates/status': PluginStatus.Active,
    'toolbox_updates/check on start': True,
    'toolbox_updates/last check': '',
})


class UpdateChecker(QtCore.QObject):
    """
    Looks for updates in the background, and shows what it finds. (Not in the plugin itself: slots are only
    called on the right thread for a QObject made on it.)
    """
    def __init__(self, plugin):
        super().__init__()
        self.plugin = plugin
        self.settings = plugin.settings
        self.is_asked = False
        data_folder = AppLocation.get_directory(AppLocation.DataDir)
        # Made now: when OpenLP has closed, its settings are gone
        self.updater = Updater(data_folder / 'contrib', AppLocation.get_data_path(), usual_backup_folder(data_folder),
                               get_version()['version'])

    def check_on_start(self):
        """
        Look for updates, unless that was done today or is turned off.
        """
        if self.settings.value('toolbox_updates/check on start') and \
                self.settings.value('toolbox_updates/last check') != date.today().isoformat():
            self.check(is_asked=False)

    def check(self, is_asked=True):
        """
        Look for updates.

        :param bool is_asked: Whether the user asked for it. If not, only updates are worth a window.
        """
        if is_busy():
            return
        self.is_asked = is_asked
        if is_asked:
            self.plugin.check_action.setEnabled(False)
        self.updater.proxies = get_proxy_settings()
        run_call(self.updater.check, self.on_checked, self.on_failed)

    @QtCore.pyqtSlot(object)
    def on_checked(self, plugins):
        self.plugin.check_action.setEnabled(True)
        self.settings.setValue('toolbox_updates/last check', date.today().isoformat())
        if self.is_asked or any(plugin.has_update for plugin in plugins):
            self.show_dialog(plugins)

    @QtCore.pyqtSlot(str)
    def on_failed(self, text):
        self.plugin.check_action.setEnabled(True)
        if self.is_asked:
            QtWidgets.QMessageBox.warning(self.plugin.main_window, translate('ToolboxUpdatesPlugin', 'Toolbox Updates'),
                                          text)

    def show_dialog(self, plugins):
        """
        Show the updates, once the check's thread is gone and no other window asks for attention.
        """
        if is_busy():
            QtCore.QTimer.singleShot(THREAD_DELAY, lambda: self.show_dialog(plugins))
            return
        if QtWidgets.QApplication.activeModalWidget() is not None:
            QtCore.QTimer.singleShot(START_DELAY, lambda: self.show_dialog(plugins))
            return
        dialog = UpdatesDialog(self.plugin.main_window, self.updater, plugins,
                               self.settings.value('toolbox_updates/check on start'))
        dialog.exec()
        self.settings.setValue('toolbox_updates/check on start', dialog.check_on_start_box.isChecked())
        dialog.deleteLater()


class ToolboxUpdatesPlugin(Plugin):
    """
    Offers updates of the plugins.
    """
    def __init__(self):
        super().__init__('toolbox_updates', version=__version__)
        self.weight = -1
        self.checker = None
        # UiIcons() first, as it sets qtawesome's default colour from the palette
        UiIcons()
        self.icon_path = qta.icon('mdi.update', **({'color': 'white'} if is_ui_theme_dark() else {}))
        self.icon = self.icon_path
        # The State name must match the Registry key, which RegistryBase derives from the class name
        # (ToolboxUpdatesPlugin -> 'toolbox_updates_plugin')
        State().add_service('toolbox_updates', self.weight, is_plugin=True)
        State().update_pre_conditions('toolbox_updates', self.check_pre_conditions())

    def check_pre_conditions(self):
        return True

    def add_tools_menu_item(self, tools_menu):
        """
        Add "Check for Toolbox Updates" to the Tools menu.

        :param tools_menu: The Tools menu.
        """
        self.check_action = create_action(
            tools_menu, 'toolboxUpdatesAction', text=translate('ToolboxUpdatesPlugin', 'Check for &Toolbox Updates...'),
            icon=self.icon, statustip=translate('ToolboxUpdatesPlugin', 'Look for new versions of the plugins.'),
            visible=False, triggers=self.on_check)
        tools_menu.addAction(self.check_action)

    def initialise(self):
        super().initialise()
        self.check_action.setVisible(True)
        if self.checker is None:
            self.checker = UpdateChecker(self)
            # Not in finalise(): the other plugins may still be in use then
            atexit.register(self.checker.updater.install_ready)

    def finalise(self):
        super().finalise()
        self.check_action.setVisible(False)

    def app_startup(self):
        """
        Once OpenLP is up, look for updates.
        """
        super().app_startup()
        QtCore.QTimer.singleShot(START_DELAY, self.checker.check_on_start)

    def on_check(self):
        self.checker.check()

    @staticmethod
    def about():
        return translate('ToolboxUpdatesPlugin', '<strong>Toolbox Updates</strong><br />Looks for new versions of the '
                         'community plugins once a day, and installs them when you agree.')

    def set_plugin_text_strings(self):
        """
        The names OpenLP shows for the plugin.
        """
        name = translate('ToolboxUpdatesPlugin', 'Toolbox Updates')
        self.text_strings[StringContent.Name] = {'singular': name, 'plural': name}
        self.text_strings[StringContent.VisibleName] = {'title': name}
