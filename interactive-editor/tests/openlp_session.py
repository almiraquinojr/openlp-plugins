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
import importlib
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
TIME_LIMIT = 85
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
[images]
status=1
[media]
status=1
[api]
update%20check=false
"""
# The background of the slide on a display's page that is on top of the theme's; empty when there is none
SHOWN_BACKGROUND = """
(function () {
  var slide = document.querySelector(".backgrounds > .present > .slide-background.present");
  var style = getComputedStyle(slide), content = getComputedStyle(slide.querySelector(".slide-background-content"));
  if (style.visibility !== "visible" || style.opacity !== "1") {
    return "hidden";
  }
  var image = [style, content].map(function (s) { return s.backgroundImage; }).find(function (i) {
    return i !== "none"; });
  var color = [style, content].map(function (s) { return s.backgroundColor; }).find(function (c) {
    return c !== "rgba(0, 0, 0, 0)"; });
  return image || color || "";
})()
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
        check(until(lambda: editor.slide_list.list.count() == 3), 'the slides are in the grid')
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

    run_backgrounds(form, songs, song_id, edit_from_preview)
    run_uppercase(form, songs, edit_from_preview)

    plugin.toggle_status(PluginStatus.Inactive)

    def inactive():
        pump(.4)
        check(not form.is_interactive and not form.mode_switch.isVisible(),
              "with the plugin inactive the form is OpenLP's own")
        form.reject()
    edit_from_preview(inactive)


