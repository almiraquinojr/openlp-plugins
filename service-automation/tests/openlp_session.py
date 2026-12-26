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
Plays a service that goes on by itself in a real OpenLP.

    python service-automation/tests/openlp_session.py <video> <OpenLP.exe>

It needs Windows, an installed OpenLP, and a video of 3 to 4 seconds. OpenLP must not be running. It gets its own
temporary data folder and settings, so it does not touch the installed plugins. Its display is a small window at the
top left of the screen, which must stay uncovered. It takes about a minute. With SESSION_SCREENSHOTS set to a folder,
the pictures and the log are kept there.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
TIME_LIMIT = 90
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
from datetime import datetime
from pathlib import Path
from PyQt5 import QtCore, QtWidgets
from openlp.core.common.registry import Registry
from openlp.core.display.screens import ScreenList
from openlp.core.lib import ItemCapabilities
from openlp.core.lib.serviceitem import ServiceItem
from openlp.core.lib.theme import Theme

sandbox = Path(os.environ['SESSION_SANDBOX'])
video = Path(os.environ['SESSION_VIDEO'])
said = {'steps': []}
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
    return bool(condition())


def check(ok, what, found=''):
    said['steps'].append([bool(ok), what, str(found)])


def pixel():
    """The colour on the screen, in the display, where there is no text"""
    user32, gdi32 = ctypes.WinDLL('user32'), ctypes.WinDLL('gdi32')
    user32.GetDC.restype = ctypes.c_void_p
    gdi32.GetPixel.argtypes = ctypes.c_void_p, ctypes.c_int, ctypes.c_int
    color = gdi32.GetPixel(user32.GetDC(None), 30, 300)
    return [color >> shift & 255 for shift in (0, 8, 16)]


def is_theme():
    red, green, blue = pixel()
    return red > 150 and green < 80 and blue < 80


def is_blue():
    red, green, blue = pixel()
    return blue > 150 and red < 80 and green < 80


def add_video():
    library = Registry().get('media_plugin').media_item
    if not library.list_view.topLevelItemCount():
        library.choose_folder_form.exec = lambda *arguments: 0   # No folder
        library.validate_and_load([video])
    library.list_view.setCurrentItem(library.list_view.topLevelItem(0))
    library.list_view.topLevelItem(0).setSelected(True)
    library.add_to_service()


def add_slides(title, count):
    item = ServiceItem()
    item.name = 'custom'
    item.title = title
    for number in range(count):
        item.add_from_text(f'{title} {number + 1}', str(number + 1))
    item.add_icon()
    item.add_capability(ItemCapabilities.CanLoop)
    Registry().get('service_manager').add_service_item(item)
    return item


def choose(position, action, target=None, seconds=0, picture=None):
    """As the user does, with the menu and the window"""
    manager = Registry().get('service_manager')
    manager.repaint_service_list(position, -1)

    def answer():
        dialog = QtWidgets.QApplication.activeModalWidget()
        dialog.buttons[action].setChecked(True)
        if target:
            dialog.item_combo_box.setCurrentIndex(dialog.item_combo_box.findText(target, QtCore.Qt.MatchContains))
        dialog.seconds_spin_box.setValue(seconds)
        if picture:
            # With a start too, only for the picture
            dialog.check_box.setChecked(True)
            dialog.time_edit.setTime(QtCore.QTime(10, 0))
            until(lambda: False, .3)
            dialog.grab().save(str(sandbox / picture))
            dialog.check_box.setChecked(False)
        dialog.accept()
    QtCore.QTimer.singleShot(300, answer)
    Registry().get('service_automation_plugin').service_list.action.trigger()


def choose_start(position, hour, minute):
    manager = Registry().get('service_manager')
    manager.repaint_service_list(position, -1)

    def answer():
        dialog = QtWidgets.QApplication.activeModalWidget()
        dialog.check_box.setChecked(True)
        dialog.time_edit.setTime(QtCore.QTime(hour, minute))
        dialog.accept()
    QtCore.QTimer.singleShot(300, answer)
    Registry().get('service_automation_plugin').service_list.action.trigger()


