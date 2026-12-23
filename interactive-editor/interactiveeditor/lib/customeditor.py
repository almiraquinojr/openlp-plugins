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
The interactive editor of custom slides: the text of all slides, with a line between them, next to the slides as they
are on the screen.

Unlike in a song, an empty line is part of the slide: it is the space between two paragraphs. Slides are split at lines
with ``[===]``, as in the "Edit All" window of OpenLP.
"""
from collections import namedtuple

from PyQt5 import QtCore, QtGui

from .lyricsformatting import insert_tagged_text, tagged_text
from .slideeditor import FORCED, OPTIONAL, SlideEditorWidget, SlideSplit, SlideTextEdit, page_part
from .slidehighlighter import OPTIONAL_SPLIT, SlideHighlighter

SLIDE_SPLIT = '[===]'

# The gap at the cursor: a cursor that has it selected, whether the slide has text above and below it, whether it is at
# the end of the document, the number of empty lines in it, whether it has an optional split, and the text cursor's
# column in the line below it
Gap = namedtuple('Gap', ['cursor', 'has_above', 'has_below', 'is_last', 'empty_lines', 'has_optional_split', 'column'])


def is_slide_split(block):
    return block.text().strip() == SLIDE_SPLIT


def is_optional_split(block):
    return block.text().strip() == OPTIONAL_SPLIT


def _is_gap(block):
    return not block.text().strip() or is_optional_split(block)


def _blocks(document):
    block = document.firstBlock()
    while block.isValid():
        yield block
        block = block.next()


def find_slides(document):
    """
    Find the slides: the lines between the slide splits. A slide has at least one line, which may be empty.

    :param document: The editor's QTextDocument
    :return: A list with the QTextBlocks of each slide
    """
    slides = [[]]
    for block in _blocks(document):
        if is_slide_split(block):
            slides.append([])
        else:
            slides[-1].append(block)
    return [blocks for blocks in slides if blocks]


def slide_lines(document, blocks):
    """
    The lines of a slide with formatting tags, as (block number, text) pairs. Optional splits have text None; those
    with no text before or after them are left out, as OpenLP may show them as text.
    """
    lines = [(block.blockNumber(), None if is_optional_split(block) else
              tagged_text(document, block.position(), block.position() + len(block.text()))) for block in blocks]
    has_text = [index for index, (_number, line) in enumerate(lines) if line and line.strip()]
    first, last = (has_text[0], has_text[-1]) if has_text else (len(lines), -1)
    lines = [(number, line) for index, (number, line) in enumerate(lines) if line is not None or first < index < last]
    return lines or [(blocks[0].blockNumber(), '')]


class CustomTextEdit(SlideTextEdit):
    """
    The custom slides editor's text box.
    """
    split_markers = (SLIDE_SPLIT, OPTIONAL_SPLIT)

    def find_splits(self):
        splits = {}
        number = 1
        has_lines = False
        for block in _blocks(self.document()):
            if is_slide_split(block):
                # With no line above it, it does not start another slide
                number += has_lines
                has_lines = False
                splits[block.blockNumber()] = SlideSplit(FORCED, number)
            else:
                has_lines = True
                if is_optional_split(block):
                    splits[block.blockNumber()] = SlideSplit(OPTIONAL, None)
        return splits

    def _leave_split_marker(self):
        """
        Typing on the line of a split would break it up: go to the line below it.
        """
        cursor = self.textCursor()
        block = cursor.block()
        if cursor.hasSelection() or block.text().strip() not in self.split_markers:
            return
        if block.next().isValid():
            cursor.movePosition(QtGui.QTextCursor.MoveOperation.NextBlock)
        else:
            cursor.movePosition(QtGui.QTextCursor.MoveOperation.EndOfBlock)
            cursor.insertText('\n', QtGui.QTextCharFormat())
        self.setTextCursor(cursor)

    def keyPressEvent(self, event):
        is_editing_key = event.key() in (QtCore.Qt.Key.Key_Backspace, QtCore.Qt.Key.Key_Delete)
        is_new_line = event.key() in (QtCore.Qt.Key.Key_Return, QtCore.Qt.Key.Key_Enter)
        if not is_editing_key and (is_new_line or event.text().isprintable() and event.text()):
            self._leave_split_marker()
        super().keyPressEvent(event)

    def insertFromMimeData(self, source):
        self._leave_split_marker()
        super().insertFromMimeData(source)


class CustomHighlighter(SlideHighlighter):
    """
    Hides the slide splits as well.
    """
    hidden_lines = (SLIDE_SPLIT, OPTIONAL_SPLIT)


class CustomEditorWidget(SlideEditorWidget):
    """
    The interactive editor of custom slides.
    """
    text_edit_class = CustomTextEdit
    highlighter_class = CustomHighlighter

    def set_slides(self, texts):
        """
        Show the slides.

        :param texts: A list with the text of each slide
        """
        def insert(cursor):
            for index, text in enumerate(texts):
                if index:
                    cursor.insertText('\n' + SLIDE_SPLIT + '\n', QtGui.QTextCharFormat())
                # One by one, so that a tag that is not closed does not run on in the next slide
                insert_tagged_text(cursor, text)
        self._load_text(insert)

    def get_slides(self):
        """
        The text of each slide, with formatting tags.
        """
        document = self.text_edit.document()
        return ['\n'.join(OPTIONAL_SPLIT if line is None else line for _number, line in slide_lines(document, blocks))
                for blocks in find_slides(document)]

    def is_empty(self):
        """
        Whether there is no text and no slide split either.
        """
        return not self.text_edit.toPlainText().strip()

    def get_content(self):
        return self.get_slides()

    def build_slides(self, paginate=None):
        document = self.text_edit.document()
        slides = []
        for number, blocks in enumerate(find_slides(document), 1):
            slides.extend(page_part(str(number), slide_lines(document, blocks), paginate))
        return slides

    def _find_gap(self):
        """
        Find the gap where a split is inserted: the empty lines and optional splits above the line the cursor is on, or
        on an empty line those around it. At the end of a line it is the gap below. It never goes past the slide.

        :return: A Gap
        """
        text_cursor = self.text_edit.textCursor()
        below = text_cursor.block()
        text, column = below.text(), text_cursor.positionInBlock()
        previous = below.previous()
        if is_slide_split(below) or not _is_gap(below) and not text[column:].strip():
            previous = below
            below = below.next()
            column = 0
        elif _is_gap(below):
            column = 0
        above = previous
        gap_blocks = []
        while above.isValid() and _is_gap(above):
            gap_blocks.append(above)
            above = above.previous()
        while below.isValid() and _is_gap(below):
            gap_blocks.append(below)
            below = below.next()
        cursor = QtGui.QTextCursor(self.text_edit.document())
        cursor.setPosition(above.position() + above.length() - 1 if above.isValid() else 0)
        if below.isValid():
            cursor.setPosition(below.position(), QtGui.QTextCursor.MoveMode.KeepAnchor)
        else:
            cursor.movePosition(QtGui.QTextCursor.MoveOperation.End, QtGui.QTextCursor.MoveMode.KeepAnchor)
        optional_splits = sum(is_optional_split(block) for block in gap_blocks)
        return Gap(cursor, above.isValid() and not is_slide_split(above), below.isValid() and not is_slide_split(below),
                   not below.isValid(), len(gap_blocks) - optional_splits, optional_splits > 0, column)

    def _replace_gap(self, gap, lines_above, marker, column):
        """
        Put a split in the gap.

        :param lines_above: The number of empty lines to have above the split
        :param marker: The line that makes the split
        :param column: Where to leave the cursor in the line below the split, or None for the line above it
        """
        cursor = gap.cursor
        position = cursor.selectionStart()
        text = '\n' if position else ''
        text += '\n' * lines_above
        above_end = position + max(0, len(text) - 1)
        text += marker + '\n'
        below_start = position + len(text)
        if not gap.has_below and not gap.is_last:
            # Before the next slide split, there has to be a line to type on
            text += '\n'
        cursor.insertText(text, QtGui.QTextCharFormat())
        cursor.setPosition(above_end if column is None else below_start + column)
        self.text_edit.setTextCursor(cursor)

    def insert_slide_split(self):
        """
        Start a new slide with the line the cursor is on, or below it from the end of the line. The empty lines there
        are replaced. On the first line of a slide this adds an empty slide above it.
        """
        gap = self._find_gap()
        if gap.has_above:
            self._replace_gap(gap, 0, SLIDE_SPLIT, gap.column)
        else:
            self._replace_gap(gap, 1, SLIDE_SPLIT, None if gap.has_below else 0)
        self.text_edit.setFocus()

    def insert_optional_split(self):
        """
        Add an optional split above the line the cursor is on, or below it from the end of the line: the slide is only
        split there when the text does not fit on one slide. The empty lines above it stay, for when it does fit.
        """
        gap = self._find_gap()
        if gap.has_above and not gap.has_optional_split:
            self._replace_gap(gap, gap.empty_lines if gap.has_below else 0, OPTIONAL_SPLIT, gap.column)
        self.text_edit.setFocus()
