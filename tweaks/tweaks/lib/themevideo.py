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
Keeps the background video of a theme on the screen: when it starts again, and when the next song has the same one.
"""
import logging
from pathlib import Path

from openlp.core.common.i18n import translate
from openlp.core.common.registry import Registry
from openlp.core.lib.serviceitem import ItemCapabilities
from openlp.core.ui import DisplayControllerType, HideMode
from openlp.core.ui.media import MediaType

from .tweak import Tweak

log = logging.getLogger(__name__)

# VLC's own limit. It is over 7 days of a video of 10 seconds, and OpenLP starts the video again after that.
REPEATS = 65535


class ThemeVideo(Tweak):
    """
    OpenLP repeats a theme's video by stopping the player at the end and starting it again, and loads the video again
    with every item, also when it is the same one. Both close and open VLC's video output, which shows as black.

    Here VLC gets to repeat the video by itself, and a video that is needed again is left alone. The repeating is an
    option of the video, not of VLC as "VLC arguments" in OpenLP's settings are: those would repeat the videos of the
    Media plugin too.
    """
    key = 'theme video'
    readme_section = 'no-black-screen-with-theme-background-videos'
    is_on_by_default = True

    def title(self):
        return translate('TweaksPlugin', 'No black screen with theme background videos')

    def description(self):
        return translate('TweaksPlugin', 'When they loop, and between songs.')

    def apply(self):
        # What the live video was loaded as, once that was done here
        self.live_media = None
        self.media_controller = Registry().get('media_controller')
        self.player = self.media_controller.vlc_playerpl
        original_load, original_load_video = self.player.load, self.media_controller.load_video

        def load(controller, output_display, file):
            is_loaded = original_load(controller, output_display, file)
            if is_loaded and is_theme_video(controller.media_info):
                repeat(controller.vlc_media)
            return is_loaded

        def load_video(source, service_item, is_theme_background=False):
            is_live = source == DisplayControllerType.Live
            live = self.media_controller.live_controller
            if is_live and is_theme_background and self.is_playing_for(service_item):
                # OpenLP measures the video at this point. It is the same one.
                service_item.media_length = live.media_info.length
                live.output_has_changed()
                return True
            is_loaded = original_load_video(source, service_item, is_theme_background)
            if is_live:
                self.live_media = getattr(live, 'vlc_media', None)
            return is_loaded
        self.player.load = load
        self.media_controller.load_video = load_video

    def remove(self):
        # Uncovers the classes' own methods
        del self.player.load, self.media_controller.load_video

    def is_playing_for(self, service_item):
        """
        Whether the live video is the one an item needs, and is on the screen as it should be. In all other cases it is
        up to OpenLP.
        """
        controller = self.media_controller
        live = controller.live_controller
        if service_item.is_capable(ItemCapabilities.HasBackgroundAudio) or \
                not service_item.is_capable(ItemCapabilities.HasBackgroundVideo):
            return False
        # A video from before the tweak was turned on does not repeat by itself
        if self.live_media is None or self.live_media is not live.vlc_media:
            return False
        if live.controller_type not in controller.current_media_players or controller.live_kill_timer.isActive() or \
                live.current_hide_mode in (HideMode.Blank, HideMode.Screen):
            return False
        if not is_theme_video(live.media_info) or not live.media_info.is_playing or \
                not live.vlc_media_player.is_playing():
            return False
        if not is_same_video(live.media_info.file_info[0], service_item.video_file_name):
            return False
        # Whether OpenLP would start it by itself. It does this again if it gets to load the video.
        controller.decide_autoplay(service_item, live)
        return controller.will_autoplay_media


def is_theme_video(media_info):
    """
    Whether a video is the background of a theme. ``is_theme_background`` alone does not tell: it is also set for a
    video of the Media plugin that is previewed while the theme has a video.
    """
    return bool(media_info.is_theme_background and media_info.is_background and
                media_info.media_type == MediaType.Video)


def repeat(media_list):
    """
    Have VLC repeat the only video in a list.

    :param media_list: The ``vlc.MediaList``.
    """
    media_list.lock()
    try:
        media = media_list.item_at_index(0)
    finally:
        media_list.unlock()
    if media is None:
        log.warning('No video to repeat')
        return
    media.add_option(f':input-repeat={REPEATS}')


def is_same_video(first, second):
    """
    Whether two files are the same video. Each theme has a copy of its own, so the folders do not matter.
    """
    first, second = Path(first), Path(second)
    try:
        return first.name == second.name and first.stat().st_size == second.stat().st_size
    except OSError:
        return False
