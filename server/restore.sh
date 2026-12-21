#!/usr/bin/env bash
# Replace the songs of the compose.prod.yaml server with a backup made by backup.sh:
#   ./restore.sh ~/songsync-backups/songsync-20261220-031500.sqlite.gz
#
# The current database is backed up first. The restored database gets a new server ID, so every computer starts
# over on its next sync: it fetches the restored songs and sends its own again, keeping their UUIDs, so nothing
# is duplicated and songs changed since the backup come back from the computers that have them.
set -euo pipefail

if [ $# -lt 1 ] || [ ! -f "$1" ]; then
    echo "usage: $0 BACKUP.sqlite.gz [--yes]" >&2
    exit 1
fi
backup=$(cd "$(dirname "$1")" && pwd)/$(basename "$1")
cd "$(dirname "$0")"
COMPOSE=(docker compose -f compose.prod.yaml)

if [ "${2:-}" != "--yes" ]; then
    read -r -p "Replace every song on the server with $backup? [y/N] " answer
    case $answer in [yY]*) ;; *) echo "Nothing changed."; exit 1 ;; esac
fi

echo "Backing up the current database first:"
./backup.sh

gunzip -c "$backup" | "${COMPOSE[@]}" exec -T songsync python -c '
import os
import sqlite3
import sys
import tempfile
import uuid

with tempfile.TemporaryDirectory() as folder:
    path = os.path.join(folder, "restore.sqlite")
    with open(path, "wb") as copy:
        copy.write(sys.stdin.buffer.read())
    restored = sqlite3.connect(path)
    try:
        result = restored.execute("PRAGMA integrity_check").fetchone()[0]
    except sqlite3.DatabaseError as error:
        result = str(error)
    if result != "ok":
        sys.exit(f"The backup failed its integrity check, nothing changed: {result}")
    tables = {row[0] for row in restored.execute("SELECT name FROM sqlite_master WHERE type = \"table\"")}
    if not {"songs", "meta"} <= tables:
        sys.exit("This is not a SongSync database, nothing changed.")
    # A new id tells every computer that the server changed, so they start over instead of trusting their cursors.
    restored.execute("UPDATE meta SET value = ? WHERE key = \"server_id\"", (str(uuid.uuid4()),))
    live = sqlite3.connect(os.environ.get("SONGSYNC_DB", "/data/songsync.sqlite"))
    # Keep the computer tokens as they are now, so a token revoked since the backup stays revoked.
    try:
        current = live.execute("SELECT id, name, token_hash, created_at, last_used_at, revoked_at FROM tokens").fetchall()
    except sqlite3.DatabaseError:
        current = None
    if current is not None:
        restored.execute("CREATE TABLE IF NOT EXISTS tokens (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, "
                         "token_hash TEXT NOT NULL UNIQUE, created_at TEXT NOT NULL, last_used_at TEXT, revoked_at TEXT)")
        restored.execute("DELETE FROM tokens")
        restored.executemany("INSERT INTO tokens (id, name, token_hash, created_at, last_used_at, revoked_at) "
                             "VALUES (?, ?, ?, ?, ?, ?)", current)
        print(f"Kept the current {len(current)} computer tokens.")
    else:
        print("The current database has no computer tokens: the ones in the backup are restored. Check them with "
              "./token.sh list, and revoke any that should not be active.")
    restored.commit()
    songs = restored.execute("SELECT COUNT(*) FROM songs").fetchone()[0]
    restored.backup(live)
    live.close()
    print(f"Restored {songs} songs.")
'
# The server reads its ID when it starts.
"${COMPOSE[@]}" restart songsync
echo "Done. Each computer starts over on its next sync."
