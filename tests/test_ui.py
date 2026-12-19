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
from datetime import date, datetime
from unittest.mock import MagicMock, patch

import pytest

from songsync.lib.conflictdialog import ConflictDialog, render_rows
from songsync.lib.reportdialog import SyncReportDialog, format_time
from songsync.lib.restoredialog import RestoreDialog
from songsync.lib.songdiff import ADDED, CHANGED, REMOVED, SAME, compare_songs, parse_song, verse_label
from songsync.lib.sync import Change, Choice, Conflict, LogEntry, SyncError, SyncReport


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
