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
Tests for the interactive editor of custom slides.
"""
from unittest.mock import MagicMock

import pytest
from PyQt5 import QtCore, QtGui

from interactiveeditor.lib.customeditor import CustomEditorWidget
from interactiveeditor.lib.slideeditor import FORCED, OPTIONAL, SlideSplit

SPLIT = '\n[===]\n'


@pytest.fixture
def editor(settings):
    widget = CustomEditorWidget()
    yield widget
    widget.cleanup()
    widget.close()


def _put_cursor(editor, marked):
    """Set the text, with the cursor where the '|' is"""
    editor.text_edit.setPlainText(marked.replace('|', ''))
    cursor = editor.text_edit.textCursor()
    cursor.setPosition(marked.index('|'))
    editor.text_edit.setTextCursor(cursor)


def _marked(editor):
    """The text, with a '|' where the cursor is"""
    text, position = editor.text_edit.toPlainText(), editor.text_edit.textCursor().position()
    return text[:position] + '|' + text[position:]


@pytest.mark.parametrize('texts', [
    ['One'],
    ['One\ntwo', 'Three'],
    ['Title\n\nParagraph\n\n\nother', '\nstarts empty', 'ends empty\n'],
    ['', 'after an empty slide', '', ''],
    ['one\n[---]\ntwo', 'one\n\n[---]\n\ntwo'],
    ['{st}bold{/st} and {it}italic{/it}', '  indented  '],
    ['[Verse 1]\nnot a label here'],
    ['with [---] inside a line and [===] too'],
])
def test_round_trip(editor, texts):
    """Slides that are not edited are saved exactly as they were, with their empty lines"""
    editor.set_slides(texts)
    assert editor.get_slides() == texts


def test_unclosed_tag_stays_in_its_slide(editor):
    editor.set_slides(['{st}bold', 'normal'])
    assert editor.get_slides() == ['{st}bold{/st}', 'normal']


@pytest.mark.parametrize('text, slides', [
    ('[===]\nOne', ['One']), ('One\n[===]', ['One']), ('One\n[===]\n[===]\nTwo', ['One', 'Two']),
    ('[---]\nOne\n[---]', ['One']), ('One\n[===]\n[---]', ['One', '']), ('', [''])])
def test_splits_that_split_nothing(editor, text, slides):
    """A slide has at least a line, and an optional split is only kept between text"""
    editor.text_edit.setPlainText(text)
    assert editor.get_slides() == slides
    assert [slide.text for slide in editor.build_slides()] == slides


def test_formatted_split(editor):
    """Formatting applied to all text does not end up in the splits"""
    editor.set_slides(['One\n[---]\ntwo', 'Three'])
    editor.text_edit.selectAll()
    editor.toggle_formatting('st')
    assert editor.get_slides() == ['{st}One{/st}\n[---]\n{st}two{/st}', '{st}Three{/st}']


def test_find_splits(editor):
    """The splits are numbered by the slide after them; empty lines are none"""
    editor.text_edit.setPlainText('One\n\ntwo\n[===]\nThree\n[---]\nfour\n[===]\nFive')
    assert editor.text_edit.find_splits() == {
        3: SlideSplit(FORCED, 2), 5: SlideSplit(OPTIONAL, None), 7: SlideSplit(FORCED, 3)}


@pytest.mark.parametrize('before, after', [
    # At the end of a line the new slide starts below it, elsewhere at the line
    ('One|\ntwo', 'One\n[===]\n|two'),
    ('One\nt|wo', 'One\n[===]\nt|wo'),
    ('One|', 'One\n[===]\n|'),
    # Empty lines at the split are replaced, and others stay
    ('One\n|', 'One\n[===]\n|'),
    ('One\n\ntwo\n|\nthree', 'One\n\ntwo\n[===]\n|three'),
    # Other slides are never touched
    ('One|\n[===]\ntwo', 'One\n[===]\n|\n[===]\ntwo'),
    ('One\n[===]\n|', 'One\n[===]\n\n[===]\n|'),
    # An empty slide above the first line
    ('|One', '|\n[===]\nOne'),
    ('One\n[===]\n|two', 'One\n[===]\n|\n[===]\ntwo'),
    ('|', '\n[===]\n|'),
])
def test_insert_slide_split(editor, before, after):
    _put_cursor(editor, before)
    editor.insert_slide_split()
    assert _marked(editor) == after


@pytest.mark.parametrize('before, after', [
    ('One|\ntwo', 'One\n[---]\n|two'),
    ('One\nt|wo', 'One\n[---]\nt|wo'),
    ('One\n|', 'One\n[---]\n|'),
    # The space between paragraphs stays, for when the text fits on one slide
    ('One\n|\ntwo', 'One\n\n[---]\n|two'),
    ('One|\n[===]\ntwo', 'One\n[---]\n|\n[===]\ntwo'),
    # It would split nothing there
    ('|One', '|One'),
    ('One\n[===]\n|two', 'One\n[===]\n|two'),
    ('One\n[---]\n|two', 'One\n[---]\n|two'),
])
def test_insert_optional_split(editor, before, after):
    _put_cursor(editor, before)
    editor.insert_optional_split()
    assert _marked(editor) == after


def test_insert_is_one_undo_step(editor):
    _put_cursor(editor, 'One\n\n|two')
    editor.insert_slide_split()
    editor.text_edit.undo()
    assert editor.text_edit.toPlainText() == 'One\n\ntwo'


@pytest.mark.parametrize('before, key, after', [
    ('One\n[===]\n|two', QtCore.Qt.Key_Backspace, 'One\n|two'),
    ('One|\n[===]\ntwo', QtCore.Qt.Key_Delete, 'One|\ntwo'),
    ('One\n[===]\n|\n[===]\ntwo', QtCore.Qt.Key_Backspace, 'One\n|\n[===]\ntwo'),
    ('One\n[---]\n|two', QtCore.Qt.Key_Backspace, 'One\n|two'),
    ('One\n[=|==]\ntwo', QtCore.Qt.Key_X, 'One\n[===]\nx|two'),
    ('One\n[===|]\ntwo', QtCore.Qt.Key_Return, 'One\n[===]\n\n|two'),
    ('One\n[|===]', QtCore.Qt.Key_X, 'One\n[===]\nx|'),
    ('One|', QtCore.Qt.Key_X, 'Onex|'),
])
def test_keys_never_break_up_a_split(editor, qtbot, before, key, after):
    _put_cursor(editor, before)
    qtbot.keyClick(editor.text_edit, key)
    assert _marked(editor) == after


def test_paste_on_a_split(editor):
    _put_cursor(editor, 'One\n[=|==]\ntwo')
    data = QtCore.QMimeData()
    data.setText('{st}new{/st} ')
    editor.text_edit.insertFromMimeData(data)
    assert editor.get_slides() == ['One', '{st}new{/st} two']


def test_split_lines_are_hidden(editor):
    """The marker is drawn as a rule, so its text is transparent"""
    editor.text_edit.setPlainText('One\n[===]\ntwo')
    editor.text_edit.highlighter.rehighlight()
    ranges = editor.text_edit.document().findBlockByNumber(1).layout().formats()
    assert ranges and ranges[0].format.foreground().color().alpha() == 0


def _build(editor, text, pages):
    editor.text_edit.setPlainText(text)
    return [(slide.label, slide.blocks, slide.text, slide.overflows)
            for slide in editor.build_slides(lambda part: pages.get(part, [part.replace('\n', '<br>')]))]


def test_slides_keep_empty_lines(editor):
    assert _build(editor, 'One\n\ntwo\n[===]\n\n[===]\nThree', {}) == [
        ('1', [0, 1, 2], 'One\n\ntwo', False), ('2', [4], '', False), ('3', [6], 'Three', False)]


@pytest.mark.parametrize('pages, slides', [
    # The Renderer drops the empty lines around a page break
    (['a', 'b<br>c'], [([0, 1, 2], 'a'), ([3, 4, 5], 'b\nc')]),
    (['a', '<br>b<br>c'], [([0, 1], 'a'), ([2, 3, 4, 5], '\nb\nc')]),
    # Pages that do not match the lines: one slide
    (['a', 'b'], [([0, 1, 2, 3, 4, 5], 'a\n\n\nb\nc\n')]),
])
def test_page_break_at_empty_lines(editor, pages, slides):
    text = 'a\n\n\nb\nc\n'
    assert _build(editor, text, {text: pages}) == [('1', blocks, shown, True) for blocks, shown in slides]


def test_cursor_and_slides(editor):
    """The preview shows the slide the cursor is in, and clicking a slide goes to it"""
    editor.set_slides(['One\n\ntwo', 'Three'])
    editor.refresh_slides()
    assert [editor.slide_at(number) for number in range(5)] == [0, 0, 0, 0, 1]
    editor._on_slide_clicked(1)
    assert editor.text_edit.textCursor().block().text() == 'Three' and editor.current_slide_index() == 1


def test_rules_are_painted(editor):
    """Painting the rules works for all kinds of splits"""
    editor.text_edit.setPlainText('[===]\nOne\n[---]\ntwo\n[===]\n[===]')
    editor.resize(600, 300)
    assert not QtGui.QPixmap(editor.text_edit.grab()).isNull()


def test_preview_shows_the_slide_of_the_cursor(editor):
    """The display looks up a slide by its name before its position, so the names have to be the positions"""
    display = editor._preview_display = MagicMock()
    editor._is_preview_ready = True
    editor.set_slides(['One', 'Two', 'Three'])
    editor.refresh_slides()
    names = [slide['verse'] for slide in display.load_verses.call_args[0][0]]
    for index in range(3):
        editor._on_slide_clicked(index)
        editor._update_preview()
        shown = display.go_to_slide.call_args[0][0]
        assert names.index(str(shown)) == index
