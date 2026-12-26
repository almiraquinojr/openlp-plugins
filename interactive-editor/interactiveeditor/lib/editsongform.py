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
OpenLP's song editor with an interactive mode: all lyrics as text on the left, the slides they make on the right.
"""
import logging
import re

from PyQt5 import QtCore, QtWidgets

from openlp.core.common.i18n import translate
from openlp.core.lib.ui import critical_error_message_box
from openlp.plugins.songs.forms.editsongform import EditSongForm
from openlp.plugins.songs.lib import VerseType

from .backgrounds import SONGS, split_verse
from .editorform import InteractiveModeMixin
from .icons import editor_icon
from .interactiveeditor import InteractiveEditorWidget
from .lyricsformatting import TAG_TOKEN
from .previewlink import SongPreviewLink

log = logging.getLogger(__name__)

# The space left above and below the mode switch in the tab bar, together
MODE_SWITCH_MARGIN = 4
SPLITS = re.compile(r'\[--}{--\]|\[---\]')


def _content(verses):
    """
    What must survive the trip through the editor: each verse's label and its words, apart from line breaks, slide
    splits and formatting tags, which the editor may write differently.
    """
    return [(verse_def, ''.join(TAG_TOKEN.sub('', SPLITS.sub('', text)).split())) for verse_def, text in verses]


class InteractiveEditSongForm(InteractiveModeMixin, EditSongForm):
    """
    The song editor, with a switch that changes the lyrics between OpenLP's verse list and the interactive editor.
    """
    mode_setting = 'interactive_editor/interactive mode'
    geometry_setting = 'interactive_editor/window'
    split_setting = 'interactive_editor/lyrics split'
    backgrounds_kind = SONGS

    def __init__(self, media_item, parent, manager):
        super().__init__(media_item, parent, manager)
        # The warning line shows the verse order warning and, in interactive mode, slides that overflow the screen
        self._verse_order_warning = ''
        self._overflow_labels = []
        self._build_interactive_mode()

    # ---- User interface ------------------------------------------------------------------------------------------

    def _setup_interactive_mode(self):
        """
        Add the interactive editor to the Title & Lyrics tab, and the switch between it and the verse list.
        """
        self._retranslate_interactive_mode()
        self.interactive_editor = InteractiveEditorWidget(self)
        self._create_mode_switch(
            self.song_tab_widget, translate('InteractiveEditorPlugin', 'Verse list'),
            translate('InteractiveEditorPlugin', 'Edit the lyrics verse by verse'),
            translate('InteractiveEditorPlugin', 'Edit all lyrics as text, next to a picture of each slide'))
        self.mode_switch.layout().setContentsMargins(0, 0, 0, MODE_SWITCH_MARGIN // 2)
        # At the right end of the tab bar
        self.song_tab_widget.setCornerWidget(self.mode_switch, QtCore.Qt.Corner.TopRightCorner)
        self.song_tab_widget.currentChanged.connect(self._update_mode_switch)
        self._create_toolbar()
        # The verse list and its buttons become the first page of a stack, and the interactive editor the second
        layout = self.lyrics_tab_layout
        self.mode_stack = QtWidgets.QStackedWidget(self.lyrics_tab)
        self.mode_stack.setObjectName('lyrics_mode_stack')
        self.classic_mode_widget = QtWidgets.QWidget()
        classic_layout = QtWidgets.QHBoxLayout(self.classic_mode_widget)
        classic_layout.setContentsMargins(0, 0, 0, 0)
        layout.removeWidget(self.verse_list_widget)
        classic_layout.addWidget(self.verse_list_widget)
        layout.removeItem(self.verse_buttons_layout)
        self.verse_buttons_layout.setParent(None)
        classic_layout.addLayout(self.verse_buttons_layout)
        self.mode_stack.addWidget(self.classic_mode_widget)
        self.mode_stack.addWidget(self.interactive_editor)
        layout.removeWidget(self.verse_order_label)
        layout.removeWidget(self.verse_order_edit)
        layout.addWidget(self.mode_stack, 3, 0, 1, 3)
        layout.addWidget(self.verse_order_label, 4, 0)
        layout.addWidget(self.verse_order_edit, 4, 1, 1, 2)
        # The stack spans all columns, which would otherwise widen the one with the labels
        layout.setColumnStretch(1, 1)
        self.interactive_editor.interactiveDataChanged.connect(self._on_interactive_data_changed)
        self.interactive_editor.overflowChanged.connect(self.on_overflow_changed)
        self.interactive_editor.slidesChanged.connect(self.on_interactive_sections_changed)
        self.theme_combo_box.currentTextChanged.connect(self._on_theme_changed)

    def _update_mode_switch(self):
        """
        Show the mode in use on the switch, and the switch only where it does something: with the lyrics.
        """
        super()._update_mode_switch()
        # The tab bar cuts off anything higher than itself, and its height depends on the style and font in use
        height = self.song_tab_widget.tabBar().sizeHint().height() - MODE_SWITCH_MARGIN
        for button in self.mode_button_group.buttons():
            button.setFixedHeight(height)
        if self.song_tab_widget.currentWidget() is not self.lyrics_tab:
            self.mode_switch.hide()

    def _add_structure_tools(self, toolbar):
        self.insert_section_button = self._add_menu_button(
            'insertSection', editor_icon('insert_section'), translate('InteractiveEditorPlugin', 'Insert section'),
            self.interactive_editor.create_section_menu)
        toolbar.add_toolbar_action(
            'splitSlide', icon=editor_icon('split_slide'),
            tooltip=translate('InteractiveEditorPlugin', 'Split slide (Ctrl+Enter)'),
            triggers=lambda: self.interactive_editor.insert_slide_split())

    def _retranslate_interactive_mode(self):
        self.unknown_verses_in_order_warning = \
            translate('InteractiveEditorPlugin', '<strong>Warning:</strong> The verse order names a section that is '
                      'not in the lyrics.')
        self.slide_overflow_warning = \
            translate('InteractiveEditorPlugin', '<strong>Warning:</strong> Too long for one slide, will be split '
                      'automatically: {verses}.')
        self.not_editable_message = \
            translate('InteractiveEditorPlugin', 'This song has verses the interactive editor cannot show without '
                      'changing them. Please edit it in the verse list.')

    # ---- Switching modes -----------------------------------------------------------------------------------------

    def _enter_interactive_mode(self):
        """
        Show the lyrics in the interactive editor.

        :return: False, staying with the verse list, when the editor would lose some of the lyrics
        """
        verses = [(item.data(QtCore.Qt.ItemDataRole.UserRole), item.text()) for item in self._verse_items()]
        self.interactive_editor.set_verses(self.verse_list_widget)
        if _content(self.interactive_editor.get_verses()) != _content(verses):
            log.warning('Song not shown in the interactive editor: its verses would change')
            return False
        if not verses:
            self.interactive_editor.start_first_verse()
        self._show_interactive_editor(self.theme_combo_box.currentText())
        if not verses:
            # Ready to type the first verse. (Only now, as a widget that is not shown yet cannot take the focus)
            self.interactive_editor.text_edit.setFocus()
        return True

    def _leave_interactive_mode(self):
        super()._leave_interactive_mode()
        self._overflow_labels = []
        self.verse_order_edit.setPlaceholderText('')

    def _can_leave_interactive_mode(self):
        return not self._reject_unlabelled_text()

    def _on_mode_changed(self):
        self.on_interactive_sections_changed()

    # ---- Lyrics --------------------------------------------------------------------------------------------------

    def _verse_items(self):
        return [self.verse_list_widget.item(row, 0) for row in range(self.verse_list_widget.rowCount())]

    def _list_parts(self):
        return [part for item in self._verse_items()
                for part in split_verse(item.data(QtCore.Qt.ItemDataRole.UserRole), item.text())]

    def _sync_interactive_to_classic(self):
        """
        Write the interactive lyrics to the verse list, which OpenLP validates and saves. Labels alone, such as the one
        a new song starts with, are no lyrics: OpenLP then asks for at least one verse.
        """
        verses = self.interactive_editor.get_verses()
        if not any(verse_text for _verse_def, verse_text in verses):
            verses = []
        self.verse_list_widget.clear()
        self.verse_list_widget.setRowCount(0)
        for row, (verse_def, verse_text) in enumerate(verses):
            self.verse_list_widget.setRowCount(row + 1)
            item = QtWidgets.QTableWidgetItem(verse_text)
            item.setData(QtCore.Qt.ItemDataRole.UserRole, verse_def)
            self.verse_list_widget.setItem(row, 0, item)
        self.tag_rows()
        self.verse_edit_button.setEnabled(False)
        self.verse_delete_button.setEnabled(False)

    def _reject_unlabelled_text(self):
        """
        Tell the user when there are lyrics above the first section label, as they would be lost.

        :return: True when there are
        """
        if not self.interactive_editor.has_unlabelled_text():
            return False
        self.song_tab_widget.setCurrentIndex(0)
        critical_error_message_box(message=translate(
            'InteractiveEditorPlugin', 'There are lyrics above the first section label. Please add a label such as '
            '[Verse 1] above them.'))
        self.interactive_editor.text_edit.setFocus()
        return True

    def _validate_song(self):
        if self.is_interactive:
            if self._reject_unlabelled_text():
                return False
            self._write_to_list()
        return super()._validate_song()

    def on_preview(self, button):
        """
        Save & Preview (this is called for every button): OpenLP saves the verse list, so bring it up to date first.
        """
        if self.is_interactive and button.objectName() == 'preview_button':
            if self._reject_unlabelled_text():
                return
            self._write_to_list()
        super().on_preview(button)

    def load_song(self, song_id, preview=False):
        super().load_song(song_id, preview)
        self._load_backgrounds(song_id, self.song.title)
        self._link_preview(SongPreviewLink, preview)

    def new_song(self):
        super().new_song()
        self._backgrounds = []

    def save_song(self, preview=False):
        super().save_song(preview)
        self._save_backgrounds(self.song.id, self.song.title)

    # ---- Verse order and warnings --------------------------------------------------------------------------------

    def _section_verse_defs(self):
        """
        The verse_defs (e.g. 'v1', 'c1') of the song's sections, in the order they are in the interactive editor.
        """
        return [verse_def for verse_def, _text in self.interactive_editor.get_verses()]

    def on_verse_order_text_changed(self, text):
        """
        Check the verse order. In interactive mode, against the sections in the editor: the order of the sections is
        the order when none is entered, so that is no warning, but naming a section that does not exist is.

        :param text: The text of the verse order edit
        """
        super().on_verse_order_text_changed(text)
        if not self.has_interactive_mode:
            return
        if self.is_interactive:
            in_order = self._extract_verse_order(self.verse_order_edit.text())
            sections = self._section_verse_defs()
            if not in_order:
                self._verse_order_warning = ''
            elif any(verse not in sections for verse in in_order):
                self._verse_order_warning = self.unknown_verses_in_order_warning
            elif any(verse not in in_order for verse in sections):
                self._verse_order_warning = self.not_all_verses_used_warning
            else:
                self._verse_order_warning = ''
            self._update_warning_label()

    def on_interactive_sections_changed(self):
        """
        The sections may have changed: show the order they imply as a hint, and check the verse order again.
        """
        hint = ''
        if self.is_interactive:
            hint = ' '.join('{tag}{num}'.format(tag=VerseType.translated_tag(verse_def[0]).upper(), num=verse_def[1:])
                            for verse_def in self._section_verse_defs())
        self.verse_order_edit.setPlaceholderText(hint)
        self.on_verse_order_text_changed(self.verse_order_edit.text())

    def on_overflow_changed(self, verse_labels):
        """
        Called by the interactive editor with the verses that have a slide too long for the screen.

        :param verse_labels: Verse labels such as 'V1' or 'C1'; empty when everything fits
        """
        self._overflow_labels = list(verse_labels)
        if self.is_interactive:
            self._update_warning_label()

    def _update_warning_label(self):
        messages = []
        if self._overflow_labels:
            messages.append(self.slide_overflow_warning.format(verses=', '.join(self._overflow_labels)))
        if self._verse_order_warning:
            messages.append(self._verse_order_warning)
        self.warning_label.setText(' '.join(messages))
