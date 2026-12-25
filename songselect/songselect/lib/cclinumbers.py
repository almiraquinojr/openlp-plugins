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
Finding the songs without a CCLI number, and reading a song's details from what the user copies on SongSelect: the link
of its page, such as https://songselect.ccli.com/songs/7070345/build-my-life, or all the text on that page.
"""
import re
import unicodedata
from difflib import SequenceMatcher
from urllib.parse import quote, unquote

from sqlalchemy import func, or_

from openlp.core.common.i18n import get_natural_key
from openlp.plugins.songs.lib.db import Author, Song
from openlp.plugins.songs.lib.ui import SongStrings

WEBSITE = 'https://songselect.ccli.com/'
SEARCH_URL = WEBSITE + 'search/results?search={words}'
# More authors only make it likelier that one is wrong, which hides the right song
MAX_SEARCH_AUTHORS = 2
# The whole text has to be the link: other text on the clipboard is none of our business
SONG_LINK = re.compile(r'https?://songselect\.ccli\.com/songs/(\d+)(?:/([^/?#\s]*))?(?:[/?#]\S*)?', re.IGNORECASE)
# How alike two titles have to be, from 0 to 1, for a difference in spelling
SAME_TITLE = 0.75


# The page's own words, from its English version. The search box is just above the song.
PAGE_TOP = 'Search SongSelect'
# Chrome copies the hint in the empty search box too
PAGE_SEARCH_HINT = 'Search Title, Artist, Lyric, or a combination'
PAGE_NUMBER = re.compile(r'^Song Number\s*:?\s*(\d+)[^\S\n]*$', re.MULTILINE)
PAGE_HEADING = re.compile(r'(Author|Theme|Translation|Catalog(?:ue)?|Copyright|Administrator)s?')
PAGE_BUTTON = re.compile(r'\s*Click To Copy\s*$', re.IGNORECASE)
# 'John Smith, Jr.' is one author
NAME_SUFFIX = re.compile(r'(?:Jr|Sr|II|III|IV)\.?')

# Which songs to list
WITHOUT_NUMBER, WITHOUT_NUMBER_OR_COPYRIGHT, ALL_SONGS = range(3)


class SongDetails(object):
    """
    What SongSelect says about a song.
    """
    def __init__(self, ccli_number, title, authors=(), copyright=''):
        """
        :param ccli_number: The song's CCLI number.
        :param title: Its title; from a link that is one such as 'build my life'. Empty when unknown.
        :param authors: The names of its authors. Empty when unknown, as with a link.
        :param copyright: Its copyright, starting with the symbol. Empty when unknown.
        """
        self.ccli_number = ccli_number
        self.title = title
        self.authors = list(authors)
        self.copyright = copyright


def read_link(text):
    """
    Read the link of a song on SongSelect.

    :param text: Any text, such as that on the clipboard.
    :return: The :class:`SongDetails`, or None if the text is something else.
    """
    match = SONG_LINK.fullmatch(text.strip())
    if not match:
        return None
    return SongDetails(match.group(1), unquote(match.group(2) or '').replace('-', ' ').strip())


def _names(lines):
    names = []
    for name in ','.join(lines).split(','):
        name = ' '.join(name.split())
        if names and NAME_SUFFIX.fullmatch(name):
            names[-1] += ' ' + name
        elif name and name not in names:
            names.append(name)
    return names


def read_page(text):
    """
    Read the text of a song's page on SongSelect, copied as a whole. The user has to be signed in there: the number and
    the copyright are not on the page otherwise.

    :param text: Any text, such as that on the clipboard.
    :return: The :class:`SongDetails`, or None if the text is something else.
    """
    text = text.replace('\r\n', '\n').replace('\u00a0', ' ')
    number = PAGE_NUMBER.search(text)
    if not number:
        return None
    above = text[:number.start()].rpartition(PAGE_TOP)[2]
    lines = (line.strip() for line in above.split('\n'))
    title = next((line for line in lines if line and line != PAGE_SEARCH_HINT), '')
    sections = {}
    section = None
    for line in text[number.end():].split('\n'):
        line = PAGE_BUTTON.sub('', line).strip()
        heading = PAGE_HEADING.fullmatch(line)
        if heading:
            section = sections.setdefault(heading.group(1), [])
        elif line and section is not None:
            section.append(line)
    # The page ends with the copyright of the website, which is not in any of these if the page is complete
    is_complete = 'Copyright' in sections and 'Administrator' in sections
    return SongDetails(number.group(1), title, _names(sections.get('Author', [])),
                       ' '.join(sections['Copyright']) if is_complete else '')


def search_url(title, authors=()):
    """
    The address that searches SongSelect for a song.

    :param title: The song's title.
    :param authors: The names of its authors, to put the right song first. SongSelect finds performers by this too.
    """
    names = [name for name in authors if name != SongStrings().AuthorUnknown]
    return SEARCH_URL.format(words=quote(' '.join([title] + names[:MAX_SEARCH_AUTHORS]), safe=''))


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


def songs_to_check(manager, which=WITHOUT_NUMBER):
    """
    The songs to look up on SongSelect, by title.

    :param manager: The Songs plugin's database manager.
    :param which: WITHOUT_NUMBER, WITHOUT_NUMBER_OR_COPYRIGHT or ALL_SONGS.
    """
    has_no_number = func.trim(func.coalesce(Song.ccli_number, '')) == ''
    filters = [Song.temporary.isnot(True)]
    if which == WITHOUT_NUMBER:
        filters.append(has_no_number)
    elif which == WITHOUT_NUMBER_OR_COPYRIGHT:
        filters.append(or_(has_no_number, func.trim(func.coalesce(Song.copyright, '')) == ''))
    # Not song.sort_key: songs added since OpenLP started can be without
    return sorted(manager.get_all_objects(Song, filters), key=lambda song: get_natural_key(song.title))


def other_song_with_number(manager, ccli_number, song_id):
    """
    Another song that has this CCLI number, or None.

    :param manager: The Songs plugin's database manager.
    :param song_id: The song that does not count.
    """
    return manager.get_object_filtered(Song, Song.ccli_number == ccli_number, Song.id != song_id,
                                       Song.temporary.isnot(True))


def author_names(song):
    """The names of a song's authors. OpenLP has one twice who wrote both the words and the music."""
    return list(dict.fromkeys(author.display_name for author in song.authors))


