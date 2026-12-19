# -*- coding: utf-8 -*-

##########################################################################
# OpenLP - Open Source Lyrics Projection                                 #
# ---------------------------------------------------------------------- #
# Copyright (c) 2008-2024 OpenLP Developers                              #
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
The window for choosing a version of each song that was edited on this computer and on another one.

Both versions are shown side by side in one table, so their lines stay aligned while scrolling.
"""
import html

from PyQt5 import QtCore, QtGui, QtWidgets

from openlp.core.common.i18n import translate
from openlp.core.lib.ui import critical_error_message_box

from .reportdialog import format_time
from .songdiff import ADDED, CHANGED, REMOVED, compare_songs
from .sync import Choice, SyncError, copy_title

DARK_COLORS = {
    'removed': ('#4a1f1f', '#ffe0dc'), 'added': ('#1d4027', '#dcf7e0'), 'empty': ('#1a1a1a', ''),
    'same': ('', '#e0e0e0'), 'section': '#8fb8f0', 'fold': '#9a9a9a', 'number': '#8a8a8a', 'divider': '#2d2d2d',
}
LIGHT_COLORS = {
    'removed': ('#ffebe9', '#1f2328'), 'added': ('#dafbe1', '#1f2328'), 'empty': ('#f6f8fa', ''),
    'same': ('', '#1f2328'), 'section': '#0969da', 'fold': '#57606a', 'number': '#6e7781', 'divider': '#d0d7de',
}


def _cell(text, colors, number_color, number, mark):
    """The number, marker and text cells of one side of a row."""
    background, foreground = colors
    style = f' bgcolor="{background}"' if background else ''
    color = f' color: {foreground};' if foreground else ''
    return (f'<td{style} align="right" style="color: {number_color}; padding: 0 6px;">{html.escape(number)}</td>'
            f'<td{style} style="{color} padding: 0 4px;">{mark}</td>'
            f'<td{style} width="50%" style="{color} white-space: pre-wrap; padding: 0 8px 0 0;">'
            f'{html.escape(text)}</td>')


def render_rows(rows, dark=True):
    """
    Render :func:`~.songdiff.compare_songs` rows as an HTML table for a :class:`QTextBrowser`: this computer's
    version on the left, the other on the right.
    """
    palette = DARK_COLORS if dark else LIGHT_COLORS
    parts = ['<table width="100%" cellspacing="0" cellpadding="2" style="font-family: Consolas, \'Courier New\', '
             'monospace;">']
    for row in rows:
        if row.kind == 'section':
            parts.append(f'<tr><td colspan="7" style="color: {palette["section"]}; font-weight: bold; '
                         f'padding-top: 6px;">{html.escape(row.left)}</td></tr>')
            continue
        if row.kind == 'fold':
            parts.append(f'<tr><td colspan="7" style="color: {palette["fold"]}; font-style: italic;">… '
                         f'{html.escape(row.left)}</td></tr>')
            continue
        left_colors = palette['removed'] if row.change in (CHANGED, REMOVED) else \
            palette['empty'] if row.change == ADDED else palette['same']
        right_colors = palette['added'] if row.change in (CHANGED, ADDED) else \
            palette['empty'] if row.change == REMOVED else palette['same']
        left_mark = '−' if row.change in (CHANGED, REMOVED) else ''
        right_mark = '+' if row.change in (CHANGED, ADDED) else ''
        left = _cell(row.left, left_colors, palette['number'], row.left_number, left_mark)
        right = _cell(row.right, right_colors, palette['number'], row.right_number, right_mark)
        parts.append(f'<tr>{left}<td bgcolor="{palette["divider"]}" width="2"></td>{right}</tr>')
    parts.append('</table>')
    return ''.join(parts)


class ConflictDialog(QtWidgets.QDialog):
    """
    Steps through conflicts and applies the chosen version of each with ``resolve(conflict, choice)``, which
    raises :class:`~.sync.SyncError` when it cannot.
    """
    def __init__(self, parent, conflicts, resolve, instance):
        super().__init__(parent)
        self.conflicts = list(conflicts)
        self.resolve = resolve
        self.instance = instance or translate('SongSyncPlugin.ConflictDialog', 'This computer')
        self.resolved = []
        self.index = 0
        self.setObjectName('ConflictDialog')
        self.setWindowFlags(self.windowFlags() & ~QtCore.Qt.WindowContextHelpButtonHint)
        self.setWindowTitle(translate('SongSyncPlugin.ConflictDialog', 'Resolve Conflicts'))
        self.resize(1000, 640)
        layout = QtWidgets.QVBoxLayout(self)

        self.title_label = QtWidgets.QLabel(self)
        font = self.title_label.font()
        font.setBold(True)
        font.setPointSizeF(font.pointSizeF() * 1.15)
        self.title_label.setFont(font)
        layout.addWidget(self.title_label)
        self.info_label = QtWidgets.QLabel(self)
        self.info_label.setWordWrap(True)
        layout.addWidget(self.info_label)

        sides = QtWidgets.QHBoxLayout()
        self.left_label = QtWidgets.QLabel(self)
        self.right_label = QtWidgets.QLabel(self)
        sides.addWidget(self.left_label, 1)
        sides.addWidget(self.right_label, 1)
        layout.addLayout(sides)

        self.diff_browser = QtWidgets.QTextBrowser(self)
        self.diff_browser.setObjectName('diff_browser')
        fixed = QtGui.QFontDatabase.systemFont(QtGui.QFontDatabase.FixedFont)
        fixed.setPointSizeF(self.font().pointSizeF())
        self.diff_browser.setFont(fixed)
        layout.addWidget(self.diff_browser, 1)

        self.keep_group = QtWidgets.QGroupBox(translate('SongSyncPlugin.ConflictDialog', 'Keep'), self)
        keep_layout = QtWidgets.QHBoxLayout(self.keep_group)
        self.mine_radio = QtWidgets.QRadioButton(self.keep_group)
        self.theirs_radio = QtWidgets.QRadioButton(self.keep_group)
        self.both_radio = QtWidgets.QRadioButton(self.keep_group)
        self.choice_group = QtWidgets.QButtonGroup(self)
        for radio in (self.mine_radio, self.theirs_radio, self.both_radio):
            keep_layout.addWidget(radio)
            self.choice_group.addButton(radio)
        keep_layout.addStretch()
        self.choice_group.buttonToggled.connect(self.update_buttons)
        layout.addWidget(self.keep_group)

        buttons = QtWidgets.QHBoxLayout()
        self.previous_button = QtWidgets.QPushButton(translate('SongSyncPlugin.ConflictDialog', '< Previous'), self)
        self.next_button = QtWidgets.QPushButton(translate('SongSyncPlugin.ConflictDialog', 'Next >'), self)
        self.later_button = QtWidgets.QPushButton(translate('SongSyncPlugin.ConflictDialog', 'Decide Later'), self)
        self.apply_button = QtWidgets.QPushButton(translate('SongSyncPlugin.ConflictDialog', 'Apply'), self)
        self.apply_button.setDefault(True)
        for button in (self.previous_button, self.next_button, self.later_button, self.apply_button):
            button.setAutoDefault(False)
        buttons.addWidget(self.previous_button)
        buttons.addWidget(self.next_button)
        buttons.addStretch()
        buttons.addWidget(self.later_button)
        buttons.addWidget(self.apply_button)
        layout.addLayout(buttons)
        self.previous_button.clicked.connect(lambda: self.show_conflict(self.index - 1))
        self.next_button.clicked.connect(lambda: self.show_conflict(self.index + 1))
        self.later_button.clicked.connect(self.reject)
        self.apply_button.clicked.connect(self.apply)

        self.show_conflict(0)

    @property
    def current(self):
        return self.conflicts[self.index]

    def _is_dark(self):
        return self.palette().color(QtGui.QPalette.Base).lightness() < 128

    def show_conflict(self, index):
        self.index = max(0, min(index, len(self.conflicts) - 1))
        conflict = self.current
        other = conflict.remote_computer or translate('SongSyncPlugin.ConflictDialog', 'Another computer')
        self.title_label.setText(translate('SongSyncPlugin.ConflictDialog', 'Conflict {number} of {total}: {title}')
                                 .format(number=self.index + 1, total=len(self.conflicts), title=conflict.title))
        if conflict.remote_deleted:
            info = translate('SongSyncPlugin.ConflictDialog',
                             'This song was changed on this computer but deleted on {other} since the last sync. '
                             'Keep it on every computer, or delete it here too.')
        elif conflict.local_deleted:
            info = translate('SongSyncPlugin.ConflictDialog',
                             'This song was deleted on this computer but changed on {other} since the last sync. '
                             'Keep it deleted everywhere, or bring back {other}\u2019s version.')
        else:
            info = translate('SongSyncPlugin.ConflictDialog',
                             'This song was changed on this computer and on {other} since the last sync. '
                             'Choose the version every computer should keep.')
        self.info_label.setText(info.format(other=other))
        edited = translate('SongSyncPlugin.ConflictDialog', 'edited {time}')
        deleted = translate('SongSyncPlugin.ConflictDialog', 'deleted {time}')
        self.left_label.setText('<b>{name}</b> {this} · {edited}'.format(
            name=html.escape(self.instance), this=translate('SongSyncPlugin.ConflictDialog', '(this computer)'),
            edited=(deleted if conflict.local_deleted else edited).format(
                time=format_time(conflict.local_modified))).rstrip())
        self.right_label.setText('<b>{name}</b> · {edited}'.format(
            name=html.escape(other), edited=(deleted if conflict.remote_deleted else edited).format(
                time=format_time(conflict.remote_modified))).rstrip())
        right_xml = None if conflict.remote_deleted else conflict.remote['openlyrics']
        self.diff_browser.setHtml(render_rows(compare_songs(conflict.local_xml, right_xml), self._is_dark()))
        if conflict.remote_deleted:
            self.mine_radio.setText(translate('SongSyncPlugin.ConflictDialog', 'Keep it ({name}\u2019s version)')
                                    .format(name=self.instance))
            self.theirs_radio.setText(translate('SongSyncPlugin.ConflictDialog', 'Delete it here too'))
        elif conflict.local_deleted:
            self.mine_radio.setText(translate('SongSyncPlugin.ConflictDialog', 'Keep it deleted'))
            self.theirs_radio.setText(translate('SongSyncPlugin.ConflictDialog', 'Bring back {name}\u2019s version')
                                      .format(name=other))
        else:
            self.mine_radio.setText(translate('SongSyncPlugin.ConflictDialog', '{name}\u2019s version (this computer)')
                                    .format(name=self.instance))
            self.theirs_radio.setText(translate('SongSyncPlugin.ConflictDialog', '{name}\u2019s version')
                                      .format(name=other))
        self.both_radio.setVisible(not (conflict.local_deleted or conflict.remote_deleted))
        self.both_radio.setText(translate('SongSyncPlugin.ConflictDialog', 'Both, as two separate songs'))
        self.both_radio.setToolTip(translate('SongSyncPlugin.ConflictDialog',
                                             'Keeps {other}\u2019s version under this title, and this computer\u2019s '
                                             'as "{title}".').format(
            other=other, title=copy_title(conflict.title, self.instance, conflict.remote.get('title', ''))))
        # Never carry a choice over to another song.
        self.choice_group.setExclusive(False)
        for radio in (self.mine_radio, self.theirs_radio, self.both_radio):
            radio.setChecked(False)
        self.choice_group.setExclusive(True)
        self.update_buttons()

    def choice(self):
        if self.mine_radio.isChecked():
            return Choice.KEEP_MINE
        if self.theirs_radio.isChecked():
            return Choice.KEEP_THEIRS
        if self.both_radio.isChecked():
            return Choice.KEEP_BOTH
        return None

    def update_buttons(self, *_args):
        self.previous_button.setEnabled(self.index > 0)
        self.next_button.setEnabled(self.index < len(self.conflicts) - 1)
        self.apply_button.setEnabled(self.choice() is not None)

    def apply(self):
        choice = self.choice()
        if choice is None:
            return
        conflict = self.current
        try:
            self.resolve(conflict, choice)
        except SyncError as error:
            critical_error_message_box(translate('SongSyncPlugin.ConflictDialog', 'Could Not Resolve Conflict'),
                                       str(error), self)
            return
        self.resolved.append(conflict)
        self.conflicts.pop(self.index)
        if not self.conflicts:
            self.accept()
            return
        self.show_conflict(self.index)
