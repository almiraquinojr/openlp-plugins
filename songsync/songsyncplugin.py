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
from datetime import datetime

import qtawesome as qta

from openlp.core.state import State
from openlp.core.common.i18n import translate
from openlp.core.common.registry import Registry
from openlp.core.common.settings import Settings
from openlp.core.db.manager import DBManager
from openlp.core.lib.plugin import Plugin, PluginStatus, StringContent
from openlp.core.lib.ui import create_action, critical_error_message_box
from openlp.core.ui.icons import UiIcons

from .lib.db import SongLink, init_schema
from .lib.conflictdialog import ConflictDialog
from .lib.reportdialog import SyncReportDialog
from .lib.restoredialog import RestoreDialog
from .lib.settingstab import SongSyncTab
from .lib.sync import SyncClient, SyncEngine, SyncError

log = logging.getLogger(__name__)

__version__ = '0.4.0'

# Settings.value() raises KeyError for unknown keys, and State calls set_status() (which reads
# 'songsync/status') while the plugin is being constructed, so the defaults must exist before then.
__default_settings__ = {
    'songsync/status': PluginStatus.Inactive,
    'songsync/server url': '',
    'songsync/api token': '',
    # This computer's name as shown on the server and to other computers (e.g. Church, Home). Empty: the host name.
    'songsync/instance name': '',
    'songsync/last sync': '',
    # The server revision this install has pulled up to, and the server it belongs to.
    'songsync/cursor': 0,
    'songsync/cursor server': '',
    'songsync/server id': '',
    # Read by DBManager for the plugin's link database.
    'songsync/db type': 'sqlite',
    'songsync/db username': '',
    'songsync/db password': '',
    'songsync/db hostname': '',
    'songsync/db database': '',
}
Settings.extend_default_settings(__default_settings__)


def instance_name(settings):
    """
    The name this computer pushes under: the one set in the SongSync settings, or else the computer's host name.
    """
    return settings.value('songsync/instance name').strip() or socket.gethostname()


class SongSyncPlugin(Plugin):
    """
    Pushes the song library to a SongSync server.
    """
    def __init__(self):
        super(SongSyncPlugin, self).__init__('songsync', settings_tab_class=SongSyncTab, version=__version__)
        self.manager = DBManager('songsync', init_schema)
        self.engine = None
        self.weight = -3
        # Not the music note: that is the Songs plugin's, and the two sit together in Settings and Manage Plugins.
        # UiIcons() first, as it sets qtawesome's default colour from OpenLP's light or dark palette.
        UiIcons()
        self.icon_path = qta.icon('mdi.sync')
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
        Add "Sync Songs" to the Tools menu.

        :param tools_menu: The Tools menu.
        """
        self.tools_menu = tools_menu
        self.sync_songs_action = create_action(
            tools_menu, 'songSyncAction',
            text=translate('SongSyncPlugin', '&Sync Songs'),
            statustip=translate('SongSyncPlugin', 'Send the song library to the SongSync server.'),
            visible=False, triggers=self.on_sync_songs)
        self.tools_menu.addAction(self.sync_songs_action)
        self.restore_songs_action = create_action(
            tools_menu, 'songSyncRestoreAction',
            text=translate('SongSyncPlugin', '&Restore Deleted Songs...'),
            statustip=translate('SongSyncPlugin', 'Bring back songs deleted on any computer.'),
            visible=False, triggers=self.on_restore_songs)
        self.tools_menu.addAction(self.restore_songs_action)

    def initialise(self):
        super(SongSyncPlugin, self).initialise()
        self.sync_songs_action.setVisible(True)
        self.restore_songs_action.setVisible(True)

    def finalise(self):
        super(SongSyncPlugin, self).finalise()
        self.sync_songs_action.setVisible(False)
        self.restore_songs_action.setVisible(False)

    def sync_songs(self):
        """
        Pull the server's changes, then push local ones.

        :return: A :class:`~.lib.sync.SyncReport`.
        :raises SyncError: When the sync fails.
        """
        songs_manager = self._songs_manager()
        server_url = self.settings.value('songsync/server url').strip().rstrip('/')
        client = self._client(server_url)
        server_id, server_revision = client.server_info()
        known_id = self.settings.value('songsync/server id')
        cursor = self.settings.value('songsync/cursor')
        # The server was reset or replaced if its id changed, or if it is behind what we already pulled from it.
        # Either check is skipped when the server does not report that value, or (id) when we have none stored yet.
        same_server = (self.settings.value('songsync/cursor server') == server_url and
                       (not server_id or not known_id or server_id == known_id) and
                       (server_revision is None or cursor <= server_revision))
        if not same_server:
            # A different or reset server knows nothing of our revisions: start over, keeping the song UUIDs.
            log.info('SongSync server changed (%s, id %s): starting over', server_url, server_id)
            cursor = 0
            links = self.manager.get_all_objects(SongLink)
            for link in links:
                link.server_revision = None
                link.local_modified = None
            self.manager.save_objects(links)
        # Kept for resolving this sync's conflicts afterwards.
        self.engine = engine = SyncEngine(songs_manager, self.manager, client)
        try:
            report = engine.run(cursor)
        finally:
            # Songs may have been pulled even if the push then failed.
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

    def _client(self, server_url=None):
        server_url = server_url or self.settings.value('songsync/server url').strip().rstrip('/')
        return SyncClient(server_url, self.settings.value('songsync/api token'), self.version,
                          instance_name(self.settings))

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
        Run a sync from the Tools menu, show the log, and let the user resolve any conflicts.
        """
        try:
            report = self.sync_songs()
        except SyncError as error:
            critical_error_message_box(translate('SongSyncPlugin', 'Sync Failed'), str(error))
            return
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
