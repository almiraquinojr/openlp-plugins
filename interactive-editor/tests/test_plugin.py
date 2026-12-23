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
Tests for installing the interactive editors into OpenLP.
"""
from unittest.mock import patch

import pytest

from interactiveeditor import interactiveeditorplugin
from interactiveeditor.interactiveeditorplugin import InteractiveEditorPlugin, install_editors, is_supported
from openlp.core.lib.plugin import PluginStatus
from openlp.plugins.custom.lib import mediaitem as custom_mediaitem
from openlp.plugins.songs.lib import mediaitem


@pytest.fixture
def original_form():
    """OpenLP's own song form. It and the custom slides form are put back after the test"""
    original, original_custom = mediaitem.EditSongForm, custom_mediaitem.EditCustomForm
    yield original
    mediaitem.EditSongForm, custom_mediaitem.EditCustomForm = original, original_custom


def _version(version):
    return patch.object(interactiveeditorplugin, 'get_version', return_value={'version': version})


@pytest.mark.parametrize('version, supported', [
    ('3.1.7', True), ('3.1.8', True), ('3.1.12.dev3', True), ('3.1.6', False), ('3.0.2', False), ('3.2.0', False),
    ('4.0', False), ('4.0.0', False), ('', False), (None, False)])
def test_is_supported(version, supported):
    assert is_supported(version) is supported


def test_plugin_replaces_the_forms(settings, state, original_form):
    """On a supported version OpenLP will create the interactive forms, and the plugin is active"""
    with _version('3.1.7'):
        plugin = InteractiveEditorPlugin()
    assert mediaitem.EditSongForm.__name__ == 'InteractiveEditSongForm'
    assert issubclass(mediaitem.EditSongForm, original_form)
    assert custom_mediaitem.EditCustomForm.__name__ == 'InteractiveEditCustomForm'
    assert plugin.status == PluginStatus.Active
    assert plugin.about() and plugin.name_strings['singular'] == 'Interactive Editor'


def test_unsupported_version(settings, state, original_form):
    """On another version OpenLP's form stays, and the plugin is disabled"""
    with _version('4.0.0'):
        plugin = InteractiveEditorPlugin()
    assert mediaitem.EditSongForm is original_form
    assert plugin.status == PluginStatus.Disabled


def test_already_replaced_form(settings, state, original_form):
    """A form another plugin put in place is not replaced, and the other one still is"""
    other = type('OtherForm', (original_form,), {})
    mediaitem.EditSongForm = other
    with _version('3.1.7'):
        plugin = InteractiveEditorPlugin()
    assert mediaitem.EditSongForm is other
    assert custom_mediaitem.EditCustomForm.__name__ == 'InteractiveEditCustomForm'
    assert plugin.status == PluginStatus.Active


def test_failing_import(original_form):
    """An error while installing leaves OpenLP's own forms"""
    original_custom = custom_mediaitem.EditCustomForm
    with _version('3.1.7'), patch.object(interactiveeditorplugin.importlib, 'import_module', side_effect=ImportError):
        assert install_editors() is False
    assert mediaitem.EditSongForm is original_form and custom_mediaitem.EditCustomForm is original_custom
