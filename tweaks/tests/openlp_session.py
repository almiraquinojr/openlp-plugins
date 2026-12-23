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
Plays videos in a real OpenLP, and looks at the screen for black in between.

    python tweaks/tests/openlp_session.py <video> <OpenLP.exe>

It needs Windows, an installed OpenLP, and a video of 3 to 4 seconds without anything black in it. OpenLP must not be
running. It gets its own temporary data folder and settings, so it does not touch the installed plugins. Its display is
a small window at the top left of the screen, which must stay uncovered. It takes about a minute.
"""
import ctypes
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from ctypes import wintypes
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
TIME_LIMIT = 75
# The sum of red, green and blue under which a pixel is black
BLACK = 45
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
[media]
status=1
[api]
update%20check=false
"""
# Loaded by OpenLP as if it were a plugin, so that it also works in an installed OpenLP
DRIVER = r'''
import ctypes, faulthandler, json, os, time, traceback
from pathlib import Path
from PyQt5 import QtCore, QtWidgets
from openlp.core.common.registry import Registry
from openlp.core.display.screens import ScreenList
from openlp.core.lib import ServiceItemContext
from openlp.core.lib.serviceitem import ServiceItem
from openlp.core.lib.theme import Theme

sandbox = Path(os.environ['SESSION_SANDBOX'])
video = Path(os.environ['SESSION_VIDEO'])
said = {'phases': {}}
stops = []
# Where it is, if it gets stuck
stack_file = open(sandbox / 'stack.log', 'w')
faulthandler.dump_traceback_later(int(os.environ['SESSION_TIME_LIMIT']) - 5, file=stack_file)
timer = QtCore.QTimer()
# Before the display is made
ScreenList().current.custom_geometry = QtCore.QRect(0, 0, 640, 360)


def until(condition, seconds):
    end = time.time() + seconds
    while time.time() < end and not condition():
        QtWidgets.QApplication.processEvents()
        time.sleep(.01)
    return condition()


def has_lyrics_in_front():
    """Whether the lyrics are shown, with the video somewhere below them"""
    live = Registry().get('live_controller')
    get_window = ctypes.windll.user32.GetWindow
    get_window.argtypes, get_window.restype = (ctypes.c_void_p, ctypes.c_uint), ctypes.c_void_p
    window = int(live.display.winId())
    while window and window != int(live.vlc_widget.winId()):
        window = get_window(window, 2)   # The next one below
    return live.display.isVisible() and bool(window)


def watch(name, seconds, change=None):
    """
    Count how often the video starts again in a while, and how often OpenLP is told that it ended. With a change, from
    just before that.
    """
    live = Registry().get('live_controller')
    until(lambda: live.vlc_media_player.get_time() > 500, 10)
    phase = {'from': time.time(), 'window': int(live.vlc_widget.winId()), 'loops': 0}
    before, last = len(stops), live.vlc_media_player.get_time()
    phase['time before'] = last
    if change:
        change()
    end = time.time() + seconds
    while time.time() < end:
        until(lambda: False, .05)
        now = live.vlc_media_player.get_time()
        if len(stops) == before and 'time after' not in phase and now > 0:
            phase['time after'] = now
        if 0 <= now < last - 1000:
            phase['loops'] += 1
        last = now if now >= 0 else last
    phase.update(to=time.time(), ends=len(stops) - before, playing=bool(live.vlc_media_player.is_playing()),
                 lyrics=has_lyrics_in_front())
    said['phases'][name] = phase
    (sandbox / 'said.json').write_text(json.dumps(said))


def add_theme(name, file):
    themes = Registry().get('theme_manager')
    theme = Theme()
    theme.theme_name = name
    theme.background_type = 'video'
    theme.background_source = video
    theme.background_filename = themes.theme_path / name / file
    themes.save_theme(theme)
    themes.load_themes()


def song(title, theme='moving'):
    Registry().get('theme_manager').global_theme = theme
    item = ServiceItem()
    item.name = 'songs'
    item.add_from_text('Words of ' + title, 'V1')
    item.title = title
    item.add_capability(1)
    Registry().get('live_controller').add_service_item(item)


def choose(is_on):
    """As the user does, in the settings"""
    form = Registry().get('settings_form')

    def answer():
        tab = Registry().get('tweaks_plugin').settings_tab
        for row in range(form.setting_list_widget.count()):
            if form.setting_list_widget.item(row).text() == 'Tweaks':
                form.setting_list_widget.setCurrentRow(row)
        until(lambda: False, .3)
        form.grab().save(str(sandbox / 'settings.png'))
        tab.check_boxes['theme video'].setChecked(is_on)
        form.accept()
    QtCore.QTimer.singleShot(500, answer)
    form.exec()


def scenario():
    settings = Registry().get('settings')
    settings.setValue('media/media auto start', QtCore.Qt.Checked)
    Registry().get('media_controller').vlc_live_media_stop.connect(lambda: stops.append(1))
    add_theme('moving', video.name)
    add_theme('same video', video.name)
    add_theme('other video', 'other' + video.suffix)
    settings.setValue('themes/global theme', 'moving')
    choose(False)
    song('off')
    watch('off', 9)
    watch('change, off', 3, lambda: song('second'))
    choose(True)
    song('on')
    watch('on', 9)
    watch('change', 5, lambda: song('fourth'))
    watch('same video', 3, lambda: song('fifth', 'same video'))
    watch('other video', 3, lambda: song('sixth', 'other video'))
    library = Registry().get('media_plugin').media_item
    library.choose_folder_form.exec = lambda *arguments: 0   # No folder
    library.validate_and_load([video])
    library.list_view.topLevelItem(0).setSelected(True)
    library.list_view.setCurrentItem(library.list_view.topLevelItem(0))
    library.go_live()
    # OpenLP waits for the play button with these
    Registry().get('media_controller').media_play(Registry().get('live_controller'))
    watch('media', 6)
    song('after media')
    watch('after media', 5)
    choose(False)
    song('off again', 'other video')
    watch('off again', 5)


def drive():
    if not getattr(Registry().get('application'), 'is_event_loop_active', False):
        # OpenLP's own messages while it starts
        message = QtWidgets.QApplication.activeModalWidget()
        if isinstance(message, QtWidgets.QMessageBox):
            said.setdefault('messages', []).append(message.text())
            message.accept()
        return
    timer.stop()
    try:
        until(lambda: False, 1)
        scenario()
    except Exception:
        said['error'] = traceback.format_exc()
    (sandbox / 'said.json').write_text(json.dumps(said))
    Registry().get('main_window').close()


timer.timeout.connect(drive)
timer.start(200)
'''
results = []


