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
Tests for the song comparison and the SongSync dialogs.
"""
import threading
from datetime import date, datetime
from unittest.mock import MagicMock, patch

import pytest

from PyQt5 import QtCore, QtWidgets

from openlp.core.common.registry import Registry
from openlp.core.widgets.toolbar import OpenLPToolbar

from songsync.lib.conflictdialog import ConflictDialog, render_rows
from songsync.lib.progressdialog import ProgressDialog
from songsync.lib.reportdialog import SyncReportDialog, format_time
from songsync.lib.restoredialog import RestoreDialog
from songsync.lib.reviewdialog import ReviewDialog
from songsync.lib.songdiff import ADDED, CHANGED, REMOVED, SAME, compare_songs, parse_song, verse_label
from songsync.lib.sync import (Change, Choice, Conflict, Decision, LocalChange, LogEntry, Stage, SyncError,
                               SyncReport)


def song_xml(title='Amazing Grace', verses=(('v1', 'Line one<br/>Line two'),), order='', authors=('John Newton',)):
    """A minimal OpenLyrics song."""
    verse_xml = ''.join(f'<verse name="{name}"><lines>{lines}</lines></verse>' for name, lines in verses)
    order_xml = f'<verseOrder>{order}</verseOrder>' if order else ''
    author_xml = ''.join(f'<author>{author}</author>' for author in authors)
    return (f'<song xmlns="http://openlyrics.info/namespace/2009/song" version="0.8"><properties>'
            f'<titles><title>{title}</title></titles>{order_xml}<authors>{author_xml}</authors></properties>'
            f'<lyrics>{verse_xml}</lyrics></song>')


def lines(rows):
    return [(row.left, row.right, row.change) for row in rows if row.kind == 'line']


# Song comparison

def test_parse_song_reads_chords_and_line_breaks():
    """Chords become [X] and <br/> splits lines; titles, order and authors are read"""
    song = parse_song(song_xml(verses=[('v1', '<chord name="G"/>Amazing <tag name="it">grace</tag><br/>How sweet')],
                               order='v1 c1'))

    assert (song.title, song.verse_order, song.authors) == ('Amazing Grace', 'v1 c1', ['John Newton'])
    assert song.verses == [('v1', ['[G]Amazing grace', 'How sweet'])]


def test_parse_song_ignores_layout_whitespace():
    """Newlines and indentation in the XML are not lines; only <br/> is"""
    song = parse_song(song_xml(verses=[('v1', '\n        What a friend\n        we have<br/>\n   In Jesus  \n')]))

    assert song.verses == [('v1', ['What a friend we have', 'In Jesus'])]


@pytest.mark.parametrize('name, label', [('v1', 'Verse 1'), ('c', 'Chorus'), ('b2a', 'Bridge 2a'), ('x9', 'x9')])
def test_verse_label(name, label):
    assert verse_label(name) == label


def test_identical_songs_fold_everything():
    """Identical songs give one fold row and nothing else"""
    xml = song_xml(verses=[('v1', 'A<br/>B'), ('v2', 'C')])

    rows = compare_songs(xml, xml)

    assert [(row.kind, row.left) for row in rows] == [('fold', 'Verse 1 and Verse 2 are the same (3 lines)')]


def test_changed_line_is_paired():
    """A changed line shows both versions on one row; unchanged lines are kept for context"""
    rows = compare_songs(song_xml(verses=[('v1', 'Amazing grace<br/>That saved a wretch like me')]),
                         song_xml(verses=[('v1', 'Amazing grace<br/>That saved a soul like me')]))

    assert rows[0].kind == 'section' and rows[0].left == 'Verse 1'
    assert lines(rows) == [('Amazing grace', 'Amazing grace', SAME),
                           ('That saved a wretch like me', 'That saved a soul like me', CHANGED)]
    assert (rows[2].left_number, rows[2].right_number) == ('2', '2')


def test_verse_only_on_one_side():
    """A verse added on the other computer appears after its predecessor, with empty left cells"""
    rows = compare_songs(song_xml(verses=[('v1', 'A'), ('v3', 'C')]),
                         song_xml(verses=[('v1', 'A'), ('v2', 'B'), ('v3', 'C')]))

    assert [(row.kind, row.left) for row in rows] == [
        ('fold', 'Verse 1 is the same (1 line)'), ('section', 'Verse 2 (only on the other computer)'),
        ('line', ''), ('fold', 'Verse 3 is the same (1 line)')]
    assert lines(rows) == [('', 'B', ADDED)]


def test_removed_lines():
    """Lines only on this computer are marked removed"""
    rows = compare_songs(song_xml(verses=[('v1', 'A<br/>B<br/>C')]), song_xml(verses=[('v1', 'A')]))

    assert lines(rows) == [('A', 'A', SAME), ('B', '', REMOVED), ('C', '', REMOVED)]


def test_title_order_and_authors_compared():
    """Title, verse order and authors get a section only when they differ"""
    rows = compare_songs(song_xml(title='Old', order='v1', authors=['A']),
                         song_xml(title='New', order='v1 v1', authors=['A', 'B']))

    sections = [row.left for row in rows if row.kind == 'section']
    assert sections == ['Title', 'Verse order', 'Authors']
    assert lines(rows) == [('Old', 'New', CHANGED), ('v1', 'v1 v1', CHANGED), ('A', 'A, B', CHANGED)]


def test_render_rows_escapes_song_text():
    """Song text is escaped, including braces and markup"""
    rows = compare_songs(song_xml(verses=[('v1', '{x} &lt;b&gt;')]), song_xml(verses=[('v1', '{y}')]))

    page = render_rows(rows, dark=False)

    assert '{x} &lt;b&gt;' in page and '{y}' in page
    assert '<b>' not in page
    assert '#ffebe9' in page and '#dafbe1' in page


def test_render_rows_dark_colors():
    rows = compare_songs(song_xml(verses=[('v1', 'a')]), song_xml(verses=[('v1', 'b')]))

    assert '#4a1f1f' in render_rows(rows, dark=True)


# Report dialog

def make_report():
    edited = datetime(2026, 12, 19, 19, 22)
    return SyncReport(entries=[
        LogEntry(Change.RECEIVED_NEW, 'Be Thou My Vision', 'Office', edited),
        LogEntry(Change.SENT_UPDATE, 'Holy, Holy, Holy', 'Church', edited),
        LogEntry(Change.CONFLICT, 'Amazing Grace', 'Home', edited),
        LogEntry(Change.RECEIVED_UPDATE, 'It Is Well', 'Home', edited),
    ], conflicts=[MagicMock()])


def tree_titles(dialog):
    tree = dialog.log_tree
    return [tree.topLevelItem(index).text(1) for index in range(tree.topLevelItemCount())]


def test_format_time():
    assert format_time(datetime(2026, 12, 19, 19, 41), today=date(2026, 12, 19)) == '19:41'
    assert format_time(datetime(2026, 12, 18, 9, 5), today=date(2026, 12, 19)) == '18 Dec 09:05'
    assert format_time(None) == ''


def test_report_tabs_filter_the_log(settings):
    """Each tab shows its entries with its count; conflicts come first"""
    dialog = SyncReportDialog(None, make_report(), 'http://192.168.1.7:8080', 'Church', datetime.now())

    tabs = [dialog.tab_bar.tabText(index) for index in range(4)]
    assert tabs == ['All (4)', 'Received (2)', 'Sent (1)', 'Conflicts (1)']
    assert tree_titles(dialog)[0] == 'Amazing Grace'
    dialog.tab_bar.setCurrentIndex(1)
    assert tree_titles(dialog) == ['Be Thou My Vision', 'It Is Well']
    dialog.tab_bar.setCurrentIndex(2)
    assert tree_titles(dialog) == ['Holy, Holy, Holy']
    assert dialog.log_tree.topLevelItem(0).text(3) == 'Church'
    assert dialog.title_label.text() == 'Sync complete: 1 song needs a decision'
    assert '192.168.1.7:8080' in dialog.details_label.text()


def test_report_resolve_button(settings):
    """Resolve Conflicts closes the report asking for the conflict window"""
    dialog = SyncReportDialog(None, make_report(), 'http://s', 'Church', datetime.now())

    dialog.resolve_button.click()

    assert dialog.resolve_requested is True


def test_report_without_changes(settings):
    """An empty sync says all is well, has no resolve button, and shows a placeholder row"""
    dialog = SyncReportDialog(None, SyncReport(), 'http://s', 'Church', datetime.now())

    assert dialog.title_label.text() == 'Sync complete'
    assert dialog.resolve_button is None
    assert tree_titles(dialog) == ['Nothing here: everything was already in step.']


def test_report_copy_log(settings):
    """Copy Log puts every entry on the clipboard"""
    dialog = SyncReportDialog(None, make_report(), 'http://s', 'Church', datetime.now())

    dialog.copy_log()

    text = dialog.log_text()
    assert 'Received new song: Be Thou My Vision (Office)' in text
    assert 'Conflict: changed on both: Amazing Grace (Home)' in text


# Conflict dialog

def make_conflict(title, computer='Home'):
    return Conflict(uuid=title, title=title, local_xml=song_xml(title=title),
                    local_modified=datetime(2026, 12, 19, 19, 23),
                    remote={'title': title + '!', 'openlyrics': song_xml(title=title + '!'), 'revision': 5,
                            'pushed_by': computer, 'last_modified': '2026-12-19T19:22:00'})


def test_conflict_dialog_shows_both_versions(settings):
    """The dialog names both computers and shows the difference"""
    dialog = ConflictDialog(None, [make_conflict('Amazing Grace')], MagicMock(), 'Church')

    assert dialog.title_label.text() == 'Conflict 1 of 1: Amazing Grace'
    assert 'Church' in dialog.left_label.text() and 'Home' in dialog.right_label.text()
    assert dialog.theirs_radio.text() == 'Home\u2019s version'
    assert 'Amazing Grace!' in dialog.diff_browser.toPlainText()
    assert '"Amazing Grace (Church)"' in dialog.both_radio.toolTip()


def test_conflict_dialog_needs_a_choice(settings):
    """Apply stays disabled until a version is chosen"""
    dialog = ConflictDialog(None, [make_conflict('A')], MagicMock(), 'Church')

    assert not dialog.apply_button.isEnabled()
    dialog.both_radio.setChecked(True)
    assert dialog.apply_button.isEnabled()


def test_conflict_dialog_applies_and_moves_on(settings):
    """Apply resolves the shown conflict, then shows the next with no choice made; the last one closes"""
    resolve = MagicMock()
    first, second = make_conflict('A'), make_conflict('B', computer='Office')
    dialog = ConflictDialog(None, [first, second], resolve, 'Church')

    dialog.theirs_radio.setChecked(True)
    dialog.apply_button.click()
    assert dialog.title_label.text() == 'Conflict 1 of 1: B'
    assert dialog.choice() is None
    dialog.mine_radio.setChecked(True)
    dialog.apply_button.click()

    assert [call.args for call in resolve.call_args_list] == [(first, Choice.KEEP_THEIRS), (second, Choice.KEEP_MINE)]
    assert dialog.resolved == [first, second]
    assert dialog.result() == ConflictDialog.Accepted


def test_conflict_dialog_navigation(settings):
    """Previous and Next step through the conflicts"""
    dialog = ConflictDialog(None, [make_conflict('A'), make_conflict('B')], MagicMock(), 'Church')

    assert not dialog.previous_button.isEnabled() and dialog.next_button.isEnabled()
    dialog.next_button.click()
    assert dialog.title_label.text() == 'Conflict 2 of 2: B'
    assert dialog.previous_button.isEnabled() and not dialog.next_button.isEnabled()


def test_conflict_dialog_reports_errors(settings):
    """A failed resolve is shown and the conflict stays"""
    conflict = make_conflict('A')
    dialog = ConflictDialog(None, [conflict], MagicMock(side_effect=SyncError('changed again')), 'Church')
    dialog.mine_radio.setChecked(True)

    with patch('songsync.lib.conflictdialog.critical_error_message_box') as mocked_box:
        dialog.apply_button.click()

    assert mocked_box.call_args.args[1] == 'changed again'
    assert dialog.conflicts == [conflict] and dialog.resolved == []


# Tools > Sync Songs

@patch('songsync.songsyncplugin.DBManager')
def test_sync_songs_menu_opens_conflicts_when_asked(MockedDBManager, settings, state):
    """After the report, the conflict window opens only when the user asks for it, and refreshes the songs"""
    from songsync.songsyncplugin import SongSyncPlugin
    plugin = SongSyncPlugin()
    plugin.engine = MagicMock()
    report = make_report()
    with patch.object(plugin, 'sync_songs', return_value=report), \
            patch('songsync.songsyncplugin.SyncReportDialog') as MockedReport, \
            patch('songsync.songsyncplugin.ConflictDialog') as MockedConflicts, \
            patch('songsync.songsyncplugin.Registry') as MockedRegistry:
        MockedReport.return_value.resolve_requested = True
        MockedConflicts.return_value.resolved = [report.conflicts[0]]
        plugin.on_sync_songs()
        MockedReport.return_value.resolve_requested = False
        plugin.on_sync_songs()

    assert MockedReport.call_count == 2
    MockedConflicts.assert_called_once()
    assert MockedConflicts.call_args.args[1:3] == (report.conflicts, plugin.engine.resolve)
    MockedRegistry.return_value.execute.assert_called_once_with('songs_load_list')


@patch('songsync.songsyncplugin.DBManager')
def test_sync_songs_menu_reports_errors(MockedDBManager, settings, state):
    """A failed sync shows an error and no report"""
    from songsync.songsyncplugin import SongSyncPlugin
    plugin = SongSyncPlugin()
    with patch.object(plugin, 'sync_songs', side_effect=SyncError('offline')), \
            patch('songsync.songsyncplugin.critical_error_message_box') as mocked_box, \
            patch('songsync.songsyncplugin.SyncReportDialog') as MockedReport:
        plugin.on_sync_songs()

    assert mocked_box.call_args.args[1] == 'offline'
    MockedReport.assert_not_called()


# The Songs toolbar button

def make_songs_media_item():
    """A stand-in for the Songs media item: its toolbar with the Song Maintenance and Preview buttons."""
    parent = QtWidgets.QWidget()
    toolbar = OpenLPToolbar(parent)
    # parent is kept, as Qt deletes the toolbar with it
    return MagicMock(parent=parent, toolbar=toolbar,
                     maintenance_action=toolbar.add_toolbar_action('maintenance_action'),
                     preview_action=toolbar.add_toolbar_action('songsPreviewAction'))


@patch('songsync.songsyncplugin.DBManager')
def test_songs_toolbar_button(MockedDBManager, settings, state):
    """The button sits right after Song Maintenance, runs a sync, and shows only while the plugin is active"""
    from songsync.songsyncplugin import SongSyncPlugin
    Registry().register('main_window', QtWidgets.QMainWindow())
    media_item = make_songs_media_item()
    Registry().register('songs', media_item)
    menu = QtWidgets.QMenu()
    with patch.object(SongSyncPlugin, 'on_sync_songs') as on_sync:
        plugin = SongSyncPlugin()
        plugin.add_tools_menu_item(menu)
        button = media_item.toolbar.widgetForAction(plugin.sync_songs_action)

        # OpenLPToolbar replaces QWidget.actions() with a dict
        assert QtWidgets.QWidget.actions(media_item.toolbar) == [
            media_item.maintenance_action, plugin.sync_songs_action, media_item.preview_action]
        assert not button.icon().isNull()
        assert not plugin.sync_songs_action.isVisible()
        plugin.initialise()
        assert plugin.sync_songs_action.isVisible()
        button.click()
        on_sync.assert_called_once()
        plugin.finalise()
        assert not plugin.sync_songs_action.isVisible()


@pytest.mark.parametrize('dark, options', [(True, {'color': 'white'}), (False, {})])
@patch('songsync.songsyncplugin.DBManager')
def test_icon_matches_theme(MockedDBManager, settings, state, dark, options):
    """In a dark theme the icon is white, like OpenLP's own; otherwise it has the default colour"""
    from songsync.songsyncplugin import SongSyncPlugin
    with patch('songsync.songsyncplugin.is_ui_theme_dark', return_value=dark), \
            patch('songsync.songsyncplugin.qta.icon') as mocked_icon:
        SongSyncPlugin()

    mocked_icon.assert_called_once_with('mdi.sync', **options)


