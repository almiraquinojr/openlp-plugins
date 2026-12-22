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
Starts a real OpenLP 3.1.x from source with this plugin, and shows a presentation with the real WPS Office.

    .venv\\Scripts\\python wps-office\\tests\\openlp_session.py "C:\\path\\to\\a presentation.pptx"

It needs Windows with WPS Office, and a presentation of at least three slides that are not hidden. OpenLP runs in a
temporary folder, with its own settings and data. OpenLP and WPS must not be running. The show is on the screen for a
few seconds. It takes about 40 seconds.
"""
import base64
import faulthandler
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
TIME_LIMIT = 60
SANDBOX = os.environ.get('SESSION_SANDBOX')
SETTINGS = """[core]
application%20version=3.1.7
has%20run%20wizard=true
show%20splash=false
update%20check=false
[presentations]
status=1
[api]
update%20check=false
"""
results = []
messages = []


def start(deck):
    """Run this file again in OpenLP's process, in a sandbox."""
    openlp_src = Path(os.environ.get('OPENLP_SRC', REPO / '.openlp')).resolve()
    sandbox = Path(tempfile.mkdtemp(prefix='openlp-session-'))
    try:
        for folder in ('portable/Data', 'portable/Other'):
            (sandbox / folder).mkdir(parents=True)
        (sandbox / 'portable' / 'Data' / 'OpenLP.ini').write_text(SETTINGS)
        shutil.copy(deck, sandbox / 'first deck.pptx')
        shutil.copy(deck, sandbox / 'second deck.pptx')
        with zipfile.ZipFile(sandbox / 'second deck.pptx', 'a') as second:
            second.comment = b'second'   # Another hash: OpenLP knows files by theirs
        shutil.copytree(REPO / 'wps-office' / 'wpsoffice',
                        sandbox / 'home' / 'openlp' / 'data' / 'contrib' / 'plugins' / 'wpsoffice',
                        ignore=shutil.ignore_patterns('__pycache__'))
        # WPS keeps the real APPDATA: Windows starts it, not OpenLP
        env = dict(os.environ, SESSION_SANDBOX=str(sandbox), APPDATA=str(sandbox / 'home'),
                   LOCALAPPDATA=str(sandbox / 'home'), PYTHONPATH=str(openlp_src), PYTHONUNBUFFERED='1')
        return subprocess.run([sys.executable, '-W', 'ignore', __file__], env=env, timeout=TIME_LIMIT + 10).returncode
    finally:
        shutil.rmtree(sandbox, ignore_errors=True)


def out_of_time():
    print('Out of time: OpenLP is stuck here')
    faulthandler.dump_traceback()
    os._exit(9)


def check(ok, what):
    results.append(bool(ok))
    print(('ok    ' if ok else 'FAIL  ') + what, flush=True)


def until(condition, seconds=8):
    from PyQt5 import QtWidgets
    end = time.time() + seconds
    while time.time() < end and not condition():
        QtWidgets.QApplication.processEvents()
        time.sleep(.02)
    return condition()


def scenario():
    try:
        run()
    except Exception:
        traceback.print_exc()
        results.append(False)
    print('{ok} of {count} checks passed'.format(ok=sum(results), count=len(results)), flush=True)
    os._exit(0 if results and all(results) else 1)


