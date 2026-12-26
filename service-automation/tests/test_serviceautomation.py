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
Tests for the plugin: what happens when an item ends, choosing it, and keeping it in the service file.

They use OpenLP's own service manager and service items. The live controller is a stand-in.
"""
import json
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from PyQt5 import QtCore, QtWidgets

from serviceautomation import serviceautomationplugin
from serviceautomation.serviceautomationplugin import ServiceAutomationPlugin, is_supported
from serviceautomation.lib import countdown as countdowns
from serviceautomation.lib.automationdialog import AutomationDialog
from serviceautomation.lib.countdown import Countdown, format_seconds, get_countdown, replace_time
from serviceautomation.lib.countdowndialog import CountdownDialog
from serviceautomation.lib.ending import Action, Ending, ensure_ending, get_ending, get_start, set_start
from serviceautomation.lib.clock import next_moment, show_time
from openlp.core.common.actions import ActionList
from openlp.core.lib import ItemCapabilities
from openlp.core.lib.plugin import PluginStatus
from openlp.core.lib.serviceitem import ServiceItem, ServiceItemType
from openlp.core.ui import HideMode
from openlp.core.ui.servicemanager import ServiceManager


class LiveController(QtCore.QObject):
    """What the plugin uses of OpenLP's live controller"""
    slidecontroller_changed = QtCore.pyqtSignal()
    is_live = True
    controller_type = 'live'

    def __init__(self):
        super().__init__()
        self.service_item = None
        self.current_hide_mode = None
        self.row = 0
        self.media_info = SimpleNamespace(is_playing=False)
        self.displays = [MagicMock()]
        self.preview_display = MagicMock()
        self.screen_capture = 'old'
        self.play_slides_loop = MagicMock(**{'isChecked.return_value': False})
        self.preview_widget = SimpleNamespace(current_slide_number=lambda: self.row,
                                              slide_count=lambda: len(self.service_item.slides))

    def add_service_manager_item(self, item, row):
        if row >= 0 and item == self.service_item:
            self.go_to(row)
        else:
            self.process_item(item, row)

    def process_item(self, item, row):
        # OpenLP makes a copy too
        self.service_item = copy_of(item)
        self.go_to(max(row, 0))

    def output_has_changed(self):
        self.slidecontroller_changed.emit()

    def replace_service_manager_item(self, item):
        if item == self.service_item:
            self.process_item(item, 0)

    def go_to(self, row):
        self.row = row
        self.slidecontroller_changed.emit()

    def set_hide_mode(self, hide_mode):
        self.current_hide_mode = hide_mode
        self.slidecontroller_changed.emit()


class MediaController(QtCore.QObject):
    """What the plugin uses of OpenLP's media controller"""
    vlc_live_media_stop = QtCore.pyqtSignal()

    def __init__(self, live):
        super().__init__()
        self.live = live
        self.current_media_players = {'live': None}
        self.shown = []
        self.vlc_live_media_stop.connect(self.stop)

    def media_unblank(self, message):
        self.shown.append(message[0])

    def media_play(self, live):
        live.media_info.is_playing = True
        live.set_hide_mode(None)

    def stop(self):
        self.live.media_info.is_playing = False
        self.live.set_hide_mode(HideMode.Blank)


def copy_of(item):
    copied = ServiceItem()
    copied.__dict__.update(item.__dict__)
    return copied


def make_item(title, slides=1, capability=None):
    item = ServiceItem()
    item.title = title
    item.name = 'media' if capability else 'custom'
    item.service_item_type = ServiceItemType.Command if capability else ServiceItemType.Text
    item.slides = [{'title': title, 'text': str(number), 'verse': str(number)} for number in range(slides)]
    item.unique_identifier = title
    item.add_icon()
    if capability:
        item.add_capability(capability)
    item.is_valid = True
    return item


@pytest.fixture
def openlp(settings, state, registry, qtbot, monkeypatch):
    """OpenLP with a service: a video, slides, a welcome image and a presentation, and the plugin."""
    monkeypatch.setattr(serviceautomationplugin, 'get_version', lambda: {'version': '3.1.7'})
    # It has the actions of the test before
    monkeypatch.setattr(ActionList, 'instance', None)
    monkeypatch.setattr(ActionList, 'shortcut_map', {})
    main_window = QtWidgets.QMainWindow()
    qtbot.addWidget(main_window)
    registry.register('main_window', main_window)
    registry.register('preview_controller', MagicMock())
    registry.register('theme_manager', MagicMock(**{'get_theme_names.return_value': ['Red', 'Blue']}))
    live = LiveController()
    registry.register('live_controller', live)
    media = MediaController(live)
    registry.register('media_controller', media)
    for name in ('add_media_suffixes', 'set_modified'):
        monkeypatch.setattr(ServiceManager, name, MagicMock())
    monkeypatch.setattr('openlp.core.ui.servicemanager.AppLocation.get_section_data_path', lambda section: None)
    manager = ServiceManager(main_window)
    manager.setup_ui(manager)
    items = [make_item('Video', capability=ItemCapabilities.RequiresMedia), make_item('Slides', 3),
             make_item('Welcome'), make_item('Talk')]
    items[3].service_item_type = ServiceItemType.Command

    def create_slides(self):
        self._rendered_slides = [{'text': slide['text'].replace('\n', '<br>'), 'chords': slide['text']}
                                 for slide in self.slides]
    monkeypatch.setattr(ServiceItem, '_create_slides', create_slides)
    monkeypatch.setattr(ServiceItem, 'get_frames', lambda self: self.slides)
    monkeypatch.setattr(ServiceItem, 'get_rendered_frame', lambda self, row, clean=False: str(row))
    manager.service_items = [{'service_item': item, 'order': number, 'expanded': False, 'selected': False}
                             for number, item in enumerate(items, start=1)]
    manager.repaint_service_list(0, -1)
    plugin = ServiceAutomationPlugin()
    plugin.initialise()
    yield SimpleNamespace(live=live, media=media, manager=manager, items=items, plugin=plugin, registry=registry)
    if plugin.advancer:
        plugin.countdown_runner.stop()
        plugin.scheduler.stop()
        plugin.advancer.stop()


