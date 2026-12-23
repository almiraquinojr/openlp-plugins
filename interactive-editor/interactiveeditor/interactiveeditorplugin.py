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
Interactive Editor community plugin, for songs and custom slides.

OpenLP 3.1.x loads it from ``<data folder>/contrib/plugins/interactiveeditor/``, so it works with an official build
without rebuilding OpenLP. It uses relative imports so the folder can live anywhere the loader finds it.

OpenLP has no hook for changing its editors. Community plugins are loaded after the modules of the Songs and Custom
Slides plugins but before those create their editors, so this plugin puts its own forms in the place of OpenLP's
(:func:`install_editors`). An error here would stop OpenLP from starting, so when anything is not as expected OpenLP's
own editor is left in place.
"""
import importlib
import logging
import re

from PyQt5 import QtCore

from openlp.core.common.i18n import translate
from openlp.core.common.settings import Settings
from openlp.core.lib.plugin import Plugin, PluginStatus, StringContent
from openlp.core.state import State
from openlp.core.version import get_version

log = logging.getLogger(__name__)

__version__ = '0.3.0'

# The 3.1.x releases whose editors this plugin was written for: 3.1.7 and later
SUPPORTED_SERIES = (3, 1)
FIRST_SUPPORTED_PATCH = 7
# The arguments of install_editor() for each editor
EDITORS = (
    ('openlp.plugins.songs.lib.mediaitem', 'EditSongForm', '.lib.editsongform', 'InteractiveEditSongForm'),
    ('openlp.plugins.custom.lib.mediaitem', 'EditCustomForm', '.lib.editcustomform', 'InteractiveEditCustomForm'),
)

# Settings.value() raises KeyError for unknown keys, and State reads the status while the plugin is constructed
Settings.extend_default_settings({
    # Active from the start: installing it is choosing it, and the editors still open in their classic mode
    'interactive_editor/status': PluginStatus.Active,
    'interactive_editor/interactive mode': False,          # Open the song editor in interactive mode
    'interactive_editor/geometry': QtCore.QByteArray(),    # The song editor's size in interactive mode
    # The lyrics/preview split. (Up to 0.2.x it was 'splitter'; renamed so that old splits do not hide the new layout)
    'interactive_editor/lyrics split': QtCore.QByteArray(),
    # The same for the editor of custom slides
    'interactive_editor/custom interactive mode': False,
    'interactive_editor/custom geometry': QtCore.QByteArray(),
    'interactive_editor/custom split': QtCore.QByteArray(),
    'interactive_editor/text size': 150,                  # The text size in both editors, in percent of the form's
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


def install_editor(media_item_module, form_name, own_module, own_form_name):
    """
    Make one of OpenLP's plugins create this plugin's form instead of OpenLP's own.

    :param media_item_module: The module that creates the form
    :param form_name: The name it creates the form by
    :param own_module: This plugin's module with the form to use
    :param own_form_name: The name of that form
    :return: Whether it will
    """
    try:
        media_item = importlib.import_module(media_item_module)
        own_form = getattr(importlib.import_module(own_module, __package__), own_form_name)
        if not issubclass(own_form, getattr(media_item, form_name)):
            log.warning('%s was already replaced: keeping that one', form_name)
            return False
        setattr(media_item, form_name, own_form)
    except Exception:
        log.exception('Could not install %s: keeping the normal editor', own_form_name)
        return False
    return True


def install_editors():
    """
    Install the interactive editors of songs and custom slides. When one of them cannot be, the other still is.

    :return: Whether any was installed
    """
    version = get_version()['version']
    if not is_supported(version):
        log.warning('The interactive editor does not support OpenLP %s: keeping the normal editors', version)
        return False
    installed = [install_editor(*editor) for editor in EDITORS]
    return any(installed)


class InteractiveEditorPlugin(Plugin):
    """
    Adds the interactive mode to the editors of songs and custom slides.
    """
    def __init__(self):
        super().__init__('interactive_editor', version=__version__)
        self.weight = -4
        self.is_installed = install_editors()
        try:
            from .lib.icons import editor_icon
            self.icon_path = editor_icon('interactive_edit')
            self.icon = self.icon_path
        except Exception:
            log.exception('Could not load the plugin icon')
        # The State name must match the Registry key, which RegistryBase derives from the class name
        # (InteractiveEditorPlugin -> 'interactive_editor_plugin')
        # (It does not require 'songs': the editor of custom slides works without)
        State().add_service('interactive_editor', self.weight, is_plugin=True)
        State().update_pre_conditions('interactive_editor', self.check_pre_conditions())

    def check_pre_conditions(self):
        return self.is_installed

    @staticmethod
    def about():
        return translate('InteractiveEditorPlugin', '<strong>Interactive Editor</strong><br />Adds an interactive '
                         'mode to the editors of songs and custom slides: all text at once, next to a live preview of '
                         'the slides it makes.')

    def set_plugin_text_strings(self):
        """
        The names OpenLP shows for the plugin.
        """
        name = translate('InteractiveEditorPlugin', 'Interactive Editor')
        self.text_strings[StringContent.Name] = {'singular': name, 'plural': name}
        self.text_strings[StringContent.VisibleName] = {'title': name}
