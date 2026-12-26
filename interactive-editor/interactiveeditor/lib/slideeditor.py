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
What the interactive editors of songs and custom slides share: a text editor in which splits between slides are drawn
as rules, next to a grid with a picture of each slide and the backgrounds to give them.

How the text is divided into slides differs. Subclasses of :class:`SlideTextEdit` and :class:`SlideEditorWidget` say so.
"""
import logging
import re
from collections import namedtuple

from PyQt5 import QtCore, QtGui, QtWidgets

from openlp.core.common import CONTROL_CHARS
from openlp.core.common.i18n import translate
from openlp.core.common.registry import Registry
from openlp.core.display.screens import ScreenList
from openlp.core.lib.formattingtags import FormattingTags
from openlp.core.lib.ui import critical_error_message_box
from openlp.core.widgets.edits import SpellTextEdit

from .backgrounds import BackgroundStore, Part, color_background, find_media, list_media, \
    remove_media
from .library import library_path
from .lyricsformatting import applied_tags, insert_tagged_text, tags_of, toggle_tag
from .slidegrid import AFTER, ALL, BEFORE, COLORS, ONLY, SECTION, BackgroundTray, SlideGrid, add_file, \
    background_name, has_background, media_filter, take_background
from .slidehighlighter import OPTIONAL_SPLIT, SlideHighlighter

log = logging.getLogger(__name__)

# How many names a message lists
MOST_NAMES = 10

PREVIEW_DEBOUNCE_MS = 300
# Paging the slides renders every slide, so it waits a little longer after typing stops than the Preview panel does
OVERFLOW_CHECK_DEBOUNCE_MS = 500
# The text and the slides share the width 40:60, whatever the window's size
TEXT_SHARE = 40
SLIDES_SHARE = 60
# Custom property of a line's block format: the background of the slide it is on. It is on all lines of a part of the
# text, so that both halves have it when the part is split, and the first line decides. As it is part of the document,
# it moves along with the text, and can be undone.
BACKGROUND_PROPERTY = QtGui.QTextFormat.Property.UserProperty + 2
# The size of the text in the editor, in percent of the rest of the form's
TEXT_SIZES = (100, 125, 150, 175, 200, 250, 300)
DEFAULT_TEXT_SIZE = 150


FORCED = 'forced'
OPTIONAL = 'optional'
# A slide split found in the editor: its kind (FORCED or OPTIONAL) and, for a forced split, the number of the slide
# that starts after it (optional splits only split when the text does not fit, so they get none)
SlideSplit = namedtuple('SlideSplit', ['kind', 'number'])
# A slide as shown on screen: the label of the part of the text it is from (a verse_def such as 'c1', or a number), the
# editor block numbers of its lines, its text with formatting tags ('\n' between lines), whether that part had to be
# split because it did not fit; and the block number of the first line of its part, which has the background
EditorSlide = namedtuple('EditorSlide', ['label', 'blocks', 'text', 'overflows', 'part'], defaults=[None])


def _page_lines(lines, pages):
    """
    Find the lines that are on each page. The Renderer leaves out empty lines at the start or end of some pages.

    :param lines: The paged lines as (block number, tagged text) pairs
    :param pages: The Renderer's pages
    :return: A list with, for each page, its lines and the empty lines left out next to it, as two lists of such pairs;
        None when the pages do not match the lines
    """
    def empty_lines(texts):
        return next((index for index, text in enumerate(texts) if text), len(texts))

    result = []
    position = 0
    for page in pages:
        page_texts = page.split('<br>')
        left_out = empty_lines([text for _number, text in lines[position:]]) - empty_lines(page_texts)
        if left_out < 0:
            return None
        start = position + left_out
        end = start + len(page_texts)
        if end > len(lines):
            return None
        if result:
            result[-1][1].extend(lines[position:start])
            result.append((lines[start:end], []))
        else:
            result.append((lines[start:end], lines[position:start]))
        position = end
    if not result or any(text for _number, text in lines[position:]):
        return None
    result[-1][1].extend(lines[position:])
    return result


def page_part(label, part, paginate):
    """
    The slides of one part of the text: the lines between two forced splits.

    :param label: The label for the slides
    :param part: The part's lines as (block number, tagged text) pairs; optional split markers have text None
    :param paginate: The Renderer's pagination (text -> pages), or None to show the part as one slide
    :return: A list of EditorSlide; empty when the part has no lines
    """
    lines = [(number, line) for number, line in part if line is not None]
    if not lines:
        return []
    # A split with no text before or after it splits nothing
    while part[0][1] is None:
        part = part[1:]
    while part[-1][1] is None:
        part = part[:-1]
    paged = [(lines, [])]
    overflows = False
    if paginate and any(line for _number, line in lines):
        part_text = '\n'.join(OPTIONAL_SPLIT if line is None else line for _number, line in part)
        pages = paginate(part_text)
        paged = _page_lines(lines, pages) or paged
        # Only a split the Renderer had to make itself means the text does not fit; optional splits are intended
        pieces = re.split(r'\n{marker}\n'.format(marker=re.escape(OPTIONAL_SPLIT)), part_text)
        overflows = len(pages) > len(pieces) or (len(pieces) > 1 and any(len(paginate(p)) > 1 for p in pieces))
    return [EditorSlide(label, sorted(number for number, _line in shown + left_out),
                        '\n'.join(line for _number, line in shown), overflows, lines[0][0])
            for shown, left_out in paged]


def _names_text(backgrounds):
    """
    The names of some backgrounds, for a message.
    """
    names = [background_name(background) for background in backgrounds]
    return ', '.join(names[:MOST_NAMES]) + (', ...' if len(names) > MOST_NAMES else '')


class SlideTextEdit(SpellTextEdit):
    """
    The interactive editor's text box: a SpellTextEdit that shows formatting tags as styling and draws a rule across
    each line that splits a slide.
    """
    # The lines that Backspace and Delete remove as a whole
    split_markers = (OPTIONAL_SPLIT,)

    def __init__(self, editor, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._editor = editor
        # Whether a line splits a slide depends on the lines around it, so redraw the rules on every change
        self.textChanged.connect(self.viewport().update)
        self._form_point_size = self.font().pointSizeF()
        # The lines a background that is dragged would be dropped on
        self._drop_blocks = ()
        self._setup_margin()
        self.set_text_size(DEFAULT_TEXT_SIZE)

    def _setup_margin(self):
        """
        Create what is shown in the margin to the left of the text, if anything.
        """

    def find_splits(self):
        """
        Find the lines that split the text into slides.

        :return: {block number of the line: SlideSplit}
        """
        raise NotImplementedError

    def set_text_size(self, percent):
        """
        Set the size of the text on screen, in percent of the form's. The slide rules follow it; the text itself and
        its slides do not change.
        """
        self.text_size = min(TEXT_SIZES, key=lambda size: abs(size - percent))
        font = QtGui.QFont(self.font())
        font.setPointSizeF(self._form_point_size * self.text_size / 100)
        self.setFont(font)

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

    def paintEvent(self, event):
        """
        Draw the text, then a rule across each slide split: dashed and labelled with the next slide's number for a
        forced split, dotted and labelled "optional split" for an optional one.
        """
        super().paintEvent(event)
        self._paint_drop_target()
        splits = self.find_splits()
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

    def _paint_drop_target(self):
        if not self._drop_blocks:
            return
        painter = QtGui.QPainter(self.viewport())
        color = self.palette().color(QtGui.QPalette.ColorRole.Highlight)
        color.setAlpha(90)
        for block, top, bottom in self._visible_blocks():
            if block.blockNumber() in self._drop_blocks:
                painter.fillRect(QtCore.QRectF(0, top, self.viewport().width(), bottom - top), color)
        painter.end()

    def _set_drop_blocks(self, blocks):
        if blocks != self._drop_blocks:
            self._drop_blocks = blocks
            self.viewport().update()

    def dragEnterEvent(self, event):
        if has_background(event.mimeData()):
            event.setDropAction(QtCore.Qt.DropAction.CopyAction)
            event.accept()
        else:
            super().dragEnterEvent(event)

    def dragMoveEvent(self, event):
        if not has_background(event.mimeData()):
            super().dragMoveEvent(event)
            return
        blocks = self._editor.lines_for_background(self.cursorForPosition(event.pos()).blockNumber())
        self._set_drop_blocks(blocks)
        if blocks:
            event.setDropAction(QtCore.Qt.DropAction.CopyAction)
            event.accept()
        else:
            event.ignore()

    def dragLeaveEvent(self, event):
        self._set_drop_blocks(())
        super().dragLeaveEvent(event)

    def dropEvent(self, event):
        if not has_background(event.mimeData()):
            super().dropEvent(event)
            return
        self._set_drop_blocks(())
        background = take_background(event.mimeData())
        if background:
            event.setDropAction(QtCore.Qt.DropAction.CopyAction)
            event.accept()
            self._editor.drop_on_line(self.cursorForPosition(event.pos()).blockNumber(), background)
        else:
            event.ignore()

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
        Backspace and Delete remove the marker line of a split as a whole.
        """
        if event.key() in (QtCore.Qt.Key.Key_Backspace, QtCore.Qt.Key.Key_Delete) and \
                self._delete_split_marker(event.key() == QtCore.Qt.Key.Key_Backspace):
            event.accept()
            return
        super().keyPressEvent(event)

    def _delete_split_marker(self, is_backspace):
        """
        Remove the split marker line that Backspace or Delete would otherwise break up: the line the cursor
        is on, or the one it is about to be joined with.

        :param is_backspace: Whether to look before the cursor, and not after it
        :return: Whether there was one to remove
        """
        cursor = self.textCursor()
        if cursor.hasSelection():
            return False
        block = cursor.block()
        on_marker = block.text().strip() in self.split_markers
        if not on_marker:
            if not (cursor.atBlockStart() if is_backspace else cursor.atBlockEnd()):
                return False
            block = block.previous() if is_backspace else block.next()
            if not block.isValid() or block.text().strip() not in self.split_markers:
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


