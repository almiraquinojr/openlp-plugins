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
Tests for the grid of slides and the tray of backgrounds in the interactive editor.
"""
from unittest.mock import MagicMock, patch

import pytest
from PyQt5 import QtCore, QtGui, QtTest, QtWidgets

from interactiveeditor.lib.backgrounds import list_media
from interactiveeditor.lib.customeditor import CustomEditorWidget
from interactiveeditor.lib.interactiveeditor import InteractiveEditorWidget
from interactiveeditor.lib.slideeditor import EditorSlide
from interactiveeditor.lib.slidegrid import AFTER, ALL, ALL_SLIDES, BEFORE, CURRENT_SLIDE, ONLY, SECTION, \
    background_name, render_thumbnail
from openlp.core.common.registry import Registry
from openlp.core.lib.formattingtags import FormattingTags
from openlp.core.lib.theme import Theme
from openlp.plugins.songs.lib import VerseType

RED, BLUE = 'color:#ff0000', 'color:#0000ff'
SONG = '[Verse 1]\nOne\n\nTwo\nlines\n\n[Chorus 1]\nThree\n\n[Verse 2]\nFour'


@pytest.fixture
def editor(settings):
    widget = InteractiveEditorWidget()
    widget.resize(1000, 600)
    widget._current_theme_data = Theme()
    widget.text_edit.setPlainText(SONG)
    widget.show_tray()
    widget.refresh_slides()
    widget.show()
    QtWidgets.QApplication.processEvents()
    yield widget
    widget.cleanup()
    widget.close()


def _backgrounds(editor):
    return [part.background for part in editor.get_parts()]


def _picture(path, color='#00ff00'):
    image = QtGui.QImage(32, 18, QtGui.QImage.Format_RGB32)
    image.fill(QtGui.QColor(color))
    assert image.save(str(path))
    return path


def _slide_rect(editor, row):
    grid = editor.slide_list.list
    return grid.itemDelegate().slide_rect(grid.visualItemRect(grid.item(row)))


def _drag(widget, position, mime_data):
    """
    Drag something over a widget, and drop it there, by way of Qt: it only sends what is dragged to a viewport that
    accepts drops. Returns whether it was accepted
    """
    viewport = widget.viewport()
    assert viewport.acceptDrops()
    details = (QtCore.Qt.CopyAction, mime_data, QtCore.Qt.LeftButton, QtCore.Qt.NoModifier)
    for event in (QtGui.QDragEnterEvent(position, *details), QtGui.QDragMoveEvent(position, *details)):
        event.setAccepted(False)
        QtWidgets.QApplication.sendEvent(viewport, event)
        if not event.isAccepted():
            QtWidgets.QApplication.sendEvent(viewport, QtGui.QDragLeaveEvent())
            return False
    widget.grab()
    event = QtGui.QDropEvent(QtCore.QPointF(position), *details)
    event.setAccepted(False)
    QtWidgets.QApplication.sendEvent(viewport, event)
    return event.isAccepted()


def _tray_mime(editor, row=0):
    tray_list = editor.background_tray.color_list
    return tray_list.mimeData([tray_list.item(row)])


@pytest.mark.parametrize('scope, expected', [
    (ONLY, [None, RED, None, None]), (BEFORE, [RED, RED, None, None]), (AFTER, [None, RED, RED, RED]),
    (SECTION, [RED, RED, None, None]), (ALL, [RED] * 4),
])
def test_scopes(editor, scope, expected):
    editor.set_slide_background(1, scope, RED)
    assert _backgrounds(editor) == expected
    assert [slide.background for slide in editor.slide_list.list.slides] == expected


def test_background_stays_with_its_text(editor):
    """Backgrounds move along with the text, and can be undone"""
    editor.set_slide_background(1, ONLY, RED)
    cursor = editor.text_edit.document().find('One')
    cursor.insertText('Zero\n\nOne')
    assert _backgrounds(editor) == [None, None, RED, None, None]
    # Both halves of a slide that is split have it
    editor.text_edit.setTextCursor(editor.text_edit.document().find('lines'))
    editor.text_edit.moveCursor(QtGui.QTextCursor.StartOfBlock)
    editor.insert_slide_split()
    assert _backgrounds(editor) == [None, None, RED, RED, None, None]
    for _step in range(3):
        editor.text_edit.undo()
    assert _backgrounds(editor) == [None] * 4 and editor.text_edit.toPlainText() == SONG


def test_new_section_has_no_background(editor):
    """A section added at the end starts with the theme's background, and is undone in one step"""
    editor.set_slide_background(3, ONLY, RED)
    editor.text_edit.moveCursor(QtGui.QTextCursor.End)
    editor.insert_section(VerseType.Bridge)
    editor.text_edit.insertPlainText('Five')
    assert _backgrounds(editor) == [None, None, None, RED, None]
    editor.text_edit.undo()
    editor.text_edit.undo()
    assert editor.text_edit.toPlainText() == SONG