def choose(item, action, target=None, seconds=0):
    ending = ensure_ending(item)
    ending.action, ending.seconds = action, seconds
    ending.target = ensure_ending(target).id if target else None


def play_to_end(openlp):
    openlp.manager.set_item(0)
    openlp.media.media_play(openlp.live)
    openlp.media.vlc_live_media_stop.emit()


def is_live(openlp, item):
    return openlp.live.service_item.unique_identifier == item.unique_identifier


def pass_time(openlp):
    """Have the time that is running be over"""
    assert openlp.plugin.advancer.timer.isActive()
    openlp.plugin.advancer.timer.stop()
    openlp.plugin.advancer.on_timeout()


@pytest.mark.parametrize('version, supported', [
    ('3.1.7', True), ('3.1.8.dev2', True), ('3.1.6', False), ('3.2.0', False), ('4.0.0', False), (None, False)])
def test_supported_versions(version, supported):
    assert is_supported(version) is supported


def test_other_versions_disable_the_plugin(openlp, monkeypatch):
    monkeypatch.setattr(serviceautomationplugin, 'get_version', lambda: {'version': '3.2.0'})
    openlp.registry.remove('service_automation_plugin')
    assert ServiceAutomationPlugin().status == PluginStatus.Disabled


def test_video_goes_to_chosen_item(openlp, qtbot):
    choose(openlp.items[0], Action.Item, openlp.items[2])
    play_to_end(openlp)
    qtbot.waitUntil(lambda: is_live(openlp, openlp.items[2]), timeout=1000)
    # OpenLP blanked the screen at the end of the video
    assert openlp.live.current_hide_mode is None


def test_video_goes_to_next_item(openlp, qtbot):
    choose(openlp.items[0], Action.Next)
    play_to_end(openlp)
    qtbot.waitUntil(lambda: is_live(openlp, openlp.items[1]), timeout=1000)


def test_next_item_after_moving_it(openlp):
    choose(openlp.items[0], Action.Next)
    service = openlp.manager.service_items
    service.insert(1, service.pop(2))
    openlp.manager.repaint_service_list(0, -1)
    play_to_end(openlp)
    pass_time(openlp)
    assert is_live(openlp, openlp.items[2])


def test_next_item_does_not_depend_on_the_selection(openlp):
    choose(openlp.items[0], Action.Next, seconds=5)
    play_to_end(openlp)
    openlp.manager.repaint_service_list(2, -1)
    pass_time(openlp)
    assert is_live(openlp, openlp.items[1])


def test_next_item_skips_what_cannot_be_shown(openlp):
    choose(openlp.items[0], Action.Next)
    openlp.items[1].is_valid = False
    play_to_end(openlp)
    pass_time(openlp)
    assert is_live(openlp, openlp.items[2])


def test_next_video_plays(openlp):
    second = make_item('Second', capability=ItemCapabilities.RequiresMedia)
    openlp.manager.service_items.insert(1, {'service_item': second, 'order': 2, 'expanded': False, 'selected': False})
    openlp.manager.repaint_service_list(0, -1)
    choose(openlp.items[0], Action.Next)
    play_to_end(openlp)
    pass_time(openlp)
    assert is_live(openlp, second)
    assert openlp.live.media_info.is_playing


def test_video_plays_again(openlp):
    choose(openlp.items[0], Action.Again)
    play_to_end(openlp)
    pass_time(openlp)
    assert is_live(openlp, openlp.items[0]) and openlp.live.media_info.is_playing


@pytest.mark.parametrize('action', [None, Action.Nothing, Action.Blank])
def test_video_without_a_choice(openlp, action):
    if action:
        choose(openlp.items[0], action)
    play_to_end(openlp)
    assert not openlp.plugin.advancer.timer.isActive()


def test_looping_video_does_not_end(openlp, settings):
    settings.setValue('media/live loop', True)
    choose(openlp.items[0], Action.Next)
    play_to_end(openlp)
    assert not openlp.plugin.advancer.timer.isActive()


def test_stopping_a_video_by_hand(openlp):
    choose(openlp.items[0], Action.Next)
    openlp.manager.set_item(0)
    openlp.media.media_play(openlp.live)
    openlp.media.stop()
    assert not openlp.plugin.advancer.timer.isActive()


