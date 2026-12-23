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
Tests for finding, downloading and installing updates, with a stand-in for the web.
"""
import hashlib
import io
import json
import os
import sqlite3
import zipfile
from contextlib import closing
from unittest.mock import patch

import pytest
import requests

from toolboxupdates.lib import updates
from toolboxupdates.lib.updates import RELEASES_URL, UpdateError, Updater, is_newer, read_version


def plugin_code(version):
    return f"import logging\n\n__version__ = '{version}'\n"


def add_plugin(folder, name, version):
    (folder / name / 'lib').mkdir(parents=True)
    (folder / name / f'{name}plugin.py').write_text(plugin_code(version))
    (folder / name / 'lib' / 'old_module.py').write_text('# only in the old version')


def make_zip(files):
    content = io.BytesIO()
    with zipfile.ZipFile(content, 'w') as archive:
        for name, text in files.items():
            archive.writestr(name, text)
    return content.getvalue()


class Web:
    """The releases: pages by their path"""
    def __init__(self):
        self.pages = {}
        self.plugins = {}

    def release(self, name, version, **changes):
        content = make_zip({f'{name}/{name}plugin.py': plugin_code(version), f'{name}/lib/new_module.py': '# new'})
        self.pages[f'download/2026.12.24/{name}.zip'] = content
        self.plugins[name] = {'title': name.title(), 'version': version, 'openlp_from': '3.1.7',
                              'openlp_before': '3.2', 'sha256': hashlib.sha256(content).hexdigest(), **changes}
        self.pages['latest/download/plugins.json'] = json.dumps(
            {'release': '2026.12.24', 'plugins': self.plugins}).encode()

    def get(self, url, **_kwargs):
        assert url.startswith(RELEASES_URL + '/')
        response = requests.Response()
        page = self.pages.get(url[len(RELEASES_URL) + 1:])
        if isinstance(page, Exception):
            raise page
        response.status_code = 404 if page is None else 200
        response._content = page or b''
        return response


@pytest.fixture
def web():
    web = Web()
    with patch.object(updates.requests, 'get', side_effect=web.get):
        yield web


@pytest.fixture
def updater(tmp_path):
    add_plugin(tmp_path / 'contrib' / 'plugins', 'songsync', '0.4.0')
    add_plugin(tmp_path / 'contrib' / 'plugins', 'songselect', '0.1.0')
    return Updater(tmp_path / 'contrib', tmp_path / 'data', tmp_path / 'backups', '3.1.7')


def find(updater, name):
    return next(plugin for plugin in updater.check() if plugin.name == name)


def add_databases(updater):
    for folder, name in (('songs', 'songs.sqlite'), ('songsync', 'songsync.sqlite')):
        (updater.data_folder / folder).mkdir(parents=True)
        with closing(sqlite3.connect(updater.data_folder / folder / name)) as database:
            database.execute('CREATE TABLE kept (name TEXT)')
            database.execute('INSERT INTO kept VALUES (?)', [name])
            database.commit()


@pytest.mark.parametrize('version, other, expected', [
    ('0.4.1', '0.4.0', True), ('0.10.0', '0.9.0', True), ('1.0', '0.9.9', True), ('0.4.0', '0.4.0', False),
    ('0.3.9', '0.4.0', False), ('nonsense', '0.4.0', False), ('0.4.0', '', False)])
def test_is_newer(version, other, expected):
    assert is_newer(version, other) is expected


def test_check(updater, web):
    web.release('songsync', '0.4.1')
    web.release('songselect', '0.1.0')
    web.release('wpsoffice', '0.2.0')
    found = {plugin.name: (plugin.installed, plugin.latest, plugin.has_update) for plugin in updater.check()}
    assert found == {'songsync': ('0.4.0', '0.4.1', True), 'songselect': ('0.1.0', '0.1.0', False)}


@pytest.mark.parametrize('version, is_supported', [
    ('3.1.6', False), ('3.1.7', True), ('3.1.10', True), ('3.2.0', False)])
def test_openlp_version(updater, web, version, is_supported):
    updater.openlp_version = version
    web.release('songsync', '0.4.1')
    assert find(updater, 'songsync').has_update is is_supported


def test_linked_checkout_is_left_alone(updater, web, tmp_path):
    folder = updater.plugins_folder / 'songsync'
    os.replace(folder, tmp_path / 'songsync')
    try:
        folder.symlink_to(tmp_path / 'songsync', target_is_directory=True)
    except OSError:
        pytest.skip('Windows only lets developers and administrators make links')
    web.release('songsync', '0.4.1')
    assert updater.check() == []


@pytest.mark.parametrize('page', [
    None, requests.ConnectionError('offline'), b'<html>', b'[]', b'{"release": "../..", "plugins": {}}',
    b'{"release": "1", "plugins": {"../x": {}}}', b'{"release": "1", "plugins": {"songsync": {}}}'])
def test_check_fails(updater, web, page):
    web.pages['latest/download/plugins.json'] = page
    with pytest.raises(UpdateError):
        updater.check()


def test_delivery(updater, web):
    """An update is only installed at the end, as a whole, with a backup and the previous version kept"""
    add_databases(updater)
    web.release('songsync', '0.4.1')
    installed = updater.plugins_folder / 'songsync'
    updater.download(find(updater, 'songsync'))
    assert read_version(installed) == '0.4.0'
    assert find(updater, 'songsync').is_ready and not find(updater, 'songsync').has_update

    assert updater.install_ready() == ['songsync']
    assert read_version(installed) == '0.4.1'
    assert sorted(path.name for path in installed.rglob('*.py')) == ['new_module.py', 'songsyncplugin.py']
    assert read_version(updater.plugins_folder / 'songselect') == '0.1.0'
    assert read_version(updater.previous_folder / 'songsync') == '0.4.0'
    backup, = updater.backup_folder.iterdir()
    assert (backup / 'README.txt').is_file()
    for name in ('songs/songs.sqlite', 'songsync/songsync.sqlite'):
        with closing(sqlite3.connect(backup / name)) as database:
            assert database.execute('SELECT name FROM kept').fetchall() == [(name.split('/')[1],)]
    assert not updater.has_ready() and updater.install_ready() == []


def test_updates_twice(updater, web):
    for version in ('0.4.1', '0.4.2'):
        web.release('songsync', version)
        updater.download(find(updater, 'songsync'))
        assert updater.install_ready() == ['songsync']
    assert read_version(updater.previous_folder / 'songsync') == '0.4.1'


def test_newer_release_replaces_one_that_is_ready(updater, web):
    for version in ('0.4.1', '0.4.2'):
        web.release('songsync', version)
        updater.download(find(updater, 'songsync'))
    updater.install_ready()
    assert read_version(updater.plugins_folder / 'songsync') == '0.4.2'


def test_damaged_download(updater, web):
    web.release('songsync', '0.4.1', sha256='0' * 64)
    with pytest.raises(UpdateError):
        updater.download(find(updater, 'songsync'))
    assert not updater.has_ready()


@pytest.mark.parametrize('content', [
    b'not a zip', make_zip({'songsync/songsyncplugin.py': plugin_code('0.3.0')}), make_zip({'other/x.py': ''})])
def test_wrong_download(updater, web, content):
    web.release('songsync', '0.4.1', sha256=hashlib.sha256(content).hexdigest())
    web.pages['download/2026.12.24/songsync.zip'] = content
    with pytest.raises(UpdateError):
        updater.download(find(updater, 'songsync'))
    assert not updater.has_ready()


def test_download_stays_in_its_folder(updater, web, tmp_path):
    content = make_zip({'songsync/songsyncplugin.py': plugin_code('0.4.1'), '../../../escaped.py': ''})
    web.release('songsync', '0.4.1', sha256=hashlib.sha256(content).hexdigest())
    web.pages['download/2026.12.24/songsync.zip'] = content
    updater.download(find(updater, 'songsync'))
    assert not list(tmp_path.rglob('escaped.py'))


@pytest.mark.parametrize('version', ['0.4.1', '0.5.0', None])
def test_installer_was_first(updater, web, version):
    """The plugin was updated or removed after the download"""
    web.release('songsync', '0.4.1')
    updater.download(find(updater, 'songsync'))
    file = updater.plugins_folder / 'songsync' / 'songsyncplugin.py'
    file.write_text(plugin_code(version)) if version else file.unlink()
    assert updater.install_ready() == []
    assert not updater.has_ready()
    assert read_version(updater.plugins_folder / 'songsync') == (version or '')


def test_replacing_fails(updater, web):
    """The plugin stays as it was, and the update is tried again"""
    web.release('songsync', '0.4.1')
    updater.download(find(updater, 'songsync'))
    replace = os.replace

    def fail(source, target):
        if source == updater.ready_folder / 'songsync':
            raise PermissionError('in use')
        replace(source, target)
    with patch.object(updates.os, 'replace', side_effect=fail):
        assert updater.install_ready() == []
    assert read_version(updater.plugins_folder / 'songsync') == '0.4.0'
    assert updater.install_ready() == ['songsync']


def test_backup_fails(updater, web):
    add_databases(updater)
    updater.backup_folder.write_text('not a folder')
    web.release('songsync', '0.4.1')
    updater.download(find(updater, 'songsync'))
    assert updater.install_ready() == []
    assert read_version(updater.plugins_folder / 'songsync') == '0.4.0'


def test_old_backups(updater):
    add_databases(updater)
    for day in range(1, 7):
        (updater.backup_folder / f'2000-01-0{day}-000000').mkdir(parents=True)
    (updater.backup_folder / 'my own copy').mkdir()
    updater.back_up()
    names = sorted(folder.name for folder in updater.backup_folder.iterdir())
    assert len(names) == 6 and names[0] == '2000-01-03-000000' and names[-1] == 'my own copy'