def test_loading_cannot_be_undone(editor):
    """Undo right after opening a song does not take its backgrounds or its text away"""
    editor.set_backgrounds([None, RED, None, BLUE])
    editor.text_edit.undo()
    assert _backgrounds(editor) == [None, RED, None, BLUE] and editor.text_edit.toPlainText() == SONG


def test_grid_follows_the_cursor(editor):
    """Moving the cursor goes to its slide in the grid at once, and scrolls to it"""
    editor.text_edit.setPlainText('\n\n'.join(f'[Verse {number}]\nLine {number}' for number in range(1, 41)))
    editor.refresh_slides()
    grid = editor.slide_list.list
    for number in (40, 1, 23):
        editor.text_edit.setTextCursor(editor.text_edit.document().find(f'Line {number}'))
        assert grid.currentRow() == number - 1
        assert editor.slide_list.counter_label.text() == f'Slide {number} of 40'
        assert grid.viewport().rect().contains(_slide_rect(editor, number - 1))


def test_clicking_in_the_grid(editor):
    """A click goes to the slide's text; the cross takes its background away; the button opens its menu"""
    grid, delegate = editor.slide_list.list, editor.slide_list.list.itemDelegate()
    editor.set_slide_background(2, ONLY, RED)
    QtTest.QTest.mouseClick(grid.viewport(), QtCore.Qt.LeftButton, pos=_slide_rect(editor, 2).center())
    assert editor.text_edit.textCursor().block().text() == 'Three' and _backgrounds(editor)[2] == RED
    with patch.object(QtWidgets.QMenu, 'exec') as mocked_exec:
        button = delegate.button_rect(grid.visualItemRect(grid.item(1)))
        QtTest.QTest.mouseClick(grid.viewport(), QtCore.Qt.LeftButton, pos=button.center())
        mocked_exec.assert_called_once()
    assert editor.text_edit.textCursor().block().text() == 'Two'
    cross = delegate.remove_rect(grid.visualItemRect(grid.item(2)), background_name(RED))
    QtTest.QTest.mouseClick(grid.viewport(), QtCore.Qt.LeftButton, pos=cross.center())
    assert _backgrounds(editor) == [None] * 4


@pytest.mark.parametrize('share, expected', [
    (0.1, [True, True, False, False]), (0.5, [False, True, False, False]), (0.9, [False, True, True, True]),
])
def test_drop_on_a_slide(editor, share, expected):
    """The left, middle and right of a slide are for those before, this one, and those after"""
    rect = _slide_rect(editor, 1)
    position = QtCore.QPoint(rect.left() + round(rect.width() * share), rect.center().y())
    assert _drag(editor.slide_list.list, position, _tray_mime(editor))
    assert [background is not None for background in _backgrounds(editor)] == expected
    assert editor.slide_list.list.drop_target is None


@pytest.mark.parametrize('line, expected', [
    ('[Verse 1]', [True, True, False, False]), ('lines', [False, True, False, False]),
    ('[Chorus 1]', [False, False, True, False]),
])
def test_drop_in_the_lyrics(editor, line, expected):
    """On a label it is for the section, on a line for its slide. The text does not change"""
    text_edit = editor.text_edit
    position = text_edit.cursorRect(text_edit.document().find(line)).center()
    assert _drag(text_edit, position, _tray_mime(editor))
    assert [background is not None for background in _backgrounds(editor)] == expected
    assert text_edit.toPlainText() == SONG


def test_other_drops_are_not_taken(editor):
    """Text can still be dropped in the lyrics, but not on a slide"""
    mime_data = QtCore.QMimeData()
    mime_data.setText('Dropped')
    assert not _drag(editor.slide_list.list, _slide_rect(editor, 1).center(), mime_data)
    text_edit = editor.text_edit
    _drag(text_edit, text_edit.cursorRect(text_edit.document().find('One')).center(), mime_data)
    assert 'Dropped' in text_edit.toPlainText() and not any(_backgrounds(editor))