def test_theme_video_is_no_item(openlp):
    choose(openlp.items[2], Action.Item, openlp.items[1], seconds=5)
    openlp.manager.set_item(2)
    openlp.live.play_slides_loop.isChecked.return_value = True
    openlp.live.slidecontroller_changed.emit()
    openlp.media.vlc_live_media_stop.emit()
    assert not openlp.plugin.advancer.timer.isActive()


@pytest.mark.parametrize('change', [
    lambda openlp: openlp.manager.set_item(3),
    lambda openlp: openlp.media.media_play(openlp.live),
])
def test_user_is_faster_than_the_wait(openlp, change):
    choose(openlp.items[0], Action.Next, seconds=5)
    play_to_end(openlp)
    assert openlp.plugin.advancer.timer.isActive()
    change(openlp)
    assert not openlp.plugin.advancer.timer.isActive()


def test_removed_target(openlp):
    choose(openlp.items[0], Action.Item, openlp.items[2])
    del openlp.manager.service_items[2]
    openlp.manager.repaint_service_list(0, -1)
    assert 'removed' in openlp.manager.service_manager_list.topLevelItem(0).text(0)
    play_to_end(openlp)
    pass_time(openlp)
    assert is_live(openlp, openlp.items[0])


def test_last_item_has_no_next(openlp):
    del openlp.manager.service_items[1:]
    openlp.manager.repaint_service_list(0, -1)
    choose(openlp.items[0], Action.Next)
    play_to_end(openlp)
    pass_time(openlp)
    assert is_live(openlp, openlp.items[0])


def test_slides_end_after_the_last_one(openlp):
    timer = openlp.plugin.advancer.timer
    choose(openlp.items[1], Action.Next, seconds=7)
    openlp.manager.set_item(1)
    openlp.live.go_to(1)
    assert not timer.isActive()
    openlp.live.go_to(2)
    assert timer.isActive() and timer.interval() == 7000
    openlp.live.go_to(1)
    assert not timer.isActive()
    openlp.live.go_to(2)
    pass_time(openlp)
    assert is_live(openlp, openlp.items[2])


def test_last_slide_again_does_not_start_the_time_over(openlp, qtbot):
    # OpenLP selects the last slide again and again after "Play Slides to End"
    choose(openlp.items[2], Action.Theme, seconds=5)
    openlp.manager.set_item(2)
    timer = openlp.plugin.advancer.timer
    qtbot.wait(60)
    remaining = timer.remainingTime()
    openlp.live.go_to(0)
    assert timer.remainingTime() <= remaining


def test_blanking_holds_the_slides(openlp):
    choose(openlp.items[2], Action.Next, seconds=5)
    openlp.manager.set_item(2)
    openlp.live.set_hide_mode(HideMode.Blank)
    assert not openlp.plugin.advancer.timer.isActive()
    openlp.live.set_hide_mode(None)
    assert openlp.plugin.advancer.timer.isActive()


@pytest.mark.parametrize('action, hide_mode', [(Action.Blank, HideMode.Blank), (Action.Theme, HideMode.Theme)])
def test_slides_hide(openlp, action, hide_mode):
    choose(openlp.items[2], action, seconds=5)
    openlp.manager.set_item(2)
    pass_time(openlp)
    assert openlp.live.current_hide_mode == hide_mode
    assert not openlp.plugin.advancer.timer.isActive()


def test_item_that_is_not_in_the_service(openlp):
    item = make_item('From the library')
    openlp.live.add_service_manager_item(item, 0)
    assert not openlp.plugin.advancer.timer.isActive()


def test_edited_live_item_with_a_theme(openlp):
    choose(openlp.items[2], Action.Theme, seconds=5)
    openlp.items[2].theme = 'my_theme'
    openlp.manager.set_item(2)
    edited = make_item('Welcome!')
    edited.merge(openlp.items[2])
    openlp.manager.service_items[2]['service_item'] = edited
    assert edited.unique_identifier != openlp.live.service_item.unique_identifier
    assert openlp.plugin.advancer.find_live_item() == 2


def test_dialog(openlp, qtbot):
    video, slides, welcome, talk = openlp.items
    dialog = AutomationDialog(None, openlp.items, 0, 5)
    qtbot.addWidget(dialog)
    assert dialog.buttons[Action.Nothing].isChecked() and not dialog.seconds_spin_box.isEnabled()
    assert set(dialog.buttons) == {Action.Nothing, Action.Next, Action.Item, Action.Again}
    dialog.item_combo_box.setCurrentIndex(1)
    dialog.item_combo_box.activated.emit(1)
    assert dialog.buttons[Action.Item].isChecked() and dialog.seconds_spin_box.isEnabled()
    dialog.seconds_spin_box.setValue(3)
    dialog.accept()
    ending = get_ending(video)
    assert (ending.action, ending.target, ending.seconds) == (Action.Item, get_ending(welcome).id, 3)
    again = AutomationDialog(None, openlp.items, 0, 5)
    qtbot.addWidget(again)
    assert again.item_combo_box.currentData() is welcome
    assert again.buttons[Action.Item].isChecked() and again.seconds_spin_box.value() == 3


