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
Tests for the song form's interactive mode.
"""
from unittest.mock import MagicMock, patch

import pytest
from PyQt5 import QtCore, QtWidgets

from interactiveeditor.lib.editsongform import InteractiveEditSongForm
from interactiveeditor.lib.backgrounds import BackgroundStore, Part
from interactiveeditor.lib.slideeditor import ONLY, TEXT_SIZES
from openlp.core.common.registry import Registry
from openlp.core.lib.theme import Theme

ERROR_BOX = 'interactiveeditor.lib.editsongform.critical_error_message_box'
MODE_ERROR_BOX = 'interactiveeditor.lib.editorform.critical_error_message_box'


@pytest.fixture
def form(settings, state):
    """The song form, with the plugin active"""
    main_window = QtWidgets.QMainWindow()
    Registry().register('main_window', main_window)
    Registry().register('theme_manager', MagicMock(get_global_theme=Theme, get_theme_data=lambda name: Theme()))
    Registry().register('interactive_editor_plugin', MagicMock(is_active=MagicMock(return_value=True)))
    settings.extend_default_settings({'interactive_editor/interactive mode': False,
                                      'interactive_editor/window': QtCore.QByteArray(),
                                      'interactive_editor/lyrics split': QtCore.QByteArray(),
                                      'interactive_editor/text size': 150})
    edit_form = InteractiveEditSongForm(MagicMock(), main_window, MagicMock())
    assert edit_form.has_interactive_mode
    yield edit_form
    edit_form.interactive_editor.cleanup()
    edit_form.close()


def _set_verses(form, verses):
    form.verse_list_widget.setRowCount(len(verses))
    for row, (verse_def, text) in enumerate(verses):
        item = QtWidgets.QTableWidgetItem(text)
        item.setData(QtCore.Qt.UserRole, verse_def)
        form.verse_list_widget.setItem(row, 0, item)


def _verses(form):
    return [(item.data(QtCore.Qt.UserRole), item.text()) for item in form._verse_items()]


def _to_interactive(form, lyrics):
    form.on_mode_toggle()
    form.interactive_editor.text_edit.setPlainText(lyrics)
    form.interactive_editor.refresh_slides()


def test_toggle_round_trip_and_choice_is_saved(form, settings):
    """The lyrics survive switching modes, and the mode is remembered"""
    verses = [('v1', 'Amazing {st}grace{/st}\n[--}{--]\nhow sweet'), ('c1', 'one\n[---]\ntwo')]
    _set_verses(form, verses)
    form.on_mode_toggle()
    assert form.is_interactive and form.interactive_mode_button.isChecked()
    assert settings.value('interactive_editor/interactive mode') is True
    form.on_mode_toggle()
    assert not form.is_interactive and form.classic_mode_button.isChecked()
    assert settings.value('interactive_editor/interactive mode') is False
    assert _verses(form) == verses


def test_verses_the_editor_would_change_stay_in_classic_mode(form):
    """A verse label the editor cannot show keeps the form in classic mode, with the lyrics untouched"""
    verses = [('v1', 'One'), ('v1a', 'Two')]
    _set_verses(form, verses)
    with patch(MODE_ERROR_BOX) as mocked_error:
        form.on_mode_toggle()
    mocked_error.assert_called_once()
    assert not form.is_interactive and form.classic_mode_button.isChecked()
    assert _verses(form) == verses


def test_tools_are_on_the_interactive_lyrics_box(form):
    """The editing tools belong to the interactive editor, so they only show in interactive mode"""
    form.show()
    assert not form.editor_toolbar.isVisible()
    form.on_mode_toggle()
    QtWidgets.QApplication.processEvents()
    toolbar, text_edit = form.editor_toolbar, form.interactive_editor.text_edit
    assert toolbar.isVisible() and toolbar.parent() is text_edit.parent()
    assert toolbar.geometry().bottom() < text_edit.geometry().top()


def test_lyrics_and_slides_line_up(form):
    """The frame around the tools and the lyrics starts level with the grid's frame"""
    form.show()
    form.on_mode_toggle()
    QtWidgets.QApplication.processEvents()
    editor = form.interactive_editor
    tops = [frame.mapTo(form, frame.rect().topLeft()).y() for frame in (editor.text_container, editor.slide_list.list)]
    assert tops[0] == tops[1]
    assert editor.text_container.frameShape() == editor.slide_list.list.frameShape()


def test_mode_switch_fits_in_the_tab_bar(form):
    """No edge of the switch's buttons is cut off"""
    form.show()
    QtWidgets.QApplication.processEvents()
    for button in (form.classic_mode_button, form.interactive_mode_button):
        assert button.height() >= button.fontMetrics().height()
        assert button.visibleRegion().boundingRect() == button.rect()
        assert form.mode_switch.rect().contains(button.geometry())


