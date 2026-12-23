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
The :mod:`~interactiveeditor.lib.slidehighlighter` module provides the syntax highlighter of the interactive editors.
"""
import re

from PyQt5 import QtCore, QtGui

# The optional split marker, kept on its own line in the interactive editors
OPTIONAL_SPLIT = '[---]'


class SlideHighlighter(QtGui.QSyntaxHighlighter):
    """
    Hides the lines that mark a slide split, which the editor draws as a rule, and underlines spelling mistakes.
    """
    WORDS = r'(?i)[\w\']+'
    hidden_lines = (OPTIONAL_SPLIT,)

    def __init__(self, *args):
        super().__init__(*args)
        self.spelling_dictionary = None

    def highlightBlock(self, text):
        """
        Hide a split marker line, or check the spelling of any other.
        """
        if text.strip() in self.hidden_lines:
            hidden = QtGui.QTextCharFormat()
            hidden.setForeground(QtGui.QColor(0, 0, 0, 0))
            self.setFormat(0, len(text), hidden)
        elif self.spelling_dictionary:
            char_format = QtGui.QTextCharFormat()
            char_format.setUnderlineColor(QtCore.Qt.GlobalColor.red)
            char_format.setUnderlineStyle(QtGui.QTextCharFormat.UnderlineStyle.SpellCheckUnderline)
            for word_object in re.finditer(self.WORDS, text):
                if not self.spelling_dictionary.check(word_object.group()):
                    self.setFormat(word_object.start(), word_object.end() - word_object.start(), char_format)
