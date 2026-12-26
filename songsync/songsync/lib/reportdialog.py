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
The window shown after Tools > Sync Songs: a log of what the sync did, filtered by tabs.
"""
from datetime import date

import qtawesome as qta
from PyQt5 import QtCore, QtGui, QtWidgets

from openlp.core.common.i18n import translate

from .sync import Change

RECEIVED_COLOR, SENT_COLOR, WARNING_COLOR, ERROR_COLOR, DONE_COLOR = '#5aa2ea', '#4caf50', '#f0b400', '#e53935', \
    '#4caf50'
DELETE_COLOR = '#e57373'
# Which entries each tab shows, in tab order.
TABS = ('all', 'received', 'sent', 'conflicts')
TAB_KINDS = {
    'all': None,
    'received': Change.RECEIVED,
    'sent': Change.SENT,
    'conflicts': (Change.CONFLICT, Change.RETRY),
}


def describe(kind):
    """The 'What happened' text for a log entry kind."""
    return {
        Change.RECEIVED_NEW: translate('SongSyncPlugin.ReportDialog', 'Received new song'),
        Change.RECEIVED_UPDATE: translate('SongSyncPlugin.ReportDialog', 'Received update'),
        Change.RECEIVED_DELETE: translate('SongSyncPlugin.ReportDialog', 'Deleted there, removed here'),
        Change.RECEIVED_RESTORE: translate('SongSyncPlugin.ReportDialog', 'Restored there, back here'),
        Change.SENT_NEW: translate('SongSyncPlugin.ReportDialog', 'Sent new song'),
        Change.SENT_UPDATE: translate('SongSyncPlugin.ReportDialog', 'Sent update'),
        Change.SENT_DELETE: translate('SongSyncPlugin.ReportDialog', 'Deleted here, sent'),
        Change.SENT_RESTORE: translate('SongSyncPlugin.ReportDialog', 'Restored here, sent'),
        Change.CONFLICT: translate('SongSyncPlugin.ReportDialog', 'Conflict: changed on both'),
        Change.RETRY: translate('SongSyncPlugin.ReportDialog', 'Changed elsewhere meanwhile: next sync'),
        Change.FAILED: translate('SongSyncPlugin.ReportDialog', 'Could not import'),
        Change.HELD: translate('SongSyncPlugin.ReportDialog', 'Not sent: kept for later'),
        Change.DISCARDED: translate('SongSyncPlugin.ReportDialog', 'Change discarded here'),
    }.get(kind, kind)


def entry_icon(kind):
    if kind in (Change.RECEIVED_DELETE, Change.SENT_DELETE):
        return qta.icon('mdi.delete', color=DELETE_COLOR)
    if kind in (Change.RECEIVED_RESTORE, Change.SENT_RESTORE):
        return qta.icon('mdi.restore', color=RECEIVED_COLOR)
    if kind in Change.RECEIVED:
        return qta.icon('mdi.download', color=RECEIVED_COLOR)
    if kind in Change.SENT:
        return qta.icon('mdi.upload', color=SENT_COLOR)
    if kind == Change.FAILED:
        return qta.icon('mdi.close-circle', color=ERROR_COLOR)
    if kind == Change.HELD:
        return qta.icon('mdi.clock-outline', color=WARNING_COLOR)
    if kind == Change.DISCARDED:
        return qta.icon('mdi.undo', color=DELETE_COLOR)
    return qta.icon('mdi.alert', color=WARNING_COLOR)


def format_time(value, today=None):
    """``19:41`` for today, ``18 Dec 19:41`` otherwise, '' for no time."""
    if value is None:
        return ''
    if value.date() == (today or date.today()):
        return value.strftime('%H:%M')
    return value.strftime('%d %b %H:%M')


class SyncReportDialog(QtWidgets.QDialog):
    """
    Shows a :class:`~.sync.SyncReport`. When it has conflicts, *Resolve Conflicts…* closes the dialog with
    ``resolve_requested`` set.
    """
    def __init__(self, parent, report, server_url, instance, finished_at):
        super().__init__(parent)
        self.report = report
        self.resolve_requested = False
        self.setObjectName('SyncReportDialog')
        self.setWindowFlags(self.windowFlags() & ~QtCore.Qt.WindowContextHelpButtonHint)
        self.setWindowTitle(translate('SongSyncPlugin.ReportDialog', 'Sync Songs'))
        layout = QtWidgets.QVBoxLayout(self)

        header = QtWidgets.QHBoxLayout()
        conflicts = report.count(Change.CONFLICT)
        self.header_icon = QtWidgets.QLabel(self)
        icon = qta.icon('mdi.alert', color=WARNING_COLOR) if conflicts else \
            qta.icon('mdi.check-circle', color=DONE_COLOR)
        self.header_icon.setPixmap(icon.pixmap(36, 36))
        header.addWidget(self.header_icon)
        texts = QtWidgets.QVBoxLayout()
        self.title_label = QtWidgets.QLabel(self)
        font = self.title_label.font()
        font.setBold(True)
        font.setPointSizeF(font.pointSizeF() * 1.15)
        self.title_label.setFont(font)
        if conflicts:
            text = translate('SongSyncPlugin.ReportDialog', 'Sync complete: 1 song needs a decision') \
                if conflicts == 1 else translate('SongSyncPlugin.ReportDialog',
                                                 'Sync complete: {count} songs need a decision').format(count=conflicts)
            self.title_label.setText(text)
        elif report.cancelled:
            self.title_label.setText(translate('SongSyncPlugin.ReportDialog',
                                               'Changes received. Nothing was sent.'))
        else:
            self.title_label.setText(translate('SongSyncPlugin.ReportDialog', 'Sync complete'))
        self.details_label = QtWidgets.QLabel(
            translate('SongSyncPlugin.ReportDialog', 'Server {server} · This computer: {instance} · {time}').format(
                server=server_url.split('://', 1)[-1], instance=instance, time=format_time(finished_at)), self)
        texts.addWidget(self.title_label)
        texts.addWidget(self.details_label)
        header.addLayout(texts, 1)
        layout.addLayout(header)

        self.tab_bar = QtWidgets.QTabBar(self)
        self.tab_bar.setObjectName('tab_bar')
        self.tab_bar.setExpanding(False)
        self.tab_bar.setDrawBase(False)
        for tab in TABS:
            kinds = TAB_KINDS[tab]
            count = len(report.entries) if kinds is None else report.count(*kinds)
            self.tab_bar.addTab(self._tab_label(tab, count))
        layout.addWidget(self.tab_bar)

        self.log_tree = QtWidgets.QTreeWidget(self)
        self.log_tree.setObjectName('log_tree')
        self.log_tree.setRootIsDecorated(False)
        self.log_tree.setUniformRowHeights(True)
        # On scaled Windows screens OpenLP enlarges the application font but not the item views' own font: use the
        # labels' font so the log is as readable as the rest of the dialog, with a header tall enough for it.
        label_font = QtWidgets.QApplication.font(self.details_label)
        self.log_tree.setFont(label_font)
        self.log_tree.header().setFont(label_font)
        self.log_tree.header().setMinimumHeight(QtGui.QFontMetrics(label_font).height() + 10)
        self.log_tree.setIconSize(QtCore.QSize(18, 18))
        self.log_tree.setHeaderLabels(['', translate('SongSyncPlugin.ReportDialog', 'Song'),
                                       translate('SongSyncPlugin.ReportDialog', 'What happened'),
                                       translate('SongSyncPlugin.ReportDialog', 'Computer'),
                                       translate('SongSyncPlugin.ReportDialog', 'Edited')])
        header_view = self.log_tree.header()
        header_view.setStretchLastSection(False)
        header_view.setSectionResizeMode(0, QtWidgets.QHeaderView.Fixed)
        header_view.setSectionResizeMode(1, QtWidgets.QHeaderView.Stretch)
        # Size the columns to their text, leaving the rest to the song titles.
        metrics = QtGui.QFontMetrics(label_font)
        padding = metrics.averageCharWidth() * 3

        def fit(*texts):
            return max(metrics.horizontalAdvance(text) for text in texts if text is not None) + padding

        widths = [30,
                  fit(*(describe(entry.kind) for entry in report.entries), self.log_tree.headerItem().text(2)),
                  fit(*(entry.computer for entry in report.entries), self.log_tree.headerItem().text(3)),
                  fit('18 Dec 19:41', self.log_tree.headerItem().text(4))]
        for column, width in zip((0, 2, 3, 4), widths):
            self.log_tree.setColumnWidth(column, width)
        self.resize(max(860, sum(widths) + fit('W' * 28) + 40), 560)
        layout.addWidget(self.log_tree, 1)

        self.button_box = QtWidgets.QDialogButtonBox(self)
        self.copy_button = self.button_box.addButton(translate('SongSyncPlugin.ReportDialog', 'Copy Log'),
                                                     QtWidgets.QDialogButtonBox.ActionRole)
        self.copy_button.clicked.connect(self.copy_log)
        self.resolve_button = None
        if conflicts:
            self.resolve_button = self.button_box.addButton(
                translate('SongSyncPlugin.ReportDialog', 'Resolve Conflicts…'), QtWidgets.QDialogButtonBox.AcceptRole)
            self.resolve_button.setDefault(True)
            self.resolve_button.clicked.connect(self.on_resolve)
        self.close_button = self.button_box.addButton(QtWidgets.QDialogButtonBox.Close)
        self.close_button.clicked.connect(self.reject)
        layout.addWidget(self.button_box)

        self.tab_bar.currentChanged.connect(self.show_tab)
        self.show_tab(0)

    @staticmethod
    def _tab_label(tab, count):
        label = {
            'all': translate('SongSyncPlugin.ReportDialog', 'All'),
            'received': translate('SongSyncPlugin.ReportDialog', 'Received'),
            'sent': translate('SongSyncPlugin.ReportDialog', 'Sent'),
            'conflicts': translate('SongSyncPlugin.ReportDialog', 'Conflicts'),
        }[tab]
        return f'{label} ({count})'

    def entries_for_tab(self, index):
        kinds = TAB_KINDS[TABS[index]]
        # Conflicts first: they are what needs attention.
        entries = sorted(self.report.entries, key=lambda entry: entry.kind != Change.CONFLICT)
        return [entry for entry in entries if kinds is None or entry.kind in kinds]

    def show_tab(self, index):
        self.log_tree.clear()
        entries = self.entries_for_tab(index)
        for entry in entries:
            item = QtWidgets.QTreeWidgetItem(['', entry.title, describe(entry.kind), entry.computer,
                                              format_time(entry.edited)])
            item.setIcon(0, entry_icon(entry.kind))
            item.setToolTip(1, entry.title)
            self.log_tree.addTopLevelItem(item)
        if not entries:
            item = QtWidgets.QTreeWidgetItem(['', translate('SongSyncPlugin.ReportDialog',
                                                            'Nothing here: everything was already in step.')])
            item.setFlags(QtCore.Qt.ItemIsEnabled)
            self.log_tree.addTopLevelItem(item)

    def log_text(self):
        """The whole log as plain text, one entry per line."""
        lines = [self.title_label.text(), self.details_label.text(), '']
        for entry in self.entries_for_tab(0):
            computer = f' ({entry.computer})' if entry.computer else ''
            lines.append(f'{describe(entry.kind)}: {entry.title}{computer} {format_time(entry.edited)}'.rstrip())
        return '\n'.join(lines)

    def copy_log(self):
        QtWidgets.QApplication.clipboard().setText(self.log_text())

    def on_resolve(self):
        self.resolve_requested = True
        self.accept()
