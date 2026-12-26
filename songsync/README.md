# SongSync – community plugin for OpenLP 3.1.x

| Folder      | What it is                                                     |
|-------------|----------------------------------------------------------------|
| `songsync/` | The plugin. This folder is what gets copied into OpenLP.        |
| `server/`   | A Docker server implementing the sync protocol, for local tests or the internet. |
| `tests/`    | Tests, run against an OpenLP 3.1.x checkout.                   |

Keeps OpenLP song libraries on several computers in step through a SongSync server. Songs travel as
OpenLyrics XML.
It installs next to an official OpenLP build: you copy a folder, nothing in OpenLP is modified or rebuilt.

## Requirements

- OpenLP **3.1.0 or later** (tested against 3.1.7). Earlier versions have no community plugin loader.
- The Songs plugin enabled.
- Uses only packages bundled with OpenLP (PyQt5, requests, SQLAlchemy, lxml, qtawesome) – nothing to
  `pip install`.
- A SongSync server: the [server](server/README.md) in this repository, or any server that implements the
  [protocol](#server-protocol-v1) below.

## Install

1. Install the plugin as described in [the main README](../README.md#install).
2. Start OpenLP. In *Settings > Configure OpenLP > SongSync*, enter a name for this computer, the server URL and the API
   token (see [Settings](#settings)). Wait for *Status* to show a green *Connected*.
3. Run *Tools > Sync Songs*, or press the sync button in the Songs toolbar.

## Update

Run the newer Windows installer, or close OpenLP and copy the plugin's folder again, over the old one. Settings, the song UUIDs and
the sync position are kept, so the next sync carries on where the last one stopped.

## Uninstall

Untick SongSync in the Windows installer, or close OpenLP and delete the `contrib\plugins\songsync` folder. Its settings (`songsync/*`) stay in
OpenLP's configuration but are ignored. The plugin's own database (`<data folder>/songsync/`, which holds each
song's UUID) stays too; delete that folder as well to remove everything, but only if this computer will not sync
again: without it every song here gets a new UUID, and the next sync sends them all as new songs, duplicating
them on the server and the other computers.

## Settings

*Settings > Configure OpenLP > SongSync*:

| Setting | What it does |
|---------|--------------|
| **This computer** | The name the server and other computers show next to the songs this computer sends, such as Church, Home or Office. Left empty, the computer's host name is used. |
| **Server URL** | The SongSync server, such as `https://songs.example.org`. A plain `http://` address to a server outside this computer and the local network shows a warning: the token and the songs would cross the internet unencrypted. |
| **API token** | Sent with every request except `/health`, as `Authorization: Bearer <token>`. Either the server's shared token or this computer's own token from the server's admin pages (see [server/README.md](server/README.md#computer-tokens)). |
| **Status** | Whether the server is up and accepts the token, for the URL and token as typed (before they are saved). |
| **Last sync** | When this computer last synced. |
| **When OpenLP starts / closes** | The [checks when OpenLP starts and closes](#how-syncing-works). Both are on by default. |

*Status* is checked when the tab opens, about a second after you stop typing in the URL or token, and when you
press *Check*. The check runs in the background, so the settings stay usable while a server out of reach times
out (after 5 seconds). Hover over the status to see the error.

| Status | Meaning |
|--------|---------|
| 🟢 Connected | The server answers and accepts the API token. |
| 🟠 Server is up, API token rejected | The server answers `/health`, but refuses the token (HTTP 401 or 403). Check the token. |
| 🔴 Server not reachable | No answer, or not a SongSync server (for example `/health` is missing). Check the URL and that the server is running. |
| ⚪ No server URL set / Checking… | Nothing to check yet, or a check is under way. |

## How syncing works

*Tools > Sync Songs*, or the sync button in the Songs toolbar, does a two-way sync:

1. **Pull.** Fetch every song the server changed since this install's last sync. New songs are imported;
   songs already here are updated in place.
2. **Review.** Show the songs added, edited or deleted here since the last sync, and choose what happens to each
   (see *Reviewing* below). Skipped when there are none.
3. **Push.** Send the songs you chose to send.

While it runs, a window shows what the sync is doing and how many songs it has handled. OpenLP cannot be used until
it is done, and apart from the review the sync cannot be cancelled.

The result window lists every song received, sent, deleted or restored, with the computer that changed it and
when, filtered by the *All*, *Received*, *Sent* and *Conflicts* tabs. *Copy Log* copies the list as text.
Besides conflicts it can show *Changed elsewhere meanwhile: next sync* (another computer pushed the song while
this sync ran, so this computer's change was not sent; the next sync fetches the other version and, if both
changed, shows the conflict) and *Could not import* (the server's OpenLyrics XML could not be read).

- **Identity.** Each song gets a UUID, stored in the plugin's own database
  (`<data folder>/songsync/songsync.sqlite`). OpenLP's song database is not altered. Songs with the same local
  id on two computers stay separate songs.
- **Reviewing.** *Review Changes* lists what this computer is about to send. Select a song to compare the server's
  version (left) with this computer's (right). Choose with the icons next to each song, or for *All songs* with the
  buttons above the list, where a legend explains them; the chosen one is highlighted:
  - *Send* (green arrow, the default) sends the change to the server and so to the other computers.
  - *Don't send yet* (yellow clock) keeps the change on this computer only. The next sync asks again.
  - *Discard* (red undo arrow) undoes the change here: an edited song goes back to the server's version, a deleted
    song comes back, and a new song is deleted. This cannot be undone, so it asks for confirmation first.

  *Cancel* sends and discards nothing; what the server had for this computer has been received by then. A song in
  conflict is not in this list, see *Conflicts*. The first sync with a server, or with one that was reset, sends
  everything without a review.
- **Conflicts.** If a song was edited here and on another computer since the last sync, the sync leaves it
  alone and does not send it. *Resolve Conflicts…* shows both versions side by side (changed lines in red and
  green, unchanged verses folded) and lets you keep this computer's version, the other computer's, or both as
  two separate songs (this computer's copy is named "Title (this computer's name)", unless the title already
  ends that way; " (copy)" is added if that still matches the other version's title). Each choice is applied on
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

The plugin works with any server that implements its protocol. [server/API.md](server/API.md) describes the endpoints,
the rules for conflicts and deletions, and what a server must do to keep the songs safe. You are free to change the
[server](server/README.md) in this repository, or to write your own.

## Notes

- The API token is stored in plain text in OpenLP's settings (registry on Windows, ini file elsewhere).
- A server may refuse requests for a while with HTTP 429 (too many requests, or too many with a wrong token).
  The plugin reports the server's reason, as *Server not reachable* in the settings with the reason on hover.
- Use an `https://` server URL for anything beyond a local test: over `http://` the token and the songs travel
  unencrypted. The server in this repository speaks plain HTTP itself; on the internet, run it behind Caddy as
  described in [server/README.md](server/README.md#on-the-internet).
- The sync runs on the UI thread, which OpenLP's song database needs; only its requests to the server run on another
  thread, so the progress window keeps moving (each request times out after 30 s). The checks when OpenLP starts and
  closes run wholly on the UI thread and time out after 5 s. The settings *Status* check runs in the background.
- The plugin uses `qtawesome` for its icons, which OpenLP bundles.
- The plugin uses relative imports and must stay a self-contained folder.
- To test against a local server, see [server/README.md](server/README.md).

## Development

Set up the environment and run the tests as described in [the main README](../README.md#development).

To try the plugin in a running OpenLP, copy `songsync` into the plugins folder and restart OpenLP.
OpenLP can also run from the checkout, with the same plugins folder:

```powershell
cd ..\.openlp; ..\.venv\Scripts\python run_openlp.py
```

Only one OpenLP can run at a time, so close any installed copy first.
