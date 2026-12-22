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
Tests for installing the interactive song editor into OpenLP.
"""
from unittest.mock import patch

import pytest

from interactiveeditor import interactiveeditorplugin
from interactiveeditor.interactiveeditorplugin import InteractiveEditorPlugin, install_song_editor, is_supported
from openlp.core.lib.plugin import PluginStatus
from openlp.plugins.songs.lib import mediaitem


@pytest.fixture
def original_form():
    """OpenLP's own song form, put back after the test"""
    original = mediaitem.EditSongForm
    yield original
    mediaitem.EditSongForm = original


def _version(version):
    return patch.object(interactiveeditorplugin, 'get_version', return_value={'version': version})


@pytest.mark.parametrize('version, supported', [
    ('3.1.7', True), ('3.1.8', True), ('3.1.12.dev3', True), ('3.1.6', False), ('3.0.2', False), ('3.2.0', False),
    ('4.0', False), ('4.0.0', False), ('', False), (None, False)])
def test_is_supported(version, supported):
    assert is_supported(version) is supported


def test_plugin_replaces_the_song_form(settings, state, original_form):
    """On a supported version the Songs plugin will create the interactive form, and the plugin is active"""
    with _version('3.1.7'):
        plugin = InteractiveEditorPlugin()
    assert mediaitem.EditSongForm.__name__ == 'InteractiveEditSongForm'
    assert issubclass(mediaitem.EditSongForm, original_form)
    assert plugin.status == PluginStatus.Active
    assert plugin.about() and plugin.name_strings['singular'] == 'Interactive Song Editor'


def test_unsupported_version(settings, state, original_form):
    """On another version OpenLP's form stays, and the plugin is disabled"""
    with _version('4.0.0'):
        plugin = InteractiveEditorPlugin()
    assert mediaitem.EditSongForm is original_form
    assert plugin.status == PluginStatus.Disabled


def test_already_replaced_form(original_form):
    """A form another plugin put in place is not replaced"""
    other = type('OtherForm', (original_form,), {})
    mediaitem.EditSongForm = other
    with _version('3.1.7'):
        assert install_song_editor() is False
    assert mediaitem.EditSongForm is other
