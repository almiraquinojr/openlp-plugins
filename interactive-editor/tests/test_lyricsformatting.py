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
Tests for showing formatting tags as styling in the interactive song editor.
"""
import pytest

from PyQt5 import QtGui, QtWidgets

from interactiveeditor.lib.lyricsformatting import applied_tags, char_format_for, insert_tagged_text, \
    paired_tags, tagged_text, tags_of, toggle_tag


@pytest.fixture
def edit(settings):
    """A plain text edit like the interactive editor's"""
    widget = QtWidgets.QPlainTextEdit()
    yield widget
    widget.close()


def _load(edit, text):
    """Load tagged lyrics into the edit the way the interactive editor does"""
    edit.setPlainText('')
    insert_tagged_text(QtGui.QTextCursor(edit.document()), text)


def _select(edit, start, end):
    cursor = edit.textCursor()
    cursor.setPosition(start)
    cursor.setPosition(end, QtGui.QTextCursor.MoveMode.KeepAnchor)
    edit.setTextCursor(cursor)


def _format_at(edit, position):
    """The character format of the character at ``position``"""
    cursor = QtGui.QTextCursor(edit.document())
    cursor.setPosition(position + 1)
    return cursor.charFormat()


@pytest.mark.parametrize('text', [
    'Amazing {st}grace{/st} how {it}sweet{/it}',
    '{r}Red {st}and bold{/st}{/r} plain',
    '{st}Line one\nline two{/st}',
    'No tags at all',
    'Unknown {zz}stays{/zz} as text',
])
def test_round_trip_keeps_tags(edit, text):
    """Test that tagged lyrics survive being shown as styling and read back"""
    # WHEN: Tagged text is loaded and read back
    _load(edit, text)
    result = tagged_text(edit.document())

    # THEN: The same tags come back (closed and reopened per line, which renders the same)
    expected = text.replace('{st}Line one\nline two{/st}', '{st}Line one{/st}\n{st}line two{/st}')
    assert result == expected


def test_tags_are_not_visible_as_text(edit):
    """Test that the tags themselves do not appear in the editor"""
    # WHEN: Tagged text is loaded
    _load(edit, 'Amazing {st}grace{/st}')

    # THEN: Only the words are in the editor, and 'grace' carries the bold tag
    assert edit.toPlainText() == 'Amazing grace'
    assert tags_of(_format_at(edit, 8)) == ['st']
    assert tags_of(_format_at(edit, 0)) == []


def test_every_paired_tag_has_a_visible_style(edit):
    """Test that each built-in tag that wraps text looks different from plain text (Paragraph has no inline look)"""
    # GIVEN: The built-in paired tags, except Paragraph which only affects layout
    tags = {code: tag for code, tag in paired_tags().items() if code != 'p'}
    plain = QtGui.QTextCharFormat()

    for code in tags:
        # WHEN: The format for one tag is built
        char_format = char_format_for([code])

        # THEN: It differs visibly from plain text
        visible = (char_format.fontWeight() != plain.fontWeight() or char_format.fontItalic()
                   or char_format.fontUnderline() or char_format.fontStrikeOut()
                   or char_format.verticalAlignment() != plain.verticalAlignment()
                   or char_format.fontCapitalization() != plain.fontCapitalization()
                   or char_format.hasProperty(QtGui.QTextFormat.Property.ForegroundBrush)
                   or char_format.hasProperty(QtGui.QTextFormat.Property.FontSizeAdjustment))
        assert visible, 'Tag {code} has no visible style'.format(code=code)


def test_styles_match_tags(edit):
    """Test the specific look of bold, italic, red, superscript, underline and uppercase"""
    assert char_format_for(['st']).fontWeight() == QtGui.QFont.Weight.Bold
    assert char_format_for(['it']).fontItalic() is True
    assert char_format_for(['r']).foreground().color() == QtGui.QColor('red')
    assert char_format_for(['su']).verticalAlignment() == QtGui.QTextCharFormat.VerticalAlignment.AlignSuperScript
    assert char_format_for(['u']).fontUnderline() is True
    assert char_format_for(['uc']).fontCapitalization() == QtGui.QFont.Capitalization.AllUppercase
    # A user's own tag that is faded and smaller
    tags = {'faded': {'start html': '<span style="opacity: 0.60; font-size: 80%;">'}}
    preview = char_format_for(['faded'], tags)
    assert preview.foreground().color().alphaF() == pytest.approx(0.6, abs=0.01)
    assert preview.property(QtGui.QTextFormat.Property.FontSizeAdjustment) == -1