def test_mode_switch_buttons(form):
    """Clicking a mode goes to it, and clicking the mode in use changes nothing"""
    form.show()
    form.interactive_mode_button.click()
    assert form.is_interactive and form.interactive_mode_button.isChecked()
    form.interactive_mode_button.click()
    assert form.is_interactive and form.interactive_mode_button.isChecked()
    form.classic_mode_button.click()
    assert not form.is_interactive and form.classic_mode_button.isChecked()
    form.classic_mode_button.click()
    assert not form.is_interactive and form.classic_mode_button.isChecked()


def test_refused_switch_click_shows_the_mode_in_use(form):
    """When the lyrics cannot be shown in the interactive editor, the switch goes back to the verse list"""
    _set_verses(form, [('v1a', 'One')])
    with patch(MODE_ERROR_BOX):
        form.interactive_mode_button.click()
    assert not form.is_interactive
    assert form.classic_mode_button.isChecked() and not form.interactive_mode_button.isChecked()


def test_mode_switch_is_only_shown_with_the_lyrics(form):
    """The switch is in the tab bar, but only changes the Title & Lyrics tab"""
    form.show()
    assert form.mode_switch.isVisible()
    form.song_tab_widget.setCurrentWidget(form.authors_tab)
    assert not form.mode_switch.isVisible()
    form.song_tab_widget.setCurrentWidget(form.lyrics_tab)
    assert form.mode_switch.isVisible()


@pytest.mark.parametrize('active', [True, False])
def test_mode_switch_follows_plugin_status(form, settings, active):
    """With the plugin inactive the form is OpenLP's own, even if interactive mode was used last"""
    settings.setValue('interactive_editor/interactive mode', True)
    Registry().get('interactive_editor_plugin').is_active.return_value = active
    form.show()
    QtWidgets.QApplication.processEvents()
    assert form.mode_switch.isVisible() is active
    assert form.is_interactive is active


def test_validating_uses_the_interactive_lyrics(form):
    """Saving in interactive mode saves what is in the editor"""
    _to_interactive(form, '[Verse 1]\nOne\n\nTwo')
    with patch('openlp.plugins.songs.forms.editsongform.EditSongForm._validate_song', return_value=True):
        assert form._validate_song() is True
    assert _verses(form) == [('v1', 'One\n[--}{--]\nTwo')]


def test_new_song_starts_with_a_verse(form):
    """A new song has the first verse's label, so what is typed is on a slide right away"""
    form.on_mode_toggle()
    text_edit = form.interactive_editor.text_edit
    assert text_edit.toPlainText() == '[Verse 1]\n'
    assert text_edit.textCursor().blockNumber() == 1
    assert form.focusWidget() is text_edit
    assert form.verse_order_edit.placeholderText() == 'V1'
    text_edit.textCursor().insertText('First line')
    form.interactive_editor.refresh_slides()
    assert [(slide.label, slide.text) for slide in form.interactive_editor._slides] == [('v1', 'First line')]


def test_song_with_lyrics_gets_no_extra_verse(form):
    """Only a song without lyrics is started with a verse"""
    _set_verses(form, [('c1', 'Chorus')])
    form.title_edit.setFocus()
    form.on_mode_toggle()
    assert form.interactive_editor.get_verses() == [('c1', 'Chorus')]
    assert form.focusWidget() is form.title_edit


def test_untouched_new_song_has_no_verses(form):
    """The label a new song starts with is not saved as an empty verse, nor left in the verse list"""
    form.on_mode_toggle()
    form.title_edit.setText('Title')
    with patch('openlp.plugins.songs.forms.editsongform.critical_error_message_box') as mocked_error:
        assert form._validate_song() is False
    assert 'at least one verse' in mocked_error.call_args.kwargs['message']
    form.on_mode_toggle()
    assert not form.is_interactive and _verses(form) == []


def test_save_and_preview_uses_the_interactive_lyrics(form):
    """Save & Preview saves what is in the editor, not the lyrics from before the edit"""
    _set_verses(form, [('v1', 'Old')])
    _to_interactive(form, '[Verse 1]\nNew')
    saved = []
    with patch.object(form, 'save_song', side_effect=lambda preview: saved.append(_verses(form))):
        form.on_preview(form.preview_button)
    assert saved == [[('v1', 'New')]]


