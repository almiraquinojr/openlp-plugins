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
The section labels shown in the interactive editor, such as ``[Verse 1]``, and their colours.
"""
import re

from openlp.plugins.songs.lib import VerseType

LABEL_NAMES = '|'.join(re.escape(name) for name in VerseType.names)
# A line that is a section label
TAG_PATTERN = re.compile(r'^\[(' + LABEL_NAMES + r')\s*(\d*)\]$')

TAG_COLORS = {
    VerseType.Verse: '#2196F3',       # blue
    VerseType.Chorus: '#4CAF50',      # green
    VerseType.Bridge: '#FF9800',      # orange
    VerseType.PreChorus: '#9C27B0',   # purple
    VerseType.Intro: '#607D8B',       # blue-gray
    VerseType.Ending: '#F44336',      # red
    VerseType.Other: '#009688',       # teal
}


def to_visual_tag(verse_tag, verse_num):
    """
    Convert a verse tag and number to the label shown in the editor.

    :param verse_tag: The single-character verse tag (e.g. 'v', 'c')
    :param verse_num: The verse number (e.g. '1', '2')
    :return: A label such as '[Verse 1]'
    """
    return '[{name} {num}]'.format(name=VerseType.names[VerseType.from_tag(verse_tag)], num=verse_num)


def from_visual_tag(line_text):
    """
    Parse a label line such as '[Chorus 2]'.

    :param line_text: The line of text
    :return: A tuple (tag, num) such as ('c', '2'), or None when the line is not a label
    """
    match = TAG_PATTERN.match(line_text.strip())
    if not match:
        return None
    return VerseType.tags[VerseType.names.index(match.group(1))], match.group(2) or '1'