def test_drop_an_image_file(editor, tmp_path):
    """An image from another program is added to the tray, and used"""
    mime_data = QtCore.QMimeData()
    mime_data.setUrls([QtCore.QUrl.fromLocalFile(str(_picture(tmp_path / 'Green hill.png')))])
    assert _drag(editor.slide_list.list, _slide_rect(editor, 0).center(), mime_data)
    assert _backgrounds(editor)[0] == 'image:Green hill.png'
    assert editor.background_tray.media_list.count() == 1 and editor.background_tray.empty_label.isHidden()
    # Its slide shows it
    image = editor.slide_list.list.thumbnail(0, QtCore.QSize(160, 90)).toImage()
    assert image.pixelColor(150, 85) == QtGui.QColor('#00ff00')


def test_a_video_in_the_tray(editor, tmp_path):
    """A video can be dropped like an image, and is shown as a still with a mark"""
    (tmp_path / 'Sea.mp4').write_bytes(b'video')

    def make_stills(source, first, still):
        _picture(first, '#000000')
        return bool(_picture(still))
    mime_data = QtCore.QMimeData()
    mime_data.setUrls([QtCore.QUrl.fromLocalFile(str(tmp_path / 'Sea.mp4'))])
    with patch('interactiveeditor.lib.slidegrid.make_stills', make_stills):
        assert _drag(editor.slide_list.list, _slide_rect(editor, 0).center(), mime_data)
    assert _backgrounds(editor)[0] == 'video:Sea.mp4' and background_name('video:Sea.mp4') == '▶ Sea'
    image = editor.slide_list.list.thumbnail(0, QtCore.QSize(160, 90)).toImage()
    assert image.pixelColor(150, 85).green() > 240 and image.pixelColor(150, 85).red() < 15


def test_drop_image_files_in_the_tray(editor, tmp_path):
    """Image files dropped in the tray are added, without being used"""
    mime_data = QtCore.QMimeData()
    mime_data.setUrls([QtCore.QUrl.fromLocalFile(str(_picture(tmp_path / name, color)))
                       for name, color in (('a.png', '#00ff00'), ('b.png', '#ff0000'))])
    assert _drag(editor.background_tray.media_list, QtCore.QPoint(20, 20), mime_data)
    assert list_media() == ['image:a.png', 'image:b.png'] and _backgrounds(editor) == [None] * 4


def test_menu(editor):
    """The menu offers all that dragging does, for the background selected in the tray"""
    def texts():
        menu = editor.create_background_menu(1)
        return {action.text(): action for action in menu.actions() if action.text()}
    assert 'This slide only' not in texts() and not texts()["Use the Theme's Background"].isEnabled()
    editor.background_tray.select(editor.background_tray.color_list.item(2).data(QtCore.Qt.UserRole))
    actions = texts()
    assert list(actions)[1:6] == ['This slide only', 'This slide and those after', 'This slide and those before',
                                  'All of Verse 1', 'All slides']
    actions['All of Verse 1'].trigger()
    assert [background is not None for background in _backgrounds(editor)] == [True, True, False, False]
    texts()["Use the Theme's Background"].trigger()
    assert [background is not None for background in _backgrounds(editor)] == [True, False, False, False]


def test_double_click_in_the_tray(editor):
    tray_list = editor.background_tray.color_list
    tray_list.itemDoubleClicked.emit(tray_list.item(1))
    assert len(set(_backgrounds(editor))) == 1 and _backgrounds(editor)[0]


def test_own_colors(editor, settings):
    """A colour the user chose stays in the tray"""
    count = editor.background_tray.color_list.count()
    with patch.object(QtWidgets.QColorDialog, 'getColor', return_value=QtGui.QColor('#123456')):
        assert editor.choose_color() == editor.choose_color() == 'color:#123456'
    assert editor.background_tray.color_list.count() == count + 1
    assert editor.background_tray.selected() == 'color:#123456'
    assert settings.value('interactive_editor/background colours') == ['#123456']


def test_delete_file(editor, tmp_path):
    """An image is only removed when the user agrees. Its slides show the theme's background"""
    background = editor.add_files([_picture(tmp_path / 'a.png')])
    editor.set_slide_background(0, ONLY, background)
    for answer, images in ((QtWidgets.QMessageBox.No, [background]), (QtWidgets.QMessageBox.Yes, [])):
        with patch.object(QtWidgets.QMessageBox, 'question', return_value=answer):
            editor.delete_file(background)
        assert list_media() == images
    image = editor.slide_list.list.thumbnail(0, QtCore.QSize(160, 90)).toImage()
    assert image.pixelColor(150, 85) == QtGui.QColor('#000000')


