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
Still pictures of videos, made with VLC. They cover a video until it plays, and stand for it where it does not.
"""
import ctypes
import logging
import time

from PyQt5 import QtCore, QtGui, QtWidgets

from openlp.core.ui.media.vlcplayer import get_vlc

log = logging.getLogger(__name__)

LONGEST_WAIT = 10
# The moment of the still that stands for the video, in seconds. Many videos start with a black screen.
STILL_MOMENT = 2
LARGEST_WIDTH = 1920

# The types of libvlc_video_set_callbacks() and libvlc_video_set_format_callbacks()
Pointer, Number = ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint)
LockCallback = ctypes.CFUNCTYPE(Pointer, Pointer, ctypes.POINTER(Pointer))
UnlockCallback = ctypes.CFUNCTYPE(None, Pointer, Pointer, ctypes.POINTER(Pointer))
ShowCallback = ctypes.CFUNCTYPE(None, Pointer, Pointer)
FormatCallback = ctypes.CFUNCTYPE(ctypes.c_uint, ctypes.POINTER(Pointer), Pointer, Number, Number, Number, Number)


class Frames:
    """
    Gets the pictures of a video from VLC, and keeps the first and one from a moment later. VLC calls all of this from
    threads of its own.
    """
    def __init__(self):
        self.width = self.height = 0
        # The size the video has on the screen. The one VLC gives with the pictures can be rounded up
        self.shape = None
        self.first = self.still = self.first_moment = None
        self._buffer = None

    def on_format(self, _opaque, chroma, width, height, pitches, lines):
        scale = min(1, LARGEST_WIDTH / max(1, width[0]))
        self.width, self.height = max(1, round(width[0] * scale)), max(1, round(height[0] * scale))
        width[0], height[0] = self.width, self.height
        pitches[0], lines[0] = self.width * 4, self.height
        # With some room, as VLC may write whole blocks
        self._buffer = ctypes.create_string_buffer(self.width * (self.height + 32) * 4)
        ctypes.memmove(chroma, b'RV32', 4)
        return 1

    def on_lock(self, _opaque, planes):
        planes[0] = ctypes.addressof(self._buffer)
        return None

    def on_show(self, _opaque, _picture):
        moment = time.monotonic()
        if self.first is None:
            self.first = self.still = ctypes.string_at(self._buffer, self.width * self.height * 4)
            self.first_moment = moment
        elif not self.is_done():
            self.still = ctypes.string_at(self._buffer, self.width * self.height * 4)

    def is_done(self):
        return self.first is not None and time.monotonic() - self.first_moment > STILL_MOMENT

    def save(self, data, path):
        image = QtGui.QImage(data, self.width, self.height, self.width * 4, QtGui.QImage.Format.Format_RGB32)
        if self.shape and self.shape[0] and self.shape[1]:
            height = round(self.width * self.shape[1] / self.shape[0])
            image = image.scaled(self.width, height, QtCore.Qt.AspectRatioMode.IgnoreAspectRatio,
                                 QtCore.Qt.TransformationMode.SmoothTransformation)
        return image.save(str(path), 'JPG', 92)


def make_stills(source, first_path, still_path):
    """
    Save the first frame of a video, and one from a moment later.

    :param source: The path of the video
    :param first_path: Where to save the first frame
    :param still_path: Where to save the other
    :return: Whether it could: not without VLC, or when the file is not a video it can play
    """
    vlc = get_vlc()
    if not vlc:
        log.warning('There is no VLC to play %s', source)
        return False
    instance = vlc.Instance('--no-audio', '--no-video-title-show')
    media = instance.media_new_path(str(source))
    media.add_option(':avcodec-hw=none')
    player = instance.media_player_new()
    player.set_media(media)
    frames = Frames()
    # These have to be kept for as long as VLC uses them
    callbacks = [LockCallback(frames.on_lock), UnlockCallback(lambda *arguments: None), ShowCallback(frames.on_show)]
    format_callback = FormatCallback(frames.on_format)
    for name, types, functions in (
            ('libvlc_video_set_callbacks', [LockCallback, UnlockCallback, ShowCallback, Pointer], [*callbacks, None]),
            ('libvlc_video_set_format_callbacks', [FormatCallback, Pointer], [format_callback, None])):
        function = vlc.dll[name]
        function.restype = None
        function.argtypes = [Pointer, *types]
        function(player._as_parameter_, *functions)
    player.play()
    end = time.monotonic() + LONGEST_WAIT
    finished = (vlc.State.Ended, vlc.State.Error)
    while time.monotonic() < end and player.get_state() not in finished and not frames.is_done():
        # So that the window is not reported as not responding. What the user does meanwhile waits
        QtWidgets.QApplication.processEvents(QtCore.QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents)
        time.sleep(.01)
    if frames.first is not None:
        frames.shape = player.video_get_size(0)
    # After this VLC does not call the functions again
    player.stop()
    player.release()
    media.release()
    instance.release()
    if frames.first is None:
        log.warning('VLC could not play %s', source)
        return False
    return frames.save(frames.first, first_path) and frames.save(frames.still, still_path)
