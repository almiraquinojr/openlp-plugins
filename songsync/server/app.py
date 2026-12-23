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

Each computer can also sync with a token of its own, which can be revoked on its own. They are made and revoked
on the admin pages (``/admin``, signed in with ``SONGSYNC_ADMIN_PASSWORD``) or from the command line:
``python app.py token add|list|revoke``. Only a SHA-256 hash of each is stored.
"""
import hashlib
import hmac
import html
import os
import secrets
import sqlite3
import sys
import threading
import time
import uuid
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone

from flask import Flask, Response, g, jsonify, redirect, request, session

import lyricsdiff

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
# The password of the admin pages, where computer tokens are made and revoked. Empty: no admin pages.
ADMIN_PASSWORD = os.environ.get('SONGSYNC_ADMIN_PASSWORD', '')
ADMIN_ENABLED = bool(ADMIN_PASSWORD)
# Long enough that 20 tries per 15 minutes per address never find it.
MIN_ADMIN_PASSWORD_LENGTH = 16
# An admin who does nothing for this long is signed out.
ADMIN_IDLE_TIMEOUT = 30 * 60
# 'off' stops SONGSYNC_TOKEN from syncing, once every computer has a token of its own.
SHARED_TOKEN_SYNC = os.environ.get('SONGSYNC_SHARED_TOKEN_SYNC', 'on').lower() != 'off'
# Computer tokens start with this, so one is easy to tell from the shared token.
TOKEN_PREFIX = 'ss_'
MAX_COMPUTER_NAME = 60
# A token's "last used" time is written at most this often, not on every request.
LAST_USED_EVERY = 60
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
CREATE TABLE IF NOT EXISTS tokens (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    token_hash TEXT NOT NULL UNIQUE,
    created_at TEXT NOT NULL,
    last_used_at TEXT,
    revoked_at TEXT
);
-- What each push did to each song, with the versions before and after. Conflicts keep no version: nothing was stored.
CREATE TABLE IF NOT EXISTS song_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    sync_id INTEGER NOT NULL,
    song_uuid TEXT NOT NULL,
    action TEXT NOT NULL,
    title TEXT NOT NULL,
    old_title TEXT,
    old_openlyrics TEXT,
    new_openlyrics TEXT
);
CREATE INDEX IF NOT EXISTS song_history_sync ON song_history (sync_id);
CREATE UNIQUE INDEX IF NOT EXISTS tokens_active_name ON tokens (name COLLATE NOCASE) WHERE revoked_at IS NULL;
"""

app = Flask(__name__)
app.config.update(
    MAX_CONTENT_LENGTH=MAX_BODY_BYTES,
    # The admin sign-in cookie: never readable by scripts, never sent by requests that start on another site, and
    # only over HTTPS (local testing serves plain HTTP).
    SESSION_COOKIE_NAME='songsync_admin',
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE='Strict',
    SESSION_COOKIE_SECURE=not LOCAL_TESTING,
)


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
    leaves the count alone: the plugin sends its token to /health too, which accepts any. Admin sign-ins count
    their own failures.
    """
    if 'Authorization' in request.headers:
        if g.get('token_accepted'):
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
                                           ('songs', 'deleted', 'INTEGER NOT NULL DEFAULT 0'),
                                           ('syncs', 'token_name', 'TEXT')):
            if column not in {row['name'] for row in db.execute(f'PRAGMA table_info({table})')}:
                db.execute(f'ALTER TABLE {table} ADD COLUMN {column} {declaration}')
        # Created once per database. A new database (or deleted volume) gets a new id, which tells clients that
        # this server no longer has what they sent before.
        db.execute("INSERT OR IGNORE INTO meta (key, value) VALUES ('server_id', ?)", (str(uuid.uuid4()),))
        # Signs the admin sign-in cookie, together with the admin password (see admin_secret_key).
        db.execute("INSERT OR IGNORE INTO meta (key, value) VALUES ('session_secret', ?)", (secrets.token_hex(32),))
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
    if ADMIN_PASSWORD and len(ADMIN_PASSWORD) < MIN_ADMIN_PASSWORD_LENGTH:
        raise SystemExit(f'SONGSYNC_ADMIN_PASSWORD is shorter than {MIN_ADMIN_PASSWORD_LENGTH} characters. Use a '
                         'random value, such as the output of: openssl rand -base64 24')
    if ADMIN_PASSWORD and hmac.compare_digest(ADMIN_PASSWORD.encode(), API_TOKEN.encode()):
        raise SystemExit('SONGSYNC_ADMIN_PASSWORD is the same as SONGSYNC_TOKEN: every computer could then make and '
                         'revoke tokens. Give the admin pages a password of their own.')


def now_utc():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def token_matches(token):
    return hmac.compare_digest(token.encode(), API_TOKEN.encode())


def hash_token(token):
    # Computer tokens are 256 random bits, so a plain hash cannot be reversed by guessing.
    return hashlib.sha256(token.encode()).hexdigest()


def clean_computer_name(name):
    """Return the name with its spaces tidied, or raise ValueError saying what is wrong with it."""
    name = ' '.join(str(name or '').split())
    if not name:
        raise ValueError('Enter a name for the computer.')
    if len(name) > MAX_COMPUTER_NAME:
        raise ValueError(f'Use a name of at most {MAX_COMPUTER_NAME} characters.')
    if not name.isprintable():
        raise ValueError('Use letters, numbers, spaces and punctuation only.')
    return name


def add_computer_token(db, name):
    """Make a token for a computer and return (name, token). Only its hash is kept, so it can't be shown again."""
    name = clean_computer_name(name)
    token = TOKEN_PREFIX + secrets.token_urlsafe(32)
    try:
        db.execute('INSERT INTO tokens (name, token_hash, created_at) VALUES (?, ?, ?)',
                   (name, hash_token(token), now_utc()))
    except sqlite3.IntegrityError:
        raise ValueError(f'"{name}" already has a token. Revoke it first, or use another name.')
    return name, token


