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
Drives a real OpenLP 3.1.x, started from source with the plugin installed, through editing a song and custom slides.

    python tests/openlp_session.py

It uses the same OpenLP checkout as the tests, and its own temporary data folder and settings, so it does not touch an
installed OpenLP's. OpenLP must not be running. Windows show up on the screen while it runs (about 40 seconds).
The screenshots are kept when SESSION_SCREENSHOTS names a folder.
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
TIME_LIMIT = 75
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
        shutil.copytree(PROJECT / 'interactiveeditor',
                        sandbox / 'home' / 'openlp' / 'data' / 'contrib' / 'plugins' / 'interactiveeditor',
                        ignore=shutil.ignore_patterns('__pycache__'))
        env = dict(os.environ, SESSION_SANDBOX=str(sandbox), APPDATA=str(sandbox / 'home'),
                   LOCALAPPDATA=str(sandbox / 'home'), PYTHONPATH=str(openlp_src), PYTHONUNBUFFERED='1')
        code = subprocess.run([sys.executable, '-W', 'ignore', __file__], env=env, timeout=TIME_LIMIT + 15).returncode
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


def pump(seconds):
    from PyQt5 import QtWidgets
    end = time.time() + seconds
    while time.time() < end:
        QtWidgets.QApplication.processEvents()
        time.sleep(.01)


def until(condition, seconds=8):
    end = time.time() + seconds
    while time.time() < end and not condition():
        pump(.05)
    return condition()


def scenario():
    try:
        run()
    except Exception:
        traceback.print_exc()
        results.append(False)
    print('{ok} of {count} checks passed'.format(ok=sum(results), count=len(results)), flush=True)
    os._exit(0 if all(results) else 1)


