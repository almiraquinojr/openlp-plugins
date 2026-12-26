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
Edits a song and custom slides that are in the service of a real OpenLP 3.1.x, started from source with the plugin.

    python tests/service_session.py

It uses the OpenLP checkout of the tests, with its own temporary data folder and settings, so it does not touch an
installed OpenLP's, which can be running. It takes about 20 seconds. No windows show up
with QT_QPA_PLATFORM=offscreen.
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

PROJECT = Path(__file__).resolve().parents[1]
REPO = PROJECT.parent
TIME_LIMIT = 50
SANDBOX = os.environ.get('SESSION_SANDBOX')
SETTINGS = """[core]
application%20version=3.1.7
has%20run%20wizard=true
show%20splash=false
update%20check=false
[songs]
status=1
[custom]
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
        (sandbox / 'portable' / 'Data').mkdir(parents=True)
        (sandbox / 'portable' / 'Other').mkdir()
        (sandbox / 'portable' / 'Data' / 'OpenLP.ini').write_text(SETTINGS)
        shutil.copytree(PROJECT / 'tweaks', sandbox / 'home' / 'openlp' / 'data' / 'contrib' / 'plugins' / 'tweaks',
                        ignore=shutil.ignore_patterns('__pycache__'))
        env = dict(os.environ, SESSION_SANDBOX=str(sandbox), APPDATA=str(sandbox / 'home'),
                   LOCALAPPDATA=str(sandbox / 'home'), PYTHONPATH=str(openlp_src), PYTHONUNBUFFERED='1')
        return subprocess.run([sys.executable, '-W', 'ignore', __file__], env=env, timeout=TIME_LIMIT + 10).returncode
    finally:
        shutil.rmtree(sandbox, ignore_errors=True)


def out_of_time():
    print('Out of time: OpenLP is stuck here')
    faulthandler.dump_traceback()
    os._exit(9)


def check(ok, what, found=''):
    results.append(bool(ok))
    print(('ok    ' if ok else f'FAIL  {found} ') + what, flush=True)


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
    print(f'{sum(results)} of {len(results)} checks passed', flush=True)
    os._exit(0 if results and all(results) else 1)


def save_theme(name):
    from openlp.core.common.registry import Registry
    from openlp.core.lib.theme import Theme
    theme = Theme()
    theme.theme_name = name
    Registry().get('theme_manager').save_theme(theme)


def run():
    from PyQt5 import QtCore
    from openlp.core.common.registry import Registry
    from openlp.core.ui import HideMode
    from openlp.plugins.custom.lib.customxmlhandler import CustomXML
    from openlp.plugins.custom.lib.db import CustomSlide
    from openlp.plugins.songs.lib import clean_song
    from openlp.plugins.songs.lib.db import Author, Song
    from openlp.plugins.songs.lib.openlyricsxml import SongXML
    until(lambda: False, 1)
    get = Registry().get
    manager, live, preview, settings = (get(name) for name in ('service_manager', 'live_controller',
                                                               'preview_controller', 'settings'))
    songs, custom = get('songs'), get('custom')
    for name in ('One', 'Two'):
        save_theme(name)
    get('theme_manager').load_themes()
    settings.setValue('themes/theme level', 3)

    xml = SongXML()
    for number in ('1', '2', '3'):
        xml.add_verse_to_lyrics('v', number, f'Verse {number}')
    song = Song(title='Session song', lyrics=str(xml.extract_xml(), 'utf8'), theme_name='One', verse_order='',
                copyright='', comments='', ccli_number='', search_title='', search_lyrics='')
    author = Author(display_name='Someone', first_name='', last_name='')
    songs.plugin.manager.save_object(author)
    song.add_author(author)
    clean_song(songs.plugin.manager, song)
    songs.plugin.manager.save_object(song)
    xml = CustomXML()
    for number in ('1', '2', '3'):
        xml.add_verse_to_lyrics('custom', number, f'Slide {number}')
    slides = CustomSlide(title='Session notices', text=str(xml.extract_xml(), 'utf-8'), credits='', theme_name='')
    custom.plugin.db_manager.save_object(slides)
    # Read them from the database from here on, as OpenLP does
    songs.plugin.manager.session.expunge_all()
    custom.plugin.db_manager.session.expunge_all()
    songs.on_search_text_button_clicked()
    custom.load_list()
    for library in (songs, custom, songs):
        library.list_view.setCurrentRow(0)
        library.on_add_click()

    def item(row):
        return manager.service_items[row]['service_item']

    def texts(row):
        return [slide['text'] for slide in item(row).display_slides]

    def listed(row):
        parent = manager.service_manager_list.topLevelItem(row)
        return [parent.child(number).text(0) for number in range(parent.childCount())]

    def select(row):
        manager.service_manager_list.setCurrentItem(manager.service_manager_list.topLevelItem(row))

    def edit(form, open_form, change):
        """Open an editor with one of OpenLP's own buttons, change something, and save"""
        def in_form():
            try:
                change(form)
            except Exception:
                traceback.print_exc()
                results.append(False)
            form.accept()
        QtCore.QTimer.singleShot(400, in_form)
        open_form()

    def song_text(old, new):
        def change(form):
            for row in range(form.verse_list_widget.rowCount()):
                cell = form.verse_list_widget.item(row, 0)
                cell.setText(cell.text().replace(old, new))
        return change

    def slide_text(old, new):
        def change(form):
            for row in range(form.slide_list_view.count()):
                cell = form.slide_list_view.item(row)
                cell.setText(cell.text().replace(old, new))
        return change

    check([len(texts(row)) for row in range(3)] == [3, 3, 3], 'a song, custom slides and the song again are added')
    item(0).notes, item(2).notes = 'First', 'Last'
    item(1).auto_play_slides_loop, item(1).timed_slide_interval = True, 60
    manager.set_modified(False)

    songs.list_view.setCurrentRow(0)
    select(1)
    edit(songs.edit_song_form, songs.on_edit_click, song_text('Verse 2', 'Library 2'))
    expected = ['Verse 1', 'Library 2', 'Verse 3']
    check(until(lambda: listed(0) == listed(2) == expected), 'a song edited in the library changes twice',
          [listed(0), listed(2)])
    check([item(0).notes, item(2).notes] == ['First', 'Last'], 'each keeps its own notes')
    check(manager.find_service_item() == (1, -1), 'the same item is selected', manager.find_service_item())
    check(manager.is_modified(), 'the service has to be saved')

    select(0)
    manager.make_live(2)
    check(live.service_item == item(0), 'the song is live')
    live.set_hide_mode(HideMode.Blank)
    settings.setValue('core/auto unblank', True)

    def shorter(form):
        song_text('Verse 1', 'Service 1')(form)
        form.verse_list_widget.removeRow(2)
        form.theme_combo_box.setCurrentText('Two')
    edit(songs.edit_song_form, manager.remote_edit, shorter)
    expected = ['Service 1', 'Library 2']
    check(until(lambda: listed(0) == listed(2) == expected), 'a song edited from the service changes twice',
          [listed(0), listed(2)])
    until(lambda: False, .5)
    check([slide['text'] for slide in live.service_item.display_slides] == expected and live.service_item == item(0),
          'and on the screen', [slide['text'] for slide in live.service_item.display_slides])
    check([item(0).theme, item(2).theme, live.service_item.theme] == ['Two'] * 3, 'with its new theme',
          [item(0).theme, item(2).theme, live.service_item.theme])
    check(live.preview_widget.current_slide_number() == 1, 'on its last slide, as the one it was on is gone',
          live.preview_widget.current_slide_number())
    check(live._current_hide_mode == HideMode.Blank, 'and the screen stays black', live._current_hide_mode)
    live.set_hide_mode(None)

    item(2).update_theme('One')
    select(1)
    manager.make_live(1)
    check(live.timer_id != 0 and live.play_slides_loop.isChecked(), 'the custom slides are live and play')
    custom.list_view.setCurrentRow(0)
    custom.on_preview_click()
    edit(custom.edit_custom_form, preview.on_edit_song, slide_text('Slide 2', 'Preview 2'))
    expected = ['Slide 1', 'Preview 2', 'Slide 3']
    check(until(lambda: listed(1) == expected), 'custom slides edited from Preview change in the service', listed(1))
    until(lambda: False, .5)
    check([slide['text'] for slide in live.service_item.display_slides] == expected, 'and on the screen')
    check(live.preview_widget.current_slide_number() == 1, 'on the same slide',
          live.preview_widget.current_slide_number())
    check(live.timer_id != 0 and live.play_slides_loop.isChecked() and item(1).timed_slide_interval == 60,
          'and they play on')

    settings.setValue('songs/update service on edit', True)
    songs.config_update()
    songs.list_view.setCurrentRow(0)
    edit(songs.edit_song_form, songs.on_edit_click, song_text('Service 1', 'Both 1'))
    expected = ['Both 1', 'Library 2']
    check(until(lambda: listed(0) == listed(2) == expected and item(0) is not item(2)),
          "it works along with OpenLP's own option", [listed(0), listed(2)])
    check([(item(row).notes, item(row).theme) for row in (0, 2)] == [('First', 'Two'), ('Last', 'One')],
          'which does not mix up their notes and themes any more', [(item(r).notes, item(r).theme) for r in (0, 2)])

    settings.setValue('tweaks/update service', False)
    settings.setValue('songs/update service on edit', False)
    songs.config_update()
    get('tweaks_plugin').update_tweaks()
    songs.list_view.setCurrentRow(0)
    edit(songs.edit_song_form, songs.on_edit_click, song_text('Both 1', 'Off 1'))
    until(lambda: False, .5)
    check(listed(0) == listed(2) == expected, 'with the tweak off, nothing changes', [listed(0), listed(2)])


def main():
    timer = threading.Timer(TIME_LIMIT, out_of_time)
    timer.daemon = True
    timer.start()
    from PyQt5 import QtCore, QtWidgets
    from openlp.core import app, server

    def message_box(_parent, title, text, *args, **kwargs):
        print(f'      message: {title}: {text}', flush=True)
        return QtWidgets.QMessageBox.Ok
    for name in ('critical', 'information', 'warning', 'question'):
        setattr(QtWidgets.QMessageBox, name, staticmethod(message_box))

    def exec_with_scenario(openlp_app):
        openlp_app.is_event_loop_active = True
        QtCore.QTimer.singleShot(0, scenario)
        return QtWidgets.QApplication.exec()
    app.OpenLP.exec = exec_with_scenario

    class OwnServer(server.Server):
        """By which OpenLP finds out that it is running already: not together with an installed one"""
        def __init__(self):
            super().__init__()
            self.id = f'OpenLPSession{os.getpid()}'
    app.Server = OwnServer
    sys.argv = ['openlp', '-p', '-P', SANDBOX + '/portable', '-w', '-l', 'warning']
    app.main()


if __name__ == '__main__':
    if SANDBOX:
        main()
    else:
        sys.exit(start())