def check(ok, what, found=''):
    results.append(bool(ok))
    print(('ok    ' if ok else f'FAIL  {found}  ') + what, flush=True)


class ScreenWatcher(threading.Thread):
    """
    Looks at a pixel near the display's top left corner, where there is no text.
    """
    def __init__(self):
        super().__init__(daemon=True)
        self.samples = []
        self.is_done = False

    def run(self):
        user32, gdi32 = ctypes.WinDLL('user32'), ctypes.WinDLL('gdi32')
        user32.GetDC.restype = wintypes.HDC
        gdi32.GetPixel.argtypes = wintypes.HDC, ctypes.c_int, ctypes.c_int
        gdi32.GetPixel.restype = wintypes.COLORREF
        screen = user32.GetDC(None)
        while not self.is_done:
            color = gdi32.GetPixel(screen, 60, 60)
            self.samples.append((time.time(), sum(color >> shift & 255 for shift in (0, 8, 16))))
            time.sleep(.004)

    def black(self, phase):
        """
        :return: How many times it was black, the total time of that in ms, and the number of samples.
        """
        samples = [sample for sample in self.samples if phase['from'] <= sample[0] <= phase['to']]
        times, total = 0, 0
        for (start, before), (end, now) in zip(samples, samples[1:]):
            if now < BLACK:
                times += before >= BLACK
                total += end - start
        return times, round(total * 1000), len(samples)


