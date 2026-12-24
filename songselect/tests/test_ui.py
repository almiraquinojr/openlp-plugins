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
Tests for the SongSelect window and the plugin's menu item.
"""
import os
import time
from unittest.mock import MagicMock, patch

import pytest
from PyQt5 import QtCore, QtWidgets

from openlp.core.common.registry import Registry
from openlp.core.lib.plugin import PluginStatus

from songselect import songselectplugin
from songselect.lib import cclinumbersdialog, songselectdialog
from songselect.lib.songselectdialog import SONGSELECT_URL, SongSelectDialog
from songselect.songselectplugin import SongSelectPlugin, is_supported


def download(folder, name, number, age=0):
    path = folder / (name + '.txt')
    path.write_text('{name}\n\nVerse 1\nLine\n\nCCLI Song # {number}\n'.format(name=name, number=number))
    os.utime(path, (time.time() - age, time.time() - age))


@pytest.fixture
def library():
    """The CCLI numbers OpenLP has; importing adds to them, except for songs named 'Bad'"""
    numbers = set()

    def import_download(_manager, song):
        if song.title == 'Bad':
            return False
        numbers.add(song.ccli_number)
        return True
    with patch.object(songselectdialog, 'is_in_library', side_effect=lambda _manager, number: number in numbers), \
            patch.object(songselectdialog, 'import_download', side_effect=import_download):
        yield numbers


@pytest.fixture
def dialog(settings, tmp_path, library):
    settings.setValue('songselect/download folder', str(tmp_path))
    dialog = SongSelectDialog(None, MagicMock())
    yield dialog
    dialog.done(0)


def rows(dialog):
    items = [dialog.song_list.topLevelItem(row) for row in range(dialog.song_list.topLevelItemCount())]
    return [(item.text(0), item.text(2), item.checkState(0) == QtCore.Qt.Checked) for item in items]


def test_open_browser(dialog):
    with patch.object(songselectdialog.QtGui.QDesktopServices, 'openUrl', return_value=True) as open_url:
        dialog.open_button.click()
    open_url.assert_called_once_with(QtCore.QUrl(SONGSELECT_URL))


def test_browser_does_not_open(dialog):
    with patch.object(songselectdialog.QtGui.QDesktopServices, 'openUrl', return_value=False), \
            patch.object(QtWidgets.QMessageBox, 'warning') as warning:
        dialog.open_button.click()
    assert SONGSELECT_URL in warning.call_args[0][2]


def test_downloads_appear_and_import(dialog, tmp_path, library, qtbot):
    """A song downloaded while the window is open shows up by itself, and is imported once"""
    assert rows(dialog) == [] and not dialog.import_button.isEnabled()
    download(tmp_path, 'New song', 1)
    qtbot.waitUntil(lambda: rows(dialog) == [('New song', 'New', True)], timeout=4000)
    assert dialog.import_button.isEnabled()
    dialog.import_button.click()
    assert library == {'1'} and dialog.imported_count == 1
    assert rows(dialog) == [('New song', 'Already in OpenLP', False)]
    assert not dialog.import_button.isEnabled()
    assert (tmp_path / 'New song.txt').exists()


def test_duplicates_are_not_ticked(dialog, tmp_path, library):
    library.add('1')
    download(tmp_path, 'Known', 1)
    download(tmp_path, 'Twice', 2, age=5)
    download(tmp_path, 'Twice (1)', 2, age=10)
    dialog.refresh()
    assert rows(dialog) == [('Known', 'Already in OpenLP', False), ('Twice', 'New', True),
                            ('Twice (1)', 'Older download', False)]
    # Ticking a duplicate imports it all the same, and the choice survives another download
    dialog.song_list.topLevelItem(0).setCheckState(0, QtCore.Qt.Checked)
    download(tmp_path, 'Another', 3, age=20)
    dialog.refresh()
    assert rows(dialog)[0] == ('Known', 'Already in OpenLP', True)
    dialog.import_button.click()
    assert dialog.imported_count == 3


def test_failed_import(dialog, tmp_path):
    download(tmp_path, 'Bad', 1)
    download(tmp_path, 'Good', 2, age=5)
    dialog.refresh()
    with patch.object(QtWidgets.QMessageBox, 'warning') as warning:
        dialog.import_button.click()
    assert 'Bad' in warning.call_args[0][2] and 'Good' not in warning.call_args[0][2]
    assert rows(dialog) == [('Bad', 'Could not be imported', False), ('Good', 'Already in OpenLP', False)]


def test_change_folder(dialog, settings, tmp_path):
    other = tmp_path / 'other'
    other.mkdir()
    download(other, 'Elsewhere', 1)
    with patch.object(QtWidgets.QFileDialog, 'getExistingDirectory', return_value=str(other)):
        dialog.folder_button.click()
    assert settings.value('songselect/download folder') == str(other)
    assert rows(dialog) == [('Elsewhere', 'New', True)]
    assert str(other) in dialog.folder_label.text()


def test_unreadable_folder(dialog, tmp_path):
    dialog.folder = songselectdialog.DownloadFolder(tmp_path / 'gone')
    dialog.refresh()
    assert 'Cannot read' in dialog.folder_label.text() and rows(dialog) == []


# The plugin

@pytest.mark.parametrize('version, supported', [
    ('3.1.7', True), ('3.1.8', True), ('3.1.12.dev3', True), ('3.1.6', False), ('3.2.0', False), ('4.0.0', False),
    ('', False), (None, False)])
def test_is_supported(version, supported):
    assert is_supported(version) is supported


def make_plugin(version='3.1.7'):
    with patch.object(songselectplugin, 'get_version', return_value={'version': version}):
        return SongSelectPlugin()


def test_unsupported_version(settings, state):
    assert make_plugin('4.0.0').status == PluginStatus.Disabled


def test_menu_item(settings, state):
    """The plugin's item takes the place of OpenLP's own while the plugin is active"""
    menu = QtWidgets.QMenu()
    original, last = menu.addAction('CCLI SongSelect'), menu.addAction('Last')
    tools_menu, songs_menu = QtWidgets.QMenu(), QtWidgets.QMenu()
    Registry().register('songs_plugin', MagicMock(import_songselect_item=original, song_tools_menu=songs_menu))
    plugin = make_plugin()
    assert plugin.status == PluginStatus.Active and plugin.about()
    plugin.add_import_menu_item(menu)
    plugin.add_tools_menu_item(tools_menu)
    assert menu.actions() == [plugin.songselect_action, original, last]
    assert original.isVisible() and not plugin.songselect_action.isVisible()
    plugin.initialise()
    assert plugin.songselect_action.isVisible() and not original.isVisible()
    assert songs_menu.actions() == [plugin.numbers_action] and plugin.numbers_action.isVisible()
    plugin.finalise()
    assert original.isVisible() and not plugin.songselect_action.isVisible()
    assert not plugin.numbers_action.isVisible()


@pytest.mark.parametrize('imported, reloads', [(2, 1), (0, 0)])
def test_song_list_is_reloaded(settings, state, imported, reloads):
    Registry().register('main_window', None)
    Registry().register('songs_plugin', MagicMock())
    on_load = MagicMock()
    Registry().register_function('songs_load_list', on_load)
    plugin = make_plugin()
    with patch.object(songselectdialog, 'SongSelectDialog') as MockedDialog:
        MockedDialog.return_value.imported_count = imported
        plugin.on_songselect_triggered()
    MockedDialog.return_value.exec.assert_called_once_with()
    assert on_load.call_count == reloads


@pytest.mark.parametrize('saved, reloads', [(2, 1), (0, 0)])
def test_song_list_is_reloaded_after_numbers(settings, state, saved, reloads):
    Registry().register('main_window', None)
    Registry().register('songs_plugin', MagicMock())
    on_load = MagicMock()
    Registry().register_function('songs_load_list', on_load)
    with patch.object(cclinumbersdialog, 'CcliNumbersDialog') as MockedDialog:
        MockedDialog.return_value.saved_count = saved
        make_plugin().on_numbers_triggered()
    MockedDialog.return_value.exec.assert_called_once_with()
    assert on_load.call_count == reloads


def test_songs_plugin_inactive(settings, state):
    Registry().register('main_window', None)
    Registry().register('songs_plugin', MagicMock(is_active=lambda: False))
    plugin = make_plugin()
    with patch.object(songselectdialog, 'SongSelectDialog') as MockedDialog, \
            patch.object(QtWidgets.QMessageBox, 'information') as information:
        plugin.on_songselect_triggered()
    MockedDialog.assert_not_called()
    information.assert_called_once()
    with patch.object(QtWidgets.QMessageBox, 'information') as information:
        plugin.on_numbers_triggered()
    information.assert_called_once()