def test_dialog_for_slides(openlp, qtbot):
    dialog = AutomationDialog(None, openlp.items, 1, 8)
    qtbot.addWidget(dialog)
    assert set(dialog.buttons) == {Action.Nothing, Action.Next, Action.Item, Action.Blank, Action.Theme}
    assert dialog.seconds_spin_box.value() == 8 and dialog.seconds_spin_box.minimum() == 1


def test_dialog_keeps_both_choices(openlp, qtbot):
    video = openlp.items[0]
    dialog = AutomationDialog(None, openlp.items, 0, 5)
    qtbot.addWidget(dialog)
    dialog.check_box.setChecked(True)
    dialog.time_edit.setTime(QtCore.QTime(9, 55))
    dialog.buttons[Action.Next].setChecked(True)
    dialog.accept()
    assert get_start(video) == '09:55' and get_ending(video).action == Action.Next
    again = AutomationDialog(None, openlp.items, 0, 5)
    qtbot.addWidget(again)
    assert again.check_box.isChecked() and again.buttons[Action.Next].isChecked()
    again.check_box.setChecked(False)
    again.accept()
    assert get_start(video) is None and get_ending(video).action == Action.Next


def test_dialog_when_the_item_to_go_to_was_removed(openlp, qtbot):
    video = openlp.items[0]
    setattr(video, 'auto_advance', Ending(action=Action.Item, target='gone'))
    dialog = AutomationDialog(None, openlp.items, 0, 5)
    qtbot.addWidget(dialog)
    assert dialog.item_combo_box.currentData() is None
    dialog.check_box.setChecked(True)
    dialog.accept()
    assert (get_ending(video).action, get_ending(video).target) == (Action.Item, 'gone')


def test_menu(openlp, monkeypatch):
    manager, action = openlp.manager, openlp.plugin.service_list.action
    for position in range(4):
        manager.repaint_service_list(position, -1)
        manager.menu.aboutToShow.emit()
        assert action.isVisible()

    def answer(dialog):
        dialog.buttons[Action.Next].setChecked(True)
        dialog.accept()
        return True
    monkeypatch.setattr(AutomationDialog, 'exec', answer)
    manager.repaint_service_list(0, -1)
    action.trigger()
    assert manager.service_manager_list.topLevelItem(0).text(0) == 'Video  \u2192 next'
    manager.set_modified.assert_called()


def test_switching_the_plugin_off_and_on(openlp):
    choose(openlp.items[0], Action.Next)
    openlp.plugin.toggle_status(PluginStatus.Inactive)
    row = openlp.manager.service_manager_list.topLevelItem(0)
    assert row.text(0) == 'Video'
    assert '_repaint_service_list' not in vars(openlp.manager)
    play_to_end(openlp)
    assert is_live(openlp, openlp.items[0])
    # Saving still keeps it
    choose(openlp.items[1], Action.Next)
    assert openlp.items[1].get_service_repr(False)['header']['auto_advance']['action'] == Action.Next
    openlp.plugin.toggle_status(PluginStatus.Active)
    assert 'next' in openlp.manager.service_manager_list.topLevelItem(0).text(0)
    play_to_end(openlp)
    assert openlp.plugin.advancer.timer.isActive()


def test_service_file(openlp):
    choose(openlp.items[1], Action.Item, openlp.items[2], seconds=4)
    loaded = []
    for item in openlp.items[1:3]:
        loaded.append(ServiceItem())
        loaded[-1].set_from_service({'serviceitem': json.loads(json.dumps(item.get_service_repr(True)))}, version=3)
    assert get_ending(loaded[0]).to_dict() == get_ending(openlp.items[1]).to_dict()
    assert get_ending(loaded[0]).target == get_ending(loaded[1]).id


def test_service_file_without_the_plugin(openlp):
    data = openlp.items[1].get_service_repr(True)
    assert 'auto_advance' not in data['header']
    item = ServiceItem()
    item.set_from_service({'serviceitem': json.loads(json.dumps(data))}, version=3)
    assert get_ending(item) is None


@pytest.mark.parametrize('data', [None, 'x', [], {}, {'id': 3}])
def test_useless_data_in_a_service_file(data):
    assert Ending.from_dict(data) is None


def test_wrong_data_in_a_service_file():
    ending = Ending.from_dict({'id': 'a', 'action': ['x'], 'target': 5, 'seconds': 10 ** 9})
    assert ending.to_dict() == {'id': 'a', 'action': Action.Nothing, 'target': None, 'seconds': 3600}


class Clock:
    """The time for the schedule. Its own timer does not run, so that only ``at()`` looks at the clock."""
    def __init__(self, openlp, time):
        self.scheduler = openlp.plugin.scheduler
        self.scheduler.timer.stop()
        self.scheduler.now = lambda: self.time
        self.time = self.scheduler.last = self.read(time)

    @staticmethod
    def read(time):
        return datetime.fromisoformat(f'2026-12-27 {time}')

    def at(self, time):
        self.time = time if isinstance(time, datetime) else self.read(time)
        self.scheduler.on_tick()

    def is_announcing(self):
        return not self.scheduler.notice.isHidden()