def play(sandbox, video, openlp_exe):
    for folder in ('portable/Data', 'portable/Other'):
        (sandbox / folder).mkdir(parents=True)
    (sandbox / 'portable' / 'Data' / 'OpenLP.ini').write_text(SETTINGS)
    plugins = sandbox / 'home' / 'openlp' / 'data' / 'contrib' / 'plugins'
    shutil.copytree(REPO / 'tweaks' / 'tweaks', plugins / 'tweaks', ignore=shutil.ignore_patterns('__pycache__'))
    (plugins / 'driver').mkdir()
    (plugins / 'driver' / 'driverplugin.py').write_text(DRIVER)
    env = dict(os.environ, SESSION_SANDBOX=str(sandbox), SESSION_VIDEO=str(video), SESSION_TIME_LIMIT=str(TIME_LIMIT),
               APPDATA=str(sandbox / 'home'), LOCALAPPDATA=str(sandbox / 'home'))
    watcher = ScreenWatcher()
    watcher.start()
    openlp = subprocess.Popen([openlp_exe, '-p', '-P', str(sandbox / 'portable'), '-w', '-l', 'info'], env=env,
                              cwd=sandbox)
    try:
        code = openlp.wait(TIME_LIMIT)
    except subprocess.TimeoutExpired:
        subprocess.run(['taskkill', '/F', '/T', '/PID', str(openlp.pid)], capture_output=True)
        raise SystemExit('Out of time: OpenLP is stuck here\n' + (sandbox / 'stack.log').read_text()) from None
    watcher.is_done = True
    watcher.join()
    check(code == 0, 'OpenLP closes normally', code)
    said = json.loads((sandbox / 'said.json').read_text())
    check('error' not in said, 'no errors', said.get('error'))
    phases = said['phases']
    for name, phase in phases.items():
        phase['black'], phase['black ms'], phase['samples'] = watcher.black(phase)
        print('      {0:12} started again {loops}x, ended {ends}x, black {black}x ({black ms} ms, {samples} samples), '
              'playing at the end: {playing}'.format(name, **phase))
    check(phases['off']['ends'] > 0 and phases['off']['black'] > 0, 'without the tweak, the screen goes black')
    for name in ('on', 'after media'):
        phase = phases[name]
        check(phase['loops'] > 0 and phase['playing'], f'{name}: the video loops')
        check(phase['ends'] == 0 and phase['black'] == 0, f'{name}: without black')
    check(phases['change, off']['black'] > 0, 'without the tweak, it also goes black with the next song')
    for name in ('change', 'same video'):
        phase = phases[name]
        check(phase['black'] == 0 and phase['playing'], f'{name}: without black')
        check(phase['time before'] <= phase['time after'] < phase['time before'] + 1500 or phase['loops'],
              f'{name}: the video goes on where it was', phase)
    songs = [name for name in phases if name != 'media']
    check(all(phases[name]['lyrics'] for name in songs), 'the lyrics are in front of the video',
          [name for name in songs if not phases[name]['lyrics']])
    check(phases['other video']['playing'], 'another video is loaded')
    check(phases['media']['loops'] == 0 and phases['media']['ends'] == 1 and not phases['media']['playing'],
          'a video of the Media plugin plays once')
    check(phases['off again']['ends'] > 0, 'turning the tweak off gives back what OpenLP does')


def main():
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    ctypes.windll.user32.SetProcessDPIAware()
    sandbox = Path(tempfile.mkdtemp(prefix='openlp-tweaks-'))
    try:
        play(sandbox, Path(sys.argv[1]).resolve(), sys.argv[2])
    finally:
        if os.environ.get('SESSION_SCREENSHOTS'):
            for file in [*sandbox.glob('*.png'), *sandbox.glob('*.json'), *sandbox.rglob('*.log')]:
                shutil.copy(file, os.environ['SESSION_SCREENSHOTS'])
        shutil.rmtree(sandbox, ignore_errors=True)
    print(f'{sum(results)} of {len(results)} checks passed')
    return 0 if all(results) else 1


if __name__ == '__main__':
    sys.exit(main())
