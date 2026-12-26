# SongSync server

A small server for the SongSync OpenLP plugin. It implements the plugin's v1 protocol (see [API.md](API.md))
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
| `SONGSYNC_TOKEN`         | empty                   | The shared API token. Required, and at least 32 characters, unless `SONGSYNC_LOCAL_TESTING` is `1`. |
| `SONGSYNC_ADMIN_PASSWORD` | empty                  | The password of the admin pages at `/admin`, where each computer gets a token of its own. At least 16 characters, and not the same as `SONGSYNC_TOKEN`. Empty: no admin pages. |
| `SONGSYNC_SHARED_TOKEN_SYNC` | `on`                | `off` stops `SONGSYNC_TOKEN` from syncing, once every computer has a token of its own. |
| `SONGSYNC_LOCAL_TESTING` | empty                   | `1` allows an empty token (every request accepted) or a short one. Only for a server the internet cannot reach. |
| `SONGSYNC_OVERVIEW`      | `on`                    | `off` hides the overview pages, `/` (songs) and `/changes` (what each push changed). With admin pages, they are behind the admin sign-in. |
| `SONGSYNC_TRUST_PROXY`   | empty                   | `1` counts clients by the address in `X-Forwarded-For`, for the rate limits. Only behind a proxy that is the only way in (as in `compose.prod.yaml`): otherwise clients could fake it. |
| `SONGSYNC_DB`            | `/data/songsync.sqlite` | The SQLite database file.                                   |

Without a token, or with one shorter than 32 characters, the server refuses to start (unless
`SONGSYNC_LOCAL_TESTING=1`) and says why in its log.

A request larger than 10 MB is refused (HTTP 413). The plugin pushes in batches of about 4 MB at most, so this
only matters for plugin versions from before batching, which send a whole library at once: update the plugin on
every computer before updating a server that holds a large library.

### Rate limits

Counted per client address, in memory (a restart clears them), with HTTP 429 and a `Retry-After` header:

- **Wrong tokens and passwords:** after 20 requests with a wrong API token or admin password within 15 minutes, the address is refused for the
  rest of those 15 minutes, even with the right token, so guessing learns nothing. `/health` still answers. A
  request with the right token clears the count, so typing mistakes do not add up. Requests without a token,
  such as a browser's first visit to the overview page, do not count.
- **Floods:** more than 600 requests a minute from one address are refused. A sync of a large library takes a
  few dozen.

Computers behind one internet connection share an address, so a computer with a wrong token can lock the others
out for up to 15 minutes. Fix its token, and they get in again once the window has passed.


## Endpoints

[API.md](API.md) describes the API in full, for changing this server or writing another, and
[openapi.yaml](openapi.yaml) is its OpenAPI spec.

| Method | Path                        | Auth   | Purpose                                                    |
|--------|-----------------------------|--------|------------------------------------------------------------|
| GET    | `/api/songs/changes?since=` | Bearer | Songs changed after a revision (paged; follow `cursor`); `limit` (default 200, max 1000), `include_deleted=1` |
| POST   | `/api/songs/sync`           | Bearer | Push songs; per song `created/updated/unchanged/conflict`  |
| GET    | `/api/songs`                | Bearer | List songs, deleted ones included (no XML)                 |
| GET    | `/api/songs/<uuid>`         | Bearer | One song's last OpenLyrics XML, deleted or not             |
| GET    | `/`                         | Login  | HTML list of the songs, deleted ones included              |
| GET    | `/changes`                  | Login  | HTML log of the pushes that changed something, newest first, 50 a page; `all=1` for every push |
| GET    | `/changes/<id>`             | Login  | One push with all of its songs                             |
| GET    | `/admin`                    | Admin  | Computer tokens: add, list, revoke (with `SONGSYNC_ADMIN_PASSWORD`) |
| GET    | `/health`                   | none   | Liveness check, protocol, server ID, latest revision and `features` |