def test_item_starts_at_its_time(openlp):
    set_start(openlp.items[2], '09:55')
    clock = Clock(openlp, '09:00:00')
    clock.at('09:54:59')
    assert openlp.live.service_item is None
    clock.at('09:55:00')
    assert is_live(openlp, openlp.items[2])
    # Only once
    openlp.manager.set_item(1)
    clock.at('09:55:01')
    assert is_live(openlp, openlp.items[1])


def test_video_starts_at_its_time(openlp):
    set_start(openlp.items[0], '09:55')
    clock = Clock(openlp, '09:54:59')
    openlp.manager.set_item(1)
    clock.at('09:55:00')
    assert is_live(openlp, openlp.items[0]) and openlp.live.media_info.is_playing


def test_schedule_ends_a_loop_and_shows_the_screen(openlp):
    openlp.live.play_slides_loop.isChecked.return_value = True
    openlp.manager.set_item(1)
    openlp.live.set_hide_mode(HideMode.Blank)
    set_start(openlp.items[2], '09:55')
    clock = Clock(openlp, '09:54:59')
    clock.at('09:55:00')
    assert is_live(openlp, openlp.items[2]) and openlp.live.current_hide_mode is None


def test_schedule_cancels_a_wait(openlp):
    choose(openlp.items[0], Action.Next, seconds=600)
    set_start(openlp.items[2], '09:55')
    clock = Clock(openlp, '09:54:59')
    play_to_end(openlp)
    clock.at('09:55:00')
    assert is_live(openlp, openlp.items[2]) and not openlp.plugin.advancer.timer.isActive()


def test_notice(openlp):
    set_start(openlp.items[2], '09:55')
    clock = Clock(openlp, '09:00:00')
    clock.at('09:53:59')
    assert not clock.is_announcing()
    clock.at('09:54:00')
    assert clock.is_announcing() and '60 s' in clock.scheduler.notice.label.text()
    clock.at('09:54:50')
    assert '"Welcome"' in clock.scheduler.notice.label.text() and '11 s' in clock.scheduler.notice.label.text()
    clock.at('09:55:00')
    assert not clock.is_announcing()


def test_cancelling(openlp):
    set_start(openlp.items[2], '09:55')
    clock = Clock(openlp, '09:54:00')
    clock.at('09:54:30')
    clock.scheduler.notice.cancel_button.click()
    assert not clock.is_announcing()
    clock.at('09:54:31')
    assert not clock.is_announcing()
    clock.at('09:55:00')
    assert openlp.live.service_item is None
    # Only this time
    clock.at(clock.read('09:54:59') + timedelta(days=1))
    clock.at(clock.read('09:55:00') + timedelta(days=1))
    assert is_live(openlp, openlp.items[2])


def test_time_that_is_over(openlp):
    set_start(openlp.items[2], '09:55')
    clock = Clock(openlp, '09:55:01')
    clock.at('09:56:00')
    assert openlp.live.service_item is None and not clock.is_announcing()


def test_computer_that_slept(openlp):
    set_start(openlp.items[2], '09:55')
    clock = Clock(openlp, '09:00:00')
    clock.at('10:30:00')
    assert openlp.live.service_item is None


def test_clock_that_is_set_back(openlp):
    set_start(openlp.items[2], '09:55')
    clock = Clock(openlp, '10:30:00')
    clock.at('09:54:59')
    assert openlp.live.service_item is None
    clock.at('09:55:00')
    assert is_live(openlp, openlp.items[2])


def test_midnight(openlp):
    set_start(openlp.items[2], '00:00')
    clock = Clock(openlp, '23:59:30')
    clock.at('23:59:59')
    assert clock.is_announcing()
    clock.at(clock.read('00:00:00') + timedelta(days=1))
    assert is_live(openlp, openlp.items[2])


def test_items_with_the_same_time(openlp):
    set_start(openlp.items[1], '09:55')
    set_start(openlp.items[2], '09:55')
    clock = Clock(openlp, '09:54:59')
    clock.at('09:55:00')
    assert is_live(openlp, openlp.items[1])


def test_scheduled_item_that_cannot_be_shown(openlp):
    set_start(openlp.items[2], '09:55')
    openlp.items[2].is_valid = False
    clock = Clock(openlp, '09:54:59')
    clock.at('09:55:00')
    assert openlp.live.service_item is None


@pytest.mark.parametrize('is_playing', [True, False])
def test_item_that_is_live_already(openlp, is_playing):
    set_start(openlp.items[0], '09:55')
    clock = Clock(openlp, '09:54:59')
    openlp.manager.set_item(0)
    openlp.live.media_info.is_playing = is_playing
    before = openlp.live.service_item
    clock.at('09:55:00')
    # It is not started over, but plays
    assert openlp.live.service_item is before and openlp.live.media_info.is_playing


def test_next_moment():
    now = datetime(2026, 12, 31, 9, 55)
    assert next_moment('09:56', now) == datetime(2026, 12, 31, 9, 56)
    assert next_moment('09:55', now) == datetime(2027, 1, 1, 9, 55)


