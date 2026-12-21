#!/bin/sh
# Manage the computer tokens of the SongSync server on this VM, without the admin pages:
#   ./token.sh add "Main hall laptop"     make a token (shown once)
#   ./token.sh list                       every token, and when it was last used
#   ./token.sh revoke "Main hall laptop"  that computer can no longer sync
set -eu
cd "$(dirname "$0")"
exec docker compose -f compose.prod.yaml exec -T songsync python app.py token "$@"