def run():
    from openlp.core.common.registry import Registry
    from openlp.core.lib.plugin import PluginStatus
    pump(2)
    plugin = Registry().get('interactive_editor_plugin')
    songs = Registry().get('songs_plugin')
    form = songs.media_item.edit_song_form
    editor = form.interactive_editor
    preview, live = Registry().get('preview_controller'), Registry().get('live_controller')
    check(plugin.status == PluginStatus.Active, 'the plugin is active')
    run_custom_slides()
    check(form.has_interactive_mode, 'the Songs plugin uses the interactive form')
    song_id = add_song(songs.manager)
    songs.media_item.on_song_list_load()
    songs.media_item.list_view.setCurrentRow(0)
    songs.media_item.on_preview_click()
    pump(.5)

    def shown():
        return [slide['text'] for slide in preview.service_item.display_slides]

    def saved():
        from openlp.plugins.songs.lib.db import Song
        return songs.manager.get_object(Song, song_id).lyrics

    def edit_line(text):
        cursor = editor.text_edit.document().find('My chains are gone')
        check(not cursor.isNull(), 'the lyrics are in the editor')
        cursor.insertText(text)

    def edit_from_preview(actions):
        """Press the Preview panel's edit button; ``actions`` runs while the song editor is open."""
        from PyQt5 import QtCore

        def in_dialog():
            if editor._is_paging or editor._is_rendering:
                # We are in the event loop the Renderer runs meanwhile: it cannot finish before we return
                QtCore.QTimer.singleShot(50, in_dialog)
                return
            try:
                actions()
            except Exception:
                traceback.print_exc()
                results.append(False)
                form.reject()
        QtCore.QTimer.singleShot(600, in_dialog)
        preview.on_edit_song()
        pump(.4)

    original_slides, original_lyrics = shown(), saved()
    check(len(original_slides) == 3, 'the song is in Preview')

    def edit_and_cancel():
        check(form.mode_switch.isVisible() and not form.is_interactive, 'opens in classic mode with the mode switch')
        form.grab().save(SANDBOX + '/classic.png')
        form.interactive_mode_button.click()
        check(form.is_interactive and form.editor_toolbar.isVisible(), 'interactive mode is on, with its tools')
        check(until(lambda: editor._is_preview_ready), 'the slide preview is ready')
        pump(1)
        edit_line('UNSAVED line')
        check(until(lambda: any('UNSAVED' in text for text in shown())), 'the Preview panel follows the edit')
        check(saved() == original_lyrics and live.service_item is None, 'the database and Live are untouched')
        pump(.6)
        form.grab().save(SANDBOX + '/interactive.png')
        form.reject()
    edit_from_preview(edit_and_cancel)
    check(shown() == original_slides and saved() == original_lyrics, 'Cancel restores Preview and saves nothing')

    def edit_and_save():
        check(until(lambda: form.is_interactive), 'reopens in interactive mode')
        check(until(lambda: editor._is_preview_ready), 'the slide preview is ready again')
        edit_line('Saved line')
        pump(.7)
        form.accept()
    edit_from_preview(edit_and_save)
    check(all(text in saved() for text in ('Saved line', '{st}grace{/st}', '[--}{--]')),
          'Save keeps the edit, the formatting and the slide split')
    check(any('Saved line' in text for text in shown()), 'Preview shows the saved song')

    def save_and_preview_then_cancel():
        until(lambda: form.is_interactive)
        editor.text_edit.setPlainText('[Verse 1]\nOnly verse')
        pump(.7)
        form.preview_button.click()
        pump(.4)
        check('Only verse' in saved() and 'Saved line' not in saved(), 'Save & Preview saves the interactive lyrics')
        editor.text_edit.textCursor().insertText('[Verse 2]\nNot saved\n\n')
        pump(1)
        form.reject()
    edit_from_preview(save_and_preview_then_cancel)
    check(shown() == ['Only verse'], 'cancelling after that leaves the saved song in Preview')

    def long_verse():
        until(lambda: form.is_interactive)
        lines = ['Line {number} of a long verse'.format(number=number) for number in range(40)]
        editor.text_edit.setPlainText('[Verse 1]\n' + '\n'.join(lines))
        check(until(lambda: len(editor._slides) > 1), 'a long verse is split into slides')
        check('V1' in form.warning_label.text(), 'and warned about')
        form.reject()
    edit_from_preview(long_verse)

    plugin.toggle_status(PluginStatus.Inactive)

    def inactive():
        pump(.4)
        check(not form.is_interactive and not form.mode_switch.isVisible(),
              "with the plugin inactive the form is OpenLP's own")
        form.reject()
    edit_from_preview(inactive)