@patch('songsync.songsyncplugin.DBManager')
def test_no_songs_toolbar(MockedDBManager, settings, state):
    """With the Songs plugin disabled there is no toolbar, and the Tools menu still gets its items"""
    from songsync.songsyncplugin import SongSyncPlugin
    menu = QtWidgets.QMenu()
    plugin = SongSyncPlugin()
    plugin.add_tools_menu_item(menu)

    assert menu.actions() == [plugin.sync_songs_action, plugin.restore_songs_action]


# Checks when OpenLP starts and closes

def make_plugin(settings, pending, event_loop=True):
    """A plugin whose pending_changes() returns ``pending``, with OpenLP's event loop running or not."""
    from songsync.songsyncplugin import SongSyncPlugin
    with patch('songsync.songsyncplugin.DBManager'):
        plugin = SongSyncPlugin()
    plugin.pending_changes = MagicMock(return_value=pending)
    Registry().get('application').is_event_loop_active = event_loop
    return plugin


def test_startup_offers_sync_of_server_changes(settings, state):
    """When the server has changes, OpenLP asks at startup; Yes runs the usual sync"""
    from songsync.songsyncplugin import PendingChanges
    plugin = make_plugin(settings, PendingChanges(incoming=3))
    with patch.object(QtWidgets.QMessageBox, 'question', return_value=QtWidgets.QMessageBox.Yes) as question, \
            patch.object(plugin, 'on_sync_songs') as on_sync:
        plugin.check_on_start()

    plugin.pending_changes.assert_called_once_with(local=False)
    assert '3 songs changed on other computers' in question.call_args.args[2]
    on_sync.assert_called_once()