def run():
    import win32con
    import win32gui
    from PyQt5 import QtGui
    from openlp.core.common.registry import Registry
    from openlp.core.ui import HideMode
    until(lambda: False, 1)
    presentations = Registry().get('presentation_plugin')
    controller = presentations.controllers['Powerpoint']
    check(controller.display_name == 'WPS Office' and controller.enabled(), 'WPS Office is used for presentations')
    media_item, live = presentations.media_item, Registry().get('live_controller')
    handler = media_item.message_listener.live_handler
    decks = [Path(SANDBOX) / 'first deck.pptx', Path(SANDBOX) / 'second deck.pptx']
    media_item.choose_folder_form.exec = lambda *args: 0   # No folder
    media_item.validate_and_load(decks)
    items = [media_item.list_view.topLevelItem(row) for row in range(media_item.list_view.topLevelItemCount())]
    check(len(items) == 2, 'both files are in the library')
    check(all((controller.add_document(deck).get_thumbnail_path(1, True)) for deck in decks), 'slides have pictures')
    controller.docs.clear()

    screen = live.screens.current.display_geometry

    def select(row):
        media_item.list_view.clearSelection()
        items[row].setSelected(True)

    def slide():
        return handler.doc.get_slide_number() if handler.doc and handler.doc.is_active() else None

    def on_top():
        middle = screen.center()
        window = win32gui.WindowFromPoint((middle.x(), middle.y()))
        window = win32gui.GetAncestor(window, win32con.GA_ROOT)
        # OpenLP's own display is above it with two screens, and transparent then
        return window in [handler.doc.presentation_hwnd] + [int(display.winId()) for display in live.displays
                                                            if display.hide_mode == HideMode.Screen]

    def open_files():
        return sorted(Path(deck.FullName).name for deck in controller.process.Presentations)

    select(0)
    media_item.on_preview_click()
    until(lambda: False, .5)
    media_item.on_live_click()
    check(until(lambda: slide() == 1), 'the show starts at the first slide')
    window = handler.doc.presentation.SlideShowWindow
    check(abs(window.Width / window.Height - screen.width() / screen.height()) < .01, 'the show fills the screen')
    check(until(on_top), 'and is above other windows')
    until(lambda: False, 2)
    started, live.screen_capture = time.time(), None
    live.on_slide_selected_index([2])
    check(until(lambda: slide() == 3), 'selecting a slide shows it')
    check(until(lambda: live.screen_capture) and time.time() - started < .5, 'and the Live panel follows quickly')
    live.on_slide_selected_previous()
    check(until(lambda: slide() == 2), 'previous goes back')
    until(lambda: False, 2)
    live.screen_capture = None
    handler.doc.presentation.SlideShowWindow.View.GotoSlide(1)   # As with a clicker
    check(until(lambda: live.screen_capture and live.preview_widget.current_slide_number() == 0, 1),
          'OpenLP follows a change in the show itself')
    live.on_slide_selected_index([1])
    live.set_hide_mode(HideMode.Blank)
    check(until(handler.doc.is_blank), 'blanking')
    live.set_hide_mode(None)
    check(until(lambda: not handler.doc.is_blank() and slide() == 2), 'unblanking')
    live.set_hide_mode(HideMode.Screen)
    check(until(lambda: not handler.doc.is_active()) and handler.doc.is_loaded(), 'showing the desktop')
    live.set_hide_mode(None)
    check(until(lambda: slide() == 2), 'and back to the same slide')
    check(until(on_top), 'above other windows again')
    until(lambda: False, 2)   # The panel's last picture of this slide
    messages.clear()
    before = live.screen_capture
    handler.doc.presentation.SlideShowWindow.View.Exit()   # As the user can in the show itself
    until(lambda: False, 2)
    check(not messages and live.screen_capture == before, 'ending the show in WPS leaves the picture in the Live panel')
    live.update_preview()
    until(lambda: live.screen_capture)
    pictured = QtGui.QImage.fromData(base64.b64decode(live.screen_capture)).size()
    check(pictured == QtGui.QImage(str(handler.doc.get_thumbnail_path(2))).size(), 'also when it is updated')
    live.on_slide_selected_index([1])
    check(until(lambda: slide() == 2), 'selecting a slide starts the show again')
    select(1)
    media_item.on_preview_click()
    until(lambda: False, .5)
    check(slide() == 2 and len(open_files()) == 2, 'previewing the other file leaves the live show')
    media_item.on_live_click()
    check(until(lambda: slide() == 1 and handler.doc.file_path == decks[1]), 'the other file goes live')
    check(until(lambda: open_files() == ['second deck.pptx']), 'the first file is closed')

    service_manager = Registry().get('service_manager')
    service_list = service_manager.service_manager_list

    def service_item(row, action):
        service_list.setCurrentItem(service_list.topLevelItem(row))
        action()
        until(lambda: False, .5)

    for row in (0, 1):
        select(row)
        media_item.on_add_click()
    service_item(0, service_manager.make_preview)
    service_item(0, service_manager.make_live)
    check(until(lambda: slide() == 1 and handler.doc.file_path == decks[0]), 'an item of the service goes live')
    live.on_slide_selected_index([1])
    service_item(1, service_manager.make_preview)
    check(slide() == 2, 'previewing the next item leaves the live show')
    service_item(0, service_manager.make_live)
    check(until(lambda: slide() is not None), 'the same item can go live again')
    service_item(1, service_manager.make_live)
    check(until(lambda: slide() == 1 and open_files() == ['second deck.pptx']), 'the next item goes live')
    wps = controller.process
    presentations.finalise()
    check(controller.process is None and wps.Presentations.Count == 0, 'closing OpenLP closes the files')


def main():
    timer = threading.Timer(TIME_LIMIT, out_of_time)
    timer.daemon = True
    timer.start()
    from PyQt5 import QtCore, QtWidgets
    from openlp.core import app

    def message_box(_parent, title, text, *args, **kwargs):
        messages.append(text)
        print('      message: {title}: {text}'.format(title=title, text=text.splitlines()[0]), flush=True)
        return QtWidgets.QMessageBox.Ok
    for name in ('critical', 'information', 'warning', 'question'):
        setattr(QtWidgets.QMessageBox, name, staticmethod(message_box))

    def exec_with_scenario(openlp_app):
        openlp_app.is_event_loop_active = True
        QtCore.QTimer.singleShot(0, scenario)
        return QtWidgets.QApplication.exec()
    app.OpenLP.exec = exec_with_scenario
    sys.argv = ['openlp', '-p', '-P', SANDBOX + '/portable', '-w', '-l', 'warning']
    app.main()


if __name__ == '__main__':
    if SANDBOX:
        main()
    elif len(sys.argv) != 2:
        sys.exit(__doc__)
    else:
        sys.exit(start(sys.argv[1]))
