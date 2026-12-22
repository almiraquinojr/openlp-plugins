# -*- coding: utf-8 -*-

##########################################################################
# OpenLP - Open Source Lyrics Projection                                 #
# ---------------------------------------------------------------------- #
# Copyright (c) 2008-2024 OpenLP Developers                              #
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
Test fixtures for the SongSync plugin.

The tests run against OpenLP's own code. If ``openlp`` is not importable, the OpenLP 3.1.x checkout named by
the ``OPENLP_SRC`` environment variable (default: an ``openlp`` folder next to this repository) is used.
The fixtures below are trimmed copies of the ones in OpenLP's ``tests/conftest.py``.
"""
import os
import shutil
import sys
from pathlib import Path
from tempfile import mkdtemp, mkstemp

import pytest

try:
    import openlp  # noqa: F401
except ImportError:
    openlp_src = Path(os.environ.get('OPENLP_SRC', Path(__file__).resolve().parents[2] / 'openlp'))
    if not (openlp_src / 'openlp' / '__init__.py').is_file():
        raise pytest.UsageError(f'OpenLP source not found at {openlp_src}. Set OPENLP_SRC to an OpenLP 3.1.x '
                                'checkout.')
    # Appended, not prepended, so the checkout's own top-level packages cannot shadow this repository's.
    sys.path.append(str(openlp_src))

from PyQt5 import QtCore  # noqa: E402

from openlp.core.app import OpenLP  # noqa: E402
from openlp.core.common.registry import Registry  # noqa: E402
from openlp.core.common.settings import Settings  # noqa: E402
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
def settings(qapp, registry):
    """A real Settings instance backed by a temporary ini file."""
    fd, ini_file = mkstemp('.ini')
    Settings.set_filename(ini_file)
    Settings().setDefaultFormat(QtCore.QSettings.Format.IniFormat)
    sets = Settings()
    sets.init_default_shortcuts()
    registry.register('settings', sets)
    registry.register('settings_thread', sets)
    registry.register('application', qapp)
    qapp.settings = sets
    yield sets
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


@pytest.fixture
def temp_folder():
    """A temporary folder, removed after the test."""
    t_folder = mkdtemp(prefix='songsync_')
    yield t_folder
    shutil.rmtree(t_folder, ignore_errors=True)
