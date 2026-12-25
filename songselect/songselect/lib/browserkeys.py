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
Pressing keys in the browser for the user: to copy, and to go to another page in the same tab. Only on Windows, and only
in a browser's window.
"""
import ctypes
import os
import sys

from PyQt5 import QtCore, QtWidgets

IS_SUPPORTED = sys.platform == 'win32'
CHROMIUM_BROWSERS = ('chrome.exe', 'msedge.exe', 'brave.exe', 'opera.exe', 'vivaldi.exe', 'chromium.exe', 'arc.exe')
BROWSERS = CHROMIUM_BROWSERS + ('firefox.exe', 'librewolf.exe', 'waterfox.exe', 'zen.exe')

KEY_CONTROL = 0x11
KEY_ENTER = 0x0d
KEY_F6 = 0x75
# With Ctrl: select everything and copy it, or go to the address bar, which selects the address, and copy that
COPY_PAGE = (ord('A'), ord('C'))
COPY_LINK = (ord('L'), ord('C'))
# The browser needs a moment to become active and to go to the address bar, in milliseconds
KEY_DELAY = 200

INPUT_KEYBOARD = 1
KEYEVENTF_KEYUP = 2
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
GWL_EXSTYLE = -20
WS_EX_NOACTIVATE = 0x08000000
GW_HWNDNEXT = 2


# Without ctypes.wintypes, which OpenLP's own build may not come with
class _KeyboardInput(ctypes.Structure):
    _fields_ = [('wVk', ctypes.c_ushort), ('wScan', ctypes.c_ushort), ('dwFlags', ctypes.c_ulong),
                ('time', ctypes.c_ulong), ('dwExtraInfo', ctypes.c_size_t)]


class _MouseInput(ctypes.Structure):
    # Not used, but the largest of the kinds of input: Windows checks the size
    _fields_ = [('dx', ctypes.c_long), ('dy', ctypes.c_long), ('mouseData', ctypes.c_ulong),
                ('dwFlags', ctypes.c_ulong), ('time', ctypes.c_ulong), ('dwExtraInfo', ctypes.c_size_t)]


class _InputUnion(ctypes.Union):
    _fields_ = [('ki', _KeyboardInput), ('mi', _MouseInput)]


class _Input(ctypes.Structure):
    _fields_ = [('type', ctypes.c_ulong), ('union', _InputUnion)]


def _libraries():
    """Windows' functions, with the types that are not a plain int."""
    user32, kernel32 = ctypes.WinDLL('user32'), ctypes.WinDLL('kernel32')
    window = ctypes.c_void_p
    user32.GetForegroundWindow.restype = window
    user32.GetTopWindow.argtypes, user32.GetTopWindow.restype = [window], window
    user32.GetWindow.argtypes, user32.GetWindow.restype = [window, ctypes.c_uint], window
    user32.IsWindowVisible.argtypes = user32.IsIconic.argtypes = user32.SetForegroundWindow.argtypes = [window]
    user32.GetWindowTextLengthW.argtypes = [window]
    user32.GetWindowLongW.argtypes = [window, ctypes.c_int]
    user32.SetWindowLongW.argtypes = [window, ctypes.c_int, ctypes.c_long]
    user32.GetWindowThreadProcessId.argtypes = [window, ctypes.POINTER(ctypes.c_ulong)]
    kernel32.OpenProcess.restype = ctypes.c_void_p
    kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
    kernel32.QueryFullProcessImageNameW.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_wchar_p,
                                                    ctypes.POINTER(ctypes.c_ulong)]
    return user32, kernel32


def keep_inactive(window):
    """
    Keep a window from becoming the active one when it is clicked on. Qt's own flag for this does not manage that.

    :param window: The window's handle.
    """
    if IS_SUPPORTED:
        user32, _ = _libraries()
        style = user32.GetWindowLongW(window, GWL_EXSTYLE)
        user32.SetWindowLongW(window, GWL_EXSTYLE, ctypes.c_long(style | WS_EX_NOACTIVATE))


def _program(window):
    """
    The file name of the program a window is of, such as 'chrome.exe'. Empty when that is not known.
    """
    user32, kernel32 = _libraries()
    process_id = ctypes.c_ulong()
    user32.GetWindowThreadProcessId(window, ctypes.byref(process_id))
    process = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, process_id)
    if not process:
        return ''
    try:
        path = ctypes.create_unicode_buffer(1024)
        size = ctypes.c_ulong(len(path))
        if not kernel32.QueryFullProcessImageNameW(process, 0, path, ctypes.byref(size)):
            return ''
        return os.path.basename(path.value).lower()
    finally:
        kernel32.CloseHandle(process)


def active_program():
    """The file name of the program whose window is active."""
    return _program(_libraries()[0].GetForegroundWindow())