def test_lyrics_without_a_label_are_not_lost(form):
    """Lyrics above the first label stop saving, previewing and switching modes"""
    _to_interactive(form, 'Lost line\n\n[Verse 1]\nOne')
    with patch(ERROR_BOX) as mocked_error, patch.object(form, 'save_song') as mocked_save:
        assert form._validate_song() is False
        form.on_preview(form.preview_button)
        form.on_mode_toggle()
    assert mocked_error.call_count == 3
    mocked_save.assert_not_called()
    assert form.is_interactive and form.interactive_mode_button.isChecked()


def test_verse_order_hint_and_warnings(form):
    """In interactive mode the order of the sections is the default, and unknown or unused sections are warned about"""
    _to_interactive(form, '[Verse 1]\nOne\n\n[Chorus 1]\nTwo\n\n[Verse 2]\nThree')
    form.on_verse_order_text_changed('')
    assert form.warning_label.text() == ''
    assert form.verse_order_edit.placeholderText() == 'V1 C1 V2'
    form.on_verse_order_text_changed('V1 C1 V2 B1')
    assert form.warning_label.text() == form.unknown_verses_in_order_warning
    form.on_verse_order_text_changed('V1')
    assert form.warning_label.text() == form.not_all_verses_used_warning


def test_classic_mode_keeps_its_warning(form):
    """Back in classic mode, OpenLP's own warning is shown and the hint is gone"""
    _to_interactive(form, '[Verse 1]\nOne')
    form.on_mode_toggle()
    assert form.warning_label.text() == form.no_verse_order_entered_warning
    assert form.verse_order_edit.placeholderText() == ''


def test_overflow_warning(form):
    """Slides that are too long are named next to the verse order warning, in interactive mode only"""
    form.on_overflow_changed(['C1'])
    assert 'C1' not in form.warning_label.text()
    _to_interactive(form, '[Verse 1]\nOne\n\n[Chorus 1]\nTwo')
    form.on_verse_order_text_changed('V1')
    form.on_overflow_changed(['C1', 'V3'])
    assert form.warning_label.text() == '{overflow} {order}'.format(
        overflow=form.slide_overflow_warning.format(verses='C1, V3'), order=form.not_all_verses_used_warning)
    form.on_overflow_changed([])
    assert form.warning_label.text() == form.not_all_verses_used_warning


def test_interactive_size(form, settings):
    """Interactive mode enlarges the dialog, restores the classic size after, and remembers its own"""
    form.resize(500, 400)
    classic_size = form.size()
    _to_interactive(form, '[Verse 1]\nOne')
    assert form.size().width() > classic_size.width() and form.size().height() > classic_size.height()
    form.on_mode_toggle()
    assert form.size() == classic_size
    assert not settings.value('interactive_editor/window').isEmpty()
    assert not settings.value('interactive_editor/lyrics split').isEmpty()


def test_slides_get_the_room(form, qtbot):
    """The lyrics get 40% of the width and larger text, the slides the rest, with the backgrounds at the bottom"""
    form.show()
    _to_interactive(form, '[Verse 1]\nOne')
    form.resize(1100, 760)
    editor = form.interactive_editor
    qtbot.waitUntil(lambda: editor.width() > 1000)
    lyrics, slides = editor.text_container, editor.slide_list
    assert lyrics.width() / editor.width() == pytest.approx(0.4, abs=0.01)
    assert slides.width() / editor.width() == pytest.approx(0.6, abs=0.01)
    assert slides.height() > editor.height() * 0.6
    assert editor.text_edit.font().pointSizeF() > form.title_edit.font().pointSizeF() * 1.4
    assert lyrics.height() == editor.height()
    assert editor.background_tray.geometry().bottom() == editor.slides_container.rect().bottom()
    # A larger window keeps the proportions
    size = slides.size()
    form.resize(1300, 900)
    qtbot.waitUntil(lambda: slides.width() > size.width() and slides.height() > size.height())
    assert lyrics.width() / editor.width() == pytest.approx(0.4, abs=0.01)


def test_text_size(form, settings, qtbot):
    """The toolbar's buttons and Ctrl++/- resize the lyrics' text on screen only, stop at the ends, and are kept"""
    form.show()
    _to_interactive(form, '[Verse 1]\nOne')
    editor, text_edit = form.interactive_editor, form.interactive_editor.text_edit
    verses, start, gutter = editor.get_verses(), text_edit.font().pointSizeF(), text_edit.gutter.width()
    form.text_larger_action.trigger()
    assert text_edit.font().pointSizeF() > start and text_edit.gutter.width() > gutter
    assert text_edit.gutter.width() == text_edit.viewportMargins().left()
    assert settings.value('interactive_editor/text size') == 175
    qtbot.waitUntil(form.isActiveWindow)
    text_edit.setFocus()
    qtbot.keyClick(text_edit, QtCore.Qt.Key_Minus, QtCore.Qt.ControlModifier)
    assert text_edit.font().pointSizeF() == start
    qtbot.keyClick(text_edit, QtCore.Qt.Key_Equal, QtCore.Qt.ControlModifier)
    assert text_edit.text_size == 175
    for _ in TEXT_SIZES:
        form.text_larger_action.trigger()
    assert text_edit.text_size == TEXT_SIZES[-1] and not form.text_larger_action.isEnabled()
    for _ in TEXT_SIZES:
        form.text_smaller_action.trigger()
    assert text_edit.text_size == TEXT_SIZES[0] and not form.text_smaller_action.isEnabled()
    assert form.text_larger_action.isEnabled() and editor.get_verses() == verses


