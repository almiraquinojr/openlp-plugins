#!/usr/bin/env bash
# Back up the SongSync database of the compose.prod.yaml server: a consistent copy, checked and gzipped, into
# SONGSYNC_BACKUP_DIR (default ~/songsync-backups), keeping the newest SONGSYNC_BACKUP_KEEP (default 14). When
# SONGSYNC_BACKUP_BUCKET is set, the copy is also uploaded to that Oracle Cloud Object Storage bucket with the OCI CLI,
# signed in as the VM itself (instance principal), so no keys are stored here.
#
# Settings come from the environment or from .env next to this script. Run it from cron, for example nightly:
#   15 3 * * * $HOME/openlp-toolbox/songsync/server/backup.sh >> $HOME/songsync-backups/backup.log 2>&1
set -euo pipefail

cd "$(dirname "$0")"
COMPOSE=(docker compose -f compose.prod.yaml)

# A value from .env, without running it as a script.
env_value() {
    [ -f .env ] && grep -E "^$1=" .env | tail -n 1 | cut -d= -f2- || true
}

BACKUP_DIR=${SONGSYNC_BACKUP_DIR:-$(env_value SONGSYNC_BACKUP_DIR)}
BACKUP_DIR=${BACKUP_DIR:-$HOME/songsync-backups}
KEEP=${SONGSYNC_BACKUP_KEEP:-$(env_value SONGSYNC_BACKUP_KEEP)}
KEEP=${KEEP:-14}
BUCKET=${SONGSYNC_BACKUP_BUCKET:-$(env_value SONGSYNC_BACKUP_BUCKET)}
OCI=${OCI_CLI:-$HOME/oci-cli/bin/oci}
[ -x "$OCI" ] || OCI=$(command -v oci || true)

case $KEEP in
    '' | *[!0-9]* | 0) echo "SONGSYNC_BACKUP_KEEP must be a whole number of 1 or more, not '$KEEP'" >&2; exit 1 ;;
esac

mkdir -p "$BACKUP_DIR"
name="songsync-$(date -u +%Y%m%d-%H%M%S).sqlite.gz"
partial="$BACKUP_DIR/.$name.partial"
trap 'rm -f "$partial"' EXIT

# SQLite's backup API gives a consistent copy while the server keeps running. It is checked before it is kept.
"${COMPOSE[@]}" exec -T songsync python - <<'PY' | gzip -9 > "$partial"
import os
import sqlite3
import sys
import tempfile

source = sqlite3.connect(os.environ.get('SONGSYNC_DB', '/data/songsync.sqlite'))
with tempfile.TemporaryDirectory() as folder:
    path = os.path.join(folder, 'backup.sqlite')
    copy = sqlite3.connect(path)
    source.backup(copy)
    result = copy.execute('PRAGMA integrity_check').fetchone()[0]
    songs = copy.execute('SELECT COUNT(*) FROM songs').fetchone()[0]
    copy.close()
    if result != 'ok':
        sys.exit(f'The backup failed its integrity check: {result}')
    print(f'{songs} songs', file=sys.stderr)
    with open(path, 'rb') as backup:
        sys.stdout.buffer.write(backup.read())
PY
mv "$partial" "$BACKUP_DIR/$name"
echo "$(date -u +%FT%TZ) saved $BACKUP_DIR/$name ($(du -h "$BACKUP_DIR/$name" | cut -f1))"

# Keep the newest $KEEP.
ls -1t "$BACKUP_DIR"/songsync-*.sqlite.gz | tail -n +"$((KEEP + 1))" | while read -r old; do
    rm -f -- "$old" && echo "removed $old"
done

if [ -n "$BUCKET" ]; then
    if [ -z "$OCI" ]; then
        echo "SONGSYNC_BACKUP_BUCKET is set but the OCI CLI is not installed (see README.md, Backups)" >&2
        exit 1
    fi
    OCI_CLI_AUTH=instance_principal "$OCI" os object put --bucket-name "$BUCKET" --file "$BACKUP_DIR/$name" \
        --name "$name" --no-overwrite > /dev/null
    echo "uploaded $name to bucket $BUCKET"
fi
