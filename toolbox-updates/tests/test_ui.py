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
Tests for the plugin and its window.
"""
from datetime import date
from unittest.mock import MagicMock, patch

import pytest
from PyQt5 import QtCore, QtWidgets

from toolboxupdates import toolboxupdatesplugin
from toolboxupdates.lib import updatesdialog
from toolboxupdates.lib.updates import PluginInfo, UpdateError
from toolboxupdates.lib.updatesdialog import UpdatesDialog
from toolboxupdates.toolboxupdatesplugin import ToolboxUpdatesPlugin, UpdateChecker


def info(latest='0.4.1', **changes):
    return PluginInfo(name='songsync', title='SongSync', installed='0.4.0', latest=latest, release='1', sha256='',
                      **changes)


def shown(dialog):
    item = dialog.plugin_list.topLevelItem(0)
    return [item.text(column) for column in range(3)]


@pytest.fixture
def make_dialog(settings, qtbot):
    def make(plugin, updater=None):
        dialog = UpdatesDialog(None, updater or MagicMock(), [plugin], True)
        qtbot.addWidget(dialog)
        dialog.show()
        return dialog
    settings._main_window = None
    return make


@pytest.fixture
def checker(settings):
    plugin = MagicMock(settings=settings, main_window=None)
    with patch.object(toolboxupdatesplugin.AppLocation, 'get_data_path'):
        checker = UpdateChecker(plugin)
    checker.updater = MagicMock()
    checker.show_dialog = MagicMock()
    return checker


def test_up_to_date(make_dialog):
    dialog = make_dialog(info('0.4.0'))
    assert shown(dialog) == ['SongSync', '0.4.0', 'Up to date']
    assert not dialog.update_button.isVisible()


def test_needs_another_openlp(make_dialog):
    dialog = make_dialog(info(is_supported=False))
    assert shown(dialog)[2] == '0.4.1 needs another OpenLP'
    assert not dialog.update_button.isVisible()


def test_update(make_dialog, qtbot):
    updater = MagicMock()
    plugin = info()
    dialog = make_dialog(plugin, updater)
    assert shown(dialog)[2] == '0.4.1'
    dialog.update_button.click()
    dialog.reject()
    assert dialog.isVisible(), 'it stays open while downloading'
    qtbot.waitUntil(lambda: not dialog.is_downloading)
    updater.download.assert_called_once_with(plugin)
    assert shown(dialog)[2] == '0.4.1, when OpenLP closes'
    assert not dialog.update_button.isVisible()
    dialog.close_button.click()
    assert not dialog.isVisible()


@pytest.mark.parametrize('error, text', [
    (UpdateError('No internet'), 'No internet'), (RuntimeError('bug'), 'Something went wrong')])
def test_update_fails(make_dialog, qtbot, error, text):
    dialog = make_dialog(info(), MagicMock(download=MagicMock(side_effect=error)))
    dialog.update_button.click()
    qtbot.waitUntil(lambda: not dialog.is_downloading)
    assert dialog.message_label.text().startswith(text)
    assert dialog.update_button.isVisible(), 'it can be tried again'


def test_check_once_a_day(checker, settings, qtbot):
    checker.updater.check.return_value = [info()]
    checker.check_on_start()
    qtbot.waitUntil(lambda: checker.show_dialog.called)
    assert settings.value('toolbox_updates/last check') == date.today().isoformat()
    qtbot.waitUntil(lambda: not updatesdialog.is_busy())
    checker.check_on_start()
    assert not updatesdialog.is_busy()


def test_check_turned_off(checker, settings):
    settings.setValue('toolbox_updates/check on start', False)
    checker.check_on_start()
    assert not updatesdialog.is_busy()


@pytest.mark.parametrize('is_asked', [True, False])
def test_nothing_new(checker, qtbot, is_asked):
    checker.updater.check.return_value = [info('0.4.0')]
    checker.check(is_asked)
    qtbot.waitUntil(lambda: not updatesdialog.is_busy())
    assert checker.show_dialog.called is is_asked


def test_update_after_check(checker, qtbot):
    """The window opens when the thread of the check is gone, as the download needs one too"""
    del checker.show_dialog
    checker.updater.check.return_value = [info()]
    seen = []

    class WatchedDialog(UpdatesDialog):
        def __init__(self, *args):
            seen.append(updatesdialog.is_busy())
            super().__init__(*args)

    def click():
        dialog = QtWidgets.QApplication.activeModalWidget()
        if dialog is None:
            return
        if dialog.update_button.isVisible():
            dialog.update_button.click()
        elif not dialog.is_downloading:
            seen.append(shown(dialog)[2])
            dialog.reject()
    timer = QtCore.QTimer()
    timer.timeout.connect(click)
    timer.start(50)
    with patch.object(toolboxupdatesplugin, 'UpdatesDialog', WatchedDialog):
        checker.check(is_asked=False)
        qtbot.waitUntil(lambda: len(seen) == 2)
    timer.stop()
    assert seen == [False, '0.4.1, when OpenLP closes']


@pytest.mark.parametrize('is_asked', [True, False])
def test_offline(checker, settings, qtbot, is_asked):
    """Only told when asked, and tried again at the next start"""
    checker.updater.check.side_effect = UpdateError('No internet')
    with patch.object(QtWidgets.QMessageBox, 'warning') as warning:
        checker.check(is_asked)
        qtbot.waitUntil(lambda: not updatesdialog.is_busy())
    assert warning.called is is_asked
    assert settings.value('toolbox_updates/last check') == ''


def test_plugin(settings, state, registry, qtbot):
    registry.register('main_window', None)
    menu = QtWidgets.QMenu()
    qtbot.addWidget(menu)
    plugin = ToolboxUpdatesPlugin()
    plugin.add_tools_menu_item(menu)
    assert plugin.name == 'toolbox_updates' and not plugin.check_action.isVisible()
    with patch.object(toolboxupdatesplugin.atexit, 'register') as register:
        plugin.initialise()
        plugin.finalise()
        plugin.initialise()
    register.assert_called_once_with(plugin.checker.updater.install_ready)
    assert plugin.check_action.isVisible()
