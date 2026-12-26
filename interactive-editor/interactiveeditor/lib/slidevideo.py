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
Plays the videos that are the background of single slides, behind the slides of Live.

OpenLP has one player for each screen, and the screen is black while that goes from one video to the next. So this
does not use it. Each video gets a window and a player of its own, under the display's window, and the slide is what
hides that it takes a moment to start:

1. the slide is shown with the video's first frame as its background, which is there at once;
2. the video starts under it;
3. once it really plays, the picture fades away.

The video before it is stopped a little later, when it is out of sight for sure.
"""
import logging
import threading
import time

from PyQt5 import QtCore, QtWidgets

from openlp.core.common.registry import Registry
from openlp.core.ui import HideMode
from openlp.core.ui.media.vlcplayer import get_vlc

log = logging.getLogger(__name__)

# VLC's own limit
REPEATS = 65535
CHECK_MS = 30
# How long a video plays before the picture goes: the first frames can still be black
SETTLE_SECONDS = 0.1
LONGEST_START = 10
# How long a video stays under a slide that covers it: OpenLP's transitions between items take 0.8 seconds
END_DELAY_MS = 900


class Video:
    """
    A video with its own window and player.
    """
    def __init__(self, vlc, instance, path, display):
        self.vlc = vlc
        self.path = path
        self.is_shown = False
        self.has_failed = False
        self._started = time.monotonic()
        self._first_seen = None
        self._stopping = None
        flags = QtCore.Qt.WindowType.FramelessWindowHint | QtCore.Qt.WindowType.Tool | \
            QtCore.Qt.WindowType.WindowStaysOnTopHint | QtCore.Qt.WindowType.WindowTransparentForInput | \
            QtCore.Qt.WindowType.WindowDoesNotAcceptFocus
        # With the same parent as the display and the window of OpenLP's own player: Windows puts windows of one parent
        # above others together, so OpenLP's player would come in front with every raise of the display
        self.window = QtWidgets.QWidget(display.parentWidget(), flags)
        self.window.setObjectName('slide_video_window')
        self.window.setAttribute(QtCore.Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.window.setAttribute(QtCore.Qt.WidgetAttribute.WA_NativeWindow)
        self.window.setAttribute(QtCore.Qt.WidgetAttribute.WA_QuitOnClose, False)
        self.window.setAttribute(QtCore.Qt.WidgetAttribute.WA_MacAlwaysShowToolWindow)
        self.window.setStyleSheet('background: black;')
        self.window.setGeometry(display.geometry())
        # A new window comes on top of the others. It is not seen until the display is on top again
        self.window.setWindowOpacity(0)
        self.window.show()
        display.raise_()
        self.window.setWindowOpacity(1)
        media = instance.media_new_path(str(path))
        media.add_option(':input-repeat={}'.format(REPEATS))
        self.player = instance.media_player_new()
        self.player.set_media(media)
        media.release()
        window_id = int(self.window.winId())
        if QtCore.QSysInfo.productType() == 'windows':
            self.player.set_hwnd(window_id)
        elif QtCore.QSysInfo.kernelType() == 'darwin':
            self.player.set_nsobject(window_id)
        else:
            self.player.set_xwindow(window_id)
        # Cut to fill the screen, as backgrounds that are images are
        self.player.video_set_crop_geometry('{}:{}'.format(self.window.width(), self.window.height()))
        self.player.video_set_mouse_input(False)
        self.player.video_set_key_input(False)
        self.player.play()

    def is_playing(self):
        """
        Whether there is a picture. Sets ``has_failed`` when there will not be one.
        """
        now = time.monotonic()
        if self._first_seen is None:
            if self.player.has_vout() and self.player.get_time() > 0:
                self._first_seen = now
            elif self.player.get_state() == self.vlc.State.Error or now - self._started > LONGEST_START:
                self.has_failed = True
        return self._first_seen is not None and now - self._first_seen >= SETTLE_SECONDS

    def end(self):
        """
        Stop it. VLC can take a moment for that, so it is done in a thread, and the window has to stay until then.
        """
        self.window.hide()

        def stop():
            self.player.stop()
            self.player.release()
        self._stopping = threading.Thread(target=stop, daemon=True)
        self._stopping.start()

    def has_ended(self):
        if self._stopping.is_alive():
            return False
        self.window.deleteLater()
        return True


class SlideVideos(QtCore.QObject):
    """
    The videos of the slides on one display.
    """
    _instance = None

    def __init__(self, display):
        super().__init__(display)
        self.display = display
        self.paths = []
        self.row = None
        self.current = None
        self._ending = []
        self._failed_path = None
        self._timer = QtCore.QTimer(self)
        self._timer.setInterval(CHECK_MS)
        self._timer.timeout.connect(self._check)

    @classmethod
    def _get_instance(cls, vlc):
        """
        VLC itself, with the user's options for it, which can be needed to show anything.
        """
        if SlideVideos._instance is None:
            options = ['--no-video-title-show', '--no-audio']
            own_options = (Registry().get('settings').value('media/vlc arguments') or '').split()
            SlideVideos._instance = (vlc.Instance(options + own_options) if own_options else None) or \
                vlc.Instance(options)
        return SlideVideos._instance

    def _cover(self, row, is_covered):
        self.display._run_javascript('Display.coverSlideVideo({row}, {covered});'.format(
            row=row, covered='true' if is_covered else 'false'))

    def set_paths(self, paths):
        """
        Called once the display has other slides, each with its first frame.

        :param paths: The video of each slide, or None. Empty for anything else that is on the display
        """
        self.paths = paths
        self.row = None
        self._failed_path = None

    def before_slide(self, row):
        """
        Called before the display goes to a slide.
        """
        self.row = row
        path = self._path()
        if any(self.paths):
            # When the video plays already, the slide comes without the picture: it would jump back to the first frame
            is_playing = bool(path and self.current and self.current.path == path and self.current.is_shown)
            self._cover(row, not is_playing)
        self._failed_path = None

    def _path(self):
        return self.paths[self.row] if isinstance(self.row, int) and 0 <= self.row < len(self.paths) else None

    def update(self):
        """
        Have the video playing that should be: that of the slide, while the display is visible.
        """
        is_visible = self.display.isVisible() and self.display.hide_mode != HideMode.Screen
        path = self._path() if is_visible else None
        if path is not None and path == self._failed_path:
            return
        if self.current and self.current.path != path:
            self._end_current(END_DELAY_MS if is_visible else 0)
        if path and not self.current:
            vlc = get_vlc()
            if not vlc:
                return
            try:
                self.current = Video(vlc, self._get_instance(vlc), path, self.display)
            except Exception:
                log.exception('Could not play %s', path)
                self._failed_path = path
                return
            self._timer.start()

    def _end_current(self, delay):
        video, self.current = self.current, None
        if video.is_shown and self._path() is not None and not delay:
            # For when the display is shown again
            self._cover(self.row, True)
        self._ending.append((time.monotonic() + delay / 1000, video, False))
        self._timer.start()
        if not delay:
            self._check()

    def _check(self):
        """
        See to the videos that start and end.
        """
        video = self.current
        if video and not video.is_shown:
            if video.is_playing():
                video.is_shown = True
                self._cover(self.row, False)
            elif video.has_failed:
                log.warning('Could not play %s: its slide keeps the picture', video.path)
                self._failed_path = video.path
                self._end_current(0)
                return
        remaining = []
        for moment, ending, is_stopping in self._ending:
            if not is_stopping and time.monotonic() >= moment:
                ending.end()
                is_stopping = True
            if not is_stopping or not ending.has_ended():
                remaining.append((moment, ending, is_stopping))
        self._ending = remaining
        if not remaining and (not self.current or self.current.is_shown):
            self._timer.stop()

    def close(self):
        """
        Stop everything now, as the display is about to go.
        """
        self.paths = []
        if self.current:
            self._end_current(0)
        for _moment, video, is_stopping in self._ending:
            if not is_stopping:
                video.end()
            video._stopping.join(3)
            video.has_ended()
        self._ending = []
        self._timer.stop()