def has_authors(song):
    """Whether a song has authors. OpenLP gives a song without any an unknown one."""
    return not set(author_names(song)) <= {SongStrings().AuthorUnknown}


def has_other_authors(song, names):
    """
    Whether SongSelect's authors are not the ones OpenLP has. Their order, accents and capitals do not matter.

    :param song: The OpenLP song.
    :param names: SongSelect's authors. Nothing is different when it has none.
    """
    return bool(names) and {_letters(name) for name in names} != {_letters(name) for name in author_names(song)}


def _set_authors(manager, song, names):
    """
    Give a song these authors. The ones it has already stay as they are, with what they wrote.
    """
    wanted = {_letters(name): name for name in names}
    for author_song in list(song.authors_songs):
        if _letters(author_song.author.display_name) not in wanted:
            song.authors_songs.remove(author_song)
    present = {_letters(name) for name in author_names(song)}
    for letters, name in wanted.items():
        if letters not in present:
            author = manager.get_object_filtered(Author, Author.display_name == name)
            if author is None:
                first_name, _, last_name = name.rpartition(' ')
                author = Author(display_name=name, first_name=first_name, last_name=last_name)
            song.add_author(author, '')
    # Changing only the authors does not count as a change of the song by itself, and SongSync goes by this
    song.last_modified = func.now()


def save_details(manager, song_id, details):
    """
    Give a song its CCLI number, and its copyright and authors if it has none. Nothing that is there is replaced, except
    for the number.

    :param manager: The Songs plugin's database manager.
    :param details: The :class:`SongDetails`.
    :return: Whether it was saved. It is not when the song was deleted in the meantime.
    """
    song = manager.get_object(Song, song_id)
    if song is None:
        return False
    song.ccli_number = details.ccli_number
    if details.copyright and not (song.copyright or '').strip():
        song.copyright = details.copyright
    if details.authors and not has_authors(song):
        _set_authors(manager, song, details.authors)
    return manager.save_object(song)


def save_authors(manager, song_id, names):
    """
    Replace a song's authors.

    :param manager: The Songs plugin's database manager.
    :param names: The names of the authors.
    :return: Whether it was saved. It is not when the song was deleted in the meantime.
    """
    song = manager.get_object(Song, song_id)
    if song is None:
        return False
    _set_authors(manager, song, names)
    return manager.save_object(song)