def test_toggle_applies_tag_to_selection(edit):
    """Test that applying bold to a selection styles it and saves it as a bold tag"""
    # GIVEN: Plain lyrics with 'grace' selected
    _load(edit, 'Amazing grace')
    _select(edit, 8, 13)

    # WHEN: Bold is toggled
    toggle_tag(edit, 'st')

    # THEN: The word is bold and saved with the tag, with no tag text in the editor
    assert edit.toPlainText() == 'Amazing grace'
    assert tagged_text(edit.document()) == 'Amazing {st}grace{/st}'
    assert _format_at(edit, 8).fontWeight() == QtGui.QFont.Weight.Bold


def test_toggle_again_removes_tag(edit):
    """Test that applying bold again to bold text removes it instead of adding another tag"""
    # GIVEN: A bold word that is selected
    _load(edit, 'Amazing {st}grace{/st}')
    _select(edit, 8, 13)

    # WHEN: Bold is toggled
    toggle_tag(edit, 'st')

    # THEN: The tag is gone
    assert tagged_text(edit.document()) == 'Amazing grace'
    assert _format_at(edit, 8).fontWeight() != QtGui.QFont.Weight.Bold


def test_toggle_partially_tagged_selection_applies_to_all(edit):
    """Test that a selection only partly bold becomes fully bold, without nesting a second tag"""
    # GIVEN: 'Amazing grace' where only 'grace' is bold, all selected
    _load(edit, 'Amazing {st}grace{/st}')
    _select(edit, 0, 13)

    # WHEN: Bold is toggled
    toggle_tag(edit, 'st')

    # THEN: The whole line is bold with a single tag
    assert tagged_text(edit.document()) == '{st}Amazing grace{/st}'


def test_toggle_keeps_other_tags(edit):
    """Test that removing bold leaves colour on the same text"""
    # GIVEN: Red bold text, selected
    _load(edit, '{r}{st}grace{/st}{/r}')
    _select(edit, 0, 5)

    # WHEN: Bold is toggled off
    toggle_tag(edit, 'st')

    # THEN: The text is still red
    assert tagged_text(edit.document()) == '{r}grace{/r}'
    assert _format_at(edit, 0).foreground().color() == QtGui.QColor('red')


def test_toggle_without_selection_affects_next_typing(edit):
    """Test that with no selection, bold applies to the text typed next"""
    # GIVEN: A cursor at the end of a line
    _load(edit, 'Amazing ')
    edit.moveCursor(QtGui.QTextCursor.MoveOperation.End)

    # WHEN: Bold is toggled and a word typed
    toggle_tag(edit, 'st')
    edit.insertPlainText('grace')

    # THEN: The typed word is bold
    assert tagged_text(edit.document()) == 'Amazing {st}grace{/st}'


def test_tagged_text_of_a_range(edit):
    """Test that part of the document can be read back with its tags"""
    # GIVEN: Two lines with formatting
    _load(edit, 'One {st}bold{/st}\n{it}Two{/it}')

    # WHEN: Only the second line is read
    result = tagged_text(edit.document(), 9, 12)

    # THEN: It keeps its tag
    assert result == '{it}Two{/it}'


def test_applied_tags_of_selection(edit):
    """Test that only tags covering the whole selection count as applied"""
    # GIVEN: Red text where only 'grace' is also bold
    _load(edit, '{r}Amazing {st}grace{/st}{/r}')

    # WHEN / THEN: Selecting 'grace' gives red and bold, selecting everything only red
    _select(edit, 8, 13)
    assert applied_tags(edit) == {'r', 'st'}
    _select(edit, 0, 13)
    assert applied_tags(edit) == {'r'}


def test_applied_tags_without_selection(edit):
    """Test that with no selection the tags in effect for the next typing count as applied"""
    # GIVEN: An empty edit where italic was switched on
    _load(edit, '')
    toggle_tag(edit, 'it')

    # THEN: Italic is applied
    assert applied_tags(edit) == {'it'}
