# SongSync server API (protocol v1)

What a server must do for the SongSync plugin to sync with it. The server in this folder is one implementation. You
can change it, or write another in any language: the plugin only needs the behaviour described here.

[openapi.yaml](openapi.yaml) describes the same requests and replies as an OpenAPI 3.1 spec, for tools that generate
code, documentation or tests. It cannot express the [rules](#rules-that-protect-the-songs) or
[how to decide about each song](#deciding-what-to-do), so use it together with this page.

- [What to implement](#what-to-implement)
- [Basics](#basics)
- [Data model](#data-model)
- [GET /health](#get-health)
- [GET /api/songs/changes](#get-apisongschanges)
- [POST /api/songs/sync](#post-apisongssync)
- [GET /api/songs](#get-apisongs)
- [GET /api/songs/\<uuid\>](#get-apisongsuuid)
- [Errors](#errors)
- [Rules that protect the songs](#rules-that-protect-the-songs)
- [Checking a server](#checking-a-server)

## What to implement

| Endpoint | Needed for |
|----------|------------|
| `GET /health` | Everything: the plugin calls it before each sync. |
| `GET /api/songs/changes` | Receiving songs, and checking the API token. |
| `POST /api/songs/sync` | Sending songs. |
| `GET /api/songs` | *Restore Deleted Songs*. Only with the `deletions` feature. |
| `GET /api/songs/<uuid>` | *Restore Deleted Songs*. Only with the `deletions` feature. |

The server in this folder also has web pages (`/`, `/changes`, `/admin`). The plugin never uses them.

## Basics

- **Address.** The plugin adds these paths to the *Server URL* from its settings, so a server can live under a
  prefix: `https://example.org/songsync` gives `https://example.org/songsync/health`.
- **Format.** Requests and replies are JSON in UTF-8, except `GET /api/songs/<uuid>`, which replies with XML.
- **Token.** The plugin sends `Authorization: Bearer <token>` with every request, or no such header when its token
  setting is empty. `/health` must answer whatever the token, or without one. Every other endpoint must refuse a
  missing or wrong token with 401 or 403.
- **Time limits.** The plugin waits 30 seconds for a reply during a sync, and 5 seconds when OpenLP starts or closes
  and in the settings *Status*.
- **Unknown fields.** The plugin ignores reply fields it does not know. A server should do the same with requests.
- **HTTPS.** Anything reachable from the internet should use it: the token travels with every request.

## Data model

The server keeps one record per song:

| Field | Type | Meaning |
|-------|------|---------|
| `uuid` | string | Identifies the song on every computer. The plugin makes it, as a lowercase UUID with hyphens. Reply with it in that form. |
| `title` | string | The song's title. |
| `openlyrics` | string | The song as [OpenLyrics](https://docs.openlyrics.org/) XML. Store and return it unchanged. |
| `last_modified` | string or null | When the song was last edited, as the sending computer reported it: ISO 8601 in that computer's local time, without a time zone. For display only: never use it to decide which version is newer. |
| `revision` | integer | The number of the last change to this song. See below. |
| `pushed_by` | string or null | The name of the computer that sent the last change. |
| `deleted` | boolean | Whether the song is deleted. |
| `received_at` | string | When the server stored the last change, ISO 8601 with a UTC offset, such as `2026-12-01T09:31:12+00:00`. The plugin sorts deleted songs by this text, so always use UTC and the same format. |

**Revisions** are what syncing relies on. There is one counter for the whole server, not one per song. Every stored
change, deletions included, takes the next number, starting from 1. A number is never used twice and the counter
never goes back.

Only the latest version of each song is needed. A song changed three times appears once in the changes, under its
latest revision.

## GET /health

No token needed.

```json
{"status": "ok", "protocol": 1, "server_id": "7f0c1c1e-6f0b-4a39-9a53-0f6a3b1f7f55", "revision": 7,
 "features": ["deletions"]}
```

| Field | Needed | Meaning |
|-------|--------|---------|
| `server_id` | Recommended | Any text that identifies this set of data. It stays the same across restarts and updates, and changes when the data is reset or restored from a backup. |
| `revision` | Recommended | The latest revision, or 0 with no songs. |
| `features` | For deletions | Optional parts of the protocol the server supports. The only one is `deletions`. |
| `status`, `protocol` | No | `"ok"` and `1`. The plugin does not read them. |

The plugin **starts over** when `server_id` differs from the last sync's, or when `revision` is lower than the
revision it had reached. It then fetches every song and sends all of its own again, with the same UUIDs. Without these
two fields it cannot notice that a server lost its data, and songs may stay missing there.

Without `deletions`, the plugin never sends or asks for deletions: a song deleted on one computer stays on the others.
List it only if all of the deletion rules below are implemented.

## GET /api/songs/changes

The songs changed after a revision, lowest revision first.

| Parameter | Default | Meaning |
|-----------|---------|---------|
| `since` | 0 | Return songs with a `revision` greater than this. |
| `include_deleted` | off | With `1`, include deleted songs. Otherwise leave them out: a client that did not ask would import them. |
| `limit` | server's choice | The most songs to return. This server: 200, and never more than 1000. |

```json
{"songs": [{"uuid": "3f2b8c1e-5d0a-4c7e-9b1f-2a6d4e8f0c11", "title": "Amazing Grace",
            "last_modified": "2026-12-01T09:30:00", "openlyrics": "<song …>…</song>", "revision": 7,
            "pushed_by": "Church", "deleted": false, "received_at": "2026-12-01T09:31:12+00:00"}],
 "cursor": 7, "more": false}
```

- Each song needs `uuid`, `revision`, `title` and `openlyrics`. The plugin also uses `deleted`, `pushed_by` and
  `last_modified` when they are there.
- `cursor` is the `revision` of the last song returned, or `since` when there are none. It must be an integer.
- `more` is true when there are further songs. The plugin then asks again with `since` set to `cursor`, and stops if
  `cursor` did not increase.
- Keep every song available from `since=0`. The plugin can ask again from an earlier revision, for example to show a
  conflict or to compare versions before sending.

The settings *Status* calls this with `limit=1` and `since` set to the latest revision, only to see whether the token
is accepted.

## POST /api/songs/sync

Sends new, edited and deleted songs.

```json
{"client": "openlp-songsync", "version": "0.5.0", "protocol": 1, "instance": "Church",
 "songs": [
   {"uuid": "3f2b8c1e-5d0a-4c7e-9b1f-2a6d4e8f0c11", "title": "Amazing Grace",
    "last_modified": "2026-12-01T09:30:00", "openlyrics": "<song …>…</song>", "base_revision": 7},
   {"uuid": "b1d7a3f4-08c2-4e55-8f0e-6c9a1d2e3f40", "title": "Old Song", "deleted": true,
    "last_modified": "2026-12-01T09:32:00", "base_revision": 5}
 ]}
```

| Field | Meaning |
|-------|---------|
| `instance` | The sending computer's name. Store it as `pushed_by`. |
| `client`, `version`, `protocol` | The program sending, for logs. |
| `songs[].base_revision` | The server revision this change is based on, or null when the computer has none for the song. |
| `songs[].deleted` | True for a deletion, which has no `openlyrics`. Left out otherwise. |

The other song fields are as in the [data model](#data-model).

The plugin sends at most 200 songs and about 4 MB per request, or one song alone if it is larger. This server accepts
up to 10 MB. Check the whole request before storing anything, and store it in one transaction.

### Deciding what to do

For each song, in order, take the first line that applies:

| Situation | `status` | Store? |
|-----------|----------|--------|
| The server does not have the UUID, and it is a deletion | `unchanged` | No |
| The server does not have the UUID | `created` | Yes |
| It is a deletion, and the song is already deleted | `unchanged` | No |
| It is not a deletion, the stored song is not deleted, and `title` and `openlyrics` are the same | `unchanged` | No |
| `base_revision` equals the stored `revision` | `updated` | Yes |
| Anything else | `conflict` | **No** |

- **Storing** always takes a new revision.
- **Deleting** marks the song deleted and keeps its last title and lyrics, so it can be restored.
- **Restoring** is an ordinary push of a deleted song with the matching `base_revision`. It clears `deleted`, even
  when the lyrics are the same as before.

### Reply

```json
{"results": [
   {"uuid": "3f2b8c1e-5d0a-4c7e-9b1f-2a6d4e8f0c11", "status": "updated", "revision": 8, "title": "Amazing Grace"},
   {"uuid": "b1d7a3f4-08c2-4e55-8f0e-6c9a1d2e3f40", "status": "conflict", "revision": 6, "title": "Old Song"}
 ],
 "cursor": 8, "created": 0, "updated": 1, "unchanged": 0, "conflicts": 1}
```

Reply with HTTP 200 and one result per song, even when some or all are conflicts.

| Field | Meaning |
|-------|---------|
| `uuid` | The song's UUID, exactly as the plugin sent it. |
| `status` | From the table above. |
| `revision` | The song's revision now: the new one if stored, otherwise the stored one. Null for a deletion of a song the server never had. |
| `title` | The stored title for a deletion or a conflict. The plugin uses it to name a deleted song when it no longer knows its title. |

`cursor` and the totals are for information: the plugin does not read them.

After a `conflict` the plugin keeps its change unsent. Its next sync fetches the server's version and asks the user
which to keep.

## GET /api/songs

Every song, deleted ones included, as a JSON **list** (not an object). Each item has the fields of the data model
except `openlyrics`. The plugin needs `uuid`, `title`, `revision`, `deleted`, `pushed_by`, `last_modified` and
`received_at` to list the songs that can be restored.

## GET /api/songs/\<uuid\>

The last OpenLyrics XML of one song, deleted or not, as `application/xml` in UTF-8. 404 when there is no such song.

## Errors

Reply with a 4xx or 5xx code and a JSON message:

```json
{"error": "songs[0]: title must be a string"}
```

| Code | When | What the plugin does |
|------|------|----------------------|
| 400 | The request is not valid | Stops the sync and shows the HTTP error |
| 401, 403 | Missing, wrong or revoked token | Stops the sync. The settings *Status* says the token was rejected |
| 404 | No such song | Stops the restore and shows the HTTP error |
| 413 | The request is too large | Stops the sync and shows the HTTP error |
| 429 | Too many requests, or too many wrong tokens | Stops the sync and shows the text of `error` |
| 5xx | The server failed | Stops the sync and shows the HTTP error |

The plugin does not retry by itself. Batches accepted before an error stay sent. The rate limits of this server are
in its [README](README.md#rate-limits). They are optional, but a large first sync takes a few dozen requests in a row.

## Rules that protect the songs

A server that breaks one of these can lose or duplicate songs without any error:

1. **Never overwrite on a conflict.** If `base_revision` is not the stored revision, store nothing.
2. **Hand out revisions one request at a time.** Two pushes at once must not get the same number, nor both pass the
   `base_revision` check for the same song.
3. **Never remove a song's record.** Mark it deleted. Removing it hides the deletion from the other computers, and if
   it held the latest revision, makes them all start over.
4. **Change `server_id` when the data goes back in time,** such as after restoring a backup. Otherwise computers
   ahead of the backup skip changes.
5. **Return the lyrics exactly as received.** Reformatting the XML makes identical songs look different.

## Checking a server

Set the address and token, then run these in PowerShell 7:

```powershell
$server = 'http://127.0.0.1:8080'; $headers = @{ Authorization = 'Bearer dev-token' }
```

```powershell
Invoke-RestMethod "$server/health"
```

```powershell
Invoke-RestMethod "$server/api/songs/changes?since=0&include_deleted=1&limit=5" -Headers $headers
```

Then point the plugin at it. *Status* in *Settings > Configure OpenLP > SongSync* should turn green. Use a copy of your
song library, or an empty one, until you trust the server.

[test_server.py](../tests/test_server.py) has tests for the server in this folder, including the deletion and
conflict rules. [test_openapi.py](../tests/test_openapi.py) checks that
[openapi.yaml](openapi.yaml) and the examples here match it: update them together with the server.
