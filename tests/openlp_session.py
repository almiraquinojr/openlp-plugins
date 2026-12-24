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
Starts a real OpenLP 3.1.x from source with all three plugins installed, and imports a song from SongSelect's menu item.

    python tests/openlp_session.py

It uses the OpenLP checkout of the tests, with its own temporary data folder and settings, so it does not touch an
installed OpenLP's. OpenLP must not be running. It takes about 15 seconds. A screenshot of the SongSelect window is
kept when SESSION_SCREENSHOTS names a folder.
"""
import faulthandler
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import traceback
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
PLUGINS = {'interactive-editor': 'interactiveeditor', 'songsync': 'songsync', 'songselect': 'songselect'}
TIME_LIMIT = 50
SANDBOX = os.environ.get('SESSION_SANDBOX')
SETTINGS = """[core]
application%20version=3.1.7
has%20run%20wizard=true
show%20splash=false
update%20check=false
[songs]
status=1
[api]
update%20check=false
"""
results = []


def start():
    """Run this file again in OpenLP's process, in a sandbox."""
    openlp_src = Path(os.environ.get('OPENLP_SRC', REPO / '.openlp')).resolve()
    sandbox = Path(tempfile.mkdtemp(prefix='openlp-session-'))
    try:
        for folder in ('portable/Data', 'portable/Other', 'downloads'):
            (sandbox / folder).mkdir(parents=True)
        (sandbox / 'portable' / 'Data' / 'OpenLP.ini').write_text(SETTINGS)
        for project, package in PLUGINS.items():
            shutil.copytree(REPO / project / package,
                            sandbox / 'home' / 'openlp' / 'data' / 'contrib' / 'plugins' / package,
                            ignore=shutil.ignore_patterns('__pycache__'))
        env = dict(os.environ, SESSION_SANDBOX=str(sandbox), APPDATA=str(sandbox / 'home'),
                   LOCALAPPDATA=str(sandbox / 'home'), PYTHONPATH=str(openlp_src), PYTHONUNBUFFERED='1')
        code = subprocess.run([sys.executable, '-W', 'ignore', __file__], env=env, timeout=TIME_LIMIT + 10).returncode
        if os.environ.get('SESSION_SCREENSHOTS'):
            for picture in sandbox.glob('*.png'):
                shutil.copy(picture, os.environ['SESSION_SCREENSHOTS'])
        return code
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
    from PyQt5 import QtCore, QtWidgets
    from openlp.core.common.registry import Registry
    from openlp.core.lib.plugin import PluginStatus
    from openlp.plugins.songs.lib.db import Song
    until(lambda: False, 1)
    for key in ('interactive_editor_plugin', 'song_sync_plugin', 'song_select_plugin'):
        plugin = Registry().get(key)
        check(plugin is not None and plugin.status == PluginStatus.Active, key + ' is active')
    songs, plugin = Registry().get('songs_plugin'), Registry().get('song_select_plugin')
    main_window = Registry().get('main_window')

    def shown():
        return [action.objectName() for action in main_window.file_import_menu.actions()
                if action.isVisible() and 'SongSelect' in action.text().replace('&', '')]
    check(shown() == ['songSelectBrowserAction'], "the plugin's menu item is the only SongSelect one")
    downloads = Path(SANDBOX) / 'downloads'
    Registry().get('settings').setValue('songselect/download folder', str(downloads))

    def in_dialog():
        dialog = QtWidgets.QApplication.activeModalWidget()
        try:
            shutil.copy(REPO / 'songselect' / 'tests' / 'resources' / 'TestSong2023.txt', downloads / 'Test Song.txt')
            os.utime(downloads / 'Test Song.txt')
            check(until(lambda: dialog.song_list.topLevelItemCount() == 1), 'a downloaded song appears')
            dialog.grab().save(SANDBOX + '/songselect.png')
            dialog.import_button.click()
            check(dialog.song_list.topLevelItem(0).text(2) == 'Already in OpenLP', 'it is imported')
        except Exception:
            traceback.print_exc()
            results.append(False)
        dialog.reject()
    QtCore.QTimer.singleShot(500, in_dialog)
    plugin.songselect_action.trigger()
    saved = songs.manager.get_all_objects(Song)
    check([(song.title, song.ccli_number) for song in saved] == [('Test Song', '123456')],
          'the song is in the database')
    list_view = songs.media_item.list_view
    check([list_view.item(row).text() for row in range(list_view.count())] == ['Test Song (Author One and Author Two)'],
          'and in the song list')
    songs.manager.save_object(Song(title='No Number', lyrics=saved[0].lyrics, search_title='no number@',
                                   search_lyrics='words'))

    def in_numbers_dialog():
        dialog = QtWidgets.QApplication.activeModalWidget()
        try:
            read_link = sys.modules[type(dialog).__module__].read_link
            check([dialog.song_list.topLevelItem(row).text(0) for row in range(dialog.song_list.topLevelItemCount())] ==
                  ['No Number'], 'only the song without a CCLI number is listed')
            dialog.grab().save(SANDBOX + '/cclinumbers.png')
            # Not through the clipboard, which is the user's
            dialog.use_details(read_link('https://songselect.ccli.com/songs/654321/no-number'))
        except Exception:
            traceback.print_exc()
            results.append(False)
        dialog.reject()
    check(plugin.numbers_action in songs.song_tools_menu.actions(), 'Tools > Songs has the item for missing numbers')
    QtCore.QTimer.singleShot(500, in_numbers_dialog)
    plugin.numbers_action.trigger()
    check(songs.manager.get_object_filtered(Song, Song.title == 'No Number').ccli_number == '654321',
          'the number is in the database')
    plugin.toggle_status(PluginStatus.Inactive)
    check(shown() == ['import_songselect_item'], "with the plugin inactive OpenLP's own menu item is back")


def main():
    timer = threading.Timer(TIME_LIMIT, out_of_time)
    timer.daemon = True
    timer.start()
    from PyQt5 import QtCore, QtWidgets
    from openlp.core import app

    def message_box(_parent, title, text, *args, **kwargs):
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
    else:
        sys.exit(start())
