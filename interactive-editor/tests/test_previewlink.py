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
Tests for showing unsaved edits in the Preview panel.
"""
from unittest.mock import MagicMock

import pytest

from interactiveeditor.lib.previewlink import CustomPreviewLink, SongPreviewLink
from openlp.core.common.registry import Registry
from openlp.core.lib.serviceitem import ServiceItem


@pytest.fixture
def controller(settings, state):
    """A stand-in for the PreviewController showing a song with two verses"""
    renderer = MagicMock()
    renderer.format_slide.side_effect = lambda text, item: [text]
    Registry().register('renderer', renderer)
    plugin = MagicMock()
    plugin.name = 'songs'
    item = ServiceItem(plugin)
    item.add_from_text('Old one', 'V1')
    item.add_from_text('Old two', 'V2')
    item.theme = 'Blue'
    mocked = MagicMock(is_live=False, service_item=item)
    mocked.preview_widget.current_slide_number.return_value = 1
    mocked.preview_widget.slide_count.return_value = 2
    return mocked


def _texts(item):
    return [slide['text'] for slide in item.slides]


def test_live_is_refused():
    """Unsaved edits can never be linked to Live"""
    with pytest.raises(ValueError):
        SongPreviewLink(MagicMock(is_live=True))


def test_update_leaves_the_original_alone(controller):
    """The edits are shown on a copy: the original shares its slides with the service"""
    original = controller.service_item
    SongPreviewLink(controller).update([('v1', 'New\n[--}{--]\nlines'), ('c1', 'Chorus')], 'Blue', 1)
    assert _texts(controller.service_item) == ['New', 'lines', 'Chorus']
    assert [slide['verse'] for slide in controller.service_item.slides] == ['V1', 'V1', 'C1']
    assert controller.service_item is not original
    assert _texts(original) == ['Old one', 'Old two']
    controller.preview_display.go_to_slide.assert_called_with(1)
    controller._set_theme.assert_not_called()


def test_theme_change(controller):
    """A new theme is applied to the panel"""
    SongPreviewLink(controller).update([('v1', 'New')], 'Red', 0)
    assert controller.service_item.theme == 'Red'
    controller._set_theme.assert_called_once_with(controller.service_item)


def test_moving_the_cursor_only_changes_slide(controller):
    """The slides are not rendered again when only the cursor moved"""
    link = SongPreviewLink(controller)
    link.update([('v1', 'New'), ('v2', 'Two')], 'Blue', 1)
    controller.preview_display.load_verses.reset_mock()
    link.update([('v1', 'New'), ('v2', 'Two')], 'Blue', 0)
    controller.preview_display.load_verses.assert_not_called()
    controller.preview_display.go_to_slide.assert_called_with(0)


@pytest.mark.parametrize('restore', [True, False])
def test_finish(controller, restore):
    """Cancelling puts the song back; saving does not. Later updates are ignored"""
    original = controller.service_item
    link = SongPreviewLink(controller)
    link.update([('v1', 'New')], 'Red', 0)
    edited = controller.service_item
    link.finish(restore)
    link.update([('v1', 'Later')], 'Red', 0)
    assert controller.service_item is (original if restore else edited)


def test_something_else_sent_to_preview(controller):
    """When another item was sent to Preview meanwhile, it is left there"""
    link = SongPreviewLink(controller)
    link.update([('v1', 'New')], 'Blue', 0)
    other = controller.service_item = ServiceItem(None)
    link.update([('v1', 'Newer')], 'Blue', 0)
    link.finish(restore=True)
    assert controller.service_item is other


def test_closed_while_rendering(controller):
    """Rendering runs the event loop: edits are not shown when the editor was cancelled meanwhile"""
    original = controller.service_item
    link = SongPreviewLink(controller)

    def cancel(text, item):
        link.finish(restore=True)
        return [text]
    Registry().get('renderer').format_slide.side_effect = cancel
    link.update([('v1', 'New')], 'Blue', 0)
    assert controller.service_item is original


def test_uppercase_songs(controller, settings):
    """OpenLP's uppercase songs setting is followed"""
    settings.setValue('songs/uppercase songs', True)
    SongPreviewLink(controller).update([('v1', 'New')], 'Blue', 0)
    assert _texts(controller.service_item) == ['{uc}New{/uc}']


def test_custom_slides(controller):
    """Custom slides are shown as they are: with their empty lines, and also when they are empty"""
    CustomPreviewLink(controller).update(['One\n\ntwo', '', 'Three'], 'Blue', 2)
    assert _texts(controller.service_item) == ['One\n\ntwo', '', 'Three']
    assert [slide['verse'] for slide in controller.service_item.slides] == ['1', '2', '3']