def test_startup_sync_declined(settings, state):
    """No leaves the library alone"""
    from songsync.songsyncplugin import PendingChanges
    plugin = make_plugin(settings, PendingChanges(server_changed=True))
    with patch.object(QtWidgets.QMessageBox, 'question', return_value=QtWidgets.QMessageBox.No) as question, \
            patch.object(plugin, 'on_sync_songs') as on_sync:
        plugin.check_on_start()

    assert 'not synced its songs yet' in question.call_args.args[2]
    on_sync.assert_not_called()


@pytest.mark.parametrize('cursor_server, expected', [('', 'This computer has not synced its songs yet.'),
                                                     ('https://old.example.org',
                                                      'The sync server was changed or reset since the last sync.')])
def test_close_names_why_a_full_sync_is_needed(settings, state, cursor_server, expected):
    """A computer that never synced is told so, rather than that its server changed"""
    from songsync.songsyncplugin import PendingChanges
    settings.setValue('songsync/cursor server', cursor_server)
    plugin = make_plugin(settings, PendingChanges(server_changed=True))
    with patch('songsync.songsyncplugin.ask_before_closing', return_value='skip') as ask:
        plugin.check_on_close()

    assert ask.call_args.args[1] == expected


@pytest.mark.parametrize('enabled, pending', [(True, None), (False, 'incoming')])
def test_startup_stays_quiet(settings, state, enabled, pending):
    """Nothing is asked when nothing changed (or the server is out of reach), or when the check is off"""
    from songsync.songsyncplugin import PendingChanges
    settings.setValue('songsync/check on start', enabled)
    plugin = make_plugin(settings, PendingChanges(incoming=1) if pending else PendingChanges())
    with patch.object(QtWidgets.QMessageBox, 'question') as question:
        plugin.check_on_start()

    question.assert_not_called()


