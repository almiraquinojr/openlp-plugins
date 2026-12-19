# SongSync – community plugin for OpenLP 3.1.x

| Folder      | What it is                                                     |
|-------------|----------------------------------------------------------------|
| `songsync/` | The plugin. This folder is what gets copied into OpenLP.        |
| `server/`   | A Docker test server implementing the sync protocol.           |
| `tests/`    | Tests, run against an OpenLP 3.1.x checkout.                   |

Keeps OpenLP song libraries on several computers in step through a SongSync server. Songs travel as
OpenLyrics XML.
It installs next to an official OpenLP build: you copy a folder, nothing in OpenLP is modified or rebuilt.

## Requirements

- OpenLP **3.1.0 or later** (tested against 3.1.7). Earlier versions have no community plugin loader.
- The Songs plugin enabled.
- Uses only packages bundled with OpenLP (PyQt5, requests, SQLAlchemy, lxml) – nothing to `pip install`.

## Install

OpenLP looks for community plugins in `<OS data folder>/contrib/plugins/<name>/<name>plugin.py`:

| OS      | Folder                                                    |
|---------|-----------------------------------------------------------|
| Windows | `%APPDATA%\openlp\data\contrib\plugins\`                  |
| macOS   | `~/Library/Application Support/openlp/Data/contrib/plugins/` |
| Linux   | `~/.local/share/openlp/contrib/plugins/`                  |

> This is always the OS data folder. Moving the data location in *Settings > Advanced*, or running
> OpenLP in portable mode, does **not** change where 3.1.x looks for plugins.

1. Close OpenLP.
2. Copy the `songsync` folder of this repository into the folder above (Windows, from the repository root):

   ```powershell
   New-Item -ItemType Directory -Force "$env:APPDATA\openlp\data\contrib\plugins"
   Copy-Item -Recurse -Force songsync "$env:APPDATA\openlp\data\contrib\plugins\"
   ```

   You should end up with `...\contrib\plugins\songsync\songsyncplugin.py`.
3. Start OpenLP, open *Settings > Manage Plugins*, select **SongSync** and set it to *Active*.
4. In *Settings > Configure OpenLP > SongSync*, enter a name for this computer (such as Church, Home or
   Office; left empty, the computer's host name is used), the server URL and the API token.
5. Run *Tools > Sync Songs*.

## Uninstall

Close OpenLP and delete the `contrib\plugins\songsync` folder. Its settings (`songsync/*`) stay in
OpenLP's configuration but are ignored.

## How syncing works

*Tools > Sync Songs* does a two-way sync:

1. **Pull.** Fetch every song the server changed since this install's last sync. New songs are imported;
   songs already here are updated in place.
2. **Push.** Send the songs that are new here or edited since the last sync.

The result window lists every song received or sent, with the computer that changed it, filtered by the
*All*, *Received*, *Sent* and *Conflicts* tabs. *Copy Log* copies the list as text.

- **Identity.** Each song gets a UUID, stored in the plugin's own database
  (`<data folder>/songsync/songsync.sqlite`). OpenLP's song database is not altered. Songs with the same local
  id on two computers stay separate songs.
- **Conflicts.** If a song was edited here and on another computer since the last sync, the sync leaves it
  alone and does not send it. *Resolve Conflicts…* shows both versions side by side (changed lines in red and
  green, unchanged verses folded) and lets you keep this computer's version, the other computer's, or both as
  two separate songs (this computer's copy is named "Title (this computer's name)", unless the title already
  ends that way). Each choice is applied on
  the server straight away. *Decide Later* leaves the song as it is; the next sync shows the conflict again.
- **Deleting.** A song deleted here is deleted on the server, and on the other computers at their next sync
  (logged as "Deleted there, removed here"). If another computer edited the song meanwhile, it is a conflict:
  keep the song everywhere, or let it go. The server keeps each deleted song's last version, so
  *Tools > Restore Deleted Songs…* can bring it back: here at once, and on the other computers at their next
  sync. A server without deletion support (no `deletions` in `/health`'s `features`) is never sent deletions:
  there a deleted song stays deleted on this computer only.
- **When OpenLP starts and closes.** At startup the plugin asks the server whether other computers changed songs
  since the last sync and, if they did, offers to sync. When OpenLP is closed it also counts the songs added, edited
  or deleted here, and asks *Sync*, *Don't Sync* or *Cancel* (which keeps OpenLP open) before OpenLP's own questions.
  The check changes nothing, and the songs this computer sent itself do not count as changes. If the sync on closing
  leaves conflicts or failures, the log opens so they can be resolved first. Nothing is asked when there is nothing
  to sync, when no server is set, or when the server does not answer within 5 seconds. Both checks can be turned off
  in *Settings > Configure OpenLP > SongSync*.
- **Changing server.** Pointing the plugin at a different server URL starts that server from scratch:
  everything is pulled and pushed again, keeping the same UUIDs. The same happens when the server at the same
  URL was reset or replaced: before every sync the plugin checks the server's ID and latest revision
  (from `/health`).

## Server protocol (v1)

All requests send `Authorization: Bearer <token>`.

**Server ID:** `GET <server>/health` (no token needed) returns
`{"status": "ok", "protocol": 1, "server_id": "…", "revision": 7, "features": ["deletions"]}`.
The ID must stay the same for as long as the server keeps its data, and change when the data is reset.
`revision` is the latest stored revision; a client whose cursor is past it knows the server lost data. Both are
optional: without them a server is recognised by its URL only.

**Pull:** `GET <server>/api/songs/changes?since=<cursor>&include_deleted=1` returns songs with a revision above
`since`, oldest first. Repeat with the returned `cursor` while `more` is true. Deleted songs are only included
with `include_deleted=1`, marked `"deleted": true`.

```json
{"songs": [{"uuid": "…", "title": "…", "last_modified": "2026-12-01T09:30:00", "openlyrics": "<song …>",
            "revision": 7, "pushed_by": "Church"}],
 "cursor": 7, "more": false}
```

**Push:** `POST <server>/api/songs/sync`

```json
{"client": "openlp-songsync", "version": "0.4.0", "protocol": 1, "instance": "Church",
 "songs": [{"uuid": "…", "title": "…", "last_modified": "…", "openlyrics": "<song …>", "base_revision": 7}]}
```

`instance` is the name of the pushing computer; the server keeps it with each song as `pushed_by`.
A song sent as `{"uuid": "…", "deleted": true, "base_revision": 7}` (no lyrics) deletes it: the server marks it
deleted under a new revision and keeps its last version. Pushing the song again against that revision restores
it. `GET <server>/api/songs` lists every song with its `deleted` flag, and `GET <server>/api/songs/<uuid>`
returns a song's last OpenLyrics XML, deleted or not.
`base_revision` is the server revision the edit is based on (`null` for a song the server has never seen).
The server replies with one result per song: `created`, `updated` (base revision was current),
`unchanged` (same content), or `conflict` (the server's copy changed since `base_revision`; nothing stored).
Every stored change gets a new, increasing revision number.

## Notes

- The API token is stored in plain text in OpenLP's settings (registry on Windows, ini file elsewhere).
- The sync runs on the UI thread, so OpenLP pauses while it runs (each request times out after 30 s; the checks when
  OpenLP starts and closes after 5 s).
- The plugin uses `qtawesome` for its icons, which OpenLP bundles.
- The plugin uses relative imports and must stay a self-contained folder.
- To test against a local server, see [server/README.md](server/README.md).

## Development

OpenLP 3.1.x is not on PyPI, so the tests import OpenLP from a source checkout of the matching version.
By default that is an `openlp` folder next to this repository; set `OPENLP_SRC` to use another one.

```powershell
git clone --branch 3.1.7 https://gitlab.com/openlp/openlp.git ..\openlp
python -m venv .venv
.venv\Scripts\pip install -r requirements-dev.txt
$env:QT_QPA_PLATFORM='offscreen'; .venv\Scripts\python -m pytest
.venv\Scripts\flake8 songsync tests server
```

To try the plugin in a running OpenLP, copy `songsync` into the plugins folder as in *Install* and restart OpenLP.
