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
OpenLP's editor of custom slides with an interactive mode: the text of all slides on the left, the slides on the right.
"""
import logging

from PyQt5 import QtWidgets

from openlp.core.common.i18n import translate
from openlp.core.common.mixins import RegistryProperties
from openlp.plugins.custom.forms.editcustomform import EditCustomForm

from .backgrounds import CUSTOM
from .customeditor import CustomEditorWidget
from .editorform import InteractiveModeMixin
from .icons import editor_icon
from .lyricsformatting import TAG_TOKEN
from .previewlink import CustomPreviewLink
from .slidehighlighter import OPTIONAL_SPLIT

log = logging.getLogger(__name__)


def _content(texts):
    """
    What must survive the trip through the editor: the lines of each slide, apart from their formatting tags, which the
    editor may write differently, and optional splits, which it leaves out where they split nothing.
    """
    return [[TAG_TOKEN.sub('', line) for line in text.split('\n') if line.strip() != OPTIONAL_SPLIT] for text in texts]


class InteractiveEditCustomForm(InteractiveModeMixin, EditCustomForm, RegistryProperties):
    """
    The editor of custom slides, with a switch between OpenLP's list of slides and the interactive editor.
    """
    mode_setting = 'interactive_editor/custom interactive mode'
    geometry_setting = 'interactive_editor/custom window'
    split_setting = 'interactive_editor/custom split'
    backgrounds_kind = CUSTOM

    def __init__(self, media_item, parent, manager):
        super().__init__(media_item, parent, manager)
        self._was_empty = False
        self._build_interactive_mode()

    def _setup_interactive_mode(self):
        """
        Add the interactive editor in the place of the list of slides, and the switch next to the title.
        """
        self.not_editable_message = \
            translate('InteractiveEditorPlugin', 'The interactive editor cannot show these slides without changing '
                      'them. Please edit them in the slide list.')
        self.interactive_editor = CustomEditorWidget(self)
        self._create_mode_switch(
            self, translate('InteractiveEditorPlugin', 'Slide list'),
            translate('InteractiveEditorPlugin', 'Edit the text slide by slide'),
            translate('InteractiveEditorPlugin', 'Edit the text of all slides, next to a picture of each'))
        for button in self.mode_button_group.buttons():
            button.setFixedHeight(self.title_edit.sizeHint().height())
        self._create_toolbar()
        # The list and its buttons become the first page of a stack, and the interactive editor the second
        self.mode_stack = QtWidgets.QStackedWidget(self)
        self.mode_stack.setObjectName('slides_mode_stack')
        self.classic_mode_widget = QtWidgets.QWidget()
        index = self.dialog_layout.indexOf(self.central_layout)
        self.dialog_layout.removeItem(self.central_layout)
        self.central_layout.setParent(None)
        self.central_layout.setContentsMargins(0, 0, 0, 0)
        self.classic_mode_widget.setLayout(self.central_layout)
        self.mode_stack.addWidget(self.classic_mode_widget)
        self.mode_stack.addWidget(self.interactive_editor)
        self.dialog_layout.insertWidget(index, self.mode_stack, 1)
        self.title_layout.addWidget(self.mode_switch)
        self.interactive_editor.interactiveDataChanged.connect(self._on_interactive_data_changed)
        self.theme_combo_box.currentTextChanged.connect(self._on_theme_changed)

    def _add_structure_tools(self, toolbar):
        toolbar.add_toolbar_action(
            'newSlide', icon=editor_icon('split_slide'),
            tooltip=translate('InteractiveEditorPlugin', 'New slide (Ctrl+Enter)'),
            triggers=lambda: self.interactive_editor.insert_slide_split())

    def _slide_texts(self):
        return [self.slide_list_view.item(row).text() for row in range(self.slide_list_view.count())]

    def _list_parts(self):
        return [('', text) for text in self._slide_texts()]

    def _enter_interactive_mode(self):
        """
        Show the slides in the interactive editor.

        :return: False, staying with the list, when the editor would change them
        """
        texts = self._slide_texts()
        self.interactive_editor.set_slides(texts)
        if texts and _content(self.interactive_editor.get_slides()) != _content(texts):
            log.warning('Custom slides not shown in the interactive editor: they would change')
            return False
        self._was_empty = not texts
        self._show_interactive_editor(self.theme_combo_box.currentText())
        return True

    def _sync_interactive_to_classic(self):
        """
        Write the slides to the list. When there was no slide and nothing was typed there still is none, and OpenLP then
        asks for at least one.
        """
        texts = self.interactive_editor.get_slides()
        if self._was_empty and self.interactive_editor.is_empty():
            texts = []
        self.slide_list_view.clear()
        self.slide_list_view.addItems(texts)
        self.on_current_row_changed(self.slide_list_view.currentRow())

    def _validate(self):
        # Every way of saving starts with this
        if self.is_interactive:
            self._write_to_list()
        return super()._validate()

    def save_custom(self):
        is_saved = super().save_custom()
        if is_saved:
            self._save_backgrounds(self.custom_slide.id, self.custom_slide.title)
        return is_saved

    def load_custom(self, id, preview=False):
        super().load_custom(id, preview)
        self._load_backgrounds(id, self.custom_slide.title)
        self._link_preview(CustomPreviewLink, preview)