def computer_tokens(db):
    """Every token, active ones first, by name."""
    return db.execute('SELECT * FROM tokens ORDER BY revoked_at IS NOT NULL, name COLLATE NOCASE, id').fetchall()


def revoke_computer_token(db, token_id):
    """Revoke a token by its id. Return its name, or None when there is no such active token."""
    row = db.execute('SELECT name FROM tokens WHERE id = ? AND revoked_at IS NULL', (token_id,)).fetchone()
    if row is None:
        return None
    db.execute('UPDATE tokens SET revoked_at = ? WHERE id = ? AND revoked_at IS NULL', (now_utc(), token_id))
    return row['name']


def find_computer_token(db, token):
    """The active token row for a computer token, or None."""
    if not token.startswith(TOKEN_PREFIX):
        return None
    return db.execute('SELECT * FROM tokens WHERE token_hash = ? AND revoked_at IS NULL',
                      (hash_token(token),)).fetchone()


def mark_used(db, row):
    """Record when a computer token was last used, at most once a minute."""
    now = now_utc()
    earlier = (datetime.now(timezone.utc) - timedelta(seconds=LAST_USED_EVERY)).isoformat(timespec='seconds')
    if row['last_used_at'] is None or row['last_used_at'] < earlier:
        db.execute('UPDATE tokens SET last_used_at = ? WHERE id = ?', (now, row['id']))


def mark_shared_token_used(db):
    now = now_utc()
    earlier = (datetime.now(timezone.utc) - timedelta(seconds=LAST_USED_EVERY)).isoformat(timespec='seconds')
    db.execute("INSERT INTO meta (key, value) VALUES ('shared_token_last_used', ?) ON CONFLICT(key) DO UPDATE SET "
               "value = excluded.value WHERE meta.value < ?", (now, earlier))


def is_authorised():
    """
    A request may use the API with the shared token (while SONGSYNC_SHARED_TOKEN_SYNC is on) or an active computer
    token. ``g.computer`` is then the computer token's name, or None for the shared token.
    """
    g.computer = None
    if not API_TOKEN and SHARED_TOKEN_SYNC:
        # Local testing with no token at all.
        return True
    scheme, _, token = request.headers.get('Authorization', '').partition(' ')
    token = token.strip()
    if scheme.lower() != 'bearer' or not token:
        return False
    db = get_db()
    if SHARED_TOKEN_SYNC and API_TOKEN and token_matches(token):
        g.token_accepted = True
        mark_shared_token_used(db)
        return True
    row = find_computer_token(db, token)
    if row is None:
        return False
    g.token_accepted = True
    g.computer = row['name']
    mark_used(db, row)
    return True


def is_authorised_in_browser():
    """
    Without admin pages: the shared token as a bearer token, or as the password of a browser login (any user
    name).
    """
    if not API_TOKEN:
        return True
    auth = request.authorization
    if auth is not None and auth.type == 'basic':
        token = auth.password or ''
    else:
        scheme, _, token = request.headers.get('Authorization', '').partition(' ')
        token = token.strip() if scheme.lower() == 'bearer' else ''
    if token and token_matches(token):
        g.token_accepted = True
        return True
    return False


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


def history_entry(status, row, song, song_uuid, title):
    """
    The song_history values, after sync_id, for a pushed song that was stored or refused. ``row`` is the song as it
    was stored before the push, or None.
    """
    if status == 'conflict':
        return song_uuid, 'conflict', title, None, None, None
    if status == 'created':
        return song_uuid, 'added', title, None, None, song['openlyrics']
    if song.get('deleted'):
        return song_uuid, 'deleted', title, row['title'], row['openlyrics'], None
    action = 'restored' if row['deleted'] else 'edited'
    return song_uuid, action, title, row['title'], row['openlyrics'], song['openlyrics']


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
    history = []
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
            if status != 'unchanged':
                history.append(history_entry(status, row, song, song_uuid, stored_title))
        sync_id = db.execute(
            'INSERT INTO syncs (received_at, instance, client, version, song_count, created, updated, unchanged, '
            'conflicts, token_name) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)',
            (now, instance, str(body.get('client', ''))[:100], str(body.get('version', ''))[:50], len(body['songs']),
             counts['created'], counts['updated'], counts['unchanged'], counts['conflict'], g.computer)).lastrowid
        db.executemany('INSERT INTO song_history (sync_id, song_uuid, action, title, old_title, old_openlyrics, '
                       'new_openlyrics) VALUES (?, ?, ?, ?, ?, ?, ?)', [(sync_id, *entry) for entry in history])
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


