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
Tests for the WPS controller, with a stand-in for WPS that behaves as WPS Office 12.1 was seen to.
"""
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from openlp.core.common.registry import Registry
from openlp.plugins.presentations.lib.presentationcontroller import PresentationList
from wpsoffice.lib import wpscontroller
from wpsoffice.lib.wpscontroller import COM_ERRORS, WpsController

# As OpenLP's PowerPoint controller, which only works there
pytestmark = pytest.mark.skipif(not wpscontroller.is_win(), reason='WPS is only controlled on Windows')

WPS_COMMAND = r'"C:\Users\me\AppData\Local\Kingsoft\WPS Office\12.1\office6\wps.exe" /prometheus /wpp /Automation'
WPS_AS_POWERPOINT = r'C:\Users\me\AppData\Local\Kingsoft\WPSOFF~1\1210~1.303\office6\wpp.exe /Automation'
POWERPOINT_COMMAND = r'C:\Program Files\Microsoft Office\Root\Office16\POWERPNT.EXE /AUTOMATION'


class FakePresentation:
    """A presentation open in WPS. Every property fails once it is closed, as in WPS."""
    def __init__(self, wps, path, with_window):
        self._wps, self._path, self._with_window = wps, path, with_window
        self._closed = False
        self.show = None

    def _check(self):
        if self._closed:
            raise COM_ERRORS[-1]('closed')

    @property
    def FullName(self):
        self._check()
        return self._path

    @property
    def SlideShowWindow(self):
        self._check()
        if self.show is None:
            raise COM_ERRORS[-1]('no show')
        return self.show

    @property
    def Slides(self):
        self._check()
        return MagicMock(Count=0)

    @property
    def SlideShowSettings(self):
        self._check()
        return SimpleNamespace(Run=self._run)

    def _run(self):
        self.show = SimpleNamespace(View=SimpleNamespace(State=1, Exit=self._end_show))
        return self.show

    def _end_show(self):
        self.show = None
        if not self._with_window:
            self.Close()

    def Close(self):
        self._check()
        self._closed = True
        self._wps.open.remove(self)


class FakePresentations:
    def __init__(self, wps):
        self._wps = wps

    @property
    def Count(self):
        if not self._wps.running:
            raise COM_ERRORS[-1]('WPS is gone')
        return len(self._wps.open)

    def __iter__(self):
        return iter(list(self._wps.open))

    def Open(self, path, read_only, untitled, with_window):
        for presentation in self._wps.open:
            if presentation._path == path:
                return presentation
        self._wps.open.append(FakePresentation(self._wps, path, with_window))
        return self._wps.open[-1]


class FakeWps:
    def __init__(self):
        self.open, self.running, self.Visible = [], True, 0
        self.Presentations = FakePresentations(self)
        self.Quit = MagicMock()


@pytest.fixture
def wps(monkeypatch):
    """The WPS that Dispatch connects to."""
    wps = FakeWps()
    dispatch = MagicMock(side_effect=lambda name: wps)
    monkeypatch.setattr('openlp.plugins.presentations.lib.powerpointcontroller.Dispatch', dispatch)
    # OpenLP's own also looks for the show's window on the screen
    monkeypatch.setattr('openlp.plugins.presentations.lib.powerpointcontroller.PowerpointDocument.start_presentation',
                        lambda document: document.presentation.SlideShowSettings.Run())
    wps.dispatch = dispatch
    return wps


@pytest.fixture
def controller(settings, registry, wps, tmp_path, monkeypatch):
    monkeypatch.setattr('openlp.core.common.applocation.AppLocation.get_section_data_path',
                        lambda section: tmp_path / section)
    registry.register('main_window', MagicMock())
    settings.setValue('presentations/thumbnail_scheme', 'sha256file')
    return WpsController(None)


@pytest.fixture
def deck(tmp_path):
    path = tmp_path / 'Deck.pptx'
    path.write_bytes(b'deck')
    return path


def load(controller, path):
    document = controller.add_document(path)
    assert document.load_presentation() is True
    return document


@pytest.mark.parametrize('command, installed', [
    (POWERPOINT_COMMAND, True), (WPS_AS_POWERPOINT, False), (WPS_COMMAND, False), (None, False)])
def test_wps_is_not_mistaken_for_powerpoint(monkeypatch, command, installed):
    monkeypatch.setattr(wpscontroller, 'get_server_command', lambda prog_id: command)
    assert wpscontroller.is_powerpoint_installed() is installed


def test_unknown_program_is_not_installed():
    assert wpscontroller.get_server_command('NoSuchProgram.Application') is None


def test_checking_for_wps_does_not_start_or_quit_it(controller, wps, monkeypatch):
    monkeypatch.setattr(wpscontroller, 'get_server_command', lambda prog_id: WPS_COMMAND)
    assert controller.is_available() is True
    wps.dispatch.assert_not_called()
    wps.Quit.assert_not_called()


def test_presentation_survives_the_end_of_its_show(controller, deck):
    """Blanking to the desktop ends the show; unblanking starts it again."""
    document = load(controller, deck)
    document.start_presentation()
    assert document.is_active()
    document.stop_presentation()
    assert not document.is_active()
    assert document.is_loaded()
    document.start_presentation()
    assert document.is_active()


def test_closing_the_preview_leaves_the_live_show(controller, wps, deck):
    preview = load(controller, deck)
    live = load(controller, deck)
    live.start_presentation()
    preview.close_presentation()
    assert live.is_active()
    live.close_presentation()
    assert wps.open == []


def test_closing_live_ends_the_show_and_leaves_the_preview(controller, wps, deck):
    preview = load(controller, deck)
    live = load(controller, deck)
    live.start_presentation()
    live.close_presentation()
    assert preview.is_loaded()
    assert not preview.is_active()
    preview.close_presentation()
    assert wps.open == []


def test_same_file_live_again(controller, deck):
    """OpenLP starts the new live item before it closes the old one."""
    old = load(controller, deck)
    old.start_presentation()
    new = load(controller, deck)
    new.start_presentation()
    old.close_presentation()
    assert new.is_active()


def test_closing_the_preview_leaves_a_live_show_that_was_loaded_again(controller, deck):
    """OpenLP closes and reloads the same document when the live item is processed again."""
    preview = load(controller, deck)
    live = load(controller, deck)
    live.close_presentation()
    live.load_presentation()
    live.start_presentation()
    preview.close_presentation()
    assert live.is_active()


def test_show_that_is_being_ended_is_not_active(controller, deck, monkeypatch):
    """OpenLP would report an error, and take a picture of the desktop."""
    class EndingWindow:
        class View:
            @property
            def State(self):
                raise COM_ERRORS[-1]('ending')
        View = View()
    document = load(controller, deck)
    document.start_presentation()
    message = MagicMock()
    monkeypatch.setattr(document, 'show_error_msg', message)
    changed = MagicMock()
    Registry().register_function('slidecontroller_live_change', changed)
    document.presentation.show = EndingWindow()
    document.poll_slidenumber(True, None)
    message.assert_not_called()
    changed.assert_not_called()


def test_slide_picture_is_used_when_the_show_is_not_on_the_screen(controller, deck, monkeypatch):
    now = [100]
    monkeypatch.setattr(wpscontroller.time, 'monotonic', lambda: now[0])
    document = load(controller, deck)
    for number in (1, 2):
        (document.get_thumbnail_folder() / f'slide{number}.png').write_bytes(b'')
    document.ui_slidenumber = 2
    assert document.get_picture_instead_of_screen().name == 'slide2.png'
    document.start_presentation()
    assert document.get_picture_instead_of_screen().name == 'slide2.png'
    now[0] += 1
    assert document.get_picture_instead_of_screen() is None
    document.stop_presentation()
    assert document.get_picture_instead_of_screen().name == 'slide2.png'


def test_document_that_is_loaded_again_can_still_be_found(controller, deck):
    live = load(controller, deck)
    PresentationList().add(live, 'item')
    live.close_presentation()
    PresentationList().remove('item')
    live.load_presentation()
    assert PresentationList().get_presentation_by_id('item') is live
    PresentationList().remove('item')


def test_file_the_user_has_open_is_not_closed(controller, wps, deck):
    wps.Presentations.Open(str(deck), False, False, True)
    preview, live = load(controller, deck), load(controller, deck)
    live.start_presentation()
    preview.close_presentation()
    live.close_presentation()
    assert len(wps.open) == 1
    assert wps.open[0].show is None
    controller.kill()
    assert len(wps.open) == 1
    wps.Quit.assert_not_called()


def test_wps_is_quit_when_nobody_uses_it(controller, wps, deck):
    load(controller, deck)
    load(controller, deck)
    controller.kill()
    assert wps.open == [] and controller.docs == []
    wps.Quit.assert_called_once_with()


def test_wps_window_without_files_is_not_quit(controller, wps, deck):
    load(controller, deck)
    wps.Visible = -1
    controller.kill()
    wps.Quit.assert_not_called()


def test_wps_is_started_again_after_it_was_closed(controller, wps, deck):
    old = load(controller, deck)
    wps.running = False
    replacement = FakeWps()
    wps.dispatch.side_effect = lambda name: replacement
    new = load(controller, deck)
    assert len(replacement.open) == 1
    assert old.presentation is None
    new.close_presentation()
    assert replacement.open == []


def test_file_that_cannot_be_opened(controller, wps, deck):
    wps.Presentations.Open = MagicMock(side_effect=COM_ERRORS[-1]('damaged'))
    assert controller.add_document(deck).load_presentation() is False
