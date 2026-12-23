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
What an edit changed in a song, word by word, for the server's Changes page.

Both versions are OpenLyrics XML, as the plugin sends them. The plugin's own comparison (``songsync/lib/songdiff.py``)
is not used here: it needs lxml, and the server runs without the plugin.
"""
import difflib
import re
import xml.etree.ElementTree as ElementTree
from dataclasses import dataclass

VERSE_NAMES = {'v': 'Verse', 'c': 'Chorus', 'b': 'Bridge', 'p': 'Pre-Chorus', 'i': 'Intro', 'e': 'Ending',
               'o': 'Other'}
SAME, REMOVED, ADDED = 'same', 'removed', 'added'
# Longer songs are not compared: the time it takes grows with the square of the length.
MAX_LENGTH = 200_000
# Lines with less in common than this are shown whole, the old one above the new one.
MIN_LINE_SIMILARITY = 0.4


@dataclass
class Edit:
    """
    One changed part of a song: ``part`` names it (``Verse 1``), ``where`` says which lines, or that the whole part
    was added or removed. Each of ``lines`` is a list of ``(kind, text)`` pieces, to be joined with spaces.
    """
    part: str
    where: str
    lines: list


def _local_name(element):
    return element.tag.rpartition('}')[2] if isinstance(element.tag, str) else ''


def _find_all(root, *path):
    """The elements at a path of local names, whatever namespace they are in."""
    found = [root]
    for name in path:
        found = [child for element in found for child in element if _local_name(child) == name]
    return found


def _text(element):
    """The words of a ``<lines>`` element: ``<br/>`` breaks the line and ``<chord name="G"/>`` becomes ``[G]``."""
    parts = [re.sub(r'\s+', ' ', element.text or '')]
    for child in element:
        name = _local_name(child)
        if name == 'br':
            parts.append('\n')
        elif name == 'chord':
            parts.append(f'[{child.get("name", "")}]{_text(child)}')
        elif name:
            parts.append(_text(child))
        parts.append(re.sub(r'\s+', ' ', child.tail or ''))
    return ''.join(parts)


def _parse(xml):
    """Return the root element, or None when it cannot be read."""
    # OpenLyrics has no document type. One could define entities that expand to fill the memory.
    if not xml or len(xml) > MAX_LENGTH or '<!DOCTYPE' in xml:
        return None
    try:
        return ElementTree.fromstring(xml)
    except (ElementTree.ParseError, ValueError):
        return None


def _verses(root):
    """The verses as ``{(name, occurrence): lines}``, in order."""
    verses, seen = {}, {}
    for verse in _find_all(root, 'lyrics', 'verse'):
        text = '\n'.join(_text(lines) for lines in _find_all(verse, 'lines'))
        lines = [' '.join(line.split()) for line in text.strip().split('\n')]
        name = verse.get('name', '')
        seen[name] = seen.get(name, 0) + 1
        verses[(name, seen[name])] = lines
    return verses


def verse_label(name):
    """``v1`` -> ``Verse 1``, ``c`` -> ``Chorus``; unknown names are shown as they are."""
    match = re.fullmatch(r'([a-zA-Z])(\d*)([a-z]?)', name)
    if not match or match.group(1).lower() not in VERSE_NAMES:
        return name or 'Verse'
    return f'{VERSE_NAMES[match.group(1).lower()]} {match.group(2)}{match.group(3)}'.strip()


def count_verses(xml):
    """How many verses a song has, or None when it cannot be read."""
    root = _parse(xml)
    return None if root is None else len(_find_all(root, 'lyrics', 'verse'))


def _compare_line(old, new):
    """The changed words of a line, as one line of pieces, or two when little of it stayed."""
    old_words, new_words = old.split(), new.split()
    matcher = difflib.SequenceMatcher(None, old_words, new_words, autojunk=False)
    if old_words and new_words and matcher.ratio() < MIN_LINE_SIMILARITY:
        return [[(REMOVED, old)], [(ADDED, new)]]
    pieces = []
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == 'equal':
            pieces.append((SAME, ' '.join(old_words[i1:i2])))
            continue
        if i2 > i1:
            pieces.append((REMOVED, ' '.join(old_words[i1:i2])))
        if j2 > j1:
            pieces.append((ADDED, ' '.join(new_words[j1:j2])))
    return [pieces]


def _compare_verse(part, old, new):
    """
    The edit that turns ``old`` into ``new``, both lists of lines. Lines are numbered as in the new version, removed
    ones as in the old.
    """
    lines, numbers = [], []
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, old, new, autojunk=False).get_opcodes():
        if tag == 'equal':
            continue
        for offset in range(max(i2 - i1, j2 - j1)):
            before = old[i1 + offset] if i1 + offset < i2 else ''
            after = new[j1 + offset] if j1 + offset < j2 else ''
            if before or after:
                lines.extend(_compare_line(before, after))
            number = str((j1 if j1 + offset < j2 else i1) + offset + 1)
            if number not in numbers:
                numbers.append(number)
    return Edit(part, f'line{"s" if len(numbers) > 1 else ""} {", ".join(numbers)}', lines)


def _whole_verse(part, where, kind, lines):
    return Edit(part, where, [[(kind, line)] for line in lines if line])


def compare_songs(old_xml, new_xml, old_title, new_title):
    """
    Return the :class:`Edit` for each part that differs: title, verses, verse order and authors. The list is empty
    when only something else changed, and None when the lyrics cannot be compared.
    """
    old, new = _parse(old_xml), _parse(new_xml)
    if old is None or new is None:
        return None
    edits = []
    if old_title != new_title:
        edits.append(Edit('Title', '', _compare_line(old_title, new_title)))
    old_verses, new_verses = _verses(old), _verses(new)
    for key, lines in new_verses.items():
        part = verse_label(key[0])
        if key not in old_verses:
            edits.append(_whole_verse(part, 'added', ADDED, lines))
        elif old_verses[key] != lines:
            edits.append(_compare_verse(part, old_verses[key], lines))
    for key, lines in old_verses.items():
        if key not in new_verses:
            edits.append(_whole_verse(verse_label(key[0]), 'removed', REMOVED, lines))
    for part, path, separator in (('Verse order', ('properties', 'verseOrder'), ' '),
                                  ('Authors', ('properties', 'authors', 'author'), ', ')):
        before, after = (separator.join(' '.join((element.text or '').split()) for element in _find_all(root, *path))
                         for root in (old, new))
        if before != after:
            edits.append(Edit(part, '', _compare_line(before, after)))
    return edits