def test_columns_follow_the_width(editor, qtbot):
    """The slides fill the width, with more next to each other in a wider window"""
    def columns():
        return len({_slide_rect(editor, row).left() for row in range(4) if _slide_rect(editor, row).top() ==
                    _slide_rect(editor, 0).top()})
    assert columns() == 2
    editor.resize(1800, 600)
    qtbot.waitUntil(lambda: columns() == 4)


def test_only_changed_slides_are_drawn_again(editor):
    grid = editor.slide_list.list
    with patch('interactiveeditor.lib.slidegrid.render_thumbnail', return_value=QtGui.QPixmap(4, 4)) as mocked_render:
        grid.forget_thumbnails()
        size = QtCore.QSize(160, 90)
        for row in range(4):
            grid.thumbnail(row, size)
        editor.text_edit.document().find('Three').insertText('Changed')
        editor.refresh_slides()
        mocked_render.reset_mock()
        for row in range(4):
            grid.thumbnail(row, size)
        mocked_render.assert_called_once()


def test_thumbnail_shows_formatting_and_outline(settings):
    """Text has the colours of its formatting tags and of the theme"""
    FormattingTags.load_tags()
    theme = Theme()
    theme.background_type, theme.background_color = 'solid', '#0000ff'
    theme.font_main_size, theme.font_main_outline, theme.font_main_shadow = 200, False, False

    def colors(text):
        image = render_thumbnail(EditorSlide('v1', [1], text, False), theme, QtCore.QSize(320, 180), 1080).toImage()
        return {image.pixelColor(x, y).name() for x in range(320) for y in range(180)}
    assert '#ffffff' in colors('MMM') and '#ff0000' not in colors('MMM')
    assert '#ff0000' in colors('{r}MMM{/r}') and '#ffffff' not in colors('{r}MMM{/r}')
    theme.font_main_outline, theme.font_main_outline_color, theme.font_main_outline_size = True, '#00ff00', 10
    assert {'#00ff00', '#ffffff'} <= colors('MMM')


def test_custom_slides(settings):
    """Custom slides have backgrounds too, also empty ones"""
    editor = CustomEditorWidget()
    editor.set_slides(['One\n\ntwo', '', 'Three'])
    editor.set_backgrounds([None, BLUE, None])
    editor.refresh_slides()
    editor.set_slide_background(2, ONLY, RED)
    assert [(part.label, part.background) for part in editor.get_parts()] == [('', None), ('', BLUE), ('', RED)]
    assert 'All of' not in ' '.join(action.text() for action in editor.create_background_menu(0).actions())
    editor.cleanup()


def test_preview_link_gets_backgrounds(editor):
    """The form passes them on to the Preview panel"""
    received = MagicMock()
    editor.interactiveDataChanged.connect(received)
    editor.set_slide_background(0, ONLY, RED)
    received.assert_called_once()


# ---- The views -------------------------------------------------------------------------------------------------------

@pytest.fixture
def current_view(editor, qtbot):
    """The editor in the view of the current slide"""
    editor.slide_list.view_buttons[CURRENT_SLIDE].click()
    qtbot.waitUntil(lambda: editor.slide_list.current_list.height() > 200)
    return editor


def test_view_of_the_current_slide(current_view, settings):
    """It has the slide of the cursor, as large as fits, with the others in a row under it. The choice is remembered"""
    editor, grid = current_view, current_view.slide_list
    assert settings.value('interactive_editor/slide view') == CURRENT_SLIDE
    for word, row in (('Four', 3), ('lines', 1)):
        editor.text_edit.setTextCursor(editor.text_edit.document().find(word))
        assert grid.current_list.slides == [grid.list.slides[row]] and grid.list.currentRow() == row
    large = grid.current_list.itemDelegate().slide_rect(grid.current_list.visualItemRect(grid.current_list.item(0)))
    assert grid.current_list.viewport().rect().contains(large)
    assert large.width() / large.height() == pytest.approx(editor.ratio, abs=.02)
    assert large.width() > grid.width() * .8 or large.height() > grid.current_list.height() * .9
    assert len({_slide_rect(editor, slide).top() for slide in range(4)}) == 1 and _slide_rect(editor, 0).width() < 140
    editor.grab()
    grid.view_buttons[ALL_SLIDES].click()
    assert grid.current_list.isHidden() and settings.value('interactive_editor/slide view') == ALL_SLIDES
    assert _slide_rect(editor, 0).width() > 200


