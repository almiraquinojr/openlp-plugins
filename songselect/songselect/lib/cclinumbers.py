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
Finding the songs without a CCLI number, and reading the number from the link of a song's page on SongSelect, such as
https://songselect.ccli.com/songs/7070345/build-my-life.
"""
import re
import unicodedata
from difflib import SequenceMatcher
from urllib.parse import quote, unquote

from sqlalchemy import func

from openlp.core.common.i18n import get_natural_key
from openlp.plugins.songs.lib.db import Song

SEARCH_URL = 'https://songselect.ccli.com/search/results?search={title}'
# The whole text has to be the link: other text on the clipboard is none of our business
SONG_LINK = re.compile(r'https?://songselect\.ccli\.com/songs/(\d+)(?:/([^/?#\s]*))?(?:[/?#]\S*)?', re.IGNORECASE)
# How alike two titles have to be, from 0 to 1, for a difference in spelling
SAME_TITLE = 0.75


class SongLink(object):
    """
    The link of a song on SongSelect.
    """
    def __init__(self, ccli_number, title):
        """
        :param ccli_number: The song's CCLI number.
        :param title: The title as the link has it, such as 'build my life'. Empty when it has none.
        """
        self.ccli_number = ccli_number
        self.title = title


def read_link(text):
    """
    Read the link of a song on SongSelect.

    :param text: Any text, such as that on the clipboard.
    :return: The :class:`SongLink`, or None if the text is something else.
    """
    match = SONG_LINK.fullmatch(text.strip())
    if not match:
        return None
    return SongLink(match.group(1), unquote(match.group(2) or '').replace('-', ' ').strip())


def search_url(title):
    """The address that searches SongSelect for a title."""
    return SEARCH_URL.format(title=quote(title, safe=''))


def _letters(title):
    """A title without accents, punctuation, spaces and capitals: links have none of those."""
    return ''.join(letter for letter in unicodedata.normalize('NFKD', title).casefold() if letter.isalnum())


def is_same_title(link_title, *titles):
    """
    Whether a link seems to be of a song with one of these titles. Either can have a subtitle the other has not.

    :param link_title: The title in the link.
    :param titles: The titles OpenLP has for the song, which can be None.
    """
    in_link = _letters(link_title)
    for title in titles:
        in_library = _letters(title or '')
        if in_link and in_library and (
                in_link.startswith(in_library) or in_library.startswith(in_link) or
                SequenceMatcher(None, in_link, in_library).ratio() >= SAME_TITLE):
            return True
    return False


def songs_without_number(manager):
    """
    The songs that have no CCLI number, by title.

    :param manager: The Songs plugin's database manager.
    """
    songs = manager.get_all_objects(Song, [func.trim(func.coalesce(Song.ccli_number, '')) == '',
                                           Song.temporary.isnot(True)])
    # Not song.sort_key: songs added since OpenLP started can be without
    return sorted(songs, key=lambda song: get_natural_key(song.title))


def other_song_with_number(manager, ccli_number, song_id):
    """
    Another song that has this CCLI number, or None.

    :param manager: The Songs plugin's database manager.
    :param song_id: The song that does not count.
    """
    return manager.get_object_filtered(Song, Song.ccli_number == ccli_number, Song.id != song_id,
                                       Song.temporary.isnot(True))


def save_number(manager, song_id, ccli_number):
    """
    Give a song its CCLI number. Nothing else of the song is changed.

    :param manager: The Songs plugin's database manager.
    :return: Whether it was saved. It is not when the song was deleted in the meantime.
    """
    song = manager.get_object(Song, song_id)
    if song is None:
        return False
    song.ccli_number = ccli_number
    return manager.save_object(song)
