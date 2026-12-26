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
Line-by-line comparison of two versions of a song, for showing them side by side.

Both versions are OpenLyrics XML, as the server stores them and as :class:`OpenLyrics` exports local songs.
"""
import difflib
import re
from dataclasses import dataclass, field

from lxml import etree

NAMESPACE = 'http://openlyrics.info/namespace/2009/song'
NS = {'ol': NAMESPACE}
VERSE_NAMES = {'v': 'Verse', 'c': 'Chorus', 'b': 'Bridge', 'p': 'Pre-Chorus', 'i': 'Intro', 'e': 'Ending',
               'o': 'Other'}

# Compared after the lyrics: a label, and where the details are under <properties>.
DETAILS = (('Copyright', 'ol:copyright'), ('CCLI number', 'ol:ccliNo'), ('Comments', 'ol:comments/ol:comment'),
           ('Topics', 'ol:themes/ol:theme'))

SAME, CHANGED, REMOVED, ADDED = 'same', 'changed', 'removed', 'added'


@dataclass
class SongContent:
    """The parts of a song that are compared."""
    title: str = ''
    verses: list = field(default_factory=list)
    verse_order: str = ''
    authors: list = field(default_factory=list)
    # The other details, by label: see DETAILS.
    details: dict = field(default_factory=dict)


@dataclass
class Row:
    """
    One row of the comparison. ``kind`` is ``section`` (a heading in ``left``), ``fold`` (a note in ``left``
    about identical verses left out) or ``line`` (``change`` says how the two sides differ).
    """
    kind: str
    left: str = ''
    right: str = ''
    left_number: str = ''
    right_number: str = ''
    change: str = SAME


def _plain(text):
    """XML text with its layout whitespace (newlines, indentation) collapsed: only ``<br/>`` breaks a line."""
    return re.sub(r'\s+', ' ', text or '')


def _text(element):
    """The text of a ``<lines>`` element: ``<br/>`` becomes a line break and ``<chord name="G"/>`` becomes ``[G]``."""
    parts = [_plain(element.text)]
    for child in element:
        name = etree.QName(child).localname
        if name == 'br':
            parts.append('\n')
        elif name == 'chord':
            parts.append(f'[{child.get("name", "")}]')
            parts.append(_text(child))
        else:
            # Formatting tags and anything else: keep the words only.
            parts.append(_text(child))
        parts.append(_plain(child.tail))
    return ''.join(parts)


def verse_label(name):
    """``v1`` -> ``Verse 1``, ``c`` -> ``Chorus``; unknown names are shown as they are."""
    match = re.fullmatch(r'([a-zA-Z])(\d*)([a-z]?)', name or '')
    if not match or match.group(1).lower() not in VERSE_NAMES:
        return name or ''
    label = VERSE_NAMES[match.group(1).lower()]
    return f'{label} {match.group(2)}{match.group(3)}'.strip()


def parse_song(xml):
    """
    Read the compared parts of an OpenLyrics song.

    :param str xml: OpenLyrics XML.
    :return: A :class:`SongContent`.
    """
    root = etree.fromstring(xml.encode('utf-8') if isinstance(xml, str) else xml)
    content = SongContent()
    titles = root.findall('ol:properties/ol:titles/ol:title', NS)
    content.title = (titles[0].text or '').strip() if titles else ''
    content.verse_order = ' '.join((root.findtext('ol:properties/ol:verseOrder', '', NS) or '').split())
    content.authors = [(author.text or '').strip() for author in root.findall('ol:properties/ol:authors/ol:author', NS)]
    content.details['Alternate title'] = ', '.join((title.text or '').strip() for title in titles[1:])
    for label, path in DETAILS:
        content.details[label] = ', '.join((element.text or '').strip()
                                           for element in root.findall(f'ol:properties/{path}', NS))
    content.details['Songbooks'] = ', '.join(
        f'{songbook.get("name", "")} {songbook.get("entry", "")}'.strip()
        for songbook in root.findall('ol:properties/ol:songbooks/ol:songbook', NS))
    for verse in root.findall('ol:lyrics/ol:verse', NS):
        text = '\n'.join(_text(lines) for lines in verse.findall('ol:lines', NS))
        lines = [line.strip() for line in text.split('\n')]
        while lines and not lines[-1]:
            lines.pop()
        while lines and not lines[0]:
            lines.pop(0)
        content.verses.append((verse.get('name', ''), lines))
    return content


def _line_rows(left, right):
    """Rows for two lists of lines, numbered from 1, pairing changed lines."""
    rows = []
    matcher = difflib.SequenceMatcher(None, left, right, autojunk=False)
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == 'equal':
            for offset in range(i2 - i1):
                rows.append(Row('line', left[i1 + offset], right[j1 + offset], str(i1 + offset + 1),
                                str(j1 + offset + 1), SAME))
            continue
        pairs = max(i2 - i1, j2 - j1)
        for offset in range(pairs):
            has_left, has_right = i1 + offset < i2, j1 + offset < j2
            change = CHANGED if has_left and has_right else REMOVED if has_left else ADDED
            rows.append(Row('line', left[i1 + offset] if has_left else '', right[j1 + offset] if has_right else '',
                            str(i1 + offset + 1) if has_left else '', str(j1 + offset + 1) if has_right else '',
                            change))
    return rows


def _value_rows(label, left, right):
    """A section with one changed line, or nothing when both sides are the same."""
    if left == right:
        return []
    return [Row('section', label), Row('line', left, right, change=CHANGED if left and right else
                                       REMOVED if left else ADDED)]


def _verse_names(left, right):
    """Verse names in the order of ``left``, with those only in ``right`` placed after their predecessor."""
    names = [name for name, _ in left]
    for index, (name, _) in enumerate(right):
        if name in names:
            continue
        previous = right[index - 1][0] if index else None
        names.insert(names.index(previous) + 1 if previous in names else len(names), name)
    return names


def _fold_text(labels, line_count):
    if len(labels) == 1:
        subject = f'{labels[0]} is'
    else:
        subject = ', '.join(labels[:-1]) + f' and {labels[-1]} are'
    return f'{subject} the same ({line_count} line{"" if line_count == 1 else "s"})'


def compare_songs(left_xml, right_xml, left_name='this computer', right_name='the other computer'):
    """
    Compare two versions of a song.

    :param str left_xml: The version on the left, as OpenLyrics XML, or None when that side does not have the song.
    :param str right_xml: The version on the right, as OpenLyrics XML, or None when that side does not have the song.
    :param str left_name: Whose version is on the left, for verses that only it has.
    :param str right_name: Whose version is on the right.
    :return: A list of :class:`Row`; identical verses are folded into one ``fold`` row per run.
    """
    # With one side deleted, the other is shown whole, on its own side.
    one_sided = not left_xml or not right_xml
    left = parse_song(left_xml) if left_xml else SongContent()
    right = parse_song(right_xml) if right_xml else SongContent()
    rows = _value_rows('Title', left.title, right.title)
    left_verses, right_verses = dict(left.verses), dict(right.verses)
    folded, folded_lines = [], 0

    def flush():
        nonlocal folded, folded_lines
        if folded:
            rows.append(Row('fold', _fold_text(folded, folded_lines)))
        folded, folded_lines = [], 0

    for name in _verse_names(left.verses, right.verses):
        left_lines, right_lines = left_verses.get(name), right_verses.get(name)
        label = verse_label(name)
        if left_lines == right_lines:
            folded.append(label)
            folded_lines += len(left_lines)
            continue
        flush()
        if one_sided:
            pass
        elif left_lines is None:
            label += f' (only on {right_name})'
        elif right_lines is None:
            label += f' (only on {left_name})'
        rows.append(Row('section', label))
        rows.extend(_line_rows(left_lines or [], right_lines or []))
    flush()
    rows.extend(_value_rows('Verse order', left.verse_order, right.verse_order))
    rows.extend(_value_rows('Authors', ', '.join(left.authors), ', '.join(right.authors)))
    for label in {**left.details, **right.details}:
        rows.extend(_value_rows(label, left.details.get(label, ''), right.details.get(label, '')))
    return rows
