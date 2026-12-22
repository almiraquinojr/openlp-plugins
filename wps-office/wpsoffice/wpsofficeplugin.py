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
WPS Office community plugin.

OpenLP 3.1.x loads it from ``<data folder>/contrib/plugins/wpsoffice/``, so it works with an official build without
rebuilding OpenLP. It uses relative imports so the folder can live anywhere the loader finds it.

While it is active, and WPS Office is installed but Microsoft PowerPoint is not, the Presentations plugin's PowerPoint
controller is replaced with one for WPS. OpenLP's own comes back when the plugin is set to inactive.
"""
import logging
import re

import qtawesome as qta

from openlp.core.common.i18n import translate
from openlp.core.common.platform import is_win
from openlp.core.common.registry import Registry
from openlp.core.common.settings import Settings
from openlp.core.lib.plugin import Plugin, PluginStatus, StringContent
from openlp.core.state import State
from openlp.core.ui.icons import UiIcons
from openlp.core.ui.style import is_ui_theme_dark
from openlp.core.version import get_version

log = logging.getLogger(__name__)

__version__ = '0.1.0'

# The 3.1.x releases this plugin was written for: 3.1.7 and later
SUPPORTED_SERIES = (3, 1)
FIRST_SUPPORTED_PATCH = 7

CONTROLLER = 'Powerpoint'

# Settings.value() raises KeyError for unknown keys, and State reads the status while the plugin is constructed
Settings.extend_default_settings({
    # Active from the start: it does nothing without WPS Office
    'wpsoffice/status': PluginStatus.Active,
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


class WpsOfficePlugin(Plugin):
    """
    Shows presentations with WPS Office.
    """
    def __init__(self):
        super().__init__('wpsoffice', version=__version__)
        # After the Presentations plugin (-8)
        self.weight = -4
        self.original_controller = None
        self.live_panel = None
        # UiIcons() first, as it sets qtawesome's default colour from the palette
        UiIcons()
        self.icon_path = qta.icon('mdi.presentation', **({'color': 'white'} if is_ui_theme_dark() else {}))
        self.icon = self.icon_path
        # The State name must match the Registry key, which RegistryBase derives from the class name
        # (WpsOfficePlugin -> 'wps_office_plugin')
        State().add_service('wps_office', self.weight, is_plugin=True, requires='presentation')
        State().update_pre_conditions('wps_office', self.check_pre_conditions())
        # Now, not in initialise(): the Presentations plugin is initialised first, and would start and quit WPS to see
        # whether it is PowerPoint. That closes all files the user has open in WPS.
        if self.is_active():
            try:
                self._use_wps()
            except Exception:
                # An error here would stop OpenLP from starting
                log.exception('Could not set up WPS Office')
                self.status = PluginStatus.Disabled

    def check_pre_conditions(self):
        return is_win() and is_supported(get_version()['version'])

    @staticmethod
    def about():
        return translate('WpsOfficePlugin', '<strong>WPS Office</strong><br />Shows presentations with WPS Office, on '
                         'computers without Microsoft PowerPoint. The Presentations plugin must be active too.')

    def set_plugin_text_strings(self):
        """
        The names OpenLP shows for the plugin.
        """
        name = translate('WpsOfficePlugin', 'WPS Office')
        self.text_strings[StringContent.Name] = {'singular': name, 'plural': name}
        self.text_strings[StringContent.VisibleName] = {'title': name}

    def _use_wps(self):
        """
        Put the WPS controller in the place of the PowerPoint one.

        :return: Whether it was replaced now.
        """
        from .lib.wpscontroller import WpsController, is_powerpoint_installed, is_wps_installed
        presentations = Registry().get('presentation_plugin')
        if self.original_controller is not None or presentations is None:
            return False
        if not is_wps_installed() or is_powerpoint_installed():
            log.info('Not using WPS Office: it is not installed, or Microsoft PowerPoint is')
            return False
        self.original_controller = presentations.controllers[CONTROLLER]
        # The same dictionary is used by the media manager and the settings
        presentations.controllers[CONTROLLER] = WpsController(presentations)
        return True

    @staticmethod
    def _preview_handler():
        """The part of the Presentations plugin that opens and closes previews."""
        return Registry().get('presentation_plugin').media_item.message_listener.preview_handler

    def _separate_previews(self):
        """
        Have OpenLP tell the preview and the live show of a service item apart. It keeps both under the item's ID, so
        after previewing an item and showing it live, previewing another one would close the live show.
        """
        handler = self._preview_handler()
        add_handler, shutdown = handler.add_handler, handler.shutdown
        handler.add_handler = lambda controller, file, hide_mode, slide_no, unique_id: \
            add_handler(controller, file, hide_mode, slide_no, ('preview', unique_id))
        handler.shutdown = lambda unique_id: shutdown(('preview', unique_id))

    def _attach_live_panel(self):
        from .lib.livepanel import LivePanel
        live_handler = Registry().get('presentation_plugin').media_item.message_listener.live_handler
        self.live_panel = LivePanel(Registry().get('live_controller'), live_handler)
        self.live_panel.attach()

    @staticmethod
    def _refresh_presentations():
        """Have the Presentations plugin look at its controllers again, as after a change in its settings."""
        presentations = Registry().get('presentation_plugin')
        if presentations is not None and presentations.is_active():
            for event in ('mediaitem_suffix_reset', 'mediaitem_presentation_rebuild', 'mediaitem_suffixes'):
                Registry().execute(event)

    def initialise(self):
        super().initialise()
        replaced_now = self._use_wps()
        if self.original_controller is not None:
            self._separate_previews()
            self._attach_live_panel()
        if replaced_now:
            self._refresh_presentations()

    def finalise(self):
        """
        Give OpenLP its own controller back when the plugin is set to inactive. Not when OpenLP closes: the
        Presentations plugin still has to close the presentations then.
        """
        super().finalise()
        if self.is_active() or self.original_controller is None:
            return
        controllers = Registry().get('presentation_plugin').controllers
        controllers[CONTROLLER].kill()
        controllers[CONTROLLER] = self.original_controller
        self.original_controller = None
        self.live_panel.detach()
        # Uncovers the class's own methods
        handler = self._preview_handler()
        del handler.add_handler, handler.shutdown
        self._refresh_presentations()
