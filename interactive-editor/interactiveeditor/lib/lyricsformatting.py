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
The :mod:`~interactiveeditor.lib.lyricsformatting` module shows OpenLP formatting tags as real text styling in
the interactive song editor.

Lyrics are stored with formatting tags such as ``{st}bold{/st}`` or ``{r}red{/r}``. In the editor the tags are not
shown as text: the characters they cover are styled to look like the tag's effect (bold, red, ...), and the tag codes
are kept on those characters in a custom text format property. :func:`tagged_text` turns the document back into
tagged text for saving and rendering.
"""
import re

from PyQt5 import QtGui

from openlp.core.common.registry import Registry
from openlp.core.lib.formattingtags import FormattingTags

# Custom QTextFormat property holding the list of formatting tag codes (e.g. ['st', 'r']) applied to the text
TAGS_PROPERTY = QtGui.QTextFormat.Property.UserProperty + 1
# A formatting tag in lyrics text: '{st}' or '{/st}'
TAG_TOKEN = re.compile(r'\{(/?)([^{}\s/]+)\}')
# A CSS colour declaration, but not 'background-color'
CSS_COLOR = re.compile(r'(?<![\w-])(?:-webkit-text-fill-color|color)\s*:\s*([^;"\']+)', re.IGNORECASE)
CSS_BACKGROUND = re.compile(r'background(?:-color)?\s*:\s*([^;"\']+)', re.IGNORECASE)
CSS_FONT_SIZE = re.compile(r'font-size\s*:\s*([\d.]+)\s*(%|pt|px)', re.IGNORECASE)
CSS_OPACITY = re.compile(r'(?<![\w-])opacity\s*:\s*([\d.]+)', re.IGNORECASE)


def uppercase_song(text):
    """
    The text of a song's slide in the way the Songs plugin gives it to the display: in capitals, when the user chose
    that for all songs.
    """
    if text and Registry().get('settings').value('songs/uppercase songs'):
        return '{uc}' + text + '{/uc}'
    return text


def paired_tags():
    """
    The formatting tags that wrap text (they have an end tag), keyed by code: {'st': {...tag...}, ...}.
    Includes the user's own tags.
    """
    return {tag['start tag'][1:-1]: tag for tag in FormattingTags.get_html_tags() if tag['end tag']}


def _apply_tag_style(char_format, start_html):
    """
    Style ``char_format`` to look like a tag's HTML: bold, italic, underline, strike-through, super/subscript,
    upper/lower case, text and background colour, font size and opacity.
    """
    html = start_html.lower()
    if re.search(r'<(strong|b)[\s>]', html) or re.search(r'font-weight\s*:\s*(bold|[6-9]00)', html):
        char_format.setFontWeight(QtGui.QFont.Weight.Bold)
    if re.search(r'<(em|i)[\s>]', html) or re.search(r'font-style\s*:\s*italic', html):
        char_format.setFontItalic(True)
    if re.search(r'<u[\s>]', html) or 'underline' in html:
        char_format.setFontUnderline(True)
    if re.search(r'<(s|strike|del)[\s>]', html) or 'line-through' in html:
        char_format.setFontStrikeOut(True)
    if '<sup' in html:
        char_format.setVerticalAlignment(QtGui.QTextCharFormat.VerticalAlignment.AlignSuperScript)
    elif '<sub' in html:
        char_format.setVerticalAlignment(QtGui.QTextCharFormat.VerticalAlignment.AlignSubScript)
    if 'uppercase' in html:
        char_format.setFontCapitalization(QtGui.QFont.Capitalization.AllUppercase)
    elif 'lowercase' in html:
        char_format.setFontCapitalization(QtGui.QFont.Capitalization.AllLowercase)
    color_match = CSS_COLOR.search(start_html)
    if color_match and QtGui.QColor(color_match.group(1).strip()).isValid():
        char_format.setForeground(QtGui.QBrush(QtGui.QColor(color_match.group(1).strip())))
    background_match = CSS_BACKGROUND.search(start_html)
    if background_match and QtGui.QColor(background_match.group(1).strip()).isValid():
        char_format.setBackground(QtGui.QBrush(QtGui.QColor(background_match.group(1).strip())))
    size_match = CSS_FONT_SIZE.search(start_html)
    if size_match:
        # Relative sizes become Qt's size steps (one step is roughly 20%), absolute sizes are used as given
        value, unit = float(size_match.group(1)), size_match.group(2).lower()
        if unit == '%':
            steps = round((value - 100) / 20)
            if steps:
                char_format.setProperty(QtGui.QTextFormat.Property.FontSizeAdjustment, max(-2, min(3, steps)))
        elif unit == 'pt':
            char_format.setFontPointSize(value)
        else:
            char_format.setFontPointSize(value * 0.75)
    opacity_match = CSS_OPACITY.search(start_html)
    if opacity_match:
        # Fade the text colour set by this or an earlier tag, or the normal text colour
        color = QtGui.QColor(char_format.foreground().color()) \
            if char_format.hasProperty(QtGui.QTextFormat.Property.ForegroundBrush) \
            else QtGui.QColor(QtGui.QGuiApplication.palette().text().color())
        color.setAlphaF(max(0.0, min(1.0, float(opacity_match.group(1)))))
        char_format.setForeground(QtGui.QBrush(color))


def char_format_for(codes, tags=None):
    """
    Build the character format for text covered by the given tag codes, in the order they were applied.

    :param codes: Tag codes, e.g. ['st', 'r']
    :param tags: The paired tags by code; looked up when not given
    :return: A QTextCharFormat styled like the tags and carrying the codes
    """
    tags = paired_tags() if tags is None else tags
    char_format = QtGui.QTextCharFormat()
    for code in codes:
        if code in tags:
            _apply_tag_style(char_format, tags[code]['start html'])
    if codes:
        char_format.setProperty(TAGS_PROPERTY, list(codes))
    return char_format


def tags_of(char_format):
    """
    The tag codes carried by a character format, in the order they were applied.
    """
    codes = char_format.property(TAGS_PROPERTY)
    return list(codes) if codes else []


def insert_tagged_text(cursor, text, base_codes=()):
    """
    Insert lyrics text at the cursor, turning its formatting tags into styling. Unknown tags stay as text.

    :param cursor: The QTextCursor to insert at
    :param text: Text that may contain formatting tags
    :param base_codes: Tags already in effect at the cursor
    """
    tags = paired_tags()
    active = list(base_codes)
    position = 0
    for match in TAG_TOKEN.finditer(text):
        is_end, code = match.group(1) == '/', match.group(2)
        if code not in tags:
            continue
        if match.start() > position:
            cursor.insertText(text[position:match.start()], char_format_for(active, tags))
        if not is_end:
            active.append(code)
        elif code in active:
            del active[len(active) - 1 - active[::-1].index(code)]
        position = match.end()
    if position < len(text):
        cursor.insertText(text[position:], char_format_for(active, tags))


def _segments(document, start, end):
    """
    Yield (segment_start, segment_end, text, codes) for each run of equally formatted text in [start, end), plus
    ('\\n') line breaks between blocks, as (position, position + 1, '\\n', None).
    """
    block = document.findBlock(start)
    first = True
    while block.isValid():
        if block.position() >= end and not first:
            break
        if not first:
            yield block.position() - 1, block.position(), '\n', None
        first = False
        iterator = block.begin()
        while not iterator.atEnd():
            fragment = iterator.fragment()
            fragment_start = fragment.position()
            fragment_end = fragment_start + fragment.length()
            clip_start, clip_end = max(start, fragment_start), min(end, fragment_end)
            if clip_start < clip_end:
                text = fragment.text()[clip_start - fragment_start:clip_end - fragment_start]
                yield clip_start, clip_end, text, tags_of(fragment.charFormat())
            iterator += 1
        block = block.next()


def tagged_text(document, start=0, end=None):
    """
    Turn (part of) the editor document back into lyrics text with formatting tags.

    Tags are closed at the end of each line and reopened on the next, so every line is valid on its own.

    :param document: The QTextDocument of the editor
    :param start: First character position to include
    :param end: Position after the last character to include; the end of the document when not given
    :return: The text with formatting tags
    """
    tags = paired_tags()
    end = document.characterCount() - 1 if end is None else end
    parts = []
    open_codes = []

    def switch_to(target):
        common = 0
        while common < min(len(open_codes), len(target)) and open_codes[common] == target[common]:
            common += 1
        for code in reversed(open_codes[common:]):
            parts.append(tags[code]['end tag'] if code in tags else '{/' + code + '}')
        for code in target[common:]:
            parts.append(tags[code]['start tag'] if code in tags else '{' + code + '}')
        open_codes[:] = list(target)

    for _start, _end, text, codes in _segments(document, start, end):
        if codes is None:
            switch_to([])
            parts.append('\n')
        else:
            switch_to(codes)
            parts.append(text)
    switch_to([])
    return ''.join(parts)


def applied_tags(text_edit):
    """
    The tag codes applied to the whole selection, or in effect at the cursor when nothing is selected. These are the
    tags :func:`toggle_tag` would remove.

    :param text_edit: The editor (a QPlainTextEdit)
    :return: A set of tag codes
    """
    cursor = text_edit.textCursor()
    if not cursor.hasSelection():
        return set(tags_of(text_edit.currentCharFormat()))
    runs = [set(codes) for _s, _e, _text, codes in
            _segments(text_edit.document(), cursor.selectionStart(), cursor.selectionEnd()) if codes is not None]
    return set.intersection(*runs) if runs else set()


def toggle_tag(text_edit, code):
    """
    Apply a formatting tag to the selection, or remove it when the whole selection already has it. With no selection
    it switches the tag on or off for the text typed next.

    :param text_edit: The editor (a QPlainTextEdit)
    :param code: The tag code, e.g. 'st'
    """
    tags = paired_tags()
    cursor = text_edit.textCursor()
    if not cursor.hasSelection():
        codes = tags_of(text_edit.currentCharFormat())
        codes = [c for c in codes if c != code] if code in codes else codes + [code]
        text_edit.setCurrentCharFormat(char_format_for(codes, tags))
        return
    start, end = cursor.selectionStart(), cursor.selectionEnd()
    runs = [(s, e, codes) for s, e, _text, codes in _segments(text_edit.document(), start, end) if codes is not None]
    remove = bool(runs) and all(code in codes for _s, _e, codes in runs)
    edit_cursor = QtGui.QTextCursor(text_edit.document())
    edit_cursor.beginEditBlock()
    for run_start, run_end, codes in runs:
        new_codes = [c for c in codes if c != code] if remove else (codes if code in codes else codes + [code])
        edit_cursor.setPosition(run_start)
        edit_cursor.setPosition(run_end, QtGui.QTextCursor.MoveMode.KeepAnchor)
        edit_cursor.setCharFormat(char_format_for(new_codes, tags))
    edit_cursor.endEditBlock()
