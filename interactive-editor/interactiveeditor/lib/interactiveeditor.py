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
The :mod:`~interactiveeditor.lib.interactiveeditor` module provides the
interactive song editor widget with a side-by-side text editor and live preview.
"""
import logging
import re
from collections import namedtuple

from PyQt5 import QtCore, QtGui, QtWidgets

from openlp.core.common import CONTROL_CHARS
from openlp.core.common.i18n import translate
from openlp.core.common.registry import Registry
from openlp.core.display.render import remove_tags, render_tags
from openlp.core.display.screens import ScreenList
from openlp.core.lib.formattingtags import FormattingTags
from openlp.core.widgets.edits import SpellTextEdit
from openlp.core.widgets.layouts import AspectRatioLayout
from openlp.plugins.songs.lib import VerseType

from .icons import editor_icon
from .lyricsformatting import TAG_TOKEN, applied_tags, insert_tagged_text, tagged_text, \
    tags_of, toggle_tag
from .versehighlighter import OPTIONAL_SPLIT, VerseTagHighlighter
from .verselabels import TAG_COLORS, from_visual_tag, to_visual_tag

log = logging.getLogger(__name__)

PREVIEW_DEBOUNCE_MS = 300
# Paging the slides renders every slide, so it waits a little longer after typing stops than the preview does
OVERFLOW_CHECK_DEBOUNCE_MS = 500
# The lyrics and the slide share the width 40:60, whatever the window's size
LYRICS_SHARE = 40
PREVIEW_SHARE = 60
# The lyrics' text size, in percent of the rest of the form's
TEXT_SIZES = (100, 125, 150, 175, 200, 250, 300)
DEFAULT_TEXT_SIZE = 150


FORCED = 'forced'
OPTIONAL = 'optional'
# A slide split found in the editor: its kind (FORCED or OPTIONAL) and, for a forced split, the number of the slide
# that starts after it within the section (optional splits only split when the text does not fit, so they get none)
SlideSplit = namedtuple('SlideSplit', ['kind', 'number'])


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


# A slide as shown on screen: its section's verse_def (e.g. 'c1'), the editor block numbers of its lines, its text
# with formatting tags ('\n' between lines), and whether its section part had to be split because it did not fit
EditorSlide = namedtuple('EditorSlide', ['verse_def', 'blocks', 'text', 'overflows'])


def _add_part_slides(slides, verse_def, part, paginate):
    """
    Add the slides of one part of a section (the lines between two forced splits) to ``slides``.

    :param part: The part's lines as (block number, tagged text) pairs; optional split markers have text None
    :param paginate: The Renderer's pagination (text -> pages), or None to show the part as one slide
    """
    while part and part[-1][1] is None:
        part.pop()
    lyrics = [(number, line) for number, line in part if line is not None]
    if not lyrics:
        return
    line_counts = [len(lyrics)]
    overflows = False
    if paginate:
        part_text = '\n'.join(OPTIONAL_SPLIT if line is None else line for _number, line in part)
        pages = paginate(part_text)
        counts = [page.count('<br>') + 1 for page in pages]
        if sum(counts) == len(lyrics):
            line_counts = counts
        # Only a split the Renderer had to make itself means the text does not fit; optional splits are intended
        pieces = re.split(r'\n{marker}\n'.format(marker=re.escape(OPTIONAL_SPLIT)), part_text)
        overflows = len(pages) > len(pieces) or (len(pieces) > 1 and any(len(paginate(p)) > 1 for p in pieces))
    start = 0
    for count in line_counts:
        page = lyrics[start:start + count]
        slides.append(EditorSlide(verse_def, [number for number, _line in page],
                                  '\n'.join(line for _number, line in page), overflows))
        start += count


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
                _add_part_slides(slides, verse_def, part, paginate)
                part = []
            elif gap == OPTIONAL:
                if part:
                    part.append((block.blockNumber(), None))
            else:
                end = block.position() + len(block.text())
                part.append((block.blockNumber(), tagged_text(document, block.position(), end)))
            block = block.next()
        _add_part_slides(slides, verse_def, part, paginate)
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


THUMBNAIL_WIDTH = 128
WARNING_COLOR = '#F44336'


def _theme_value(theme, name, default=None):
    value = getattr(theme, name, default) if theme is not None else default
    return default if value is None else value


def render_thumbnail(slide, theme, size, screen_height):
    """
    Draw a small picture of a slide: the theme's background (colour, gradient or image) with the slide's lines in the
    theme's main font, colour and alignment, scaled down from the screen. A slide that is too long gets a red border.

    :param slide: An EditorSlide
    :param theme: The theme data, or None for white text on black
    :param size: The QSize of the thumbnail
    :param screen_height: The height of the display screen, to scale the font
    :return: A QPixmap
    """
    pixmap = QtGui.QPixmap(size)
    pixmap.fill(QtGui.QColor('#000000'))
    painter = QtGui.QPainter(pixmap)
    try:
        _paint_thumbnail(painter, slide, theme, size, screen_height)
    except Exception:
        log.exception('Could not draw the thumbnail of a slide')
    finally:
        # Qt aborts the program when a pixmap is deleted while it is still being painted on
        painter.end()
    return pixmap


def _paint_thumbnail(painter, slide, theme, size, screen_height):
    painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
    painter.setRenderHint(QtGui.QPainter.RenderHint.SmoothPixmapTransform)
    rect = QtCore.QRect(QtCore.QPoint(0, 0), size)
    background_type = str(_theme_value(theme, 'background_type', 'solid')).lower()
    if background_type == 'solid':
        painter.fillRect(rect, QtGui.QColor(_theme_value(theme, 'background_color', '#000000')))
    elif background_type == 'gradient':
        start = QtGui.QColor(_theme_value(theme, 'background_start_color', '#000000'))
        end = QtGui.QColor(_theme_value(theme, 'background_end_color', '#000000'))
        direction = str(_theme_value(theme, 'background_direction', 'vertical')).lower()
        if direction == 'circular':
            gradient = QtGui.QRadialGradient(QtCore.QPointF(rect.center()), max(size.width(), size.height()) / 2)
        elif direction == 'horizontal':
            gradient = QtGui.QLinearGradient(0, 0, size.width(), 0)
        elif direction == 'lefttop':
            gradient = QtGui.QLinearGradient(0, 0, size.width(), size.height())
        elif direction == 'leftbottom':
            gradient = QtGui.QLinearGradient(0, size.height(), size.width(), 0)
        else:
            gradient = QtGui.QLinearGradient(0, 0, 0, size.height())
        gradient.setColorAt(0, start)
        gradient.setColorAt(1, end)
        painter.fillRect(rect, QtGui.QBrush(gradient))
    elif background_type == 'image' and _theme_value(theme, 'background_filename'):
        painter.fillRect(rect, QtGui.QColor(_theme_value(theme, 'background_border_color', '#000000')))
        image = QtGui.QPixmap(str(_theme_value(theme, 'background_filename')))
        if not image.isNull():
            scaled = image.scaled(size, QtCore.Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                                  QtCore.Qt.TransformationMode.SmoothTransformation)
            painter.drawPixmap(QtCore.QPoint((size.width() - scaled.width()) // 2,
                                             (size.height() - scaled.height()) // 2), scaled)
    scale = size.height() / max(1, screen_height)
    font = QtGui.QFont(str(_theme_value(theme, 'font_main_name', 'Arial')))
    font.setPixelSize(max(3, round(int(_theme_value(theme, 'font_main_size', 40)) * scale)))
    font.setBold(bool(_theme_value(theme, 'font_main_bold', False)))
    font.setItalic(bool(_theme_value(theme, 'font_main_italics', False)))
    painter.setFont(font)
    painter.setPen(QtGui.QColor(_theme_value(theme, 'font_main_color', '#FFFFFF')))
    if _theme_value(theme, 'font_main_override', False):
        text_rect = QtCore.QRectF(int(_theme_value(theme, 'font_main_x', 0)) * scale,
                                  int(_theme_value(theme, 'font_main_y', 0)) * scale,
                                  int(_theme_value(theme, 'font_main_width', 0)) * scale,
                                  int(_theme_value(theme, 'font_main_height', 0)) * scale)
    else:
        margin = size.width() * 0.04
        text_rect = QtCore.QRectF(margin, margin, size.width() - 2 * margin, size.height() - 2 * margin)
    horizontal = {0: QtCore.Qt.AlignmentFlag.AlignLeft, 1: QtCore.Qt.AlignmentFlag.AlignRight,
                  3: QtCore.Qt.AlignmentFlag.AlignJustify}.get(int(_theme_value(theme, 'display_horizontal_align', 2)),
                                                               QtCore.Qt.AlignmentFlag.AlignHCenter)
    vertical = {0: QtCore.Qt.AlignmentFlag.AlignTop, 2: QtCore.Qt.AlignmentFlag.AlignBottom}.get(
        int(_theme_value(theme, 'display_vertical_align', 1)), QtCore.Qt.AlignmentFlag.AlignVCenter)
    painter.drawText(text_rect, int(horizontal | vertical | QtCore.Qt.TextFlag.TextWordWrap),
                     remove_tags(slide.text, can_remove_chords=True))
    if slide.overflows:
        painter.setPen(QtGui.QPen(QtGui.QColor(WARNING_COLOR), 3))
        painter.drawRect(QtCore.QRectF(1.5, 1.5, size.width() - 3, size.height() - 3))


def _slide_numbers_text(numbers):
    """
    A short list of slide numbers: consecutive numbers become a range, e.g. '6', '6 and 7', '1–4' or '1–4 and 9'.
    """
    ranges = []
    for number in numbers:
        if ranges and number == ranges[-1][1] + 1:
            ranges[-1][1] = number
        else:
            ranges.append([number, number])
    numbers = [str(first) if first == last else
               ('{first} and {last}' if last == first + 1 else '{first}–{last}').format(first=first, last=last)
               for first, last in ranges]
    if len(numbers) == 1:
        return numbers[0]
    template = translate('InteractiveEditorPlugin', '{first} and {last}')
    return template.format(first=', '.join(numbers[:-1]), last=numbers[-1])


class SlideStrip(QtWidgets.QWidget):
    """
    A strip of slide thumbnails under the preview, with a "Slide 3 of 9" counter and a warning naming the slides that
    are too long for the screen. Clicking a thumbnail emits ``slideClicked``.
    """
    slideClicked = QtCore.pyqtSignal(int)

    def __init__(self, parent=None, ratio=16 / 9):
        super().__init__(parent)
        self.ratio = ratio
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(0, 4, 0, 0)
        layout.setSpacing(4)
        status = QtWidgets.QHBoxLayout()
        self.counter_label = QtWidgets.QLabel(self)
        self.counter_label.setObjectName('slide_counter_label')
        self.overflow_label = QtWidgets.QLabel(self)
        self.overflow_label.setObjectName('slide_overflow_label')
        self.overflow_label.setStyleSheet('color: {color};'.format(color=WARNING_COLOR))
        status.addWidget(self.counter_label)
        status.addStretch()
        status.addWidget(self.overflow_label)
        layout.addLayout(status)
        self.list = QtWidgets.QListWidget(self)
        self.list.setObjectName('slide_strip_list')
        self.list.setViewMode(QtWidgets.QListView.ViewMode.IconMode)
        self.list.setFlow(QtWidgets.QListView.Flow.LeftToRight)
        self.list.setWrapping(False)
        self.list.setMovement(QtWidgets.QListView.Movement.Static)
        self.list.setResizeMode(QtWidgets.QListView.ResizeMode.Adjust)
        self.list.setSpacing(4)
        self.list.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.list.setVerticalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.setIconSize(self.thumbnail_size())
        self.list.setFixedHeight(self.thumbnail_size().height() + self.list.horizontalScrollBar().sizeHint().height()
                                 + 16)
        self.list.itemClicked.connect(lambda item: self.slideClicked.emit(self.list.row(item)))
        layout.addWidget(self.list)
        self._slide_count = 0

    def thumbnail_size(self):
        return QtCore.QSize(THUMBNAIL_WIDTH, round(THUMBNAIL_WIDTH / self.ratio))

    def set_slides(self, slides, theme, screen_height):
        """
        Show a thumbnail for each slide and the warning for slides that are too long.
        """
        current = self.list.currentRow()
        self.list.blockSignals(True)
        self.list.clear()
        size = self.thumbnail_size()
        for number, slide in enumerate(slides, 1):
            item = QtWidgets.QListWidgetItem(QtGui.QIcon(render_thumbnail(slide, theme, size, screen_height)), '')
            item.setToolTip('{tag}: {text}'.format(tag=slide.verse_def.upper(),
                                                   text=remove_tags(slide.text, can_remove_chords=True)))
            self.list.addItem(item)
        self._slide_count = len(slides)
        overflowing = [number for number, slide in enumerate(slides, 1) if slide.overflows]
        if not overflowing:
            self.overflow_label.setText('')
        elif len(overflowing) == 1:
            self.overflow_label.setText(translate('InteractiveEditorPlugin', 'Slide {numbers} overflows').format(
                numbers=_slide_numbers_text(overflowing)))
        else:
            self.overflow_label.setText(translate('InteractiveEditorPlugin', 'Slides {numbers} overflow').format(
                numbers=_slide_numbers_text(overflowing)))
        self.overflow_label.setToolTip(
            translate('InteractiveEditorPlugin', 'Too long for one slide, will be split automatically'))
        self.list.blockSignals(False)
        self.select_slide(current if 0 <= current < len(slides) else 0)

    def select_slide(self, row):
        """
        Highlight a slide and update the counter, without emitting ``slideClicked``.
        """
        if row is None or not 0 <= row < self._slide_count:
            self.counter_label.setText('')
            return
        self.list.blockSignals(True)
        self.list.setCurrentRow(row)
        self.list.scrollToItem(self.list.item(row))
        self.list.blockSignals(False)
        self.counter_label.setText(translate('InteractiveEditorPlugin', 'Slide {number} of {count}').format(
            number=row + 1, count=self._slide_count))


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


class LyricsTextEdit(SpellTextEdit):
    """
    The interactive editor's text box: a SpellTextEdit whose right-click menu also offers "Insert section", so new
    section labels can be added where the user is pointing, and which draws a rule across each blank line that
    splits a slide.
    """
    def __init__(self, editor, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._editor = editor
        # Whether a blank line splits a slide depends on the lines after it, so redraw the rules on every change
        self.textChanged.connect(self.viewport().update)
        # The section gutter scrolls with the text and is redrawn when the text changes
        self.gutter = SectionGutter(self)
        self._form_point_size = self.font().pointSizeF()
        self.set_text_size(DEFAULT_TEXT_SIZE)
        self.updateRequest.connect(self._update_gutter)
        self.textChanged.connect(self.gutter.update)

    def set_text_size(self, percent):
        """
        Set the size of the text on screen, in percent of the form's. The gutter and the slide rules follow it; the
        song and its slides do not change.
        """
        self.text_size = min(TEXT_SIZES, key=lambda size: abs(size - percent))
        font = QtGui.QFont(self.font())
        font.setPointSizeF(self._form_point_size * self.text_size / 100)
        self.setFont(font)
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

    def _visible_blocks(self):
        """
        Yield (block, top, bottom) for each block visible in the viewport, in viewport coordinates.
        """
        block = self.firstVisibleBlock()
        offset = self.contentOffset()
        while block.isValid():
            geometry = self.blockBoundingGeometry(block).translated(offset)
            if geometry.top() > self.viewport().height():
                break
            yield block, geometry.top(), geometry.bottom()
            block = block.next()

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

    def paintEvent(self, event):
        """
        Draw the text, then a rule across each slide split: dashed and labelled with the next slide's number for a
        forced split, dotted and labelled "optional split" for an optional one.
        """
        super().paintEvent(event)
        splits = find_slide_splits(self.document())
        if not splits:
            return
        painter = QtGui.QPainter(self.viewport())
        color = self.palette().color(QtGui.QPalette.ColorRole.PlaceholderText)
        font = QtGui.QFont(self.font())
        font.setPointSizeF(max(6.0, font.pointSizeF() * 0.8))
        painter.setFont(font)
        metrics = QtGui.QFontMetrics(font)
        offset = self.contentOffset()
        block = self.firstVisibleBlock()
        while block.isValid():
            geometry = self.blockBoundingGeometry(block).translated(offset)
            if geometry.top() > event.rect().bottom():
                break
            split = splits.get(block.blockNumber())
            if split:
                if split.kind == FORCED:
                    label = translate('InteractiveEditorPlugin', 'slide {number}').format(number=split.number)
                    pen_style = QtCore.Qt.PenStyle.DashLine
                else:
                    label = translate('InteractiveEditorPlugin', 'optional split')
                    pen_style = QtCore.Qt.PenStyle.DotLine
                label_width = metrics.horizontalAdvance(label)
                right = self.viewport().width() - 6
                middle = round(geometry.top() + geometry.height() / 2)
                painter.setPen(QtGui.QPen(color, 1, pen_style))
                painter.drawLine(6, middle, right - label_width - 8, middle)
                painter.setPen(color)
                painter.drawText(right - label_width, middle + metrics.ascent() // 2 - 1, label)
            block = block.next()
        painter.end()

    def html_tag(self, tag):
        """
        Apply a formatting tag chosen from the right-click Formatting Tags menu as styling, toggling it off when the
        selection already has it. Tags without an end tag (such as a line break) are inserted as text.

        :param tag: The tag's description, as shown in the menu
        """
        tag = tag.replace('&', '')
        for html in FormattingTags.get_html_tags():
            if tag == html['desc']:
                if html['end tag']:
                    self._editor.toggle_formatting(html['start tag'][1:-1])
                else:
                    self.textCursor().insertText(html['start tag'])
                return

    def keyPressEvent(self, event):
        """
        Backspace and Delete remove an optional split as a whole, the way they remove the empty line of a forced one.
        """
        if event.key() in (QtCore.Qt.Key.Key_Backspace, QtCore.Qt.Key.Key_Delete) and \
                self._delete_optional_split(event.key() == QtCore.Qt.Key.Key_Backspace):
            event.accept()
            return
        super().keyPressEvent(event)

    def _delete_optional_split(self, is_backspace):
        """
        Remove the optional split marker line that Backspace or Delete would otherwise break up: the line the cursor
        is on, or the one it is about to be joined with.

        :param is_backspace: Whether to look before the cursor, and not after it
        :return: Whether there was one to remove
        """
        cursor = self.textCursor()
        if cursor.hasSelection():
            return False
        block = cursor.block()
        on_marker = block.text().strip() == OPTIONAL_SPLIT
        if not on_marker:
            if not (cursor.atBlockStart() if is_backspace else cursor.atBlockEnd()):
                return False
            block = block.previous() if is_backspace else block.next()
            if not block.isValid() or block.text().strip() != OPTIONAL_SPLIT:
                return False
        # The marker goes with the line break before it, or after it on the first line
        has_line_above = block.previous().isValid()
        cursor.setPosition(block.position() - 1 if has_line_above else 0)
        if has_line_above:
            cursor.setPosition(block.position() + block.length() - 1, QtGui.QTextCursor.MoveMode.KeepAnchor)
        else:
            cursor.movePosition(QtGui.QTextCursor.MoveOperation.NextBlock, QtGui.QTextCursor.MoveMode.KeepAnchor)
        cursor.removeSelectedText()
        # Now at the end of the line above. The cursor belongs on the line below when it was there, or when Delete was
        # pressed on the split itself
        if has_line_above and on_marker != is_backspace:
            cursor.movePosition(QtGui.QTextCursor.MoveOperation.NextBlock)
        self.setTextCursor(cursor)
        return True

    def insertFromMimeData(self, source):
        """
        Paste as plain text, showing any formatting tags in it as styling.
        """
        cursor = self.textCursor()
        insert_tagged_text(cursor, CONTROL_CHARS.sub('', source.text()), tags_of(self.currentCharFormat()))
        self.setTextCursor(cursor)

    def createStandardContextMenu(self, *args):
        menu = super().createStandardContextMenu(*args)
        section_menu = self._editor.create_section_menu(menu)
        section_menu.setTitle(translate('InteractiveEditorPlugin', 'Insert section'))
        section_menu.setIcon(editor_icon('insert_section'))
        first_action = menu.actions()[0] if menu.actions() else None
        menu.insertMenu(first_action, section_menu)
        menu.insertSeparator(first_action)
        return menu


class InteractiveEditorWidget(QtWidgets.QWidget):
    """
    A split-screen widget providing a text editor with verse tag syntax highlighting
    on the left, and a live slide preview (DisplayWindow) on the right.
    """
    interactiveDataChanged = QtCore.pyqtSignal(list, str, int)
    # Verse labels (e.g. 'C1') that have a slide too long for the screen; empty when everything fits
    overflowChanged = QtCore.pyqtSignal(list)
    # Emitted after the slides were rebuilt from the lyrics, e.g. when sections were added, removed or renamed
    slidesChanged = QtCore.pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._preview_debounce_timer = None
        self._current_theme_data = None
        self._preview_display = None
        self._is_preview_ready = False
        self._is_rendering = False
        self._update_pending = False
        self._is_paging = False
        try:
            screen = ScreenList().current
            self.ratio = screen.display_geometry.width() / screen.display_geometry.height()
            self.screen_height = screen.display_geometry.height()
        except Exception:
            log.exception('Could not determine screen aspect ratio; defaulting to 16:9')
            self.ratio = 16 / 9
            self.screen_height = 1080
        self._setup_ui()

    def _setup_ui(self):
        """
        Set up the splitter layout with text editor and preview panel.
        """
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        # Splitter
        self.splitter = QtWidgets.QSplitter(QtCore.Qt.Orientation.Horizontal, self)
        # Left: text editor, under the song form's editing tools (see set_toolbar)
        # Both are in one frame, like the preview's, so that the two panels line up
        self.lyrics_container = QtWidgets.QFrame(self)
        self.lyrics_container.setFrameShape(QtWidgets.QFrame.Shape.StyledPanel)
        self.lyrics_container.setFrameShadow(QtWidgets.QFrame.Shadow.Sunken)
        self.lyrics_layout = QtWidgets.QVBoxLayout(self.lyrics_container)
        self.lyrics_layout.setContentsMargins(0, 0, 0, 0)
        self.lyrics_layout.setSpacing(0)
        self.text_edit = LyricsTextEdit(self, self, formatting_tags_allowed=True)
        self.text_edit.setObjectName('interactive_text_edit')
        self.text_edit.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        # Replace the default highlighter with our verse tag highlighter
        self._setup_highlighter()
        self.lyrics_layout.addWidget(self.text_edit)
        self.splitter.addWidget(self.lyrics_container)
        # Right: preview panel
        self.preview_container = QtWidgets.QWidget(self)
        self.preview_layout = QtWidgets.QVBoxLayout(self.preview_container)
        self.preview_layout.setContentsMargins(0, 0, 0, 0)

        # Aspect Ratio Frame (matches SlideController)
        self.preview_frame = QtWidgets.QFrame(self.preview_container)
        self.preview_frame.setFrameShape(QtWidgets.QFrame.Shape.StyledPanel)
        self.preview_frame.setFrameShadow(QtWidgets.QFrame.Shadow.Sunken)
        self.preview_frame.setObjectName('preview_frame')
        self.aspect_ratio_layout = AspectRatioLayout(self.preview_frame, self.ratio)
        self.aspect_ratio_layout.setContentsMargins(0, 0, 0, 0)
        self.aspect_ratio_layout.resize.connect(self._on_preview_resize)

        self.preview_label = QtWidgets.QLabel('Preview will appear here')
        self.preview_label.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        self.aspect_ratio_layout.addWidget(self.preview_label)

        # The preview takes all the height it can get, with the strip of all slides at the bottom
        self.preview_layout.addWidget(self.preview_frame, 1)
        self.slide_list = SlideStrip(self.preview_container, self.ratio)
        self.slide_list.slideClicked.connect(self._on_slide_clicked)
        self.preview_layout.addWidget(self.slide_list)
        self.splitter.addWidget(self.preview_container)
        self.splitter.setStretchFactor(0, LYRICS_SHARE)
        self.splitter.setStretchFactor(1, PREVIEW_SHARE)
        self.splitter.setSizes([LYRICS_SHARE * 10, PREVIEW_SHARE * 10])
        layout.addWidget(self.splitter)
        # Connect cursor change for preview updates
        self.text_edit.cursorPositionChanged.connect(self._on_cursor_changed)
        # Rebuild the slides (paging, slide list, overflow) once typing pauses
        self._slides = []
        self._overflow_timer = QtCore.QTimer(self)
        self._overflow_timer.setSingleShot(True)
        self._overflow_timer.setInterval(OVERFLOW_CHECK_DEBOUNCE_MS)
        self._overflow_timer.timeout.connect(self.refresh_slides)
        self.text_edit.textChanged.connect(self._overflow_timer.start)
        # Ctrl+Enter splits the slide at the cursor
        self.split_shortcut = QtWidgets.QShortcut(QtGui.QKeySequence('Ctrl+Return'), self.text_edit)
        self.split_shortcut.setContext(QtCore.Qt.ShortcutContext.WidgetShortcut)
        self.split_shortcut.activated.connect(self.insert_slide_split)
        # Ctrl+Shift+Enter adds an optional split
        self.optional_split_shortcut = QtWidgets.QShortcut(QtGui.QKeySequence('Ctrl+Shift+Return'), self.text_edit)
        self.optional_split_shortcut.setContext(QtCore.Qt.ShortcutContext.WidgetShortcut)
        self.optional_split_shortcut.activated.connect(self.insert_optional_split)

    def set_toolbar(self, toolbar):
        """
        Put the editing tools on top of the text box.
        """
        self.lyrics_layout.insertWidget(0, toolbar)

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

    def toggle_formatting(self, code):
        """
        Apply a formatting tag (e.g. 'st' for bold) to the selection, shown as styling, or remove it when the selection
        already has it.

        :param code: The formatting tag code
        """
        toggle_tag(self.text_edit, code)
        self.text_edit.setFocus()

    def create_formatting_menu(self, parent):
        """
        Build the toolbar's formatting tags menu: every formatting tag (the user's own included), ticked when it is
        applied to the selection. Choosing a tag applies it, or removes it when it is ticked.

        :param parent: The widget that owns the menu
        :return: The menu, refilled each time it opens so it shows the current tags and selection
        """
        menu = QtWidgets.QMenu(parent)
        menu.aboutToShow.connect(lambda: self._fill_formatting_menu(menu))
        return menu

    def _fill_formatting_menu(self, menu):
        menu.clear()
        applied = applied_tags(self.text_edit)
        for tag in FormattingTags.get_html_tags():
            if tag.get('hidden'):
                continue
            action = menu.addAction(tag['desc'])
            code = tag['start tag'][1:-1]
            if tag['end tag']:
                action.setCheckable(True)
                action.setChecked(code in applied)
            action.triggered.connect(lambda _checked=False, desc=tag['desc']: self.text_edit.html_tag(desc))

    def _setup_highlighter(self):
        """
        Replace the SpellTextEdit's default highlighter with VerseTagHighlighter.
        """
        if getattr(self.text_edit, 'highlighter', None):
            # Otherwise the spelling highlighter stays attached to the document as well
            self.text_edit.highlighter.setDocument(None)
        highlighter = VerseTagHighlighter(self.text_edit.document())
        if hasattr(self.text_edit, 'dictionary'):
            highlighter.spelling_dictionary = self.text_edit.dictionary
        self.text_edit.highlighter = highlighter

    def setup_preview(self):
        """
        Set up the DisplayWindow for live preview. Call this after the widget is shown
        and the display system is available.
        """
        if self._preview_display:
            return
        try:
            from openlp.core.display.window import DisplayWindow
            # Clean up existing items in layout
            if self.aspect_ratio_layout.count() > 0:
                self.aspect_ratio_layout.takeAt(0)
            self.preview_label.hide()

            # Initialize DisplayWindow.
            self._preview_display = DisplayWindow(parent=self.preview_frame,
                                                  can_show_startup_screen=False)
            # Force it to act like a real display for the preview to avoid checkerboard
            self._preview_display.is_display = True
            self._preview_display.setWindowFlags(QtCore.Qt.WindowType.Widget)
            self._preview_display.setAttribute(QtCore.Qt.WidgetAttribute.WA_TranslucentBackground, False)
            self._preview_display.setAutoFillBackground(False)
            self._preview_display.setAttribute(QtCore.Qt.WidgetAttribute.WA_DeleteOnClose, False)

            self.aspect_ratio_layout.addWidget(self._preview_display)
            self._preview_display.display_watcher.initialised.connect(self._on_preview_initialised)
            # Need to manually call show since it's a child widget now
            self._preview_display.show()
        except Exception:
            log.exception('Could not set up preview display')

    def _on_preview_initialised(self, is_initialised):
        """
        Called when the preview DisplayWindow finishes loading.
        """
        if is_initialised:
            # This is called from the page's JavaScript, which cannot answer until we return. Showing the slides waits
            # for answers from it, so doing that right here would freeze OpenLP until those waits time out.
            QtCore.QTimer.singleShot(0, self._show_first_preview)
        else:
            self._is_preview_ready = False

    def _show_first_preview(self):
        if not self._preview_display:
            # The editor was closed meanwhile
            return
        self._is_preview_ready = True
        self._recalculate_scale()
        if self._current_theme_data:
            self._preview_display.set_theme(self._current_theme_data, is_sync=False)
        self._load_preview_slides()
        self._update_preview()

    def _on_preview_resize(self, size):
        """
        Handle resize events from the aspect ratio layout.
        """
        self._recalculate_scale(size)

    def _recalculate_scale(self, size=None):
        """
        Calculate and set the scale for the preview display based on widget size.
        """
        if not self._preview_display:
            return
        try:
            screen = ScreenList().current
            display_width = screen.display_geometry.width()
            if display_width > 0:
                if size:
                    preview_width = size.width()
                else:
                    preview_width = self._preview_display.width()
                if preview_width > 1:
                    ratio = preview_width / display_width
                    self._preview_display.set_scale(ratio)
        except Exception:
            log.exception('Could not recalculate scale')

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
        # The form is reused, so forget the last song's slides: the preview may be ready before these are paged
        self._slides = []
        self.slide_list.set_slides([], self._current_theme_data, self.screen_height)
        # Formatting tags are shown as styling (bold, red, ...), not as tag text
        self.text_edit.setPlainText('')
        insert_tagged_text(QtGui.QTextCursor(self.text_edit.document()), '\n\n'.join(text_parts))
        # Start at the top of the song, on its first slide
        self.text_edit.moveCursor(QtGui.QTextCursor.MoveOperation.Start)
        self.text_edit.setCurrentCharFormat(QtGui.QTextCharFormat())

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

    def closeEvent(self, event):
        """
        Ensure the DisplayWindow is properly cleaned up when the widget closes.
        """
        self.cleanup()
        super().closeEvent(event)

    def resizeEvent(self, event):
        """
        Recalculate the preview scale when the widget is resized.
        """
        super().resizeEvent(event)
        self._recalculate_scale()

    def set_theme(self, theme_name):
        """
        Set the theme for the preview display.

        :param theme_name: The name of the theme to use
        """
        try:
            from openlp.core.common.i18n import UiStrings
            theme_manager = Registry().get('theme_manager')
            if not theme_name or theme_name == f"<{UiStrings().Default}>":
                theme_data = theme_manager.get_global_theme()
            else:
                theme_data = theme_manager.get_theme_data(theme_name)
            self._current_theme_data = theme_data
            # Slide size depends on the theme's font and margins
            self._overflow_timer.start()
            if self._preview_display and self._is_preview_ready:
                self._preview_display.set_theme(theme_data, is_sync=False)
                self._update_preview()
        except Exception:
            log.exception('Could not set theme: {name}'.format(name=theme_name))

    def refresh_slides(self):
        """
        Rebuild the slides from the lyrics: paged the way the Renderer pages them on screen (when it is available),
        shown in the slide list and the preview, with ``overflowChanged`` reporting the verses too long for a slide.
        """
        if self._is_paging or self._is_rendering:
            # Both use OpenLP's one Renderer and run the event loop while they wait for it, so typing on can bring us
            # back here: page again once it is done
            self._overflow_timer.start()
            return
        self._is_paging = True
        try:
            self._refresh_slides()
        finally:
            self._is_paging = False
        self._update_preview()

    def _refresh_slides(self):
        paginate = None
        renderer = Registry().get('renderer')
        if renderer and self._current_theme_data:
            try:
                renderer.set_theme(self._current_theme_data)
                paginate = lambda text: renderer.format_slide(text, None)  # noqa: E731
            except Exception:
                log.exception('Could not prepare the Renderer for paging the slides')
        try:
            self._slides = build_slides(self.text_edit.document(), paginate)
        except Exception:
            log.exception('Could not page the slides; showing each part as one slide')
            paginate = None
            self._slides = build_slides(self.text_edit.document())
        self.slide_list.set_slides(self._slides, self._current_theme_data, self.screen_height)
        self._load_preview_slides()
        if paginate:
            overflowing = []
            for slide in self._slides:
                label = slide.verse_def.upper()
                if slide.overflows and label not in overflowing:
                    overflowing.append(label)
            self.overflowChanged.emit(overflowing)
        self.slidesChanged.emit()

    def _load_preview_slides(self):
        """
        Load all slides into the preview display, or one blank slide with the theme when there are no lyrics.
        """
        if not self._preview_display or not self._is_preview_ready:
            return
        # The display renders HTML, so convert formatting tags and line breaks the way the Renderer does for live
        # slides; a bare '\n' would otherwise collapse into a space
        self._preview_display.load_verses(
            [{'verse': slide.verse_def, 'text': render_tags(slide.text).replace('\n', '<br>'), 'footer': ''}
             for slide in self._slides] or [{'verse': '', 'text': '', 'footer': ''}], is_sync=False)

    def current_slide_index(self):
        """
        The index of the slide the cursor is in, or None when there are no slides.
        """
        block_number = self.text_edit.textCursor().blockNumber()
        return slide_at_block(self._slides, find_sections(self.text_edit.document()), block_number)

    def _on_cursor_changed(self):
        """
        Called when the cursor position changes. Debounces the preview update.
        """
        if self._preview_debounce_timer is not None:
            self._preview_debounce_timer.stop()
        self._preview_debounce_timer = QtCore.QTimer()
        self._preview_debounce_timer.setSingleShot(True)
        self._preview_debounce_timer.timeout.connect(self._update_preview)
        self._preview_debounce_timer.start(PREVIEW_DEBOUNCE_MS)

    def _update_preview(self):
        """
        Show the slide under the cursor in the preview and the slide list, and tell a linked controller.
        """
        if self._is_paging:
            # The preview is updated once the slides are paged
            return
        if self._is_rendering:
            # Rendering runs the event loop: catch up with what was typed meanwhile once it is done
            self._update_pending = True
            return
        self._is_rendering = True
        self._update_pending = False
        try:
            index = self.current_slide_index()
            self.slide_list.select_slide(index)
            if index is not None and self._preview_display and self._is_preview_ready:
                self._preview_display.go_to_slide(index)
            # Emit signal for external controllers with the overall slide index
            theme_name = self._current_theme_data.theme_name if self._current_theme_data else ''
            self.interactiveDataChanged.emit(self.get_verses(), theme_name, index or 0)
        finally:
            self._is_rendering = False
        if self._update_pending:
            QtCore.QTimer.singleShot(0, self._update_preview)

    def _on_slide_clicked(self, index):
        """
        Move the cursor to the start of the slide clicked in the slide list.
        """
        if not 0 <= index < len(self._slides):
            return
        block = self.text_edit.document().findBlockByNumber(self._slides[index].blocks[0])
        self.text_edit.setTextCursor(QtGui.QTextCursor(block))
        self.text_edit.setFocus()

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
        self.text_edit.setFocus()

    def cleanup(self):
        """
        Clean up the preview display when the widget is being destroyed.
        """
        self._overflow_timer.stop()
        self._update_pending = False
        if self._preview_debounce_timer is not None:
            self._preview_debounce_timer.stop()
        if self._preview_display:
            self._preview_display.deregister_display()
            self._preview_display.close()
            self._preview_display.deleteLater()
            self._preview_display = None
            self._is_preview_ready = False
