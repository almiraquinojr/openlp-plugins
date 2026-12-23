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
Service Automation community plugin.

OpenLP 3.1.x loads it from ``<data folder>/contrib/plugins/serviceautomation/``, so it works with an official
build without rebuilding OpenLP. It uses relative imports so the folder can live anywhere the loader finds it.

For each item of the service, the user can choose when it starts, and what happens when it ends. An item
can also be a countdown.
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

from .lib.advancer import Advancer
from .lib.blanking import VideoBlanking
from .lib.countdown import CountdownRunner
from .lib.ending import keep_in_service_files
from .lib.schedule import Scheduler
from .lib.servicelist import ServiceList

log = logging.getLogger(__name__)

__version__ = '0.1.0'

# The 3.1.x releases this plugin was written for: 3.1.7 and later
SUPPORTED_SERIES = (3, 1)
FIRST_SUPPORTED_PATCH = 7

# Settings.value() raises KeyError for unknown keys, and State reads the status while the plugin is constructed
Settings.extend_default_settings({'service_automation/status': PluginStatus.Active})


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


class ServiceAutomationPlugin(Plugin):
    """
    Starts items of the service by itself: at a time, or when another one ends.
    """
    def __init__(self):
        super().__init__('service_automation', version=__version__)
        self.weight = -1
        self.advancer = None
        self.countdown_runner = None
        self.scheduler = None
        self.service_list = None
        self.video_blanking = VideoBlanking()
        # UiIcons() first, as it sets qtawesome's default colour from the palette
        UiIcons()
        color = {'color': 'white'} if is_ui_theme_dark() else {}
        self.icon_path = qta.icon('mdi.skip-next-circle-outline', **color)
        self.start_icon = qta.icon('mdi.clock-start', **color)
        self.countdown_icon = qta.icon('mdi.timer-outline', **color)
        self.icon = self.icon_path
        # The State name must match the Registry key, which RegistryBase derives from the class name
        # (ServiceAutomationPlugin -> 'service_automation_plugin')
        State().add_service('service_automation', self.weight, is_plugin=True)
        State().update_pre_conditions('service_automation', self.check_pre_conditions())
        if self.check_pre_conditions():
            keep_in_service_files()

    def check_pre_conditions(self):
        return is_supported(get_version()['version'])

    def initialise(self):
        super().initialise()
        if self.advancer is None:
            self.video_blanking.start()
            self.countdown_runner = CountdownRunner()
            self.countdown_runner.start()
            advancer = Advancer(self.countdown_runner)
            advancer.start()
            self.advancer = advancer
            self.service_list = ServiceList(self.icon, self.start_icon, self.countdown_icon, advancer.on_live_changed)
            self.service_list.add()
            self.scheduler = Scheduler(advancer)
            self.scheduler.start()

    def finalise(self):
        """
        Have OpenLP as it was, when the plugin is set to inactive. When OpenLP closes, only nothing may happen anymore.
        """
        super().finalise()
        if self.advancer is None:
            return
        self.scheduler.stop()
        self.scheduler = None
        self.advancer.stop()
        self.advancer = None
        self.video_blanking.stop()
        self.countdown_runner.stop()
        self.countdown_runner = None
        if not self.is_active():
            self.service_list.remove()

    @staticmethod
    def about():
        return translate('ServiceAutomationPlugin', '<strong>Service Automation</strong><br />Starts items of the '
                         'service by itself: at a time, or when another one ends, such as a welcome image after a '
                         'video. Right-click an item in the service and choose <em>Start at Time of Day</em> '
                         'or <em>When It Ends</em>. The toolbar of the service has a button to add a countdown.')

    def set_plugin_text_strings(self):
        """
        The names OpenLP shows for the plugin.
        """
        name = translate('ServiceAutomationPlugin', 'Service Automation')
        self.text_strings[StringContent.Name] = {'singular': name, 'plural': name}
        self.text_strings[StringContent.VisibleName] = {'title': name}
