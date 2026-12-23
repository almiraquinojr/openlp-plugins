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
from PyQt5 import QtGui

from openlp.plugins.songs.lib import VerseType

from .slidehighlighter import SlideHighlighter
from .verselabels import TAG_COLORS, TAG_PATTERN


class VerseTagHighlighter(SlideHighlighter):
    """
    Also highlights verse tag lines (e.g. [Verse 1], [Chorus 1]) with colors.
    """
    def highlightBlock(self, text):
        """
        Highlight verse tag lines with bold + colored text, and other lines as usual.
        """
        match = TAG_PATTERN.match(text.strip())
        if not match:
            super().highlightBlock(text)
            return
        color = TAG_COLORS.get(VerseType.from_string(match.group(1)), '#009688')
        fmt = QtGui.QTextCharFormat()
        fmt.setFontWeight(QtGui.QFont.Weight.Bold)
        fmt.setForeground(QtGui.QColor(color))
        bg_color = QtGui.QColor(color)
        bg_color.setAlpha(30)
        fmt.setBackground(bg_color)
        self.setFormat(0, len(text), fmt)
