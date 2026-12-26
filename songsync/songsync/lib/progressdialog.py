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
The window shown while a sync runs.
"""
from PyQt5 import QtCore, QtWidgets

from openlp.core.common.i18n import translate

from .sync import Stage


class _Call(QtCore.QThread):
    """Runs ``function()`` on its own thread and keeps the outcome."""
    def __init__(self, function):
        super().__init__()
        self.function = function
        self.result = None
        self.error = None

    def run(self):
        try:
            self.result = self.function()
        except Exception as error:
            self.error = error


class ProgressDialog(QtWidgets.QDialog):
    """
    Shows what a sync is doing, and blocks the rest of OpenLP meanwhile. Use it as a context manager around the sync.

    The sync itself stays on the UI thread, where OpenLP's song database is used. The window keeps painting because
    :meth:`show_progress` handles pending events and :meth:`wait_for` moves slow calls to another thread.
    """
    def __init__(self, parent):
        super().__init__(parent)
        self.setObjectName('ProgressDialog')
        self.setWindowTitle(translate('SongSyncPlugin.ProgressDialog', 'Sync Songs'))
        # A title bar without a close button: a sync cannot be cancelled.
        self.setWindowFlags(QtCore.Qt.Dialog | QtCore.Qt.CustomizeWindowHint | QtCore.Qt.WindowTitleHint)
        self.setWindowModality(QtCore.Qt.ApplicationModal)
        self.setMinimumWidth(360)
        layout = QtWidgets.QVBoxLayout(self)
        self.status_label = QtWidgets.QLabel(self)
        layout.addWidget(self.status_label)
        self.progress_bar = QtWidgets.QProgressBar(self)
        self.progress_bar.setTextVisible(False)
        layout.addWidget(self.progress_bar)

    def __enter__(self):
        self.show_progress(Stage.CONNECTING)
        self.show()
        QtWidgets.QApplication.processEvents()
        return self

    def __exit__(self, *_exc_info):
        self.hide()
        self.deleteLater()

    def reject(self):
        """Ignore Escape and Alt+F4: the sync would carry on unseen."""

    def show_progress(self, stage, done=0, total=0):
        """
        :param stage: One of :class:`~.sync.Stage`.
        :param int done: Songs handled so far.
        :param int total: Songs to handle, or 0 when unknown: the bar then only shows that something is happening.
        """
        if stage == Stage.CONNECTING:
            text = translate('SongSyncPlugin.ProgressDialog', 'Connecting to the server...')
        elif stage == Stage.RECEIVING:
            text = translate('SongSyncPlugin.ProgressDialog', 'Receiving changes...')
            if done:
                text = translate('SongSyncPlugin.ProgressDialog', 'Receiving changes... {done}').format(done=done)
        elif stage == Stage.COMPARING:
            text = translate('SongSyncPlugin.ProgressDialog', 'Comparing your changes with the server...')
        elif stage == Stage.PREPARING:
            text = translate('SongSyncPlugin.ProgressDialog',
                             'Preparing songs to send... {done} of {total}').format(done=done, total=total)
        elif stage == Stage.SENDING:
            text = translate('SongSyncPlugin.ProgressDialog',
                             'Sending songs... {done} of {total}').format(done=done, total=total)
        else:
            text = translate('SongSyncPlugin.ProgressDialog', 'Updating the song list...')
        self.status_label.setText(text)
        # Busy until the first songs are done too: a small sync sends all its songs in one request.
        self.progress_bar.setRange(0, total if done else 0)
        self.progress_bar.setValue(done if total else 0)
        QtWidgets.QApplication.processEvents()

    @staticmethod
    def wait_for(function):
        """
        Run ``function()`` on another thread and handle events until it is done.

        :return: What ``function`` returned; what it raised is raised here.
        """
        call = _Call(function)
        loop = QtCore.QEventLoop()
        call.finished.connect(loop.quit)
        call.start()
        loop.exec()
        # Also when the loop ended early because OpenLP is quitting.
        call.wait()
        if call.error is not None:
            raise call.error
        return call.result