PAGE_CSS = """
:root{color-scheme:light dark;--fg:#1f1f1f;--muted:#5e5e5e;--line:#d9d9d9;--bg:#f6f6f4;--card:#fff;--accent:#1f1f1f;
--on-accent:#fff;--danger:#a32d2d;--ok-bg:#eaf3de;--ok:#27500a;--warn-bg:#faeeda;--warn:#633806;--soft:#efefef;
--info-bg:#e6f1fb;--info:#0c447c;--bad-bg:#fcebeb;--bad:#791f1f}
@media (prefers-color-scheme:dark){:root{--fg:#ececec;--muted:#a8a8a8;--line:#3a3a3a;--bg:#161616;--card:#1f1f1f;
--accent:#ececec;--on-accent:#161616;--danger:#f09595;--ok-bg:#27500a;--ok:#c0dd97;--warn-bg:#633806;--warn:#fac775;
--soft:#2c2c2c;--info-bg:#0c447c;--info:#b5d4f4;--bad-bg:#791f1f;--bad:#f7c1c1}}
*{box-sizing:border-box}body{margin:0;font:15px/1.5 system-ui,sans-serif;color:var(--fg);background:var(--bg)}
header{display:flex;align-items:center;gap:1rem;padding:.8rem 1.5rem;border-bottom:1px solid var(--line);
background:var(--card)}header strong{font-weight:600;margin-right:auto}
nav{display:flex;align-items:center;gap:1rem}nav form{margin:0}nav a[aria-current]{font-weight:600;text-decoration:none}
.pager{margin-top:1rem}
main{max-width:1200px;margin:1.5rem auto;padding:0 1.5rem}
a{color:inherit}h1{font-size:1.35rem;font-weight:600;margin:0 0 .25rem}h2{font-size:1.1rem;font-weight:600}
.card{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:1.25rem 1.5rem;
margin-bottom:1.25rem}.narrow{max-width:420px;margin:3rem auto}
.muted{color:var(--muted)}.small{font-size:.85rem}
label{display:block;font-size:.9rem;color:var(--muted);margin:.75rem 0 .25rem}
input[type=text],input[type=password]{width:100%;padding:.55rem .7rem;font:inherit;color:inherit;
background:var(--card);border:1px solid var(--line);border-radius:8px}
button,.button{display:inline-block;padding:.5rem .9rem;font:inherit;color:inherit;background:transparent;
border:1px solid var(--line);border-radius:8px;cursor:pointer;text-decoration:none}
.primary{background:var(--accent);color:var(--on-accent);border-color:var(--accent)}
.danger{color:var(--danger)}button.danger-fill{background:var(--danger);color:var(--card);border-color:var(--danger)}
button.link{border:0;padding:0;text-decoration:underline}
form.add{display:flex;gap:.5rem;align-items:flex-start;margin-top:1rem}form.add div{flex:1}form.add input{margin:0}
.narrow form button.primary{width:100%;margin-top:1rem}
.metrics{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:.75rem;margin:1rem 0}
.metric{background:var(--soft);border-radius:8px;padding:.6rem .8rem}.metric span{display:block;font-size:.85rem;
color:var(--muted)}.metric b{font-size:1.3rem;font-weight:600}
.notice{background:var(--warn-bg);color:var(--warn);border-radius:8px;padding:.6rem .8rem;margin:0 0 1rem}
.error{color:var(--danger)}
table{width:100%;border-collapse:collapse;font-size:.92rem}th,td{text-align:left;padding:.55rem .4rem;
border-bottom:1px solid var(--line);vertical-align:top}th{font-weight:600;color:var(--muted)}
.pill{font-size:.8rem;padding:.1rem .55rem;border-radius:6px;background:var(--soft);color:var(--muted)}
.pill.ok{background:var(--ok-bg);color:var(--ok)}tr.deleted td{color:var(--muted)}
.token{display:flex;gap:.5rem;align-items:center;background:var(--soft);border-radius:8px;padding:.6rem .8rem;
margin:1rem 0}.token code{flex:1;word-break:break-all;font-size:.95rem}
.actions{display:flex;gap:.5rem;justify-content:flex-end;margin-top:1rem}.actions form{margin:0}
.pill.edit{background:var(--info-bg);color:var(--info)}.pill.bad{background:var(--bad-bg);color:var(--bad)}
.pill.warn{background:var(--warn-bg);color:var(--warn)}
.push{border-top:1px solid var(--line)}.push:last-of-type{border-bottom:1px solid var(--line)}
summary{cursor:pointer;padding:.7rem 0;overflow-wrap:anywhere}.push>div{padding:0 0 .8rem 1.1rem}.push p{margin:.2rem 0}
.song{display:flex;flex-wrap:wrap;gap:.15rem .6rem;align-items:baseline;padding:.4rem 0;overflow-wrap:anywhere}
summary.song::before{content:"\\25B8";color:var(--muted)}details[open]>summary.song::before{content:"\\25BE"}
summary.song{list-style:none}summary.song::-webkit-details-marker{display:none}
.edits{border-left:2px solid var(--line);margin:.1rem 0 .6rem .3rem;padding-left:.9rem;overflow-wrap:anywhere}
.edits p{margin:.15rem 0}
del{background:var(--bad-bg);color:var(--bad)}ins{background:var(--ok-bg);color:var(--ok);text-decoration:none}
@media (max-width:640px){
header{flex-wrap:wrap;gap:0 1rem;padding:.5rem 1rem}nav{flex-wrap:wrap;gap:0 1.25rem}
nav a,nav button.link{display:inline-flex;align-items:center;min-height:44px}
main{margin:.75rem auto;padding:0 .75rem}.card{padding:1rem}.narrow{margin:.75rem auto}
button:not(.link),.button{min-height:44px}input[type=text],input[type=password]{font-size:16px;min-height:44px}
.metrics{grid-template-columns:repeat(2,minmax(0,1fr))}
form.add{flex-direction:column;align-items:stretch}form.add .spacer{display:none}form.add button{width:100%}
.token{flex-direction:column;align-items:stretch}.pager .button{flex:1;text-align:center}.pager{display:flex;gap:.5rem}
.actions>*{flex:1;text-align:center}.actions button{width:100%}
table,tbody,tr,td{display:block}tr.head,td.wide{display:none}tr{padding:.6rem 0;border-bottom:1px solid var(--line)}
td{border:0;padding:.1rem 0;overflow-wrap:anywhere}td:empty{display:none}td.name{font-weight:600}
td[data-label]::before{content:attr(data-label) ": ";color:var(--muted)}
td a.danger{display:inline-flex;align-items:center;min-height:44px}
.push>div{padding-left:.25rem}summary{padding:.8rem 0}.song{padding:.65rem 0}
}
"""