def test_app_startup_checks_once_the_event_loop_runs(settings, state):
    """app_startup() leaves the check to the event loop, so it does not hold up OpenLP's start"""
    from songsync.songsyncplugin import PendingChanges
    plugin = make_plugin(settings, PendingChanges())
    with patch('songsync.songsyncplugin.QtCore.QTimer.singleShot') as single_shot:
        plugin.app_startup()

    single_shot.assert_called_once_with(0, plugin.check_on_start)


@pytest.mark.parametrize('answer, keep_open, synced', [('sync', False, True), ('skip', False, False),
                                                       ('cancel', True, False)])
def test_close_offers_sync(settings, state, answer, keep_open, synced):
    """With changes pending, closing asks: Sync syncs and closes, Don't Sync closes, Cancel keeps OpenLP open"""
    from songsync.songsyncplugin import PendingChanges
    plugin = make_plugin(settings, PendingChanges(incoming=1, outgoing=2))
    with patch('songsync.songsyncplugin.ask_before_closing', return_value=answer) as ask, \
            patch.object(plugin, 'sync_songs', return_value=SyncReport()) as sync_songs, \
            patch.object(plugin, 'show_report') as show_report:
        assert plugin.check_on_close() is not keep_open

    assert ask.call_args.args[1] == '2 songs changed on this computer. 1 song changed on other computers.'
    assert sync_songs.called is synced
    show_report.assert_not_called()


