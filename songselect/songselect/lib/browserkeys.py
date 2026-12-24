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
Pressing the keys that copy in the browser, for the user. Only on Windows, and only when a browser is the active window.
"""
import ctypes
import os
import sys

IS_SUPPORTED = sys.platform == 'win32'
BROWSERS = ('chrome.exe', 'msedge.exe', 'firefox.exe', 'brave.exe', 'opera.exe', 'vivaldi.exe', 'chromium.exe',
            'arc.exe', 'librewolf.exe', 'waterfox.exe', 'zen.exe')

KEY_CONTROL = 0x11
# With Ctrl: select everything and copy it, or go to the address bar, which selects the address, and copy that
COPY_PAGE = 'AC'
COPY_LINK = 'LC'

INPUT_KEYBOARD = 1
KEYEVENTF_KEYUP = 2
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000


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


def active_program():
    """
    The file name of the program whose window is active, such as 'chrome.exe'. Empty when that is not known.
    """
    user32, kernel32 = ctypes.WinDLL('user32'), ctypes.WinDLL('kernel32')
    user32.GetForegroundWindow.restype = ctypes.c_void_p
    user32.GetWindowThreadProcessId.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_ulong)]
    kernel32.OpenProcess.restype = ctypes.c_void_p
    kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
    kernel32.QueryFullProcessImageNameW.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_wchar_p,
                                                    ctypes.POINTER(ctypes.c_ulong)]
    process_id = ctypes.c_ulong()
    user32.GetWindowThreadProcessId(user32.GetForegroundWindow(), ctypes.byref(process_id))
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


def copy_in_browser(letters):
    """
    Press Ctrl with each of these letters in the browser.

    :param letters: COPY_PAGE or COPY_LINK.
    :return: Whether they were pressed. They are not when another program is active.
    """
    if not IS_SUPPORTED or active_program() not in BROWSERS:
        return False
    keys = [(KEY_CONTROL, True)]
    for letter in letters:
        keys += [(ord(letter), True), (ord(letter), False)]
    return send_keys(keys + [(KEY_CONTROL, False)])
