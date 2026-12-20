# SongSync server

A small server for the SongSync OpenLP plugin. It implements the plugin's v1 protocol (see the [main README](../README.md))
and stores songs in SQLite in a Docker volume. It runs two ways:

- **[Local testing](#run)** (`compose.yaml`): plain HTTP on port 8080, with the short token `dev-token`. Port 8080 is
  open to the local network, so other computers can sync with it at `http://<this computer's IP>:8080`. To keep it
  to this computer only, change the port in `compose.yaml` to `"127.0.0.1:8080:8080"`. Never expose this setup to
  the internet.
- **[On the internet](#on-the-internet)** (`compose.prod.yaml`): behind Caddy, which serves HTTPS with a free
  certificate, with a strong token required.

## Run

From this `server` folder:

```powershell
docker compose up -d --build
```

Then in OpenLP, under *Settings > Configure OpenLP > SongSync*:

- **Server URL:** `http://127.0.0.1:8080` on this computer, `http://<this computer's IP>:8080` on others
- **API token:** `dev-token` (set by `SONGSYNC_TOKEN` in `compose.yaml`)

*Status* in those settings should turn green (*Connected*). Run *Tools > Sync Songs* and open
<http://127.0.0.1:8080/> to see the songs (log in with any user name and `dev-token` as the password).

### Without Docker

With Python 3 (the Docker image uses 3.12), from this `server` folder:

```powershell
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
$env:SONGSYNC_DB = "$PWD\songsync.sqlite"; $env:SONGSYNC_TOKEN = 'dev-token'; $env:SONGSYNC_LOCAL_TESTING = '1'
.venv\Scripts\waitress-serve --host=127.0.0.1 --port=8080 app:app
```

## Configuration

| Variable                 | Default                 | Purpose                                                     |
|--------------------------|-------------------------|-------------------------------------------------------------|
| `SONGSYNC_TOKEN`         | empty                   | The API token. Required, and at least 32 characters, unless `SONGSYNC_LOCAL_TESTING` is `1`. |
| `SONGSYNC_LOCAL_TESTING` | empty                   | `1` allows an empty token (every request accepted) or a short one. Only for a server the internet cannot reach. |
| `SONGSYNC_OVERVIEW`      | `on`                    | `off` hides the overview page at `/`.                       |
| `SONGSYNC_TRUST_PROXY`   | empty                   | `1` counts clients by the address in `X-Forwarded-For`, for the rate limits. Only behind a proxy that is the only way in (as in `compose.prod.yaml`): otherwise clients could fake it. |
| `SONGSYNC_DB`            | `/data/songsync.sqlite` | The SQLite database file.                                   |

Without a token, or with one shorter than 32 characters, the server refuses to start (unless
`SONGSYNC_LOCAL_TESTING=1`) and says why in its log.

A request larger than 10 MB is refused (HTTP 413). The plugin pushes in batches of about 4 MB at most, so this
only matters for plugin versions from before batching, which send a whole library at once: update the plugin on
every computer before updating a server that holds a large library.

### Rate limits

Counted per client address, in memory (a restart clears them), with HTTP 429 and a `Retry-After` header:

- **Wrong tokens:** after 20 requests with a wrong API token within 15 minutes, the address is refused for the
  rest of those 15 minutes, even with the right token, so guessing learns nothing. `/health` still answers. A
  request with the right token clears the count, so typing mistakes do not add up. Requests without a token,
  such as a browser's first visit to the overview page, do not count.
- **Floods:** more than 600 requests a minute from one address are refused. A sync of a large library takes a
  few dozen.

Computers behind one internet connection share an address, so a computer with a wrong token can lock the others
out for up to 15 minutes. Fix its token, and they get in again once the window has passed.


## Endpoints

| Method | Path                        | Auth   | Purpose                                                    |
|--------|-----------------------------|--------|------------------------------------------------------------|
| GET    | `/api/songs/changes?since=` | Bearer | Songs changed after a revision (paged; follow `cursor`); `limit` (default 200, max 1000), `include_deleted=1` |
| POST   | `/api/songs/sync`           | Bearer | Push songs; per song `created/updated/unchanged/conflict`  |
| GET    | `/api/songs`                | Bearer | List songs, deleted ones included (no XML)                 |
| GET    | `/api/songs/<uuid>`         | Bearer | One song's last OpenLyrics XML, deleted or not             |
| GET    | `/`                         | Login  | HTML overview of songs and recent pushes                   |
| GET    | `/health`                   | none   | Liveness check, protocol, server ID, latest revision and `features` |

A missing or wrong token gets HTTP 401. The overview page asks the browser for a login instead: any user
name, the API token as the password (a bearer token works too). With no token set, it is open. Deleted songs are kept, marked deleted, so they can be restored; the overview page shows them as *(deleted)*.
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

## On the internet

`compose.prod.yaml` runs the server behind [Caddy](https://caddyserver.com/), which gets and renews a free HTTPS
certificate from Let's Encrypt and redirects `http://` to `https://`. Only Caddy is reachable from outside: the
server's port 8080 is not published, so nothing on the internet can reach it over plain HTTP. You need:

- A Linux machine reachable from the internet with Docker, such as the Oracle Cloud Always Free VM below.
- A domain name pointing at it, such as `songs.example.org`. A free subdomain from a dynamic DNS service such as
  [DuckDNS](https://www.duckdns.org/) works.
- Ports 80 and 443 open to it. Caddy needs port 80 to get the certificate.

### Oracle Cloud (Always Free)

1. **Create the VM.** In the Oracle Cloud console, *Compute > Instances > Create instance*:
   - Image: **Ubuntu 24.04**.
   - Shape: **VM.Standard.A1.Flex** (Ampere, ARM; 1 OCPU and 6 GB is plenty) or **VM.Standard.E2.1.Micro**
     (AMD), both Always Free.
   - Networking: a public subnet with *Assign a public IPv4 address* on.
   - SSH keys: upload your public key, or download the key pair it generates.

   Note the VM's public IP address once it runs.
2. **Open ports 80 and 443 in Oracle's network.** On the instance page, open the subnet, then its security list
   (or network security group), and *Add Ingress Rules*: source CIDR `0.0.0.0/0`, IP protocol TCP, destination
   port range `80,443`.
3. **Point the domain at the VM.** Set the domain's A record (or the DuckDNS subdomain) to the public IP.
4. **Open the same ports in the VM's own firewall.** Oracle's Ubuntu images block everything but SSH with
   iptables, in addition to the security list. Over SSH (`ssh ubuntu@<public IP>`):

   ```bash
   sudo iptables -I INPUT -p tcp -m multiport --dports 80,443 -m conntrack --ctstate NEW -j ACCEPT
   sudo netfilter-persistent save
   ```

5. **Install Docker and get the server:**

   ```bash
   sudo apt update && sudo apt install -y docker.io docker-compose-v2 git
   sudo usermod -aG docker $USER && newgrp docker
   git clone https://github.com/river-of-life-church/openlp-syncsongs.git
   cd openlp-syncsongs/server
   ```

6. **Set the domain and token:**

   ```bash
   cp .env.example .env && chmod 600 .env
   openssl rand -base64 32     # a new token: copy it
   nano .env                   # set SONGSYNC_DOMAIN and SONGSYNC_TOKEN
   ```

7. **Start it:**

   ```bash
   docker compose -f compose.prod.yaml up -d --build
   docker compose -f compose.prod.yaml logs -f   # Caddy logs "certificate obtained successfully"
   ```

   `https://<your domain>/health` should now answer in a browser.
8. **Connect OpenLP.** On each computer, in *Settings > Configure OpenLP > SongSync*: **Server URL**
   `https://<your domain>`, **API token** the token from step 6. *Status* turns green (*Connected*).

### Keeping it safe

- **The token is the only key.** Anyone with it can read and change every song. Keep `.env` private and send the
  token to the other computers by a private channel. If it leaks, set a new one in `.env`, run
  `docker compose -f compose.prod.yaml up -d`, and enter it on every computer.
- **Rate limits** slow down token guessing and request floods: see [Rate limits](#rate-limits).
- **The overview page** at `https://<your domain>/` asks for a login (any user name, the token as the password).
  Set `SONGSYNC_OVERVIEW=off` in `.env` to switch it off.
- **SSH:** keep key-only login (the default on Oracle's images) and install security updates
  (`sudo apt install unattended-upgrades`).
- **Backups:** all songs are in one SQLite file. To copy it off the VM safely while the server runs:

  ```bash
  docker compose -f compose.prod.yaml exec songsync python -c "import sqlite3; sqlite3.connect('/data/songsync.sqlite').backup(sqlite3.connect('/data/backup.sqlite'))"
  docker compose -f compose.prod.yaml cp songsync:/data/backup.sqlite ./songsync-backup.sqlite
  ```

- **Oracle may reclaim idle Always Free VMs**, and a sync server is idle most of the time. Check Oracle's current
  Always Free policy; upgrading the account to Pay As You Go, which still charges nothing for Always Free
  resources, is the usual way to avoid it.

### Update

```bash
cd openlp-syncsongs && git pull && cd server
docker compose -f compose.prod.yaml up -d --build
```

Songs, the server ID and the certificate are kept in Docker volumes. `docker compose -f compose.prod.yaml down -v`
deletes them all.