def test_close_sync_shows_conflicts(settings, state):
    """A sync on closing that leaves conflicts shows the log, so they can be resolved before OpenLP closes"""
    from songsync.songsyncplugin import PendingChanges
    plugin = make_plugin(settings, PendingChanges(outgoing=1))
    report = make_report()
    with patch('songsync.songsyncplugin.ask_before_closing', return_value='sync'), \
            patch.object(plugin, 'sync_songs', return_value=report), \
            patch.object(plugin, 'show_report') as show_report:
        assert plugin.check_on_close() is True

    show_report.assert_called_once_with(report)


def test_close_sync_failure_still_closes(settings, state):
    """A failed sync on closing is reported, and OpenLP closes: the changes stay for the next sync"""
    from songsync.songsyncplugin import PendingChanges
    plugin = make_plugin(settings, PendingChanges(outgoing=1))
    with patch('songsync.songsyncplugin.ask_before_closing', return_value='sync'), \
            patch.object(plugin, 'sync_songs', side_effect=SyncError('offline')), \
            patch('songsync.songsyncplugin.critical_error_message_box') as mocked_box:
        assert plugin.check_on_close() is True

    assert mocked_box.call_args.args[1].startswith('offline')


@pytest.mark.parametrize('enabled, pending, event_loop', [(True, None, True), (False, 'outgoing', True),
                                                          (True, 'outgoing', False)])
def test_close_stays_quiet(settings, state, enabled, pending, event_loop):
    """Closing asks nothing with nothing to sync, with the check off, or before OpenLP finished starting"""
    from songsync.songsyncplugin import PendingChanges
    settings.setValue('songsync/check on close', enabled)
    plugin = make_plugin(settings, PendingChanges(outgoing=1) if pending else PendingChanges(), event_loop)
    with patch('songsync.songsyncplugin.ask_before_closing') as ask:
        assert plugin.check_on_close() is True

    ask.assert_not_called()


@pytest.mark.parametrize('button, expected', [(0, 'sync'), (1, 'skip'), (2, 'cancel')])
def test_ask_before_closing(settings, button, expected):
    """The question has Sync, Don't Sync and Cancel buttons, Sync first"""
    from songsync.songsyncplugin import ask_before_closing

    def click(box):
        assert [b.text() for b in box.buttons() if box.buttonRole(b) != QtWidgets.QMessageBox.RejectRole] == \
            ['&Sync', "&Don't Sync"]
        assert box.defaultButton().text() == '&Sync'
        if button == 2:
            chosen = box.button(QtWidgets.QMessageBox.Cancel)
        else:
            (chosen,) = [b for b in box.buttons() if b.text() == ('&Sync', "&Don't Sync")[button]]
        chosen.click()
        return 0

    with patch.object(QtWidgets.QMessageBox, 'exec', new=click):
        assert ask_before_closing(None, 'Something changed.') == expected


def test_close_watcher_cancels_close(settings):
    """The close watcher ignores the close event when its callback says no, and lets it through otherwise"""
    from songsync.songsyncplugin import CloseWatcher
    window = QtWidgets.QWidget()
    answer = MagicMock(return_value=False)
    watcher = CloseWatcher(answer)
    window.installEventFilter(watcher)
    window.show()

    assert window.close() is False
    assert window.isVisible()
    answer.return_value = True
    assert window.close() is True
    assert answer.call_count == 2


@patch('songsync.songsyncplugin.DBManager')
def test_close_watcher_follows_activation(MockedDBManager, settings, state):
    """The close watcher is on the main window while the plugin is active, and taken off when it is not"""
    from songsync.songsyncplugin import SongSyncPlugin
    main_window = MagicMock()
    Registry().register('main_window', main_window)
    plugin = SongSyncPlugin()
    plugin.sync_songs_action = MagicMock()
    plugin.restore_songs_action = MagicMock()

    plugin.initialise()
    watcher = plugin.close_watcher
    main_window.installEventFilter.assert_called_once_with(watcher)
    plugin.finalise()

    main_window.removeEventFilter.assert_called_once_with(watcher)
    assert plugin.close_watcher is None


# Deletions

def test_report_describes_deletions(settings):
    """Deletions and restores have their own wording and land in the Received and Sent tabs"""
    report = SyncReport(entries=[LogEntry(Change.RECEIVED_DELETE, 'Old Hymn', 'Home'),
                                 LogEntry(Change.SENT_DELETE, 'Gone', 'Church'),
                                 LogEntry(Change.RECEIVED_RESTORE, 'Back', 'Office')])
    dialog = SyncReportDialog(None, report, 'http://s', 'Church', datetime.now())

    dialog.tab_bar.setCurrentIndex(1)
    whats = [dialog.log_tree.topLevelItem(index).text(2) for index in range(dialog.log_tree.topLevelItemCount())]
    assert whats == ['Deleted there, removed here', 'Restored there, back here']
    dialog.tab_bar.setCurrentIndex(2)
    assert dialog.log_tree.topLevelItem(0).text(2) == 'Deleted here, sent'


