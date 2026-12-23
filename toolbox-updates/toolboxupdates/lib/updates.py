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
Finding, downloading and installing updates of the plugins. Nothing here uses Qt, so it can run on any thread, and when
Python exits.

Every release has a ``plugins.json`` with the plugins' versions, and a zip of each plugin. The folders are::

    contrib/plugins/<name>/            the plugins OpenLP loads
    contrib/updates/ready/<name>/      downloaded and checked, installed when OpenLP closes
    contrib/updates/previous/<name>/   what the last update replaced
"""
import hashlib
import io
import logging
import os
import re
import shutil
import sqlite3
import sys
import time
import zipfile
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

import requests
from packaging.version import InvalidVersion, Version

log = logging.getLogger(__name__)

# The environment variable is for trying out a release from another server
RELEASES_URL = os.environ.get('OPENLP_TOOLBOX_RELEASES_URL', 'https://github.com/almiraquinojr/openlp-toolbox/releases')
TIMEOUT = 10
MAX_BACKUPS = 5
VERSION_LINE = re.compile(r"^__version__ = '([^']*)'", re.MULTILINE)
SAFE_NAME = re.compile(r'[a-z]+')
SAFE_TAG = re.compile(r'[0-9.]+')
BACKUP_NAME = re.compile(r'\d{4}-\d\d-\d\d-\d+')


class UpdateError(Exception):
    """
    Checking for or getting an update failed. The text is for the user.
    """


@dataclass
class PluginInfo:
    """
    An installed plugin, and its version in the last release.
    """
    name: str
    title: str
    installed: str
    latest: str
    release: str
    sha256: str
    # Whether the last release is for this OpenLP
    is_supported: bool = True
    # Downloaded already, and waiting for OpenLP to close
    is_ready: bool = False

    @property
    def has_update(self):
        return self.is_supported and not self.is_ready and is_newer(self.latest, self.installed)


def is_newer(version, other):
    """
    Whether a version is higher than another. One that cannot be read is not.
    """
    try:
        return Version(version) > Version(other)
    except InvalidVersion:
        return False


def read_version(folder):
    """
    The version of the plugin in a folder, or '' when there is none.
    """
    try:
        match = VERSION_LINE.search((folder / f'{folder.name}plugin.py').read_text(encoding='utf-8'))
    except (OSError, UnicodeDecodeError):
        return ''
    return match.group(1) if match else ''


def is_link(folder):
    """
    Whether a plugin's folder is a link, also a Windows junction: a development checkout, which is not ours to change.
    """
    return folder.resolve() != folder.parent.resolve() / folder.name


class Updater:
    """
    Updates the plugins in one ``contrib`` folder.
    """
    def __init__(self, contrib, data_folder, backup_folder, openlp_version, proxies=None):
        """
        :param Path contrib: The folder with OpenLP's community plugins.
        :param Path data_folder: OpenLP's data folder, with the song databases to back up.
        :param Path backup_folder: Where to put the backups.
        :param str openlp_version: The running OpenLP's version.
        :param dict | None proxies: OpenLP's proxy settings, as the requests library wants them.
        """
        self.plugins_folder = contrib / 'plugins'
        self.ready_folder = contrib / 'updates' / 'ready'
        self.previous_folder = contrib / 'updates' / 'previous'
        self.data_folder = data_folder
        self.backup_folder = backup_folder
        self.openlp_version = openlp_version
        self.proxies = proxies

    def _get(self, path):
        try:
            response = requests.get(f'{RELEASES_URL}/{path}', proxies=self.proxies, timeout=TIMEOUT,
                                    headers={'User-Agent': 'OpenLP-Toolbox'})
            response.raise_for_status()
        except requests.RequestException as error:
            log.warning('Could not get %s: %s', path, error)
            raise UpdateError('The updates could not be reached. Check the internet connection.') from error
        return response

    def check(self):
        """
        Look up the last release.

        :return: A :class:`PluginInfo` for each installed plugin it has.
        :raises UpdateError: When that fails.
        """
        try:
            release = self._get('latest/download/plugins.json').json()
            tag = release['release']
            if not SAFE_TAG.fullmatch(tag):
                raise ValueError(f'Unexpected release {tag}')
            found = []
            for name, plugin in release['plugins'].items():
                folder = self.plugins_folder / name
                if not SAFE_NAME.fullmatch(name):
                    raise ValueError(f'Unexpected plugin {name}')
                installed = read_version(folder)
                if not installed or is_link(folder):
                    continue
                Version(plugin['version'])
                found.append(PluginInfo(
                    name=name, title=plugin['title'], installed=installed, latest=plugin['version'], release=tag,
                    sha256=plugin['sha256'],
                    is_supported=(Version(plugin['openlp_from']) <= Version(self.openlp_version) <
                                  Version(plugin['openlp_before'])),
                    is_ready=read_version(self.ready_folder / name) == plugin['version']))
        except (ValueError, KeyError, TypeError, AttributeError) as error:
            log.exception('Could not read the last release')
            raise UpdateError('The list of updates could not be read.') from error
        return found

    def download(self, plugin):
        """
        Download a plugin's update and get it ready to install.

        :param PluginInfo plugin: The plugin, from :meth:`check`.
        :raises UpdateError: When that fails. Nothing is changed then.
        """
        content = self._get(f'download/{plugin.release}/{plugin.name}.zip').content
        if hashlib.sha256(content).hexdigest() != plugin.sha256:
            log.error('The download of %s %s has the wrong checksum', plugin.name, plugin.latest)
            raise UpdateError('The download was damaged. Try again later.')
        work = self.ready_folder.with_name('downloading')
        try:
            shutil.rmtree(work, ignore_errors=True)
            # Python leaves out the parts of a name that would put a file outside the folder
            with zipfile.ZipFile(io.BytesIO(content)) as archive:
                archive.extractall(work)
            if read_version(work / plugin.name) != plugin.latest:
                log.error('The download of %s is not version %s', plugin.name, plugin.latest)
                raise UpdateError('The download was damaged. Try again later.')
            self.ready_folder.mkdir(parents=True, exist_ok=True)
            remove_folder(self.ready_folder / plugin.name)
            os.replace(work / plugin.name, self.ready_folder / plugin.name)
        except (OSError, zipfile.BadZipFile) as error:
            log.exception('Could not get the update of %s ready', plugin.name)
            raise UpdateError('The update could not be saved.') from error
        finally:
            shutil.rmtree(work, ignore_errors=True)

    def has_ready(self):
        """
        Whether there are updates to install.
        """
        return self.ready_folder.is_dir() and any(self.ready_folder.iterdir())

    def install_ready(self):
        """
        Put the updates that are ready in the place of the installed plugins, after a backup of the song databases. For
        when OpenLP has closed: plugins load some of their code only when it is needed. An update that fails leaves the
        installed plugin as it was, and is tried again the next time.

        :return: The names of the updated plugins.
        """
        updated = []
        try:
            for ready in sorted(self.ready_folder.iterdir()) if self.has_ready() else []:
                installed = self.plugins_folder / ready.name
                # An installer can have updated or removed the plugin meanwhile
                if not read_version(installed) or is_link(installed) or \
                        not is_newer(read_version(ready), read_version(installed)):
                    remove_folder(ready)
                    continue
                if not updated:
                    self.back_up()
                self._replace(ready, installed)
                log.info('Updated %s to %s', ready.name, read_version(installed))
                updated.append(ready.name)
        except (OSError, sqlite3.Error):
            log.exception('Could not install the updates of the plugins')
        return updated

    def _replace(self, ready, installed):
        previous = self.previous_folder / installed.name
        remove_folder(previous)
        self.previous_folder.mkdir(parents=True, exist_ok=True)
        os.replace(installed, previous)
        try:
            os.replace(ready, installed)
        except OSError:
            os.replace(previous, installed)
            raise

    def back_up(self):
        """
        Back up the song databases, as the installers do, and keep the newest few backups.
        """
        databases = [self.data_folder / 'songs' / 'songs.sqlite', *(self.data_folder / 'songsync').glob('*.sqlite')]
        databases = [database for database in databases if database.is_file()]
        if not databases:
            return
        target = self.backup_folder / time.strftime('%Y-%m-%d-%H%M%S')
        while target.exists():
            time.sleep(1)
            target = self.backup_folder / time.strftime('%Y-%m-%d-%H%M%S')
        for database in databases:
            copy = target / database.parent.name / database.name
            copy.parent.mkdir(parents=True, exist_ok=True)
            # Through SQLite, which gets a whole database also when it is still open
            with closing(sqlite3.connect(database)) as source, closing(sqlite3.connect(copy)) as destination:
                source.backup(destination)
        (target / 'README.txt').write_text(
            'Backup made by Toolbox Updates, before it updated the plugins.\n'
            f'Data folder: {self.data_folder}\n\n'
            'To restore: close OpenLP, then copy the songsync and songs folders here over the ones in the data '
            'folder.\n', encoding='utf-8')
        # The names sort by age
        backups = sorted(folder for folder in self.backup_folder.iterdir() if BACKUP_NAME.fullmatch(folder.name))
        for folder in backups[:-MAX_BACKUPS]:
            shutil.rmtree(folder, ignore_errors=True)


def remove_folder(folder):
    if folder.exists():
        shutil.rmtree(folder)


def usual_backup_folder(openlp_data):
    """
    Where the installers put the backups, too.

    :param Path openlp_data: OpenLP's usual data folder, also when the data was moved.
    """
    parent = openlp_data.parent if sys.platform in ('win32', 'darwin') else openlp_data
    return Path(parent) / 'songsync-backups'
