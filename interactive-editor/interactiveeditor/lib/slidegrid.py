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
The slides next to the text of the interactive editor: small pictures of them all in a grid, or a large one of the
current slide with the others in a strip under it; and the backgrounds that can be dragged onto them.
"""
import json
import logging
from collections import namedtuple
from pathlib import Path

from PyQt5 import QtCore, QtGui, QtWidgets

from openlp.core.common.i18n import translate
from openlp.core.display.render import remove_chords, remove_tags

from .backgrounds import IMAGE, IMAGE_SUFFIXES, VIDEO, VIDEO_SUFFIXES, add_media, background_color, \
    background_image, is_media_file
from .icons import editor_icon
from .library import has_library, library_path, list_library
from .lyricsformatting import insert_tagged_text
from .switchstyle import switch_style
from .videostills import make_stills

log = logging.getLogger(__name__)

WARNING_COLOR = '#F44336'
MINIMUM_SLIDE_WIDTH = 240
STRIP_SLIDE_WIDTH = 128
# How the slides of a list are laid out: as many as fit next to each other, all in one row, or one as large as possible
GRID, STRIP, SINGLE = 'grid', 'strip', 'single'
# The views to choose from, as in the settings
ALL_SLIDES, CURRENT_SLIDE = 'all', 'current'
SLIDE_BORDER = 3
SLIDE_PADDING = 2
# OpenLP's themes have their sizes in points, and a display page has 96 pixels to the inch
PIXELS_PER_POINT = 4 / 3
BACKGROUND_MIME = 'application/x-openlp-slide-background'
# Which slides get a background
ONLY, BEFORE, AFTER, SECTION, ALL = 'only', 'before', 'after', 'section', 'all'
# The parts of a slide's width where a background is dropped for this slide and those before or after it
SIDE_SHARE = 0.27
COLORS = ('#000000', '#3a3a3a', '#1d3f66', '#17555c', '#1f4a35', '#6b4a1d', '#5e2226', '#46285f')
TILE_SIZE = QtCore.QSize(80, 45)
# The text on the slides and in the tray has to fit in places of a fixed size, and the font of lists differs a lot
# between systems
SMALL_TEXT_PIXELS = 12

# A slide in the grid: the EditorSlide and its background, or None for the theme's
GridSlide = namedtuple('GridSlide', ['slide', 'background'])


def _small_font():
    font = QtGui.QFont(QtWidgets.QApplication.font())
    font.setPixelSize(SMALL_TEXT_PIXELS)
    return font


# ---- Pictures of slides ----------------------------------------------------------------------------------------------

def _theme_value(theme, name, default=None):
    value = getattr(theme, name, default) if theme is not None else default
    return default if value is None else value


def load_image(path, size):
    """
    An image scaled and cut to fill a size, as a display does with a background. The last ones are kept: all slides of
    a song usually have the same.

    :return: A QPixmap, or None when it cannot be read
    """
    path = Path(path)
    try:
        key = 'slide-background:{path}:{time}:{width}x{height}'.format(
            path=path, time=path.stat().st_mtime_ns, width=size.width(), height=size.height())
    except OSError:
        return None
    pixmap = QtGui.QPixmapCache.find(key)
    if pixmap is None:
        reader = QtGui.QImageReader(str(path))
        reader.setAutoTransform(True)
        image = reader.read()
        if image.isNull():
            return None
        image = image.scaled(size, QtCore.Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                             QtCore.Qt.TransformationMode.SmoothTransformation)
        pixmap = QtGui.QPixmap.fromImage(image.copy(QtCore.QRect(
            QtCore.QPoint((image.width() - size.width()) // 2, (image.height() - size.height()) // 2), size)))
        QtGui.QPixmapCache.insert(key, pixmap)
    return pixmap


def paint_background(painter, background, size):
    """
    Paint a background of a single slide.

    :return: Whether it could be; the theme's shows otherwise, also on the screen
    """
    rect = QtCore.QRect(QtCore.QPoint(0, 0), size)
    color = background_color(background)
    if color:
        painter.fillRect(rect, color)
        return True
    path = background_image(background)
    pixmap = load_image(path, size) if path else None
    if not pixmap:
        return False
    painter.drawPixmap(0, 0, pixmap)
    return True


def _paint_theme_background(painter, theme, size):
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
        pixmap = load_image(_theme_value(theme, 'background_filename'), size)
        if pixmap:
            painter.drawPixmap(0, 0, pixmap)


def _slide_document(slide, theme, width):
    """
    The text of a slide in the theme's font, with its formatting tags, in the size it has on the screen.
    """
    size = int(_theme_value(theme, 'font_main_size', 40)) * PIXELS_PER_POINT
    font = QtGui.QFont(str(_theme_value(theme, 'font_main_name', 'Arial')))
    font.setPixelSize(max(1, round(size)))
    font.setBold(bool(_theme_value(theme, 'font_main_bold', False)))
    font.setItalic(bool(_theme_value(theme, 'font_main_italics', False)))
    font.setLetterSpacing(QtGui.QFont.SpacingType.AbsoluteSpacing,
                          int(_theme_value(theme, 'font_main_letter_adjustment', 0)))
    document = QtGui.QTextDocument()
    document.setDocumentMargin(0)
    document.setDefaultFont(font)
    option = document.defaultTextOption()
    option.setAlignment({0: QtCore.Qt.AlignmentFlag.AlignLeft, 1: QtCore.Qt.AlignmentFlag.AlignRight,
                         3: QtCore.Qt.AlignmentFlag.AlignJustify}.get(
        int(_theme_value(theme, 'display_horizontal_align', 2)), QtCore.Qt.AlignmentFlag.AlignHCenter))
    option.setWrapMode(QtGui.QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
    document.setDefaultTextOption(option)
    cursor = QtGui.QTextCursor(document)
    line_height = size * (100 + int(_theme_value(theme, 'font_main_line_adjustment', 0))) / 100
    block_format = QtGui.QTextBlockFormat()
    block_format.setLineHeight(line_height, QtGui.QTextBlockFormat.LineHeightTypes.FixedHeight)
    cursor.setBlockFormat(block_format)
    insert_tagged_text(cursor, remove_chords(slide.text))
    document.setTextWidth(width)
    return document


def _baseline_correction(document):
    """
    How much lower the text has to be drawn than Qt does. A display page puts half of the space between lines above a
    line and half below it, and Qt puts all of it above.
    """
    document.size()   # This makes the lines
    block = document.firstBlock()
    line = block.layout().lineAt(0)
    if not line.isValid():
        return 0
    metrics = QtGui.QFontMetricsF(document.defaultFont())
    line_height = block.blockFormat().lineHeight()
    return (line_height + metrics.ascent() - metrics.descent()) / 2 - line.y() - line.ascent()


def _draw_text(painter, document, color, offsets=((0, 0),), is_shadow=False):
    """
    Draw the text, once for each offset.

    :param color: The colour of text without a colour of its own, or of all text when it is a shadow
    """
    if is_shadow:
        document = document.clone()
        cursor = QtGui.QTextCursor(document)
        cursor.select(QtGui.QTextCursor.SelectionType.Document)
        char_format = QtGui.QTextCharFormat()
        char_format.setForeground(color)
        char_format.setBackground(QtGui.QBrush(QtCore.Qt.BrushStyle.NoBrush))
        cursor.mergeCharFormat(char_format)
    context = QtGui.QAbstractTextDocumentLayout.PaintContext()
    context.palette.setColor(QtGui.QPalette.ColorRole.Text, color)
    for x, y in offsets:
        painter.save()
        painter.translate(x, y)
        document.documentLayout().draw(painter, context)
        painter.restore()


def _paint_text(painter, slide, theme, scale):
    x, y, width, height = (int(_theme_value(theme, 'font_main_' + name, default)) for name, default in
                           (('x', 10), ('y', 0), ('width', 1900), ('height', 972)))
    document = _slide_document(slide, theme, width)
    text_height = document.size().height()
    vertical = int(_theme_value(theme, 'display_vertical_align', 0))
    # Text that is too long starts at the top, as on the display page
    if vertical == 1:
        y += max(0, (height - text_height) / 2)
    elif vertical == 2:
        y += max(0, height - text_height)
    y += _baseline_correction(document)
    painter.save()
    painter.scale(scale, scale)
    painter.translate(x, y)
    outline = int(_theme_value(theme, 'font_main_outline_size', 0)) * PIXELS_PER_POINT \
        if _theme_value(theme, 'font_main_outline', False) else 0
    if _theme_value(theme, 'font_main_shadow', False):
        offset = int(_theme_value(theme, 'font_main_shadow_size', 0)) * PIXELS_PER_POINT
        _draw_text(painter, document, QtGui.QColor(_theme_value(theme, 'font_main_shadow_color', '#000000')),
                   {(offset + dx, offset + dy) for dx in (-outline, outline) for dy in (-outline, outline)}, True)
    if outline:
        _draw_text(painter, document, QtGui.QColor(_theme_value(theme, 'font_main_outline_color', '#000000')),
                   [(dx, dy) for dx in (-outline, 0, outline) for dy in (-outline, 0, outline) if dx or dy], True)
    _draw_text(painter, document, QtGui.QColor(_theme_value(theme, 'font_main_color', '#FFFFFF')))
    painter.restore()


def render_thumbnail(slide, theme, size, screen_height, background=None):
    """
    Draw a small picture of a slide as it is on the screen: its background or the theme's, and the text in the theme's
    font. A slide that is too long gets a red border.

    :param slide: An EditorSlide
    :param theme: The theme data, or None for white text on black
    :param size: The QSize of the thumbnail
    :param screen_height: The height of the display screen, to scale the text
    :param background: The slide's own background, or None
    :return: A QPixmap
    """
    pixmap = QtGui.QPixmap(size)
    pixmap.fill(QtGui.QColor('#000000'))
    painter = QtGui.QPainter(pixmap)
    try:
        painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QtGui.QPainter.RenderHint.SmoothPixmapTransform)
        if not background or not paint_background(painter, background, size):
            _paint_theme_background(painter, theme, size)
        _paint_text(painter, slide, theme, size.height() / max(1, screen_height))
        if slide.overflows:
            width = max(3, size.height() // 45)
            painter.setPen(QtGui.QPen(QtGui.QColor(WARNING_COLOR), width))
            painter.drawRect(QtCore.QRectF(width / 2, width / 2, size.width() - width, size.height() - width))
    except Exception:
        log.exception('Could not draw the thumbnail of a slide')
    finally:
        # Qt aborts the program when a pixmap is deleted while it is still being painted on
        painter.end()
    return pixmap


def is_video(background):
    """
    Whether a background is a video, also one that is still in OpenLP's library.
    """
    path = library_path(background)
    return path.suffix.lower() in VIDEO_SUFFIXES if path else background.startswith(VIDEO)


def background_name(background):
    """
    What a background is called.
    """
    color = background_color(background)
    if color:
        return color.name()
    return ('▶ ' if is_video(background) else '') + Path(background.partition(':')[2]).stem


# ---- Drag and drop ---------------------------------------------------------------------------------------------------

def _dragged_file(mime_data):
    """
    The path of the image or video that is dragged from another program, or None.
    """
    urls = mime_data.urls()
    if len(urls) == 1 and urls[0].isLocalFile() and is_media_file(urls[0].toLocalFile()):
        return urls[0].toLocalFile()
    return None


def has_background(mime_data):
    """
    Whether what is dragged is a background: one from the tray, or an image or video file.
    """
    return mime_data.hasFormat(BACKGROUND_MIME) or _dragged_file(mime_data) is not None


def take_background(mime_data):
    """
    The background that was dropped. A file from another program is added to the tray's first.

    :return: The background, or None when it cannot be used
    """
    if mime_data.hasFormat(BACKGROUND_MIME):
        return json.loads(bytes(mime_data.data(BACKGROUND_MIME)).decode())
    path = _dragged_file(mime_data)
    return add_file(path) if path else None


def add_file(path):
    """
    Add an image or video to those to choose from.

    :return: The background, or None when it cannot be used
    """
    QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.CursorShape.WaitCursor)
    try:
        return add_media(path, make_stills)
    except OSError:
        log.exception('Could not add %s', path)
        return None
    finally:
        QtWidgets.QApplication.restoreOverrideCursor()


# ---- The grid --------------------------------------------------------------------------------------------------------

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


class SlideDelegate(QtWidgets.QStyledItemDelegate):
    """
    Paints a slide of the grid, with the button for its background, the name of the background it has, and where one
    that is dragged can be dropped.
    """
    BUTTON = QtCore.QSize(22, 20)

    def __init__(self, grid):
        super().__init__(grid)
        self.grid = grid
        self.icon = editor_icon('background', color='#202020')

    def slide_rect(self, rect):
        """
        The place of the slide in its cell of the grid.
        """
        margin = SLIDE_BORDER + SLIDE_PADDING
        slide = rect.adjusted(margin, margin, -margin, -margin)
        if self.grid.arrangement == SINGLE:
            size = QtCore.QSize(round(1000 * self.grid.ratio), 1000).scaled(
                slide.size(), QtCore.Qt.AspectRatioMode.KeepAspectRatio)
            slide = QtWidgets.QStyle.alignedRect(QtCore.Qt.LayoutDirection.LeftToRight,
                                                 QtCore.Qt.AlignmentFlag.AlignCenter, size, slide)
        return slide

    def has_controls(self):
        """
        Whether there is room for the button and the name of the background.
        """
        return self.grid.arrangement != STRIP

    def button_rect(self, rect):
        # At the bottom, where themes have the footer: at the top it would be on the text of many of them
        return QtCore.QRect(self.slide_rect(rect).bottomLeft() + QtCore.QPoint(4, -self.BUTTON.height() - 3),
                            self.BUTTON)

    def name_rect(self, rect, name):
        button, slide = self.button_rect(rect), self.slide_rect(rect)
        width = min(self.grid.fontMetrics().horizontalAdvance(name) + 10,
                    slide.right() - button.right() - self.BUTTON.width() - 6)
        return QtCore.QRect(button.right() + 1, button.top(), width, button.height())

    def remove_rect(self, rect, name):
        return QtCore.QRect(self.name_rect(rect, name).topRight() + QtCore.QPoint(1, 0), self.BUTTON)

    def paint(self, painter, option, index):
        grid, row, rect = self.grid, index.row(), option.rect
        slide = self.slide_rect(rect)
        background = grid.slides[row].background
        painter.save()
        painter.drawPixmap(slide.topLeft(), grid.thumbnail(row, slide.size()))
        if row == grid.currentRow() and grid.arrangement != SINGLE:
            pen = QtGui.QPen(option.palette.color(QtGui.QPalette.ColorRole.Highlight), SLIDE_BORDER)
            pen.setJoinStyle(QtCore.Qt.PenJoinStyle.MiterJoin)
            painter.setPen(pen)
            painter.drawRect(QtCore.QRectF(slide).adjusted(-1.5, -1.5, 1.5, 1.5))
        painter.setFont(grid.font())
        if self.has_controls():
            self._paint_controls(painter, rect, background)
        if grid.drop_target and grid.drop_target[0] == row:
            self._paint_drop_areas(painter, slide, option.palette)
        painter.restore()

    def _paint_controls(self, painter, rect, background):
        button = self.button_rect(rect)
        painter.fillRect(button, QtGui.QColor(255, 255, 255, 230))
        self.icon.paint(painter, button.adjusted(3, 2, -3, -2))
        if background:
            name = background_name(background)
            name_rect, remove_rect = self.name_rect(rect, name), self.remove_rect(rect, name)
            painter.fillRect(name_rect.united(remove_rect), QtGui.QColor(255, 255, 255, 230))
            painter.setPen(QtGui.QColor('#202020'))
            painter.drawText(name_rect.adjusted(4, 0, -4, 0), QtCore.Qt.AlignmentFlag.AlignVCenter,
                             self.grid.fontMetrics().elidedText(name, QtCore.Qt.TextElideMode.ElideRight,
                                                                name_rect.width() - 8))
            painter.drawText(remove_rect, QtCore.Qt.AlignmentFlag.AlignCenter, '✕')

    def _paint_drop_areas(self, painter, slide, palette):
        highlight = palette.color(QtGui.QPalette.ColorRole.Highlight)
        side = round(slide.width() * SIDE_SHARE)
        left = QtCore.QRect(slide.left(), slide.top(), side, slide.height())
        right = QtCore.QRect(slide.right() - side + 1, slide.top(), side, slide.height())
        middle = QtCore.QRect(left.right() + 1, slide.top(), slide.width() - 2 * side, slide.height())
        for scope, area, text in (
                (BEFORE, left, translate('InteractiveEditorPlugin', 'This and before')),
                (ONLY, middle, translate('InteractiveEditorPlugin', 'This slide only')),
                (AFTER, right, translate('InteractiveEditorPlugin', 'This and after'))):
            is_target = scope == self.grid.drop_target[1]
            painter.fillRect(area, highlight if is_target else QtGui.QColor(16, 20, 24, 225))
            painter.setPen(QtGui.QPen(highlight.lighter(140), 1, QtCore.Qt.PenStyle.DashLine))
            painter.drawRect(area.adjusted(0, 0, -1, -1))
            painter.setPen(palette.color(QtGui.QPalette.ColorRole.HighlightedText) if is_target else
                           QtGui.QColor('#ffffff'))
            painter.drawText(area.adjusted(4, 4, -4, -4), int(QtCore.Qt.AlignmentFlag.AlignCenter |
                                                              QtCore.Qt.TextFlag.TextWordWrap), text)


class SlideGridList(QtWidgets.QListWidget):
    """
    The slides themselves. Rows are the indexes of the slides.
    """
    backgroundDropped = QtCore.pyqtSignal(int, str, str)
    menuRequested = QtCore.pyqtSignal(int, QtCore.QPoint)
    removeClicked = QtCore.pyqtSignal(int)
    slideClicked = QtCore.pyqtSignal(int)

    def __init__(self, parent, ratio, arrangement=GRID):
        super().__init__(parent)
        self.ratio = ratio
        self.arrangement = arrangement
        self.slides = []
        self.theme = None
        self.screen_height = 1080
        self.drop_target = None
        self._thumbnails = {}
        self.setObjectName('slide_grid_list')
        self.setFont(_small_font())
        self.setViewMode(QtWidgets.QListView.ViewMode.IconMode)
        self.setFlow(QtWidgets.QListView.Flow.LeftToRight)
        self.setWrapping(True)
        self.setMovement(QtWidgets.QListView.Movement.Static)
        self.setResizeMode(QtWidgets.QListView.ResizeMode.Adjust)
        self.setUniformItemSizes(True)
        self.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollMode(QtWidgets.QAbstractItemView.ScrollMode.ScrollPerPixel)
        # What is dragged goes to the viewport, which setMovement() has just made refuse it
        self.setAcceptDrops(True)
        self.viewport().setAcceptDrops(True)
        self.setItemDelegate(SlideDelegate(self))
        self.arrange(arrangement)

    def arrange(self, arrangement):
        """
        Lay the slides out in another way.

        :param arrangement: GRID, STRIP or SINGLE
        """
        self.arrangement = arrangement
        is_strip = arrangement == STRIP
        policies = QtCore.Qt.ScrollBarPolicy
        self.setWrapping(not is_strip)
        self.setHorizontalScrollBarPolicy(policies.ScrollBarAsNeeded if is_strip else policies.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(policies.ScrollBarAsNeeded if arrangement == GRID else
                                        policies.ScrollBarAlwaysOff)
        self.setHorizontalScrollMode(QtWidgets.QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setMinimumHeight(0)
        self.setMaximumHeight(QtWidgets.QWIDGETSIZE_MAX)
        self._update_cells()
        if is_strip:
            self.setFixedHeight(self.gridSize().height() + self.horizontalScrollBar().sizeHint().height() +
                                2 * self.frameWidth())

    def _cell_size(self):
        margin = 2 * (SLIDE_BORDER + SLIDE_PADDING)
        if self.arrangement == SINGLE:
            # One less, or the list would take it to be too large to show in full
            return QtCore.QSize(max(margin + 16, self.width() - 2 * self.frameWidth() - 1),
                                max(margin + 9, self.height() - 2 * self.frameWidth() - 1))
        if self.arrangement == STRIP:
            return QtCore.QSize(STRIP_SLIDE_WIDTH + margin, round(STRIP_SLIDE_WIDTH / self.ratio) + margin)
        # As many slides next to each other as there is room for, filling the width.
        # Always with room for the scroll bar: the slides would otherwise jump to and fro when it is only just needed
        width = self.width() - 2 * self.frameWidth() - self.verticalScrollBar().sizeHint().width() - 1
        columns = max(1, width // MINIMUM_SLIDE_WIDTH)
        cell = max(margin + 16, width // columns)
        return QtCore.QSize(cell, round((cell - margin) / self.ratio) + margin)

    def _update_cells(self):
        size = self._cell_size()
        if size != self.gridSize():
            self.setGridSize(size)
            for row in range(self.count()):
                self.item(row).setSizeHint(size)
            self.verticalScrollBar().setSingleStep(size.height() // 4)

    def resizeEvent(self, event):
        self._update_cells()
        super().resizeEvent(event)
        if self.currentItem():
            self.scrollToItem(self.currentItem())

    def set_slides(self, slides, theme, screen_height):
        """
        :param slides: A list of GridSlide
        """
        if theme is not self.theme or screen_height != self.screen_height:
            self._thumbnails.clear()
        self.slides, self.theme, self.screen_height = slides, theme, screen_height
        while self.count() > len(slides):
            self.takeItem(self.count() - 1)
        while self.count() < len(slides):
            item = QtWidgets.QListWidgetItem()
            item.setSizeHint(self.gridSize())
            self.addItem(item)
        for row, (slide, background) in enumerate(slides):
            text = '{tag}: {text}'.format(tag=slide.label.upper(), text=remove_tags(slide.text, can_remove_chords=True))
            self.item(row).setToolTip(text)
            self.item(row).setData(QtCore.Qt.ItemDataRole.AccessibleTextRole, '{text} ({background})'.format(
                text=text, background=background_name(background)) if background else text)
        # Only what is on the slides now, not all they ever were
        current = {(slide.text, slide.overflows, background) for slide, background in slides}
        self._thumbnails = {key: pixmap for key, pixmap in self._thumbnails.items() if key[:3] in current}
        self.viewport().update()

    def thumbnail(self, row, size):
        """
        The picture of a slide. It is made when it is first seen, and kept until the slide changes.
        """
        slide, background = self.slides[row]
        key = (slide.text, slide.overflows, background, size.width(), size.height())
        if key not in self._thumbnails:
            # The sizes from before the window was resized
            self._thumbnails = {other: pixmap for other, pixmap in self._thumbnails.items() if other[3:] == key[3:]}
            # In the pixels of the screen, which can be smaller than those of the window
            ratio = self.devicePixelRatioF()
            pixmap = render_thumbnail(slide, self.theme, size * ratio, self.screen_height, background)
            pixmap.setDevicePixelRatio(ratio)
            self._thumbnails[key] = pixmap
        return self._thumbnails[key]

    def forget_thumbnails(self):
        self._thumbnails.clear()
        self.viewport().update()

    def _row_at(self, position):
        """
        The slide at a position, also when it is in the space around the slide; -1 when there is none.
        """
        return self.indexAt(position).row()

    def mousePressEvent(self, event):
        row = self._row_at(event.pos())
        if event.button() == QtCore.Qt.MouseButton.LeftButton and row >= 0:
            rect, delegate = self.visualItemRect(self.item(row)), self.itemDelegate()
            background = self.slides[row].background
            if not delegate.has_controls():
                self.slideClicked.emit(row)
            elif delegate.button_rect(rect).contains(event.pos()):
                self.menuRequested.emit(row, self.viewport().mapToGlobal(delegate.button_rect(rect).bottomLeft()))
            elif background and delegate.remove_rect(rect, background_name(background)).contains(event.pos()):
                self.removeClicked.emit(row)
            else:
                self.slideClicked.emit(row)
        event.accept()

    def wheelEvent(self, event):
        if self.arrangement != STRIP:
            super().wheelEvent(event)
            return
        # A mouse wheel only goes up and down, and a strip only to the side
        bar, delta = self.horizontalScrollBar(), event.angleDelta()
        bar.setValue(bar.value() - (delta.x() or delta.y()))
        event.accept()

    def mouseMoveEvent(self, event):
        # A list would select the slides the mouse is dragged over
        event.accept()

    def mouseDoubleClickEvent(self, event):
        self.mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        event.accept()

    def keyPressEvent(self, event):
        if event.key() in (QtCore.Qt.Key.Key_Return, QtCore.Qt.Key.Key_Enter) and self.currentRow() >= 0:
            self.slideClicked.emit(self.currentRow())
            event.accept()
        else:
            super().keyPressEvent(event)

    def contextMenuEvent(self, event):
        is_mouse = event.reason() == QtGui.QContextMenuEvent.Reason.Mouse
        row = self._row_at(event.pos()) if is_mouse else self.currentRow()
        if row >= 0:
            position = event.globalPos() if is_mouse else \
                self.viewport().mapToGlobal(self.visualItemRect(self.item(row)).center())
            self.menuRequested.emit(row, position)
        event.accept()

    def _set_drop_target(self, target):
        if target != self.drop_target:
            self.drop_target = target
            self.viewport().update()

    def _drop_target_at(self, position):
        row = self._row_at(position)
        if row < 0:
            return None
        slide = self.itemDelegate().slide_rect(self.visualItemRect(self.item(row)))
        share = (position.x() - slide.left()) / max(1, slide.width())
        return row, BEFORE if share < SIDE_SHARE else AFTER if share > 1 - SIDE_SHARE else ONLY

    def dragEnterEvent(self, event):
        if has_background(event.mimeData()):
            event.setDropAction(QtCore.Qt.DropAction.CopyAction)
            event.accept()
        else:
            event.ignore()

    def dragMoveEvent(self, event):
        # The list scrolls when something is held near its edge
        margin = 24
        if self.arrangement == STRIP:
            bar, place, length = self.horizontalScrollBar(), event.pos().x(), self.viewport().width()
        else:
            bar, place, length = self.verticalScrollBar(), event.pos().y(), self.viewport().height()
        if place < margin:
            bar.setValue(bar.value() - margin // 2)
        elif place > length - margin:
            bar.setValue(bar.value() + margin // 2)
        target = self._drop_target_at(event.pos()) if has_background(event.mimeData()) else None
        self._set_drop_target(target)
        if target:
            event.setDropAction(QtCore.Qt.DropAction.CopyAction)
            event.accept()
        else:
            event.ignore()

    def dragLeaveEvent(self, event):
        self._set_drop_target(None)

    def dropEvent(self, event):
        target = self._drop_target_at(event.pos())
        self._set_drop_target(None)
        background = take_background(event.mimeData()) if target else None
        if background:
            event.setDropAction(QtCore.Qt.DropAction.CopyAction)
            event.accept()
            self.backgroundDropped.emit(*target, background)
        else:
            event.ignore()


class SlideGrid(QtWidgets.QWidget):
    """
    All slides in a grid, or the current one with the others under it, with a "Slide 3 of 9" counter, a warning naming
    the slides that are too long for the screen, and the switch between the two views.
    """
    # The user chose another view: ALL_SLIDES or CURRENT_SLIDE
    viewChosen = QtCore.pyqtSignal(str)

    def __init__(self, parent=None, ratio=16 / 9):
        super().__init__(parent)
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        # The current slide, in the view of that. It is the only one in its list, so what is done to it is passed on for
        # its row in the list of all
        self.current_list = SlideGridList(self, ratio, SINGLE)
        self.current_list.setObjectName('current_slide_list')
        self.list = SlideGridList(self, ratio)
        self.slideClicked = self.list.slideClicked
        for name in ('slideClicked', 'backgroundDropped', 'menuRequested', 'removeClicked'):
            getattr(self.current_list, name).connect(
                lambda _row, *values, name=name: getattr(self.list, name).emit(self.list.currentRow(), *values))
        layout.addWidget(self.current_list, 1)
        layout.addWidget(self.list, 1)
        status = QtWidgets.QHBoxLayout()
        self.counter_label = QtWidgets.QLabel(self)
        self.counter_label.setObjectName('slide_counter_label')
        self.overflow_label = QtWidgets.QLabel(self)
        self.overflow_label.setObjectName('slide_overflow_label')
        self.overflow_label.setStyleSheet('color: {color};'.format(color=WARNING_COLOR))
        status.addWidget(self.counter_label)
        status.addSpacing(12)
        status.addWidget(self.overflow_label)
        status.addStretch()
        self.view_switch = QtWidgets.QWidget(self)
        self.view_switch.setObjectName('slide_view_switch')
        self.view_switch.setStyleSheet(switch_style(self.palette()))
        switch_layout = QtWidgets.QHBoxLayout(self.view_switch)
        switch_layout.setContentsMargins(0, 0, 0, 0)
        switch_layout.setSpacing(0)
        self.view_buttons = {}
        view_group = QtWidgets.QButtonGroup(self.view_switch)
        for view, text in ((ALL_SLIDES, translate('InteractiveEditorPlugin', 'All slides')),
                           (CURRENT_SLIDE, translate('InteractiveEditorPlugin', 'Current slide'))):
            button = self.view_buttons[view] = QtWidgets.QToolButton(self.view_switch)
            button.setText(text)
            button.setCheckable(True)
            button.setFocusPolicy(QtCore.Qt.FocusPolicy.TabFocus)
            button.setFixedHeight(button.fontMetrics().height() + 8)
            button.clicked.connect(lambda _checked, view=view: self._on_view_clicked(view))
            view_group.addButton(button)
            switch_layout.addWidget(button)
        status.addWidget(self.view_switch)
        layout.addLayout(status)
        self.set_view(ALL_SLIDES)

    def set_view(self, view):
        """
        :param view: ALL_SLIDES or CURRENT_SLIDE
        """
        self.view = view if view == CURRENT_SLIDE else ALL_SLIDES
        self.view_buttons[self.view].setChecked(True)
        is_current = self.view == CURRENT_SLIDE
        self.list.arrange(STRIP if is_current else GRID)
        self.current_list.setVisible(is_current)
        self._show_current()
        if self.list.currentItem():
            self.list.scrollToItem(self.list.currentItem())

    def _on_view_clicked(self, view):
        if view != self.view:
            self.set_view(view)
            self.viewChosen.emit(self.view)

    def _show_current(self):
        """
        Show the current slide in its own view.
        """
        if self.view != CURRENT_SLIDE:
            return
        row = self.list.currentRow()
        self.current_list.set_slides(self.list.slides[row:row + 1] if row >= 0 else [], self.list.theme,
                                     self.list.screen_height)

    def forget_thumbnails(self):
        self.list.forget_thumbnails()
        self.current_list.forget_thumbnails()

    def set_slides(self, slides, theme, screen_height, backgrounds=None):
        """
        Show the slides, and the warning for those that are too long.

        :param slides: A list of EditorSlide
        :param backgrounds: The background of each, or None for the theme's
        """
        current = self.list.currentRow()
        self.list.set_slides([GridSlide(slide, background) for slide, background in
                              zip(slides, backgrounds or [None] * len(slides))], theme, screen_height)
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
        self.select_slide(current if 0 <= current < len(slides) else 0)

    def select_slide(self, row):
        """
        Highlight a slide, scroll to it when it is out of view, and update the counter.
        """
        if row is None or not 0 <= row < self.list.count():
            self.counter_label.setText('')
            self._show_current()
            return
        if row != self.list.currentRow():
            self.list.setCurrentRow(row)
            self.list.viewport().update()
        self._show_current()
        self.list.scrollToItem(self.list.item(row))
        self.counter_label.setText(translate('InteractiveEditorPlugin', 'Slide {number} of {count}').format(
            number=row + 1, count=self.list.count()))


# ---- The tray --------------------------------------------------------------------------------------------------------

class TrayDelegate(QtWidgets.QStyledItemDelegate):
    """
    Makes the pictures in the tray when they come into view, as there can be hundreds.
    """
    def paint(self, painter, option, index):
        self.parent().make_picture(self.parent().item(index.row()))
        super().paint(painter, option, index)


class TrayList(QtWidgets.QListWidget):
    """
    Backgrounds to drag. Each item has its background as UserRole.
    """
    filesDropped = QtCore.pyqtSignal(list)
    # The first item was clicked, which is there to add a background
    addClicked = QtCore.pyqtSignal()

    PICTURE_ROLE = QtCore.Qt.ItemDataRole.UserRole + 1
    HAS_PICTURE_ROLE = QtCore.Qt.ItemDataRole.UserRole + 2

    def __init__(self, parent, name, empty_text='', can_add=False, takes_files=False):
        """
        :param name: What is in the list, for screen readers
        :param empty_text: What to show when there are no backgrounds
        :param can_add: Whether the first item is one to add a background
        :param takes_files: Whether files can be dropped on it
        """
        super().__init__(parent)
        self.can_add = can_add
        self.setAccessibleName(name)
        self.setToolTip(translate('InteractiveEditorPlugin', 'Drag it onto a slide or into the text. Double-click to '
                                  'use it for all slides.'))
        self.setFont(_small_font())
        self.setItemDelegate(TrayDelegate(self))
        self.setViewMode(QtWidgets.QListView.ViewMode.IconMode)
        self.setFlow(QtWidgets.QListView.Flow.LeftToRight)
        self.setWrapping(False)
        self.setMovement(QtWidgets.QListView.Movement.Static)
        # With Ctrl and Shift, to remove more than one
        self.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setIconSize(TILE_SIZE)
        self.setSpacing(3)
        self.setVerticalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setHorizontalScrollMode(QtWidgets.QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setDragEnabled(True)
        # What is dragged goes to the viewport, which setMovement() has just made refuse it
        self.setAcceptDrops(takes_files)
        self.viewport().setAcceptDrops(takes_files)
        self.setContextMenuPolicy(QtCore.Qt.ContextMenuPolicy.CustomContextMenu)
        self.setFixedHeight(TILE_SIZE.height() + self.fontMetrics().height() +
                            self.horizontalScrollBar().sizeHint().height() + 20)
        self.empty_label = QtWidgets.QLabel(empty_text, self)
        self.empty_label.setAttribute(QtCore.Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.empty_label.setWordWrap(True)
        empty_layout = QtWidgets.QVBoxLayout(self)
        empty_layout.setContentsMargins(TILE_SIZE.width() + 28 if can_add else 12, 12, 12, 12)
        empty_layout.addWidget(self.empty_label)
        self.itemClicked.connect(self._on_item_clicked)

    # ---- What is in it -------------------------------------------------------------------------------------------

    def show_backgrounds(self, backgrounds):
        """
        Fill the list. What was selected stays so.

        :param backgrounds: The (background, picture) pairs: the path of its picture, or None to paint it as on a slide
        """
        selected = self.all_selected()
        self.clear()
        if self.can_add:
            self._add_item(translate('InteractiveEditorPlugin', 'Add...'), None).setFlags(
                QtCore.Qt.ItemFlag.ItemIsEnabled)
        for background, picture in backgrounds:
            item = self._add_item(background_name(background), background)
            item.setData(self.PICTURE_ROLE, str(picture) if picture else None)
            item.setSelected(background in selected)
        self.empty_label.setVisible(not backgrounds)

    def _add_item(self, name, background):
        # The size of the picture that it gets later
        placeholder = QtGui.QPixmap(TILE_SIZE)
        placeholder.fill(QtCore.Qt.GlobalColor.transparent)
        item = QtWidgets.QListWidgetItem(QtGui.QIcon(placeholder), self.fontMetrics().elidedText(
            name, QtCore.Qt.TextElideMode.ElideRight, TILE_SIZE.width()))
        item.setData(QtCore.Qt.ItemDataRole.UserRole, background)
        item.setData(QtCore.Qt.ItemDataRole.AccessibleTextRole, name)
        self.addItem(item)
        return item

    def make_picture(self, item):
        """
        Give an item its picture, when it does not have it yet.
        """
        if item.data(self.HAS_PICTURE_ROLE):
            return
        item.setData(self.HAS_PICTURE_ROLE, True)
        background = item.data(QtCore.Qt.ItemDataRole.UserRole)
        size = TILE_SIZE * self.devicePixelRatioF()
        pixmap = QtGui.QPixmap(size)
        pixmap.fill(QtGui.QColor('#000000') if background else QtCore.Qt.GlobalColor.transparent)
        painter = QtGui.QPainter(pixmap)
        if background:
            self._paint_picture(painter, background, item.data(self.PICTURE_ROLE), size)
        else:
            self._paint_add(painter, size)
        painter.end()
        pixmap.setDevicePixelRatio(self.devicePixelRatioF())
        icon = QtGui.QIcon(pixmap)
        # (Qt would make it grey or blue)
        icon.addPixmap(pixmap, QtGui.QIcon.Mode.Selected)
        item.setIcon(icon)

    @staticmethod
    def _paint_picture(painter, background, picture, size):
        pixmap = load_image(picture, size) if picture else None
        if pixmap:
            painter.drawPixmap(0, 0, pixmap)
        elif not paint_background(painter, background, size) and is_video(background):
            side = size.height() // 2
            editor_icon('video', color='#b0b0b0').paint(
                painter, QtCore.QRect((size.width() - side) // 2, (size.height() - side) // 2, side, side))

    def _paint_add(self, painter, size):
        """
        An empty place with a plus.
        """
        color = self.palette().color(QtGui.QPalette.ColorRole.Text)
        color.setAlphaF(.6)
        unit = size.height() / TILE_SIZE.height()
        painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        painter.setPen(QtGui.QPen(color, unit, QtCore.Qt.PenStyle.DashLine))
        painter.drawRoundedRect(QtCore.QRectF(0, 0, size.width(), size.height()).adjusted(unit, unit, -unit, -unit),
                                4 * unit, 4 * unit)
        painter.setPen(QtGui.QPen(color, 2 * unit))
        center, arm = QtCore.QPointF(size.width() / 2, size.height() / 2), 8 * unit
        painter.drawLine(center - QtCore.QPointF(arm, 0), center + QtCore.QPointF(arm, 0))
        painter.drawLine(center - QtCore.QPointF(0, arm), center + QtCore.QPointF(0, arm))

    def all_selected(self):
        """
        The selected backgrounds.
        """
        return [item.data(QtCore.Qt.ItemDataRole.UserRole) for item in self.selectedItems()]

    def selected(self):
        """
        The selected background, or None when there is not exactly one.
        """
        backgrounds = self.all_selected()
        return backgrounds[0] if len(backgrounds) == 1 else None

    # ---- Adding --------------------------------------------------------------------------------------------------

    def _on_item_clicked(self, item):
        if self.can_add and self.row(item) == 0:
            self.addClicked.emit()

    def keyPressEvent(self, event):
        if event.key() in (QtCore.Qt.Key.Key_Return, QtCore.Qt.Key.Key_Enter, QtCore.Qt.Key.Key_Space) and \
                self.can_add and self.currentRow() == 0:
            # Accepted, as Enter would also press the window's Save button
            event.accept()
            self.addClicked.emit()
        else:
            super().keyPressEvent(event)

    # ---- Drag and drop -------------------------------------------------------------------------------------------

    def mimeTypes(self):
        return [BACKGROUND_MIME]

    def mimeData(self, items):
        mime_data = QtCore.QMimeData()
        if items:
            # Slides get one: with more selected, the one the mouse is on
            item = self.currentItem() if self.currentItem() in items else items[0]
            mime_data.setData(BACKGROUND_MIME, json.dumps(item.data(QtCore.Qt.ItemDataRole.UserRole)).encode())
        return mime_data

    def supportedDropActions(self):
        return QtCore.Qt.DropAction.CopyAction

    @staticmethod
    def _files(event):
        return [url.toLocalFile() for url in event.mimeData().urls() if is_media_file(url.toLocalFile())]

    def wheelEvent(self, event):
        # A mouse wheel only goes up and down, and this list only to the side
        bar = self.horizontalScrollBar()
        delta = event.angleDelta()
        bar.setValue(bar.value() - (delta.x() or delta.y()))
        event.accept()

    def dragEnterEvent(self, event):
        self.dragMoveEvent(event)

    def dragMoveEvent(self, event):
        if self._files(event):
            event.setDropAction(QtCore.Qt.DropAction.CopyAction)
            event.accept()
        else:
            event.ignore()

    def dropEvent(self, event):
        files = self._files(event)
        if files:
            event.setDropAction(QtCore.Qt.DropAction.CopyAction)
            event.accept()
            self.filesDropped.emit(files)
        else:
            event.ignore()


class BackgroundTray(QtWidgets.QWidget):
    """
    The backgrounds to choose from, on pages: the user's images and videos, colours, and what is in OpenLP's own
    libraries. It can be collapsed, leaving only the button that shows it again.
    """
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('background_tray')
        self.setSizePolicy(QtWidgets.QSizePolicy.Policy.Preferred, QtWidgets.QSizePolicy.Policy.Fixed)
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        header = QtWidgets.QHBoxLayout()
        self.collapse_button = QtWidgets.QToolButton(self)
        self.collapse_button.setText(translate('InteractiveEditorPlugin', 'Backgrounds'))
        self.collapse_button.setToolButtonStyle(QtCore.Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.collapse_button.setAutoRaise(True)
        self.collapse_button.setFocusPolicy(QtCore.Qt.FocusPolicy.TabFocus)
        self.collapse_button.clicked.connect(lambda: self.set_collapsed(not self.is_collapsed))
        # As high as the buttons of the pages, so that it stays in its place without them
        self.collapse_button.setFixedHeight(self.collapse_button.fontMetrics().height() + 8)
        self._let_shrink(self.collapse_button)
        header.addWidget(self.collapse_button)
        self.page_switch = QtWidgets.QWidget(self)
        self.page_switch.setObjectName('background_page_switch')
        self.page_switch.setStyleSheet(switch_style(self.palette()))
        switch_layout = QtWidgets.QHBoxLayout(self.page_switch)
        switch_layout.setContentsMargins(0, 0, 0, 0)
        switch_layout.setSpacing(0)
        header.addWidget(self.page_switch)
        header.addStretch()
        layout.addLayout(header)
        self.page_group = QtWidgets.QButtonGroup(self)
        self.pages = QtWidgets.QStackedWidget(self)
        layout.addWidget(self.pages)
        self.media_list = self._add_page(
            translate('InteractiveEditorPlugin', 'Media'),
            translate('InteractiveEditorPlugin', 'Background images and videos'),
            translate('InteractiveEditorPlugin', 'Drop images and videos here, or press Add, to use them as the '
                      'background of slides.'), can_add=True, takes_files=True)
        self.color_list = self._add_page(translate('InteractiveEditorPlugin', 'Colours'),
                                         translate('InteractiveEditorPlugin', 'Background colours'), can_add=True)
        # By the kind of files in it
        self.library_lists = {
            IMAGE: self._add_page(translate('InteractiveEditorPlugin', 'OpenLP Images'),
                                  translate('InteractiveEditorPlugin', "Images in OpenLP's library"),
                                  translate('InteractiveEditorPlugin', "There are no images in OpenLP's Images "
                                            'library.')),
            VIDEO: self._add_page(translate('InteractiveEditorPlugin', 'OpenLP Media'),
                                  translate('InteractiveEditorPlugin', "Videos in OpenLP's library"),
                                  translate('InteractiveEditorPlugin', "There are no videos in OpenLP's Media "
                                            'library.'))}
        # It would take the height that lists usually want
        self.pages.setFixedHeight(self.media_list.height())
        self.page_group.button(0).setChecked(True)
        self.page_group.idClicked.connect(self._on_page_clicked)
        self.set_collapsed(True)

    @staticmethod
    def _let_shrink(button):
        """
        Keep a button from making the slides wider than the user wants them, which leaves less for the text.
        """
        button.setMinimumWidth(24)
        button.setSizePolicy(QtWidgets.QSizePolicy.Policy.Maximum, QtWidgets.QSizePolicy.Policy.Fixed)

    def _add_page(self, text, name, empty_text='', **options):
        page = TrayList(self, name, empty_text, **options)
        button = QtWidgets.QToolButton(self.page_switch)
        button.setText(text)
        button.setCheckable(True)
        button.setFocusPolicy(QtCore.Qt.FocusPolicy.TabFocus)
        button.setFixedHeight(button.fontMetrics().height() + 8)
        self._let_shrink(button)
        self.page_switch.layout().addWidget(button)
        self.page_group.addButton(button, self.pages.addWidget(page))
        return page

    def page_button(self, tray_list):
        """
        The button that shows a list.
        """
        return self.page_group.button(self.pages.indexOf(tray_list))

    def lists(self):
        return [self.pages.widget(page) for page in range(self.pages.count())]

    @property
    def is_collapsed(self):
        return self.pages.isHidden()

    def set_collapsed(self, is_collapsed):
        self.pages.setVisible(not is_collapsed)
        self.page_switch.setVisible(not is_collapsed)
        self.collapse_button.setArrowType(QtCore.Qt.ArrowType.RightArrow if is_collapsed else
                                          QtCore.Qt.ArrowType.DownArrow)
        self.collapse_button.setToolTip(translate('InteractiveEditorPlugin', 'Show the backgrounds') if is_collapsed
                                        else translate('InteractiveEditorPlugin', 'Hide the backgrounds'))
        self._fill_library()

    def _show_page(self, page):
        self.page_group.button(page).setChecked(True)
        self.pages.setCurrentIndex(page)

    def _on_page_clicked(self, page):
        self._show_page(page)
        self._fill_library()

    def _fill_library(self):
        """
        Get what is in OpenLP's library, when that is the page that is shown.
        """
        for kind, tray_list in self.library_lists.items():
            if not self.is_collapsed and tray_list is self.pages.currentWidget():
                try:
                    tray_list.show_backgrounds(list_library(kind))
                except Exception:
                    log.exception("Could not get the files in OpenLP's library")

    def show_backgrounds(self, media, colors):
        """
        Fill the pages of the user's own backgrounds, and show those of the libraries that OpenLP has.
        """
        self.media_list.show_backgrounds([(background, None) for background in media])
        self.color_list.show_backgrounds([(background, None) for background in colors])
        for kind, tray_list in self.library_lists.items():
            is_there = has_library(kind)
            self.page_button(tray_list).setVisible(is_there)
            if not is_there and tray_list is self.pages.currentWidget():
                self._show_page(0)

    def selected(self):
        """
        The background selected on the page that is shown, or None.
        """
        return self.pages.currentWidget().selected()

    def select(self, background):
        """
        Go to the page of a background and select it.
        """
        for page, tray_list in enumerate(self.lists()):
            for row in range(tray_list.count()):
                if tray_list.item(row).data(QtCore.Qt.ItemDataRole.UserRole) == background:
                    self._show_page(page)
                    tray_list.setCurrentRow(row, QtCore.QItemSelectionModel.SelectionFlag.ClearAndSelect)
                    tray_list.scrollToItem(tray_list.item(row))


def media_filter():
    """
    The images and videos for the window that opens a file.
    """
    return '{name} ({patterns})'.format(name=translate('InteractiveEditorPlugin', 'Images and videos'),
                                        patterns=' '.join('*' + suffix for suffix in IMAGE_SUFFIXES + VIDEO_SUFFIXES))
