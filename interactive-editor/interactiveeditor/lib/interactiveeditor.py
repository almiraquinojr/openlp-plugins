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
The :mod:`~interactiveeditor.lib.interactiveeditor` module provides the interactive song editor widget: all lyrics as
text, in sections that start with a label such as ``[Verse 1]``, next to the slides they make.
"""
import logging
import re
from collections import namedtuple

from PyQt5 import QtCore, QtGui, QtWidgets

from openlp.core.common.i18n import translate
from openlp.plugins.songs.lib import VerseType

from .icons import editor_icon
from .lyricsformatting import TAG_TOKEN, insert_tagged_text, tagged_text, uppercase_song
from .slideeditor import BACKGROUND_PROPERTY, FORCED, OPTIONAL, SlideEditorWidget, SlideSplit, SlideTextEdit, page_part
from .slidehighlighter import OPTIONAL_SPLIT
from .versehighlighter import VerseTagHighlighter
from .verselabels import TAG_COLORS, from_visual_tag, to_visual_tag

log = logging.getLogger(__name__)


def _gap_kind(line):
    """
    Whether a line of a section is part of a gap between lyrics: FORCED for an empty line (or a typed forced split),
    OPTIONAL for an optional split marker, None for lyrics.
    """
    text = line.strip()
    if not text or text == '[--}{--]':
        return FORCED
    if text == OPTIONAL_SPLIT:
        return OPTIONAL
    return None


def join_section_lines(lines):
    """
    Turn a section's lines into the verse text that is saved. Within a section, each run of empty lines and optional
    split markers between two lines of lyrics becomes one split: forced ([--}{--]) if the run has an empty line,
    otherwise optional ([---]). Gaps at the start or end of the section are dropped.

    :param lines: The section's lines, without its label
    :return: The verse text
    """
    result = []
    pending = None
    for line in lines:
        gap = _gap_kind(line)
        if gap:
            if result:
                pending = FORCED if FORCED in (pending, gap) else OPTIONAL
        else:
            if pending:
                result.append('[--}{--]' if pending == FORCED else OPTIONAL_SPLIT)
            pending = None
            result.append(line)
    return '\n'.join(result).strip()


def find_slide_splits(document):
    """
    Find the lines that split a section into slides, matching :func:`join_section_lines`: within a section, a run of
    empty lines and optional split markers between two lines of lyrics is one split. Gaps right after a label, before
    the next label or at the end split nothing.

    :param document: The editor's QTextDocument
    :return: {block number of the first line of each split: SlideSplit}
    """
    splits = {}
    in_section = False
    previous_is_lyric = False
    pending_block, pending_kind = None, None
    slide_number = 1
    block = document.firstBlock()
    while block.isValid():
        gap = _gap_kind(block.text())
        if from_visual_tag(block.text().strip()):
            in_section = True
            slide_number = 1
            pending_block, pending_kind = None, None
            previous_is_lyric = False
        elif gap:
            if previous_is_lyric:
                pending_block, pending_kind = block.blockNumber(), gap
            elif pending_block is not None and gap == FORCED:
                pending_kind = FORCED
            previous_is_lyric = False
        else:
            if pending_block is not None and in_section:
                if pending_kind == FORCED:
                    slide_number += 1
                    splits[pending_block] = SlideSplit(FORCED, slide_number)
                else:
                    splits[pending_block] = SlideSplit(OPTIONAL, None)
            pending_block, pending_kind = None, None
            previous_is_lyric = True
        block = block.next()
    return splits


# A section of the lyrics: the block numbers of its label line and of its last line of lyrics, and its tag
Section = namedtuple('Section', ['label_block', 'last_block', 'verse_tag', 'verse_num'])
GUTTER_PADDING = 6
GUTTER_BAR_WIDTH = 3


def find_sections(document):
    """
    Find the sections of the lyrics: each starts at its label line and runs to its last non-empty line before the next
    label.

    :param document: The editor's QTextDocument
    :return: A list of Section, in document order
    """
    sections = []
    current = None
    block = document.firstBlock()
    while block.isValid():
        text = block.text().strip()
        parsed = from_visual_tag(text)
        if parsed:
            if current:
                sections.append(current)
            current = Section(block.blockNumber(), block.blockNumber(), parsed[0], parsed[1])
        elif current and text and text != OPTIONAL_SPLIT:
            current = current._replace(last_block=block.blockNumber())
        block = block.next()
    if current:
        sections.append(current)
    return sections


def build_slides(document, paginate=None):
    """
    Work out the slides the lyrics will be shown as: each section is cut at its forced splits, and each part is paged
    the way the Renderer pages it on screen (optional splits are only used when the text does not fit).

    :param document: The editor's QTextDocument
    :param paginate: The Renderer's pagination (text -> pages), or None to show each part as one slide
    :return: A list of EditorSlide, in order
    """
    slides = []
    for section in find_sections(document):
        verse_def = section.verse_tag + section.verse_num
        part = []
        block = document.findBlockByNumber(section.label_block + 1)
        while block.isValid() and block.blockNumber() <= section.last_block:
            gap = _gap_kind(block.text())
            if gap == FORCED:
                slides.extend(page_part(verse_def, part, paginate))
                part = []
            elif gap == OPTIONAL:
                if part:
                    part.append((block.blockNumber(), None))
            else:
                end = block.position() + len(block.text())
                part.append((block.blockNumber(), tagged_text(document, block.position(), end)))
            block = block.next()
        slides.extend(page_part(verse_def, part, paginate))
    return slides


def slide_at_block(slides, sections, block_number):
    """
    The index of the slide that the given editor line belongs to. A label belongs to its section's first slide, and
    an empty line or split to the slide before it.

    :return: The slide index, or None when there are no slides
    """
    if not slides:
        return None
    for index, slide in enumerate(slides):
        if block_number in slide.blocks:
            return index
    # The section the line is in: the last one whose label is at or before it
    section = next((s for s in reversed(sections) if s.label_block <= block_number), None)
    if section:
        in_section = [index for index, slide in enumerate(slides)
                      if section.label_block < slide.blocks[0] <= section.last_block]
        before = [index for index in in_section if slides[index].blocks[0] <= block_number]
        if before:
            return before[-1]
        if in_section:
            return in_section[0]
    earlier = [index for index, slide in enumerate(slides) if slide.blocks[0] <= block_number]
    return earlier[-1] if earlier else 0


def short_tag(section):
    """
    The short tag of a section as shown in OpenLP's slide lists, e.g. 'V1' or 'C2'.
    """
    return '{tag}{num}'.format(tag=VerseType.translated_tag(section.verse_tag).upper(), num=section.verse_num)


class SectionGutter(QtWidgets.QWidget):
    """
    The margin to the left of the lyrics: a coloured bar beside each section and its short tag (V1, C1, ...) at the
    label. Clicking beside a section offers to change its type.
    """
    def __init__(self, text_edit):
        super().__init__(text_edit)
        self.text_edit = text_edit
        self.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        self.setToolTip(translate('InteractiveEditorPlugin', 'Click to change the section type'))

    def sizeHint(self):
        return QtCore.QSize(self.text_edit.gutter_width(), 0)

    def paintEvent(self, event):
        self.text_edit.paint_gutter(event)

    def mousePressEvent(self, event):
        self.text_edit.gutter_clicked(event.pos(), event.globalPos())


class LyricsTextEdit(SlideTextEdit):
    """
    The song editor's text box: its right-click menu also offers "Insert section", so new section labels can be added
    where the user is pointing, and it has a margin that shows the sections.
    """
    def _setup_margin(self):
        # The section gutter scrolls with the text and is redrawn when the text changes
        self.gutter = SectionGutter(self)
        self.updateRequest.connect(self._update_gutter)
        self.textChanged.connect(self.gutter.update)

    def find_splits(self):
        return find_slide_splits(self.document())

    def set_text_size(self, percent):
        """
        Set the size of the text on screen, which the gutter follows.
        """
        super().set_text_size(percent)
        self.setViewportMargins(self.gutter_width(), 0, 0, 0)
        self._place_gutter()

    def gutter_width(self):
        """
        Wide enough for a two-digit tag such as 'P10', plus the section bar.
        """
        return self.fontMetrics().horizontalAdvance('P10') + 2 * GUTTER_PADDING + GUTTER_BAR_WIDTH

    def _update_gutter(self, rect, dy):
        if dy:
            self.gutter.scroll(0, dy)
        else:
            self.gutter.update(0, rect.y(), self.gutter.width(), rect.height())

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._place_gutter()

    def _place_gutter(self):
        contents = self.contentsRect()
        self.gutter.setGeometry(QtCore.QRect(contents.left(), contents.top(), self.gutter_width(), contents.height()))

    def paint_gutter(self, event):
        """
        Paint the gutter: a bar in the section's colour beside each section's lines, and its short tag at the label.
        """
        painter = QtGui.QPainter(self.gutter)
        painter.fillRect(event.rect(), self.palette().color(QtGui.QPalette.ColorRole.Window))
        sections = find_sections(self.document())
        if sections:
            font = QtGui.QFont(self.font())
            font.setBold(True)
            painter.setFont(font)
            bar_left = self.gutter.width() - GUTTER_BAR_WIDTH - 2
            for block, top, bottom in self._visible_blocks():
                number = block.blockNumber()
                section = next((s for s in sections if s.label_block <= number <= s.last_block), None)
                if not section:
                    continue
                color = QtGui.QColor(TAG_COLORS.get(VerseType.from_tag(section.verse_tag), '#009688'))
                painter.fillRect(QtCore.QRectF(bar_left, top, GUTTER_BAR_WIDTH, bottom - top), color)
                if number == section.label_block:
                    painter.setPen(color)
                    painter.drawText(QtCore.QRectF(0, top, bar_left - GUTTER_PADDING / 2, bottom - top),
                                     QtCore.Qt.AlignmentFlag.AlignRight | QtCore.Qt.AlignmentFlag.AlignVCenter,
                                     short_tag(section))
        painter.end()

    def section_at(self, y):
        """
        The section beside the given gutter y position, or None.
        """
        sections = find_sections(self.document())
        for block, top, bottom in self._visible_blocks():
            if top <= y <= bottom:
                number = block.blockNumber()
                return next((s for s in sections if s.label_block <= number <= s.last_block), None)
        return None

    def gutter_clicked(self, position, global_position):
        """
        Offer the section types for the section beside the click, and change the section to the one chosen.
        """
        section = self.section_at(position.y())
        if not section:
            return
        menu = QtWidgets.QMenu(self)
        for index, name in enumerate(VerseType.translated_names):
            action = menu.addAction(name)
            action.setData(index)
            action.setCheckable(True)
            action.setChecked(VerseType.tags[index] == section.verse_tag)
        chosen = menu.exec(global_position)
        if chosen and VerseType.tags[chosen.data()] != section.verse_tag:
            self._editor.change_section_type(section.label_block, chosen.data())

    def createStandardContextMenu(self, *args):
        menu = super().createStandardContextMenu(*args)
        section_menu = self._editor.create_section_menu(menu)
        section_menu.setTitle(translate('InteractiveEditorPlugin', 'Insert section'))
        section_menu.setIcon(editor_icon('insert_section'))
        first_action = menu.actions()[0] if menu.actions() else None
        menu.insertMenu(first_action, section_menu)
        menu.insertSeparator(first_action)
        return menu


class InteractiveEditorWidget(SlideEditorWidget):
    """
    The interactive song editor.
    """
    text_edit_class = LyricsTextEdit
    highlighter_class = VerseTagHighlighter
    has_sections = True

    def get_content(self):
        return self.get_verses()

    def build_slides(self, paginate=None):
        return build_slides(self.text_edit.document(), paginate)

    def slide_at(self, block_number):
        return slide_at_block(self._slides, find_sections(self.text_edit.document()), block_number)

    def as_shown(self, text):
        """
        In capitals when "Apply UPPERCASE globally to all songs" is on in OpenLP's settings. This is also for the
        paging, so that the slides are split where OpenLP splits them.
        """
        return uppercase_song(text)

    def _parts_at_line(self, block_number):
        """
        On a label it is all parts of its section.
        """
        section = next((section for section in find_sections(self.text_edit.document())
                        if section.label_block == block_number), None)
        if not section:
            return super()._parts_at_line(block_number)
        return [part for part in self._part_slides() if section.label_block < part.part <= section.last_block]

    def _section_name(self, label):
        return to_visual_tag(label[0], label[1:]).strip('[]')

    def create_section_menu(self, parent):
        """
        Build the menu of section types (Verse, Chorus, ...) that inserts the next numbered tag at the cursor.

        :param parent: The widget that owns the menu
        :return: The menu
        """
        menu = QtWidgets.QMenu(parent)
        for index, name in enumerate(VerseType.translated_names):
            action = menu.addAction(name)
            action.setData(index)
            action.triggered.connect(self._on_insert_verse_action)
        return menu

    def _select_gap(self):
        """
        Find the gap where something is inserted: the empty lines and optional split markers between two lines of text.
        That is the gap above the line the cursor is on, or on an empty line the one the cursor is in. At the end of a
        line of lyrics it is the one below, as if Enter was pressed first.

        :return: (cursor, above, below, column): a cursor with the gap selected, from the end of the text block above it
            to the start of the one below; those blocks, which are not valid at the start or end of the lyrics; and
            the text cursor's column in ``below``, 0 when it was not in that line
        """
        text_cursor = self.text_edit.textCursor()
        below = text_cursor.block()
        text, column = below.text(), text_cursor.positionInBlock()
        if _gap_kind(text):
            column = 0
        elif not text[column:].strip() and not from_visual_tag(text):
            below = below.next()
            column = 0
        above = below.previous()
        while above.isValid() and _gap_kind(above.text()):
            above = above.previous()
        while below.isValid() and _gap_kind(below.text()):
            below = below.next()
        cursor = QtGui.QTextCursor(self.text_edit.document())
        cursor.setPosition(above.position() + above.length() - 1 if above.isValid() else 0)
        if below.isValid():
            cursor.setPosition(below.position(), QtGui.QTextCursor.MoveMode.KeepAnchor)
        else:
            cursor.movePosition(QtGui.QTextCursor.MoveOperation.End, QtGui.QTextCursor.MoveMode.KeepAnchor)
        return cursor, above, below, column

    def _insert_split(self, marker):
        """
        Split the slide at the gap :meth:`_select_gap` finds. A split that is already there is replaced. The cursor
        stays where it is in the text, or goes to the line below the split when it was at the end of the line above.

        :param marker: The line that makes the split: empty, or the optional split marker
        """
        on_label = from_visual_tag(self.text_edit.textCursor().block().text())
        cursor, above, below, column = self._select_gap()
        # A section's first line starts a slide already
        if not on_label and above.isValid() and not from_visual_tag(above.text()):
            position = cursor.selectionStart()
            split = '\n' + marker + '\n'
            # Before the next label, the new slide needs a line of its own to type on
            before_label = below.isValid() and from_visual_tag(below.text())
            cursor.insertText(split + ('\n\n' if before_label else ''), QtGui.QTextCharFormat())
            cursor.setPosition(position + len(split) + column)
            self.text_edit.setTextCursor(cursor)
        self.text_edit.setFocus()

    def insert_slide_split(self):
        """
        Split the slide above the line the cursor is on, or below it from the end of the line, with an empty line.
        """
        self._insert_split('')

    def insert_optional_split(self):
        """
        Add an optional split above the line the cursor is on, or below it from the end of the line: the slide is only
        split there when the text does not fit on one slide. It is kept as an optional split marker line, drawn as a
        dotted rule.
        """
        self._insert_split(OPTIONAL_SPLIT)

    def set_verses(self, verse_list_widget):
        """
        Populate the text editor from the verse list widget (QTableWidget).
        Convert forced split tags ([--}{--]) into empty lines for visual editing.

        :param verse_list_widget: The QTableWidget containing verse data
        """
        text_parts = []
        for row in range(verse_list_widget.rowCount()):
            item = verse_list_widget.item(row, 0)
            if item is None:
                continue
            verse_def = item.data(QtCore.Qt.ItemDataRole.UserRole)
            verse_tag = verse_def[0]
            verse_num = verse_def[1:]
            visual_tag = to_visual_tag(verse_tag, verse_num)

            # A forced split ([--}{--]) becomes an empty line; an optional split ([---]) keeps its marker on a line
            # of its own, which the editor draws as a dotted rule, so it is saved back as optional
            verse_text = item.text()
            verse_text = verse_text.replace('[--}{--]', '\n\n')
            verse_text = re.sub(r'[ \t]*\n?[ \t]*\[---\][ \t]*\n?', '\n' + OPTIONAL_SPLIT + '\n', verse_text)
            # Normalize multiple empty lines to just one (two newlines)
            verse_text = re.sub(r'\n\s*\n\s*\n+', '\n\n', verse_text)

            text_parts.append('{tag}\n{text}'.format(tag=visual_tag, text=verse_text))
        # Formatting tags are shown as styling (bold, red, ...), not as tag text
        self._load_text(lambda cursor: insert_tagged_text(cursor, '\n\n'.join(text_parts)))

    def start_first_verse(self):
        """
        Start a song without lyrics with the label of its first verse, and the cursor on an empty line below it.
        """
        self.text_edit.setPlainText(to_visual_tag(VerseType.tags[VerseType.Verse], '1') + '\n')
        self.text_edit.moveCursor(QtGui.QTextCursor.MoveOperation.End)

    def get_verses(self):
        """
        Parse the editor text back into a list of (verse_def, verse_text) tuples.
        Treat empty lines within a verse as forced split tags ([--}{--]).

        :return: A list of tuples like [('v1', 'Amazing grace...'), ('c1', 'I once was lost...')]
        """
        # The editor's styling is turned back into formatting tags
        text = tagged_text(self.text_edit.document())
        # A forced split typed literally is the same as an empty line; optional split lines are kept as they are
        text = text.replace('[--}{--]', '\n\n')

        lines = text.split('\n')
        verses = []
        current_tag = None
        current_num = None
        current_lines = []
        for line in lines:
            # A section label is recognised even if formatting was applied to it
            parsed = from_visual_tag(TAG_TOKEN.sub('', line))
            if parsed is not None:
                if current_tag is None and any(text_line.strip() for text_line in current_lines):
                    log.warning('InteractiveEditorWidget.get_verses: text before first verse tag will be ignored')
                # Save previous verse if any
                if current_tag is not None:
                    # Join lines and strip leading/trailing whitespace
                    verse_text = join_section_lines(current_lines)
                    if verse_text or current_tag is not None:
                        verse_def = '{tag}{num}'.format(tag=current_tag, num=current_num)
                        verses.append((verse_def, verse_text))
                current_tag, current_num = parsed
                current_lines = []
            else:
                current_lines.append(line)
        # Don't forget the last verse
        if current_tag is not None:
            verse_text = join_section_lines(current_lines)
            verse_def = '{tag}{num}'.format(tag=current_tag, num=current_num)
            verses.append((verse_def, verse_text))
        return verses

    def has_unlabelled_text(self):
        """
        Whether there are lyrics above the first section label. They belong to no section, so :meth:`get_verses`
        leaves them out.
        """
        for line in self.text_edit.toPlainText().split('\n'):
            if from_visual_tag(line):
                return False
            if _gap_kind(line) is None:
                return True
        return False

    def _on_insert_verse_action(self):
        """
        Insert the section chosen from a section menu (toolbar or right-click).
        """
        self.insert_section(self.sender().data())

    def _next_section_number(self, verse_tag):
        """
        The number for a new section of a type: one more than the highest already used, e.g. 3 after [Chorus 2].
        """
        highest = 0
        for line in self.text_edit.toPlainText().split('\n'):
            parsed = from_visual_tag(line)
            if parsed and parsed[0] == verse_tag:
                highest = max(highest, int(parsed[1]) if parsed[1] else 1)
        return highest + 1

    def change_section_type(self, label_block, verse_type_index):
        """
        Change a section to another type by rewriting its label, numbered after the existing sections of that type.

        :param label_block: The block number of the section's label line
        :param verse_type_index: The index of the new section type in :class:`VerseType`
        """
        verse_tag = VerseType.tags[verse_type_index]
        visual_tag = to_visual_tag(verse_tag, str(self._next_section_number(verse_tag)))
        block = self.text_edit.document().findBlockByNumber(label_block)
        cursor = QtGui.QTextCursor(block)
        cursor.movePosition(QtGui.QTextCursor.MoveOperation.EndOfBlock, QtGui.QTextCursor.MoveMode.KeepAnchor)
        cursor.insertText(visual_tag, QtGui.QTextCharFormat())

    def insert_section(self, verse_type_index):
        """
        Insert the next numbered label of a section type, e.g. '[Chorus 2]', above the line the cursor is on, or below
        it from the end of the line. The lines after the label become the new section. The empty lines and splits
        already there are replaced, so there is always one empty line above the label and none between it and the lyrics
        after it.

        :param verse_type_index: The index of the section type in :class:`VerseType`
        """
        verse_tag = VerseType.tags[verse_type_index]
        visual_tag = to_visual_tag(verse_tag, str(self._next_section_number(verse_tag)))
        # Labels never take on the formatting of the lyrics around them
        plain = QtGui.QTextCharFormat()
        cursor, above, below, column = self._select_gap()
        # Before another label, the new section needs a line of its own to type on
        before_label = below.isValid() and from_visual_tag(below.text())
        cursor.insertText('{gap}{tag}\n{line}'.format(gap='\n\n' if above.isValid() else '', tag=visual_tag,
                                                      line='\n' if before_label else ''), plain)
        # Leave the cursor where it was in the text, or on the empty line under the new label
        if before_label:
            cursor.movePosition(QtGui.QTextCursor.MoveOperation.PreviousBlock)
        elif column:
            cursor.setPosition(cursor.position() + column)
        self.text_edit.setTextCursor(cursor)
        if not cursor.block().text():
            self.text_edit.setCurrentCharFormat(plain)
            # A new section starts without the background of the one above it
            block_format = cursor.blockFormat()
            if block_format.hasProperty(BACKGROUND_PROPERTY):
                block_format.clearProperty(BACKGROUND_PROPERTY)
                # One undo takes it back together with the section
                cursor.joinPreviousEditBlock()
                cursor.setBlockFormat(block_format)
                cursor.endEditBlock()
        self.text_edit.setFocus()