class SlideEditorWidget(QtWidgets.QWidget):
    """
    A split-screen widget with a text editor on the left, and on the right the slides it makes in a grid, with the
    backgrounds to give them under it.
    """
    text_edit_class = SlideTextEdit
    highlighter_class = SlideHighlighter
    # Whether the slides are in sections, such as the verses of a song
    has_sections = False
    # The content (see get_content), the name of the theme and the index of the slide the cursor is in
    interactiveDataChanged = QtCore.pyqtSignal(list, str, int)
    # The labels (e.g. 'C1') of the parts of the text that have a slide too long for the screen; empty when all fit
    overflowChanged = QtCore.pyqtSignal(list)
    # Emitted after the slides were rebuilt from the text, e.g. when sections were added, removed or renamed
    slidesChanged = QtCore.pyqtSignal()

    def get_content(self):
        """
        The text in the editor, as a list in the form it is saved in.
        """
        raise NotImplementedError

    def build_slides(self, paginate=None):
        """
        Work out the slides the text will be shown as, paged the way the Renderer pages them on screen (optional splits
        are only used when the text does not fit).

        :param paginate: The Renderer's pagination (text -> pages), or None to show each part as one slide
        :return: A list of EditorSlide, in order
        """
        raise NotImplementedError

    def as_shown(self, text):
        """
        The text of a slide as OpenLP puts it on the screen, when that is not as it was typed.
        """
        return text

    def slide_at(self, block_number):
        """
        The index of the slide that the given editor line belongs to. A line between slides belongs to the slide before
        it.

        :return: The slide index, or None when there are no slides
        """
        if not self._slides:
            return None
        for index, slide in enumerate(self._slides):
            if block_number in slide.blocks:
                return index
        earlier = [index for index, slide in enumerate(self._slides) if slide.blocks[0] <= block_number]
        return earlier[-1] if earlier else 0

    def insert_slide_split(self):
        """
        Start a new slide at the cursor.
        """
        raise NotImplementedError

    def insert_optional_split(self):
        """
        Add an optional split at the cursor: the slide is only split there when the text does not fit on one slide.
        """
        raise NotImplementedError

    def __init__(self, parent=None):
        super().__init__(parent)
        self._current_theme_data = None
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
        Set up the splitter layout with the text editor and the slides.
        """
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        # Splitter
        self.splitter = QtWidgets.QSplitter(QtCore.Qt.Orientation.Horizontal, self)
        # Left: text editor, under the form's editing tools (see set_toolbar)
        # Both are in one frame, like the grid's, so that the two panels line up
        self.text_container = QtWidgets.QFrame(self)
        self.text_container.setFrameShape(QtWidgets.QFrame.Shape.StyledPanel)
        self.text_container.setFrameShadow(QtWidgets.QFrame.Shadow.Sunken)
        self.text_layout = QtWidgets.QVBoxLayout(self.text_container)
        self.text_layout.setContentsMargins(0, 0, 0, 0)
        self.text_layout.setSpacing(0)
        self.text_edit = self.text_edit_class(self, self, formatting_tags_allowed=True)
        self.text_edit.setObjectName('interactive_text_edit')
        self.text_edit.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        # Replace the default highlighter with our highlighter
        self._setup_highlighter()
        self.text_layout.addWidget(self.text_edit)
        self.splitter.addWidget(self.text_container)
        # Right: the slides, which take all the height they can get, and the backgrounds
        self.slides_container = QtWidgets.QWidget(self)
        slides_layout = QtWidgets.QVBoxLayout(self.slides_container)
        slides_layout.setContentsMargins(0, 0, 0, 0)
        self.slide_list = SlideGrid(self.slides_container, self.ratio)
        self.slide_list.list.slideClicked.connect(self._on_slide_clicked)
        self.slide_list.list.backgroundDropped.connect(self._on_background_dropped)
        self.slide_list.list.menuRequested.connect(self._on_menu_requested)
        self.slide_list.list.removeClicked.connect(lambda row: self.set_slide_background(row, ONLY, None))
        self.slide_list.viewChosen.connect(
            lambda view: Registry().get('settings').setValue('interactive_editor/slide view', view))
        slides_layout.addWidget(self.slide_list, 1)
        self.background_tray = BackgroundTray(self.slides_container)
        # (Queued, as adding one fills the list again, which has to be done with the click first)
        self.background_tray.media_list.addClicked.connect(self.choose_file, QtCore.Qt.ConnectionType.QueuedConnection)
        self.background_tray.color_list.addClicked.connect(self.choose_color,
                                                           QtCore.Qt.ConnectionType.QueuedConnection)
        self.background_tray.media_list.filesDropped.connect(self.add_files)
        for tray_list in self.background_tray.lists():
            tray_list.itemDoubleClicked.connect(self._on_tray_double_clicked)
            tray_list.customContextMenuRequested.connect(
                lambda position, tray_list=tray_list: self._on_tray_menu(tray_list, position))
        slides_layout.addWidget(self.background_tray)
        self.splitter.addWidget(self.slides_container)
        self.splitter.setStretchFactor(0, TEXT_SHARE)
        self.splitter.setStretchFactor(1, SLIDES_SHARE)
        self.splitter.setSizes([TEXT_SHARE * 10, SLIDES_SHARE * 10])
        layout.addWidget(self.splitter)
        # The slides follow the cursor at once. The Preview panel does a little later, as it may have to render them
        self._preview_debounce_timer = QtCore.QTimer(self)
        self._preview_debounce_timer.setSingleShot(True)
        self._preview_debounce_timer.setInterval(PREVIEW_DEBOUNCE_MS)
        self._preview_debounce_timer.timeout.connect(self._update_preview)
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
        self.text_layout.insertWidget(0, toolbar)

    def _load_text(self, insert):
        """
        Replace the text in the editor, and start at the top of it, on its first slide.

        :param insert: Called with a cursor in the empty editor to insert the text at
        """
        # The form is reused, so forget the last slides: they would show until the new ones are paged
        self._slides = []
        self.slide_list.set_slides([], self._current_theme_data, self.screen_height)
        self.text_edit.setPlainText('')
        insert(QtGui.QTextCursor(self.text_edit.document()))
        self.text_edit.moveCursor(QtGui.QTextCursor.MoveOperation.Start)
        self.text_edit.setCurrentCharFormat(QtGui.QTextCharFormat())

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
        Replace the SpellTextEdit's default highlighter with highlighter_class.
        """
        if getattr(self.text_edit, 'highlighter', None):
            # Otherwise the spelling highlighter stays attached to the document as well
            self.text_edit.highlighter.setDocument(None)
        highlighter = self.highlighter_class(self.text_edit.document())
        if hasattr(self.text_edit, 'dictionary'):
            highlighter.spelling_dictionary = self.text_edit.dictionary
        self.text_edit.highlighter = highlighter

    def set_theme(self, theme_name):
        """
        Set the theme of the slides.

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
            self._show_slides()
            self._update_preview()
        except Exception:
            log.exception('Could not set theme: {name}'.format(name=theme_name))

    def refresh_slides(self):
        """
        Rebuild the slides from the text: paged the way the Renderer pages them on screen (when it is available),
        shown in the slide list, and ``overflowChanged`` tells which parts are too long for the screen.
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
                paginate = lambda text: renderer.format_slide(self.as_shown(text), None)  # noqa: E731
            except Exception:
                log.exception('Could not prepare the Renderer for paging the slides')
        try:
            self._slides = self.build_slides(paginate)
        except Exception:
            log.exception('Could not page the slides; showing each part as one slide')
            paginate = None
            self._slides = self.build_slides()
        self._show_slides()
        if paginate:
            overflowing = []
            for slide in self._slides:
                label = slide.label.upper()
                if slide.overflows and label not in overflowing:
                    overflowing.append(label)
            self.overflowChanged.emit(overflowing)
        self.slidesChanged.emit()

    def _show_slides(self):
        """
        Show the slides in the grid as they are, with their backgrounds.
        """
        self.slide_list.set_slides([slide._replace(text=self.as_shown(slide.text)) for slide in self._slides],
                                   self._current_theme_data, self.screen_height,
                                   [self._background_at(slide.part) for slide in self._slides])

    def show_editor(self):
        """
        Called when the editor is shown with other text: page its slides at once, and show the backgrounds there are.
        """
        self.show_tray()
        self.background_tray.set_collapsed(True)
        self.slide_list.set_view(Registry().get('settings').value('interactive_editor/slide view'))
        QtCore.QTimer.singleShot(0, self.refresh_slides)

    def current_slide_index(self):
        """
        The index of the slide the cursor is in, or None when there are no slides.
        """
        return self.slide_at(self.text_edit.textCursor().blockNumber())

    def _on_cursor_changed(self):
        """
        Called when the cursor position changes: go to its slide.
        """
        if not self._is_paging:
            self.slide_list.select_slide(self.current_slide_index())
        self._preview_debounce_timer.start()

    def _update_preview(self):
        """
        Show the slide under the cursor in the slide list, and tell a linked controller.
        """
        if self._is_paging:
            # This is done once the slides are paged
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
            # Emit signal for external controllers with the overall slide index
            theme_name = self._current_theme_data.theme_name if self._current_theme_data else ''
            self.interactiveDataChanged.emit(self.get_content(), theme_name, index or 0)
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

    def cleanup(self):
        """
        Stop what is still to be done, when the editor is left.
        """
        self._overflow_timer.stop()
        self._preview_debounce_timer.stop()
        self._update_pending = False

    # ---- Backgrounds ---------------------------------------------------------------------------------------------

    def _part_slides(self):
        """
        The parts of the text as they are now, each as one EditorSlide.
        """
        return self.build_slides()

    def _background_at(self, block_number):
        return self.text_edit.document().findBlockByNumber(block_number).blockFormat().property(BACKGROUND_PROPERTY) \
            or None

    def _set_background_of(self, parts, backgrounds):
        """
        Put backgrounds on the lines of parts, as one step for undo.
        """
        cursor = QtGui.QTextCursor(self.text_edit.document())
        cursor.beginEditBlock()
        for part, background in zip(parts, backgrounds):
            for number in part.blocks:
                block = self.text_edit.document().findBlockByNumber(number)
                block_format = QtGui.QTextBlockFormat(block.blockFormat())
                if background:
                    block_format.setProperty(BACKGROUND_PROPERTY, background)
                else:
                    block_format.clearProperty(BACKGROUND_PROPERTY)
                cursor.setPosition(block.position())
                cursor.setBlockFormat(block_format)
        cursor.endEditBlock()

    def get_parts(self):
        """
        The parts of the text with their backgrounds, as a list of Part.
        """
        return [Part(part.label if self.has_sections else '', part.text, self._background_at(part.part))
                for part in self._part_slides()]

    def set_backgrounds(self, backgrounds):
        """
        Show saved backgrounds, after the text was loaded. This is not an edit, so it cannot be undone.

        :param backgrounds: The background of each part, or None
        """
        if any(backgrounds):
            self._set_background_of(self._part_slides(), backgrounds)
        self.text_edit.document().clearUndoRedoStacks()

    def _parts_in(self, parts, index, scope):
        """
        The parts that get a background.

        :param parts: All parts
        :param index: The one it was chosen for
        :param scope: ONLY, BEFORE, AFTER, SECTION or ALL
        """
        return [part for number, part in enumerate(parts) if scope == ALL or number == index or
                scope == BEFORE and number < index or scope == AFTER and number > index or
                scope == SECTION and part.label == parts[index].label]

    def _apply_background(self, parts, background):
        self._set_background_of(parts, [background] * len(parts))
        # At once: paging the slides again would take a moment, and their text is the same
        self._show_slides()
        self._update_preview()

    def set_slide_background(self, row, scope, background):
        """
        Give a slide in the grid, and others with it, a background.

        :param row: The slide
        :param scope: ONLY, BEFORE, AFTER, SECTION or ALL
        :param background: The background, or None for the theme's
        """
        if not 0 <= row < len(self._slides):
            return
        if background:
            background = self._take_from_library(background)
            if not background:
                return
        parts = self._part_slides()
        # When the text was changed a moment ago the grid may be behind, so look for the nearest
        index = min(range(len(parts)), key=lambda number: abs(parts[number].part - self._slides[row].part),
                    default=None)
        if index is not None:
            self._apply_background(self._parts_in(parts, index, scope), background)

    def _parts_with(self, backgrounds):
        """
        The parts that have one of some backgrounds. One in OpenLP's library is on slides as the copy made when it was
        used.
        """
        parts = [part for part in self._part_slides() if self._background_at(part.part)]
        if not parts:
            return []
        on_slides = set()
        for background in backgrounds:
            path = library_path(background)
            try:
                on_slides.add(find_media(path) if path else background)
            except OSError:
                log.exception('Could not read %s', path)
        return [part for part in parts if self._background_at(part.part) in on_slides]

    def remove_from_slides(self, backgrounds):
        """
        Give all slides that have one of some backgrounds that of the theme.
        """
        parts = self._parts_with(backgrounds)
        if parts:
            self._apply_background(parts, None)

    def _parts_at_line(self, block_number):
        """
        The parts that get a background dropped on a line: the one it is in.
        """
        return [part for part in self._part_slides() if block_number in part.blocks]

    def lines_for_background(self, block_number):
        """
        The numbers of the lines on the slides that get a background dropped on a line.
        """
        return tuple(number for part in self._parts_at_line(block_number) for number in part.blocks)

    def drop_on_line(self, block_number, background):
        parts = self._parts_at_line(block_number)
        background = self._take_from_library(background) if parts else None
        if background:
            self._apply_background(parts, background)
            self.show_tray()

    def _on_background_dropped(self, row, scope, background):
        self.set_slide_background(row, scope, background)
        # It may have been a file from another program
        self.show_tray()

    def _section_name(self, label):
        """
        The name of a section, for the menu.
        """
        return label

    def create_background_menu(self, row):
        """
        The menu of a slide in the grid.
        """
        menu = QtWidgets.QMenu(self)
        slide = self._slides[row]
        selected = self.background_tray.selected()
        if selected:
            scopes = [(ONLY, translate('InteractiveEditorPlugin', 'This slide only')),
                      (AFTER, translate('InteractiveEditorPlugin', 'This slide and those after')),
                      (BEFORE, translate('InteractiveEditorPlugin', 'This slide and those before'))]
            if self.has_sections:
                scopes.append((SECTION, translate('InteractiveEditorPlugin', 'All of {section}').format(
                    section=self._section_name(slide.label))))
            scopes.append((ALL, translate('InteractiveEditorPlugin', 'All slides')))
            menu.addSection(translate('InteractiveEditorPlugin', 'Use "{background}" for').format(
                background=background_name(selected).replace('&', '&&')))
            for scope, text in scopes:
                menu.addAction(text, lambda scope=scope: self.set_slide_background(row, scope, selected))
            menu.addSeparator()
        menu.addAction(translate('InteractiveEditorPlugin', 'Choose Image or Video...'),
                       lambda: self._choose_for_slide(row, self.choose_file))
        menu.addAction(translate('InteractiveEditorPlugin', 'Choose Colour...'),
                       lambda: self._choose_for_slide(row, self.choose_color))
        menu.addSeparator()
        remove = menu.addAction(translate('InteractiveEditorPlugin', "Use the Theme's Background"),
                                lambda: self.set_slide_background(row, ONLY, None))
        background = self._background_at(slide.part)
        remove.setEnabled(background is not None)
        if background:
            menu.addAction(translate('InteractiveEditorPlugin', 'Remove "{background}" from All Slides').format(
                background=background_name(background).replace('&', '&&')),
                lambda: self.remove_from_slides([background]))
        remove_all = menu.addAction(translate('InteractiveEditorPlugin', "Use the Theme's Background for All Slides"),
                                    lambda: self.set_slide_background(row, ALL, None))
        remove_all.setEnabled(any(part.background for part in self.get_parts()))
        return menu

    def _on_menu_requested(self, row, position):
        self._on_slide_clicked(row)
        menu = self.create_background_menu(row)
        menu.exec(position)
        menu.deleteLater()

    def _choose_for_slide(self, row, choose):
        background = choose()
        if background:
            self.set_slide_background(row, ONLY, background)

    # ---- The tray ------------------------------------------------------------------------------------------------

    def show_tray(self):
        """
        Show the images, videos and colours there are now.
        """
        self.background_tray.show_backgrounds(list_media(), [
            color_background(QtGui.QColor(color)) for color in [*COLORS, *self._own_colors()]])

    @staticmethod
    def _own_colors():
        return Registry().get('settings').value('interactive_editor/background colours') or []

    def _set_own_colors(self, colors):
        Registry().get('settings').setValue('interactive_editor/background colours', colors)
        self.show_tray()

    def add_files(self, paths):
        """
        Add images and videos to the tray.

        :return: The background of the last one, or None
        """
        background, failed = None, []
        for path in paths:
            added = add_file(path)
            if added:
                background = added
            else:
                failed.append(str(path))
        self.show_tray()
        if background:
            self.background_tray.select(background)
        if failed:
            self._show_unusable('\n'.join(failed))
        return background

    @staticmethod
    def _show_unusable(paths):
        critical_error_message_box(message=translate(
            'InteractiveEditorPlugin', 'This file could not be used:\n{path}').format(path=paths))

    def _take_from_library(self, background):
        """
        Add a file in one of OpenLP's libraries to the tray, now that it is used. Other backgrounds are there already.

        :return: The background to use, or None when it cannot be
        """
        path = library_path(background)
        if not path:
            return background
        added = add_file(path)
        if added:
            self.show_tray()
        else:
            # Later, as it may be a drop, which has to end first
            QtCore.QTimer.singleShot(0, lambda: self._show_unusable(path))
        return added

    def choose_file(self):
        """
        Let the user choose images and videos, and add them to the tray.

        :return: The background of the last one, or None
        """
        paths, _filter = QtWidgets.QFileDialog.getOpenFileNames(
            self, translate('InteractiveEditorPlugin', 'Add Images and Videos'), '', media_filter())
        return self.add_files(paths) if paths else None

    def choose_color(self):
        """
        Let the user choose a colour, and add it to the tray.

        :return: The background, or None
        """
        color = QtWidgets.QColorDialog.getColor(QtGui.QColor(COLORS[2]), self)
        if not color.isValid():
            return None
        own_colors = self._own_colors()
        if color.name() not in (*COLORS, *own_colors):
            self._set_own_colors([*own_colors, color.name()])
        background = color_background(color)
        self.background_tray.select(background)
        return background

    def _on_tray_double_clicked(self, item):
        background = item.data(QtCore.Qt.ItemDataRole.UserRole)
        # (The item to add one has none)
        if self._slides and background:
            self.set_slide_background(0, ALL, background)

    def create_tray_menu(self, tray_list, item):
        """
        The menu of a background in the tray, or of all that are selected when it is one of them.
        """
        background = item.data(QtCore.Qt.ItemDataRole.UserRole)
        backgrounds = tray_list.all_selected() if item.isSelected() else [background]
        menu = QtWidgets.QMenu(self)
        if len(backgrounds) == 1:
            menu.addAction(translate('InteractiveEditorPlugin', 'Use for All Slides'),
                           lambda: self._on_tray_double_clicked(item))
        remove = menu.addAction(translate('InteractiveEditorPlugin', 'Remove from Slides'),
                                lambda: self.remove_from_slides(backgrounds))
        remove.setEnabled(bool(self._parts_with(backgrounds)))
        # (What is in OpenLP's libraries is not for this editor to remove)
        if tray_list is self.background_tray.media_list:
            menu.addAction(translate('InteractiveEditorPlugin', 'Delete'),
                           lambda: self.delete_files(backgrounds))
        elif tray_list is self.background_tray.color_list:
            # Only the user's own: the others are always there
            kept = [color for color in self._own_colors() if color_background(QtGui.QColor(color)) not in backgrounds]
            remove = menu.addAction(translate('InteractiveEditorPlugin', 'Delete'),
                                    lambda: self._set_own_colors(kept))
            remove.setEnabled(len(kept) < len(self._own_colors()))
        return menu

    def _on_tray_menu(self, tray_list, position):
        item = tray_list.itemAt(position)
        # (The item to add one has no background)
        if not item or not item.data(QtCore.Qt.ItemDataRole.UserRole):
            return
        menu = self.create_tray_menu(tray_list, item)
        menu.exec(tray_list.viewport().mapToGlobal(position))
        menu.deleteLater()

    def delete_files(self, backgrounds):
        """
        Remove images and videos from the tray, once the user agrees: slides that have them get the theme's background.
        """
        uses = BackgroundStore().count_uses(*backgrounds)
        if len(backgrounds) == 1:
            question = translate('InteractiveEditorPlugin', 'Delete "{name}" from the backgrounds?').format(
                name=background_name(backgrounds[0]))
        else:
            question = translate('InteractiveEditorPlugin', 'Delete these {count} files from the backgrounds?').format(
                count=len(backgrounds)) + '\n\n' + _names_text(backgrounds)
        if uses:
            question += '\n\n' + translate(
                'InteractiveEditorPlugin', 'Songs or custom slides that use this: {count}. They will show the '
                "background of their theme instead.").format(count=uses)
        buttons = QtWidgets.QMessageBox.StandardButton
        if QtWidgets.QMessageBox.question(self, translate('InteractiveEditorPlugin', 'Delete Background'), question,
                                          buttons.Yes | buttons.No, buttons.No) != buttons.Yes:
            return
        failed = []
        for background in backgrounds:
            try:
                remove_media(background)
            except OSError:
                log.exception('Could not remove %s', background)
                failed.append(background)
        if failed:
            critical_error_message_box(message=translate(
                'InteractiveEditorPlugin', 'This could not be deleted. It may be on the screen now.') +
                '\n\n' + _names_text(failed))
        self.show_tray()
        self.slide_list.forget_thumbnails()