def choose_countdown(action, seconds, theme=None):
    def answer():
        dialog = QtWidgets.QApplication.activeModalWidget()
        until(lambda: False, .3)
        if not (sandbox / 'countdown.png').exists():
            dialog.grab().save(str(sandbox / 'countdown.png'))
        dialog.for_button.setChecked(True)
        dialog.minutes_spin_box.setValue(0)
        dialog.seconds_spin_box.setValue(seconds)
        dialog.theme_combo_box.setCurrentIndex(max(dialog.theme_combo_box.findText(theme or ''), 0))
        dialog.accept()
    QtCore.QTimer.singleShot(300, answer)
    action.trigger()


def live_title():
    item = Registry().get('live_controller').service_item
    return item and item.title


def scenario():
    manager, live = Registry().get('service_manager'), Registry().get('live_controller')
    media = Registry().get('media_controller')
    themes = Registry().get('theme_manager')
    theme = Theme()
    theme.theme_name = 'red'
    theme.background_type = 'solid'
    theme.background_color = '#c80000'
    themes.save_theme(theme)
    themes.load_themes()
    theme.theme_name, theme.background_color = 'blue', '#0000c8'
    themes.save_theme(theme)
    themes.load_themes()
    themes.global_theme = 'red'
    Registry().get('settings').setValue('themes/global theme', 'red')
    add_video()
    add_slides('Welcome', 1)
    slides = add_slides('News', 3)
    slides.auto_play_slides_once, slides.timed_slide_interval = True, 1
    add_video()
    choose(0, 'item', 'Welcome', 0, 'dialog.png')
    choose(1, 'next', None, 3)
    choose(2, 'next', None, 1)
    choose(3, 'again')
    choose_start(1, 9, 55)
    # What the user sees when right-clicking
    menu = manager.menu
    QtCore.QTimer.singleShot(500, lambda: (menu.grab().save(str(sandbox / 'menu.png')), menu.close()))
    tree = manager.service_manager_list
    manager.context_menu(tree.visualItemRect(tree.topLevelItem(0)).center())
    manager.grab().save(str(sandbox / 'service.png'))
    said['before'] = [tree.topLevelItem(row).text(0) for row in range(tree.topLevelItemCount())]
    # Through a service file
    manager.set_file_name(sandbox / 'test.osz')
    check(manager.save_file(), 'the service is saved')
    manager.load_file(sandbox / 'test.osz')
    tree = manager.service_manager_list
    said['after'] = [tree.topLevelItem(row).text(0) for row in range(tree.topLevelItemCount())]
    check(said['before'] == said['after'] and all('\u2192' in text for text in said['after']),
          'the service file keeps the choices', said)
    title = manager.service_items[0]['service_item'].title
    manager.set_item(0)
    until(lambda: False, 1)
    if not live.media_info.is_playing:
        media.media_play(live)
    check(until(lambda: live.vlc_media_player.get_time() > 500, 5), 'the video plays')
    started = time.time()
    check(until(lambda: live_title() == 'Welcome', 8), 'the welcome text follows the video', live_title())
    said['video took'] = time.time() - started
    check(until(is_theme, 1.5) and live.current_hide_mode is None, 'it is on the screen at once',
          [pixel(), live.current_hide_mode])
    check(until(lambda: live_title() == 'News', 6), 'the news follows after its time', live_title())
    until(lambda: False, .5)
    check(is_theme(), 'the news is on the screen', pixel())
    row = live.preview_widget.current_slide_number
    check(until(lambda: row() == 2, 5), 'its slides play', row())
    check(until(lambda: live_title() == title, 4), 'the last video follows them', live_title())
    check(until(lambda: live.media_info.is_playing and live.vlc_media_player.get_time() > 500, 5), 'it plays')
    check(until(lambda: not is_theme(), 2), 'it is on the screen', pixel())
    until(lambda: live.vlc_media_player.get_time() > 1500, 5)
    check(until(lambda: 0 < live.vlc_media_player.get_time() < 1000, 6), 'it plays again')
    # The clock ends what goes on forever. For the plugin, it is 5 seconds before the time.
    scheduler = Registry().get('service_automation_plugin').scheduler
    began, base = datetime.now(), datetime.now().replace(hour=9, minute=54, second=55)
    scheduler.now = lambda: base + (datetime.now() - began)
    scheduler.last = base
    check(until(lambda: scheduler.notice.isVisible(), 2), 'the user is told that an item starts')
    manager.grab().save(str(sandbox / 'notice.png'))
    check(until(lambda: live_title() == 'Welcome', 7), 'it starts at its time', live_title())
    check(abs((scheduler.now() - base).total_seconds() - 5) < 1.5, 'not too early or late', scheduler.now())
    check(until(is_theme, 1.5) and not scheduler.notice.isVisible(), 'it is on the screen at once', pixel())
    # A countdown, which goes on to the welcome text
    service_list = Registry().get('service_automation_plugin').service_list
    choose_countdown(service_list.add_action, 60)
    choose(4, 'item', 'Welcome')
    manager.grab().save(str(sandbox / 'service.png'))
    manager.set_item(4)
    until(lambda: False, 1.2)
    # Changed while it runs
    choose_countdown(service_list.edit_action, 5)
    live_since, times, colors = time.time(), [], set()
    script = "document.querySelector('.slides').firstElementChild.innerText"
    while live_title() != 'Welcome' and time.time() < live_since + 8:
        live.display.webview.page().runJavaScript(
            script, lambda text: times.append((time.time(), text)) if text and (
                not times or times[-1][1] != text) else None)
        if .5 < time.time() - live_since < 4.5:
            colors.add(tuple(pixel()))
            if not (sandbox / 'live.png').exists():
                live.display.grab().save(str(sandbox / 'live.png'))
                said['stage'] = live.service_item.to_dict()['slides'][0]['text']
        until(lambda: False, .03)
    took = time.time() - live_since
    said['times'] = times
    shown = [text.split()[-1] for moment, text in times if 'We start in' in text]
    shown = shown[shown.index('00:05'):] if '00:05' in shown else shown
    check(shown[:5] == ['00:05', '00:04', '00:03', '00:02', '00:01'], 'the countdown counts', times)
    check(4.5 < took < 6.5, 'the welcome text follows at zero', took)
    # The change of the slides at its start is a transition of OpenLP
    check(len(colors) == 1, 'without flicker', colors)
    check(said.get('stage', '').endswith(('00:05', '00:04')), 'the stage view gets the time', said.get('stage'))
    # Back to the video
    manager.set_item(3)
    media.media_play(live)
    until(lambda: live.vlc_media_player.get_time() > 500, 5)
    # A countdown that starts while the screen is blanked, with a video as the theme's background
    theme = Theme()
    theme.theme_name = 'moving'
    theme.background_type = 'video'
    theme.background_source = video
    theme.background_filename = themes.theme_path / 'moving' / video.name
    themes.save_theme(theme)
    themes.load_themes()
    manager.repaint_service_list(4, -1)
    # Of its own, also with the theme level "Global"
    choose_countdown(service_list.edit_action, 59, 'blue')
    manager.set_item(4)
    check(until(is_blue, 2), 'a countdown has a theme of its own', pixel())
    choose_countdown(service_list.edit_action, 59, 'red')
    check(until(is_theme, 2), 'which can be changed while it is live', pixel())
    choose_countdown(service_list.edit_action, 59)
    themes.global_theme = 'moving'
    Registry().get('settings').setValue('media/media auto start', QtCore.Qt.Checked)
    # Started by hand
    for hide_mode in (1, 2, 3):
        manager.set_item(1)
        live.set_hide_mode(hide_mode)
        until(lambda: False, .4)
        manager.set_item(4)
        check(until(lambda: live.vlc_widget.isVisible() and live.display.isVisible(), 1.5) and
              live.current_hide_mode is None and live.display.hide_mode is None,
              f'a countdown shows the screen, which was hidden in way {hide_mode}',
              [live.current_hide_mode, live.display.hide_mode, live.vlc_widget.isVisible()])
    # Not the countdown, as an item that is live already does not start over
    manager.set_item(1)
    until(lambda: False, .3)
    live.set_hide_mode(1)
    began, base = datetime.now(), datetime.now().replace(hour=9, minute=54, second=59)
    scheduler.last = base
    ending = __import__(type(scheduler).__module__.replace('schedule', 'ending'), fromlist=['x'])
    ending.set_start(manager.service_items[1]['service_item'], None)
    ending.set_start(manager.service_items[4]['service_item'], '09:55')
    check(until(lambda: 'Countdown' in live_title(), 4), 'a countdown starts at its time', live_title())
    check(until(lambda: live.vlc_widget.isVisible(), 1), "with the theme's video, though the screen was blanked")
    check(until(lambda: live.vlc_media_player.get_time() > 300, 3), 'it plays',
          [live.vlc_media_player.get_time(), live.media_info.is_playing, live.media_info.is_theme_background])
    Registry().get('settings').setValue('media/media auto start', QtCore.Qt.Unchecked)
    # Stopped by hand, it does not go on
    manager.set_item(3)
    media.media_play(live)
    until(lambda: live.vlc_media_player.get_time() > 500, 5)
    media.on_media_stop()
    until(lambda: False, 2)
    check(not live.media_info.is_playing, 'it stays stopped')
    manager.set_modified(False)


