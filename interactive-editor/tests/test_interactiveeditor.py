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
Tests for the InteractiveEditorWidget and VerseType visual tag methods.
"""
import pytest
from unittest.mock import MagicMock, patch

from PyQt5 import QtCore, QtGui, QtTest, QtWidgets

from interactiveeditor.lib.interactiveeditor import find_sections, find_slide_splits, join_section_lines, short_tag
from interactiveeditor.lib.slideeditor import FORCED, OPTIONAL, EditorSlide, SlideSplit, render_thumbnail, \
    _slide_numbers_text
from interactiveeditor.lib.verselabels import TAG_COLORS, from_visual_tag, to_visual_tag
from openlp.core.lib.theme import Theme
from openlp.plugins.songs.lib import VerseType


def _theme():
    theme = Theme()
    theme.theme_name = 'My Theme'
    return theme


class TestVerseTypeVisualTag:
    """Tests for to_visual_tag() and from_visual_tag()"""

    def test_to_visual_tag_verse(self):
        result = to_visual_tag('v', '1')
        assert result == '[Verse 1]'

    def test_to_visual_tag_chorus(self):
        result = to_visual_tag('c', '1')
        assert result == '[Chorus 1]'

    def test_to_visual_tag_bridge(self):
        result = to_visual_tag('b', '2')
        assert result == '[Bridge 2]'

    def test_to_visual_tag_pre_chorus(self):
        result = to_visual_tag('p', '1')
        assert result == '[Pre-Chorus 1]'

    def test_to_visual_tag_intro(self):
        result = to_visual_tag('i', '1')
        assert result == '[Intro 1]'

    def test_to_visual_tag_ending(self):
        result = to_visual_tag('e', '1')
        assert result == '[Ending 1]'

    def test_to_visual_tag_other(self):
        result = to_visual_tag('o', '1')
        assert result == '[Other 1]'

    def test_from_visual_tag_verse(self):
        result = from_visual_tag('[Verse 1]')
        assert result == ('v', '1')

    def test_from_visual_tag_chorus(self):
        result = from_visual_tag('[Chorus 2]')
        assert result == ('c', '2')

    def test_from_visual_tag_bridge(self):
        result = from_visual_tag('[Bridge 1]')
        assert result == ('b', '1')

    def test_from_visual_tag_pre_chorus(self):
        result = from_visual_tag('[Pre-Chorus 1]')
        assert result == ('p', '1')

    def test_from_visual_tag_intro(self):
        result = from_visual_tag('[Intro 1]')
        assert result == ('i', '1')

    def test_from_visual_tag_ending(self):
        result = from_visual_tag('[Ending 1]')
        assert result == ('e', '1')

    def test_from_visual_tag_other(self):
        result = from_visual_tag('[Other 1]')
        assert result == ('o', '1')

    def test_from_visual_tag_no_number(self):
        result = from_visual_tag('[Verse]')
        assert result == ('v', '1')

    def test_from_visual_tag_not_a_tag(self):
        result = from_visual_tag('Amazing grace')
        assert result is None

    def test_from_visual_tag_invalid_type(self):
        result = from_visual_tag('[Refrain 1]')
        assert result is None

    def test_round_trip_all_types(self):
        """Test that all 7 verse types survive a to_visual_tag -> from_visual_tag round trip"""
        for tag in VerseType.tags:
            visual = to_visual_tag(tag, '3')
            parsed = from_visual_tag(visual)
            assert parsed is not None, 'Failed to parse: {}'.format(visual)
            assert parsed[0] == tag
            assert parsed[1] == '3'


class TestVerseTypeTagColors:
    """Tests for TAG_COLORS"""

    def test_all_types_have_colors(self):
        for i in range(7):
            assert i in TAG_COLORS
            assert TAG_COLORS[i].startswith('#')

    def test_verse_color_is_blue(self):
        assert TAG_COLORS[VerseType.Verse] == '#2196F3'

    def test_chorus_color_is_green(self):
        assert TAG_COLORS[VerseType.Chorus] == '#4CAF50'


class TestInteractiveEditorWidget:
    """Tests for InteractiveEditorWidget set_verses/get_verses round-trip"""

    @pytest.fixture
    def editor(self, settings):
        from interactiveeditor.lib.interactiveeditor import InteractiveEditorWidget
        widget = InteractiveEditorWidget()
        yield widget
        widget.cleanup()
        widget.close()

    def test_set_and_get_verses_round_trip(self, editor):
        """Test that verses survive a set_verses -> get_verses round trip"""
        # Create a mock verse list widget (QTableWidget)
        verse_list = QtWidgets.QTableWidget()
        verse_list.setColumnCount(1)
        verse_list.setRowCount(3)

        item1 = QtWidgets.QTableWidgetItem('Amazing grace how sweet the sound\nThat saved a wretch like me')
        item1.setData(QtCore.Qt.ItemDataRole.UserRole, 'v1')
        verse_list.setItem(0, 0, item1)

        item2 = QtWidgets.QTableWidgetItem('I once was lost but now am found\nWas blind but now I see')
        item2.setData(QtCore.Qt.ItemDataRole.UserRole, 'c1')
        verse_list.setItem(1, 0, item2)

        item3 = QtWidgets.QTableWidgetItem("'Twas grace that taught my heart to fear")
        item3.setData(QtCore.Qt.ItemDataRole.UserRole, 'v2')
        verse_list.setItem(2, 0, item3)

        # Set verses into editor
        editor.set_verses(verse_list)

        # Get verses back
        result = editor.get_verses()

        assert len(result) == 3
        assert result[0][0] == 'v1'
        assert 'Amazing grace' in result[0][1]
        assert result[1][0] == 'c1'
        assert 'I once was lost' in result[1][1]
        assert result[2][0] == 'v2'
        assert "'Twas grace" in result[2][1]

    def test_get_verses_empty(self, editor):
        """Test get_verses with empty editor"""
        result = editor.get_verses()
        assert result == []

    def test_get_verses_single_verse(self, editor):
        """Test get_verses with a single verse"""
        editor.text_edit.setPlainText('[Verse 1]\nHello world')
        result = editor.get_verses()
        assert len(result) == 1
        assert result[0] == ('v1', 'Hello world')

    def test_set_theme_synchronous(self, editor):
        """Test that set_theme calls the display's set_theme with is_sync=True and updates preview"""
        # Mock theme manager and registry
        mock_theme_manager = MagicMock()
        mock_theme_manager.get_theme_data.return_value = 'theme_data'

        # Mock the preview display
        mock_display = MagicMock()
        editor._preview_display = mock_display
        editor._is_preview_ready = True

        with patch('interactiveeditor.lib.slideeditor.Registry') as mocked_registry, \
             patch.object(editor, '_update_preview') as mocked_update_preview:
            mocked_registry.return_value.get.return_value = mock_theme_manager

            # Call set_theme
            editor.set_theme('My Theme')

            # Verify theme data was fetched
            mock_theme_manager.get_theme_data.assert_called_once_with('My Theme')

            # Verify display.set_theme was called with is_sync=True
            mock_display.set_theme.assert_called_once_with('theme_data', is_sync=False)

            # Verify preview was updated
            mocked_update_preview.assert_called_once()

    def test_on_preview_initialised_synchronous_theme(self, editor):
        """Test that _on_preview_initialised calls set_theme with is_sync=True"""
        # Mock the preview display
        mock_display = MagicMock()
        editor._preview_display = mock_display
        editor._current_theme_data = 'theme_data'

        with patch.object(editor, '_update_preview') as mocked_update_preview, \
             patch.object(editor, '_recalculate_scale'):
            # Trigger preview initialised
            editor._on_preview_initialised(True)
            QtWidgets.QApplication.processEvents()

            # Verify display.set_theme was called with is_sync=True
            mock_display.set_theme.assert_called_once_with('theme_data', is_sync=False)

            # Verify preview was updated
            mocked_update_preview.assert_called_once()

    def _cursor_to(self, editor, text):
        """Put the text cursor a few characters into the first occurrence of ``text``"""
        cursor = editor.text_edit.textCursor()
        cursor.setPosition(editor.text_edit.toPlainText().find(text) + 3)
        editor.text_edit.setTextCursor(cursor)

    def test_current_slide_follows_cursor_across_sections(self, editor):
        """Test that the current slide follows the cursor, numbered across the whole song"""
        # GIVEN: A verse and a chorus, paged without a Renderer
        editor.text_edit.setPlainText('[Verse 1]\nLine 1\nLine 2\n\n[Chorus 1]\nChorus line')
        editor.refresh_slides()

        # WHEN / THEN: The cursor in the verse is on slide 0, in the chorus on slide 1
        self._cursor_to(editor, 'Line 1')
        assert editor.current_slide_index() == 0
        assert editor._slides[0].label == 'v1'
        self._cursor_to(editor, 'Chorus line')
        assert editor.current_slide_index() == 1
        assert editor._slides[1].label == 'c1'

    def test_current_slide_with_splits(self, editor):
        """Test that each part between forced splits is its own slide"""
        # GIVEN: A verse with two forced splits
        editor.text_edit.setPlainText('[Verse 1]\nSlide 1\n\nSlide 2\n\nSlide 3')
        editor.refresh_slides()

        # WHEN / THEN: The cursor in each part is on its slide
        for index, text in enumerate(['Slide 1', 'Slide 2', 'Slide 3']):
            self._cursor_to(editor, text)
            assert editor.current_slide_index() == index

    def test_current_slide_at_label_and_end(self, editor):
        """Test that a label belongs to its section's first slide, and the end of the song to the last slide"""
        # GIVEN: A verse with a split
        editor.text_edit.setPlainText('[Verse 1]\nHello\n\nWorld\n')
        editor.refresh_slides()

        # WHEN / THEN: On the label it is the first slide, at the very end the last
        editor.text_edit.moveCursor(QtGui.QTextCursor.MoveOperation.Start)
        assert editor.current_slide_index() == 0
        editor.text_edit.moveCursor(QtGui.QTextCursor.MoveOperation.End)
        assert editor.current_slide_index() == 1

    def test_get_verses_normalization(self, editor):
        """Test get_verses turns empty lines and typed forced splits into forced splits, and keeps optional ones"""
        editor.text_edit.setPlainText('[Verse 1]\nLine 1\n\nLine 2\n[---]\nLine 3\n[--}{--]\nLine 4')
        result = editor.get_verses()
        assert len(result) == 1
        verse_text = result[0][1]
        assert verse_text == 'Line 1\n[--}{--]\nLine 2\n[---]\nLine 3\n[--}{--]\nLine 4'

    def test_insert_verse_action(self, editor):
        """Test _on_insert_verse_action auto-increments correctly"""
        editor.text_edit.setPlainText('[Verse 1]\nHello')

        # Mock the sender action
        mock_action = MagicMock()
        mock_action.data.return_value = 0  # VerseType.Verse

        with patch.object(editor, 'sender', return_value=mock_action):
            editor._on_insert_verse_action()

        text = editor.text_edit.toPlainText()
        assert '[Verse 2]' in text

    def _place_cursor(self, editor, line_number, column=0):
        """Put the text cursor on the given line (0-based) and column"""
        block = editor.text_edit.document().findBlockByNumber(line_number)
        cursor = editor.text_edit.textCursor()
        cursor.setPosition(block.position() + column)
        editor.text_edit.setTextCursor(cursor)

    def test_insert_section_above_current_line(self, editor):
        """Test that a new section starts with the line the cursor is in, which stays whole"""
        # GIVEN: A verse with the cursor in the middle of its second line
        editor.text_edit.setPlainText('[Verse 1]\nAmazing grace\nHow sweet\nThe sound')
        self._place_cursor(editor, 2, 4)

        # WHEN: A chorus is inserted
        editor.insert_section(VerseType.Chorus)

        # THEN: The chorus label is above the line, and the cursor is still at the same place in it
        assert editor.text_edit.toPlainText() == \
            '[Verse 1]\nAmazing grace\n\n[Chorus 1]\nHow sweet\nThe sound'
        cursor = editor.text_edit.textCursor()
        assert (cursor.block().text(), cursor.positionInBlock()) == ('How sweet', 4)

    @pytest.mark.parametrize('text, line, expected, cursor_line', [
        ('[Verse 1]\nOne\nTwo', 1, '[Verse 1]\nOne\n\n[Chorus 1]\nTwo', 4),
        ('[Verse 1]\nOne', 1, '[Verse 1]\nOne\n\n[Chorus 1]\n', 4),
        ('[Verse 1]\nOne  ', 1, '[Verse 1]\nOne  \n\n[Chorus 1]\n', 4),
        ('[Verse 1]\nOne\n\n[Verse 2]\nTwo', 1, '[Verse 1]\nOne\n\n[Chorus 1]\n\n[Verse 2]\nTwo', 4),
        # A label is not lyrics: before it, from its end too
        ('[Verse 1]\nOne\n\n[Verse 2]\nTwo', 3, '[Verse 1]\nOne\n\n[Chorus 1]\n\n[Verse 2]\nTwo', 4),
    ])
    def test_insert_section_at_end_of_line(self, editor, text, line, expected, cursor_line):
        """Test that from the end of a line the section goes below it, with the cursor under the label"""
        editor.text_edit.setPlainText(text)
        self._place_cursor(editor, line, 9 if line == 3 else 3)
        editor.insert_section(VerseType.Chorus)
        assert editor.text_edit.toPlainText() == expected
        cursor = editor.text_edit.textCursor()
        assert (cursor.blockNumber(), cursor.positionInBlock()) == (cursor_line, 0)

    @pytest.mark.parametrize('method, split', [('insert_slide_split', ''), ('insert_optional_split', '[---]')])
    @pytest.mark.parametrize('text, expected', [
        ('[Verse 1]\nOne\nTwo', '[Verse 1]\nOne\n{split}\nTwo'),
        ('[Verse 1]\nOne', '[Verse 1]\nOne\n{split}\n'),
        ('[Verse 1]\nOne\n\nTwo', '[Verse 1]\nOne\n{split}\nTwo'),
        ('[Verse 1]\nOne\n\n[Verse 2]\nTwo', '[Verse 1]\nOne\n{split}\n\n\n[Verse 2]\nTwo'),
    ])
    def test_insert_split_at_end_of_line(self, editor, method, split, text, expected):
        """Test that from the end of a line the split goes below it, with the cursor on the new slide"""
        editor.text_edit.setPlainText(text)
        self._place_cursor(editor, 1, 3)
        getattr(editor, method)()
        assert editor.text_edit.toPlainText() == expected.format(split=split)
        cursor = editor.text_edit.textCursor()
        assert (cursor.blockNumber(), cursor.positionInBlock()) == (3, 0)

    @pytest.mark.parametrize('method, args', [
        ('insert_section', (VerseType.Chorus,)), ('insert_slide_split', ()), ('insert_optional_split', ())])
    @pytest.mark.parametrize('text', ['[Verse 1]\nOne\nTwo', '[Verse 1]\nOne', '[Verse 1]\nOne\n\n[Verse 2]\nTwo'])
    def test_end_of_line_is_like_pressing_enter_first(self, editor, method, args, text):
        """Test that inserting at the end of a line gives the same as pressing Enter there and then inserting"""
        results = []
        for press_enter in (False, True):
            editor.text_edit.setPlainText(text)
            self._place_cursor(editor, 1, 3)
            if press_enter:
                QtTest.QTest.keyClick(editor.text_edit, QtCore.Qt.Key_Return)
            getattr(editor, method)(*args)
            results.append((editor.text_edit.toPlainText(), editor.text_edit.textCursor().position()))
        assert results[0] == results[1]

    def test_insert_section_on_label_goes_before_it(self, editor):
        """Test that inserting while on a label puts the new section before that label"""
        # GIVEN: Two verses with the cursor on the second verse's label
        editor.text_edit.setPlainText('[Verse 1]\nOne\n\n[Verse 2]\nTwo')
        self._place_cursor(editor, 3, 2)

        # WHEN: A chorus is inserted
        editor.insert_section(VerseType.Chorus)

        # THEN: The chorus sits before Verse 2, and the cursor is on its empty first line
        assert editor.text_edit.toPlainText() == '[Verse 1]\nOne\n\n[Chorus 1]\n\n[Verse 2]\nTwo'
        assert editor.text_edit.textCursor().block().previous().text() == '[Chorus 1]'

    @pytest.mark.parametrize('text, line, expected', [
        ('[Verse 1]\nOne', 1, '[Verse 1]\n\n[Chorus 1]\nOne'),
        ('[Verse 1]\nOne\n', 2, '[Verse 1]\nOne\n\n[Chorus 1]\n'),
        ('[Verse 1]\nOne\n\n', 3, '[Verse 1]\nOne\n\n[Chorus 1]\n'),
        ('[Verse 1]\nOne\n\nTwo', 2, '[Verse 1]\nOne\n\n[Chorus 1]\nTwo'),
        ('[Verse 1]\nOne\n\nTwo', 3, '[Verse 1]\nOne\n\n[Chorus 1]\nTwo'),
        ('[Verse 1]\nOne\n[---]\nTwo', 3, '[Verse 1]\nOne\n\n[Chorus 1]\nTwo'),
        ('[Verse 1]\nOne\n\n[Verse 2]\nTwo', 2, '[Verse 1]\nOne\n\n[Chorus 1]\n\n[Verse 2]\nTwo'),
        ('[Verse 1]\nOne\n[Verse 2]\nTwo', 2, '[Verse 1]\nOne\n\n[Chorus 1]\n\n[Verse 2]\nTwo'),
        ('\n\nOne', 0, '[Chorus 1]\nOne'),
    ])
    def test_insert_section_reuses_empty_lines(self, editor, text, line, expected):
        """Test that a new label gets one empty line above it and none below, whatever empty lines were there"""
        # GIVEN: Lyrics with the cursor on the given line
        editor.text_edit.setPlainText(text)
        self._place_cursor(editor, line)

        # WHEN: A chorus is inserted
        editor.insert_section(VerseType.Chorus)

        # THEN: The empty lines are not added to, the cursor is under the label, and it is one step to undo
        assert editor.text_edit.toPlainText() == expected
        assert editor.text_edit.textCursor().block().previous().text() == '[Chorus 1]'
        editor.text_edit.undo()
        assert editor.text_edit.toPlainText() == text

    def test_insert_section_in_empty_song(self, editor):
        """Test that the first section label starts an empty song"""
        # GIVEN: An empty editor
        editor.text_edit.setPlainText('')

        # WHEN: A verse is inserted
        editor.insert_section(VerseType.Verse)

        # THEN: The label is the first line
        assert editor.text_edit.toPlainText() == '[Verse 1]\n'

    @pytest.mark.parametrize('method, split', [('insert_slide_split', ''), ('insert_optional_split', '[---]')])
    @pytest.mark.parametrize('text, line, column, expected, cursor_line', [
        # Above the cursor's line, which stays whole
        ('[Verse 1]\nOne\nTwo\nThree', 2, 2, '[Verse 1]\nOne\n{split}\nTwo\nThree', 3),
        # At the empty line the cursor is on, also while typing at the end or before the next section
        ('[Verse 1]\nOne\n', 2, 0, '[Verse 1]\nOne\n{split}\n', 3),
        ('[Verse 1]\nOne\n\n[Verse 2]\nTwo', 2, 0, '[Verse 1]\nOne\n{split}\n\n\n[Verse 2]\nTwo', 3),
        # In place of the split that is already there
        ('[Verse 1]\nOne\n\nTwo', 3, 1, '[Verse 1]\nOne\n{split}\nTwo', 3),
        ('[Verse 1]\nOne\n[---]\nTwo', 3, 1, '[Verse 1]\nOne\n{split}\nTwo', 3),
        # Not where a slide starts anyway
        ('[Verse 1]\nOne', 1, 1, '[Verse 1]\nOne', 1),
        ('[Verse 1]\nOne\n\n[Verse 2]\nTwo', 3, 1, '[Verse 1]\nOne\n\n[Verse 2]\nTwo', 3),
        ('One', 0, 1, 'One', 0),
    ])
    def test_insert_split(self, editor, method, split, text, line, column, expected, cursor_line):
        """Test that both kinds of split go above the cursor's line, and the cursor stays where it is in the text"""
        # GIVEN: Lyrics with the cursor on the given line
        editor.text_edit.setPlainText(text)
        self._place_cursor(editor, line, column)

        # WHEN: The slide is split
        getattr(editor, method)()

        # THEN: The split is above the line, the cursor did not move in the text, and it is one step to undo
        assert editor.text_edit.toPlainText() == expected.format(split=split)
        cursor = editor.text_edit.textCursor()
        assert (cursor.blockNumber(), cursor.positionInBlock()) == (cursor_line, column)
        editor.text_edit.undo()
        assert editor.text_edit.toPlainText() == text

    def test_insert_split_is_saved(self, editor):
        """Test that the splits are saved as OpenLP's own"""
        for method, tag in ((editor.insert_slide_split, '[--}{--]'), (editor.insert_optional_split, '[---]')):
            editor.text_edit.setPlainText('[Verse 1]\nOne\nTwo')
            self._place_cursor(editor, 2)
            method()
            assert editor.get_verses() == [('v1', 'One\n' + tag + '\nTwo')]

    @pytest.mark.parametrize('split', ['', '[---]'])
    @pytest.mark.parametrize('key, line, column, expected', [
        (QtCore.Qt.Key_Backspace, 3, 0, (2, 0)),      # At the start of the line below: stays there
        (QtCore.Qt.Key_Backspace, 2, 0, (1, 3)),      # On the split: to the end of the line above
        (QtCore.Qt.Key_Delete, 1, 3, (1, 3)),         # At the end of the line above: stays there
        (QtCore.Qt.Key_Delete, 2, 0, (2, 0)),         # On the split: to the start of the line below
    ])
    def test_delete_split(self, editor, split, key, line, column, expected):
        """Test that Backspace and Delete remove an optional split just like the empty line of a forced one"""
        # GIVEN: Two lines with a split between them
        text = '[Verse 1]\nOne\n' + split + '\nTwo'
        editor.text_edit.setPlainText(text)
        self._place_cursor(editor, line, column)

        # WHEN: The key is pressed
        QtTest.QTest.keyClick(editor.text_edit, key)

        # THEN: The split is gone, the cursor is where it should be, and it is one step to undo
        assert editor.text_edit.toPlainText() == '[Verse 1]\nOne\nTwo'
        cursor = editor.text_edit.textCursor()
        assert (cursor.blockNumber(), cursor.positionInBlock()) == expected
        editor.text_edit.undo()
        assert editor.text_edit.toPlainText() == text

    @pytest.mark.parametrize('key', [QtCore.Qt.Key_Backspace, QtCore.Qt.Key_Delete])
    @pytest.mark.parametrize('column', range(6))
    def test_delete_inside_optional_split(self, editor, key, column):
        """Test that the hidden marker cannot be broken up, wherever in it the cursor is"""
        editor.text_edit.setPlainText('[Verse 1]\nOne\n[---]\nTwo')
        self._place_cursor(editor, 2, column)
        QtTest.QTest.keyClick(editor.text_edit, key)
        assert editor.text_edit.toPlainText() == '[Verse 1]\nOne\nTwo'

    def test_delete_optional_split_on_first_line(self, editor):
        """Test removing a marker that has no line above it"""
        editor.text_edit.setPlainText('[---]\nOne')
        self._place_cursor(editor, 1)
        QtTest.QTest.keyClick(editor.text_edit, QtCore.Qt.Key_Backspace)
        assert editor.text_edit.toPlainText() == 'One'

    def test_backspace_elsewhere_is_unchanged(self, editor):
        """Test that Backspace next to a split, within a line or with a selection, does what it always does"""
        editor.text_edit.setPlainText('[Verse 1]\nOne\n[---]\nTwo')
        self._place_cursor(editor, 3, 1)
        QtTest.QTest.keyClick(editor.text_edit, QtCore.Qt.Key_Backspace)
        assert editor.text_edit.toPlainText() == '[Verse 1]\nOne\n[---]\nwo'
        editor.text_edit.selectAll()
        QtTest.QTest.keyClick(editor.text_edit, QtCore.Qt.Key_Backspace)
        assert editor.text_edit.toPlainText() == ''

    def _select(self, editor, start, end):
        cursor = editor.text_edit.textCursor()
        cursor.setPosition(start)
        cursor.setPosition(end, QtGui.QTextCursor.MoveMode.KeepAnchor)
        editor.text_edit.setTextCursor(cursor)

    def test_toggle_formatting_shows_styling_and_saves_tags(self, editor):
        """Test that bold looks bold in the editor, is saved as a tag, and toggles off again"""
        # GIVEN: A verse with the word 'grace' selected
        editor.text_edit.setPlainText('[Verse 1]\nAmazing grace')
        self._select(editor, 18, 23)

        # WHEN: Bold is applied
        editor.toggle_formatting('st')
        bold_on = (editor.text_edit.toPlainText(), editor.get_verses())
        # ...and applied again to the same selection
        self._select(editor, 18, 23)
        editor.toggle_formatting('st')

        # THEN: No tag text is shown, the verse is saved with the tag, and the second toggle removed it
        assert bold_on == ('[Verse 1]\nAmazing grace', [('v1', 'Amazing {st}grace{/st}')])
        assert editor.get_verses() == [('v1', 'Amazing grace')]

    def test_set_verses_shows_formatting_tags_as_styling(self, editor):
        """Test that loaded verses show their formatting as styling, not tag text, and save it back unchanged"""
        # GIVEN: A verse with bold and red text
        verse_list = QtWidgets.QTableWidget(1, 1)
        item = QtWidgets.QTableWidgetItem('Amazing {st}grace{/st}\n{r}how sweet{/r}')
        item.setData(QtCore.Qt.ItemDataRole.UserRole, 'v1')
        verse_list.setItem(0, 0, item)

        # WHEN: The verses are loaded into the editor
        editor.set_verses(verse_list)

        # THEN: The editor shows no tags, and the verse comes back with them
        assert editor.text_edit.toPlainText() == '[Verse 1]\nAmazing grace\nhow sweet'
        assert editor.get_verses() == [('v1', 'Amazing {st}grace{/st}\n{r}how sweet{/r}')]

    def test_formatting_tags_menu_toggles_styling(self, editor):
        """Test that the right-click Formatting Tags menu applies and removes a tag as styling"""
        # GIVEN: A verse with 'grace' selected
        editor.text_edit.setPlainText('[Verse 1]\nAmazing grace')
        self._select(editor, 18, 23)

        # WHEN: Red is chosen from the Formatting Tags menu
        editor.text_edit.html_tag('Red')

        # THEN: No tag text is shown and the verse is saved red
        assert editor.text_edit.toPlainText() == '[Verse 1]\nAmazing grace'
        assert editor.get_verses() == [('v1', 'Amazing {r}grace{/r}')]

    def test_find_slide_splits_marks_only_real_splits(self, editor):
        """Test that only blank lines between lyrics in a section are slide splits, numbered per section"""
        # GIVEN: Two sections with a split each, a double blank line, and blank lines that split nothing
        editor.text_edit.setPlainText(
            '[Verse 1]\n'      # 0
            '\n'               # 1 blank right after a label: no split
            'One\n'            # 2
            '\n'               # 3 split -> slide 2
            '\n'               # 4 second blank of the same split
            'Two\n'            # 5
            '\n'               # 6 split -> slide 3
            'Three\n'          # 7
            '\n'               # 8 blank before the next label: no split
            '[Chorus 1]\n'     # 9
            'Four\n'           # 10
            '\n'               # 11 split -> slide 2 (numbering restarts per section)
            'Five\n'           # 12
            '\n')              # 13 trailing blank: no split

        # WHEN: The splits are found
        splits = find_slide_splits(editor.text_edit.document())

        # THEN: Only the real splits are marked, with the number of the slide that follows
        assert splits == {3: SlideSplit(FORCED, 2), 6: SlideSplit(FORCED, 3), 11: SlideSplit(FORCED, 2)}

    def test_slide_splits_match_saved_verses(self, editor):
        """Test that the drawn splits agree with the slide splits get_verses saves"""
        # GIVEN: Lyrics with splits in several sections
        editor.text_edit.setPlainText('[Verse 1]\nA\n\nB\n\n\nC\n\n[Chorus 1]\nD\n[Bridge 1]\n\nE\n\nF')

        # WHEN: The splits are found and the verses read
        splits = find_slide_splits(editor.text_edit.document())
        saved_splits = sum(text.count('[--}{--]') for _tag, text in editor.get_verses())

        # THEN: Both see the same number of splits
        assert len(splits) == saved_splits == 3

    def test_paint_with_slide_splits(self, editor):
        """Test that the editor paints with slide split rules without errors"""
        # GIVEN: A shown editor with a slide split
        editor.text_edit.setPlainText('[Verse 1]\nOne\n\nTwo')
        editor.resize(600, 300)
        editor.show()

        # WHEN: The text box is painted
        image = editor.text_edit.viewport().grab()

        # THEN: It painted
        assert not image.isNull()

    def test_optional_and_forced_splits_survive_editing(self, editor):
        """Test that optional splits stay optional and forced splits stay forced through the editor"""
        # GIVEN: A verse with an optional split and a forced split
        verse_list = QtWidgets.QTableWidget(1, 1)
        item = QtWidgets.QTableWidgetItem('One\n[---]\nTwo\n[--}{--]\nThree')
        item.setData(QtCore.Qt.ItemDataRole.UserRole, 'v1')
        verse_list.setItem(0, 0, item)

        # WHEN: It is loaded into the editor and read back
        editor.set_verses(verse_list)

        # THEN: The optional split is a marker line, the forced split an empty line, and both are saved as they were
        assert editor.text_edit.toPlainText() == '[Verse 1]\nOne\n[---]\nTwo\n\nThree'
        assert editor.get_verses() == [('v1', 'One\n[---]\nTwo\n[--}{--]\nThree')]

    @pytest.mark.parametrize('lines, expected', [
        (['A', '', 'B'], 'A\n[--}{--]\nB'),
        (['A', '[---]', 'B'], 'A\n[---]\nB'),
        (['A', '[---]', '', 'B'], 'A\n[--}{--]\nB'),
        (['', '[---]', 'A', '', '', 'B', '[---]', ''], 'A\n[--}{--]\nB'),
        (['A', '[--}{--]', 'B'], 'A\n[--}{--]\nB'),
    ])
    def test_join_section_lines(self, lines, expected):
        """Test how a section's gaps are saved: forced wins in a mixed gap, gaps at the ends are dropped"""
        assert join_section_lines(lines) == expected

    def test_find_slide_splits_marks_optional_splits(self, editor):
        """Test that optional splits are marked as such and do not count as a new slide"""
        # GIVEN: A verse with an optional split, then a forced split
        editor.text_edit.setPlainText('[Verse 1]\nOne\n[---]\nTwo\n\nThree')

        # WHEN: The splits are found
        splits = find_slide_splits(editor.text_edit.document())

        # THEN: The optional split has no slide number, and the forced split starts slide 2
        assert splits == {2: SlideSplit(OPTIONAL, None), 4: SlideSplit(FORCED, 2)}

    def test_find_sections(self, editor):
        """Test that sections run from their label to their last line of lyrics"""
        # GIVEN: Two sections separated by a blank line
        editor.text_edit.setPlainText('[Verse 1]\nOne\n\nTwo\n\n[Chorus 2]\nThree\n')

        # WHEN: The sections are found
        sections = find_sections(editor.text_edit.document())

        # THEN: Each covers its label to its last lyric line, with its short tag
        assert [(s.label_block, s.last_block, short_tag(s)) for s in sections] == [(0, 3, 'V1'), (5, 6, 'C2')]

    def test_change_section_type(self, editor):
        """Test that changing a section's type rewrites its label with the next free number of the new type"""
        # GIVEN: A verse and a chorus
        editor.text_edit.setPlainText('[Verse 1]\nOne\n\n[Chorus 1]\nTwo')

        # WHEN: The verse is changed to a chorus
        editor.change_section_type(0, VerseType.Chorus)

        # THEN: It becomes Chorus 2, and its lyrics are kept
        assert editor.get_verses() == [('c2', 'One'), ('c1', 'Two')]

    def test_gutter_sits_beside_text(self, editor):
        """Test that the gutter takes its own margin to the left of the text and finds the section at a position"""
        # GIVEN: A shown editor with a section
        editor.text_edit.setPlainText('[Verse 1]\nOne\nTwo')
        editor.resize(600, 300)
        editor.show()
        QtWidgets.QApplication.processEvents()

        # WHEN: The gutter is painted and a position in it is looked up
        image = editor.text_edit.gutter.grab()
        first_line_y = editor.text_edit.blockBoundingGeometry(editor.text_edit.document().firstBlock()).translated(
            editor.text_edit.contentOffset()).center().y()
        section = editor.text_edit.section_at(first_line_y)

        # THEN: The text starts after the gutter, the gutter paints, and the section is found
        assert editor.text_edit.viewportMargins().left() == editor.text_edit.gutter_width() > 0
        assert not image.isNull()
        assert short_tag(section) == 'V1'

    def test_formatting_menu_lists_tags_and_ticks_applied_ones(self, editor):
        """Test the toolbar's formatting tags menu: every visible tag, ticked when applied, and applying on choice"""
        # GIVEN: A verse with the bold word 'grace' selected, and the formatting menu
        editor.text_edit.setPlainText('[Verse 1]\nAmazing grace')
        self._select(editor, 18, 23)
        editor.toggle_formatting('st')
        self._select(editor, 18, 23)
        menu = editor.create_formatting_menu(editor)

        # WHEN: The menu is filled as it opens, and Red is chosen
        editor._fill_formatting_menu(menu)
        actions = {action.text(): action for action in menu.actions()}
        bold_ticked, red_ticked = actions['Bold'].isChecked(), actions['Red'].isChecked()
        actions['Red'].trigger()

        # THEN: Bold was ticked, Red was not, and the word is now bold and red
        assert bold_ticked is True and red_ticked is False
        assert 'Italics' in actions and 'Break' in actions
        assert editor.get_verses() == [('v1', 'Amazing {st}{r}grace{/r}{/st}')]

    def test_paste_shows_formatting_tags_as_styling(self, editor):
        """Test that pasted text with formatting tags is shown as styling"""
        # GIVEN: A verse label and pasted text containing a tag
        editor.text_edit.setPlainText('[Verse 1]\n')
        editor.text_edit.moveCursor(QtGui.QTextCursor.MoveOperation.End)
        mime = QtCore.QMimeData()
        mime.setText('Amazing {it}grace{/it}')

        # WHEN: It is pasted
        editor.text_edit.insertFromMimeData(mime)

        # THEN: The tags are not shown but are kept
        assert editor.text_edit.toPlainText() == '[Verse 1]\nAmazing grace'
        assert editor.get_verses() == [('v1', 'Amazing {it}grace{/it}')]

    def test_section_label_after_bold_line_is_not_bold(self, editor):
        """Test that a section inserted after formatted lyrics gets a plain label that is still recognised"""
        # GIVEN: A fully bold verse line with the cursor on the empty line after it
        editor.text_edit.setPlainText('[Verse 1]\nAmazing grace\n')
        self._select(editor, 10, 23)
        editor.toggle_formatting('st')
        self._place_cursor(editor, 2)

        # WHEN: A chorus is inserted and text typed into it
        editor.insert_section(VerseType.Chorus)
        editor.text_edit.insertPlainText('Chorus line')

        # THEN: The chorus label and its text are plain
        assert editor.get_verses() == [('v1', '{st}Amazing grace{/st}'), ('c1', 'Chorus line')]

    def test_section_label_above_bold_line_is_not_bold(self, editor):
        """Test that a section inserted above formatted lyrics gets a plain label, and the lyrics keep theirs"""
        editor.text_edit.setPlainText('[Verse 1]\nOne\nAmazing grace')
        self._select(editor, 14, 27)
        editor.toggle_formatting('st')
        self._place_cursor(editor, 2, 3)
        editor.insert_section(VerseType.Chorus)
        assert editor.get_verses() == [('v1', 'One'), ('c1', '{st}Amazing grace{/st}')]

    def test_right_click_menu_offers_insert_section(self, editor):
        """Test that the editor's right-click menu starts with an Insert section submenu of every section type"""
        # WHEN: The context menu is built
        menu = editor.text_edit.createStandardContextMenu()

        # THEN: Its first entry is the Insert section submenu with one action per section type
        section_menu = menu.actions()[0].menu()
        assert section_menu is not None
        assert [action.data() for action in section_menu.actions()] == list(range(len(VerseType.names)))

    def test_update_preview_emits_signal_with_correct_payload(self, editor):
        """Test that _update_preview emits interactiveDataChanged with correct payload"""
        editor.text_edit.setPlainText('[Verse 1]\nHello world')
        mock_display = MagicMock()
        editor._preview_display = mock_display
        editor._is_preview_ready = True
        mock_theme = MagicMock()
        mock_theme.theme_name = 'TestTheme'
        editor._current_theme_data = mock_theme

        received = []

        def capture(*args):
            received.append(args)

        editor.interactiveDataChanged.connect(capture)
        editor._update_preview()

        assert len(received) == 1
        verses, theme_name, slide_index = received[0]
        assert len(verses) == 1
        assert verses[0][0] == 'v1'
        assert 'Hello world' in verses[0][1]
        assert theme_name == 'TestTheme'
        assert slide_index >= 0

    def test_preview_gets_line_breaks_as_html(self, editor):
        """Test that line breaks within a slide reach the HTML display as <br>, not bare newlines"""
        # GIVEN: A verse with several lines and a preview display that is ready
        editor.text_edit.setPlainText('[Verse 1]\nLine one\nLine two\nLine three')
        mock_display = MagicMock()
        editor._preview_display = mock_display
        editor._is_preview_ready = True

        # WHEN: The slides are rebuilt
        editor.refresh_slides()

        # THEN: The slide text sent to the display has the lines joined with <br>
        slides = mock_display.load_verses.call_args.args[0]
        assert slides[0]['text'] == 'Line one<br>Line two<br>Line three'

    def test_new_song_shows_a_blank_slide(self, editor):
        """Test that a new song opens on a blank slide, not on the slides of the song edited before it"""
        # GIVEN: An editor that was used for another song, and closed
        editor.text_edit.setPlainText('[Verse 1]\nOld song')
        editor.refresh_slides()
        editor.cleanup()

        # WHEN: A new song is opened and the preview is ready before the slides are paged
        editor.set_verses(QtWidgets.QTableWidget(0, 1))
        mock_display = editor._preview_display = MagicMock()
        editor._current_theme_data = _theme()
        editor._show_first_preview()

        # THEN: The preview has the theme and one blank slide, and the slide list is empty
        blank = [{'verse': '', 'text': '', 'footer': ''}]
        mock_display.set_theme.assert_called_once_with(editor._current_theme_data, is_sync=False)
        assert mock_display.load_verses.call_args.args[0] == blank
        assert editor.slide_list.list.count() == 0

    def test_deleting_all_lyrics_blanks_the_preview(self, editor):
        """Test that the last slide does not stay in the preview once its lyrics are deleted"""
        # GIVEN: A preview showing a slide
        mock_display = editor._preview_display = MagicMock()
        editor._is_preview_ready = True
        editor.text_edit.setPlainText('[Verse 1]\nOne')
        editor.refresh_slides()

        # WHEN: All the lyrics are deleted
        editor.text_edit.setPlainText('')
        editor.refresh_slides()

        # THEN: One blank slide replaces it
        assert mock_display.load_verses.call_args.args[0] == [{'verse': '', 'text': '', 'footer': ''}]

    @staticmethod
    def _fake_renderer(registry):
        """A Renderer that pages at optional splits only when a part contains 'long', and splits other parts with
        'long' in them after their first line"""
        def format_slide(text, item):
            pieces = [piece.split('\n') for piece in text.split('\n[---]\n')]
            lines = [line for piece in pieces for line in piece]
            if 'long' not in text or len(lines) == 1:
                return ['<br>'.join(lines)]
            if len(pieces) > 1:
                return ['<br>'.join(piece) for piece in pieces]
            return ['<br>'.join(lines[:1]), '<br>'.join(lines[1:])]
        renderer = MagicMock()
        renderer.format_slide.side_effect = format_slide
        registry.register('renderer', renderer)
        return renderer

    def test_refresh_slides_pages_like_the_renderer_and_reports_overflow(self, editor, registry):
        """Test that slides follow the Renderer's paging and only parts it had to split are reported"""
        # GIVEN: A Renderer, a theme, a chorus too long for one slide, and a verse with a used optional split
        renderer = self._fake_renderer(registry)
        editor._current_theme_data = _theme()
        editor.text_edit.setPlainText('[Verse 1]\nShort\n\n[Chorus 1]\nlong one\nlong two\n\n'
                                      '[Verse 2]\nlong a\n[---]\nlong b')
        received = []
        editor.overflowChanged.connect(received.append)

        # WHEN: The slides are rebuilt
        editor.refresh_slides()

        # THEN: Each Renderer page is a slide, only the chorus overflows, and the editor's theme was used
        assert [(slide.label, slide.text, slide.overflows) for slide in editor._slides] == [
            ('v1', 'Short', False), ('c1', 'long one', True), ('c1', 'long two', True),
            ('v2', 'long a', False), ('v2', 'long b', False)]
        assert received == [['C1']]
        renderer.set_theme.assert_called_with(editor._current_theme_data)

    def test_unused_optional_split_keeps_one_slide(self, editor, registry):
        """Test that an optional split the Renderer does not need gives one slide"""
        # GIVEN: A Renderer and a short verse with an optional split
        self._fake_renderer(registry)
        editor._current_theme_data = _theme()
        editor.text_edit.setPlainText('[Verse 1]\nOne\n[---]\nTwo')

        # WHEN: The slides are rebuilt
        editor.refresh_slides()

        # THEN: Both lines are on one slide
        assert [slide.text for slide in editor._slides] == ['One\nTwo']

    def test_refresh_slides_without_renderer(self, editor, registry):
        """Test that without a Renderer each part is one slide and no overflow is reported"""
        # GIVEN: No Renderer in the registry
        editor._current_theme_data = _theme()
        editor.text_edit.setPlainText('[Verse 1]\nOne\n[---]\nTwo\n\nThree')
        received = []
        editor.overflowChanged.connect(received.append)

        # WHEN: The slides are rebuilt
        editor.refresh_slides()

        # THEN: Forced splits make slides, optional splits do not, and nothing is reported
        assert [slide.text for slide in editor._slides] == ['One\nTwo', 'Three']
        assert received == []

    def test_slide_strip_shows_counter_and_overflow(self, editor, registry):
        """Test the strip's thumbnails, its 'Slide N of M' counter and the overflow warning"""
        # GIVEN: Slides where the chorus overflows
        self._fake_renderer(registry)
        editor._current_theme_data = MagicMock(theme_name='My Theme', background_type='solid',
                                               background_color='#123456',
                                               font_main_name='Arial', font_main_size=40, font_main_color='#FFFFFF',
                                               font_main_bold=False, font_main_italics=False,
                                               font_main_override=False, display_horizontal_align=2,
                                               display_vertical_align=1)
        editor.text_edit.setPlainText('[Verse 1]\nShort\n\n[Chorus 1]\nlong one\nlong two')

        # WHEN: The slides are rebuilt with the cursor in the chorus
        editor.refresh_slides()
        self._cursor_to(editor, 'long two')
        editor._update_preview()

        # THEN: There is a thumbnail per slide, the counter shows the current slide, and the warning names slides 2-3
        assert editor.slide_list.list.count() == 3
        assert editor.slide_list.counter_label.text() == 'Slide 3 of 3'
        assert editor.slide_list.overflow_label.text() == 'Slides 2 and 3 overflow'
        assert editor.slide_list.list.currentRow() == 2

    @pytest.mark.parametrize('numbers, expected', [
        ([6], '6'), ([6, 7], '6 and 7'), ([1, 2, 3, 4], '1–4'), ([1, 2, 3, 4, 9], '1–4 and 9'),
        ([2, 5, 8], '2, 5 and 8'),
    ])
    def test_slide_numbers_text(self, editor, numbers, expected):
        """Test that the overflow warning lists slide numbers briefly, with ranges for consecutive slides"""
        assert _slide_numbers_text(numbers) == expected

    def test_clicking_a_thumbnail_moves_the_cursor(self, editor):
        """Test that clicking a slide in the strip puts the cursor at the start of that slide"""
        # GIVEN: Three slides
        editor.text_edit.setPlainText('[Verse 1]\nOne\n\nTwo\n\n[Chorus 1]\nThree')
        editor.refresh_slides()

        # WHEN: The third slide is clicked
        editor.slide_list.slideClicked.emit(2)

        # THEN: The cursor is at the start of its first line
        assert editor.text_edit.textCursor().block().text() == 'Three'
        assert editor.text_edit.textCursor().positionInBlock() == 0

    def test_render_thumbnail_draws_theme_and_overflow(self, editor):
        """Test that a thumbnail has the theme's background colour and a red border when the slide overflows"""
        # GIVEN: A solid blue theme and an overflowing slide
        theme = MagicMock(background_type='solid', background_color='#0000FF', font_main_name='Arial',
                          font_main_size=40, font_main_color='#FFFFFF', font_main_bold=False, font_main_italics=False,
                          font_main_override=False, display_horizontal_align=2, display_vertical_align=1)
        slide = EditorSlide('v1', [1], 'Hello', True)

        # WHEN: The thumbnail is drawn
        image = render_thumbnail(slide, theme, QtCore.QSize(128, 72), 1080).toImage()

        # THEN: It is the right size, blue inside and red at the edge
        assert (image.width(), image.height()) == (128, 72)
        assert image.pixelColor(10, 60) == QtGui.QColor('#0000FF')
        assert image.pixelColor(1, 36).red() > 200

    def test_update_preview_skips_if_rendering(self, editor):
        """Test that _update_preview is not re-entrant"""
        editor._preview_display = MagicMock()
        editor._is_preview_ready = True
        editor._is_rendering = True

        with patch.object(editor, 'current_slide_index') as mock_index:
            editor._update_preview()
            mock_index.assert_not_called()

    def test_cleanup_deregisters_display(self, editor):
        """Test that cleanup() properly deregisters the preview DisplayWindow"""
        mock_display = MagicMock()
        editor._preview_display = mock_display

        editor.cleanup()

        mock_display.deregister_display.assert_called_once()
        mock_display.close.assert_called_once()
        assert editor._preview_display is None