def run_custom_slides():
    from PyQt5 import QtCore
    from openlp.core.common.registry import Registry
    from openlp.plugins.custom.lib.customxmlhandler import CustomXML
    from openlp.plugins.custom.lib.db import CustomSlide
    custom = Registry().get('custom_plugin')
    form, manager = custom.media_item.edit_custom_form, custom.db_manager
    editor = form.interactive_editor
    preview, live = Registry().get('preview_controller'), Registry().get('live_controller')
    check(form.has_interactive_mode, 'the Custom Slides plugin uses the interactive form')
    texts = ['Welcome\n\nCoffee {st}after{/st} the service', '', 'Prayer meeting\n[---]\nTuesday 19:30']
    xml = CustomXML()
    for number, text in enumerate(texts, 1):
        xml.add_verse_to_lyrics('custom', str(number), text)
    slide = CustomSlide(title='Session notices', text=str(xml.extract_xml(), 'utf-8'), credits='', theme_name='')
    manager.save_object(slide)
    slide_id = slide.id
    custom.media_item.load_list()
    custom.media_item.list_view.setCurrentRow(0)
    custom.media_item.on_preview_click()
    pump(.5)

    def saved():
        return [text for _attributes, text in CustomXML(manager.get_object(CustomSlide, slide_id).text).get_verses()]

    def shown():
        return [slide['text'] for slide in preview.service_item.display_slides]

    def edit_from_preview(actions):
        def in_dialog():
            if editor._is_paging or editor._is_rendering:
                # As for songs
                QtCore.QTimer.singleShot(50, in_dialog)
                return
            try:
                actions()
            except Exception:
                traceback.print_exc()
                results.append(False)
                form.reject()
        QtCore.QTimer.singleShot(600, in_dialog)
        preview.on_edit_song()
        pump(.4)

    original = shown()
    check(len(original) == 3, 'the custom slides are in Preview')

    def edit_and_cancel():
        check(form.mode_switch.isVisible() and not form.is_interactive, 'opens with the slide list and the mode switch')
        form.grab().save(SANDBOX + '/custom-classic.png')
        form.interactive_mode_button.click()
        check(form.is_interactive and form.editor_toolbar.isVisible(), 'interactive mode is on, with its tools')
        check(until(lambda: editor._is_preview_ready and len(editor._slides) == 3), 'the slides are in the preview')
        check([slide.text for slide in editor._slides] == [texts[0], '', 'Prayer meeting\nTuesday 19:30'],
              'with their empty lines, and the optional split not used')
        pump(1)
        form.grab().save(SANDBOX + '/custom-interactive.png')

        def in_preview():
            return editor._preview_display._run_javascript('Reveal.getCurrentSlide().textContent', is_sync=True)
        for index, text in ((2, 'Tuesday'), (0, 'Welcome')):
            editor._on_slide_clicked(index)
            check(until(lambda: text in (in_preview() or '')), 'slide {} is shown when clicked'.format(index + 1))
        editor.text_edit.setTextCursor(editor.text_edit.document().find('the service'))
        editor.text_edit.moveCursor(editor.text_edit.textCursor().EndOfBlock)
        editor.insert_slide_split()
        editor.text_edit.insertPlainText('New slide')
        check(until(lambda: 'New slide' in (in_preview() or '')), 'a new slide is shown while it is typed')
        editor.text_edit.document().find('Coffee').insertText('UNSAVED')
        check(until(lambda: any('UNSAVED' in text for text in shown())), 'the Preview panel follows the edit')
        check(saved() == texts and live.service_item is None, 'the database and Live are untouched')
        form.reject()
    edit_from_preview(edit_and_cancel)
    check(shown() == original and saved() == texts, 'Cancel restores Preview and saves nothing')

    def save_unchanged():
        check(until(lambda: form.is_interactive), 'reopens in interactive mode')
        pump(.7)
        form.accept()
    edit_from_preview(save_unchanged)
    check(saved() == texts and shown() == original, 'saving without an edit changes nothing')

    def long_slide():
        until(lambda: form.is_interactive)
        lines = ['Line {number}'.format(number=number) if number % 4 else '' for number in range(60)]
        editor.text_edit.setPlainText('\n'.join(lines))
        check(until(lambda: 'overflow' in editor.slide_list.overflow_label.text()), 'a long slide is warned about')
        check(len(editor._slides) > 1, 'and split')
        check(until(lambda: len(shown()) == len(editor._slides)), 'the same way as in the Preview panel')
        blocks = [number for slide in editor._slides for number in slide.blocks]
        check(blocks == list(range(60)), 'with every line on one of the slides')
        form.reject()
    edit_from_preview(long_slide)


def add_song(manager):
    from openlp.plugins.songs.lib import clean_song
    from openlp.plugins.songs.lib.db import Author, Song
    from openlp.plugins.songs.lib.openlyricsxml import SongXML
    xml = SongXML()
    xml.add_verse_to_lyrics('v', '1', 'Amazing {st}grace{/st}\nhow sweet the sound\n[--}{--]\nthat saved a wretch')
    xml.add_verse_to_lyrics('c', '1', 'My chains are gone')
    song = Song()
    song.title = 'Session song'
    song.lyrics = str(xml.extract_xml(), 'utf8')
    song.verse_order = song.copyright = song.comments = song.ccli_number = ''
    song.search_title = song.search_lyrics = ''
    author = Author()
    author.display_name = 'Someone'
    author.first_name = author.last_name = ''
    manager.save_object(author)
    song.add_author(author)
    clean_song(manager, song)
    manager.save_object(song)
    song_id = song.id
    # Read it back from the database, as OpenLP does
    manager.session.expunge_all()
    return song_id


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
