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
Shows an edited song or custom slides in the service at once.
"""
from PyQt5 import QtCore, QtWidgets
from sqlalchemy import event

from openlp.core.common.i18n import translate
from openlp.core.common.registry import Registry
from openlp.core.lib import ServiceItemContext
from openlp.plugins.custom.lib.db import CustomSlide
from openlp.plugins.songs.lib.db import Song

from .tweak import Tweak

SONGS, CUSTOM = 'songs', 'custom'
# What the user chose for the item in the service, and OpenLP does not keep when it replaces an item
KEPT = ('from_plugin', 'auto_play_slides_once', 'auto_play_slides_loop', 'timed_slide_interval')
# How long to wait when OpenLP is drawing the list of the service, in milliseconds
RETRY_DELAY = 100


class ServiceUpdate(Tweak):
    """
    A service has copies of its songs and custom slides. OpenLP only replaces the copy that is edited from the service
    itself, and with "Update service from song edit" a song that is edited in the library. Not custom slides, nor what
    is edited from Preview. And it loses some of what was chosen for the item in the service.

    OpenLP announces every song and custom slides it saves. Here, all copies of it are then made again. That is done
    when OpenLP is finished with the edit, as it can replace the item too, and as the Interactive Editor saves the
    backgrounds of the slides after the text.
    """
    key = 'update service'
    readme_section = 'edited-songs-and-custom-slides-change-in-the-service'
    is_on_by_default = True

    def __init__(self):
        super().__init__()
        # By the name of the plugin and the ID: the rows of the service as OpenLP has them, each with its item before
        # the edit
        self.edited = {}
        # In the same way: the theme of the song or custom slides itself, before it was last set
        self.previous_themes = {}
        self.timer = QtCore.QTimer()
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.update_service)

    def title(self):
        return translate('TweaksPlugin', 'Edited songs and custom slides change in the service')

    def description(self):
        return translate('TweaksPlugin', 'As soon as they are saved, also when they are live.')

    def apply(self):
        # active_history: get the old value from the database if needed
        event.listen(Song.theme_name, 'set', self.on_song_theme_set, active_history=True)
        event.listen(CustomSlide.theme_name, 'set', self.on_custom_theme_set, active_history=True)
        Registry().register_function('song_changed', self.on_song_changed)
        Registry().register_function('custom_changed', self.on_custom_changed)

    def remove(self):
        Registry().remove_function('song_changed', self.on_song_changed)
        Registry().remove_function('custom_changed', self.on_custom_changed)
        event.remove(Song.theme_name, 'set', self.on_song_theme_set)
        event.remove(CustomSlide.theme_name, 'set', self.on_custom_theme_set)
        self.timer.stop()
        self.edited.clear()
        self.previous_themes.clear()

    def on_song_theme_set(self, song, _theme, previous_theme, _initiator):
        self.previous_themes[SONGS, song.id] = previous_theme

    def on_custom_theme_set(self, custom_slide, _theme, previous_theme, _initiator):
        self.previous_themes[CUSTOM, custom_slide.id] = previous_theme

    def on_song_changed(self, song_id):
        self.on_changed(SONGS, song_id)

    def on_custom_changed(self, custom_id):
        self.on_changed(CUSTOM, custom_id)

    def on_changed(self, name, item_id):
        """
        A song or custom slides were saved.

        :param name: The name of its plugin
        :param item_id: Its ID in the database of that plugin
        """
        rows = [(row, row['service_item']) for row in Registry().get('service_manager').service_items
                if row['service_item'].name == name and row['service_item'].edit_id == item_id]
        if rows:
            self.edited.setdefault((name, item_id), rows)
            self.timer.start(0)

    def update_service(self):
        """
        Replace the items in the service that were edited, and those in Preview and Live that came from there.
        """
        manager = Registry().get('service_manager')
        if manager.is_running_repaint:
            # OpenLP handles events while it draws the list
            self.timer.start(RETRY_DELAY)
            return
        edited, self.edited = self.edited, {}
        new_items = []
        for (name, item_id), rows in edited.items():
            previous_theme = self.previous_themes.pop((name, item_id), None)
            for row, old_item in rows:
                # One for each row, as each has its own notes, theme and so on
                item = self.build_item(name, item_id)
                if item is not None:
                    self.keep_choices(item, old_item, previous_theme)
                    # Page the slides now, which handles events too: the row can be gone after it
                    item.display_slides
                    new_items.append((row, item))
        is_replaced = False
        for row, item in new_items:
            if any(row is other for other in manager.service_items):
                row['service_item'] = item
                is_replaced = True
        if not is_replaced:
            return
        selected, slide = manager.find_service_item()
        if selected != -1:
            slide = min(slide, len(manager.service_items[selected]['service_item'].get_frames()) - 1)
        manager.repaint_service_list(selected, slide)
        manager.set_modified()
        for controller in (Registry().get('preview_controller'), Registry().get('live_controller')):
            for _, item in new_items:
                if controller.service_item is not None and controller.service_item == item:
                    self.show_item(controller, item)

    @staticmethod
    def build_item(name, item_id):
        """
        Make a service item, as OpenLP does when it is added to the service.
        """
        list_item = QtWidgets.QListWidgetItem()
        list_item.setData(QtCore.Qt.UserRole, item_id)
        return Registry().get(name).build_service_item(list_item, context=ServiceItemContext.Service)

    @staticmethod
    def keep_choices(item, old_item, previous_theme):
        """
        Give a new item what the user chose in the service for the one it replaces.

        :param item: The new item
        :param old_item: The item it replaces
        :param previous_theme: The theme that the song or custom slides had before the edit
        """
        new_theme = item.theme
        # Notes, and what other plugins keep in this way
        item.merge(old_item)
        for name in KEPT:
            setattr(item, name, getattr(old_item, name))
        if item.requires_audio() and old_item.requires_audio():
            item.will_auto_start = old_item.will_auto_start
        # A theme that was chosen for the item in the service stays. Otherwise it is the one of the song.
        has_own_theme = old_item.theme_overwritten or (old_item.theme or None) != (previous_theme or None)
        item.theme = old_item.theme if has_own_theme else new_theme
        item.theme_overwritten = old_item.theme_overwritten
        item.from_service = True
        # merge() gives it a new one when there is a theme, and then it is not the one that is live any more
        item.unique_identifier = old_item.unique_identifier
        item.render_text_items()

    @staticmethod
    def show_item(controller, item):
        """
        Show the new item in Preview or Live in the place of the old one, on the same slide. This is OpenLP's
        replace_service_manager_item(), but a hidden screen stays hidden, slides that play go on, and the last slide is
        shown when the current one is gone.

        :param controller: The slide controller, which has the old item
        :param item: The new item
        """
        old_item = controller.service_item
        if all(getattr(item, name) == getattr(old_item, name) for name in (
                'title', 'theme', 'rendered_slides', 'display_slides', 'background_audio')):
            # Nothing to see, so do not disturb the screen
            return
        play = None
        if controller.is_live and controller.play_slides_loop.isChecked():
            play = controller.on_play_slides_loop
        elif controller.is_live and controller.play_slides_once.isChecked():
            play = controller.on_play_slides_once
        slide = max(0, min(controller.preview_widget.current_slide_number(), len(item.get_frames()) - 1))
        # This keeps the screen hidden
        Registry().set_flag('replace service manager item', True)
        try:
            controller._process_item(item, slide, is_reloading=True)
            if play is not None:
                play(True)
        finally:
            Registry().set_flag('replace service manager item', False)
