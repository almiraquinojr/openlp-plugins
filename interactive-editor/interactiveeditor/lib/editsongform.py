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

from PyQt5 import QtCore, QtGui, QtWidgets

from openlp.core.common.i18n import translate
from openlp.core.common.registry import Registry
from openlp.core.lib.ui import critical_error_message_box
from openlp.core.ui.icons import UiIcons
from openlp.core.widgets.toolbar import OpenLPToolbar
from openlp.plugins.songs.forms.editsongform import EditSongForm
from openlp.plugins.songs.lib import VerseType

from .icons import editor_icon
from .interactiveeditor import TEXT_SIZES, InteractiveEditorWidget
from .lyricsformatting import TAG_TOKEN
from .previewlink import PreviewLink

log = logging.getLogger(__name__)

# The song editor's size the first time interactive mode is used (later, the last size used is restored)
INTERACTIVE_EDITOR_WIDTH = 1100
INTERACTIVE_EDITOR_HEIGHT = 760
CLASSIC, INTERACTIVE = 0, 1
# The space left above and below the mode switch in the tab bar, together
MODE_SWITCH_MARGIN = 4
MODE_SWITCH_STYLE = 'QToolButton {{ border: 1px solid {border}; padding: 0 10px; }}' \
    'QToolButton:hover {{ background-color: {hover}; }}' \
    'QToolButton:checked {{ background-color: palette(highlight); color: palette(highlighted-text); }}'
SPLITS = re.compile(r'\[--}{--\]|\[---\]')


def _blend(palette, amount):
    """
    The window colour moved towards the text colour, which shows on both light and dark palettes.

    :param float amount: 0 for the window colour, 1 for the text colour
    """
    window, text = palette.color(palette.Window), palette.color(palette.WindowText)
    return '#' + ''.join('{:02x}'.format(round(w + (t - w) * amount))
                         for w, t in zip(window.getRgb()[:3], text.getRgb()[:3]))


def _content(verses):
    """
    What must survive the trip through the editor: each verse's label and its words, apart from line breaks, slide
    splits and formatting tags, which the editor may write differently.
    """
    return [(verse_def, ''.join(TAG_TOKEN.sub('', SPLITS.sub('', text)).split())) for verse_def, text in verses]