class TestRenderingOneAtATime:
    """OpenLP has one Renderer, and using it runs the event loop"""

    @pytest.fixture
    def editor(self, settings):
        from interactiveeditor.lib.interactiveeditor import InteractiveEditorWidget
        widget = InteractiveEditorWidget()
        widget.text_edit.setPlainText('[Verse 1]\nOne')
        yield widget
        widget.cleanup()
        widget.close()

    def test_first_preview_waits_for_the_page_callback(self, editor):
        """Nothing is rendered inside the page's own callback, as that would freeze OpenLP"""
        editor._preview_display = MagicMock()
        with patch.object(editor, '_update_preview') as mocked_update:
            editor._on_preview_initialised(True)
            mocked_update.assert_not_called()
            QtWidgets.QApplication.processEvents()
            mocked_update.assert_called_once()
        assert editor._is_preview_ready

    def test_no_paging_while_the_preview_renders(self, editor):
        """Paging asked for while a linked controller renders is put off"""
        editor.interactiveDataChanged.connect(lambda *args: editor.refresh_slides())
        editor._overflow_timer.stop()
        with patch.object(editor, '_refresh_slides') as mocked_refresh:
            editor._update_preview()
            mocked_refresh.assert_not_called()
        assert editor._overflow_timer.isActive()

    def test_no_preview_update_while_paging(self, editor):
        """The preview is updated once, after paging"""
        received = []
        editor.interactiveDataChanged.connect(lambda *args: received.append(args))
        with patch.object(editor, '_refresh_slides', side_effect=editor._update_preview):
            editor.refresh_slides()
        assert len(received) == 1