def test_view_is_restored(editor, settings):
    settings.setValue('interactive_editor/slide view', CURRENT_SLIDE)
    editor.show_editor()
    assert editor.slide_list.view == CURRENT_SLIDE and editor.slide_list.view_buttons[CURRENT_SLIDE].isChecked()


def test_backgrounds_in_the_current_view(current_view):
    """What is done to the large slide is for the current one, and the small ones can be dropped on too"""
    editor, large_list = current_view, current_view.slide_list.current_list
    editor.text_edit.setTextCursor(editor.text_edit.document().find('Three'))
    delegate = large_list.itemDelegate()
    cell = large_list.visualItemRect(large_list.item(0))
    assert _drag(large_list, delegate.slide_rect(cell).center(), _tray_mime(editor))
    background = _backgrounds(editor)[2]
    assert background and _backgrounds(editor) == [None, None, background, None]
    assert large_list.slides[0].background == background
    cross = delegate.remove_rect(cell, background_name(background))
    QtTest.QTest.mouseClick(large_list.viewport(), QtCore.Qt.LeftButton, pos=cross.center())
    assert _backgrounds(editor) == [None] * 4 and large_list.slides[0].background is None
    assert _drag(editor.slide_list.list, _slide_rect(editor, 0).center(), _tray_mime(editor))
    assert _backgrounds(editor)[0]
    # There are no buttons on the small ones: a click anywhere goes to the slide
    QtTest.QTest.mouseClick(editor.slide_list.list.viewport(), QtCore.Qt.LeftButton,
                            pos=_slide_rect(editor, 1).bottomLeft() + QtCore.QPoint(8, -8))
    assert editor.text_edit.textCursor().block().text() == 'Two'


def test_no_text_in_the_current_view(current_view):
    current_view.text_edit.setPlainText('')
    current_view.refresh_slides()
    assert current_view.slide_list.current_list.count() == 0


# ---- Uppercase -------------------------------------------------------------------------------------------------------

def test_uppercase_songs(editor, settings):
    """With OpenLP's setting on, songs are shown and paged in capitals. What was typed does not change"""
    renderer = MagicMock()
    renderer.format_slide.side_effect = lambda text, item: ['<br>'.join(text.split('\n'))]
    Registry().register('renderer', renderer)
    editor.refresh_slides()
    assert editor.slide_list.list.slides[0].slide.text == 'One'
    settings.setValue('songs/uppercase songs', True)
    renderer.format_slide.reset_mock()
    editor.refresh_slides()
    assert renderer.format_slide.call_args_list[1][0][0] == '{uc}Two\nlines{/uc}'
    assert [slide.slide.text for slide in editor.slide_list.list.slides][:2] == ['{uc}One{/uc}', '{uc}Two\nlines{/uc}']
    assert editor._slides[0].text == 'One' and editor.get_verses()[0] == ('v1', 'One\n[--}{--]\nTwo\nlines')
    assert editor.slide_list.list.item(0).toolTip() == 'V1: One'


def test_uppercase_is_drawn(settings):
    FormattingTags.load_tags()
    size = QtCore.QSize(320, 180)

    def image(text):
        return render_thumbnail(EditorSlide('v1', [1], text, False), Theme(), size, 1080).toImage()
    assert image('{uc}grace{/uc}') == image('GRACE') != image('grace')


def test_uppercase_is_not_for_custom_slides(settings):
    settings.setValue('songs/uppercase songs', True)
    editor = CustomEditorWidget()
    editor.set_slides(['One'])
    editor.refresh_slides()
    assert editor.slide_list.list.slides[0].slide.text == 'One'
    editor.cleanup()


def test_long_text_starts_at_the_top(settings):
    """Text that does not fit is cut off at the bottom only, as on OpenLP's page"""
    theme, size = Theme(), QtCore.QSize(320, 180)
    theme.font_main_size = 100
    pictures = []
    for theme.display_vertical_align in (0, 1, 2):
        pictures.append(render_thumbnail(EditorSlide('v1', [1], '\n'.join('MMMMMMMMMMMM'), False), theme, size, 1080))
    assert pictures[0].toImage() == pictures[1].toImage() == pictures[2].toImage()