def test_conflict_dialog_deleted_there(settings):
    """A song deleted on the other computer offers keeping it or deleting it, not both"""
    conflict = make_conflict('A')
    conflict.remote['deleted'] = True
    dialog = ConflictDialog(None, [conflict], MagicMock(), 'Church')

    assert 'deleted on Home' in dialog.info_label.text()
    assert 'deleted' in dialog.right_label.text()
    assert (dialog.mine_radio.text(), dialog.theirs_radio.text()) == ('Keep it (Church\u2019s version)',
                                                                      'Delete it here too')
    assert dialog.both_radio.isHidden()
    assert 'Line one' in dialog.diff_browser.toPlainText()


def test_conflict_dialog_deleted_here(settings):
    """A song deleted here offers keeping it deleted or bringing back the other version"""
    conflict = make_conflict('A')
    conflict.local_deleted, conflict.local_xml = True, None
    dialog = ConflictDialog(None, [conflict], MagicMock(), 'Church')

    assert 'deleted on this computer but changed on Home' in dialog.info_label.text()
    assert (dialog.mine_radio.text(), dialog.theirs_radio.text()) == ('Keep it deleted',
                                                                      'Bring back Home\u2019s version')
    assert dialog.both_radio.isHidden()
    assert 'A!' in dialog.diff_browser.toPlainText()


def test_compare_with_deleted_side():
    """With one side deleted, the other is shown whole without 'only on' labels"""
    rows = compare_songs(None, song_xml(verses=[('v1', 'A<br/>B')]))

    assert [row.left for row in rows if row.kind == 'section'] == ['Title', 'Verse 1', 'Authors']
    assert lines(rows)[1:3] == [('', 'A', ADDED), ('', 'B', ADDED)]


# Restore dialog

def deleted_song(title, who='Home'):
    return {'uuid': title, 'title': title, 'pushed_by': who, 'received_at': '2026-12-19T19:30:00+00:00',
            'revision': 3, 'deleted': True}


def test_restore_dialog_lists_and_restores(settings):
    """Selected songs are restored and leave the list; Restore needs a selection"""
    restore = MagicMock()
    songs = [deleted_song('Old Hymn'), deleted_song('Gone', 'Office')]
    dialog = RestoreDialog(None, songs, restore)

    assert dialog.song_tree.topLevelItemCount() == 2
    assert dialog.song_tree.topLevelItem(1).text(1) == 'Office'
    assert not dialog.restore_button.isEnabled()
    dialog.song_tree.topLevelItem(0).setSelected(True)
    dialog.restore_button.click()

    restore.assert_called_once_with(songs[0])
    assert [song['title'] for song in dialog.restored] == ['Old Hymn']
    assert dialog.song_tree.topLevelItem(0).text(0) == 'Gone'


def test_restore_dialog_reports_errors(settings):
    """A song that cannot be restored stays in the list and the error is shown"""
    dialog = RestoreDialog(None, [deleted_song('Old Hymn')], MagicMock(side_effect=SyncError('changed meanwhile')))
    dialog.song_tree.topLevelItem(0).setSelected(True)

    with patch('songsync.lib.restoredialog.critical_error_message_box') as mocked_box:
        dialog.restore_button.click()

    assert mocked_box.call_args.args[1] == 'changed meanwhile'
    assert dialog.restored == [] and len(dialog.songs) == 1


def test_restore_dialog_empty(settings):
    dialog = RestoreDialog(None, [], MagicMock())

    assert dialog.song_tree.topLevelItem(0).text(0) == 'No deleted songs.'
    assert not dialog.restore_button.isEnabled()


@patch('songsync.songsyncplugin.DBManager')
def test_restore_menu(MockedDBManager, settings, state):
    """Tools > Restore Deleted Songs lists the server's deleted songs and refreshes the library after restoring"""
    from songsync.songsyncplugin import SongSyncPlugin
    plugin = SongSyncPlugin()
    with patch('songsync.songsyncplugin.SyncClient'), \
            patch('songsync.songsyncplugin.SyncEngine') as MockedEngine, \
            patch('songsync.songsyncplugin.RestoreDialog') as MockedDialog, \
            patch('songsync.songsyncplugin.Registry') as MockedRegistry:
        MockedEngine.return_value.deleted_songs.return_value = [deleted_song('Old Hymn')]
        MockedDialog.return_value.restored = [deleted_song('Old Hymn')]
        plugin.on_restore_songs()

    assert MockedDialog.call_args.args[1:] == ([deleted_song('Old Hymn')], MockedEngine.return_value.restore)
    MockedRegistry.return_value.execute.assert_called_once_with('songs_load_list')


@patch('songsync.songsyncplugin.DBManager')
def test_restore_menu_without_server_support(MockedDBManager, settings, state):
    from songsync.songsyncplugin import SongSyncPlugin
    plugin = SongSyncPlugin()
    with patch('songsync.songsyncplugin.SyncClient'), \
            patch('songsync.songsyncplugin.SyncEngine') as MockedEngine, \
            patch('songsync.songsyncplugin.Registry'), \
            patch('songsync.songsyncplugin.RestoreDialog') as MockedDialog, \
            patch('songsync.songsyncplugin.critical_error_message_box') as mocked_box:
        MockedEngine.return_value.deleted_songs.side_effect = SyncError('does not keep deleted songs')
        plugin.on_restore_songs()

    assert 'does not keep' in mocked_box.call_args.args[1]
    MockedDialog.assert_not_called()


# The progress window