def test_start_dialog(openlp, qtbot, monkeypatch):
    manager, item = openlp.manager, openlp.items[3]
    dialog = AutomationDialog(None, openlp.items, 3, 5)
    qtbot.addWidget(dialog)
    assert dialog.time_edit.time().minute() % 5 == 0 and not dialog.time_edit.isEnabled()
    # OpenLP is not told when a presentation ends
    assert not dialog.buttons
    dialog.accept()
    assert get_start(item) is None and get_ending(item) is None

    def answer(dialog):
        dialog.check_box.setChecked(True)
        dialog.time_edit.setTime(QtCore.QTime(9, 55))
        assert dialog.time_edit.isEnabled() and ' h ' in dialog.hint_label.text()
        dialog.accept()
        return True
    monkeypatch.setattr(AutomationDialog, 'exec', answer)
    manager.repaint_service_list(3, -1)
    manager.menu.aboutToShow.emit()
    assert openlp.plugin.service_list.action.isVisible()
    openlp.plugin.service_list.action.trigger()
    assert get_start(item) == '09:55'
    assert manager.service_manager_list.topLevelItem(3).text(0) == f'{show_time("09:55")}  Talk'
    choose(openlp.items[0], Action.Next)
    set_start(openlp.items[0], '10:00')
    manager.repaint_service_list(0, -1)
    assert manager.service_manager_list.topLevelItem(0).text(0) == f'{show_time("10:00")}  Video  \u2192 next'


def test_start_in_a_service_file(openlp):
    set_start(openlp.items[1], '09:55')
    data = json.loads(json.dumps(openlp.items[1].get_service_repr(True)))
    item = ServiceItem()
    item.set_from_service({'serviceitem': data}, version=3)
    assert get_start(item) == '09:55'
    edited = make_item('Edited')
    edited.merge(item)
    assert get_start(edited) == '09:55'


@pytest.mark.parametrize('start', ['24:00', '9:55', '09:60', '09:55\n', 'x', 955, None, ['09:55']])
def test_wrong_start_in_a_service_file(start):
    item = ServiceItem()
    set_start(item, start)
    assert get_start(item) is None


def test_switching_off_stops_the_schedule(openlp):
    scheduler = openlp.plugin.scheduler
    openlp.plugin.toggle_status(PluginStatus.Inactive)
    assert not scheduler.timer.isActive() and scheduler.notice is None and openlp.plugin.scheduler is None
    openlp.plugin.toggle_status(PluginStatus.Active)
    assert openlp.plugin.scheduler.timer.isActive()


class CountdownClock:
    """The time for a countdown, which is live from 09:55. Its own timer does not run."""
    def __init__(self, openlp, countdown, time='09:55:00'):
        self.openlp = openlp
        self.runner = openlp.plugin.countdown_runner
        self.runner.now = lambda: self.time
        self.time = Clock.read(time)
        self.item = countdowns.make_item(countdown)
        openlp.manager.service_items.insert(
            0, {'service_item': self.item, 'order': 1, 'expanded': False, 'selected': False})
        openlp.manager.repaint_service_list(0, -1)

    def go_live(self):
        self.openlp.manager.set_item(0)
        self.runner.timer.setInterval(10 ** 6)

    def at(self, time):
        self.time = Clock.read(time)
        self.runner.on_tick()

    def shown(self):
        """What the display was told last"""
        script = self.openlp.live.displays[0]._run_javascript.call_args.args[0]
        return json.loads(script[script.rindex('(') + 1:-1])


def test_countdown_of_a_time(openlp):
    clock = CountdownClock(openlp, Countdown('We start in', 300))
    assert clock.item.slides[0]['text'] == 'We start in\n05:00'
    clock.go_live()
    clock.at('09:55:00.500000')
    clock.at('09:55:01')
    assert clock.shown() == '04:59'
    clock.at('09:59:59.100000')
    assert clock.shown() == '00:01'
    clock.at('10:00:00')
    assert clock.shown() == '00:00' and not clock.runner.timer.isActive()


def test_countdown_until_a_time_of_the_day(openlp):
    clock = CountdownClock(openlp, Countdown('', until='11:00'))
    assert clock.item.slides[0]['text'] == '--:--'
    clock.go_live()
    assert clock.shown() == '1:05:00'
    clock.at('10:30:00')
    assert clock.shown() == '30:00'


def test_countdown_only_tells_when_the_time_changes(openlp):
    clock = CountdownClock(openlp, Countdown('', 300))
    clock.go_live()
    clock.at('09:55:01')
    display = openlp.live.displays[0]._run_javascript
    count = display.call_count
    clock.at('09:55:01.300000')
    clock.at('09:55:01.900000')
    assert display.call_count == count


def test_stage_view_gets_the_time(openlp):
    clock = CountdownClock(openlp, Countdown('We start in', 300))
    clock.go_live()
    clock.at('09:55:01')
    live_item = openlp.live.service_item
    assert live_item.slides[0]['text'] == 'We start in\n04:59'
    assert live_item.rendered_slides[0]['text'] == 'We start in<br>04:59'
    assert openlp.live.screen_capture is None
    # The service still has the whole time
    assert clock.item.slides[0]['text'] == 'We start in\n05:00'
    assert clock.item.rendered_slides[0]['text'] == 'We start in<br>05:00'