PAGE_JS = """
document.querySelectorAll('[data-copy]').forEach(function (button) {
  button.addEventListener('click', function () {
    var element = document.getElementById(button.getAttribute('data-copy'));
    function selectIt() {
      var range = document.createRange();
      range.selectNodeContents(element);
      var selection = window.getSelection();
      selection.removeAllRanges();
      selection.addRange(range);
    }
    function copied() { button.textContent = 'Copied'; }
    function fallBack() {
      // The browser refused the clipboard: copy the selection the old way, or leave it selected for Ctrl+C.
      selectIt();
      var ok = false;
      try { ok = document.execCommand('copy'); } catch (e) { ok = false; }
      button.textContent = ok ? 'Copied' : 'Press Ctrl+C';
    }
    if (navigator.clipboard && window.isSecureContext) {
      navigator.clipboard.writeText(element.textContent).then(copied, fallBack);
    } else {
      fallBack();
    }
  });
});
"""


def short_time(value):
    if not value:
        return 'Never'
    try:
        return datetime.fromisoformat(value).astimezone(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')
    except ValueError:
        return value


# The pages that may be open without the admin pages, by their function's name.
OVERVIEW_ENDPOINTS = ('songs_page', 'changes_page', 'push_page')


def html_page(title, body, status=200, signed_in=False):
    """
    A page with a strict content policy: only its own style and script run, and no other site may show it in a
    frame. Never cached, as it may show a token.
    """
    nonce = secrets.token_urlsafe(16)
    links = []
    if OVERVIEW_ENABLED and (signed_in or (not ADMIN_ENABLED and request.endpoint in OVERVIEW_ENDPOINTS)):
        links += [('/', 'Songs'), ('/changes', 'Changes')]
    if signed_in:
        links.append(('/admin', 'Computers'))
    current = ' aria-current="page"'
    nav = ''.join(f'<a href="{path}"{current if request.path == path else ""}>{label}</a>' for path, label in links)
    if signed_in:
        nav += (f'<form method="post" action="/admin/logout"><input type="hidden" name="csrf" value="{csrf_token()}">'
                '<button type="submit" class="link">Sign out</button></form>')
    nav = f'<nav>{nav}</nav>' if nav else ''
    page = f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{html.escape(title)} - SongSync</title><style nonce="{nonce}">{PAGE_CSS}</style></head>
<body><header><strong>SongSync</strong>{nav}</header><main>{body}</main>
<script nonce="{nonce}">{PAGE_JS}</script></body></html>"""
    response = Response(page, status, mimetype='text/html')
    response.headers['Content-Security-Policy'] = (
        f"default-src 'none'; style-src 'nonce-{nonce}'; script-src 'nonce-{nonce}'; form-action 'self'; "
        "frame-ancestors 'none'; base-uri 'none'")
    response.headers['X-Frame-Options'] = 'DENY'
    response.headers['Cache-Control'] = 'no-store'
    return response


def admin_secret_key():
    """
    The key that signs the admin cookie: the database's own secret mixed with the admin password, so changing the
    password signs everyone out.
    """
    db = connect()
    try:
        secret = db.execute("SELECT value FROM meta WHERE key = 'session_secret'").fetchone()['value']
    finally:
        db.close()
    return hmac.new(secret.encode(), ADMIN_PASSWORD.encode(), hashlib.sha256).digest()


def csrf_token():
    """A random value every form carries back, which a page on another site cannot know."""
    if 'csrf' not in session:
        session['csrf'] = secrets.token_urlsafe(32)
    return session['csrf']


def csrf_ok():
    expected = session.get('csrf', '')
    return bool(expected) and hmac.compare_digest(request.form.get('csrf', '').encode(), expected.encode())


def signed_in():
    """True for a signed-in admin who was active in the last ADMIN_IDLE_TIMEOUT seconds."""
    if not session.get('admin'):
        return False
    now = time.time()
    if now - session.get('seen', 0) > ADMIN_IDLE_TIMEOUT:
        session.clear()
        return False
    session['seen'] = now
    return True


def not_found():
    return error(404, 'not found')


def login_page(message='', status=200):
    problem = f'<p class="error">{html.escape(message)}</p>' if message else ''
    body = f"""<section class="card narrow"><h1>Sign in</h1>
<p class="muted">Sign in to manage computer tokens.</p>{problem}
<form method="post" action="/admin/login"><input type="hidden" name="csrf" value="{csrf_token()}">
<label for="password">Admin password</label>
<input id="password" name="password" type="password" autocomplete="current-password" required autofocus>
<button type="submit" class="primary">Sign in</button></form>
<p class="muted small">After {FAILED_AUTH_LIMIT} wrong tries in {FAILED_AUTH_WINDOW // 60} minutes, this address is
locked out for a while.</p></section>"""
    return html_page('Sign in', body, status)


@app.get('/admin/login')
def admin_login_form():
    if not ADMIN_ENABLED:
        return not_found()
    if signed_in():
        return redirect('/admin')
    return login_page()


@app.post('/admin/login')
def admin_login():
    if not ADMIN_ENABLED:
        return not_found()
    if not csrf_ok():
        return login_page('The sign-in form expired. Try again.', 400)
    if not hmac.compare_digest(request.form.get('password', '').encode(), ADMIN_PASSWORD.encode()):
        # Counts towards the same lockout as wrong API tokens.
        failed_auths.add(client_address(), FAILED_AUTH_WINDOW)
        return login_page('That password is wrong.', 401)
    failed_auths.clear(client_address())
    # A new session, so a cookie set before signing in cannot carry on as signed in.
    session.clear()
    session.update(admin=True, seen=time.time(), csrf=secrets.token_urlsafe(32))
    return redirect('/admin', 303)


@app.post('/admin/logout')
def admin_logout():
    if not ADMIN_ENABLED:
        return not_found()
    session.clear()
    return redirect('/admin/login', 303)


def shared_token_notice(db):
    """The shared token's state, and a notice while computers still sync with it."""
    if not SHARED_TOKEN_SYNC:
        return 'Off', ''
    row = db.execute("SELECT value FROM meta WHERE key = 'shared_token_last_used'").fetchone()
    last_used = row['value'] if row else None
    month_ago = (datetime.now(timezone.utc) - timedelta(days=30)).isoformat(timespec='seconds')
    if last_used is None:
        # Never recorded: the server may have just been updated, while every computer still syncs with it.
        return 'On', ('<p class="notice">The shared token has not been used since this server version started. '
                      'Computers that still sync with it show here after their next sync.</p>')
    if last_used < month_ago:
        return 'On, unused for 30 days', ('<p class="notice">No computer has synced with the shared token for 30 days. '
                                          'Turn it off: set <code>SONGSYNC_SHARED_TOKEN_SYNC=off</code> in '
                                          '<code>.env</code> and restart the server.</p>')
    names = [row['instance'] for row in db.execute(
        'SELECT instance, MAX(received_at) AS last FROM syncs WHERE token_name IS NULL AND instance IS NOT NULL '
        'AND received_at >= ? GROUP BY instance ORDER BY last DESC', (month_ago,))]
    who = f' by {html.escape(", ".join(names))}' if names else ''
    return 'On, in use', (f'<p class="notice">The shared token was last used {short_time(last_used)}{who}. Give '
                          'each computer its own token, then turn off shared token sync.</p>')


def computers_page(message='', status=200, name=''):
    db = get_db()
    rows = computer_tokens(db)
    active = sum(1 for row in rows if row['revoked_at'] is None)
    shared_state, notice = shared_token_notice(db)
    table_rows = ''.join(
        f'<tr><td class="name">{html.escape(row["name"])}</td>'
        f'<td data-label="Created">{short_time(row["created_at"])}</td>'
        f'<td data-label="Last used">{short_time(row["last_used_at"])}</td>'
        + ('<td><span class="pill ok">Active</span></td>'
           f'<td><a class="danger" href="/admin/computers/{row["id"]}/revoke">Revoke</a></td>'
           if row['revoked_at'] is None else
           f'<td><span class="pill">Revoked {short_time(row["revoked_at"])}</span></td><td></td>')
        + '</tr>'
        for row in rows) or '<tr><td colspan="5" class="muted">No computer has a token of its own yet.</td></tr>'
    problem = f'<p class="error">{html.escape(message)}</p>' if message else ''
    body = f"""<section class="card"><h1>Computers</h1><p class="muted">Each computer syncs with its own token.</p>
<div class="metrics"><div class="metric"><span>Active</span><b>{active}</b></div>
<div class="metric"><span>Revoked</span><b>{len(rows) - active}</b></div>
<div class="metric"><span>Shared token sync</span><b>{shared_state}</b></div></div>
{notice}
<table><tr class="head"><th>Computer</th><th>Created</th><th>Last used</th><th>Status</th><th></th></tr>
{table_rows}</table>
<form class="add" method="post" action="/admin/computers"><input type="hidden" name="csrf" value="{csrf_token()}">
<div><label for="name">New computer</label><input id="name" name="name" type="text" maxlength="{MAX_COMPUTER_NAME}"
placeholder="Youth room laptop" value="{html.escape(name)}" required>{problem}</div>
<div><label class="spacer">&nbsp;</label>
<button type="submit" class="primary">Add computer</button></div></form></section>"""
    return html_page('Computers', body, status, signed_in=True)


@app.get('/admin')
def admin_home():
    if not ADMIN_ENABLED:
        return not_found()
    if not signed_in():
        return redirect('/admin/login')
    return computers_page()


@app.post('/admin/computers')
def admin_add_computer():
    if not ADMIN_ENABLED:
        return not_found()
    if not signed_in():
        return redirect('/admin/login', 303)
    if not csrf_ok():
        return computers_page('The form expired. Try again.', 400)
    try:
        name, token = add_computer_token(get_db(), request.form.get('name', ''))
    except ValueError as problem:
        return computers_page(str(problem), 400, request.form.get('name', ''))
    body = f"""<section class="card narrow"><h1>Token for {html.escape(name)}</h1>
<p class="muted">Copy it now and paste it into that computer's SongSync settings, as its API token. It can't be
shown again.</p>
<div class="token"><code id="token">{token}</code><button type="button" data-copy="token">Copy</button></div>
<a class="button" href="/admin">Done</a></section>"""
    return html_page('New token', body, signed_in=True)


@app.get('/admin/computers/<int:token_id>/revoke')
def admin_revoke_form(token_id):
    if not ADMIN_ENABLED:
        return not_found()
    if not signed_in():
        return redirect('/admin/login')
    row = get_db().execute('SELECT name FROM tokens WHERE id = ? AND revoked_at IS NULL', (token_id,)).fetchone()
    if row is None:
        return redirect('/admin')
    name = html.escape(row['name'])
    body = f"""<section class="card narrow"><h1>Revoke {name}?</h1>
<p class="muted">It can't sync from its next request on. Its songs stay on the server. To let it back in, add it
again and paste the new token.</p>
<div class="actions"><a class="button" href="/admin">Cancel</a>
<form method="post" action="/admin/computers/{token_id}/revoke"><input type="hidden" name="csrf"
value="{csrf_token()}"><button type="submit" class="danger-fill">Revoke token</button></form></div></section>"""
    return html_page(f'Revoke {row["name"]}', body, signed_in=True)


@app.post('/admin/computers/<int:token_id>/revoke')
def admin_revoke(token_id):
    if not ADMIN_ENABLED:
        return not_found()
    if not signed_in():
        return redirect('/admin/login', 303)
    if not csrf_ok():
        return computers_page('The form expired. Try again.', 400)
    revoke_computer_token(get_db(), token_id)
    return redirect('/admin', 303)


CHANGES_PER_PAGE = 50
# Songs listed under each push on the Changes page. A push with more links to a page of its own.
SONGS_PER_PUSH = 10


def overview_refusal():
    """None when the overview pages may be shown, else the reply that refuses them."""
    if not OVERVIEW_ENABLED:
        return not_found()
    if ADMIN_ENABLED:
        return None if signed_in() else redirect('/admin/login')
    if not is_authorised_in_browser():
        # Makes the browser ask for a login. The password is the API token; the user name is ignored.
        return Response('Log in with the SongSync API token as the password.', 401,
                        {'WWW-Authenticate': 'Basic realm="SongSync", charset="UTF-8"'}, mimetype='text/plain')
    return None


@app.get('/')
def songs_page():
    refusal = overview_refusal()
    if refusal is not None:
        return refusal
    db = get_db()
    songs = db.execute('SELECT * FROM songs ORDER BY title COLLATE NOCASE').fetchall()
    deleted = sum(1 for row in songs if row['deleted'])
    song_rows = ''.join(
        f'<tr class="{"deleted" if row["deleted"] else ""}"><td class="name">{html.escape(row["title"])}'
        f'{" <em>(deleted)</em>" if row["deleted"] else ""}</td>'
        f'<td class="wide" data-label="Revision">{row["revision"]}</td>'
        f'<td data-label="Last modified">{html.escape(row["last_modified"] or "")}</td>'
        f'<td data-label="Last pushed by">{html.escape(row["pushed_by"] or "")}</td>'
        f'<td data-label="Received">{short_time(row["received_at"])}</td>'
        f'<td class="wide" data-label="UUID"><code class="small">{row["uuid"]}</code></td></tr>'
        for row in songs) or '<tr><td colspan="6" class="muted">No songs yet.</td></tr>'
    body = f"""<section class="card"><h1>Songs</h1>
<p class="muted">{len(songs) - deleted} songs, {deleted} deleted &middot; latest revision {current_cursor(db)}
&middot; protocol v{PROTOCOL_VERSION}</p>
<table><tr class="head"><th>Title</th><th>Revision</th><th>Last modified</th><th>Last pushed by</th><th>Received</th>
<th>UUID</th></tr>{song_rows}</table></section>"""
    return html_page('Songs', body, signed_in=ADMIN_ENABLED)


def plural(count, noun='song'):
    return f'{count} {noun}{"" if count == 1 else "s"}'


# How each action in song_history is shown: the label of its songs, its colour, and the verb for the push. In the
# order they are listed.
ACTIONS = {'conflict': ('Conflict', 'warn', 'had a conflict on'), 'edited': ('Edited', 'edit', 'edited'),
           'added': ('Added', 'ok', 'added'), 'deleted': ('Deleted', 'bad', 'deleted'),
           'restored': ('Restored', 'ok', 'restored')}


def push_summary(push, counts):
    """What a push did, such as "edited 1 song, added 2 and deleted 1"."""
    if counts:
        done = [(ACTIONS[action][2], counts[action]) for action in ACTIONS if action in counts]
    else:
        # From before the server kept a history: an update may have been an edit, a deletion or a restore.
        columns = (('had a conflict on', 'conflicts'), ('updated', 'updated'), ('added', 'created'))
        done = [(verb, push[column]) for verb, column in columns if push[column]]
    if not done:
        return 'changed nothing'
    parts = [f'{verb} {plural(count) if index == 0 else count}' for index, (verb, count) in enumerate(done)]
    return parts[0] if len(parts) == 1 else f'{", ".join(parts[:-1])} and {parts[-1]}'


def edits_html(edits):
    tags = {lyricsdiff.SAME: '{}', lyricsdiff.REMOVED: '<del>{}</del>', lyricsdiff.ADDED: '<ins>{}</ins>'}
    parts = []
    for edit in edits:
        parts.append(f'<p class="muted small">{html.escape(edit.part)}{", " if edit.where else ""}{edit.where}</p>')
        parts += ['<p>' + ' '.join(tags[kind].format(html.escape(text)) for kind, text in line) + '</p>'
                  for line in edit.lines]
    return f'<div class="edits">{"".join(parts)}</div>'


def song_change_html(row):
    """One song of a push. An edited song opens to show the words that changed."""
    label, colour, _ = ACTIONS[row['action']]
    edits, note = [], ''
    if row['action'] in ('edited', 'restored'):
        edits = lyricsdiff.compare_songs(row['old_openlyrics'], row['new_openlyrics'], row['old_title'], row['title'])
        if edits:
            names = list(dict.fromkeys(edit.part for edit in edits))
            note = ', '.join(names[:3]) + (f' and {len(names) - 3} more' if len(names) > 3 else '')
        elif edits is None:
            note = "The lyrics can't be compared"
        elif row['action'] == 'edited':
            note = 'Other details changed'
    elif row['action'] == 'added':
        verses = lyricsdiff.count_verses(row['new_openlyrics'])
        note = plural(verses, 'verse') if verses else ''
    elif row['action'] == 'deleted':
        note = 'The last version is kept'
    else:
        note = 'Not stored: another computer had changed it first'
    title = html.escape(row['title'])
    line = (f'<span class="pill {colour}">{label}</span><span>{title}</span>'
            f'<span class="muted small">{html.escape(note)}</span>')
    if not edits:
        return f'<div class="song">{line}</div>'
    return f'<details><summary class="song">{line}</summary>{edits_html(edits)}</details>'


def push_html(db, push, limit=None, is_open=False):
    """A push that opens to show its songs, or the first ``limit`` of them with a link to the rest."""
    counts = {row['action']: row['songs'] for row in db.execute(
        'SELECT action, COUNT(*) AS songs FROM song_history WHERE sync_id = ? GROUP BY action', (push['id'],))}
    order = ' '.join(f"WHEN '{action}' THEN {index}" for index, action in enumerate(ACTIONS))
    songs = db.execute(f'SELECT * FROM song_history WHERE sync_id = ? ORDER BY CASE action {order} END, '
                       'title COLLATE NOCASE, id LIMIT ?', (push['id'], -1 if limit is None else limit)).fetchall()
    content = ''.join(song_change_html(row) for row in songs)
    total = sum(counts.values())
    if total > len(songs):
        content += f'<p><a href="/changes/{push["id"]}">Show all {total} songs</a></p>'
    if not counts and (push['created'] or push['updated'] or push['conflicts']):
        content = '<p class="muted small">This push is from before the server kept the details of each change.</p>'
    plugin = f'{push["client"] or ""} {push["version"] or ""}'.strip()
    sent = [f'{plural(push["song_count"])} sent, {push["unchanged"]} unchanged',
            f'token: {push["token_name"] or "shared token"}'] + ([plugin] if plugin else [])
    content += f'<p class="muted small">{" &middot; ".join(html.escape(part) for part in sent)}</p>'
    return (f'<details class="push"{" open" if is_open else ""}><summary>'
            f'<strong>{html.escape(push["instance"] or "Unnamed computer")}</strong> {push_summary(push, counts)} '
            f'<span class="muted small">&middot; {short_time(push["received_at"])}</span></summary>'
            f'<div>{content}</div></details>')


@app.get('/changes')
def changes_page():
    """
    The pushes, newest first, a page at a time: who sent each and what it did to which songs. Pushes that changed
    nothing are left out unless ``all=1``.
    """
    refusal = overview_refusal()
    if refusal is not None:
        return refusal
    before = request.args.get('before', type=int)
    show_all = request.args.get('all') == '1'
    changed = 'created + updated + conflicts > 0'
    db = get_db()
    rows = db.execute(f'SELECT * FROM syncs WHERE (? IS NULL OR id < ?) AND (? OR {changed}) '
                      'ORDER BY id DESC LIMIT ?', (before, before, show_all, CHANGES_PER_PAGE + 1)).fetchall()
    more = len(rows) > CHANGES_PER_PAGE
    rows = rows[:CHANGES_PER_PAGE]
    total, with_changes = db.execute(f'SELECT COUNT(*), COALESCE(SUM({changed}), 0) FROM syncs').fetchone()
    pushes = ''.join(push_html(db, row, SONGS_PER_PUSH, is_open=index == 0 and not before)
                     for index, row in enumerate(rows)) or '<p class="muted">No changes yet.</p>'
    if show_all:
        intro = f'Every push from the computers, newest first: {total} in all. <a href="/changes">Hide unchanged</a>'
    else:
        intro = 'What each computer changed, newest first.'
        if total > with_changes:
            intro += (' Pushes that changed nothing are hidden '
                      f'({total - with_changes}). <a href="/changes?all=1">Show all</a>')
    pager = []
    if before:
        pager.append(f'<a class="button" href="/changes{"?all=1" if show_all else ""}">Newest</a>')
    if more:
        pager.append(f'<a class="button" href="/changes?{"all=1&amp;" if show_all else ""}before={rows[-1]["id"]}">'
                     'Older</a>')
    body = f"""<section class="card"><h1>Changes</h1>
<p class="muted">{intro}</p>
{pushes}
<div class="pager">{' '.join(pager)}</div></section>"""
    return html_page('Changes', body, signed_in=ADMIN_ENABLED)


@app.get('/changes/<int:sync_id>')
def push_page(sync_id):
    """One push with all of its songs."""
    refusal = overview_refusal()
    if refusal is not None:
        return refusal
    db = get_db()
    push = db.execute('SELECT * FROM syncs WHERE id = ?', (sync_id,)).fetchone()
    if push is None:
        return not_found()
    body = f"""<section class="card"><h1>Changes in one push</h1>
<p class="muted"><a href="/changes">All changes</a></p>
{push_html(db, push, is_open=True)}</section>"""
    return html_page('Changes', body, signed_in=ADMIN_ENABLED)


USAGE = """usage: python app.py token add NAME    make a token for a computer (shown once)
       python app.py token list        every computer token
       python app.py token revoke NAME revoke a computer's token"""


def main(argv):
    """The command line, for managing tokens without the admin pages: python app.py token add|list|revoke."""
    if len(argv) < 2 or argv[0] != 'token':
        print(USAGE, file=sys.stderr)
        return 2
    command, args = argv[1], argv[2:]
    db = connect()
    try:
        if command == 'add' and len(args) == 1:
            try:
                name, token = add_computer_token(db, args[0])
            except ValueError as problem:
                print(problem, file=sys.stderr)
                return 1
            print(f'Token for {name}. Paste it into its SongSync settings now: it is not shown again.')
            print(token)
            return 0
        if command == 'list' and not args:
            rows = computer_tokens(db)
            if not rows:
                print('No computer tokens yet.')
            else:
                print(f'{"Computer":<32} {"Created":<22} {"Last used":<22} Status')
                for row in rows:
                    status = 'active' if row['revoked_at'] is None else f'revoked {short_time(row["revoked_at"])}'
                    print(f'{row["name"]:<32} {short_time(row["created_at"]):<22} '
                          f'{short_time(row["last_used_at"]):<22} {status}')
            print(f'Shared token sync: {"on" if SHARED_TOKEN_SYNC else "off"}')
            return 0
        if command == 'revoke' and len(args) == 1:
            row = db.execute('SELECT id FROM tokens WHERE name = ? COLLATE NOCASE AND revoked_at IS NULL',
                             (' '.join(args[0].split()),)).fetchone()
            if row is None:
                print(f'No computer named "{args[0]}" has an active token.', file=sys.stderr)
                return 1
            print(f'Revoked the token for {revoke_computer_token(db, row["id"])}.')
            return 0
    finally:
        db.close()
    print(USAGE, file=sys.stderr)
    return 2


check_token_config()
SERVER_ID = init_db()
if ADMIN_ENABLED:
    app.secret_key = admin_secret_key()

if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
