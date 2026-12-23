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
Has the background video of a theme follow the screen, when that is blanked and shown again.
"""
from openlp.core.common.mixins import RegistryProperties
from openlp.core.common.registry import Registry

# The items with text, besides songs. A countdown is a custom slide for OpenLP.
NAMES = ['custom', 'bibles']


class VideoBlanking(RegistryProperties):
    """
    OpenLP only does this for songs. With other items that go live while the screen is blanked, the video plays but is
    not shown, also not once the screen is. This plugin has items go live in just that case, and then shows the screen.
    """
    def __init__(self):
        self.functions = []

    def start(self):
        for name in NAMES:
            for event, function in ((f'{name}_blank', self.media_controller.media_blank),
                                    (f'{name}_unblank', self.media_controller.media_unblank)):
                # In case a later OpenLP does it
                if not Registry().has_function(event):
                    Registry().register_function(event, function)
                    self.functions.append((event, function))

    def stop(self):
        for event, function in self.functions:
            Registry().remove_function(event, function)
        self.functions = []