def test_countdown_goes_on_at_zero(openlp):
    clock = CountdownClock(openlp, Countdown('', 300))
    choose(clock.item, Action.Item, openlp.items[2])
    clock.go_live()
    clock.at('09:59:59')
    assert not openlp.plugin.advancer.timer.isActive()
    clock.at('10:00:00')
    pass_time(openlp)
    assert is_live(openlp, openlp.items[2]) and not clock.runner.timer.isActive()


def test_countdown_that_is_over_already_goes_on(openlp, qtbot):
    clock = CountdownClock(openlp, Countdown('', until='09:50'))
    choose(clock.item, Action.Next)
    clock.go_live()
    assert clock.shown() == '00:00'
    qtbot.waitUntil(lambda: is_live(openlp, openlp.items[0]), timeout=1000)


def test_blanking_holds_a_countdown_at_zero(openlp):
    clock = CountdownClock(openlp, Countdown('', 300))
    choose(clock.item, Action.Next)
    clock.go_live()
    openlp.live.set_hide_mode(HideMode.Blank)
    clock.at('10:00:00')
    assert not openlp.plugin.advancer.timer.isActive()
    openlp.live.set_hide_mode(None)
    assert openlp.plugin.advancer.timer.isActive()


def test_countdown_starts_again(openlp):
    clock = CountdownClock(openlp, Countdown('', 300))
    clock.go_live()
    clock.at('09:57:00')
    openlp.manager.set_item(1)
    assert clock.runner.item is None and not clock.runner.timer.isActive()
    clock.go_live()
    clock.at('09:57:01')
    assert clock.shown() == '04:59'


@pytest.mark.parametrize('now, end', [
    ('09:00:00', '2026-12-27 10:00'), ('10:00:00', '2026-12-27 10:00'), ('10:20:00', '2026-12-27 10:00'),
    ('23:00:00', '2026-12-28 10:00')])
def test_end_of_a_countdown_to_a_time(now, end):
    assert Countdown(until='10:00').end(Clock.read(now)) == datetime.fromisoformat(end)


@pytest.mark.parametrize('seconds, text', [(0, '00:00'), (59, '00:59'), (300, '05:00'), (3600, '1:00:00')])
def test_format_seconds(seconds, text):
    assert format_seconds(seconds) == text


def test_replace_time():
    assert replace_time('At 05:00<br>05:00', '05:00', '04:59') == 'At 05:00<br>04:59'


def test_countdown_dialog(openlp, qtbot):
    dialog = CountdownDialog(None, ['Red', 'Blue'])
    qtbot.addWidget(dialog)
    ok = dialog.button_box.button(QtWidgets.QDialogButtonBox.Ok)
    assert dialog.countdown().until and dialog.time_edit.isEnabled() and not dialog.minutes_spin_box.isEnabled()
    dialog.for_button.setChecked(True)
    assert dialog.countdown().to_dict() == {'text': 'We start in', 'seconds': 300, 'until': None}
    dialog.minutes_spin_box.setValue(0)
    assert not ok.isEnabled()
    dialog.seconds_spin_box.setValue(30)
    assert ok.isEnabled() and dialog.countdown().seconds == 30
    again = CountdownDialog(None, ['Red', 'Blue'], Countdown('Soon', 90))
    qtbot.addWidget(again)
    assert again.countdown().to_dict() == {'text': 'Soon', 'seconds': 90, 'until': None}


def test_adding_and_editing_a_countdown(openlp, monkeypatch):
    manager, service_list = openlp.manager, openlp.plugin.service_list

    def answer(dialog):
        dialog.for_button.setChecked(True)
        dialog.minutes_spin_box.setValue(answer.minutes)
        dialog.accept()
        return True
    answer.minutes = 3
    monkeypatch.setattr(CountdownDialog, 'exec', answer)
    monkeypatch.setattr(ServiceItem, 'render_text_items', lambda self: None)
    service_list.add_action.trigger()
    item = manager.service_items[-1]['service_item']
    assert get_countdown(item).seconds == 180
    assert item != countdowns.make_item(Countdown('', 180))
    assert manager.service_manager_list.topLevelItem(4).text(0) == 'Countdown of 03:00: We start in'
    manager.menu.aboutToShow.emit()
    assert service_list.edit_action.isVisible() and service_list.action.isVisible()
    manager.set_item(4)
    answer.minutes = 7
    service_list.edit_action.trigger()
    # Also when it is live
    assert item.slides[0]['text'] == openlp.live.service_item.slides[0]['text'] == 'We start in\n07:00'
    manager.repaint_service_list(1, -1)
    manager.menu.aboutToShow.emit()
    assert not service_list.edit_action.isVisible()


def test_dialog_for_the_end_of_a_countdown(openlp, qtbot):
    item = countdowns.make_item(Countdown('', 300))
    dialog = AutomationDialog(None, [item, *openlp.items], 0, 5)
    qtbot.addWidget(dialog)
    assert dialog.seconds_spin_box.minimum() == dialog.seconds_spin_box.value() == 0


def test_countdown_in_a_service_file(openlp):
    item = countdowns.make_item(Countdown('We start in', until='10:00'))
    data = json.loads(json.dumps(item.get_service_repr(True)))
    loaded = ServiceItem()
    loaded.set_from_service({'serviceitem': data}, version=3)
    assert get_countdown(loaded).to_dict() == {'text': 'We start in', 'seconds': 0, 'until': '10:00'}
    assert loaded.name == 'custom' and loaded.slides[0]['text'] == 'We start in\n--:--'


