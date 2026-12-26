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
Plays videos as the background of single slides in a real OpenLP, and looks at the screen while it does.

    python tests/video_session.py <OpenLP.exe> <video> <other video>

It needs Windows, an installed OpenLP, and two videos that are not all dark. OpenLP must not be running. It gets its own
temporary data folder and settings, so it does not touch the installed plugins. Its display is a small window at the
top left of the screen, which must stay uncovered. It takes about a minute. With SESSION_SCREENSHOTS set to a folder,
the pictures and the log are kept there. With SESSION_TRANSITIONS set, OpenLP fades between items. To see that a video
is repeated without a gap, the other video has to be shorter than 6 seconds.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[1]
TIME_LIMIT = 80
SETTINGS = """[core]
application%20version=3.1.7
has%20run%20wizard=true
show%20splash=false
update%20check=false
display%20on%20monitor=true
[advanced]
enable%20exit%20confirmation=false
[settings]
version=3
[custom]
status=1
[media]
status=1
[api]
update%20check=false
[themes]
item%20transitions={transitions}
"""
# Loaded by OpenLP as if it were a plugin, so that it also works in an installed OpenLP
DRIVER = r'''
import ctypes, faulthandler, importlib, json, os, threading, time, traceback
from ctypes import wintypes
from pathlib import Path
from PyQt5 import QtCore, QtGui, QtWidgets
from openlp.core.common.registry import Registry
from openlp.core.display.screens import ScreenList
from openlp.core.lib.serviceitem import ServiceItem
from openlp.core.lib.theme import Theme
from openlp.core.ui import HideMode

sandbox = Path(os.environ['SESSION_SANDBOX'])
said = {'steps': []}
stack_file = open(sandbox / 'stack.log', 'w')
faulthandler.enable(stack_file)
faulthandler.dump_traceback_later(int(os.environ['SESSION_TIME_LIMIT']) - 5, file=stack_file)
# Before the display is made
ScreenList().current.custom_geometry = QtCore.QRect(0, 0, 640, 360)
WIDTH, HEIGHT = 32, 18
GREEN, ORANGE, MAGENTA = (0, 160, 0), (240, 140, 20), (255, 0, 255)


def pump(seconds):
    until(lambda: False, seconds)


def until(condition, seconds):
    end = time.time() + seconds
    while time.time() < end and not condition():
        QtWidgets.QApplication.processEvents()
        time.sleep(.004)
    return bool(condition())


def check(ok, what, found=''):
    said['steps'].append([bool(ok), what, str(found)])


class Watcher(threading.Thread):
    """
    Takes small pictures of what is on the screen in the place of the display, also while OpenLP is busy.
    """
    def __init__(self, window):
        super().__init__(daemon=True)
        self.rect = wintypes.RECT()
        ctypes.windll.user32.GetWindowRect(wintypes.HWND(window), ctypes.byref(self.rect))
        self.pictures = []

    def run(self):
        user, gdi = ctypes.WinDLL('user32'), ctypes.WinDLL('gdi32')
        P, I = ctypes.c_void_p, ctypes.c_int
        for function, result, arguments in (
                (user.GetDC, P, [P]), (gdi.CreateCompatibleDC, P, [P]), (gdi.CreateCompatibleBitmap, P, [P, I, I]),
                (gdi.SelectObject, P, [P, P]), (gdi.SetStretchBltMode, I, [P, I]),
                (gdi.StretchBlt, I, [P, I, I, I, I, P, I, I, I, I, wintypes.DWORD]),
                (gdi.GetDIBits, I, [P, P, wintypes.UINT, wintypes.UINT, P, P, wintypes.UINT])):
            function.restype, function.argtypes = result, arguments
        screen = user.GetDC(None)
        memory = gdi.CreateCompatibleDC(screen)
        bitmap = gdi.CreateCompatibleBitmap(screen, WIDTH, HEIGHT)
        gdi.SelectObject(memory, bitmap)
        gdi.SetStretchBltMode(memory, 4)
        header = (ctypes.c_uint32 * 10)(40, WIDTH, 2 ** 32 - HEIGHT, 1 | 32 << 16)
        left, top = self.rect.left, self.rect.top
        width, height = self.rect.right - left, self.rect.bottom - top
        while True:
            gdi.StretchBlt(memory, 0, 0, WIDTH, HEIGHT, screen, left, top, width, height, 0x00CC0020)
            pixels = (ctypes.c_ubyte * (WIDTH * HEIGHT * 4))()
            gdi.GetDIBits(memory, bitmap, 0, HEIGHT, pixels, header, 0)
            data = bytes(pixels)
            self.pictures.append((time.time(), [(data[i + 2], data[i + 1], data[i]) for i in range(0, len(data), 4)]))
            time.sleep(.01)

    def since(self, moment):
        return [picture for taken, picture in list(self.pictures) if taken >= moment]

    def now(self):
        return self.pictures[-1][1]


def share(picture, color):
    return sum(all(abs(a - b) < 40 for a, b in zip(pixel, color)) for pixel in picture) / len(picture)


def is_black(picture):
    return max(max(pixel) for pixel in picture) < 40


def is_moving(watcher):
    moment = time.time()
    pump(.7)
    pictures = watcher.since(moment)
    return sum(abs(a - b) for one, other in zip(pictures[0], pictures[-1]) for a, b in zip(one, other)) > 300


def looks_like(picture, still):
    """Whether a picture of the screen is much like a still of a video, which is a moment from it"""
    image = QtGui.QImage(str(still)).scaled(WIDTH, HEIGHT, transformMode=QtCore.Qt.SmoothTransformation)
    colors = [QtGui.QColor(image.pixel(x, y)).getRgb()[:3] for y in range(HEIGHT) for x in range(WIDTH)]
    return sum(all(abs(a - b) < 60 for a, b in zip(*pair)) for pair in zip(picture, colors)) / len(colors) > .6


def save(name):
    display = Registry().get('live_controller').displays[0]
    screen = QtWidgets.QApplication.primaryScreen()
    screen.grabWindow(0, 0, 0, display.width(), display.height()).save(str(sandbox / name))


def item_of(title, backgrounds):
    item = ServiceItem(Registry().get('custom_plugin'))
    item.title = title
    for number, background in enumerate(backgrounds, 1):
        item.add_from_text(f'{title} {number}', str(number))
        if background:
            item.slides[-1]['metadata'] = {'slide_background': background}
    return item


def session():
    live = Registry().get('live_controller')
    plugin = Registry().get('interactive_editor_plugin')
    package = type(plugin).__module__.rpartition('.')[0] + '.lib.'
    backgrounds = importlib.import_module(package + 'backgrounds')
    make_stills = importlib.import_module(package + 'videostills').make_stills
    started = time.time()
    video, other = [backgrounds.add_media(path, make_stills) for path in json.loads(os.environ['SESSION_VIDEOS'])]
    check(video and other and video.startswith('video:'), 'videos are added', [video, other])
    said['adding took'] = time.time() - started
    stills = backgrounds.still_paths(backgrounds.background_video(video))
    other_still = backgrounds.still_paths(backgrounds.background_video(other))[1]
    check(all(QtGui.QImage(str(still)).width() > 100 for still in stills), 'with their still pictures')
    for still in stills:
        QtGui.QImage(str(still)).save(str(sandbox / ('still-' + still.name + '.png')))
    picture = QtGui.QImage(640, 360, QtGui.QImage.Format_RGB32)
    picture.fill(QtGui.QColor(*ORANGE))
    picture.save(str(sandbox / 'orange.png'))
    orange = backgrounds.add_media(sandbox / 'orange.png', make_stills)
    theme, theme_manager = Theme(), Registry().get('theme_manager')
    theme.theme_name, theme.background_color = 'Session', QtGui.QColor(*GREEN).name()
    theme.display_vertical_align = theme.display_horizontal_align = 1
    theme_manager._theme_list['Session'] = theme
    theme_manager.global_theme = 'Session'

    display = live.displays[0]
    # What shows through a hole
    floor = QtWidgets.QWidget(None, QtCore.Qt.FramelessWindowHint | QtCore.Qt.Tool | QtCore.Qt.WindowStaysOnTopHint)
    floor.setAttribute(QtCore.Qt.WA_ShowWithoutActivating)
    floor.setStyleSheet('background: #ff00ff')
    floor.setGeometry(display.geometry())
    floor.show()
    display.raise_()
    watcher = Watcher(int(display.winId()))
    watcher.start()

    def windows():
        return [widget for widget in QtWidgets.QApplication.allWidgets()
                if widget.objectName() == 'slide_video_window' and widget.isVisible()]

    def go(row, what, seconds=1.6):
        """Go to a slide, and check that there is no moment without a picture"""
        moment = time.time()
        live.preview_widget.change_slide(row)
        live.slide_selected()
        pump(seconds)
        pictures = watcher.since(moment)
        black, holes = sum(map(is_black, pictures)), sum(share(one, MAGENTA) > .2 for one in pictures)
        check(len(pictures) > 40 and not black and not holes, what + ': no black and no holes',
              f'{black} black and {holes} with holes of {len(pictures)} pictures')
        return pictures

    live.add_service_item(item_of('Slide', [None, video, orange, other, other, video, None]))
    pump(1)
    check(share(watcher.now(), GREEN) > .9, 'a slide without a background has the theme behind it')
    check(not windows(), 'and no video plays')
    pictures = go(1, 'theme to video')
    # The text is white, at the right, where neither the theme nor this video is
    white = [max(min(one[y * WIDTH + x]) for y in range(5, 11) for x in range(WIDTH // 2, WIDTH)) for one in pictures]
    check(min(white) > max(white) / 2, 'the text does not blink', [min(white), max(white)])
    check(is_moving(watcher), 'the video plays')
    check(len(windows()) == 1, 'in one window', len(windows()))
    save('video.png')
    go(2, 'video to image')
    check(share(watcher.now(), ORANGE) > .9 and not windows(), 'the image shows, and the video has stopped')
    go(3, 'image to video')
    window = windows()
    pictures = go(4, 'video to a slide with the same one')
    check(window and windows() == window, 'it plays on')
    jumps = [sum(abs(a - b) for p, q in zip(one, two) for a, b in zip(p, q))
             for one, two in zip(pictures, pictures[1:])]
    said['largest change between pictures'] = max(jumps)
    go(5, 'video to video')
    check(is_moving(watcher) and len(windows()) == 1, 'the other video plays')
    for row in (3, 5, 1, 3, 5, 4):
        live.preview_widget.change_slide(row)
        live.slide_selected()
        pump(.12)
    moment = time.time()
    pump(2)
    pictures = watcher.since(moment)
    check(not any(map(is_black, pictures)) and is_moving(watcher) and len(windows()) == 1,
          'going through slides fast ends with one video', len(windows()))

    moment = time.time()
    pump(6)
    pictures = watcher.since(moment)
    check(not any(map(is_black, pictures)) and not any(share(one, MAGENTA) > .2 for one in pictures),
          'no black while it repeats')

    live.set_hide_mode(HideMode.Blank)
    pump(1.2)
    check(is_black(watcher.now()), 'black screen')
    live.set_hide_mode(None)
    pump(1.2)
    check(is_moving(watcher), 'and the video is back')
    live.set_hide_mode(HideMode.Screen)
    pump(1.5)
    check(share(watcher.now(), MAGENTA) > .9 and not windows(), 'the desktop shows, and nothing plays',
          share(watcher.now(), MAGENTA))
    live.set_hide_mode(None)
    pump(2)
    check(is_moving(watcher), 'and the video is back')
    live.set_hide_mode(HideMode.Theme)
    pump(1.2)
    check(is_moving(watcher), '"Show Theme" shows the video without the text')
    save('theme.png')
    live.set_hide_mode(None)
    pump(.5)

    # Another item, and back to one that starts with a video
    moment = time.time()
    live.add_service_item(item_of('Other', [None, None]))
    pump(1.6)
    check(share(watcher.now(), GREEN) > .9 and not windows(), 'another item stops it')
    live.add_service_item(item_of('First', [video]))
    pump(1.6)
    check(is_moving(watcher), 'an item can start with a video')
    pictures = watcher.since(moment)
    check(not any(map(is_black, pictures)) and not any(share(one, MAGENTA) > .2 for one in pictures),
          'without black or holes between the items')
    # The preview is a page of its own, without videos
    image = live.preview_display.grab().toImage()
    still = QtGui.QImage(str(stills[1])).scaled(image.size())
    points = [(image.width() * x // 10, image.height() * y // 10) for x in range(1, 10) for y in range(7, 10)]
    difference = max(abs(QtGui.QColor(image.pixel(*point)).lightness() - QtGui.QColor(still.pixel(*point)).lightness())
                     for point in points)
    check(difference < 60, 'the Live panel shows a still picture', difference)

    # A theme that has a video itself, which OpenLP plays
    # (Its window was there before the one that shows holes, so it is under that)
    Registry().get('settings').setValue('media/media auto start', QtCore.Qt.Checked)
    live.vlc_widget.raise_()
    display.raise_()
    theme.background_type, theme.background_filename = 'video', backgrounds.background_video(video)
    live.add_service_item(item_of('Theme', [None, other, orange, None]))
    pump(3)
    check(is_moving(watcher) and not windows(), "the theme's own video plays")
    go(1, "theme's video to the slide's")
    check(is_moving(watcher) and len(windows()) == 1 and looks_like(watcher.now(), other_still),
          "the slide's video plays")
    save('over-theme-video.png')
    go(2, 'to an image')
    check(share(watcher.now(), ORANGE) > .9, 'the image is over the theme video')
    go(3, "to the theme's video")
    check(is_moving(watcher) and not windows(), "the theme's own video still plays")
    live.add_service_item(item_of('Both', [other, None]))
    pump(3)
    check(is_moving(watcher) and looks_like(watcher.now(), other_still) and not looks_like(watcher.now(), stills[1]),
          "an item can start with a video over the theme's")
    save('starts-over-theme-video.png')
    go(1, "and go on with the theme's")
    check(looks_like(watcher.now(), stills[1]), 'which then shows')
    theme.background_type = 'solid'
    live.add_service_item(item_of('Again', [None, video]))
    pump(1.5)
    go(1, 'theme to video, once more')

    plugin.finalise()
    pump(.3)
    check(not windows(), 'nothing plays after the plugin is stopped')
    live.add_service_item(item_of('Again', [video]))
    pump(1.5)


def drive():
    live = Registry().get('live_controller') if Registry().has('live_controller') else None
    if not live or not live.displays or not live.displays[0].is_initialised or not Registry().has('main_window'):
        return
    timer.stop()
    try:
        pump(2)
        session()
    except Exception:
        said['error'] = traceback.format_exc()
    (sandbox / 'said.json').write_text(json.dumps(said))
    Registry().get('main_window').close()


timer = QtCore.QTimer()
timer.timeout.connect(drive)
timer.start(200)
'''