def test_progress_dialog_shows_stages(settings):
    """The bar is busy while the total is unknown, and fills up once it is known"""
    with ProgressDialog(None) as dialog:
        assert dialog.isVisible()
        assert dialog.progress_bar.maximum() == 0
        dialog.show_progress(Stage.RECEIVING, 3)
        assert '3' in dialog.status_label.text()
        assert dialog.progress_bar.maximum() == 0
        dialog.show_progress(Stage.SENDING, 0, 950)
        assert dialog.progress_bar.maximum() == 0
        dialog.show_progress(Stage.SENDING, 200, 950)
        assert '200 of 950' in dialog.status_label.text()
        assert (dialog.progress_bar.value(), dialog.progress_bar.maximum()) == (200, 950)
        dialog.reject()
        dialog.close()
        assert dialog.isVisible()
    assert not dialog.isVisible()


def test_progress_dialog_waits_without_blocking(settings):
    """Events are handled while a call runs on another thread, and its result or error comes back"""
    handled = threading.Event()
    QtCore.QTimer.singleShot(0, handled.set)

    # Times out (False) when the UI thread is blocked.
    assert ProgressDialog.wait_for(lambda: handled.wait(5)) is True
    with pytest.raises(ZeroDivisionError):
        ProgressDialog.wait_for(lambda: 1 / 0)


@pytest.mark.parametrize('error', [None, SyncError('offline')])
@patch('songsync.songsyncplugin.SyncClient')
@patch('songsync.songsyncplugin.SyncEngine')
@patch('songsync.songsyncplugin.DBManager')
def test_sync_shows_progress(MockedDBManager, MockedEngine, MockedClient, settings, state, error):
    """The window is up during a sync only, and requests no longer go through it afterwards"""
    from songsync.songsyncplugin import SongSyncPlugin
    Registry().register('songs_manager', MagicMock())
    client = MockedClient.return_value
    client.server_info.return_value = ('id', 1)
    run_call = client.run_call
    dialogs = []

    def run(_cursor, progress, _review):
        dialogs.append(progress.__self__)
        assert dialogs[0].isVisible()
        assert client.run_call is dialogs[0].wait_for
        if error:
            raise error
        return SyncReport()

    MockedEngine.return_value.run.side_effect = run
    plugin = SongSyncPlugin()
    if error:
        with pytest.raises(SyncError):
            plugin.sync_songs()
    else:
        plugin.sync_songs()

    assert not dialogs[0].isVisible()
    assert client.run_call is run_call


# Reviewing local changes

def make_changes():
    """An edited, a new and a deleted song."""
    remote = {'openlyrics': song_xml(), 'revision': 3, 'pushed_by': 'Church', 'title': 'Amazing Grace'}
    return [LocalChange('edited', 'Amazing Grace', Change.SENT_UPDATE,
                        song_xml(verses=[('v1', 'Line one<br/>Line 2')]), datetime(2026, 12, 18, 19, 41), remote),
            LocalChange('new', 'Test song', Change.SENT_NEW, song_xml(title='Test song')),
            LocalChange('deleted', 'Old song', Change.SENT_DELETE, remote=dict(remote))]


def choose(dialog, uuid, decision):
    dialog.row_buttons[uuid].buttons[decision].click()


def chosen(buttons):
    """The highlighted decisions of a row of buttons."""
    return [decision for decision, button in buttons.buttons.items() if button.isChecked()]


def test_compare_songs_details():
    """Copyright, CCLI number and the other details are compared too"""
    old = song_xml()
    new = old.replace('<authors>', '<copyright>2022 Music</copyright><ccliNo>123</ccliNo><authors>')

    rows = compare_songs(old, new)

    assert [row.left for row in rows if row.kind == 'section'] == ['Copyright', 'CCLI number']
    assert lines(rows) == [('', '2022 Music', ADDED), ('', '123', ADDED)]


def test_review_sends_everything_by_default(settings):
    """The first song is compared, and everything is sent unless changed"""
    dialog = ReviewDialog(None, make_changes())

    assert 'Line two' in dialog.diff_browser.toPlainText() and 'Line 2' in dialog.diff_browser.toPlainText()
    assert 'Church' in dialog.left_label.text()
    assert all(chosen(buttons) == [Decision.SEND] for buttons in dialog.row_buttons.values())
    assert chosen(dialog.all_buttons) == [Decision.SEND]
    assert dialog.sync_button.text() == 'Send 3 Songs'
    with patch.object(dialog, 'confirm_discard') as confirm:
        dialog.sync_button.click()
    confirm.assert_not_called()
    assert dialog.result() == QtWidgets.QDialog.Accepted
    assert set(dialog.decisions.values()) == {Decision.SEND}


def test_review_explains_the_icons(settings):
    """A legend names every choice, in the order of the buttons"""
    dialog = ReviewDialog(None, make_changes())

    assert [label.text().split()[0] for label in dialog.legend_labels] == ['Send', 'Don\u2019t', 'Discard']
    assert list(dialog.all_buttons.buttons) == [Decision.SEND, Decision.HOLD, Decision.DISCARD]


def test_review_decides_for_one_song(settings):
    """A row's button changes that song only, highlights the choice, and shows the song's changes"""
    dialog = ReviewDialog(None, make_changes())

    choose(dialog, 'new', Decision.HOLD)

    assert dialog.decisions == {'edited': Decision.SEND, 'new': Decision.HOLD, 'deleted': Decision.SEND}
    assert chosen(dialog.row_buttons['new']) == [Decision.HOLD]
    assert chosen(dialog.row_buttons['edited']) == [Decision.SEND]
    assert chosen(dialog.all_buttons) == []
    assert dialog.song_tree.currentItem() is dialog.items['new']
    assert dialog.sync_button.text() == 'Send 2 Songs'


