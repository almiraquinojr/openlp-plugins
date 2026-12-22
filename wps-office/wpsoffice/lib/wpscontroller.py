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
Controls WPS Presentation, through the same automation interface as PowerPoint.

WPS Office copies PowerPoint's interface, so this builds on OpenLP's PowerPoint controller. It differs in three ways:

* All programs share one running WPS, also with the windows the user opened. ``Quit()`` closes everyone's files, so it
  is only called when nobody else can be using WPS. For the same reason WPS is looked up in the registry, not started
  and quit as OpenLP does with PowerPoint.
* A file is only open once. Opening it again gives the same presentation, and closing either closes both: a preview
  could end the live show, or close a file the user is editing.
* A presentation opened without a window is closed when its show ends, which would lose it when blanking to the desktop.
  Opened with a window it stays, and as long as WPS itself is hidden the window is too.
"""
import ctypes
import logging
import os
import re
import time

from openlp.core.common.platform import is_win
from openlp.core.common.registry import Registry
from openlp.core.display.screens import ScreenList
from openlp.plugins.presentations.lib.powerpointcontroller import PowerpointController, PowerpointDocument
from openlp.plugins.presentations.lib.presentationcontroller import PresentationList

if is_win():
    # Only what the packaged OpenLP includes: it does not have all of pywin32, such as win32process
    import winreg

    import pywintypes
    import win32con
    import win32gui
    COM_ERRORS = (AttributeError, pywintypes.com_error)
else:
    COM_ERRORS = (AttributeError,)

log = logging.getLogger(__name__)

WPS_PROG_ID = 'KWPP.Application'
POWERPOINT_PROG_ID = 'PowerPoint.Application'

# WPS needs about 0.1 seconds to draw a show after it is started or unblanked
DRAWING_TIME = 0.5


def get_server_command(prog_id):
    """
    The command Windows starts an automation server with, or None if it is not installed.

    :param prog_id: The server's name, such as 'PowerPoint.Application'.
    """
    if not is_win():
        return None
    try:
        class_id = winreg.QueryValue(winreg.HKEY_CLASSES_ROOT, prog_id + r'\CLSID')
    except OSError:
        return None
    # 32-bit programs can register in their own part of the registry
    for view in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
        try:
            with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, rf'CLSID\{class_id}\LocalServer32', 0,
                                winreg.KEY_READ | view) as key:
                command = winreg.QueryValueEx(key, '')[0]
        except OSError:
            continue
        if command:
            return command
    return None


def is_own_window(hwnd):
    """
    Whether a window belongs to OpenLP.

    :param hwnd: The window's handle.
    """
    process_id = ctypes.c_ulong()
    ctypes.windll.user32.GetWindowThreadProcessId(ctypes.c_void_p(hwnd), ctypes.byref(process_id))
    return process_id.value == os.getpid()


def is_wps_installed():
    """Whether WPS Presentation can be used."""
    return get_server_command(WPS_PROG_ID) is not None


def is_powerpoint_installed():
    """Whether Microsoft PowerPoint can be used. WPS Office can register itself under PowerPoint's name."""
    command = get_server_command(POWERPOINT_PROG_ID)
    return command is not None and not re.search(r'[\\/](wps|wpp)\.exe\b', command, re.IGNORECASE)


class WpsController(PowerpointController):
    """
    Stands in for OpenLP's PowerPoint controller. It keeps that one's name, so the PowerPoint options apply, and
    services can be exchanged with computers that have PowerPoint.
    """
    def __init__(self, plugin):
        super().__init__(plugin)
        self.display_name = 'WPS Office'
        self.document_class = WpsDocument
        self.com_obj_name = WPS_PROG_ID

    def check_available(self):
        return is_wps_installed()

    def _is_running(self):
        try:
            self.process.Presentations.Count
            return True
        except COM_ERRORS:
            return False

    def start_process(self):
        """
        Connect to WPS. It is started if needed, also when it was closed since the last time.
        """
        if self.process is not None and not self._is_running():
            log.info('WPS Office was closed, starting it again')
            self.process = None
            for document in self.docs:
                document.presentation = None
        super().start_process()

    def find_open_presentation(self, file_path):
        """
        The presentation of a file that is open in WPS, or None.

        :param pathlib.Path file_path: The file.
        """
        for presentation in self.process.Presentations:
            if str(presentation.FullName).lower() == str(file_path).lower():
                return presentation
        return None

    def kill(self):
        """
        Close OpenLP's presentations, and WPS if nobody else uses it.
        """
        for document in list(self.docs):
            document.close_presentation()
        if self.process is None:
            return
        try:
            # It is visible when the user opened it
            if self.process.Presentations.Count == 0 and not self.process.Visible:
                self.process.Quit()
        except COM_ERRORS:
            log.exception('Could not close WPS Office')
        self.process = None