class InteractiveEditSongForm(EditSongForm):
    """
    The song editor, with a switch that changes the lyrics between OpenLP's verse list and the interactive editor.
    The verse list stays the form's data: the interactive lyrics are written back to it before they are used.
    """
    # False until the interactive mode is built, and for good if that fails: the form is then OpenLP's own
    has_interactive_mode = False

    def __init__(self, media_item, parent, manager):
        super().__init__(media_item, parent, manager)
        self._preview_link = None
        self._classic_size = None
        # The warning line shows the verse order warning and, in interactive mode, slides that overflow the screen
        self._verse_order_warning = ''
        self._overflow_labels = []
        try:
            self._setup_interactive_mode()
            self.has_interactive_mode = True
        except Exception:
            log.exception('Could not set up the interactive song editor')

    # ---- User interface ------------------------------------------------------------------------------------------

    def _setup_interactive_mode(self):
        """
        Add the interactive editor to the Title & Lyrics tab, and the switch between it and the verse list.
        """
        self._retranslate_interactive_mode()
        self.interactive_editor = InteractiveEditorWidget(self)
        self._create_mode_switch()
        self._create_toolbar()
        # The verse list and its buttons become the first page of a stack, and the interactive editor the second
        layout = self.lyrics_tab_layout
        self.lyrics_mode_stack = QtWidgets.QStackedWidget(self.lyrics_tab)
        self.lyrics_mode_stack.setObjectName('lyrics_mode_stack')
        self.classic_mode_widget = QtWidgets.QWidget()
        classic_layout = QtWidgets.QHBoxLayout(self.classic_mode_widget)
        classic_layout.setContentsMargins(0, 0, 0, 0)
        layout.removeWidget(self.verse_list_widget)
        classic_layout.addWidget(self.verse_list_widget)
        layout.removeItem(self.verse_buttons_layout)
        self.verse_buttons_layout.setParent(None)
        classic_layout.addLayout(self.verse_buttons_layout)
        self.lyrics_mode_stack.addWidget(self.classic_mode_widget)
        self.lyrics_mode_stack.addWidget(self.interactive_editor)
        layout.removeWidget(self.verse_order_label)
        layout.removeWidget(self.verse_order_edit)
        layout.addWidget(self.lyrics_mode_stack, 3, 0, 1, 3)
        layout.addWidget(self.verse_order_label, 4, 0)
        layout.addWidget(self.verse_order_edit, 4, 1, 1, 2)
        # The stack spans all columns, which would otherwise widen the one with the labels
        layout.setColumnStretch(1, 1)
        self.interactive_editor.interactiveDataChanged.connect(self._on_interactive_data_changed)
        self.interactive_editor.overflowChanged.connect(self.on_overflow_changed)
        self.interactive_editor.slidesChanged.connect(self.on_interactive_sections_changed)
        self.theme_combo_box.currentTextChanged.connect(self._on_theme_changed)

    def _create_mode_switch(self):
        """
        The "Verse list | Interactive" switch, at the right end of the tab bar.
        """
        self.mode_switch = QtWidgets.QWidget(self.song_tab_widget)
        self.mode_switch.setObjectName('lyrics_mode_switch')
        palette = self.palette()
        self.mode_switch.setStyleSheet(MODE_SWITCH_STYLE.format(border=_blend(palette, .35),
                                                                hover=_blend(palette, .12)))
        layout = QtWidgets.QHBoxLayout(self.mode_switch)
        layout.setContentsMargins(0, 0, 0, MODE_SWITCH_MARGIN // 2)
        layout.setSpacing(0)
        self.mode_button_group = QtWidgets.QButtonGroup(self.mode_switch)
        self.classic_mode_button = self._add_mode_button(
            CLASSIC, translate('InteractiveEditorPlugin', 'Verse list'),
            translate('InteractiveEditorPlugin', 'Edit the lyrics verse by verse'))
        self.interactive_mode_button = self._add_mode_button(
            INTERACTIVE, translate('InteractiveEditorPlugin', 'Interactive'),
            translate('InteractiveEditorPlugin', 'Edit all lyrics as text with a preview of each slide'))
        self.classic_mode_button.setChecked(True)
        self.song_tab_widget.setCornerWidget(self.mode_switch, QtCore.Qt.Corner.TopRightCorner)
        self.song_tab_widget.currentChanged.connect(self._update_mode_switch)

    def _add_mode_button(self, mode, text, tooltip):
        button = QtWidgets.QToolButton(self.mode_switch)
        button.setText(text)
        button.setToolTip(tooltip)
        button.setCheckable(True)
        button.setFocusPolicy(QtCore.Qt.FocusPolicy.TabFocus)
        button.clicked.connect(lambda: self._on_mode_clicked(mode))
        self.mode_button_group.addButton(button, mode)
        self.mode_switch.layout().addWidget(button)
        return button

    def _on_mode_clicked(self, mode):
        if mode != self.lyrics_mode_stack.currentIndex():
            self.on_mode_toggle()

    def _update_mode_switch(self):
        """
        Show the mode in use on the switch, and the switch only where it does something: with the lyrics.
        """
        self.mode_button_group.button(self.lyrics_mode_stack.currentIndex()).setChecked(True)
        # The tab bar cuts off anything higher than itself, and its height depends on the style and font in use
        height = self.song_tab_widget.tabBar().sizeHint().height() - MODE_SWITCH_MARGIN
        for button in self.mode_button_group.buttons():
            button.setFixedHeight(height)
        self.mode_switch.setVisible(self.is_plugin_active() and
                                    self.song_tab_widget.currentWidget() is self.lyrics_tab)

    def _create_toolbar(self):
        """
        The editing tools, on top of the interactive editor's text box.
        """
        editor = self.interactive_editor
        toolbar = self.lyrics_toolbar = OpenLPToolbar(self)
        toolbar.setObjectName('song_editor_toolbar')
        self.insert_section_button = self._add_menu_button(
            'insertSection', editor_icon('insert_section'), translate('InteractiveEditorPlugin', 'Insert section'),
            editor.create_section_menu)
        toolbar.add_toolbar_action(
            'splitSlide', icon=editor_icon('split_slide'),
            tooltip=translate('InteractiveEditorPlugin', 'Split slide (Ctrl+Enter)'),
            triggers=lambda: editor.insert_slide_split())
        toolbar.add_toolbar_action(
            'optionalSplit', icon=editor_icon('optional_split'),
            tooltip=translate('InteractiveEditorPlugin', 'Optional split: only split here if the text does not fit '
                              '(Ctrl+Shift+Enter)'),
            triggers=lambda: editor.insert_optional_split())
        toolbar.addSeparator()
        toolbar.add_toolbar_action(
            'bold', icon=UiIcons().bold, tooltip=translate('InteractiveEditorPlugin', 'Bold'),
            triggers=lambda: editor.toggle_formatting('st'))
        toolbar.add_toolbar_action(
            'italic', icon=UiIcons().italic, tooltip=translate('InteractiveEditorPlugin', 'Italic'),
            triggers=lambda: editor.toggle_formatting('it'))
        self.formatting_tags_button = self._add_menu_button(
            'formattingTags', editor_icon('formatting_tags'), translate('InteractiveEditorPlugin', 'Formatting tags'),
            editor.create_formatting_menu)
        toolbar.addSeparator()
        # (Ctrl+= is Ctrl++ without Shift)
        self.text_smaller_action = self._add_text_size_action(
            'textSmaller', editor_icon('text_smaller'),
            translate('InteractiveEditorPlugin', 'Smaller text in the editor (Ctrl+-)'), -1, ['Ctrl+-'])
        self.text_larger_action = self._add_text_size_action(
            'textLarger', editor_icon('text_larger'),
            translate('InteractiveEditorPlugin', 'Larger text in the editor (Ctrl++)'), 1, ['Ctrl++', 'Ctrl+='])
        editor.set_toolbar(toolbar)
        self._set_text_size(self.settings.value('interactive_editor/text size'))

    def _add_text_size_action(self, name, icon, tooltip, step, shortcuts):
        action = self.lyrics_toolbar.add_toolbar_action(name, icon=icon, tooltip=tooltip,
                                                        triggers=lambda: self.on_text_size_step(step))
        action.setShortcuts([QtGui.QKeySequence(shortcut) for shortcut in shortcuts])
        action.setShortcutContext(QtCore.Qt.ShortcutContext.WidgetShortcut)
        # The shortcuts work while typing in the lyrics
        self.interactive_editor.text_edit.addAction(action)
        return action

    def on_text_size_step(self, step):
        """
        Make the lyrics' text one size larger (1) or smaller (-1), and remember it.
        """
        index = TEXT_SIZES.index(self.interactive_editor.text_edit.text_size) + step
        self._set_text_size(TEXT_SIZES[max(0, min(index, len(TEXT_SIZES) - 1))])
        self.settings.setValue('interactive_editor/text size', self.interactive_editor.text_edit.text_size)

    def _set_text_size(self, percent):
        text_edit = self.interactive_editor.text_edit
        text_edit.set_text_size(percent)
        self.text_smaller_action.setEnabled(text_edit.text_size > TEXT_SIZES[0])
        self.text_larger_action.setEnabled(text_edit.text_size < TEXT_SIZES[-1])

    def _add_menu_button(self, name, icon, tooltip, create_menu):
        button = QtWidgets.QToolButton(self.lyrics_toolbar)
        button.setObjectName(name)
        button.setIcon(icon)
        button.setToolTip(tooltip)
        button.setPopupMode(QtWidgets.QToolButton.ToolButtonPopupMode.InstantPopup)
        button.setMenu(create_menu(button))
        self.lyrics_toolbar.add_toolbar_widget(button)
        return button

    def _retranslate_interactive_mode(self):
        self.unknown_verses_in_order_warning = \
            translate('InteractiveEditorPlugin', '<strong>Warning:</strong> The verse order names a section that is '
                      'not in the lyrics.')
        self.slide_overflow_warning = \
            translate('InteractiveEditorPlugin', '<strong>Warning:</strong> Too long for one slide, will be split '
                      'automatically: {verses}.')

    # ---- Switching modes -----------------------------------------------------------------------------------------

    @staticmethod
    def is_plugin_active():
        """
        Whether the plugin is active in Settings > Manage Plugins. When it is not, the form is OpenLP's own.
        """
        plugin = Registry().get('interactive_editor_plugin')
        return bool(plugin and plugin.is_active())

    @property
    def is_interactive(self):
        return self.has_interactive_mode and self.lyrics_mode_stack.currentIndex() == INTERACTIVE

    def on_mode_toggle(self):
        """
        Switch between the verse list and the interactive editor, and remember the choice.
        """
        if self.is_interactive:
            if self._reject_unlabelled_text():
                self._update_mode_switch()
                return
            self._sync_interactive_to_classic()
            self._leave_interactive_mode()
        elif not self._enter_interactive_mode():
            self._update_mode_switch()
            critical_error_message_box(message=translate(
                'InteractiveEditorPlugin', 'This song has verses the interactive editor cannot show without changing '
                'them. Please edit it in the verse list.'))
            return
        self.on_interactive_sections_changed()
        self.settings.setValue('interactive_editor/interactive mode', self.is_interactive)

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
        self.interactive_editor.set_theme(self.theme_combo_box.currentText())
        self.lyrics_mode_stack.setCurrentIndex(INTERACTIVE)
        self._update_mode_switch()
        self._enter_interactive_size()
        self.interactive_editor.setup_preview()
        if not verses:
            # Ready to type the first verse. (Only now, as a widget that is not shown yet cannot take the focus)
            self.interactive_editor.text_edit.setFocus()
        return True

    def _leave_interactive_mode(self):
        """
        Go back to the verse list, as it is.
        """
        if self.is_interactive:
            self._leave_interactive_size()
        self.interactive_editor.cleanup()
        self.lyrics_mode_stack.setCurrentIndex(CLASSIC)
        self._update_mode_switch()
        self._overflow_labels = []
        self.verse_order_edit.setPlaceholderText('')

    def _enter_interactive_size(self):
        """
        Give interactive editing room: restore the size and lyrics/preview split last used in interactive mode, or
        enlarge the dialog the first time, within the screen.
        """
        self._classic_size = self.size()
        geometry = self.settings.value('interactive_editor/geometry')
        if not geometry or not self.restoreGeometry(geometry):
            available = self.screen().availableGeometry() if self.screen() else QtCore.QRect(0, 0, 1280, 800)
            # (self.width is an attribute of OpenLP's form, so use size() for the dialog's size)
            current = self.size()
            self.resize(min(max(current.width(), INTERACTIVE_EDITOR_WIDTH), available.width()),
                        min(max(current.height(), INTERACTIVE_EDITOR_HEIGHT), available.height()))
        splitter_state = self.settings.value('interactive_editor/lyrics split')
        if splitter_state:
            self.interactive_editor.splitter.restoreState(splitter_state)

    def _leave_interactive_size(self):
        """
        Remember the interactive size and lyrics/preview split, and go back to the classic size.
        """
        self.settings.setValue('interactive_editor/geometry', self.saveGeometry())
        self.settings.setValue('interactive_editor/lyrics split', self.interactive_editor.splitter.saveState())
        if self._classic_size:
            self.resize(self._classic_size)

    def showEvent(self, event):
        """
        Reopen in interactive mode if that is what the user last chose. Deferred until the dialog is visible,
        because the preview display needs a laid-out parent to size itself.
        """
        super().showEvent(event)
        if not self.has_interactive_mode or event.spontaneous():
            return
        active = self.is_plugin_active()
        self._update_mode_switch()
        if active and self.settings.value('interactive_editor/interactive mode') and not self.is_interactive:
            QtCore.QTimer.singleShot(0, self._restore_interactive_mode)

    def _restore_interactive_mode(self):
        if self.isVisible() and not self.is_interactive and self._enter_interactive_mode():
            self.on_interactive_sections_changed()

    def done(self, result):
        """
        Every way of closing the form ends here (Save, Cancel, Esc and the window's close button).
        """
        link, self._preview_link = self._preview_link, None
        if self.has_interactive_mode:
            self._leave_interactive_mode()
        if link:
            # A cancelled edit must not leave unsaved lyrics in Preview, from where they could be sent Live
            link.finish(restore=result != QtWidgets.QDialog.DialogCode.Accepted)
        super().done(result)

    # ---- Lyrics --------------------------------------------------------------------------------------------------

    def _verse_items(self):
        return [self.verse_list_widget.item(row, 0) for row in range(self.verse_list_widget.rowCount())]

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
            self._sync_interactive_to_classic()
        return super()._validate_song()

    def on_preview(self, button):
        """
        Save & Preview (this is called for every button): OpenLP saves the verse list, so bring it up to date first.
        """
        if self.is_interactive and button.objectName() == 'preview_button':
            if self._reject_unlabelled_text():
                return
            self._sync_interactive_to_classic()
        super().on_preview(button)

    def load_song(self, song_id, preview=False):
        super().load_song(song_id, preview)
        self._preview_link = None
        if preview and self.has_interactive_mode and self.is_plugin_active():
            # Only the Preview panel's edit button asks for a preview, so it is showing this song
            controller = Registry().get('preview_controller')
            if controller and controller.service_item and controller.service_item.is_text():
                self._preview_link = PreviewLink(controller)

    def _on_interactive_data_changed(self, verses, theme_name, slide_index):
        if self._preview_link and self.is_interactive:
            try:
                self._preview_link.update(verses, theme_name, slide_index)
            except Exception:
                log.exception('Could not update the Preview panel')

    def _on_theme_changed(self, theme_name):
        if self.is_interactive:
            self.interactive_editor.set_theme(theme_name)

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
