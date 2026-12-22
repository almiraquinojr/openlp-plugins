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
The :mod:`~interactiveeditor.lib.versehighlighter` module provides a syntax
highlighter for verse tag lines in the interactive song editor.
"""
import re

from PyQt5 import QtCore, QtGui

from openlp.plugins.songs.lib import VerseType

from .verselabels import TAG_COLORS, TAG_PATTERN

# The optional split marker, kept on its own line in the interactive editor
OPTIONAL_SPLIT = '[---]'


class VerseTagHighlighter(QtGui.QSyntaxHighlighter):
    """
    Highlights verse tag lines (e.g. [Verse 1], [Chorus 1]) with colors,
    and provides spell-check underlines on non-tag lines.
    """
    WORDS = r'(?i)[\w\']+'

    def __init__(self, *args):
        super().__init__(*args)
        self.spelling_dictionary = None

    def highlightBlock(self, text):
        """
        Highlight verse tag lines with bold + colored text, or spell-check non-tag lines.
        """
        text_str = str(text)
        if text_str.strip() == OPTIONAL_SPLIT:
            # An optional split marker line: the editor draws it as a rule, so hide the marker text itself
            fmt = QtGui.QTextCharFormat()
            fmt.setForeground(QtGui.QColor(0, 0, 0, 0))
            self.setFormat(0, len(text_str), fmt)
            return
        match = TAG_PATTERN.match(text_str.strip())
        if match:
            verse_name = match.group(1)
            verse_index = VerseType.from_string(verse_name)
            color = TAG_COLORS.get(verse_index, '#009688')
            fmt = QtGui.QTextCharFormat()
            fmt.setFontWeight(QtGui.QFont.Weight.Bold)
            fmt.setForeground(QtGui.QColor(color))
            bg_color = QtGui.QColor(color)
            bg_color.setAlpha(30)
            fmt.setBackground(bg_color)
            self.setFormat(0, len(text_str), fmt)
        else:
            if self.spelling_dictionary:
                char_format = QtGui.QTextCharFormat()
                char_format.setUnderlineColor(QtCore.Qt.GlobalColor.red)
                char_format.setUnderlineStyle(QtGui.QTextCharFormat.UnderlineStyle.SpellCheckUnderline)
                for word_object in re.finditer(self.WORDS, text_str):
                    if not self.spelling_dictionary.check(word_object.group()):
                        self.setFormat(word_object.start(), word_object.end() - word_object.start(), char_format)