@pytest.mark.parametrize('data', [None, 'x', {}, {'seconds': 0}, {'seconds': -5}, {'seconds': True},
                                  {'seconds': 10 ** 9}, {'seconds': '5'}, {'until': '25:00'}])
def test_useless_countdown_in_a_service_file(data):
    assert Countdown.from_dict(data) is None


def test_switching_off_removes_the_button(openlp):
    toolbar = openlp.manager.toolbar
    assert 'addCountdown' in toolbar.actions
    openlp.plugin.toggle_status(PluginStatus.Inactive)
    assert 'addCountdown' not in toolbar.actions and openlp.plugin.countdown_runner is None
    openlp.plugin.toggle_status(PluginStatus.Active)
    assert 'addCountdown' in toolbar.actions


@pytest.mark.parametrize('has_video', [True, False])
def test_theme_video_is_shown_with_the_screen(openlp, has_video):
    if has_video:
        openlp.items[2].add_capability(ItemCapabilities.HasBackgroundVideo)
    set_start(openlp.items[2], '09:55')
    clock = Clock(openlp, '09:54:59')
    openlp.manager.set_item(1)
    openlp.live.set_hide_mode(HideMode.Blank)
    clock.at('09:55:00')
    assert openlp.live.current_hide_mode is None
    assert openlp.media.shown == ([openlp.live.service_item] if has_video else [])


def has_own_theme(item):
    return item.is_capable(ItemCapabilities.ProvidesOwnTheme)


def test_theme_of_a_countdown(openlp):
    plain, red = countdowns.make_item(Countdown('', 300)), countdowns.make_item(Countdown('', 300), 'Red')
    assert plain.theme is None and not has_own_theme(plain)
    assert red.theme == 'Red' and has_own_theme(red)
    # "Change Item Theme"
    red.update_theme('Blue')
    assert red.theme == 'Blue' and red.capabilities.count(ItemCapabilities.ProvidesOwnTheme) == 1
    red.update_theme(None)
    assert not has_own_theme(red)
    openlp.items[1].update_theme('Red')
    assert not has_own_theme(openlp.items[1])


@pytest.mark.parametrize('theme, is_known', [('Red', True), ('Gone', False), (None, False)])
def test_theme_of_a_countdown_in_a_service_file(openlp, theme, is_known):
    item = countdowns.make_item(Countdown('', 300), theme)
    # Saved on a computer that has the theme
    if theme and not is_known:
        item.add_capability(ItemCapabilities.ProvidesOwnTheme)
    loaded = ServiceItem()
    loaded.set_from_service({'serviceitem': json.loads(json.dumps(item.get_service_repr(True)))}, version=3)
    assert loaded.theme == theme and has_own_theme(loaded) is is_known


def test_choosing_the_theme_of_a_countdown(openlp, qtbot, monkeypatch):
    manager, service_list = openlp.manager, openlp.plugin.service_list
    dialog = CountdownDialog(None, ['Red'], Countdown('', 300), 'Gone')
    qtbot.addWidget(dialog)
    assert dialog.theme() == 'Gone'
    monkeypatch.setattr(ServiceItem, 'render_text_items', lambda self: None)

    def answer(dialog):
        answer.before = dialog.theme()
        dialog.theme_combo_box.setCurrentIndex(answer.index)
        dialog.accept()
        return True
    monkeypatch.setattr(CountdownDialog, 'exec', answer)
    answer.index = 2
    service_list.add_action.trigger()
    item = manager.service_items[-1]['service_item']
    assert answer.before is None and item.theme == 'Blue'
    manager.set_item(4)
    answer.index = 0
    service_list.edit_action.trigger()
    assert answer.before == 'Blue' and item.theme is None and openlp.live.service_item.theme is None


@pytest.mark.parametrize('hide_mode', [HideMode.Blank, HideMode.Theme, HideMode.Screen])
def test_countdown_shows_the_screen(openlp, hide_mode):
    clock = CountdownClock(openlp, Countdown('', 300))
    openlp.live.set_hide_mode(hide_mode)
    clock.go_live()
    assert openlp.live.current_hide_mode is None
    # Hidden after that, it stays so
    openlp.live.set_hide_mode(hide_mode)
    clock.at('09:55:01')
    openlp.live.add_service_manager_item(clock.item, 0)
    openlp.live.replace_service_manager_item(clock.item)
    assert openlp.live.current_hide_mode == hide_mode
    # Until it goes live again
    clock.go_live()
    assert openlp.live.current_hide_mode is None


def test_other_items_leave_the_screen_as_it_is(openlp):
    openlp.live.set_hide_mode(HideMode.Blank)
    openlp.manager.set_item(1)
    assert openlp.live.current_hide_mode == HideMode.Blank


def test_switching_off_uncovers_the_live_controller(openlp):
    assert 'add_service_manager_item' in vars(openlp.live)
    openlp.plugin.toggle_status(PluginStatus.Inactive)
    assert 'add_service_manager_item' not in vars(openlp.live)