A missing, wrong or revoked token gets HTTP 401. Without admin pages, the overview page asks the browser for a
login instead: any user name, the shared token as the password (a bearer token works too). With no token set, it
is open. With admin pages, it needs the admin sign-in. Deleted songs are kept, marked deleted, so they can be restored; the overview page shows them as *(deleted)*.
Songs are keyed by the UUID the plugin assigns. Each stored change gets the next revision number; an update
is only stored when its `base_revision` matches the current one, otherwise it is reported as a `conflict`.
The database gets a random server ID when it is first created. `docker compose down -v` deletes it, and the
next start gets a new ID, so the plugin knows to send everything again.

The changes page shows what each push did to which songs. An edited song opens to show the words that changed in its
title, lyrics, verse order and authors. For this the server keeps both versions of every changed song, in the
`song_history` table, from the first push after this feature was added: earlier pushes only have their totals. The
history is never deleted, so the database and its backups grow a little with each change.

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
   git clone --branch main https://github.com/almiraquinojr/openlp-toolbox.git
   cd openlp-toolbox/songsync/server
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

### Computer tokens

Each computer can sync with a token of its own, so one lost or leaked token is revoked without touching the
others. The plugin needs no change: paste the computer's token into its *API token* setting. The server keeps
only a SHA-256 hash of each token, so it cannot show one again, and a copy of the database reveals none.

**On the admin pages.** Set `SONGSYNC_ADMIN_PASSWORD` in `.env` (`openssl rand -base64 24`), run
`docker compose -f compose.prod.yaml up -d`, and open `https://<your domain>/admin`. *Add computer* shows the new
token once, with a copy button; *Revoke* stops it from the next request. The page also says when the shared token
was last used, and by which computers.

The admin pages sign in with their own password, never with a token. The sign-in cookie is HTTPS-only, hidden
from scripts and never sent by requests that start on another site, and every form carries a one-time value, so
another site cannot add or revoke tokens through your browser. After 30 minutes without a request you are signed
out. Wrong passwords count towards the same lockout as wrong tokens. Changing the password signs everyone out.

**From the command line,** on the VM, with or without the admin pages:

```bash
./token.sh add "Main hall laptop"     # prints the new token once
./token.sh list                       # names, created, last used, active or revoked
./token.sh revoke "Main hall laptop"  # refused from its next request
```

**Switching over** from the shared token: give every computer its own token while the shared one still works.
When the admin page no longer names any computer using the shared token, set `SONGSYNC_SHARED_TOKEN_SYNC=off` in
`.env` and run `docker compose -f compose.prod.yaml up -d`.

### Keeping it safe

- **Tokens are keys.** Anyone with a token can read and change every song. Keep `.env` private and send tokens to
  the computers by a private channel. If a computer token leaks, revoke it and add a new one. If the shared token
  leaks, set a new one in `.env`, run `docker compose -f compose.prod.yaml up -d`, and enter it on every computer
  that still uses it.