def run_backgrounds(form, songs, song_id, edit_from_preview):
    """Backgrounds of single slides, from the editor to Preview, Live and a service file, with what the page draws."""
    from PyQt5 import QtCore, QtGui
    from openlp.core.common.registry import Registry
    editor = form.interactive_editor
    # The name of the plugin's package depends on how OpenLP loads it
    package = type(editor).__module__.rpartition('.')[0]
    backgrounds = importlib.import_module(package + '.backgrounds')
    preview, live = Registry().get('preview_controller'), Registry().get('live_controller')
    service_manager = Registry().get('service_manager')
    picture = QtGui.QImage(1600, 900, QtGui.QImage.Format_RGB32)
    picture.fill(QtGui.QColor('#1f4a35'))
    # Hills in the evening, with one colour in the corner that is checked
    painter = QtGui.QPainter(picture)
    sky = QtGui.QLinearGradient(0, 0, 0, 700)
    sky.setColorAt(0, QtGui.QColor('#27496d'))
    sky.setColorAt(1, QtGui.QColor('#d98e5f'))
    painter.fillRect(0, 0, 1600, 700, sky)
    painter.setPen(QtCore.Qt.PenStyle.NoPen)
    painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
    for color, x, y in (('#4d6b57', 700, 380), ('#33604a', -500, 480), ('#1f4a35', 300, 600)):
        painter.setBrush(QtGui.QColor(color))
        painter.drawEllipse(x, y, 1900, 900)
    painter.end()
    picture.save(SANDBOX + "/It's green.png")

    def corner(display):
        """The colour of the display's page near its bottom right corner, where there is no text"""
        image = display.grab().toImage()
        return image.pixelColor(image.width() * 39 // 40, image.height() * 39 // 40).name()

    def colors(controller, count, display=None):
        found = []
        for row in range(count):
            controller.preview_widget.change_slide(row)
            controller.slide_selected()
            pump(.4)
            found.append(corner(display or controller.preview_display))
        return found

    # The pictures in the grid are drawn by the plugin, so this has all that should look like on OpenLP's page
    from openlp.core.lib.theme import Theme
    theme, theme_manager = Theme(), Registry().get('theme_manager')
    for name, value in (('theme_name', 'Session'), ('font_main_size', 100), ('display_horizontal_align', 2),
                        ('display_vertical_align', 1), ('font_main_outline', True), ('font_main_outline_size', 2),
                        ('font_main_outline_color', '#000000'), ('font_main_shadow', True),
                        ('font_main_shadow_size', 5), ('font_main_shadow_color', '#303030')):
        setattr(theme, name, value)
    theme_manager._theme_list['Session'] = theme
    theme_manager.global_theme = 'Session'

    def edit():
        until(lambda: form.is_interactive)
        editor.text_edit.setPlainText(
            '[Verse 1]\nAmazing grace\nhow sweet the sound\n\nthat saved a wretch\nlike me\n\n'
            '[Chorus 1]\nPraise God\npraise God\n\n[Verse 2]\nI once was lost\nbut now am found')
        check(until(lambda: len(editor._slides) == 4), 'the song has four slides')
        tray = editor.background_tray
        check(tray.is_collapsed, 'the backgrounds start collapsed')
        tray.collapse_button.click()
        for plugin, files in (('image_plugin', ["It's green.png"]), ('media_plugin', ['Sea.mp4', 'Song.mp3'])):
            for name in files:
                if not Path(SANDBOX, name).exists():
                    Path(SANDBOX, name).write_bytes(b'')
                # (Its own way to add files asks for a folder first)
                item_class = Registry().get(plugin).media_item.item_class
                Registry().get(plugin).manager.save_object(item_class(name=name, file_path=str(Path(SANDBOX, name))))
        for kind, names in (('video:', ['▶ Sea']), ('image:', ["It's green"])):
            library = tray.library_lists[kind]
            tray.page_button(library).click()
            pump(.3)
            check([library.item(row).text() for row in range(library.count())] == names,
                  "OpenLP's library is there to choose from: {kind}".format(kind=kind[:-1]))
            form.grab().save(SANDBOX + '/library-{kind}.png'.format(kind=kind[:-1]))
        green = editor.add_files([SANDBOX + "/It's green.png"])
        check(green == "image:It's green.png" and editor.background_tray.selected() == green, 'an image is added')
        editor.set_slide_background(1, 'only', green)
        editor.set_slide_background(2, 'section', 'color:#1d3f66')
        check(until(lambda: colors(preview, 4) == ['#000000', '#1f4a35', '#1d3f66', '#000000'], 1),
              'the Preview panel shows them before they are saved')
        form.verse_order_edit.setText('V1 C1 V2 C1')
        pump(.7)
        # The size of the pictures in the README
        form.resize(1100, 760)
        pump(.5)
        form.grab().save(SANDBOX + '/backgrounds.png')
        editor.slide_list.list.thumbnail(1, preview.preview_display.size()).save(SANDBOX + '/slide-drawn.png')
        editor._on_slide_clicked(1)
        pump(1)
        preview.preview_display.grab().save(SANDBOX + '/slide-page.png')
        editor.set_slide_background(3, 'after', 'color:#5e2226')
        editor.text_edit.undo()
        check([part.background for part in editor.get_parts()] == [None, green, 'color:#1d3f66', None], 'undo works')
        form.accept()
    edit_from_preview(edit)
    expected = ['#000000', '#1f4a35', '#1d3f66', '#000000', '#1d3f66']
    check(colors(preview, 5) == expected, 'the saved song has them in Preview, in the verse order')
    live.add_service_item(preview.service_item)
    pump(1)
    check(colors(live, 5) == expected, 'and in the Live panel')
    live.preview_display.grab().save(SANDBOX + '/live.png')
    if live.displays:
        # With one screen OpenLP keeps this window hidden, and what is hidden is not drawn: ask the page instead
        in_page = []
        for row in range(5):
            live.preview_widget.change_slide(row)
            live.slide_selected()
            pump(.3)
            in_page.append(live.displays[0]._run_javascript(SHOWN_BACKGROUND, is_sync=True))
        check([bool(shown) for shown in in_page] == [False, True, True, False, True] and
              'green.png' in in_page[1] and in_page[2] == in_page[4] == 'rgb(29, 63, 102)', 'and on the display')
    live.theme_screen.trigger()
    pump(.5)
    service_manager.new_file()
    songs.media_item.list_view.setCurrentRow(0)
    songs.media_item.on_add_click()
    pump(.4)
    service_manager.set_file_name(Path(SANDBOX, 'service.osz'))
    service_manager.save_file()
    service_manager.load_file(Path(SANDBOX, 'service.osz'))
    pump(.5)
    item = service_manager.service_items[0]['service_item']
    check([slide.get('background') for slide in item.rendered_slides] ==
          [None, "image:It's green.png", 'color:#1d3f66', None, 'color:#1d3f66'], 'a service file has them')

    def reopen():
        until(lambda: form.is_interactive)
        check([bool(part.background) for part in editor.get_parts()] == [False, True, True, False],
              'they are there when the song is edited again')
        form.reject()
    songs.media_item.on_preview_click()
    pump(.4)
    edit_from_preview(reopen)
    check(backgrounds.media_folder().is_relative_to(SANDBOX) and backgrounds.BackgroundStore().path.is_file(),
          'all in the data folder')


def run_uppercase(form, songs, edit_from_preview):
    """The slides are the same as OpenLP's, also with its setting for capitals"""
    from openlp.core.common.registry import Registry
    editor = form.interactive_editor
    preview, settings = Registry().get('preview_controller'), Registry().get('settings')
    # Each of these fits on one line, but not in capitals
    lines = ['through many dangers here'] * 9

    def edit():
        until(lambda: form.is_interactive)
        editor.text_edit.setPlainText('[Verse 1]\n' + '\n'.join(lines) + '\n\n[Verse 2]\nThe end')
        check(until(lambda: len(editor._slides) >= 2 and preview.service_item.display_slides[-1]['text'] == 'The end'),
              'the long verse is in the editor and in Preview')
        pump(.7)
        shown = [slide['text'] for slide in preview.service_item.display_slides]
        check([slide.text for slide in editor._slides] == shown, 'with the same slides ({})'.format(len(shown)))
        if settings.value('songs/uppercase songs'):
            editor.slide_list.view_buttons['current'].click()
            pump(.5)
            form.grab().save(SANDBOX + '/current-slide.png')
            editor.slide_list.list.thumbnail(0, preview.preview_display.size()).save(SANDBOX + '/upper-drawn.png')
            preview.preview_display.grab().save(SANDBOX + '/upper-page.png')
            editor.slide_list.view_buttons['all'].click()
        form.reject()
    for is_uppercase in (False, True):
        settings.setValue('songs/uppercase songs', is_uppercase)
        edit_from_preview(edit)
    settings.setValue('songs/uppercase songs', False)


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
        check(until(lambda: editor.slide_list.list.count() == 3), 'the slides are in the grid')
        check([slide.text for slide in editor._slides] == [texts[0], '', 'Prayer meeting\nTuesday 19:30'],
              'with their empty lines, and the optional split not used')
        pump(1)
        form.resize(1100, 760)
        pump(.5)
        form.grab().save(SANDBOX + '/custom-interactive.png')

        for index, text in ((2, 'Prayer meeting'), (0, 'Welcome')):
            editor.slide_list.list.slideClicked.emit(index)
            check(editor.text_edit.textCursor().block().text() == text and editor.slide_list.list.currentRow() == index,
                  'clicking slide {} goes to its text'.format(index + 1))
        editor.text_edit.setTextCursor(editor.text_edit.document().find('the service'))
        editor.text_edit.moveCursor(editor.text_edit.textCursor().EndOfBlock)
        editor.insert_slide_split()
        editor.text_edit.insertPlainText('New slide')
        check(until(lambda: 'New slide' in [slide.text for slide in editor._slides]), 'a new slide is shown as typed')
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
