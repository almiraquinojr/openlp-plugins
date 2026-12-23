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
Notices that the live item ended, and does what was chosen for it.
"""
import logging

from PyQt5 import QtCore

from openlp.core.common.mixins import RegistryProperties
from openlp.core.ui import HideMode
from openlp.core.ui.media import is_looping_playback

from .countdown import get_countdown
from .ending import Action, actions_for, get_ending

log = logging.getLogger(__name__)


class Advancer(QtCore.QObject, RegistryProperties):
    """
    A video or audio item ends when it was played to its end, not when it is stopped by hand. An item with slides ends
    when its last slide was on the screen for the chosen time. A countdown ends when it reaches zero. In each case the
    time to wait is counted by ``timer``.
    """
    def __init__(self, countdown_runner):
        """
        :param countdown_runner: The ``CountdownRunner``, which knows when a countdown is over.
        """
        super().__init__()
        self.countdown_runner = countdown_runner
        self.timer = QtCore.QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.on_timeout)
        # The live item the timer runs for
        self.waiting_for = None

    def start(self):
        self.media_controller.vlc_live_media_stop.connect(self.on_media_ended)
        live = self.live_controller
        live.slidecontroller_changed.connect(self.on_live_changed)
        original_add = live.add_service_manager_item

        def add_service_manager_item(item, slide_no):
            before = live.service_item
            original_add(item, slide_no)
            # Not when it was live already, and only another slide was chosen
            if live.service_item is not before and get_countdown(live.service_item):
                self.show_live_item()
        # Items go live with this, by hand too. Being edited or drawn again does not, and leaves the screen as it is.
        live.add_service_manager_item = add_service_manager_item

    def stop(self):
        self.cancel()
        # Uncovers the class's own method
        del self.live_controller.add_service_manager_item
        self.media_controller.vlc_live_media_stop.disconnect(self.on_media_ended)
        self.live_controller.slidecontroller_changed.disconnect(self.on_live_changed)

    def cancel(self):
        self.timer.stop()
        self.waiting_for = None

    def find_live_item(self):
        """
        :return: The position in the service of the item that is live, or None.
        """
        live_item = self.live_controller.service_item
        if live_item is None:
            return None
        ending = get_ending(live_item)
        items = [entry['service_item'] for entry in self.service_manager.service_items]
        for position, item in enumerate(items):
            if item.unique_identifier == live_item.unique_identifier:
                return position
        # OpenLP gives an item with a theme of its own another identifier when it is edited
        for position, item in enumerate(items):
            if ending is not None and get_ending(item) is ending:
                return position
        return None

    def live_ending(self):
        """
        :return: The ``Ending`` of the live item, or None when there is nothing to do for it.
        """
        position = self.find_live_item()
        if position is None:
            return None
        item = self.service_manager.service_items[position]['service_item']
        ending = get_ending(item)
        if ending is None or ending.action == Action.Nothing or ending.action not in actions_for(item):
            return None
        return ending

    def is_at_end(self):
        """
        Whether the live item is still at its end, so that the time counts.
        """
        live = self.live_controller
        if live.service_item is None:
            return False
        if live.service_item.is_media():
            return not live.media_info.is_playing and not is_looping_playback(live)
        if get_countdown(live.service_item):
            return live.current_hide_mode is None and self.countdown_runner.is_over()
        return (live.current_hide_mode is None and not live.play_slides_loop.isChecked() and
                live.preview_widget.current_slide_number() == live.preview_widget.slide_count() - 1)

    def wait(self, ending):
        self.waiting_for = self.live_controller.service_item
        self.timer.start(ending.seconds * 1000)

    def on_media_ended(self):
        """
        VLC played the live media to its end. That can also be the background of a theme, or the audio of a song.
        """
        item = self.live_controller.service_item
        if item is None or not item.is_media() or is_looping_playback(self.live_controller):
            return
        ending = self.live_ending()
        if ending is not None:
            # Also without a time to wait: this lets OpenLP stop the player first
            self.wait(ending)

    def on_live_changed(self):
        """
        Another item or slide is live, or the screen was blanked or unblanked. OpenLP also tells this when nothing
        changed, so the time that is running has to go on.
        """
        item = self.live_controller.service_item
        if self.waiting_for is not None and (item is not self.waiting_for or not self.is_at_end()):
            # OpenLP makes a copy of the item each time it goes live
            self.cancel()
        if item is None or item.is_media() or self.waiting_for is not None:
            return
        ending = self.live_ending()
        if ending is not None and self.is_at_end():
            self.wait(ending)

    def on_timeout(self):
        is_due = self.live_controller.service_item is self.waiting_for and self.is_at_end()
        self.waiting_for = None
        # It can have been changed in the meantime
        ending = self.live_ending() if is_due else None
        if ending is not None:
            self.act(ending)

    def act(self, ending):
        """
        Do what was chosen.
        """
        log.info('The live item ended: %s', ending.action)
        if ending.action == Action.Again:
            self.media_controller.media_play(self.live_controller)
        elif ending.action == Action.Blank:
            self.live_controller.set_hide_mode(HideMode.Blank)
        elif ending.action == Action.Theme:
            self.live_controller.set_hide_mode(HideMode.Theme)
        else:
            item = self.find_target(ending)
            if item is None:
                log.warning('There is no item to go to')
            else:
                self.go_to(item)

    def find_target(self, ending):
        """
        :return: The item to go to, or None. Items that OpenLP cannot show are skipped, as it would ask for a click.
        """
        items = [entry['service_item'] for entry in self.service_manager.service_items]
        if ending.action == Action.Next:
            items = items[self.find_live_item() + 1:]
        else:
            items = [item for item in items if get_ending(item) and get_ending(item).id == ending.target]
        return next((item for item in items if item.is_valid), None)

    def go_to(self, item):
        self.service_manager.set_item_by_uuid(item.unique_identifier)
        live = self.live_controller
        if live.service_item is None or live.service_item.unique_identifier != item.unique_identifier:
            return
        self.show_live_item()

    def show_live_item(self):
        """
        Have the live item be on the screen, and play.
        """
        live = self.live_controller
        if live.service_item.is_media():
            # OpenLP waits for the play button, unless it is set to start media by itself
            if not live.media_info.is_playing and live.controller_type in self.media_controller.current_media_players:
                self.media_controller.media_play(live)
        elif live.current_hide_mode is not None:
            # OpenLP blanks the screen when a video ends
            live.set_hide_mode(None)
            if live.service_item.requires_media():
                # OpenLP only shows the video of the theme for songs. The Tweaks plugin has it do so in general.
                self.media_controller.media_unblank([live.service_item, True])
