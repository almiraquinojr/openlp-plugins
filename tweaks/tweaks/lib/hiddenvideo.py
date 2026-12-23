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
Shows the background video of a theme again after the screen was hidden.
"""
from openlp.core.common.i18n import translate
from openlp.core.common.registry import Registry
from openlp.core.ui import HideMode

from .tweak import Tweak

# The items with text, which get the background of a theme
SONGS, OTHERS = 'songs', ['custom', 'bibles']


class HiddenVideo(Tweak):
    """
    OpenLP hides a theme's video with a black screen and with the desktop, and leaves it playing. It does not show it
    again when "Show Theme" comes next. And it only does any of this for songs: with other items, the video stays
    in front of the desktop, and when they go live while the screen is hidden, it stays hidden when the screen is shown.

    OpenLP's live controller announces these changes by the name of the item's plugin. Here, OpenLP's own functions for
    songs are also used for the other items, and one is added that shows the video for "Show Theme".
    """
    key = 'hidden theme video'
    readme_section = 'theme-background-videos-come-back-after-a-hidden-screen'
    is_on_by_default = True

    def title(self):
        return translate('TweaksPlugin', 'Theme background videos come back after a hidden screen')

    def description(self):
        return translate('TweaksPlugin', 'After a black screen or the desktop.')

    def apply(self):
        self.media_controller = Registry().get('media_controller')
        self.functions = []
        for name in OTHERS:
            self.functions += [(f'{name}_blank', self.media_controller.media_blank),
                               (f'{name}_unblank', self.media_controller.media_unblank)]
        # After OpenLP's own, as they are called in this order
        self.functions += [(f'{name}_blank', self.on_hide) for name in [SONGS, *OTHERS]]
        for event, function in self.functions:
            Registry().register_function(event, function)

    def remove(self):
        for event, function in self.functions:
            Registry().remove_function(event, function)

    def on_hide(self, message):
        """
        The screen was hidden in one of the ways OpenLP has.

        :param message: The item, whether it is live, and the ``HideMode``.
        """
        _, is_live, hide_mode = message
        controller = self.media_controller
        live = controller.live_controller
        if not is_live or hide_mode != HideMode.Theme or controller.live_kill_timer.isActive() or \
                live.controller_type not in controller.current_media_players:
            return
        if live.media_info.is_theme_background and live.media_info.is_background:
            controller._media_set_visibility(live, True)
