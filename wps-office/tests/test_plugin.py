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
Tests for the plugin: when it takes the place of OpenLP's PowerPoint controller, and gives it back.
"""
import re
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from PyQt5 import QtGui

from openlp.core.lib.plugin import PluginStatus
from openlp.plugins.presentations.lib.messagelistener import Controller
from openlp.plugins.presentations.lib.presentationcontroller import PresentationList
from wpsoffice import wpsofficeplugin
from wpsoffice.lib import wpscontroller
from wpsoffice.wpsofficeplugin import WpsOfficePlugin, is_supported


class LiveController:
    def __init__(self):
        self.service_item = self.current_hide_mode = self.screen = None
        self.original_updates = 0
        self.preview_display = MagicMock()
        self.output_has_changed = MagicMock()

    def _capture_maindisplay(self):
        return self.screen

    def update_preview(self):
        self.original_updates += 1


@pytest.fixture
def presentations(settings, state, registry, monkeypatch, tmp_path):
    """The Presentations plugin, on Windows with only WPS Office."""
    monkeypatch.setattr('openlp.core.common.applocation.AppLocation.get_section_data_path',
                        lambda section: tmp_path / section)
    monkeypatch.setattr(wpsofficeplugin, 'is_win', lambda: True)
    monkeypatch.setattr(wpsofficeplugin, 'get_version', lambda: {'version': '3.1.7'})
    monkeypatch.setattr(wpscontroller, 'is_wps_installed', lambda: True)
    monkeypatch.setattr(wpscontroller, 'is_powerpoint_installed', lambda: False)
    plugin = SimpleNamespace(controllers={'Impress': MagicMock(), 'Powerpoint': MagicMock()}, is_active=lambda: True)
    listener = SimpleNamespace(preview_handler=Controller(False), live_handler=Controller(True))
    plugin.media_item = SimpleNamespace(message_listener=listener)
    plugin.original = plugin.controllers['Powerpoint']
    registry.register('presentation_plugin', plugin)
    registry.register('live_controller', LiveController())
    return plugin


def uses_wps(presentations):
    return isinstance(presentations.controllers['Powerpoint'], wpscontroller.WpsController)


@pytest.mark.parametrize('version, supported', [
    ('3.1.7', True), ('3.1.8.dev2', True), ('3.1.6', False), ('3.2.0', False), ('4.0.0', False), (None, False)])
def test_supported_versions(version, supported):
    assert is_supported(version) is supported


def test_wps_is_used_before_the_presentations_plugin_initialises(presentations):
    WpsOfficePlugin()
    assert uses_wps(presentations)
    assert list(presentations.controllers) == ['Impress', 'Powerpoint']
    presentations.original.is_available.assert_not_called()


@pytest.mark.parametrize('name, value', [('is_wps_installed', False), ('is_powerpoint_installed', True)])
def test_powerpoint_is_left_alone(presentations, monkeypatch, name, value):
    monkeypatch.setattr(wpscontroller, name, lambda: value)
    WpsOfficePlugin().initialise()
    assert presentations.controllers['Powerpoint'] is presentations.original


def test_other_systems_and_versions_disable_the_plugin(presentations, monkeypatch):
    monkeypatch.setattr(wpsofficeplugin, 'is_win', lambda: False)
    assert WpsOfficePlugin().status == PluginStatus.Disabled
    assert presentations.controllers['Powerpoint'] is presentations.original


def test_error_does_not_stop_openlp(presentations, monkeypatch):
    monkeypatch.setattr(wpscontroller, 'is_wps_installed', MagicMock(side_effect=ImportError))
    assert WpsOfficePlugin().status == PluginStatus.Disabled
    assert presentations.controllers['Powerpoint'] is presentations.original


def test_only_pywin32_modules_of_the_packaged_openlp_are_used():
    """It includes what OpenLP itself uses, unlike the source checkout these tests run with."""
    used = set()
    for path in Path(wpsofficeplugin.__file__).parent.rglob('*.py'):
        used |= set(re.findall(r'^\s*(?:import|from) (win32\w*|pythoncom|pywintypes)', path.read_text('utf-8'), re.M))
    assert used <= {'pywintypes', 'win32api', 'win32com', 'win32con', 'win32gui', 'win32ui'}


def test_switching_off_and_on(presentations, registry):
    rebuild = MagicMock()
    registry.register_function('mediaitem_presentation_rebuild', rebuild)
    plugin = WpsOfficePlugin()
    plugin.initialise()
    rebuild.assert_not_called()
    plugin.toggle_status(PluginStatus.Inactive)
    assert presentations.controllers['Powerpoint'] is presentations.original
    assert rebuild.call_count == 1
    plugin.toggle_status(PluginStatus.Active)
    assert uses_wps(presentations)
    assert rebuild.call_count == 2


def test_closing_openlp_keeps_the_controller(presentations):
    """OpenLP's own would start and quit WPS when the Presentations plugin is finalised."""
    plugin = WpsOfficePlugin()
    plugin.initialise()
    plugin.finalise()
    assert uses_wps(presentations)


