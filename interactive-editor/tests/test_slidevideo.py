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
Tests for the videos behind single slides: which plays when. ``video_session.py`` plays real ones.
"""
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from PyQt5 import QtWidgets

from interactiveeditor.lib import slidevideo
from interactiveeditor.lib.slidevideo import SlideVideos
from openlp.core.ui import HideMode

SEA, SKY = Path('sea.mp4'), Path('sky.mp4')


class FakeVideo:
    """A video that plays when it is told to"""
    made = []

    def __init__(self, vlc, instance, path, display):
        self.path, self.is_shown, self.has_failed, self.plays, self.is_ended = path, False, False, False, False
        self._stopping = MagicMock()
        FakeVideo.made.append(self)

    def is_playing(self):
        return self.plays

    def end(self):
        self.is_ended = True

    def has_ended(self):
        return True


class Display(QtWidgets.QWidget):
    hide_mode = None

    def __init__(self):
        super().__init__()
        self.scripts = []

    def _run_javascript(self, script):
        self.scripts.append(script)


@pytest.fixture
def videos(settings):
    FakeVideo.made = []
    display = Display()
    display.show()
    with patch.object(slidevideo, 'Video', FakeVideo), patch.object(slidevideo, 'get_vlc', MagicMock()), \
            patch.object(SlideVideos, '_get_instance', MagicMock()), patch.object(slidevideo, 'END_DELAY_MS', 50):
        slide_videos = SlideVideos(display)
        slide_videos.set_paths([None, SEA, SEA, SKY])
        yield slide_videos
        slide_videos.close()
    display.close()


def _go(videos, row):
    videos.before_slide(row)
    videos.display.scripts.append(f'go {row}')
    videos.update()


def _start(videos, row):
    _go(videos, row)
    FakeVideo.made[-1].plays = True
    videos._check()
    videos.display.scripts.clear()


def test_picture_covers_the_start(videos):
    """The slide comes with its picture, which only goes once the video plays"""
    _go(videos, 1)
    videos._check()
    assert videos.display.scripts == ['Display.coverSlideVideo(1, true);', 'go 1']
    FakeVideo.made[0].plays = True
    videos._check()
    assert videos.display.scripts[-1] == 'Display.coverSlideVideo(1, false);'


def test_same_video_plays_on(videos):
    """The next slide with the same video comes without the picture"""
    _start(videos, 1)
    _go(videos, 2)
    assert videos.display.scripts == ['Display.coverSlideVideo(2, false);', 'go 2'] and len(FakeVideo.made) == 1


def test_next_video(videos, qtbot):
    """The video before it goes on for a moment, until it is surely covered"""
    _start(videos, 1)
    _go(videos, 3)
    first, second = FakeVideo.made
    assert second.path == SKY and not first.is_ended
    qtbot.waitUntil(lambda: first.is_ended)
    assert not second.is_ended


def test_slide_without_a_video(videos, qtbot):
    _start(videos, 1)
    _go(videos, 0)
    qtbot.waitUntil(lambda: FakeVideo.made[0].is_ended)
    assert videos.current is None and not videos._timer.isActive()


def test_hidden_display(videos):
    """No video on the user's own desktop: it stops at once, starts again later, and never starts while hidden"""
    _start(videos, 1)
    videos.display.hide_mode = HideMode.Screen
    videos.update()
    assert FakeVideo.made[0].is_ended and videos.display.scripts == ['Display.coverSlideVideo(1, true);']
    _go(videos, 3)
    assert len(FakeVideo.made) == 1
    videos.display.hide_mode = None
    videos.update()
    assert FakeVideo.made[1].path == SKY
    # With one screen the display is often not there at all
    videos.display.hide()
    videos.update()
    assert FakeVideo.made[1].is_ended and videos.current is None


@pytest.mark.parametrize('hide_mode', [HideMode.Blank, HideMode.Theme])
def test_covered_display(videos, hide_mode):
    """It plays on behind a black screen, and shows with the theme"""
    _start(videos, 1)
    videos.display.hide_mode = hide_mode
    videos.update()
    assert not FakeVideo.made[0].is_ended


def test_video_that_does_not_play(videos):
    """The slide keeps its picture, and it is not tried over and over"""
    _go(videos, 1)
    FakeVideo.made[0].has_failed = True
    videos._check()
    videos.update()
    assert len(FakeVideo.made) == 1 and 'false' not in ' '.join(videos.display.scripts)
    _go(videos, 3)
    assert len(FakeVideo.made) == 2


def test_other_content(videos, qtbot):
    """Something else on the display stops the video"""
    _start(videos, 1)
    videos.set_paths([])
    videos.update()
    qtbot.waitUntil(lambda: FakeVideo.made[0].is_ended)
