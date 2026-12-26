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
Tweaks community plugin.

OpenLP 3.1.x loads it from ``<data folder>/contrib/plugins/tweaks/``, so it works with an official build without
rebuilding OpenLP. It uses relative imports so the folder can live anywhere the loader finds it.

Each tweak is a small correction of OpenLP, made while it runs. The user chooses them in the settings.
"""
import logging
import re

import qtawesome as qta

from openlp.core.common.i18n import translate
from openlp.core.common.settings import Settings
from openlp.core.lib.plugin import Plugin, PluginStatus, StringContent
from openlp.core.state import State
from openlp.core.ui.icons import UiIcons
from openlp.core.ui.style import is_ui_theme_dark
from openlp.core.version import get_version

from .lib.hiddenvideo import HiddenVideo
from .lib.serviceupdate import ServiceUpdate
from .lib.themevideo import ThemeVideo
from .lib.tweakstab import TweaksTab

log = logging.getLogger(__name__)

__version__ = '0.2.0'

# The 3.1.x releases this plugin was written for: 3.1.7 and later
SUPPORTED_SERIES = (3, 1)
FIRST_SUPPORTED_PATCH = 7

# In the order of the settings tab
TWEAKS = [ThemeVideo, HiddenVideo, ServiceUpdate]

# Settings.value() raises KeyError for unknown keys, and State reads the status while the plugin is constructed
Settings.extend_default_settings({
    'tweaks/status': PluginStatus.Active,
    **{tweak.setting(): tweak.is_on_by_default for tweak in TWEAKS},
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


class TweaksPlugin(Plugin):
    """
    Applies the tweaks the user chose.
    """
    def __init__(self):
        super().__init__('tweaks', settings_tab_class=TweaksTab, version=__version__)
        self.weight = -1
        self.tweaks = [tweak() for tweak in TWEAKS]
        # UiIcons() first, as it sets qtawesome's default colour from the palette
        UiIcons()
        self.icon_path = qta.icon('mdi.tune', **({'color': 'white'} if is_ui_theme_dark() else {}))
        self.icon = self.icon_path
        # The State name must match the Registry key, which RegistryBase derives from the class name
        # (TweaksPlugin -> 'tweaks_plugin')
        State().add_service('tweaks', self.weight, is_plugin=True)
        State().update_pre_conditions('tweaks', self.check_pre_conditions())

    def check_pre_conditions(self):
        return is_supported(get_version()['version'])

    def create_settings_tab(self, parent):
        self.settings_tab = self.settings_tab_class(parent, self.name, self.get_visible_name(), self.icon_path,
                                                    self.tweaks)

    def initialise(self):
        super().initialise()
        self.update_tweaks()

    def finalise(self):
        """
        Have OpenLP as it was, when the plugin is set to inactive. Not when OpenLP closes: that needs no change.
        """
        super().finalise()
        if not self.is_active():
            self.update_tweaks()

    def config_update(self):
        """
        Called when the settings were saved.
        """
        super().config_update()
        self.update_tweaks()

    def update_tweaks(self):
        """
        Apply the chosen tweaks and remove the others. One that fails does not keep the rest from working.
        """
        for tweak in self.tweaks:
            try:
                tweak.set_applied(self.is_active() and self.settings.value(tweak.setting()))
            except Exception:
                log.exception('Could not change the tweak "%s"', tweak.key)

    @staticmethod
    def about():
        return translate('TweaksPlugin', '<strong>Tweaks</strong><br />Small corrections of OpenLP. Choose which ones '
                         'to apply in <em>Settings &gt; Configure OpenLP &gt; Tweaks</em>.')

    def set_plugin_text_strings(self):
        """
        The names OpenLP shows for the plugin.
        """
        name = translate('TweaksPlugin', 'Tweaks')
        self.text_strings[StringContent.Name] = {'singular': name, 'plural': name}
        self.text_strings[StringContent.VisibleName] = {'title': name}
