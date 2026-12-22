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
Finding the songs downloaded from SongSelect, and importing them.

SongSelect offers lyrics as text and chords as ChordPro. Both are read by OpenLP's own importers; this module finds
the files, tells which songs OpenLP already has, and hands the text over.
"""
import io
import logging
import os
import re
import time
from pathlib import Path

from openlp.plugins.songs.lib.db import Song
from openlp.plugins.songs.lib.importers.cclifile import CCLIFileImport
from openlp.plugins.songs.lib.importers.chordpro import ChordProImport

log = logging.getLogger(__name__)

SUFFIXES = ('.txt', '.pro', '.cho', '.chordpro', '.chopro')
# Downloads from before the window was opened are offered too, but not every song ever downloaded
MAX_AGE = 24 * 60 * 60
# A song is a few kilobytes: anything large is some other text file
MAX_SIZE = 256 * 1024

CHORDPRO_TITLE = re.compile(r'^\{\s*(?:title|t)\s*:\s*(.*?)\s*\}', re.IGNORECASE | re.MULTILINE)
CHORDPRO_CCLI = re.compile(r'^\{\s*(?:meta\s*:\s*)?ccli\w*\s*:?\s*(\d+)', re.IGNORECASE | re.MULTILINE)
# The song's number comes before the user's licence number, in every language ("CCLI Song # 1", "CCLI-Liednummer: 1")
CCLI_LINE = re.compile(r'^CCLI\D*(\d+)', re.MULTILINE)


class Download(object):
    """
    A song file from SongSelect.
    """
    def __init__(self, path, modified, text):
        """
        :param path: The file.
        :param modified: When it was last changed, in seconds since the epoch.
        :param text: Its contents, with \\n line endings.
        """
        self.path = path
        self.modified = modified
        self.text = text
        chordpro_title = CHORDPRO_TITLE.search(text)
        self.is_chordpro = chordpro_title is not None
        if chordpro_title:
            self.title = chordpro_title.group(1)
        else:
            self.title = next((line.strip() for line in text.split('\n') if line.strip()), '')
        ccli_number = (self.is_chordpro and CHORDPRO_CCLI.search(text)) or CCLI_LINE.search(text)
        self.ccli_number = ccli_number.group(1) if ccli_number else ''

    @property
    def is_song(self):
        """
        Whether this is a song from SongSelect, and not just any text file: those all carry a CCLI number.
        """
        return bool(self.title and self.ccli_number)


def read_text(path):
    """
    Read a downloaded file, whatever its line endings. SongSelect writes UTF-8.
    """
    data = path.read_bytes()
    try:
        text = data.decode('utf-8-sig')
    except UnicodeDecodeError:
        text = data.decode('cp1252', errors='replace')
    return text.replace('\r\n', '\n').replace('\r', '\n')


class DownloadFolder(object):
    """
    The songs in a download folder. :meth:`scan` is called every second or so, and only reads files that changed.
    """
    def __init__(self, folder):
        self.folder = Path(folder)
        self._seen = {}

    def scan(self):
        """
        Look for songs downloaded in the last day.

        :return: A list of :class:`Download`, newest first.
        :raises OSError: When the folder cannot be read.
        """
        oldest = time.time() - MAX_AGE
        seen = {}
        with os.scandir(self.folder) as entries:
            for entry in entries:
                if not entry.name.lower().endswith(SUFFIXES):
                    continue
                try:
                    # Not entry.stat(): on Windows that can still be the size from before the download finished
                    stat = os.stat(entry.path)
                    if stat.st_mtime < oldest or not 0 < stat.st_size <= MAX_SIZE:
                        continue
                    key = (entry.name, stat.st_mtime_ns, stat.st_size)
                    seen[key] = self._seen.get(key) or Download(Path(entry.path), stat.st_mtime,
                                                                read_text(Path(entry.path)))
                except OSError:
                    # Still being written by the browser, or just removed: the next scan sees it
                    log.debug('Could not read %s yet', entry.name, exc_info=True)
        self._seen = seen
        return sorted((download for download in seen.values() if download.is_song),
                      key=lambda download: (-download.modified, download.path.name))


def is_in_library(manager, ccli_number):
    """
    Whether OpenLP has a song with this CCLI number.

    :param manager: The Songs plugin's database manager.
    """
    return manager.get_object_filtered(Song, Song.ccli_number == ccli_number) is not None


class _DownloadImport(object):
    """
    Makes an OpenLP importer import one :class:`Download` and tell whether that worked.
    """
    def __init__(self, manager, download):
        self.ccli_from_file = download.ccli_number
        self.song_id = None
        super().__init__(manager, file_path=download.path)

    def finish(self, temporary_flag=False):
        # OpenLP's ChordPro importer stops reading at the footer that has the number
        self.ccli_number = self.ccli_number or self.ccli_from_file
        self.song_id = super().finish(temporary_flag) or None
        return self.song_id or False


class LyricsImport(_DownloadImport, CCLIFileImport):
    """Imports SongSelect's lyrics."""


class ChordsImport(_DownloadImport, ChordProImport):
    """Imports SongSelect's ChordPro."""


def import_download(manager, download):
    """
    Add a downloaded song to OpenLP.

    :param manager: The Songs plugin's database manager.
    :param download: The :class:`Download`.
    :return: Whether the song was imported.
    """
    try:
        file = io.StringIO(download.text)
        if download.is_chordpro:
            importer = ChordsImport(manager, download)
            # The importer names the file when it cannot use it
            file.name = str(download.path)
            importer.do_import_file(file)
        else:
            importer = LyricsImport(manager, download)
            importer.do_import_txt_file(file.readlines())
        return importer.song_id is not None
    except Exception:
        log.exception('Could not import %s', download.path)
        return False