def drive():
    if not getattr(Registry().get('application'), 'is_event_loop_active', False):
        # OpenLP's own messages while it starts
        message = QtWidgets.QApplication.activeModalWidget()
        if isinstance(message, QtWidgets.QMessageBox):
            message.accept()
        return
    timer.stop()
    try:
        until(lambda: False, 1)
        scenario()
    except Exception:
        said['error'] = traceback.format_exc()
    (sandbox / 'said.json').write_text(json.dumps(said))
    Registry().get('service_manager').set_modified(False)
    Registry().get('main_window').close()


timer.timeout.connect(drive)
timer.start(200)
'''


def play(sandbox, video, openlp_exe):
    """
    :return: Whether everything went well.
    """
    for folder in ('portable/Data', 'portable/Other'):
        (sandbox / folder).mkdir(parents=True)
    (sandbox / 'portable' / 'Data' / 'OpenLP.ini').write_text(SETTINGS)
    plugins = sandbox / 'home' / 'openlp' / 'data' / 'contrib' / 'plugins'
    shutil.copytree(REPO / 'service-automation' / 'serviceautomation', plugins / 'serviceautomation',
                    ignore=shutil.ignore_patterns('__pycache__'))
    (plugins / 'driver').mkdir()
    (plugins / 'driver' / 'driverplugin.py').write_text(DRIVER)
    env = dict(os.environ, SESSION_SANDBOX=str(sandbox), SESSION_VIDEO=str(video), SESSION_TIME_LIMIT=str(TIME_LIMIT),
               APPDATA=str(sandbox / 'home'), LOCALAPPDATA=str(sandbox / 'home'))
    openlp = subprocess.Popen([openlp_exe, '-p', '-P', str(sandbox / 'portable'), '-w', '-l', 'info'], env=env,
                              cwd=sandbox)
    try:
        code = openlp.wait(TIME_LIMIT)
    except subprocess.TimeoutExpired:
        subprocess.run(['taskkill', '/F', '/T', '/PID', str(openlp.pid)], capture_output=True)
        raise SystemExit('Out of time: OpenLP is stuck here\n' + (sandbox / 'stack.log').read_text()) from None
    said = json.loads((sandbox / 'said.json').read_text())
    steps = said['steps'] + [[code == 0, 'OpenLP closes normally', code],
                             ['error' not in said, 'no errors', said.get('error')]]
    for ok, what, found in steps:
        print(f'ok    {what}' if ok else f'FAIL  {what}: {found}')
    print(f'{sum(step[0] for step in steps)} of {len(steps)} checks passed')
    return all(step[0] for step in steps)


def main():
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    sandbox = Path(tempfile.mkdtemp(prefix='openlp-service-automation-'))
    try:
        return 0 if play(sandbox, Path(sys.argv[1]).resolve(), sys.argv[2]) else 1
    finally:
        if os.environ.get('SESSION_SCREENSHOTS'):
            for file in [*sandbox.glob('*.png'), *sandbox.glob('*.json'), *sandbox.rglob('*.log')]:
                shutil.copy(file, os.environ['SESSION_SCREENSHOTS'])
        shutil.rmtree(sandbox, ignore_errors=True)


if __name__ == '__main__':
    sys.exit(main())
