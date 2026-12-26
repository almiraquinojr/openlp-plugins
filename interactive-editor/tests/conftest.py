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
Test fixtures for the interactive song editor plugin.

The tests run against OpenLP's own code: the OpenLP 3.1.x checkout in ``.openlp`` at the root, or the one named by the
``OPENLP_SRC`` environment variable. The fixtures below are trimmed copies of the ones in OpenLP's
``tests/conftest.py``.
"""
import os
import sys
from pathlib import Path
from tempfile import mkstemp

import pytest

REPO = Path(__file__).resolve().parents[2]
openlp_src = Path(os.environ.get('OPENLP_SRC', REPO / '.openlp'))
if not (openlp_src / 'openlp' / '__init__.py').is_file():
    raise pytest.UsageError(f'OpenLP source not found at {openlp_src}. See "Development" in README.md.')
# Appended, not prepended, so the checkout's own top-level packages cannot shadow this repository's.
sys.path.append(str(openlp_src))

from PyQt5 import QtCore, QtWidgets  # noqa: E402

from openlp.core.app import OpenLP  # noqa: E402
from openlp.core.common.applocation import AppLocation  # noqa: E402
from openlp.core.common.registry import Registry  # noqa: E402
from openlp.core.common.settings import Settings  # noqa: E402
from openlp.core.display.screens import ScreenList  # noqa: E402
from openlp.core.state import State  # noqa: E402


@pytest.fixture
def qapp(qtbot):
    """An OpenLP application instance (pytest-qt's qtbot makes sure a QApplication exists)."""
    app = OpenLP()
    yield app
    del app


@pytest.fixture
def registry():
    """A fresh Registry."""
    yield Registry.create()
    Registry._instances = {}


@pytest.fixture
def data_folder(tmp_path, monkeypatch):
    """A temporary data folder, so that no test touches the one of an installed OpenLP."""
    folder = tmp_path / 'data'
    folder.mkdir()
    monkeypatch.setattr(AppLocation, 'get_data_path', staticmethod(lambda: folder))
    return folder


@pytest.fixture
def settings(qapp, registry, data_folder):
    """A real Settings instance backed by a temporary ini file."""
    fd, ini_file = mkstemp('.ini')
    Settings.set_filename(ini_file)
    Settings().setDefaultFormat(QtCore.QSettings.Format.IniFormat)
    sets = Settings()
    sets.init_default_shortcuts()
    sets.extend_default_settings({'interactive_editor/background colours': [], 'interactive_editor/slide view': 'all'})
    sets.setValue('themes/global theme', 'my_theme')
    registry.register('settings', sets)
    registry.register('settings_thread', sets)
    registry.register('application', qapp)
    qapp.settings = sets
    # Themes take their size from the screen
    ScreenList.create(QtWidgets.QApplication.instance())
    yield sets
    ScreenList._instances = {}
    del sets
    registry.remove('settings')
    registry.remove('settings_thread')
    os.close(fd)
    os.unlink(Settings().fileName())


@pytest.fixture
def state():
    """A fresh State."""
    yield State().load_settings()
    State._instances = {}
