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
Interactive Song Editor community plugin.

OpenLP 3.1.x loads it from ``<data folder>/contrib/plugins/interactiveeditor/``, so it works with an official build
without rebuilding OpenLP. It uses relative imports so the folder can live anywhere the loader finds it.

OpenLP has no hook for changing the song editor. Community plugins are loaded after the Songs plugin's modules but
before it creates its editor, so this plugin puts its own form in the place of OpenLP's
(:func:`install_song_editor`). An error here would stop OpenLP from starting, so when anything is not as expected
OpenLP's own editor is left in place.
"""
import logging
import re

from PyQt5 import QtCore

from openlp.core.common.i18n import translate
from openlp.core.common.settings import Settings
from openlp.core.lib.plugin import Plugin, PluginStatus, StringContent
from openlp.core.state import State
from openlp.core.version import get_version

log = logging.getLogger(__name__)

__version__ = '0.2.3'

# The 3.1.x releases whose song editor this plugin was written for: 3.1.7 and later
SUPPORTED_SERIES = (3, 1)
FIRST_SUPPORTED_PATCH = 7

# Settings.value() raises KeyError for unknown keys, and State reads the status while the plugin is constructed
Settings.extend_default_settings({
    # Active from the start: installing it is choosing it, and the editor still opens in its classic mode
    'interactive_editor/status': PluginStatus.Active,
    'interactive_editor/interactive mode': False,          # Open the song editor in interactive mode
    'interactive_editor/geometry': QtCore.QByteArray(),    # The song editor's size in interactive mode
    # The lyrics/preview split. (Up to 0.2.x it was 'splitter'; renamed so that old splits do not hide the new layout)
    'interactive_editor/lyrics split': QtCore.QByteArray(),
    'interactive_editor/text size': 150,                  # The lyrics' text size, in percent of the form's
})


def is_supported(version):
    """
    Whether the plugin supports an OpenLP version.

    :param version: The version, such as '3.1.7'
    """
    match = re.match(r'(\d+)\.(\d+)\.(\d+)', version or '')
    if not match:
        return False
    major, minor, patch = (int(part) for part in match.groups())
    return (major, minor) == SUPPORTED_SERIES and patch >= FIRST_SUPPORTED_PATCH


def install_song_editor():
    """
    Make the Songs plugin create the interactive song editor instead of OpenLP's own.

    :return: Whether it will
    """
    version = get_version()['version']
    if not is_supported(version):
        log.warning('The interactive song editor does not support OpenLP %s: keeping the normal song editor', version)
        return False
    try:
        from openlp.plugins.songs.lib import mediaitem
        from .lib.editsongform import InteractiveEditSongForm
        # The name the Songs plugin creates its editor by
        if not issubclass(InteractiveEditSongForm, mediaitem.EditSongForm):
            log.warning('The song editor was already replaced: keeping that one')
            return False
        mediaitem.EditSongForm = InteractiveEditSongForm
    except Exception:
        log.exception('Could not install the interactive song editor: keeping the normal song editor')
        return False
    return True


class InteractiveEditorPlugin(Plugin):
    """
    Adds the interactive mode to the song editor.
    """
    def __init__(self):
        super().__init__('interactive_editor', version=__version__)
        self.weight = -4
        self.is_installed = install_song_editor()
        try:
            from .lib.icons import editor_icon
            self.icon_path = editor_icon('interactive_edit')
            self.icon = self.icon_path
        except Exception:
            log.exception('Could not load the plugin icon')
        # The State name must match the Registry key, which RegistryBase derives from the class name
        # (InteractiveEditorPlugin -> 'interactive_editor_plugin')
        State().add_service('interactive_editor', self.weight, is_plugin=True, requires='songs')
        State().update_pre_conditions('interactive_editor', self.check_pre_conditions())

    def check_pre_conditions(self):
        return self.is_installed

    @staticmethod
    def about():
        return translate('InteractiveEditorPlugin', '<strong>Interactive Song Editor</strong><br />Adds an '
                         'interactive mode to the song editor: all lyrics as text, next to a live preview of the '
                         'slides they make.')

    def set_plugin_text_strings(self):
        """
        The names OpenLP shows for the plugin.
        """
        name = translate('InteractiveEditorPlugin', 'Interactive Song Editor')
        self.text_strings[StringContent.Name] = {'singular': name, 'plural': name}
        self.text_strings[StringContent.VisibleName] = {'title': name}
