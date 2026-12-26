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
Tests for the tweak that shows an edited song or custom slides in the service. ``service_session.py`` does so in a real
OpenLP.
"""
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from openlp.core.lib.serviceitem import ServiceItem
from openlp.plugins.custom.lib.db import CustomSlide
from openlp.plugins.songs.lib.db import Song
from tweaks.lib.serviceupdate import ServiceUpdate

CLASSES = {'songs': Song, 'custom': CustomSlide}


class Library:
    """Stands in for the media item of a plugin, with one song or custom slides"""
    def __init__(self, name, registry):
        self.name = name
        self.registry = registry
        self.saved = CLASSES[name](id=7, theme_name=None)
        self.text = 'Old text'

    def build_service_item(self, list_item, context):
        assert list_item.data(0x100) == self.saved.id
        item = ServiceItem(SimpleNamespace(name=self.name))
        item.add_icon()
        item.edit_id = self.saved.id
        item.theme = self.saved.theme_name
        for text in self.text.split('|'):
            item.add_from_text(text)
        return item

    def save(self, text, theme=None):
        self.text = text
        self.saved.theme_name = theme
        self.registry.execute({'songs': 'song_changed', 'custom': 'custom_changed'}[self.name], self.saved.id)


@pytest.fixture
def manager(settings, registry):
    manager = SimpleNamespace(service_items=[], is_running_repaint=False,
                              repaint_service_list=MagicMock(), set_modified=MagicMock())
    manager.find_service_item = lambda: (len(manager.service_items) - 1, 2)
    registry.register('service_manager', manager)
    registry.register('renderer', SimpleNamespace(format_slide=lambda text, item: [text]))
    for name in ('preview_controller', 'live_controller'):
        registry.register(name, MagicMock(service_item=None, is_live=name.startswith('live')))
    return manager


@pytest.fixture
def tweak(manager):
    tweak = ServiceUpdate()
    tweak.set_applied(True)
    yield tweak
    tweak.set_applied(False)


@pytest.fixture(params=['songs', 'custom'])
def library(request, registry, tweak):
    library = Library(request.param, registry)
    registry.register(library.name, library)
    return library


def add(manager, library):
    item = library.build_service_item(MagicMock(data=lambda role: library.saved.id), None)
    item.from_service = True
    manager.service_items.append({'service_item': item, 'expanded': True})
    return item


def texts(manager):
    return [[slide['text'] for slide in row['service_item'].slides] for row in manager.service_items]


def is_updated(manager, text):
    return lambda: texts(manager) == [[text]] * len(manager.service_items)


def test_all_copies_change_and_keep_their_own_choices(manager, library, qtbot):
    first, second = add(manager, library), add(manager, library)
    first.notes, second.notes = 'First', 'Second'
    second.auto_play_slides_loop, second.timed_slide_interval = True, 5
    library.save('New text')
    qtbot.waitUntil(is_updated(manager, 'New text'))
    new = [row['service_item'] for row in manager.service_items]
    assert [item.unique_identifier for item in new] == [first.unique_identifier, second.unique_identifier]
    assert [item.notes for item in new] == ['First', 'Second']
    assert [(item.auto_play_slides_loop, item.timed_slide_interval) for item in new] == [(False, 0), (True, 5)]
    assert all(item.from_service for item in new)
    # The same item is selected, and its last slide as it has fewer now
    manager.repaint_service_list.assert_called_once_with(1, 0)
    manager.set_modified.assert_called_once_with()


def test_other_items_stay(manager, library, qtbot):
    edited, other, other_plugin = (add(manager, library) for _ in range(3))
    other.edit_id = 8
    other_plugin.name = 'bibles'
    library.save('New text')
    qtbot.waitUntil(lambda: manager.service_items[0]['service_item'] is not edited)
    assert [row['service_item'] for row in manager.service_items[1:]] == [other, other_plugin]
    assert texts(manager) == [['New text'], ['Old text'], ['Old text']]


@pytest.mark.parametrize('in_service, is_overwritten, expected', [
    ('before', False, 'after'),    # The theme of the song
    ('chosen', False, 'chosen'),   # Another was chosen in the service
    (None, True, None),            # "Default" was chosen in the service
])
def test_theme(manager, library, qtbot, in_service, is_overwritten, expected):
    library.saved.theme_name = 'before'
    item = add(manager, library)
    item.theme, item.theme_overwritten = in_service, is_overwritten
    library.save('New text', 'after')
    qtbot.waitUntil(is_updated(manager, 'New text'))
    new = manager.service_items[0]['service_item']
    assert (new.theme, new.theme_overwritten) == (expected, is_overwritten)
    assert new.unique_identifier == item.unique_identifier


def test_theme_is_removed(manager, library, qtbot):
    library.saved.theme_name = 'before'
    add(manager, library)
    library.save('New text', None)
    qtbot.waitUntil(is_updated(manager, 'New text'))
    assert manager.service_items[0]['service_item'].theme is None


def test_what_openlp_lost_is_restored(manager, library, qtbot):
    # Editing from the service: OpenLP replaces the item itself, before the tweak does
    item = add(manager, library)
    item.auto_play_slides_loop = True
    library.save('New text')
    replaced = library.build_service_item(MagicMock(data=lambda role: library.saved.id), None)
    manager.service_items[0]['service_item'] = replaced
    qtbot.waitUntil(lambda: manager.service_items[0]['service_item'] is not replaced)
    new = manager.service_items[0]['service_item']
    assert new.auto_play_slides_loop and new.unique_identifier == item.unique_identifier


def test_waits_while_the_list_is_drawn(manager, library, qtbot):
    item = add(manager, library)
    manager.is_running_repaint = True
    library.save('New text')
    qtbot.wait(50)
    assert manager.service_items[0]['service_item'] is item
    manager.is_running_repaint = False
    qtbot.waitUntil(is_updated(manager, 'New text'))


def test_removed_row_stays_removed(manager, library, qtbot):
    add(manager, library)
    library.save('New text')
    manager.service_items.clear()
    qtbot.wait(50)
    assert manager.service_items == []
    manager.set_modified.assert_not_called()


@pytest.mark.parametrize('is_playing', [False, True])
def test_live_changes_on_its_slide(manager, library, registry, qtbot, is_playing):
    library.text = 'One|Two|Three'
    live = registry.get('live_controller')
    live.service_item = add(manager, library)
    live.preview_widget.current_slide_number.return_value = 2
    live.play_slides_loop.isChecked.return_value = is_playing
    live.play_slides_once.isChecked.return_value = False
    library.save('One|Two, edited')
    qtbot.waitUntil(lambda: live._process_item.called)
    live._process_item.assert_called_once_with(manager.service_items[0]['service_item'], 1, is_reloading=True)
    assert live.on_play_slides_loop.called is is_playing
    registry.get('preview_controller')._process_item.assert_not_called()


def test_live_is_not_disturbed(manager, library, registry, qtbot):
    live = registry.get('live_controller')
    item = live.service_item = add(manager, library)
    library.save('Old text')
    qtbot.waitUntil(lambda: manager.service_items[0]['service_item'] is not item)
    qtbot.wait(20)
    live._process_item.assert_not_called()


def test_turning_it_off(manager, library, tweak, qtbot):
    item = add(manager, library)
    library.save('New text')
    tweak.set_applied(False)
    library.save('Newer text', 'theme')
    qtbot.wait(50)
    assert manager.service_items[0]['service_item'] is item
    assert not tweak.previous_themes
