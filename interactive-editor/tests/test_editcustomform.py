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
Tests for the interactive mode of the custom slides form.
"""
from unittest.mock import MagicMock, patch

import pytest
from PyQt5 import QtCore, QtWidgets

from interactiveeditor.lib.editcustomform import InteractiveEditCustomForm
from openlp.core.common.registry import Registry
from openlp.core.lib.theme import Theme
from openlp.plugins.custom.lib.customxmlhandler import CustomXML

SLIDES = ['Welcome\n\nCoffee {st}after{/st} the service', '', 'one\n[---]\ntwo']


def _xml(texts):
    xml = CustomXML()
    for number, text in enumerate(texts, 1):
        xml.add_verse_to_lyrics('custom', str(number), text)
    return str(xml.extract_xml(), 'utf-8')


def _saved(form):
    return [text for _attributes, text in CustomXML(form.manager.save_object.call_args[0][0].text).get_verses()]


@pytest.fixture
def form(settings, state):
    """The custom slides form, with the plugin active"""
    main_window = QtWidgets.QMainWindow()
    Registry().register('main_window', main_window)
    Registry().register('theme_manager', MagicMock(get_global_theme=Theme, get_theme_data=lambda name: Theme()))
    Registry().register('interactive_editor_plugin', MagicMock(is_active=MagicMock(return_value=True)))
    settings.extend_default_settings({'interactive_editor/interactive mode': False,
                                      'interactive_editor/custom interactive mode': False,
                                      'interactive_editor/custom window': QtCore.QByteArray(),
                                      'interactive_editor/custom split': QtCore.QByteArray(),
                                      'interactive_editor/text size': 150})
    edit_form = InteractiveEditCustomForm(MagicMock(), main_window, MagicMock())
    assert edit_form.has_interactive_mode
    yield edit_form
    edit_form.interactive_editor.cleanup()
    edit_form.close()


def _load(form, texts, preview=False):
    form.manager.get_object.return_value = MagicMock(title='Notices', credits='', theme_name='', text=_xml(texts))
    form.load_custom(1, preview)


def test_toggle_round_trip_and_choice_is_saved(form, settings):
    """The slides survive switching modes, and the mode is remembered apart from the song editor's"""
    _load(form, SLIDES)
    form.interactive_mode_button.click()
    assert form.is_interactive and form.interactive_mode_button.isChecked()
    assert settings.value('interactive_editor/custom interactive mode') is True
    assert settings.value('interactive_editor/interactive mode') is False
    form.classic_mode_button.click()
    assert not form.is_interactive and form._slide_texts() == SLIDES


def test_save_from_interactive_mode(form):
    """Saving without an edit writes the same slides, with their empty lines"""
    _load(form, SLIDES)
    form.on_mode_toggle()
    form.accept()
    assert _saved(form) == SLIDES
    assert not form.is_interactive


def test_save_an_edit(form):
    _load(form, ['One\n\ntwo'])
    form.on_mode_toggle()
    editor = form.interactive_editor
    editor.text_edit.moveCursor(editor.text_edit.textCursor().End)
    editor.insert_slide_split()
    editor.text_edit.insertPlainText('New')
    form.on_preview_button_clicked()
    assert _saved(form) == ['One\n\ntwo', 'New']


@pytest.mark.parametrize('typed, saved', [('', None), ('  ', None), ('Hello', ['Hello'])])
def test_new_custom_slides(form, typed, saved):
    """New slides need some text: OpenLP's own message says so"""
    form.load_custom(0)
    form.title_edit.setText('New')
    form.on_mode_toggle()
    form.interactive_editor.text_edit.setPlainText(typed)
    with patch('openlp.plugins.custom.forms.editcustomform.critical_error_message_box') as mocked_error:
        assert bool(form.save_custom()) is bool(saved)
    assert mocked_error.called is not bool(saved)
    if saved:
        assert _saved(form) == saved


def test_a_single_empty_slide_is_kept(form):
    """An empty slide that was there already can be saved"""
    _load(form, [''])
    form.on_mode_toggle()
    assert form.save_custom() and _saved(form) == ['']


def test_slides_the_editor_would_change_stay_in_the_list(form):
    """A slide with a line that would split it is left to OpenLP's list"""
    _load(form, ['One\n[===]\ntwo'])
    with patch('interactiveeditor.lib.editorform.critical_error_message_box') as mocked_error:
        form.interactive_mode_button.click()
    mocked_error.assert_called_once()
    assert not form.is_interactive and form.classic_mode_button.isChecked()
    assert form._slide_texts() == ['One\n[===]\ntwo']


def test_reopens_in_interactive_mode(form, settings, qtbot):
    settings.setValue('interactive_editor/custom interactive mode', True)
    _load(form, SLIDES)
    form.show()
    qtbot.waitUntil(lambda: form.is_interactive)
    assert form.editor_toolbar.isVisible() and not form.slide_list_view.isVisible()
    assert form.interactive_editor.get_slides() == SLIDES


def test_inactive_plugin(form, settings):
    """With the plugin inactive the form is OpenLP's own"""
    settings.setValue('interactive_editor/custom interactive mode', True)
    Registry().get('interactive_editor_plugin').is_active.return_value = False
    form.show()
    QtWidgets.QApplication.processEvents()
    assert not form.is_interactive and not form.mode_switch.isVisible() and form.slide_list_view.isVisible()


@pytest.mark.parametrize('close, restore', [('reject', True), ('close', True), ('accept', False)])
def test_closing_ends_the_preview_link(form, close, restore):
    """However the form is closed, only a saved edit stays in Preview"""
    _load(form, SLIDES)
    link = form._preview_link = MagicMock()
    form.show()
    form.on_mode_toggle()
    form.interactive_editor.refresh_slides()
    assert link.update.call_args[0][0] == SLIDES
    getattr(form, close)()
    link.finish.assert_called_once_with(restore=restore)
    assert form._preview_link is None and not form.is_interactive


@pytest.mark.parametrize('preview', [True, False])
def test_link_only_when_opened_from_preview(form, preview):
    Registry().register('preview_controller', MagicMock(is_live=False))
    _load(form, SLIDES, preview)
    assert (form._preview_link is not None) is preview


def test_failed_setup_leaves_the_normal_form(settings, state):
    """If the interactive mode cannot be built, the form still works as OpenLP's own"""
    main_window = QtWidgets.QMainWindow()
    with patch('interactiveeditor.lib.editcustomform.CustomEditorWidget', side_effect=RuntimeError):
        form = InteractiveEditCustomForm(MagicMock(), main_window, MagicMock())
    _load(form, SLIDES, True)
    form.show()
    assert not form.has_interactive_mode and form.slide_list_view.isVisible()
    form.accept()
    assert _saved(form) == SLIDES


def test_backgrounds_are_saved_with_the_slides(form):
    _load(form, SLIDES)
    form.custom_slide.id = 1
    form.on_mode_toggle()
    form.interactive_editor.refresh_slides()
    form.interactive_editor.set_slide_background(1, 'only', 'color:#0000ff')
    assert form.save_custom()
    _load(form, SLIDES)
    form.on_mode_toggle()
    form.on_mode_toggle()
    assert [part.background for part in form.interactive_editor.get_parts()] == [None, 'color:#0000ff', None]
