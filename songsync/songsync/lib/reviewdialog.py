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
The window for reviewing the songs changed on this computer before a sync sends them.
"""
import html

import qtawesome as qta
from PyQt5 import QtCore, QtGui, QtWidgets

from openlp.core.common.i18n import translate

from .conflictdialog import render_rows
from .reportdialog import DELETE_COLOR, ERROR_COLOR, RECEIVED_COLOR, SENT_COLOR, WARNING_COLOR, format_time
from .songdiff import compare_songs
from .sync import Change, Decision


# Each decision's icon, and its color when chosen.
DECISION_ICONS = {
    Decision.SEND: ('mdi.upload', SENT_COLOR),
    Decision.HOLD: ('mdi.clock-outline', WARNING_COLOR),
    Decision.DISCARD: ('mdi.undo', ERROR_COLOR),
}
UNCHOSEN_COLOR = '#9a9a9a'
DISABLED_COLOR = QtGui.QColor(154, 154, 154, 70)


def describe_change(kind):
    """What was done to a song here."""
    return {
        Change.SENT_NEW: translate('SongSyncPlugin.ReviewDialog', 'New song'),
        Change.SENT_UPDATE: translate('SongSyncPlugin.ReviewDialog', 'Edited'),
        Change.SENT_DELETE: translate('SongSyncPlugin.ReviewDialog', 'Deleted'),
    }[kind]


def describe_decision(decision, kind=None):
    """What a decision does, for a :class:`LocalChange` of this ``kind`` or, without one, for any song."""
    if decision == Decision.DISCARD:
        return {
            Change.SENT_NEW: translate('SongSyncPlugin.ReviewDialog', 'Discard: delete the new song'),
            Change.SENT_UPDATE: translate('SongSyncPlugin.ReviewDialog',
                                          'Discard: go back to the server\u2019s version'),
            Change.SENT_DELETE: translate('SongSyncPlugin.ReviewDialog', 'Discard: bring the song back'),
        }.get(kind, translate('SongSyncPlugin.ReviewDialog', 'Discard'))
    if decision == Decision.HOLD:
        return translate('SongSyncPlugin.ReviewDialog', 'Don\u2019t send yet')
    return translate('SongSyncPlugin.ReviewDialog', 'Send')


class DecisionButtons(QtWidgets.QWidget):
    """
    A button with an icon for each :class:`~.sync.Decision`. The chosen one is highlighted in its color, the others
    are gray.
    """
    chosen = QtCore.pyqtSignal(str)

    def __init__(self, parent=None, kind=None):
        """
        :param kind: The kind of the song's change, for the tooltips.
        """
        super().__init__(parent)
        layout = QtWidgets.QHBoxLayout(self)
        layout.setContentsMargins(4, 2, 4, 2)
        layout.setSpacing(4)
        self.buttons = {}
        for decision, (icon, color) in DECISION_ICONS.items():
            button = QtWidgets.QToolButton(self)
            button.setCheckable(True)
            button.setIcon(qta.icon(icon, color=UNCHOSEN_COLOR, color_on=color, color_disabled=DISABLED_COLOR))
            button.setIconSize(QtCore.QSize(20, 20))
            text = describe_decision(decision, kind)
            button.setText(text)
            button.setToolTip(text)
            button.setAccessibleName(text)
            red, green, blue, _alpha = QtGui.QColor(color).getRgb()
            button.setStyleSheet(
                'QToolButton { border: 1px solid transparent; border-radius: 4px; padding: 3px 8px; }'
                'QToolButton:hover, QToolButton:focus { border-color: #9a9a9a; }'
                f'QToolButton:checked {{ background: rgba({red}, {green}, {blue}, 60); border-color: {color}; }}')
            button.clicked.connect(lambda _checked, decision=decision: self.chosen.emit(decision))
            layout.addWidget(button)
            self.buttons[decision] = button

    def show_decision(self, decision):
        """Highlight a decision, or none when it is None."""
        for key, button in self.buttons.items():
            button.setChecked(key == decision)


def _is_dark(widget):
    return widget.palette().color(QtGui.QPalette.Base).lightness() < 128


class ReviewDialog(QtWidgets.QDialog):
    """
    Lists :class:`~.sync.LocalChange` and lets the user choose a :class:`~.sync.Decision` for each. When it is
    accepted, ``decisions`` maps each song's UUID to the choice; everything is sent unless changed.
    """
    def __init__(self, parent, changes):
        super().__init__(parent)
        self.changes = {change.uuid: change for change in changes}
        self.decisions = {change.uuid: Decision.SEND for change in changes}
        self.setObjectName('ReviewDialog')
        self.setWindowFlags(self.windowFlags() & ~QtCore.Qt.WindowContextHelpButtonHint)
        self.setWindowTitle(translate('SongSyncPlugin.ReviewDialog', 'Review Changes'))
        self.resize(1000, 700)
        layout = QtWidgets.QVBoxLayout(self)
        self.info_label = QtWidgets.QLabel(translate(
            'SongSyncPlugin.ReviewDialog', 'These songs changed on this computer since the last sync. Choose what to '
            'do with each before anything is sent.'), self)
        self.info_label.setWordWrap(True)
        layout.addWidget(self.info_label)
        all_songs = QtWidgets.QHBoxLayout()
        self.legend_labels = []
        for decision, text in (
                (Decision.SEND, translate('SongSyncPlugin.ReviewDialog', 'Send to the server')),
                (Decision.HOLD, translate('SongSyncPlugin.ReviewDialog', 'Don\u2019t send yet, ask next time')),
                (Decision.DISCARD, translate('SongSyncPlugin.ReviewDialog', 'Discard the change'))):
            icon, color = DECISION_ICONS[decision]
            icon_label = QtWidgets.QLabel(self)
            icon_label.setPixmap(qta.icon(icon, color=color).pixmap(20, 20))
            text_label = QtWidgets.QLabel(text, self)
            all_songs.addWidget(icon_label)
            all_songs.addWidget(text_label)
            all_songs.addSpacing(16)
            self.legend_labels.append(text_label)
        all_songs.addStretch()
        all_songs.addWidget(QtWidgets.QLabel(translate('SongSyncPlugin.ReviewDialog', 'All songs:'), self))
        self.all_buttons = DecisionButtons(self)
        self.all_buttons.chosen.connect(self.decide_all)
        all_songs.addWidget(self.all_buttons)
        layout.addLayout(all_songs)

        splitter = QtWidgets.QSplitter(QtCore.Qt.Vertical, self)
        splitter.setChildrenCollapsible(False)
        layout.addWidget(splitter, 1)
        self.song_tree = QtWidgets.QTreeWidget(splitter)
        self.song_tree.setObjectName('song_tree')
        self.song_tree.setRootIsDecorated(False)
        self.song_tree.setUniformRowHeights(True)
        self.song_tree.setIconSize(QtCore.QSize(18, 18))
        self.song_tree.setHeaderLabels([translate('SongSyncPlugin.ReviewDialog', 'Song'),
                                        translate('SongSyncPlugin.ReviewDialog', 'Change'),
                                        translate('SongSyncPlugin.ReviewDialog', 'Edited'),
                                        translate('SongSyncPlugin.ReviewDialog', 'What to do')])
        # Same reasoning as the sync log: match the labels' font on scaled Windows screens.
        label_font = QtWidgets.QApplication.font(self.info_label)
        metrics = QtGui.QFontMetrics(label_font)
        self.song_tree.setFont(label_font)
        header = self.song_tree.header()
        header.setFont(label_font)
        header.setMinimumHeight(metrics.height() + 10)
        header.setStretchLastSection(False)
        header.setSectionResizeMode(0, QtWidgets.QHeaderView.Stretch)
        for column, text in ((1, describe_change(Change.SENT_NEW)), (2, '18 Dec 19:41')):
            self.song_tree.setColumnWidth(column, metrics.horizontalAdvance(text) + 50)

        details = QtWidgets.QWidget(splitter)
        details_layout = QtWidgets.QVBoxLayout(details)
        details_layout.setContentsMargins(0, 0, 0, 0)
        sides = QtWidgets.QHBoxLayout()
        self.left_label = QtWidgets.QLabel(details)
        self.right_label = QtWidgets.QLabel(details)
        sides.addWidget(self.left_label, 1)
        sides.addWidget(self.right_label, 1)
        details_layout.addLayout(sides)
        self.diff_browser = QtWidgets.QTextBrowser(details)
        self.diff_browser.setObjectName('diff_browser')
        fixed = QtGui.QFontDatabase.systemFont(QtGui.QFontDatabase.FixedFont)
        fixed.setPointSizeF(self.font().pointSizeF())
        self.diff_browser.setFont(fixed)
        details_layout.addWidget(self.diff_browser, 1)
        splitter.setSizes([220, 380])

        self.button_box = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.Cancel, self)
        self.sync_button = self.button_box.addButton('', QtWidgets.QDialogButtonBox.AcceptRole)
        self.sync_button.setDefault(True)
        self.button_box.accepted.connect(self.accept)
        self.button_box.rejected.connect(self.reject)
        layout.addWidget(self.button_box)

        self.items = {}
        self.row_buttons = {}
        for change in changes:
            item = QtWidgets.QTreeWidgetItem([change.title, describe_change(change.kind),
                                              format_time(change.local_modified), ''])
            item.setData(0, QtCore.Qt.UserRole, change.uuid)
            item.setToolTip(0, change.title)
            item.setIcon(0, self._change_icon(change.kind))
            self.song_tree.addTopLevelItem(item)
            self.items[change.uuid] = item
            buttons = DecisionButtons(self.song_tree, change.kind)
            if not change.can_discard:
                discard = buttons.buttons[Decision.DISCARD]
                discard.setEnabled(False)
                discard.setToolTip(translate('SongSyncPlugin.ReviewDialog',
                                             'The server no longer has this song to go back to'))
            buttons.chosen.connect(lambda decision, uuid=change.uuid: self.decide(uuid, decision))
            self.song_tree.setItemWidget(item, 3, buttons)
            item.setSizeHint(3, buttons.sizeHint())
            self.row_buttons[change.uuid] = buttons
        self.song_tree.setColumnWidth(3, max(buttons.sizeHint().width() for buttons in self.row_buttons.values()) + 8)
        self.song_tree.currentItemChanged.connect(self.show_change)
        self._show_decisions()
        self.song_tree.setCurrentItem(self.song_tree.topLevelItem(0))
        # Not the first button, whose focus outline would look like a choice.
        self.song_tree.setFocus()

    @staticmethod
    def _change_icon(kind):
        name, color = {Change.SENT_NEW: ('mdi.plus-circle', SENT_COLOR),
                       Change.SENT_UPDATE: ('mdi.pencil', RECEIVED_COLOR),
                       Change.SENT_DELETE: ('mdi.delete', DELETE_COLOR)}[kind]
        return qta.icon(name, color=color)

    def show_change(self, item, _previous=None):
        """Compare the server's version of a song with this computer's."""
        if item is None:
            return
        change = self.changes[item.data(0, QtCore.Qt.UserRole)]
        remote = change.remote or {}
        server = '<b>{name}</b>'.format(name=translate('SongSyncPlugin.ReviewDialog', 'On the server'))
        if remote.get('pushed_by'):
            server += ' · ' + translate('SongSyncPlugin.ReviewDialog', 'from {computer}').format(
                computer=html.escape(remote['pushed_by']))
        self.left_label.setText(server)
        self.right_label.setText('<b>{name}</b>'.format(
            name=translate('SongSyncPlugin.ReviewDialog', 'On this computer')))
        if change.kind != Change.SENT_NEW and not remote:
            self.diff_browser.setPlainText(translate('SongSyncPlugin.ReviewDialog',
                                                     'The server no longer has this song, so there is nothing to '
                                                     'compare it with.'))
            return
        rows = compare_songs(remote.get('openlyrics'), change.local_xml, 'the server', 'this computer')
        text = render_rows(rows, _is_dark(self))
        if all(row.kind == 'fold' for row in rows):
            text = '<p>{text}</p>'.format(text=translate(
                'SongSyncPlugin.ReviewDialog', 'The words and details are the same. The song was saved again, or only '
                'its formatting changed.')) + text
        self.diff_browser.setHtml(text)

    def decide(self, uuid, decision):
        """Choose for one song, and show what changed in it."""
        self.decisions[uuid] = decision
        self.song_tree.setCurrentItem(self.items[uuid])
        self._show_decisions()

    def decide_all(self, decision):
        """Choose for every song; one that cannot be discarded keeps its choice."""
        for uuid, change in self.changes.items():
            if decision != Decision.DISCARD or change.can_discard:
                self.decisions[uuid] = decision
        self._show_decisions()

    def _show_decisions(self):
        for uuid, buttons in self.row_buttons.items():
            buttons.show_decision(self.decisions[uuid])
        decisions = set(self.decisions.values())
        self.all_buttons.show_decision(decisions.pop() if len(decisions) == 1 else None)
        count = list(self.decisions.values()).count(Decision.SEND)
        if count == 0:
            text = translate('SongSyncPlugin.ReviewDialog', 'Finish Without Sending')
        elif count == 1:
            text = translate('SongSyncPlugin.ReviewDialog', 'Send 1 Song')
        else:
            text = translate('SongSyncPlugin.ReviewDialog', 'Send {count} Songs').format(count=count)
        self.sync_button.setText(text)

    def accept(self):
        """Close, after a confirmation when changes are to be discarded."""
        discarded = [change for uuid, change in self.changes.items() if self.decisions[uuid] == Decision.DISCARD]
        if discarded and not self.confirm_discard(discarded):
            return
        super().accept()

    def confirm_discard(self, changes):
        """Ask before discarding: the changes are not kept anywhere."""
        titles = [change.title for change in changes[:10]]
        if len(changes) > len(titles):
            titles.append(translate('SongSyncPlugin.ReviewDialog', 'and {count} more').format(
                count=len(changes) - len(titles)))
        text = translate('SongSyncPlugin.ReviewDialog', 'Discard the changes made on this computer to these songs? '
                         'This cannot be undone.') + '\n\n' + '\n'.join(titles)
        new_songs = sum(change.kind == Change.SENT_NEW for change in changes)
        if new_songs:
            text += '\n\n' + translate('SongSyncPlugin.ReviewDialog', 'New songs that will be deleted: {count}').format(
                count=new_songs)
        answer = QtWidgets.QMessageBox.warning(
            self, translate('SongSyncPlugin.ReviewDialog', 'Discard Changes'), text,
            QtWidgets.QMessageBox.StandardButtons(QtWidgets.QMessageBox.Discard | QtWidgets.QMessageBox.Cancel),
            QtWidgets.QMessageBox.Cancel)
        return answer == QtWidgets.QMessageBox.Discard