class WpsDocument(PowerpointDocument):
    """
    A presentation shown with WPS.
    """
    def __init__(self, controller, document_path):
        super().__init__(controller, document_path)
        self.opened_by_user = False
        self.owns_show = False
        self.service_item_id = None
        self.shown_at = 0

    def _documents_of_same_file(self):
        """OpenLP's other documents that share this one's presentation, such as the preview of the live one."""
        return [document for document in self.controller.docs
                if document is not self and document.presentation is not None and document.file_path == self.file_path]

    def load_presentation(self):
        """
        Open the file, or join in if it is open already.
        """
        # When the live item is processed again, OpenLP closes its document and then loads it again. Closing took it out
        # of these lists, without which it would not be closed the next time.
        if self not in self.controller.docs:
            self.controller.docs.append(self)
        if self.service_item_id is not None and PresentationList().get_presentation_by_id(self.service_item_id) is None:
            PresentationList().add(self, self.service_item_id)
        try:
            self.controller.start_process()
            self.presentation = self.controller.find_open_presentation(self.file_path)
            if self.presentation is None:
                self.opened_by_user = False
                # Read-only, without a new name, with a window
                self.presentation = self.controller.process.Presentations.Open(str(self.file_path), True, False, True)
            else:
                same_file = self._documents_of_same_file()
                self.opened_by_user = same_file[0].opened_by_user if same_file else True
            self.index_map = {}
            self.create_thumbnails()
            self.create_titles_and_notes()
        except COM_ERRORS:
            log.exception('Could not load %s in WPS Office', self.file_path)
            return False
        # Take the focus back, unless there is only one screen
        if len(ScreenList()) > 1:
            Registry().get('main_window').activateWindow()
        return True

    def is_loaded(self):
        """
        Whether the file is open. Unlike OpenLP's own this does not log an error when it is not, several times a second.
        """
        try:
            return self.presentation is not None and self.presentation_file == self.presentation_controller_file
        except COM_ERRORS:
            return False

    def is_active(self):
        """
        Whether the show is running. When a show is ended in WPS itself its window can still be there for a moment, but
        nothing in it works. OpenLP's own check would then go on to report an error, and show the desktop as the slide.
        """
        if not self.is_loaded():
            return False
        try:
            self.presentation.SlideShowWindow.View.State
            return True
        except COM_ERRORS:
            return False

    def get_picture_instead_of_screen(self):
        """
        The picture of the current slide, for when the show cannot be seen on the screen. None if it can be.
        """
        if self.is_active() and time.monotonic() - self.shown_at > DRAWING_TIME:
            return None
        return self.get_thumbnail_path(max(self.ui_slidenumber, 1), True)

    def start_presentation(self):
        """
        Start the show. OpenLP starts a new live item before it closes the old one, which can be of the same file.
        """
        for document in self._documents_of_same_file():
            document.owns_show = False
        super().start_presentation()
        self.owns_show = True
        self.shown_at = time.monotonic()
        self._raise_show()

    def unblank_screen(self):
        super().unblank_screen()
        self.shown_at = time.monotonic()
        self._raise_show()

    def _window_enum_callback(self, hwnd, size):
        """
        Looks for the show's window. OpenLP's own asks every window for its title, but asking one of OpenLP's own
        windows can wait forever: it has to answer itself, and may be waiting for this.
        """
        if is_own_window(hwnd):
            return True
        return super()._window_enum_callback(hwnd, size)

    def _raise_show(self):
        """
        Put the show above other windows. Windows does not let WPS do so itself, as it is not the program in use.
        """
        if not self.presentation_hwnd:
            return
        try:
            # Only going through "always on top" works for another program's window
            for position in (win32con.HWND_TOPMOST, win32con.HWND_NOTOPMOST):
                win32gui.SetWindowPos(self.presentation_hwnd, position, 0, 0, 0, 0,
                                      win32con.SWP_NOMOVE | win32con.SWP_NOSIZE | win32con.SWP_NOACTIVATE |
                                      win32con.SWP_ASYNCWINDOWPOS)
        except pywintypes.error:
            log.exception('Could not put the show above other windows')

    def close_presentation(self):
        """
        Close the file, unless something else still uses it: then only this document's show is ended.
        """
        self.service_item_id = next((item_id for item_id, document in PresentationList()._presentations.items()
                                     if document is self), None)
        if self.presentation is not None and (self.opened_by_user or self._documents_of_same_file()):
            if self.owns_show and self.is_active():
                self.stop_presentation()
            self.presentation = None
        self.owns_show = False
        super().close_presentation()
