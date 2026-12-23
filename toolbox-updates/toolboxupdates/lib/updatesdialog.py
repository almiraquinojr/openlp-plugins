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
The window with the plugins and their updates.
"""
from PyQt5 import QtCore, QtWidgets

from openlp.core.common.i18n import translate
from openlp.core.common.registry import Registry
from openlp.core.threading import ThreadWorker, run_thread

from .updates import UpdateError

THREAD_NAME = 'toolbox-updates'


class CallWorker(ThreadWorker):
    """
    Runs a function on a thread of its own.
    """
    succeeded = QtCore.pyqtSignal(object)
    failed = QtCore.pyqtSignal(str)

    def __init__(self, function):
        super().__init__(None)
        self.function = function

    def start(self):
        try:
            self.succeeded.emit(self.function())
        except UpdateError as error:
            self.failed.emit(str(error))
        except Exception:
            self.log_exception('Updating the plugins failed')
            self.failed.emit('Something went wrong. See the log file for more details.')
        finally:
            self.quit.emit()


def is_busy():
    """
    Whether a check or download is still running, or OpenLP still has its thread: it refuses a second one then.
    """
    return THREAD_NAME in Registry().get('application').worker_threads


def run_call(function, on_success, on_failure):
    """
    Run ``function()`` on another thread. The slots are called on this one, and must be methods of a QObject for that.
    """
    worker = CallWorker(function)
    worker.succeeded.connect(on_success)
    worker.failed.connect(on_failure)
    run_thread(worker, THREAD_NAME)


class UpdatesDialog(QtWidgets.QDialog):
    """
    Lists the installed plugins with their updates, and downloads those.
    """
    def __init__(self, parent, updater, plugins, check_on_start):
        """
        :param updater: The :class:`~.updates.Updater`.
        :param plugins: The installed plugins, from its ``check``.
        :param bool check_on_start: Whether OpenLP looks for updates when it starts.
        """
        super().__init__(parent, QtCore.Qt.WindowSystemMenuHint | QtCore.Qt.WindowTitleHint |
                         QtCore.Qt.WindowCloseButtonHint)
        self.updater = updater
        self.plugins = plugins
        self.is_downloading = False
        self.setObjectName('ToolboxUpdatesDialog')
        self.setWindowTitle(translate('ToolboxUpdatesPlugin', 'Toolbox Updates'))
        self.setMinimumWidth(480)
        layout = QtWidgets.QVBoxLayout(self)
        self.message_label = QtWidgets.QLabel(self)
        self.message_label.setWordWrap(True)
        layout.addWidget(self.message_label)
        self.plugin_list = QtWidgets.QTreeWidget(self)
        self.plugin_list.setRootIsDecorated(False)
        self.plugin_list.setSelectionMode(QtWidgets.QAbstractItemView.NoSelection)
        self.plugin_list.setFocusPolicy(QtCore.Qt.NoFocus)
        self.plugin_list.setHeaderLabels([translate('ToolboxUpdatesPlugin', 'Plugin'),
                                          translate('ToolboxUpdatesPlugin', 'Installed'),
                                          translate('ToolboxUpdatesPlugin', 'Update')])
        layout.addWidget(self.plugin_list)
        self.progress_bar = QtWidgets.QProgressBar(self)
        self.progress_bar.setRange(0, 0)
        self.progress_bar.setTextVisible(False)
        self.progress_bar.hide()
        layout.addWidget(self.progress_bar)
        self.check_on_start_box = QtWidgets.QCheckBox(
            translate('ToolboxUpdatesPlugin', 'Look for updates once a day, when OpenLP starts'), self)
        self.check_on_start_box.setChecked(check_on_start)
        layout.addWidget(self.check_on_start_box)
        self.button_box = QtWidgets.QDialogButtonBox(self)
        self.update_button = self.button_box.addButton(translate('ToolboxUpdatesPlugin', '&Update'),
                                                       QtWidgets.QDialogButtonBox.AcceptRole)
        self.close_button = self.button_box.addButton('', QtWidgets.QDialogButtonBox.RejectRole)
        self.update_button.clicked.connect(self.on_update_clicked)
        self.close_button.clicked.connect(self.reject)
        layout.addWidget(self.button_box)
        self.show_plugins()

    def show_plugins(self, failure=''):
        """
        Show the state of the plugins.

        :param str failure: Why the last download failed.
        """
        self.plugin_list.clear()
        for plugin in self.plugins:
            if plugin.is_ready:
                update = translate('ToolboxUpdatesPlugin', '{version}, when OpenLP closes').format(
                    version=plugin.latest)
            elif plugin.has_update:
                update = plugin.latest
            elif not plugin.is_supported:
                update = translate('ToolboxUpdatesPlugin', '{version} needs another OpenLP').format(
                    version=plugin.latest)
            else:
                update = translate('ToolboxUpdatesPlugin', 'Up to date')
            self.plugin_list.addTopLevelItem(QtWidgets.QTreeWidgetItem([plugin.title, plugin.installed, update]))
        for column in range(self.plugin_list.columnCount()):
            self.plugin_list.resizeColumnToContents(column)
        has_updates = any(plugin.has_update for plugin in self.plugins)
        if failure:
            message = failure
        elif has_updates:
            message = translate('ToolboxUpdatesPlugin', 'There are updates for your plugins. If you update, they are '
                                'downloaded now and installed when you close OpenLP.')
        elif any(plugin.is_ready for plugin in self.plugins):
            message = translate('ToolboxUpdatesPlugin', 'The updates are ready. They are installed when you close '
                                'OpenLP.')
        else:
            message = translate('ToolboxUpdatesPlugin', 'Your plugins are up to date.')
        self.message_label.setText(message)
        self.update_button.setVisible(has_updates)
        self.update_button.setDefault(has_updates)
        self.close_button.setText(translate('ToolboxUpdatesPlugin', '&Later') if has_updates else
                                  translate('ToolboxUpdatesPlugin', '&Close'))

    def on_update_clicked(self):
        """
        Download the updates.
        """
        updates = [plugin for plugin in self.plugins if plugin.has_update]

        def download():
            for plugin in updates:
                self.updater.download(plugin)
                plugin.is_ready = True
        self._set_downloading(True)
        self.message_label.setText(translate('ToolboxUpdatesPlugin', 'Downloading the updates...'))
        run_call(download, self.on_downloaded, self.on_failed)

    @QtCore.pyqtSlot(object)
    def on_downloaded(self, _result):
        self._set_downloading(False)
        self.show_plugins()

    @QtCore.pyqtSlot(str)
    def on_failed(self, text):
        self._set_downloading(False)
        self.show_plugins(text)

    def _set_downloading(self, is_downloading):
        self.is_downloading = is_downloading
        self.progress_bar.setVisible(is_downloading)
        self.button_box.setEnabled(not is_downloading)

    def reject(self):
        """
        Stay open while downloading: that takes seconds, and its outcome is shown here.
        """
        if not self.is_downloading:
            super().reject()
