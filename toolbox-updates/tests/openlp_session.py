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
Delivers an update to a real OpenLP: from a server on this computer, through the plugin's window, to the next start.

    python toolbox-updates/tests/openlp_session.py [OpenLP.exe]

It uses the OpenLP checkout of the tests, or the installed OpenLP given, with its own temporary data folder and
settings, so it does not touch the installed plugins. OpenLP must not be running. It takes about 30 seconds.
Screenshots of the window are kept when SESSION_SCREENSHOTS names a folder.
"""
import functools
import http.server
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
from contextlib import closing
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / 'installer'))
import build_updates  # noqa: E402
from release_info import PLUGIN_FILES  # noqa: E402

NEW_VERSION = '99.0.0'
RELEASE = '2099.01.01'
TIME_LIMIT = 40
SETTINGS = """[core]
application%20version=3.1.7
has%20run%20wizard=true
show%20splash=false
update%20check=false
[advanced]
enable%20exit%20confirmation=false
[settings]
version=3
[songs]
status=1
[api]
update%20check=false
"""
# Loaded by OpenLP as if it were a plugin, so that it also works in an installed OpenLP
DRIVER = r'''
import json, os, sys, traceback
from pathlib import Path
from PyQt5 import QtCore, QtWidgets
from openlp.core.common.registry import Registry

sandbox = Path(os.environ['SESSION_SANDBOX'])
state = {'step': 0, 'said': {}}
timer = QtCore.QTimer()


def finish():
    (sandbox / 'said.json').write_text(json.dumps(state['said']))
    timer.stop()
    Registry().get('main_window').close()


def window():
    dialog = QtWidgets.QApplication.activeModalWidget()
    return dialog if dialog is not None and dialog.objectName() == 'ToolboxUpdatesDialog' else None


def row(dialog, title):
    items = [dialog.plugin_list.topLevelItem(i) for i in range(dialog.plugin_list.topLevelItemCount())]
    return next([item.text(i) for i in range(3)] for item in items if item.text(0) == title)


def drive():
    try:
        if not getattr(Registry().get('application'), 'is_event_loop_active', False):
            # OpenLP's own messages while it starts, such as about a missing media player
            message = QtWidgets.QApplication.activeModalWidget()
            if isinstance(message, QtWidgets.QMessageBox):
                state['said'].setdefault('messages', []).append(message.text())
                message.accept()
            return
        dialog = window()
        if state['step'] == 0:
            plugin = Registry().get('song_select_plugin')
            state['said']['running'] = plugin.version
            state['said']['new code'] = any(name.endswith('songselect.lib.brand_new') for name in sys.modules)
            if os.environ['SESSION_RUN'] == '2':
                Registry().get('toolbox_updates_plugin').check_action.trigger()
            state['step'] = 1
        elif state['step'] == 1 and dialog:
            state['said']['offered'] = row(dialog, 'SongSelect in Your Browser')
            dialog.grab().save(str(sandbox / ('offer%s.png' % os.environ['SESSION_RUN'])))
            state['step'] = 2
            if dialog.update_button.isVisible():
                dialog.update_button.click()
        elif state['step'] == 2 and dialog and not dialog.is_downloading:
            state['said']['after'] = row(dialog, 'SongSelect in Your Browser')
            state['said']['message'] = dialog.message_label.text()
            dialog.grab().save(str(sandbox / ('after%s.png' % os.environ['SESSION_RUN'])))
            state['step'] = 3
            dialog.close_button.click()
        elif state['step'] == 3 and not dialog:
            finish()
    except Exception:
        state['said']['error'] = traceback.format_exc()
        finish()


timer.timeout.connect(drive)
timer.start(200)
'''
results = []


def check(ok, what, found=''):
    results.append(bool(ok))
    print(('ok    ' if ok else f'FAIL  {found}  ') + what, flush=True)


def publish(folder):
    """A release with a newer SongSelect plugin"""
    source = folder / 'source'
    for plugin_file in PLUGIN_FILES:
        package = Path(plugin_file).parent
        shutil.copytree(REPO / package, source / package, ignore=shutil.ignore_patterns('__pycache__'))
    plugin = source / PLUGIN_FILES[0]
    code = re.sub("(?m)^__version__ = .*$", f"__version__ = '{NEW_VERSION}'\nfrom .lib import brand_new  # noqa",
                  plugin.read_text(encoding='utf-8'))
    plugin.write_text(code, encoding='utf-8')
    (plugin.parent / 'lib' / 'brand_new.py').write_text('')
    build_updates.REPO = source
    build_updates.build(RELEASE, folder / 'releases' / 'download' / RELEASE)
    shutil.copytree(folder / 'releases' / 'download' / RELEASE, folder / 'releases' / 'latest' / 'download')


def version_of(folder):
    code = (folder / 'songselectplugin.py').read_text(encoding='utf-8')
    return re.search("(?m)^__version__ = '(.*)'", code).group(1)


def run_openlp(command, env, sandbox, run):
    said = sandbox / 'said.json'
    said.unlink(missing_ok=True)
    openlp = subprocess.Popen([*command, '-p', '-P', str(sandbox / 'portable'), '-w', '-l', 'info'],
                              env=dict(env, SESSION_RUN=str(run)), cwd=sandbox)
    try:
        code = openlp.wait(TIME_LIMIT)
    except subprocess.TimeoutExpired:
        if sys.platform == 'win32':
            # With what it started: python.exe in a virtual environment starts another one
            subprocess.run(['taskkill', '/F', '/T', '/PID', str(openlp.pid)], capture_output=True)
        else:
            openlp.kill()
        raise SystemExit('Out of time: OpenLP is stuck') from None
    check(code == 0, f'run {run}: OpenLP closes normally', code)
    answer = json.loads(said.read_text())
    check('error' not in answer, f'run {run}: no errors', answer.get('error'))
    for message in answer.get('messages', []):
        print('      OpenLP said: ' + message.strip().splitlines()[0])
    return answer


def deliver(sandbox, command):
    for folder in ('portable/Data', 'portable/Other'):
        (sandbox / folder).mkdir(parents=True)
    (sandbox / 'portable' / 'Data' / 'OpenLP.ini').write_text(SETTINGS)
    contrib = sandbox / 'home' / 'openlp' / 'data' / 'contrib'
    for plugin_file in PLUGIN_FILES:
        package = (REPO / plugin_file).parent
        if package.name in ('songselect', 'toolboxupdates'):
            shutil.copytree(package, contrib / 'plugins' / package.name, ignore=shutil.ignore_patterns('__pycache__'))
    (contrib / 'plugins' / 'driver').mkdir()
    (contrib / 'plugins' / 'driver' / 'driverplugin.py').write_text(DRIVER)
    publish(sandbox / 'web')

    class Handler(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *_arguments):
            pass
    server = http.server.ThreadingHTTPServer(('127.0.0.1', 0),
                                             functools.partial(Handler, directory=str(sandbox / 'web')))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    env = dict(os.environ, SESSION_SANDBOX=str(sandbox), APPDATA=str(sandbox / 'home'),
               LOCALAPPDATA=str(sandbox / 'home'), NO_PROXY='127.0.0.1',
               OPENLP_TOOLBOX_RELEASES_URL=f'http://127.0.0.1:{server.server_port}/releases')
    installed = contrib / 'plugins' / 'songselect'
    old_version = version_of(installed)

    said = run_openlp(command, env, sandbox, 1)
    check(said['running'] == old_version, f'OpenLP starts with the old version, {old_version}', said)
    check(said['offered'][1:] == [old_version, NEW_VERSION], 'the update is offered by itself', said)
    check(said['after'][2].startswith(NEW_VERSION + ', when'), 'it is downloaded, for when OpenLP closes', said)
    check(version_of(installed) == NEW_VERSION, 'after closing, the new version is installed', version_of(installed))
    check(version_of(contrib / 'updates' / 'previous' / 'songselect') == old_version, 'the old version is kept')
    backups = list((sandbox / 'home' / 'openlp' / 'songsync-backups').glob('*/songs/songs.sqlite'))
    check(len(backups) == 1, 'the song database is backed up', backups)
    if backups:
        with closing(sqlite3.connect(backups[0])) as database:
            check(database.execute('PRAGMA integrity_check').fetchone() == ('ok',), 'the backup is whole')

    said = run_openlp(command, env, sandbox, 2)
    check(said['running'] == NEW_VERSION and said['new code'], 'OpenLP starts with the new version', said)
    check(said['offered'][1:] == [NEW_VERSION, 'Up to date'], 'nothing is offered any more', said)


def main():
    sandbox = Path(tempfile.mkdtemp(prefix='openlp-update-'))
    if len(sys.argv) > 1:
        command = [sys.argv[1]]
    else:
        openlp_src = Path(os.environ.get('OPENLP_SRC', REPO / '.openlp')).resolve()
        os.environ['PYTHONPATH'] = str(openlp_src)
        command = [sys.executable, '-W', 'ignore', '-c', 'from openlp.core.app import main; main()']
    try:
        deliver(sandbox, command)
    finally:
        if os.environ.get('SESSION_SCREENSHOTS'):
            for picture in [*sandbox.glob('*.png'), *sandbox.rglob('*.log')]:
                shutil.copy(picture, os.environ['SESSION_SCREENSHOTS'])
        shutil.rmtree(sandbox, ignore_errors=True)
    print(f'{sum(results)} of {len(results)} checks passed')
    return 0 if all(results) else 1


if __name__ == '__main__':
    sys.exit(main())