def test_review_choice_stays_when_clicked_again(settings):
    """Clicking the chosen button again does not leave the song without a choice"""
    dialog = ReviewDialog(None, make_changes())

    choose(dialog, 'edited', Decision.SEND)

    assert chosen(dialog.row_buttons['edited']) == [Decision.SEND]


def test_review_decides_for_all_songs(settings):
    """The buttons on top choose for every song, except to discard one that cannot be"""
    changes = make_changes()
    changes[0].remote = None
    dialog = ReviewDialog(None, changes)

    dialog.all_buttons.buttons[Decision.HOLD].click()
    assert set(dialog.decisions.values()) == {Decision.HOLD}
    assert dialog.sync_button.text() == 'Finish Without Sending'

    dialog.all_buttons.buttons[Decision.DISCARD].click()
    assert dialog.decisions == {'edited': Decision.HOLD, 'new': Decision.DISCARD, 'deleted': Decision.DISCARD}
    assert chosen(dialog.all_buttons) == []


@pytest.mark.parametrize('uuid, expected', [('edited', 'go back'), ('new', 'delete'), ('deleted', 'bring')])
def test_review_says_what_discarding_does(settings, uuid, expected):
    """The icons have tooltips, and names for screen readers"""
    button = ReviewDialog(None, make_changes()).row_buttons[uuid].buttons[Decision.DISCARD]

    assert expected in button.toolTip() and expected in button.accessibleName()


@pytest.mark.parametrize('button, accepted', [(QtWidgets.QMessageBox.Discard, True),
                                              (QtWidgets.QMessageBox.Cancel, False)])
def test_review_confirms_discarding(settings, button, accepted):
    """Discarding asks first, naming the songs; declining goes back to the review"""
    dialog = ReviewDialog(None, make_changes())
    choose(dialog, 'new', Decision.DISCARD)
    with patch('songsync.lib.reviewdialog.QtWidgets.QMessageBox.warning', return_value=button) as warning:
        dialog.sync_button.click()

    assert 'Test song' in warning.call_args.args[2] and 'deleted: 1' in warning.call_args.args[2]
    assert (dialog.result() == QtWidgets.QDialog.Accepted) is accepted


def test_review_without_server_version(settings):
    """A song the server lost cannot be compared or discarded"""
    change = make_changes()[0]
    change.remote = None
    dialog = ReviewDialog(None, [change])

    assert not dialog.row_buttons['edited'].buttons[Decision.DISCARD].isEnabled()
    assert 'no longer has this song' in dialog.diff_browser.toPlainText()


def test_review_song_saved_without_changes(settings):
    """A song saved again without changing it says so"""
    change = make_changes()[0]
    change.local_xml = change.remote['openlyrics']
    dialog = ReviewDialog(None, [change])

    assert 'are the same' in dialog.diff_browser.toPlainText()


@pytest.mark.parametrize('result, expected', [(QtWidgets.QDialog.Accepted, {'u': Decision.SEND}),
                                              (QtWidgets.QDialog.Rejected, None)])
@patch('songsync.songsyncplugin.ReviewDialog')
@patch('songsync.songsyncplugin.SyncClient')
@patch('songsync.songsyncplugin.SyncEngine')
@patch('songsync.songsyncplugin.DBManager')
def test_sync_reviews_changes(MockedDBManager, MockedEngine, MockedClient, MockedReview, settings, state, result,
                              expected):
    """A sync with a known server asks for a review, with the progress window out of the way meanwhile"""
    from songsync.songsyncplugin import SongSyncPlugin
    Registry().register('songs_manager', MagicMock())
    settings.setValue('songsync/server url', 'https://songs.example.org')
    settings.setValue('songsync/cursor server', 'https://songs.example.org')
    MockedClient.return_value.server_info.return_value = ('id', 1)
    MockedReview.return_value.decisions = {'u': Decision.SEND}

    def run(_cursor, progress, review):
        window = progress.__self__

        def show():
            assert not window.isVisible()
            return result

        MockedReview.return_value.exec.side_effect = show
        assert review(['change']) == expected
        assert window.isVisible()
        return SyncReport()

    MockedEngine.return_value.run.side_effect = run
    SongSyncPlugin().sync_songs()

    assert MockedReview.call_args.args[1] == ['change']


@pytest.mark.parametrize('entries, shown', [([], False), ([LogEntry(Change.RECEIVED_NEW, 'Song')], True)])
def test_close_review_cancelled_keeps_openlp_open(settings, state, entries, shown):
    """Cancelling the review on closing keeps OpenLP open, and shows what was received meanwhile"""
    from songsync.songsyncplugin import PendingChanges
    plugin = make_plugin(settings, PendingChanges(outgoing=1))
    with patch('songsync.songsyncplugin.ask_before_closing', return_value='sync'), \
            patch.object(plugin, 'sync_songs', return_value=SyncReport(entries=entries, cancelled=True)), \
            patch.object(plugin, 'show_report') as show_report:
        assert plugin.check_on_close() is False

    assert show_report.called is shown
