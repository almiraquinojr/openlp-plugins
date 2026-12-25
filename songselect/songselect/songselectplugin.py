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
SongSelect community plugin.

OpenLP 3.1.x loads it from ``<data folder>/contrib/plugins/songselect/``, so it works with an official build without
rebuilding OpenLP. It uses relative imports so the folder can live anywhere the loader finds it.

CCLI's sign-in page no longer works in the browser engine built into OpenLP 3.1.x (Chrome 83): the password field is
never shown and the Sign in button stays disabled. While this plugin is active, *File > Import > CCLI SongSelect* opens
its own window, which uses the normal browser instead. OpenLP's window comes back when the plugin is inactive.

*Tools > Songs > Find Missing CCLI Numbers* fills in the numbers, copyrights and authors of songs that
are in OpenLP already.
"""
import logging
import re

import qtawesome as qta
from PyQt5 import QtCore, QtWidgets

from openlp.core.common.i18n import translate
from openlp.core.common.registry import Registry
from openlp.core.common.settings import Settings
from openlp.core.lib.plugin import Plugin, PluginStatus, StringContent
from openlp.core.lib.ui import create_action
from openlp.core.state import State
from openlp.core.ui.icons import UiIcons
from openlp.core.ui.style import is_ui_theme_dark
from openlp.core.version import get_version

log = logging.getLogger(__name__)

__version__ = '0.2.0'

# The 3.1.x releases this plugin was written for: 3.1.7 and later
SUPPORTED_SERIES = (3, 1)
FIRST_SUPPORTED_PATCH = 7

# Settings.value() raises KeyError for unknown keys, and State reads the status while the plugin is constructed
Settings.extend_default_settings({
    # Active from the start: it replaces something that does not work
    'songselect/status': PluginStatus.Active,
    'songselect/download folder': '',    # Empty: the user's Downloads folder
    'songselect/search next song': True,
    'songselect/show lyrics': True,
    'songselect/lyrics window': QtCore.QByteArray(),    # Its place and size
})


def is_supported(version):
    """
    Whether the plugin supports an OpenLP version.

    :param version: The version, such as '3.1.7' or '3.1.8.dev2'.
    """
    match = re.match(r'(\d+)\.(\d+)\.(\d+)', version or '')
    if not match:
        return False
    major, minor, patch = (int(number) for number in match.groups())
    return (major, minor) == SUPPORTED_SERIES and patch >= FIRST_SUPPORTED_PATCH


class SongSelectPlugin(Plugin):
    """
    Imports songs from SongSelect through the normal browser.
    """
    def __init__(self):
        super().__init__('songselect', version=__version__)
        # After the Songs plugin (-10), whose menu item this one stands in for
        self.weight = -5
        self.songselect_action = None
        self.numbers_action = None
        # UiIcons() first, as it sets qtawesome's default colour from the palette
        UiIcons()
        self.icon_path = qta.icon('mdi.cloud-download', **({'color': 'white'} if is_ui_theme_dark() else {}))
        self.icon = self.icon_path
        # The State name must match the Registry key, which RegistryBase derives from the class name
        # (SongSelectPlugin -> 'song_select_plugin')
        State().add_service('song_select', self.weight, is_plugin=True, requires='songs')
        State().update_pre_conditions('song_select', self.check_pre_conditions())

    def check_pre_conditions(self):
        return is_supported(get_version()['version'])

    @staticmethod
    def about():
        return translate('SongSelectPlugin', '<strong>SongSelect in Your Browser</strong><br />Imports songs from '
                         'CCLI SongSelect. You sign in and download songs in your normal browser, and OpenLP picks '
                         'them up. It also helps to find the CCLI numbers your songs do not have yet.')

    def set_plugin_text_strings(self):
        """
        The names OpenLP shows for the plugin.
        """
        name = translate('SongSelectPlugin', 'SongSelect in Your Browser')
        self.text_strings[StringContent.Name] = {'singular': name, 'plural': name}
        self.text_strings[StringContent.VisibleName] = {'title': name}

    @staticmethod
    def _original_action():
        """OpenLP's own menu item, or None if the Songs plugin did not make one."""
        return getattr(Registry().get('songs_plugin'), 'import_songselect_item', None)

    def add_import_menu_item(self, import_menu):
        """
        Add the menu item, in the place of OpenLP's own.

        :param import_menu: The Import menu.
        """
        self.songselect_action = create_action(
            import_menu, 'songSelectBrowserAction', text=translate('SongSelectPlugin', 'CCLI SongSelect'),
            statustip=translate('SongSelectPlugin', 'Import songs from CCLI SongSelect using your browser.'),
            visible=False, triggers=self.on_songselect_triggered)
        # Before None is at the end
        import_menu.insertAction(self._original_action(), self.songselect_action)

    def add_tools_menu_item(self, tools_menu):
        """
        Add the menu item for missing CCLI numbers, to the Songs plugin's own menu if it is there.

        :param tools_menu: The Tools menu.
        """
        menu = getattr(Registry().get('songs_plugin'), 'song_tools_menu', None) or tools_menu
        self.numbers_action = create_action(
            menu, 'songSelectNumbersAction',
            text=translate('SongSelectPlugin', 'Find Missing &CCLI Numbers...'),
            statustip=translate('SongSelectPlugin', 'Find the CCLI numbers of your songs on SongSelect, using your '
                                                    'browser.'),
            visible=False, triggers=self.on_numbers_triggered)
        menu.addAction(self.numbers_action)

    def _use_browser(self, use_browser):
        self.songselect_action.setVisible(use_browser)
        self.numbers_action.setVisible(use_browser)
        original = self._original_action()
        if original is not None:
            original.setVisible(not use_browser)

    def initialise(self):
        super().initialise()
        self._use_browser(True)

    def finalise(self):
        super().finalise()
        self._use_browser(False)

    def _songs_manager(self, title):
        """
        The Songs plugin's database manager. If that plugin is not active, tell the user and return None.

        :param title: The title of the message.
        """
        songs_plugin = Registry().get('songs_plugin')
        if songs_plugin is None or not songs_plugin.is_active():
            QtWidgets.QMessageBox.information(
                self.main_window, title,
                translate('SongSelectPlugin', 'Set the Songs plugin to Active in Settings > Manage Plugins first.'))
            return None
        return songs_plugin.manager

    def on_songselect_triggered(self):
        """
        Show the SongSelect window, and the imported songs once it closes.
        """
        from .lib.songselectdialog import SongSelectDialog
        manager = self._songs_manager(translate('SongSelectPlugin', 'CCLI SongSelect'))
        if manager is None:
            return
        dialog = SongSelectDialog(self.main_window, manager)
        try:
            dialog.exec()
        finally:
            if dialog.imported_count:
                Registry().execute('songs_load_list')
            dialog.deleteLater()

    def on_numbers_triggered(self):
        """
        Show the window for missing CCLI numbers, and reload the songs once it closes.
        """
        from .lib.cclinumbersdialog import CcliNumbersDialog
        manager = self._songs_manager(translate('SongSelectPlugin', 'Find Missing CCLI Numbers'))
        if manager is None:
            return
        dialog = CcliNumbersDialog(self.main_window, manager)
        try:
            dialog.exec()
        finally:
            if dialog.saved_count:
                Registry().execute('songs_load_list')
            dialog.deleteLater()
