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
The interactive mode of OpenLP's editor windows: what those of songs and custom slides have in common.
"""
import logging

from PyQt5 import QtCore, QtGui, QtWidgets

from openlp.core.common.i18n import translate
from openlp.core.common.registry import Registry
from openlp.core.lib.ui import critical_error_message_box
from openlp.core.ui.icons import UiIcons
from openlp.core.widgets.toolbar import OpenLPToolbar

from .backgrounds import BackgroundStore, Part, match_entries, to_entries
from .icons import editor_icon
from .slideeditor import TEXT_SIZES
from .switchstyle import switch_style

log = logging.getLogger(__name__)

# The window's size the first time interactive mode is used, as a share of the screen's width and height. Later, the
# last size used is restored
SCREEN_SHARE = 0.9
CLASSIC, INTERACTIVE = 0, 1


class InteractiveModeMixin:
    """
    A switch between the list of OpenLP's own form and the interactive editor, for a subclass of that form. The list
    stays the form's data: the text of the interactive editor is written back to it before it is used.

    The subclass creates ``interactive_editor``, ``mode_switch`` and ``mode_stack`` in :meth:`_setup_interactive_mode`.
    """
    # False until the interactive mode is built, and for good if that fails: the form is then OpenLP's own
    has_interactive_mode = False
    # The names of the settings for the mode used last, and for the window's size and layout in interactive mode
    mode_setting = None
    geometry_setting = None
    split_setting = None
    # What the user is told when the interactive editor cannot show what is in the list
    not_editable_message = ''
    # What the backgrounds are saved as: SONGS or CUSTOM
    backgrounds_kind = None
    # The backgrounds of the slides, as the result of to_entries()
    _backgrounds = ()
    _preview_link = None
    _classic_size = None

    def _build_interactive_mode(self):
        """
        Add the interactive mode to the form. When that fails the form stays as OpenLP made it, as far as possible.
        """
        try:
            self._setup_interactive_mode()
            self.has_interactive_mode = True
        except Exception:
            log.exception('Could not set up the interactive editor')

    # ---- For the subclass ----------------------------------------------------------------------------------------

    def _setup_interactive_mode(self):
        """
        Create the interactive editor and the switch, and put them in the form.
        """
        raise NotImplementedError

    def _add_structure_tools(self, toolbar):
        """
        Add the tools that divide the text, at the start of the toolbar.
        """
        raise NotImplementedError

    def _enter_interactive_mode(self):
        """
        Show what is in the list in the interactive editor.

        :return: False, staying with the list, when the editor would lose some of the text
        """
        raise NotImplementedError

    def _sync_interactive_to_classic(self):
        """
        Write the text in the interactive editor to the list, which OpenLP validates and saves.
        """
        raise NotImplementedError

    def _list_parts(self):
        """
        The parts of the text in the list, as (label, text) pairs.
        """
        raise NotImplementedError

    def _can_leave_interactive_mode(self):
        """
        Whether all text can be written to the list. When it cannot, this tells the user why.
        """
        return True

    def _on_mode_changed(self):
        """
        Called after the user or the form switched modes.
        """

    # ---- User interface ------------------------------------------------------------------------------------------

    def _create_mode_switch(self, parent, classic_text, classic_tooltip, interactive_tooltip):
        """
        The switch between the list and the interactive editor.

        :param parent: The widget the switch is in
        :param classic_text: What the list is called
        """
        self.mode_switch = QtWidgets.QWidget(parent)
        self.mode_switch.setObjectName('editor_mode_switch')
        self.mode_switch.setStyleSheet(switch_style(self.palette()))
        layout = QtWidgets.QHBoxLayout(self.mode_switch)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.mode_button_group = QtWidgets.QButtonGroup(self.mode_switch)
        self.classic_mode_button = self._add_mode_button(CLASSIC, classic_text, classic_tooltip)
        self.interactive_mode_button = self._add_mode_button(
            INTERACTIVE, translate('InteractiveEditorPlugin', 'Interactive'), interactive_tooltip)
        self.classic_mode_button.setChecked(True)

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
        if mode != self.mode_stack.currentIndex():
            self.on_mode_toggle()

    def _update_mode_switch(self):
        """
        Show the mode in use on the switch, and the switch only when the plugin is active.
        """
        self.mode_button_group.button(self.mode_stack.currentIndex()).setChecked(True)
        self.mode_switch.setVisible(self.is_plugin_active())

    def _create_toolbar(self):
        """
        The editing tools, on top of the interactive editor's text box.
        """
        editor = self.interactive_editor
        toolbar = self.editor_toolbar = OpenLPToolbar(self)
        toolbar.setObjectName('interactive_editor_toolbar')
        self._add_structure_tools(toolbar)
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
        action = self.editor_toolbar.add_toolbar_action(name, icon=icon, tooltip=tooltip,
                                                        triggers=lambda: self.on_text_size_step(step))
        action.setShortcuts([QtGui.QKeySequence(shortcut) for shortcut in shortcuts])
        action.setShortcutContext(QtCore.Qt.ShortcutContext.WidgetShortcut)
        # The shortcuts work while typing in the editor
        self.interactive_editor.text_edit.addAction(action)
        return action

    def on_text_size_step(self, step):
        """
        Make the editor's text one size larger (1) or smaller (-1), and remember it.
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
        button = QtWidgets.QToolButton(self.editor_toolbar)
        button.setObjectName(name)
        button.setIcon(icon)
        button.setToolTip(tooltip)
        button.setPopupMode(QtWidgets.QToolButton.ToolButtonPopupMode.InstantPopup)
        button.setMenu(create_menu(button))
        self.editor_toolbar.add_toolbar_widget(button)
        return button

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
        return self.has_interactive_mode and self.mode_stack.currentIndex() == INTERACTIVE

    def on_mode_toggle(self):
        """
        Switch between the list and the interactive editor, and remember the choice.
        """
        if self.is_interactive:
            if not self._can_leave_interactive_mode():
                self._update_mode_switch()
                return
            self._write_to_list()
            self._leave_interactive_mode()
        elif not self._enter_interactive_mode():
            self._update_mode_switch()
            critical_error_message_box(message=self.not_editable_message)
            return
        self._on_mode_changed()
        self.settings.setValue(self.mode_setting, self.is_interactive)

    def _show_interactive_editor(self, theme_name):
        """
        Go to the interactive editor, once it has the text.
        """
        self._set_text_size(self.settings.value('interactive_editor/text size'))
        # (The editor's parts, as it can have more splits than the list)
        parts = [(part.label, part.text) for part in self.interactive_editor.get_parts()]
        self.interactive_editor.set_backgrounds(match_entries(parts, self._backgrounds))
        self.interactive_editor.set_theme(theme_name)
        self.mode_stack.setCurrentIndex(INTERACTIVE)
        self._update_mode_switch()
        self._enter_interactive_size()
        self.interactive_editor.show_editor()

    def _leave_interactive_mode(self):
        """
        Go back to the list, as it is.
        """
        if self.is_interactive:
            self._leave_interactive_size()
        self.interactive_editor.cleanup()
        self.mode_stack.setCurrentIndex(CLASSIC)
        self._update_mode_switch()

    def _enter_interactive_size(self):
        """
        Give interactive editing room: restore the size and text/slides split last used in interactive mode, or
        enlarge the dialog the first time, within the screen.
        """
        self._classic_size = self.size()
        geometry = self.settings.value(self.geometry_setting)
        if not geometry or not self.restoreGeometry(geometry):
            available = self.screen().availableGeometry() if self.screen() else QtCore.QRect(0, 0, 1280, 800)
            self.resize(available.size() * SCREEN_SHARE)
            self._center_on(available.center())
        splitter_state = self.settings.value(self.split_setting)
        if splitter_state:
            self.interactive_editor.splitter.restoreState(splitter_state)

    def _leave_interactive_size(self):
        """
        Remember the interactive size and text/slides split, and go back to the classic size.
        """
        self.settings.setValue(self.geometry_setting, self.saveGeometry())
        self.settings.setValue(self.split_setting, self.interactive_editor.splitter.saveState())
        if self._classic_size:
            center = self.frameGeometry().center()
            self.resize(self._classic_size)
            self._center_on(center)

    def _center_on(self, point):
        frame = self.frameGeometry()
        frame.moveCenter(point)
        self.move(frame.topLeft())

    def showEvent(self, event):
        """
        Reopen in interactive mode if that is what the user last chose. Deferred until the dialog is visible and has
        its size, which interactive mode changes.
        """
        super().showEvent(event)
        if not self.has_interactive_mode or event.spontaneous():
            return
        active = self.is_plugin_active()
        self._update_mode_switch()
        if active and self.settings.value(self.mode_setting) and not self.is_interactive:
            QtCore.QTimer.singleShot(0, self._restore_interactive_mode)

    def _restore_interactive_mode(self):
        if self.isVisible() and not self.is_interactive and self._enter_interactive_mode():
            self._on_mode_changed()

    def done(self, result):
        """
        Every way of closing the form ends here (Save, Cancel, Esc and the window's close button).
        """
        link, self._preview_link = self._preview_link, None
        if self.has_interactive_mode:
            self._leave_interactive_mode()
        if link:
            # A cancelled edit must not leave unsaved text in Preview, from where they could be sent Live
            link.finish(restore=result != QtWidgets.QDialog.DialogCode.Accepted)
        super().done(result)

    # ---- Backgrounds ---------------------------------------------------------------------------------------------

    def _load_backgrounds(self, item_id, title):
        """
        Get the saved backgrounds of what is edited, once it is in the list.
        """
        self._backgrounds = []
        if not self.has_interactive_mode:
            return
        try:
            parts = self._list_parts()
            backgrounds = BackgroundStore().load(self.backgrounds_kind, item_id, title, parts)
            self._backgrounds = to_entries([Part(*part, background) for part, background in zip(parts, backgrounds)])
        except Exception:
            log.exception('Could not load the backgrounds of the slides')

    def _write_to_list(self):
        """
        Write the text in the interactive editor to the list, and keep the backgrounds.
        """
        self._backgrounds = to_entries(self.interactive_editor.get_parts())
        self._sync_interactive_to_classic()

    def _save_backgrounds(self, item_id, title):
        """
        Save the backgrounds, once OpenLP saved the text in the list. That text may have been edited in the list too.
        """
        if not self.has_interactive_mode:
            return
        try:
            parts = self._list_parts()
            BackgroundStore().save(self.backgrounds_kind, item_id, title, [
                Part(*part, background) for part, background in zip(parts, match_entries(parts, self._backgrounds))])
        except Exception:
            log.exception('Could not save the backgrounds of the slides')
            critical_error_message_box(message=translate(
                'InteractiveEditorPlugin', 'The text was saved, but not the backgrounds of its slides.'))

    # ---- Preview -------------------------------------------------------------------------------------------------

    def _link_preview(self, link_class, preview):
        """
        Let the Preview panel follow the edits, when what is edited is shown there.

        :param link_class: The PreviewLink to use
        :param preview: Whether the form was opened from the Preview panel: only its edit button asks for a preview
        """
        self._preview_link = None
        if preview and self.has_interactive_mode and self.is_plugin_active():
            controller = Registry().get('preview_controller')
            if controller and controller.service_item and controller.service_item.is_text():
                self._preview_link = link_class(controller)

    def _on_interactive_data_changed(self, content, theme_name, slide_index):
        if self._preview_link and self.is_interactive:
            try:
                self._preview_link.update(content, theme_name, slide_index, self.interactive_editor.get_parts())
            except Exception:
                log.exception('Could not update the Preview panel')

    def _on_theme_changed(self, theme_name):
        if self.is_interactive:
            self.interactive_editor.set_theme(theme_name)