def play(sandbox, openlp_exe, videos):
    (sandbox / 'portable' / 'Data').mkdir(parents=True)
    (sandbox / 'portable' / 'Other').mkdir()
    (sandbox / 'portable' / 'Data' / 'OpenLP.ini').write_text(
        SETTINGS.format(transitions='true' if os.environ.get('SESSION_TRANSITIONS') else 'false'))
    plugins = sandbox / 'home' / 'openlp' / 'data' / 'contrib' / 'plugins'
    shutil.copytree(PROJECT / 'interactiveeditor', plugins / 'interactiveeditor',
                    ignore=shutil.ignore_patterns('__pycache__'))
    (plugins / 'driver').mkdir()
    (plugins / 'driver' / '__init__.py').touch()
    (plugins / 'driver' / 'driverplugin.py').write_text(DRIVER, encoding='utf-8')
    env = dict(os.environ, SESSION_SANDBOX=str(sandbox), SESSION_VIDEOS=json.dumps(videos),
               SESSION_TIME_LIMIT=str(TIME_LIMIT), APPDATA=str(sandbox / 'home'), LOCALAPPDATA=str(sandbox / 'home'))
    openlp = subprocess.Popen([openlp_exe, '-p', '-P', str(sandbox / 'portable'), '-w', '-l', 'info'], env=env)
    try:
        code = openlp.wait(TIME_LIMIT)
    except subprocess.TimeoutExpired:
        subprocess.run(['taskkill', '/F', '/T', '/PID', str(openlp.pid)], capture_output=True)
        code = 'stuck'
    result = sandbox / 'said.json'
    said = json.loads(result.read_text()) if result.exists() else {'steps': [], 'error': 'It did not get to the end'}
    steps = said['steps'] + [[code == 0, 'OpenLP closes normally', code],
                             ['error' not in said, 'no errors', said.get('error', '')]]
    for ok, what, found in steps:
        print(('ok    ' if ok else 'FAIL  ') + what + ('' if ok and 'pictures' not in str(found) else f'  [{found}]'))
    print({key: value for key, value in said.items() if key not in ('steps', 'error')})
    print('{} of {} checks passed'.format(sum(step[0] for step in steps), len(steps)))
    return all(step[0] for step in steps)


def main():
    if len(sys.argv) != 4:
        sys.exit(__doc__)
    sandbox = Path(tempfile.mkdtemp(prefix='openlp-slide-videos-'))
    try:
        return 0 if play(sandbox, sys.argv[1], [str(Path(video).resolve()) for video in sys.argv[2:]]) else 1
    finally:
        if os.environ.get('SESSION_SCREENSHOTS'):
            for file in [*sandbox.glob('*.png'), *sandbox.glob('*.json'), *sandbox.rglob('*.log')]:
                shutil.copy(file, os.environ['SESSION_SCREENSHOTS'])
        shutil.rmtree(sandbox, ignore_errors=True)


if __name__ == '__main__':
    sys.exit(main())
