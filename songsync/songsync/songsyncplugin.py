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
SongSync community plugin.

OpenLP 3.1+ loads it from ``<data folder>/contrib/plugins/songsync/``, so it works with an official build
without rebuilding OpenLP. It uses relative imports so the folder can live anywhere the loader finds it.
"""
import logging
import socket
from dataclasses import dataclass
from datetime import datetime

import qtawesome as qta
from PyQt5 import QtCore, QtWidgets

from openlp.core.state import State
from openlp.core.common.i18n import translate
from openlp.core.common.registry import Registry
from openlp.core.common.settings import Settings
from openlp.core.db.manager import DBManager
from openlp.core.lib.plugin import Plugin, PluginStatus, StringContent
from openlp.core.lib.ui import create_action, critical_error_message_box
from openlp.core.ui.icons import UiIcons
from openlp.core.ui.style import is_ui_theme_dark

from .lib.db import SongLink, init_schema
from .lib.conflictdialog import ConflictDialog
from .lib.progressdialog import ProgressDialog
from .lib.reportdialog import SyncReportDialog
from .lib.restoredialog import RestoreDialog
from .lib.reviewdialog import ReviewDialog
from .lib.settingstab import SongSyncTab
from .lib.sync import CHECK_TIMEOUT, Change, Stage, SyncClient, SyncEngine, SyncError

log = logging.getLogger(__name__)

__version__ = '0.5.0'

# Settings.value() raises KeyError for unknown keys, and State calls set_status() (which reads
# 'songsync/status') while the plugin is being constructed, so the defaults must exist before then.
__default_settings__ = {
    # Active from the start: installing it is choosing it, and it does nothing by itself until a server is set.
    'songsync/status': PluginStatus.Active,
    'songsync/server url': '',
    'songsync/api token': '',
    # This computer's name as shown on the server and to other computers (e.g. Church, Home). Empty: the host name.
    'songsync/instance name': '',
    'songsync/last sync': '',
    # The server revision this install has pulled up to, and the server it belongs to.
    'songsync/cursor': 0,
    'songsync/cursor server': '',
    'songsync/server id': '',
    # Look for changes to sync when OpenLP starts (on the server) and closes (on the server and here), and ask.
    'songsync/check on start': True,
    'songsync/check on close': True,
    # Read by DBManager for the plugin's link database.
    'songsync/db type': 'sqlite',
    'songsync/db username': '',
    'songsync/db password': '',
    'songsync/db hostname': '',
    'songsync/db database': '',
}
Settings.extend_default_settings(__default_settings__)


@dataclass
class PendingChanges:
    """
    What a sync would do, as found by :meth:`SongSyncPlugin.pending_changes`. ``server_changed`` means this computer
    never synced with the server, or the server was changed or reset since, so a sync starts over and counting would
    mean nothing.
    """
    incoming: int = 0
    outgoing: int = 0
    server_changed: bool = False

    def __bool__(self):
        return bool(self.incoming or self.outgoing or self.server_changed)


SYNC, SKIP, CANCEL = 'sync', 'skip', 'cancel'


def ask_before_closing(parent, text):
    """
    Ask whether to sync before OpenLP closes.

    :param text: What there is to sync.
    :return: SYNC, SKIP (close without syncing) or CANCEL (keep OpenLP open).
    """
    box = QtWidgets.QMessageBox(QtWidgets.QMessageBox.Question, translate('SongSyncPlugin', 'Sync Songs'),
                                text + '\n\n' + translate('SongSyncPlugin', 'Sync before closing?'),
                                QtWidgets.QMessageBox.NoButton, parent)
    sync_button = box.addButton(translate('SongSyncPlugin', '&Sync'), QtWidgets.QMessageBox.AcceptRole)
    skip_button = box.addButton(translate('SongSyncPlugin', "&Don't Sync"), QtWidgets.QMessageBox.DestructiveRole)
    cancel_button = box.addButton(QtWidgets.QMessageBox.Cancel)
    box.setDefaultButton(sync_button)
    box.setEscapeButton(cancel_button)
    box.exec()
    return {sync_button: SYNC, skip_button: SKIP}.get(box.clickedButton(), CANCEL)


def plural(count, one, many):
    """``one`` when ``count`` is 1, else ``many`` with ``{count}`` filled in."""
    return one if count == 1 else many.format(count=count)


def instance_name(settings):
    """
    The name this computer pushes under: the one set in the SongSync settings, or else the computer's host name.
    """
    return settings.value('songsync/instance name').strip() or socket.gethostname()


class CloseWatcher(QtCore.QObject):
    """
    Calls ``on_close`` before OpenLP's main window handles a close (its "Save service?" and exit questions come
    after). The close is cancelled when ``on_close`` returns False.

    OpenLP offers plugins no hook before it closes: :meth:`Plugin.finalise` runs once closing is under way, and also
    when the plugin is just deactivated.
    """
    def __init__(self, on_close):
        super(CloseWatcher, self).__init__()
        self.on_close = on_close

    def eventFilter(self, obj, event):
        if event.type() == QtCore.QEvent.Close and not self.on_close():
            event.ignore()
            return True
        return False


class SongSyncPlugin(Plugin):
    """
    Pushes the song library to a SongSync server.
    """
    def __init__(self):
        super(SongSyncPlugin, self).__init__('songsync', settings_tab_class=SongSyncTab, version=__version__)
        self.manager = DBManager('songsync', init_schema)
        self.engine = None
        self.close_watcher = None
        self.weight = -3
        # Not the music note: that is the Songs plugin's, and the two sit together in Settings and Manage Plugins.
        # UiIcons() first, as it sets qtawesome's default colour from the palette. White in a dark theme, as UiIcons
        # does for OpenLP's own icons, which this one sits among in the Songs toolbar.
        UiIcons()
        self.icon_path = qta.icon('mdi.sync', **({'color': 'white'} if is_ui_theme_dark() else {}))
        self.icon = self.icon_path
        # The State name must match the Registry key, which RegistryBase derives from the class name
        # (SongSyncPlugin -> 'song_sync_plugin').
        State().add_service('song_sync', self.weight, is_plugin=True, requires='songs')
        State().update_pre_conditions('song_sync', self.check_pre_conditions())

    def check_pre_conditions(self):
        """
        The plugin can run when its link database opened.
        """
        return self.manager.session is not None

    def add_tools_menu_item(self, tools_menu):
        """
        Add "Sync Songs" to the Tools menu and the Songs toolbar, and "Restore Deleted Songs" to the Tools menu.

        :param tools_menu: The Tools menu.
        """
        self.tools_menu = tools_menu
        self.sync_songs_action = create_action(
            tools_menu, 'songSyncAction',
            text=translate('SongSyncPlugin', '&Sync Songs'), icon=self.icon,
            statustip=translate('SongSyncPlugin', 'Send the song library to the SongSync server.'),
            visible=False, triggers=self.on_sync_songs)
        self.tools_menu.addAction(self.sync_songs_action)
        self.add_songs_toolbar_button()
        self.restore_songs_action = create_action(
            tools_menu, 'songSyncRestoreAction',
            text=translate('SongSyncPlugin', '&Restore Deleted Songs...'),
            statustip=translate('SongSyncPlugin', 'Bring back songs deleted on any computer.'),
            visible=False, triggers=self.on_restore_songs)
        self.tools_menu.addAction(self.restore_songs_action)

    def add_songs_toolbar_button(self):
        """
        Show the "Sync Songs" action in the Songs toolbar too, after Song Maintenance. OpenLP creates every plugin's
        media item before it calls the Tools menu hooks, so the toolbar exists by now unless Songs is disabled.
        """
        songs_media_item = Registry().get('songs')
        if songs_media_item is not None:
            toolbar = songs_media_item.toolbar
            # Qt only inserts before an action. OpenLPToolbar replaces QWidget.actions() with a dict.
            actions = QtWidgets.QWidget.actions(toolbar)
            following = actions[actions.index(songs_media_item.maintenance_action) + 1:]
            toolbar.insertAction(following[0] if following else None, self.sync_songs_action)

    def initialise(self):
        super(SongSyncPlugin, self).initialise()
        self.sync_songs_action.setVisible(True)
        self.restore_songs_action.setVisible(True)
        self.close_watcher = CloseWatcher(self.check_on_close)
        self.main_window.installEventFilter(self.close_watcher)

    def finalise(self):
        super(SongSyncPlugin, self).finalise()
        self.sync_songs_action.setVisible(False)
        self.restore_songs_action.setVisible(False)
        if self.close_watcher is not None:
            self.main_window.removeEventFilter(self.close_watcher)
            self.close_watcher = None

    def app_startup(self):
        """
        Once OpenLP is up and its event loop running, look for server changes to sync.
        """
        QtCore.QTimer.singleShot(0, self.check_on_start)

    def check_on_start(self):
        """
        Offer a sync when the server has changes from other computers. Quiet when there are none, when the check
        is turned off or no server is set, and when the server cannot be reached.
        """
        if not self.settings.value('songsync/check on start'):
            return
        pending = self.pending_changes(local=False)
        if not pending:
            return
        if pending.server_changed:
            text = self._server_changed_text()
        else:
            text = plural(pending.incoming,
                          translate('SongSyncPlugin', '1 song changed on other computers since the last sync.'),
                          translate('SongSyncPlugin', '{count} songs changed on other computers since the last '
                                    'sync.'))
        answer = QtWidgets.QMessageBox.question(
            self.main_window, translate('SongSyncPlugin', 'Sync Songs'),
            text + '\n\n' + translate('SongSyncPlugin', 'Sync now?'),
            QtWidgets.QMessageBox.StandardButtons(QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No),
            QtWidgets.QMessageBox.Yes)
        if answer == QtWidgets.QMessageBox.Yes:
            self.on_sync_songs()

    def check_on_close(self):
        """
        Before OpenLP closes, offer a sync when there are changes here or on the server.

        :return: False to keep OpenLP open.
        """
        if not self.settings.value('songsync/check on close') or \
                not getattr(Registry().get('application'), 'is_event_loop_active', False):
            return True
        pending = self.pending_changes()
        if not pending:
            return True
        if pending.server_changed:
            text = self._server_changed_text()
        else:
            parts = []
            if pending.outgoing:
                parts.append(plural(pending.outgoing,
                                    translate('SongSyncPlugin', '1 song changed on this computer.'),
                                    translate('SongSyncPlugin', '{count} songs changed on this computer.')))
            if pending.incoming:
                parts.append(plural(pending.incoming,
                                    translate('SongSyncPlugin', '1 song changed on other computers.'),
                                    translate('SongSyncPlugin', '{count} songs changed on other computers.')))
            text = ' '.join(parts)
        answer = ask_before_closing(self.main_window, text)
        if answer == CANCEL:
            return False
        if answer == SYNC:
            try:
                report = self.sync_songs()
            except SyncError as error:
                critical_error_message_box(
                    translate('SongSyncPlugin', 'Sync Failed'),
                    str(error) + '\n\n' + translate('SongSyncPlugin',
                                                    'Your changes are kept and will be sent at the next sync.'))
                return True
            if report.cancelled:
                if report.entries:
                    self.show_report(report)
                return False
            # Only worth stopping for when something needs the user's attention.
            if report.conflicts or report.count(Change.FAILED, Change.RETRY):
                self.show_report(report)
        return True

    def _server_changed_text(self):
        """Why a sync would start over: this computer never synced, or the server changed since it last did."""
        if not self.settings.value('songsync/cursor server'):
            return translate('SongSyncPlugin', 'This computer has not synced its songs yet.')
        return translate('SongSyncPlugin', 'The sync server was changed or reset since the last sync.')

    def pending_changes(self, local=True):
        """
        Find what a sync would do, with a short timeout and without changing anything.

        :param bool local: Also count the changes made here.
        :return: A :class:`PendingChanges`, empty when no server is set or it cannot be reached.
        """
        server_url = self.settings.value('songsync/server url').strip().rstrip('/')
        if not server_url or Registry().get('songs_manager') is None:
            return PendingChanges()
        client = self._client(server_url, timeout=CHECK_TIMEOUT)
        try:
            server_id, server_revision = client.server_info()
            cursor, same_server = self._server_state(server_url, server_id, server_revision)
            if not same_server:
                return PendingChanges(server_changed=True)
            pending = SyncEngine(self._songs_manager(), self.manager, client).pending(cursor, local)
        except SyncError:
            log.warning('SongSync could not check for changes', exc_info=True)
            return PendingChanges()
        return PendingChanges(pending.incoming, pending.outgoing)

    def _server_state(self, server_url, server_id, server_revision):
        """
        :return: ``(cursor, same_server)``: the saved cursor, and whether it belongs to this server. It does not
            when the URL changed, or the server was reset or replaced: its id changed, or it is behind what we
            already pulled from it. Either check is skipped when the server does not report that value, or (id)
            when we have none stored yet.
        """
        known_id = self.settings.value('songsync/server id')
        cursor = self.settings.value('songsync/cursor')
        same_server = (self.settings.value('songsync/cursor server') == server_url and
                       (not server_id or not known_id or server_id == known_id) and
                       (server_revision is None or cursor <= server_revision))
        return cursor, same_server

    def sync_songs(self):
        """
        Pull the server's changes, let the user review the local ones, then push those, showing the progress in a
        window.

        :return: A :class:`~.lib.sync.SyncReport`.
        :raises SyncError: When the sync fails.
        """
        songs_manager = self._songs_manager()
        server_url = self.settings.value('songsync/server url').strip().rstrip('/')
        client = self._client(server_url)
        run_call = client.run_call
        with ProgressDialog(self.main_window) as dialog:
            client.run_call = dialog.wait_for

            def review(changes):
                # The progress window would sit in front of the review, saying that something is going on.
                dialog.hide()
                try:
                    return self.review_changes(changes)
                finally:
                    dialog.show()

            try:
                return self._run_sync(songs_manager, server_url, client, dialog.show_progress, review)
            finally:
                # The client is used again to resolve conflicts, without this window to block OpenLP meanwhile.
                client.run_call = run_call

    def review_changes(self, changes):
        """
        Show the songs a sync is about to send, for the user to decide about each.

        :param changes: A list of :class:`~.lib.sync.LocalChange`.
        :return: A dict of song UUID to :class:`~.lib.sync.Decision`, or None when the user cancels.
        """
        dialog = ReviewDialog(self.main_window, changes)
        return dialog.decisions if dialog.exec() == QtWidgets.QDialog.Accepted else None

    def _run_sync(self, songs_manager, server_url, client, progress, review):
        """The sync itself, for :meth:`sync_songs`."""
        server_id, server_revision = client.server_info()
        cursor, same_server = self._server_state(server_url, server_id, server_revision)
        if not same_server:
            # A different or reset server knows nothing of our revisions: start over, keeping the song UUIDs.
            log.info('SongSync server changed (%s, id %s): starting over', server_url, server_id)
            cursor = 0
            # Every song here now counts as new, so discarding one would delete it instead of undoing an edit.
            review = None
            links = self.manager.get_all_objects(SongLink)
            for link in links:
                link.server_revision = None
                link.local_modified = None
            self.manager.save_objects(links)
        # Kept for resolving this sync's conflicts afterwards.
        self.engine = engine = SyncEngine(songs_manager, self.manager, client)
        try:
            report = engine.run(cursor, progress, review)
        finally:
            # Songs may have been pulled even if the push then failed.
            progress(Stage.REFRESHING)
            Registry().execute('songs_load_list')
        self.settings.setValue('songsync/cursor', report.cursor)
        self.settings.setValue('songsync/cursor server', server_url)
        self.settings.setValue('songsync/server id', server_id or '')
        self.settings.setValue('songsync/last sync', datetime.now().isoformat(timespec='seconds'))
        return report

    def _songs_manager(self):
        songs_manager = Registry().get('songs_manager')
        if songs_manager is None:
            raise SyncError(translate('SongSyncPlugin', 'The Songs plugin must be active to sync songs.'))
        return songs_manager

    def _client(self, server_url=None, timeout=None):
        server_url = server_url or self.settings.value('songsync/server url').strip().rstrip('/')
        kwargs = {'timeout': timeout} if timeout else {}
        return SyncClient(server_url, self.settings.value('songsync/api token'), self.version,
                          instance_name(self.settings), **kwargs)

    def on_restore_songs(self):
        """
        Show the songs deleted on the server and restore the ones the user picks.
        """
        try:
            client = self._client()
            client.server_info()
            engine = SyncEngine(self._songs_manager(), self.manager, client)
            songs = engine.deleted_songs()
        except SyncError as error:
            critical_error_message_box(translate('SongSyncPlugin', 'Restore Deleted Songs'), str(error))
            return
        dialog = RestoreDialog(self.main_window, songs, engine.restore)
        try:
            dialog.exec()
        finally:
            if dialog.restored:
                Registry().execute('songs_load_list')

    def on_sync_songs(self):
        """
        Run a sync from the Tools menu or the Songs toolbar, show the log, and let the user resolve any conflicts.
        """
        try:
            report = self.sync_songs()
        except SyncError as error:
            critical_error_message_box(translate('SongSyncPlugin', 'Sync Failed'), str(error))
            return
        if report.entries or not report.cancelled:
            self.show_report(report)

    def show_report(self, report):
        """
        Show a sync's log, and the conflict window if the user asks for it.
        """
        instance = instance_name(self.settings)
        dialog = SyncReportDialog(self.main_window, report, self.settings.value('songsync/server url'), instance,
                                  datetime.now())
        dialog.exec()
        if dialog.resolve_requested and report.conflicts:
            self.resolve_conflicts(report.conflicts)

    def resolve_conflicts(self, conflicts):
        """
        Show the conflict window for the conflicts of the last sync.
        """
        dialog = ConflictDialog(self.main_window, conflicts, self.engine.resolve, instance_name(self.settings))
        try:
            dialog.exec()
        finally:
            if dialog.resolved:
                Registry().execute('songs_load_list')

    @staticmethod
    def about():
        return translate('SongSyncPlugin', '<strong>SongSync Plugin</strong><br />'
                         'Syncs the song library with a SongSync server.')

    def set_plugin_text_strings(self):
        self.text_strings[StringContent.Name] = {
            'singular': translate('SongSyncPlugin', 'SongSync', 'name singular'),
            'plural': translate('SongSyncPlugin', 'SongSync', 'name plural')
        }
        self.text_strings[StringContent.VisibleName] = {
            'title': translate('SongSyncPlugin', 'SongSync', 'container title')
        }