def test_closing_a_preview_leaves_the_same_service_item_live(presentations):
    plugin = WpsOfficePlugin()
    plugin.initialise()
    listener = presentations.media_item.message_listener
    preview, live = MagicMock(), MagicMock()
    listener.preview_handler.add_handler(MagicMock(**{'add_document.return_value': preview}), 'file', None, 0, 'item')
    PresentationList().add(live, 'item')
    listener.preview_handler.shutdown('item')
    preview.close_presentation.assert_called_once_with()
    live.close_presentation.assert_not_called()
    listener.live_handler.shutdown('item')
    live.close_presentation.assert_called_once_with()
    plugin.toggle_status(PluginStatus.Inactive)
    assert 'shutdown' not in vars(listener.preview_handler)


@pytest.fixture
def live_panel(presentations, registry, qtbot):
    """The Live panel with a WPS presentation, whose pictures are taken by hand."""
    plugin = WpsOfficePlugin()
    plugin.initialise()
    live = registry.get('live_controller')
    live.service_item = SimpleNamespace(name='presentations')
    document = MagicMock(spec=wpscontroller.WpsDocument)
    document.get_picture_instead_of_screen.return_value = None
    presentations.media_item.message_listener.live_handler.doc = document
    yield SimpleNamespace(plugin=plugin, live=live, document=document, panel=plugin.live_panel)
    plugin.live_panel.timer.stop()
    plugin.live_panel.poll_timer.stop()


def pixmap(colour):
    picture = QtGui.QPixmap(32, 18)
    picture.fill(QtGui.QColor(colour))
    return picture


def test_live_panel_does_not_wait(live_panel):
    live_panel.live.update_preview()
    live_panel.live.update_preview()
    assert live_panel.live.original_updates == 0
    live_panel.live.preview_display.set_single_image_data.assert_not_called()
    assert live_panel.panel.timer.isActive()


def test_live_panel_follows_a_transition(live_panel):
    live = live_panel.live
    live.update_preview()
    for colour in ('red', 'blue', 'blue'):
        live.screen = pixmap(colour)
        live_panel.panel.take_picture()
    assert live.preview_display.set_single_image_data.call_count == 2
    assert live_panel.panel.pictures_taken == 3


def test_live_panel_shows_the_slide_when_the_show_ended(live_panel, tmp_path):
    picture = tmp_path / 'slide1.png'
    QtGui.QPixmap(64, 36).save(str(picture))
    live_panel.document.get_picture_instead_of_screen.return_value = picture
    assert live_panel.live._capture_maindisplay().width() == 64


@pytest.mark.parametrize('item, hide_mode', [('songs', None), (None, None), ('presentations', 1)])
def test_live_panel_leaves_the_rest_to_openlp(live_panel, item, hide_mode):
    live = live_panel.live
    live.update_preview()
    live.service_item = item and SimpleNamespace(name=item)
    live.current_hide_mode = hide_mode
    live_panel.panel.take_picture()
    live.preview_display.set_single_image_data.assert_not_called()
    live.update_preview()
    assert live.original_updates == 1
    assert not live_panel.panel.timer.isActive()


def test_live_panel_looks_for_changes_in_the_show(live_panel):
    """Also when OpenLP has stopped doing so."""
    assert live_panel.panel.poll_timer.isActive()
    live_panel.panel.poll()
    live_panel.document.poll_slidenumber.assert_called_once_with(True, None)
    live_panel.live.service_item = SimpleNamespace(name='songs')
    live_panel.panel.poll()
    live_panel.document.poll_slidenumber.assert_called_once()


def test_live_panel_is_given_back(live_panel):
    live_panel.plugin.toggle_status(PluginStatus.Inactive)
    assert not {'_capture_maindisplay', 'update_preview'} & set(vars(live_panel.live))
    assert not live_panel.panel.poll_timer.isActive()
