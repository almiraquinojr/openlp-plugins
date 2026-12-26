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
Shows a song or custom slides in OpenLP's Preview panel as they are being edited.
"""
import copy
import logging

from openlp.plugins.songs.lib import VerseType

from .backgrounds import FORCED_SPLIT, set_slide_backgrounds
from .lyricsformatting import uppercase_song

log = logging.getLogger(__name__)


class PreviewLink:
    """
    Updates the Preview panel with unsaved edits, and puts it back as it was when the edit is cancelled.

    The edits go on a copy of the panel's service item. The original shares its slides with the service manager, so
    changing it would put unsaved text in the service. Only the Preview panel is ever changed, never Live.
    """
    def __init__(self, controller):
        """
        :param controller: The PreviewController, showing the item being edited
        """
        if controller.is_live:
            raise ValueError('Unsaved edits must not reach the Live controller')
        self.controller = controller
        self.original = controller.service_item
        self.edited = None
        self.original_row = controller.preview_widget.current_slide_number()
        self.shown = None
        self.finished = False

    def _add_slides(self, item, content):
        """
        Add the slides of the edited text to a service item without slides.
        """
        raise NotImplementedError

    def update(self, content, theme_name, slide_index=0, parts=()):
        """
        Show the text as it is now.

        :param content: The content of the interactive editor
        :param theme_name: The name of the item's theme
        :param slide_index: The slide to select
        :param parts: The parts of the text with their backgrounds, as Part
        """
        if self.finished:
            return
        # (By identity: service items compare equal when they are the same item)
        if self.controller.service_item is not (self.edited or self.original):
            # Something else was sent to Preview meanwhile (Save & Preview does that): leave it there from now on
            self.finished = True
            return
        to_show = (list(content), theme_name, list(parts))
        if to_show != self.shown:
            item = copy.copy(self.original)
            item.slides = []
            self._add_slides(item, content)
            set_slide_backgrounds(item.slides, parts)
            if theme_name:
                item.theme = theme_name
            item.render_text_items()
            if item.slides:
                # Paging the slides runs the event loop, so the editor may be closed before this returns
                item.display_slides
            if self.finished:
                return
            self._show(item, slide_index)
            self.edited = item
            self.shown = to_show
        elif slide_index != self.controller.preview_widget.current_slide_number():
            self._select(slide_index)

    def finish(self, restore):
        """
        Stop updating the Preview panel.

        :param restore: Put back the item as it was before the edits, unless something else was sent to Preview
        """
        if self.finished:
            return
        self.finished = True
        if restore and self.edited is not None and self.controller.service_item is self.edited:
            self._show(self.original, self.original_row)

    def _show(self, item, slide_index):
        controller = self.controller
        previous_theme = controller.service_item.theme
        controller.service_item = item
        if item.theme != previous_theme:
            controller._set_theme(item)
        if item.slides:
            controller.preview_display.load_verses(item.rendered_slides)
        controller.preview_widget.replace_service_item(item, controller.preview_widget.viewport().width(),
                                                       slide_index)
        self._select(slide_index)

    def _select(self, slide_index):
        if 0 <= slide_index < self.controller.preview_widget.slide_count():
            self.controller.preview_widget.change_slide(slide_index)
            self.controller.preview_display.go_to_slide(slide_index)


class SongPreviewLink(PreviewLink):
    """
    Shows a song. The content is a list of (verse_def, verse_text) tuples.
    """
    def _add_slides(self, item, content):
        for verse_def, verse_text in content:
            label = '{tag}{num}'.format(tag=VerseType.translated_tag(verse_def[0]).upper(), num=verse_def[1:])
            for text in verse_text.split(FORCED_SPLIT):
                text = text.strip()
                if text:
                    item.add_from_text(uppercase_song(text), label)


class CustomPreviewLink(PreviewLink):
    """
    Shows custom slides. The content is a list with the text of each slide.
    """
    def _add_slides(self, item, content):
        for text in content:
            item.add_from_text(text)
