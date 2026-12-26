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
Backgrounds of single slides: what they are, the files to choose from, and which slides of a song have which.

A background is a short text: ``color:#1d3f66``, or ``image:<file name>`` or ``video:<file name>`` for a file in the
plugin's own folder. A video has two still pictures: its first frame, which covers it until it plays, and one from a
moment later, which stands for it where it does not play, as many videos start with a black screen.
OpenLP's databases have no place for it, so they are kept in a file of the plugin's own.

What has a background is a *part* of the text: the lines between two forced splits. When a part does not fit on one
slide, all slides it is split into have its background.
"""
import json
import logging
import os
import re
import shutil
from collections import namedtuple
from difflib import SequenceMatcher
from pathlib import Path

from PyQt5 import QtGui

from openlp.core.common.applocation import AppLocation
from openlp.plugins.songs.lib import VerseType

log = logging.getLogger(__name__)

SONGS, CUSTOM = 'songs', 'custom'
IMAGE, VIDEO, COLOR = 'image:', 'video:', 'color:'
IMAGE_SUFFIXES = ('.jpg', '.jpeg', '.png', '.bmp', '.webp')
VIDEO_SUFFIXES = ('.mp4', '.m4v', '.mov', '.mkv', '.webm', '.avi', '.wmv', '.mpg', '.mpeg')
COMPARE_BYTES = 1024 * 1024
# The key of the background in the metadata of a service item's slide, which OpenLP saves in service files
METADATA_KEY = 'slide_background'
# How much of a part's text has to be the same to take it for the same part after it was edited elsewhere
SAME_PART = 0.5
FORCED_SPLIT = '[--}{--]'
SPLITS = re.compile(r'\[--}{--\]|\[---\]')
TAGS = re.compile(r'\{/?[^{}\s/]+\}')

# A part of the text: its section (a verse_def such as 'c1'; empty for custom slides), its text, and its background or
# None
Part = namedtuple('Part', ['label', 'text', 'background'])


# ---- One background --------------------------------------------------------------------------------------------------

def color_background(color):
    """
    :param color: A QColor
    """
    return COLOR + color.name()


def background_color(background):
    """
    The QColor of a background that is a colour, otherwise None.
    """
    if background and re.fullmatch(COLOR + '#[0-9a-f]{6}', background):
        return QtGui.QColor(background[len(COLOR):])
    return None


def media_folder():
    return AppLocation.get_section_data_path('interactive_editor') / 'backgrounds'


def _background_file(background, kind, suffixes):
    if not background or not background.startswith(kind):
        return None
    name = background[len(kind):]
    # It can come from someone else's service file: only take files from the folder itself
    if Path(name).name != name or Path(name).suffix.lower() not in suffixes:
        return None
    path = media_folder() / name
    return path if path.is_file() else None


def background_video(background):
    """
    The path of a background that is a video, or None when it is not, or is not on this computer.
    """
    return _background_file(background, VIDEO, VIDEO_SUFFIXES)


def still_paths(video):
    """
    The paths of a video's two still pictures: its first frame, and the one that stands for it.
    """
    folder = media_folder() / 'stills'
    return folder / (video.name + '.first.jpg'), folder / (video.name + '.jpg')


def background_image(background, is_first_frame=False):
    """
    The path of the picture of a background: the image, or a still of the video. None when it has none, or is not on
    this computer.

    :param is_first_frame: Whether to get the first frame of a video
    """
    video = background_video(background)
    if video:
        still = still_paths(video)[0 if is_first_frame else 1]
        return still if still.is_file() else None
    return _background_file(background, IMAGE, IMAGE_SUFFIXES)


def background_css(background, is_first_frame=False):
    """
    The background for OpenLP's display page, or None to show the theme's.
    """
    color = background_color(background)
    if color:
        return color.name()
    path = background_image(background, is_first_frame)
    return "url('{uri}')".format(uri=path.resolve().as_uri().replace("'", '%27')) if path else None


# ---- The files to choose from ----------------------------------------------------------------------------------------

def _kind_of(path):
    suffix = Path(path).suffix.lower()
    return IMAGE if suffix in IMAGE_SUFFIXES else VIDEO if suffix in VIDEO_SUFFIXES else None


def is_media_file(path):
    return _kind_of(path) is not None and Path(path).is_file()


def list_media():
    """
    The backgrounds that are images and videos, by name.
    """
    folder = media_folder()
    if not folder.is_dir():
        return []
    return [_kind_of(path) + path.name for path in sorted(folder.iterdir(), key=lambda path: path.name.lower())
            if is_media_file(path)]


def _is_same_file(first, second):
    # (OpenLP's own builds do not have all of Python's modules: they have no filecmp)
    with open(first, 'rb') as first_file, open(second, 'rb') as second_file:
        while True:
            data = first_file.read(COMPARE_BYTES)
            if data != second_file.read(COMPARE_BYTES):
                return False
            if not data:
                return True


def find_media(source):
    """
    The background that is a copy of an image or video, or None when it was not added.

    :param source: The path of the file
    """
    folder, size = media_folder(), source.stat().st_size
    for path in folder.iterdir() if folder.is_dir() else ():
        if is_media_file(path) and path.stat().st_size == size and _is_same_file(path, source):
            return _kind_of(path) + path.name
    return None


def add_media(source, make_stills):
    """
    Copy an image or video to the plugin's folder, so that it stays when the original is moved. One that is there
    already is used again.

    :param source: The path of the file
    :param make_stills: Makes the still pictures of a video, given its path and theirs, and returns whether it could
    :return: The background, or None when it cannot be shown
    """
    source = Path(source)
    if not is_media_file(source):
        return None
    kind = _kind_of(source)
    if kind == IMAGE and not QtGui.QImageReader(str(source)).canRead():
        return None
    folder = media_folder()
    folder.mkdir(parents=True, exist_ok=True)
    added = find_media(source)
    if added:
        return added
    target, number = folder / source.name, 2
    while target.exists():
        target = folder / '{stem} ({number}){suffix}'.format(stem=source.stem, number=number, suffix=source.suffix)
        number += 1
    if kind == VIDEO:
        stills = still_paths(target)
        stills[0].parent.mkdir(exist_ok=True)
        if not make_stills(source, *stills):
            return None
    shutil.copyfile(source, target)
    return kind + target.name


def remove_media(background):
    """
    :raises OSError: When it is in use
    """
    video = background_video(background)
    path = video or background_image(background)
    if path:
        path.unlink()
    for still in still_paths(video) if video else ():
        still.unlink(missing_ok=True)


# ---- Finding the parts again -----------------------------------------------------------------------------------------

def words(text):
    """
    The words of a text, without formatting tags, splits and line breaks, which can be written in more than one way.
    """
    return ' '.join(TAGS.sub('', SPLITS.sub(' ', text)).split())


def split_verse(verse_def, text):
    """
    The parts of a song's verse, as (label, text) pairs. Splits with nothing between them make no slide.
    """
    return [(verse_def.lower(), part.strip()) for part in text.split(FORCED_SPLIT) if part.strip()]


def to_entries(parts):
    """
    What is saved of the parts: those with a background, each with its position in its section and its words, to find it
    again when the text is changed without this plugin.
    """
    entries = []
    counts = {}
    for part in parts:
        index = counts.get(part.label, 0)
        counts[part.label] = index + 1
        if part.background:
            entries.append({'label': part.label, 'index': index, 'text': words(part.text),
                            'background': part.background})
    return entries


def match_entries(parts, entries):
    """
    Find the parts that saved backgrounds belong to: the one in the same section with the same words, otherwise the one
    that is most like it.

    :param parts: The (label, text) pairs of all parts, in order
    :param entries: The result of :func:`to_entries`
    :return: A list with the background of each part, or None
    """
    result = [None] * len(parts)
    positions = []
    counts = {}
    for label, _text in parts:
        positions.append(counts.get(label, 0))
        counts[label] = positions[-1] + 1
    texts = [words(text) for _label, text in parts]
    taken = set()

    def candidates(entry):
        return [number for number, (label, _text) in enumerate(parts) if label == entry['label'] and
                number not in taken]

    def assign(number, entry):
        taken.add(number)
        result[number] = entry['background']

    changed = []
    for entry in entries:
        same = [number for number in candidates(entry) if texts[number] == entry['text']]
        if same:
            assign(min(same, key=lambda number: abs(positions[number] - entry['index'])), entry)
        else:
            changed.append(entry)
    for entry in changed:
        alike = [(SequenceMatcher(None, texts[number], entry['text']).ratio(), number)
                 for number in candidates(entry)]
        alike = [(ratio, -abs(positions[number] - entry['index']), number) for ratio, number in alike
                 if ratio >= SAME_PART]
        if alike:
            assign(max(alike)[2], entry)
    return result


# ---- The file --------------------------------------------------------------------------------------------------------

class BackgroundStore:
    """
    The file with the backgrounds of all songs and custom slides, by their number in OpenLP's databases.
    """
    def __init__(self, path=None):
        self.path = path or AppLocation.get_section_data_path('interactive_editor') / 'backgrounds.json'

    def _read(self):
        try:
            data = json.loads(self.path.read_text(encoding='utf-8'))
            if isinstance(data, dict):
                return data
            raise ValueError('not a dictionary')
        except FileNotFoundError:
            return {}
        except ValueError:
            # Put it aside, as the next save would overwrite it
            log.exception('Could not read %s', self.path)
            os.replace(self.path, self.path.with_suffix('.broken'))
            return {}

    def load(self, kind, item_id, title, parts):
        """
        The background of each part of a song or custom slides.

        :param kind: SONGS or CUSTOM
        :param item_id: Its number in the database
        :param title: Its title
        :param parts: The (label, text) pairs of all its parts
        :return: A list with the background of each part, or None
        """
        saved = self._read().get(kind, {}).get(str(item_id))
        if not saved:
            return [None] * len(parts)
        texts = {words(text) for _label, text in parts}
        # The database gives the number of a deleted song to a new one
        if saved['title'] != title and not any(entry['text'] in texts for entry in saved['parts']):
            return [None] * len(parts)
        return match_entries(parts, saved['parts'])

    def save(self, kind, item_id, title, parts):
        """
        Save the backgrounds of a song or custom slides.

        :param parts: All its parts, as Part
        """
        data = self._read()
        items = data.setdefault(kind, {})
        entries = to_entries(parts)
        if entries:
            items[str(item_id)] = {'title': title, 'parts': entries}
        elif items.pop(str(item_id), None) is None:
            return
        temporary = self.path.with_suffix('.new')
        temporary.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding='utf-8')
        os.replace(temporary, self.path)

    def count_uses(self, *backgrounds):
        """
        The number of songs and custom slides with any of some backgrounds.
        """
        return sum(any(entry['background'] in backgrounds for entry in item['parts'])
                   for items in self._read().values() for item in items.values())


# ---- Service items ---------------------------------------------------------------------------------------------------

def set_slide_backgrounds(slides, parts):
    """
    Give the slides of a service item the backgrounds of the parts they are from. Those of a song are in the song's
    verse order, so a part can be there more than once, or not at all.

    :param slides: The ``slides`` of the ServiceItem
    :param parts: All parts of the song or custom slides, as Part
    """
    sections = {}
    for part in parts:
        label = '{tag}{number}'.format(tag=VerseType.translated_tag(part.label[0]).upper(),
                                       number=part.label[1:].upper()) if part.label else ''
        sections.setdefault(label, []).append((words(part.text), part.background))
    is_song = any(part.label for part in parts)
    position, previous = 0, None
    for slide in slides:
        label = slide['verse'] if is_song else ''
        section = sections.get(label, [])
        if label != previous:
            position, previous = 0, label
        background = None
        text = words(slide['text'])
        for step in range(len(section)):
            index = (position + step) % len(section)
            if section[index][0] == text:
                background = section[index][1]
                position = index + 1
                break
        metadata = {key: value for key, value in slide.get('metadata', {}).items() if key != METADATA_KEY}
        if background:
            metadata[METADATA_KEY] = background
        if metadata:
            slide['metadata'] = metadata
        else:
            slide.pop('metadata', None)