def activate_browser():
    """
    Make the browser window active that is above the others, if none is active.

    :return: Whether there is one.
    """
    if active_program() in BROWSERS:
        return True
    user32, _ = _libraries()
    window = user32.GetTopWindow(None)
    while window:
        if user32.IsWindowVisible(window) and not user32.IsIconic(window) and user32.GetWindowTextLengthW(window) \
                and _program(window) in BROWSERS:
            return bool(user32.SetForegroundWindow(window))
        window = user32.GetWindow(window, GW_HWNDNEXT)
    return False


def send_keys(keys):
    """
    Press and release keys, in the active window.

    :param keys: A list of (virtual key code, whether it goes down).
    :return: Whether Windows took them all.
    """
    inputs = (_Input * len(keys))()
    for item, (key, is_down) in zip(inputs, keys):
        item.type = INPUT_KEYBOARD
        item.union.ki = _KeyboardInput(wVk=key, dwFlags=0 if is_down else KEYEVENTF_KEYUP)
    return ctypes.WinDLL('user32').SendInput(len(inputs), inputs, ctypes.sizeof(_Input)) == len(inputs)


def press_with_control(key):
    """
    Press Ctrl with a key, if a browser is still active.

    :param key: The virtual key code.
    :return: Whether it was pressed.
    """
    return active_program() in BROWSERS and send_keys(
        [(KEY_CONTROL, True), (key, True), (key, False), (KEY_CONTROL, False)])


def copy_in_browser(keys):
    """
    Press Ctrl with each of these keys in the browser, one after the other.

    :param keys: COPY_PAGE or COPY_LINK.
    :return: Whether there is a browser to press them in.
    """
    if not IS_SUPPORTED or not activate_browser():
        return False
    if keys == COPY_PAGE and active_program() in CHROMIUM_BROWSERS:
        # From the address bar to the page: that is where copying the link leaves the user
        keys = (KEY_F6,) + keys
    for number, key in enumerate(keys):
        QtCore.QTimer.singleShot(KEY_DELAY * (number + 1), lambda key=key: press_with_control(key))
    return True


class BrowserTab(QtCore.QObject):
    """
    Goes to a page in the tab that is open in the browser, if that is one of the same website. Any other tab is left
    alone. It uses the clipboard, to read the tab's address and to paste the new one, and puts back what was there.
    """
    # The page has to be opened in another way: the tab is of another website, or the browser is not there anymore
    failed = QtCore.pyqtSignal(str)

    def __init__(self, parent, website):
        """
        :param website: What the address of a tab has to start with.
        """
        super().__init__(parent)
        self.website = website
        self.clipboard = QtWidgets.QApplication.clipboard()
        self.is_busy = False
        self._url = None
        self._next_url = None
        self._old_contents = None

    def open(self, url):
        """
        Go to a page. When this is still busy with another one, that is done first.

        :return: Whether there is a browser to try it in. :attr:`failed` tells if it does not work after all.
        """
        if self.is_busy:
            self._next_url = url
            return True
        if not IS_SUPPORTED or not activate_browser():
            return False
        self.is_busy = True
        self._url = url
        contents = self.clipboard.mimeData()
        self._old_contents = QtCore.QMimeData()
        for mime_type in contents.formats():
            self._old_contents.setData(mime_type, contents.data(mime_type))
        # An address that was copied before must not be taken for that of this tab
        self.clipboard.clear()
        self._then(self._go_to_address_bar)
        return True

    def _then(self, step):
        # Nothing more once it is cancelled
        QtCore.QTimer.singleShot(KEY_DELAY, lambda: self.is_busy and step())

    def cancel(self):
        """
        Stop, and put the clipboard back.
        """
        if self.is_busy:
            self.is_busy = False
            self.clipboard.setMimeData(self._old_contents)

    def _go_to_address_bar(self):
        if press_with_control(COPY_LINK[0]):
            self._then(self._copy_address)
        else:
            self._finish(False)

    def _copy_address(self):
        if press_with_control(COPY_LINK[1]):
            self._then(self._paste_address)
        else:
            self._finish(False)

    def _paste_address(self):
        if not self.clipboard.text().startswith(self.website):
            self._finish(False)
            return
        self.clipboard.setText(self._url)
        if press_with_control(ord('V')):
            self._then(self._press_enter)
        else:
            self._finish(False)

    def _press_enter(self):
        is_pressed = active_program() in BROWSERS and send_keys([(KEY_ENTER, True), (KEY_ENTER, False)])
        self._finish(is_pressed)

    def _finish(self, is_open):
        self.clipboard.setMimeData(self._old_contents)
        self._old_contents = None
        url, next_url = self._url, self._next_url
        self._url = self._next_url = None
        # Putting the clipboard back is not the user copying something: that is told right away or in the next event
        QtWidgets.QApplication.processEvents(QtCore.QEventLoop.ExcludeUserInputEvents)
        self.is_busy = False
        if next_url is not None:
            if not self.open(next_url):
                self.failed.emit(next_url)
        elif not is_open:
            self.failed.emit(url)