def test_text_size_is_restored(form, settings):
    """A new song form starts with the text size used last"""
    settings.setValue('interactive_editor/text size', 200)
    again = InteractiveEditSongForm(MagicMock(), form.parent(), MagicMock())
    assert again.has_interactive_mode and again.interactive_editor.text_edit.text_size == 200
    again.close()


@pytest.mark.parametrize('close, restore', [('reject', True), ('close', True), ('accept', False)])
def test_closing_ends_the_preview_link(form, close, restore):
    """However the form is closed, it goes back to classic mode; only a saved edit stays in Preview"""
    link = form._preview_link = MagicMock()
    form.show()
    _to_interactive(form, '[Verse 1]\nOne')
    link.update.assert_called()
    with patch.object(form, '_validate_song', return_value=True), patch.object(form, 'save_song'):
        getattr(form, close)()
    link.finish.assert_called_once_with(restore=restore)
    assert form._preview_link is None and not form.is_interactive


def test_failed_setup_leaves_the_normal_form(settings, state):
    """If the interactive mode cannot be built, the form still works as OpenLP's own"""
    main_window = QtWidgets.QMainWindow()
    Registry().register('main_window', main_window)
    Registry().register('theme_manager', MagicMock())
    with patch('interactiveeditor.lib.editsongform.InteractiveEditorWidget', side_effect=RuntimeError):
        form = InteractiveEditSongForm(MagicMock(), main_window, MagicMock())
    _set_verses(form, [('v1', 'One')])
    form.show()
    form.on_verse_order_text_changed('')
    assert not form.is_interactive
    assert form.warning_label.text() == form.no_verse_order_entered_warning
    form.reject()


def test_backgrounds_are_saved_with_the_song(form):
    """They survive switching modes and editing in the verse list, and are saved with the number of the song"""
    song = form.song = MagicMock(id=5, title='Song')
    _set_verses(form, [('v1', 'One\n[--}{--]\nTwo'), ('c1', 'Three')])
    BackgroundStore().save('songs', 5, 'Song', [Part('v1', 'Two', 'color:#ff0000')])
    form._load_backgrounds(5, 'Song')
    form.on_mode_toggle()
    assert [part.background for part in form.interactive_editor.get_parts()] == [None, 'color:#ff0000', None]
    form.interactive_editor.refresh_slides()
    form.interactive_editor.set_slide_background(2, ONLY, 'color:#0000ff')
    form.on_mode_toggle()
    form.verse_list_widget.item(0, 0).setText('Zero\n[--}{--]\nOne\n[--}{--]\nTwo')
    with patch('openlp.plugins.songs.forms.editsongform.EditSongForm.save_song'):
        form.save_song()
    parts = [('v1', 'Zero'), ('v1', 'One'), ('v1', 'Two'), ('c1', 'Three')]
    assert BackgroundStore().load('songs', song.id, 'Song', parts) == [None, None, 'color:#ff0000', 'color:#0000ff']


def test_cancel_saves_no_backgrounds(form):
    form.song = MagicMock(id=5, title='Song')
    form.show()
    _to_interactive(form, '[Verse 1]\nOne')
    form.interactive_editor.set_slide_background(0, ONLY, 'color:#0000ff')
    form.reject()
    assert not BackgroundStore().path.exists()
    form.new_song()
    assert form._backgrounds == []


def test_first_size(form):
    """The first time it takes 90% of the screen, in the middle. After that it has the size it was left with"""
    form.show()
    form.on_mode_toggle()
    available = form.screen().availableGeometry()
    assert form.size().width() == pytest.approx(available.width() * .9, abs=2)
    assert form.size().height() == pytest.approx(available.height() * .9, abs=2)
    center = form.frameGeometry().center()
    assert abs(center.x() - available.center().x()) < 5 and abs(center.y() - available.center().y()) < 40
    form.resize(1000, 700)
    form.on_mode_toggle()
    form.on_mode_toggle()
    assert form.size() == QtCore.QSize(1000, 700)
