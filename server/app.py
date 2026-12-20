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
A minimal SongSync test server implementing protocol v1 of the SongSync OpenLP plugin.

Songs are identified by a UUID the client assigns. Every stored change gets a new, increasing ``revision``
number, which clients use to fetch what changed since their last sync (``/api/songs/changes``) and to detect
conflicting edits (``base_revision`` on push). Each database gets a random ``server_id`` when it is created;
``/health`` reports it with the latest revision, so a client notices when the server it syncs with was reset or
replaced.

Outside local testing (``SONGSYNC_LOCAL_TESTING=1``) it refuses to start without a strong ``SONGSYNC_TOKEN``. On
the internet, run it behind an HTTPS reverse proxy (``compose.prod.yaml``): it speaks plain HTTP itself.
"""
import hmac
import html
import os
import sqlite3
import threading
import time
import uuid
from collections import defaultdict, deque
from datetime import datetime, timezone

from flask import Flask, Response, g, jsonify, request

DB_PATH = os.environ.get('SONGSYNC_DB', '/data/songsync.sqlite')
API_TOKEN = os.environ.get('SONGSYNC_TOKEN', '')
# '1' allows an empty or short token, for a server only reachable from this computer or the local network.
LOCAL_TESTING = os.environ.get('SONGSYNC_LOCAL_TESTING', '') == '1'
# 'off' hides the HTML overview page (404).
OVERVIEW_ENABLED = os.environ.get('SONGSYNC_OVERVIEW', 'on').lower() != 'off'
# A token of 32 random characters or more cannot be guessed by trying, even without rate limiting.
MIN_TOKEN_LENGTH = 32
# '1' when the server is reached only through a reverse proxy (compose.prod.yaml), which puts the client's address
# in X-Forwarded-For. Never set it when clients can reach the server directly: they could fake the header.
TRUST_PROXY = os.environ.get('SONGSYNC_TRUST_PROXY', '') == '1'
# The plugin pushes in batches of at most 4 MB.
MAX_BODY_BYTES = 10 * 1024 * 1024
# After this many requests with a wrong token from one address within the window, it is refused for the rest of it.
FAILED_AUTH_LIMIT = 20
FAILED_AUTH_WINDOW = 15 * 60
# Requests allowed from one address per window. A sync of a large library takes a few dozen.
REQUEST_LIMIT = 600
REQUEST_WINDOW = 60
DEFAULT_CHANGES_LIMIT = 200
MAX_CHANGES_LIMIT = 1000
PROTOCOL_VERSION = 1
# Optional parts of the protocol this server supports, listed by /health.
FEATURES = ['deletions']

SCHEMA = """
CREATE TABLE IF NOT EXISTS songs (
    uuid TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    last_modified TEXT,
    openlyrics TEXT NOT NULL,
    revision INTEGER NOT NULL UNIQUE,
    received_at TEXT NOT NULL,
    pushed_by TEXT,
    deleted INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS syncs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    received_at TEXT NOT NULL,
    instance TEXT,
    client TEXT,
    version TEXT,
    song_count INTEGER NOT NULL,
    created INTEGER NOT NULL,
    updated INTEGER NOT NULL,
    unchanged INTEGER NOT NULL,
    conflicts INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""

app = Flask(__name__)
app.config['MAX_CONTENT_LENGTH'] = MAX_BODY_BYTES


class RateLimiter(object):
    """Counts events per client address over a sliding window. Kept in memory, so a restart clears it."""
    def __init__(self):
        self.events = defaultdict(deque)
        self.lock = threading.Lock()
        self.last_prune = time.monotonic()

    def _recent(self, key, window, now):
        events = self.events[key]
        while events and events[0] <= now - window:
            events.popleft()
        return events

    def count(self, key, window):
        with self.lock:
            return len(self._recent(key, window, time.monotonic()))

    def add(self, key, window):
        """Record an event and return how many there were in the window, this one included."""
        now = time.monotonic()
        with self.lock:
            events = self._recent(key, window, now)
            events.append(now)
            if now - self.last_prune > window:
                # Forget addresses that have gone quiet, so many addresses cannot fill the memory.
                for other in [other for other, times in self.events.items() if times[-1] <= now - window]:
                    del self.events[other]
                self.last_prune = now
            return len(events)

    def clear(self, key):
        with self.lock:
            self.events.pop(key, None)


requests_seen = RateLimiter()
failed_auths = RateLimiter()


def client_address():
    if TRUST_PROXY:
        # The last address is the one the proxy added: the client as the proxy saw it.
        forwarded = request.headers.get('X-Forwarded-For', '').split(',')[-1].strip()
        if forwarded:
            return forwarded
    return request.remote_addr or ''


def too_many(message, retry_after):
    response = jsonify({'error': message})
    response.status_code = 429
    response.headers['Retry-After'] = str(retry_after)
    return response


@app.before_request
def limit_rate():
    address = client_address()
    if requests_seen.add(address, REQUEST_WINDOW) > REQUEST_LIMIT:
        return too_many('too many requests, try again in a minute', REQUEST_WINDOW)
    if request.path != '/health' and failed_auths.count(address, FAILED_AUTH_WINDOW) >= FAILED_AUTH_LIMIT:
        # Refused even with the right token, so guessing learns nothing until the window has passed.
        return too_many('too many attempts with a wrong API token, try again later', FAILED_AUTH_WINDOW)
    return None


@app.after_request
def count_failed_auth(response):
    """
    A request refused for a wrong token counts as a failed attempt; the right token clears them. Any other reply
    leaves the count alone: the plugin sends its token to /health too, which accepts any.
    """
    if 'Authorization' in request.headers and API_TOKEN:
        if is_authorised_in_browser():
            failed_auths.clear(client_address())
        elif response.status_code == 401:
            failed_auths.add(client_address(), FAILED_AUTH_WINDOW)
    return response


def connect():
    # isolation_level=None lets us issue BEGIN IMMEDIATE ourselves, so revision numbers are allocated
    # by one writer at a time.
    db = sqlite3.connect(DB_PATH, isolation_level=None)
    db.row_factory = sqlite3.Row
    return db


def get_db():
    if 'db' not in g:
        g.db = connect()
    return g.db


@app.teardown_appcontext
def close_db(_error):
    db = g.pop('db', None)
    if db is not None:
        db.close()


def init_db():
    os.makedirs(os.path.dirname(DB_PATH) or '.', exist_ok=True)
    db = connect()
    try:
        columns = {row['name'] for row in db.execute('PRAGMA table_info(songs)')}
        if columns and 'uuid' not in columns:
            # Data from protocol v0 (keyed by OpenLP's local id) cannot be mapped to UUIDs: start over.
            db.execute('DROP TABLE songs')
            db.execute('DROP TABLE IF EXISTS syncs')
            db.execute('DROP TABLE IF EXISTS meta')
        db.executescript(SCHEMA)
        # Columns added after the first release of this server.
        for table, column, declaration in (('songs', 'pushed_by', 'TEXT'), ('syncs', 'instance', 'TEXT'),
                                           ('songs', 'deleted', 'INTEGER NOT NULL DEFAULT 0')):
            if column not in {row['name'] for row in db.execute(f'PRAGMA table_info({table})')}:
                db.execute(f'ALTER TABLE {table} ADD COLUMN {column} {declaration}')
        # Created once per database. A new database (or deleted volume) gets a new id, which tells clients that
        # this server no longer has what they sent before.
        db.execute("INSERT OR IGNORE INTO meta (key, value) VALUES ('server_id', ?)", (str(uuid.uuid4()),))
        return db.execute("SELECT value FROM meta WHERE key = 'server_id'").fetchone()['value']
    finally:
        db.close()


def error(status, message):
    return jsonify({'error': message}), status


def check_token_config():
    """Refuse to start with no token, or one short enough to guess, unless set up for local testing."""
    if LOCAL_TESTING:
        return
    if not API_TOKEN:
        raise SystemExit('SONGSYNC_TOKEN is not set: without it anyone could read and change the songs. Set it to '
                         f'a random value of at least {MIN_TOKEN_LENGTH} characters, or set '
                         'SONGSYNC_LOCAL_TESTING=1 for a server that is not reachable from the internet.')
    if len(API_TOKEN) < MIN_TOKEN_LENGTH:
        raise SystemExit(f'SONGSYNC_TOKEN is shorter than {MIN_TOKEN_LENGTH} characters, short enough to guess. Use '
                         'a random value, such as the output of: openssl rand -base64 32')


def token_matches(token):
    return hmac.compare_digest(token.encode(), API_TOKEN.encode())


def is_authorised():
    if not API_TOKEN:
        return True
    header = request.headers.get('Authorization', '')
    scheme, _, token = header.partition(' ')
    return scheme.lower() == 'bearer' and token_matches(token)


def is_authorised_in_browser():
    """The API token as a bearer token, or as the password of a browser login (any user name)."""
    if is_authorised():
        return True
    auth = request.authorization
    return auth is not None and auth.type == 'basic' and token_matches(auth.password or '')


def normalise_uuid(value):
    """Return the canonical form of a UUID string, or None if it is not one."""
    if not isinstance(value, str):
        return None
    try:
        return str(uuid.UUID(value))
    except ValueError:
        return None


def validate_song(song):
    """Return an error message for an invalid song payload, or None."""
    if not isinstance(song, dict):
        return 'each song must be an object'
    if normalise_uuid(song.get('uuid')) is None:
        return 'uuid must be a UUID string'
    if song.get('deleted', False) not in (True, False):
        return 'deleted must be true or false'
    if song.get('deleted'):
        # A deletion needs no content: the server keeps the last version, so the song can be restored.
        if song.get('title') is not None and not isinstance(song['title'], str):
            return 'title must be a string'
    else:
        if not isinstance(song.get('title'), str):
            return 'title must be a string'
        if not isinstance(song.get('openlyrics'), str) or not song['openlyrics'].strip():
            return 'openlyrics must be a non-empty string'
    if song.get('last_modified') is not None and not isinstance(song['last_modified'], str):
        return 'last_modified must be a string or null'
    base = song.get('base_revision')
    if base is not None and (not isinstance(base, int) or isinstance(base, bool)):
        return 'base_revision must be an integer or null'
    return None


def current_cursor(db):
    return db.execute('SELECT COALESCE(MAX(revision), 0) FROM songs').fetchone()[0]


def song_json(row, with_lyrics=True):
    data = {'uuid': row['uuid'], 'title': row['title'], 'last_modified': row['last_modified'],
            'revision': row['revision'], 'pushed_by': row['pushed_by'], 'deleted': bool(row['deleted']),
            'received_at': row['received_at']}
    if with_lyrics:
        data['openlyrics'] = row['openlyrics']
    return data


@app.get('/health')
def health():
    db = get_db()
    return jsonify({'status': 'ok', 'protocol': PROTOCOL_VERSION, 'server_id': SERVER_ID,
                    'revision': current_cursor(db), 'features': FEATURES})


@app.post('/api/songs/sync')
def sync_songs():
    """
    Store pushed songs. Per song, the result is one of:

    * ``created``: the UUID was new.
    * ``updated``: ``base_revision`` matched the stored revision, so the client's edit was based on the latest
      server version and replaced it.
    * ``unchanged``: the stored song already has this exact content.
    * ``conflict``: someone else changed the song since ``base_revision``; nothing was stored. The client should
      pull the song and decide.

    A song with ``"deleted": true`` deletes the song: it is kept, marked deleted, under a new revision, so other
    clients learn of it and it can be restored by pushing it again against that revision.
    """
    if not is_authorised():
        return error(401, 'invalid or missing API token')
    body = request.get_json(silent=True)
    if not isinstance(body, dict) or not isinstance(body.get('songs'), list):
        return error(400, 'body must be a JSON object with a "songs" list')
    for index, song in enumerate(body['songs']):
        problem = validate_song(song)
        if problem:
            return error(400, f'songs[{index}]: {problem}')
    now = datetime.now(timezone.utc).isoformat(timespec='seconds')
    # The name of the computer that pushed, as set in its SongSync settings.
    instance = str(body.get('instance') or '')[:100] or None
    db = get_db()
    results = []
    counts = {'created': 0, 'updated': 0, 'unchanged': 0, 'conflict': 0}
    db.execute('BEGIN IMMEDIATE')
    try:
        next_revision = current_cursor(db) + 1
        for song in body['songs']:
            song_uuid = normalise_uuid(song['uuid'])
            row = db.execute('SELECT * FROM songs WHERE uuid = ?', (song_uuid,)).fetchone()
            deleting = song.get('deleted') is True
            if row is None:
                # A deletion of a song this server never had has nothing to record.
                status = 'unchanged' if deleting else 'created'
            elif deleting and row['deleted']:
                status = 'unchanged'
            elif (not deleting and not row['deleted'] and row['openlyrics'] == song['openlyrics'] and
                  row['title'] == song['title']):
                status = 'unchanged'
            elif song.get('base_revision') == row['revision']:
                status = 'updated'
            else:
                status = 'conflict'
            counts[status] += 1
            if status == 'updated' and deleting:
                revision = next_revision
                next_revision += 1
                db.execute('UPDATE songs SET deleted = 1, revision = ?, received_at = ?, pushed_by = ?, '
                           'last_modified = COALESCE(?, last_modified) WHERE uuid = ?',
                           (revision, now, instance, song.get('last_modified'), song_uuid))
            elif status in ('created', 'updated'):
                revision = next_revision
                next_revision += 1
                db.execute('INSERT INTO songs (uuid, title, last_modified, openlyrics, revision, received_at, '
                           'pushed_by) VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT(uuid) DO UPDATE SET '
                           'title = excluded.title, last_modified = excluded.last_modified, '
                           'openlyrics = excluded.openlyrics, revision = excluded.revision, '
                           'received_at = excluded.received_at, pushed_by = excluded.pushed_by, deleted = 0',
                           (song_uuid, song['title'], song.get('last_modified'), song['openlyrics'], revision,
                            now, instance))
            else:
                revision = row['revision'] if row is not None else None
            # The stored title, which names a deleted song for a client that no longer has it.
            stored_title = row['title'] if row is not None and (deleting or status == 'conflict') else \
                song.get('title')
            results.append({'uuid': song_uuid, 'status': status, 'revision': revision, 'title': stored_title})
        db.execute('INSERT INTO syncs (received_at, instance, client, version, song_count, created, updated, '
                   'unchanged, conflicts) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)',
                   (now, instance, str(body.get('client', ''))[:100], str(body.get('version', ''))[:50],
                    len(body['songs']), counts['created'], counts['updated'], counts['unchanged'], counts['conflict']))
        db.execute('COMMIT')
    except Exception:
        db.execute('ROLLBACK')
        raise
    return jsonify({'results': results, 'cursor': current_cursor(db), 'created': counts['created'],
                    'updated': counts['updated'], 'unchanged': counts['unchanged'],
                    'conflicts': counts['conflict']})


@app.get('/api/songs/changes')
def song_changes():
    """
    Songs whose revision is greater than ``since``, oldest first. Repeat with the returned ``cursor`` while
    ``more`` is true.
    """
    if not is_authorised():
        return error(401, 'invalid or missing API token')
    since = request.args.get('since', 0, type=int)
    limit = min(max(request.args.get('limit', DEFAULT_CHANGES_LIMIT, type=int), 1), MAX_CHANGES_LIMIT)
    # Clients that do not ask for deletions (they would import a deleted song as a new one) never see them.
    deleted = 'AND deleted = 0 ' if request.args.get('include_deleted') != '1' else ''
    rows = get_db().execute(f'SELECT * FROM songs WHERE revision > ? {deleted}ORDER BY revision LIMIT ?',
                            (since, limit + 1)).fetchall()
    more = len(rows) > limit
    rows = rows[:limit]
    cursor = rows[-1]['revision'] if rows else since
    return jsonify({'songs': [song_json(row) for row in rows], 'cursor': cursor, 'more': more})


@app.get('/api/songs')
def list_songs():
    if not is_authorised():
        return error(401, 'invalid or missing API token')
    rows = get_db().execute('SELECT * FROM songs ORDER BY title')
    return jsonify([song_json(row, with_lyrics=False) for row in rows])


@app.get('/api/songs/<song_uuid>')
def get_song(song_uuid):
    if not is_authorised():
        return error(401, 'invalid or missing API token')
    row = get_db().execute('SELECT openlyrics FROM songs WHERE uuid = ?', (normalise_uuid(song_uuid),)).fetchone()
    if row is None:
        return error(404, 'song not found')
    return Response(row['openlyrics'], mimetype='application/xml')


@app.get('/')
def index():
    if not OVERVIEW_ENABLED:
        return error(404, 'not found')
    if not is_authorised_in_browser():
        # Makes the browser ask for a login. The password is the API token; the user name is ignored.
        return Response('Log in with the SongSync API token as the password.', 401,
                        {'WWW-Authenticate': 'Basic realm="SongSync", charset="UTF-8"'}, mimetype='text/plain')
    db = get_db()
    songs = db.execute('SELECT * FROM songs ORDER BY title').fetchall()
    syncs = db.execute('SELECT * FROM syncs ORDER BY id DESC LIMIT 10').fetchall()
    song_rows = ''.join(
        f'<tr class="{"deleted" if row["deleted"] else ""}"><td>{html.escape(row["title"])}'
        f'{" <em>(deleted)</em>" if row["deleted"] else ""}</td><td><code>{row["uuid"]}</code></td>'
        f'<td>{row["revision"]}</td>'
        f'<td>{html.escape(row["last_modified"] or "")}</td><td>{html.escape(row["pushed_by"] or "")}</td>'
        f'<td>{html.escape(row["received_at"])}</td></tr>'
        for row in songs) or '<tr><td colspan="6">No songs yet.</td></tr>'
    sync_rows = ''.join(
        f'<tr><td>{html.escape(row["received_at"])}</td><td>{html.escape(row["instance"] or "")}</td>'
        f'<td>{html.escape(row["client"] or "")} '
        f'{html.escape(row["version"] or "")}</td><td>{row["song_count"]}</td><td>{row["created"]}</td>'
        f'<td>{row["updated"]}</td><td>{row["unchanged"]}</td><td>{row["conflicts"]}</td></tr>'
        for row in syncs) or '<tr><td colspan="8">No syncs yet.</td></tr>'
    page = f"""<!DOCTYPE html>
<html><head><meta charset="utf-8"><title>SongSync test server</title>
<style>body{{font-family:system-ui,sans-serif;margin:2rem;}}table{{border-collapse:collapse;margin-bottom:2rem;}}
td,th{{border:1px solid #ccc;padding:.3rem .6rem;text-align:left;}}th{{background:#f3f3f3;}}
tr.deleted td{{color:#666;}}</style></head>
<body><h1>SongSync test server</h1>
<p>Protocol v{PROTOCOL_VERSION} &middot; latest revision {current_cursor(db)}</p>
<h2>Songs ({len(songs)})</h2>
<table><tr><th>Title</th><th>UUID</th><th>Revision</th><th>Last modified</th><th>Pushed by</th><th>Received</th>
</tr>
{song_rows}</table>
<h2>Recent pushes</h2>
<table><tr><th>Received</th><th>From</th><th>Client</th><th>Songs</th><th>Created</th><th>Updated</th><th>Unchanged</th>
<th>Conflicts</th></tr>{sync_rows}</table></body></html>"""
    return Response(page, mimetype='text/html')


check_token_config()
SERVER_ID = init_db()