- **The admin password** can make tokens, so it is the most valuable secret: keep it in a password manager.
- **Rate limits** slow down token guessing and request floods: see [Rate limits](#rate-limits).
- **The overview page** at `https://<your domain>/` asks for the admin sign-in, or, without admin pages, a login
  with the shared token as the password. Set `SONGSYNC_OVERVIEW=off` in `.env` to switch it off.
- **SSH:** keep key-only login (the default on Oracle's images) and install security updates
  (`sudo apt install unattended-upgrades`).
- **Backups:** all songs are in one SQLite file. Back it up every night: see [Backups](#backups).
- **Oracle may reclaim idle Always Free VMs**, and a sync server is idle most of the time. Check Oracle's current
  Always Free policy; upgrading the account to Pay As You Go, which still charges nothing for Always Free
  resources, is the usual way to avoid it.

### Backups

`backup.sh` makes a consistent copy of the database while the server runs, checks it, and keeps it gzipped in
`~/songsync-backups/` on the VM, the newest 14. Set a bucket and it also uploads each copy to Oracle Cloud Object
Storage, so the songs survive losing the VM. The VM signs in to Object Storage as itself (an *instance principal*),
so no keys are stored on it, and it may only add backups: it cannot read, replace or delete them, so someone who
breaks into the VM cannot destroy them either.

| Variable                 | Default              | Purpose                                                        |
|--------------------------|----------------------|----------------------------------------------------------------|
| `SONGSYNC_BACKUP_BUCKET` | empty                | The Object Storage bucket to upload to. Empty: copies stay on the VM only. |
| `SONGSYNC_BACKUP_KEEP`   | `14`                 | How many copies to keep on the VM.                             |
| `SONGSYNC_BACKUP_DIR`    | `~/songsync-backups` | Where on the VM.                                               |

They are read from the environment or from `.env`.

**Set up the upload** (once, in the Oracle Cloud console):

1. **Create the bucket.** *Storage > Buckets > Create Bucket*, name `songsync-backups`, *Standard* tier. Buckets
   are private unless you change it; leave it that way. Note the compartment it is in. A gzipped backup is about 0.5 MB
   per thousand songs, far inside the Always Free storage.
2. **Delete old backups automatically.** In the bucket, *Lifecycle Policy Rules > Create Rule*: *Delete*, objects
   older than 90 days. Object Storage needs a policy to do this for you: under *Identity & Security > Policies*,
   create one in the same compartment with this statement, using your region's identifier (shown in the console's
   region menu, such as `uk-london-1`):

   ```text
   Allow service objectstorage-<region identifier> to manage object-family in compartment <compartment>
   ```

3. **Let the VM sign in as itself.** *Identity & Security > Domains*, your domain (*Default*), *Dynamic groups >
   Create dynamic group*: name `songsync-backup`, matching rule (the OCID is on the VM's instance page):

   ```text
   instance.id = '<the VM's OCID>'
   ```

4. **Let it add backups, and nothing else.** *Identity & Security > Policies > Create Policy*, in the bucket's
   compartment:

   ```text
   Allow dynamic-group songsync-backup to manage objects in compartment <compartment> where all {target.bucket.name = 'songsync-backups', any {request.permission = 'OBJECT_CREATE', request.permission = 'OBJECT_INSPECT'}}
   ```

   For a bucket in the root compartment, write `in tenancy` instead of `in compartment <compartment>`.

**Then on the VM:**

```bash
sudo apt install -y python3-venv
python3 -m venv ~/oci-cli && ~/oci-cli/bin/pip install oci-cli
OCI_CLI_AUTH=instance_principal ~/oci-cli/bin/oci os ns get    # prints your namespace: the sign-in works
cd ~/openlp-toolbox/songsync/server
echo 'SONGSYNC_BACKUP_BUCKET=songsync-backups' >> .env
./backup.sh                                                     # "saved ..." and "uploaded ..."
```

The new object should be in the bucket. A new policy can take a minute or two to apply. Then run it every night
at 03:15 (UTC on Oracle's images): `crontab -e`, and add

```text
15 3 * * * $HOME/openlp-toolbox/songsync/server/backup.sh >> $HOME/songsync-backups/backup.log 2>&1
```

Check `~/songsync-backups/backup.log` now and then: it ends with `uploaded ...` after every good night.

**Restore** (this replaces every song on the server):

```bash
cd ~/openlp-toolbox/songsync/server
./restore.sh ~/songsync-backups/songsync-20261220-031500.sqlite.gz
```

It backs up the current database first, checks the backup, restores it and restarts the server. It keeps the
computer tokens as they are now, so a token revoked since the backup stays revoked. The restored
database gets a new server ID, so every computer starts over on its next sync: it fetches the restored songs and
sends its own again, keeping their UUIDs, so nothing is duplicated and songs changed since the backup come back
from the computers that have them.

To restore from the bucket, for example on a new VM: the VM cannot read the bucket, by design. Download the
object in the console (the bucket's *Objects*, the backup's menu, *Download*), copy it over with
`scp songsync-....sqlite.gz ubuntu@<public IP>:~/`, and run `./restore.sh ~/songsync-....sqlite.gz`.

### Update

A server installed before the project was renamed has its folder in `~/openlp-plugins`. Leave it there, and use that name
in the commands here.

```bash
cd ~/openlp-toolbox && git pull && cd songsync/server
docker compose -f compose.prod.yaml up -d --build
```

Songs, the server ID and the certificate are kept in Docker volumes. `docker compose -f compose.prod.yaml down -v`
deletes them all.
