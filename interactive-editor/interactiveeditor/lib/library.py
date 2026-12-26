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
The images and videos the user already has in OpenLP's own Images and Media libraries, to choose from as backgrounds.

One is only copied to the plugin's folder once it is used. Until then it is ``file:<path>``, which is never saved.
"""
from collections import namedtuple
from pathlib import Path

from openlp.core.common.registry import Registry

from .backgrounds import IMAGE, IMAGE_SUFFIXES, VIDEO, VIDEO_SUFFIXES, media_folder, still_paths

FILE = 'file:'
# The plugin that has the library of each kind, by its name in the Registry, and the files of it that can be used: the
# Media library has sound and streams too
LIBRARIES = {IMAGE: ('image_plugin', IMAGE_SUFFIXES), VIDEO: ('media_plugin', VIDEO_SUFFIXES)}

# A file in a library: what it is as a background, and the path of a small picture of it or None
LibraryFile = namedtuple('LibraryFile', ['background', 'picture'])


def library_path(background):
    """
    The path of a background that is still in a library, otherwise None.
    """
    return Path(background[len(FILE):]) if background and background.startswith(FILE) else None


def _library_plugin(kind):
    plugin = Registry().get(LIBRARIES[kind][0])
    return plugin if plugin and plugin.is_active() and plugin.media_item else None


def has_library(kind):
    """
    Whether OpenLP has the library: its plugin can be inactive.

    :param kind: IMAGE or VIDEO
    """
    return _library_plugin(kind) is not None


def _image_picture(media_item, item, path):
    # OpenLP made this small one for its own list
    thumbnail = media_item.generate_thumbnail_path(item)
    return thumbnail if thumbnail.is_file() else path


def _video_picture(path):
    # OpenLP has no pictures of videos, and making one takes seconds. Those that were used before have one
    copy = media_folder() / path.name
    still = still_paths(copy)[1]
    return still if still.is_file() and copy.is_file() and copy.stat().st_size == path.stat().st_size else None


def list_library(kind):
    """
    The files in one of OpenLP's libraries that are on this computer, by name.

    :param kind: IMAGE or VIDEO
    :return: A list of LibraryFile
    """
    plugin = _library_plugin(kind)
    if not plugin:
        return []
    media_item = plugin.media_item
    files = []
    for item in plugin.manager.get_all_objects(media_item.item_class):
        path = Path(item.file_path)
        if path.suffix.lower() in LIBRARIES[kind][1] and path.is_file():
            picture = _image_picture(media_item, item, path) if kind == IMAGE else _video_picture(path)
            files.append((path.name.lower(), LibraryFile(FILE + str(path), picture)))
    return [file for _name, file in sorted(files, key=lambda named: named[0])]
