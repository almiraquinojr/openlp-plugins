# SongSync test server

A minimal server for testing the SongSync OpenLP plugin locally. It implements the plugin's v1 protocol (see the [main README](../README.md)),
stores songs in SQLite in a Docker volume, and lists them at <http://127.0.0.1:8080/>.
It is for testing only. Port 8080 is open to the local network, so other computers can sync with it at
`http://<this computer's IP>:8080`. Anyone on that network can see the overview page, which has no login.
To keep it to this computer only, change the port in `compose.yaml` to `"127.0.0.1:8080:8080"`.

## Run

From this `server` folder:

```powershell
docker compose up -d --build
```

Then in OpenLP, under *Settings > Configure OpenLP > SongSync*:

- **Server URL:** `http://127.0.0.1:8080` on this computer, `http://<this computer's IP>:8080` on others
- **API token:** `dev-token` (set by `SONGSYNC_TOKEN` in `compose.yaml`)

*Status* in those settings should turn green (*Connected*). Run *Tools > Sync Songs* and reload
<http://127.0.0.1:8080/>.

### Without Docker

With Python 3 (the Docker image uses 3.12), from this `server` folder:

```powershell
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
$env:SONGSYNC_DB = "$PWD\songsync.sqlite"; $env:SONGSYNC_TOKEN = 'dev-token'
.venv\Scripts\waitress-serve --host=127.0.0.1 --port=8080 app:app
```

## Configuration

| Variable         | Default                 | Purpose                                                     |
|------------------|-------------------------|-------------------------------------------------------------|
| `SONGSYNC_TOKEN` | empty                   | The API token. Empty: every request is accepted, no token needed. |
| `SONGSYNC_DB`    | `/data/songsync.sqlite` | The SQLite database file.                                   |

A push larger than 50 MB is refused.

## Endpoints

| Method | Path                        | Auth   | Purpose                                                    |
|--------|-----------------------------|--------|------------------------------------------------------------|
| GET    | `/api/songs/changes?since=` | Bearer | Songs changed after a revision (paged; follow `cursor`); `limit` (default 200, max 1000), `include_deleted=1` |
| POST   | `/api/songs/sync`           | Bearer | Push songs; per song `created/updated/unchanged/conflict`  |
| GET    | `/api/songs`                | Bearer | List songs, deleted ones included (no XML)                 |
| GET    | `/api/songs/<uuid>`         | Bearer | One song's last OpenLyrics XML, deleted or not             |
| GET    | `/`                         | none   | HTML overview of songs and recent pushes                   |
| GET    | `/health`                   | none   | Liveness check, protocol, server ID, latest revision and `features` |

A missing or wrong token gets HTTP 401. Deleted songs are kept, marked deleted, so they can be restored; the overview page shows them as *(deleted)*.
Songs are keyed by the UUID the plugin assigns. Each stored change gets the next revision number; an update
is only stored when its `base_revision` matches the current one, otherwise it is reported as a `conflict`.
The database gets a random server ID when it is first created. `docker compose down -v` deletes it, and the
next start gets a new ID, so the plugin knows to send everything again.
Data stored by the old v0 server (keyed by OpenLP's local ids) is discarded on first start.

## Manage

```powershell
docker compose logs -f          # follow the log
docker compose down             # stop (keeps data)
docker compose down -v          # stop and delete all stored songs
```
