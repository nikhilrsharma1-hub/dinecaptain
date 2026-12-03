# Deploying DineCaptain to a server

A step-by-step runbook for one Linux server (the plan is the existing Hostinger VPS). Everything here is scripted
and has been exercised in CI on a throwaway machine. **It has not yet been run on the real server**: that needs the
owner's go-ahead and the details listed under "What is needed from the owner".

## What runs where

```
internet ──443──> web (Caddy: HTTPS, static app) ──> api (FastAPI) ──> db (Postgres 16)
                                                        │
                      vision worker (on site, or here) ─┘  outbound HTTPS only
```

- Only the web server publishes ports (80, 443). The database has no route to the internet.
- One install serves every restaurant: the platform address (`APP_HOST`), each restaurant's included address
  (`<name>.BASE_DOMAIN`) and any custom domains a restaurant has proven it owns.
- Certificates are issued automatically, and only for addresses the API confirms are live.

## What is needed from the owner

| Needed | Why |
| --- | --- |
| SSH access to the server (or someone to run these steps) | To install and start the stack |
| The base domain, and DNS access for it | `app.<domain>`, `edge.<domain>` and `*.<domain>` must point at the server |
| An SMTP account (host, user, password, from address) | Sign-up, password reset and staff invites send email |
| Somewhere off the server for backups (any S3-compatible bucket, Backblaze, Google Drive…) | A backup on the same disk is lost with the disk |
| A decision if ports 80/443 are already used on the server | See "If the server already hosts other sites" |

## 1. Look before touching (changes nothing)

```bash
git clone https://github.com/nikhilrsharma1-hub/dinecaptain.git && cd dinecaptain
bash infra/deploy/preflight.sh app.example.com
```

It reports the OS, CPU, memory, disk, Docker, what already runs there, whether ports 80 and 443 are free, and whether
DNS points at the server. Sort out anything it lists under "to sort out first".

Sizing: allow about 3.5 GB of memory (database 2 GB, API 1 GB, web 256 MB) and 20 GB of disk, before cameras.
A camera worker on the same server adds 2 CPUs and 2 GB by default, and only suits a few cameras without a GPU.

## 2. DNS

| Record | Name | Value |
| --- | --- | --- |
| A | `app.example.com` | the server's address |
| A | `edge.example.com` | the server's address |
| A | `*.example.com` | the server's address |

## 3. Settings

```bash
cp infra/deploy/.env.production.example infra/deploy/.env
chmod 600 infra/deploy/.env
nano infra/deploy/.env        # addresses, three secrets, SMTP, backup key
```

Backup key: on **your own computer**, not the server, run `age-keygen -o dinecaptain-backup-key.txt`. Put the
public key it prints (starts with `age1`) in `BACKUP_AGE_RECIPIENT`. Keep the file somewhere safe (a password
manager). The server can then make backups but cannot read them, and neither can anyone who breaks into it.

## 4. Start

```bash
infra/deploy/deploy.sh
```

It checks the settings, backs up the database if there is one, builds this version, starts it, waits until it is
healthy, and records the version. The first start requests certificates, which can take a minute.

Then check from your own computer:

```bash
bash infra/smoke.sh https://app.example.com      # signs up a throwaway restaurant and reads it back
```

## 5. Backups, every night

```bash
sudo apt install age rclone        # rclone only if using an off-server copy
rclone config                      # once, to describe where copies go; then set BACKUP_REMOTE in .env
( crontab -l 2>/dev/null; echo "15 21 * * * cd $PWD && infra/backup/backup.sh >> /var/log/dinecaptain-backup.log 2>&1" ) | crontab -
```

(21:15 UTC is 02:45 in India.) Each run writes one encrypted file with a checksum, copies it off the server if
`BACKUP_REMOTE` is set, and then removes local files older than `BACKUP_KEEP_DAYS`.

**Prove a restore works** (do this once after the first backup, then monthly). On a machine that has the private key:

```bash
BACKUP_AGE_IDENTITY=~/dinecaptain-backup-key.txt infra/backup/restore-drill.sh
```

It restores the newest backup into a scratch database, checks the schema version, table count, row counts, and
that row-level security is still forced on every tenant table, then removes the scratch database. CI runs the same
drill on every change.

## Updating

```bash
git pull && infra/deploy/deploy.sh
```

If the new version does not come up healthy, the script starts the previous one again by itself.

## Going back

- **The new version misbehaves:** `infra/deploy/rollback.sh` starts the previous version's containers. The
  database is left as it is; database changes are written so the previous version keeps working.
- **Data is wrong or lost:** restore a backup. This replaces everything since that backup.

```bash
docker compose -f docker-compose.prod.yml --env-file infra/deploy/.env stop api
BACKUP_AGE_IDENTITY=/path/to/key.txt CONFIRM=dinecaptain infra/backup/restore.sh /var/backups/dinecaptain/<file>.dump.age dinecaptain --replace
docker compose -f docker-compose.prod.yml --env-file infra/deploy/.env start api
```

## Watching it

- Health: `https://app.example.com/api/health` answers 200 with `"db":"ok"`, or 503. Point any uptime monitor at it.
- Logs: `docker compose -f docker-compose.prod.yml logs -f api` (one JSON line per request, with a request id that
  also appears in every error shown to users). Logs rotate at 100 MB per service.
- Containers restart by themselves after a crash or a reboot.
- Disk: backups and the database volume are what grow. `df -h` and `du -sh /var/backups/dinecaptain`.

Not set up yet: metrics dashboards and alerting beyond an uptime check.

## Custom domains

Set `EDGE_HOSTNAME` (for example `edge.example.com`). An owner then adds their domain under Settings, creates the
two DNS records shown, and presses "Check DNS now". The domain goes live, with HTTPS, only when both records are
right. Printed QR codes always use the platform address, so they keep working whatever happens to a custom domain.

## Cameras

Most restaurants run the vision worker on a small computer on site (see `services/vision/README.md`); nothing
needs opening on the restaurant's network.

To read cameras on this server instead:

- **Worker:** put a YOLOX person model at `./models/person.onnx` and a pose model at `./models/pose.onnx`, set
  `DCV_TOKEN` in `.env`, and add `--profile vision` to the compose commands. `VISION_CPUS`, `VISION_MEMORY` and
  `VISION_THREADS` keep it inside a fixed budget on a shared server.
- **Media server (relayed cameras and live view):** add `--profile media` and set in `.env`
  `MEDIA_RTSP_INTERNAL=rtsp://dinecaptain-media:8554`. It turns on "Watch live" (HLS through this site's own
  address at `/media/`, nothing else exposed) and lets the cloud worker read relayed cameras inside the private
  network. Every publish and view is checked by the API with a short-lived token for that one camera.
- **Site connectors at restaurants** push their cameras in over RTSP, so the media server's RTSP port must be
  reachable from outside: publish it (ideally as RTSPS with a certificate) on a port the host firewall allows, then
  set `MEDIA_PUBLISH_URL` (for example `rtsps://media.dinecaptain.com:8322`). Until it is set, connectors wait and
  the Cameras page says relaying isn't open. On a shared server this is a firewall change for the host's owner.

## If the server already hosts other sites

Automatic HTTPS for restaurants' own domains needs DineCaptain's web server to receive port 443 directly.

- **Ports 80/443 free:** nothing to do.
- **Another Caddy already holds them (a shared "edge" proxy):** run DineCaptain behind it. The edge issues the
  certificates and forwards DineCaptain's hostnames over its Docker network. DineCaptain publishes no ports.
  This is tested in CI (`stack-edge` job). Do not stop the existing service to free the ports.

  1. In `infra/deploy/.env`, uncomment and fill in the shared-proxy lines:
     ```
     COMPOSE_OVERRIDE=docker-compose.edge.yml
     EDGE_NETWORK=edge                 # the edge's Docker network
     EDGE_ALIAS=dinecaptain-web        # unique per install on the server
     COMPOSE_PROJECT_NAME=dinecaptain  # unique per install on the server
     ```
     `deploy.sh`, `rollback.sh` and the backup scripts pick up the override by themselves.
  2. Add a site file to the edge and reload it. In outline:
     ```
     # one global option in the edge's main Caddyfile:
     #   on_demand_tls { ask http://dinecaptain-web:8081/api/internal/tls-ask }
     app.example.com, edge.example.com {
     	reverse_proxy dinecaptain-web:80
     }
     *.example.com {
     	tls {
     		on_demand
     	}
     	reverse_proxy dinecaptain-web:80
     }
     https:// {            # restaurants' own verified domains
     	tls {
     		on_demand
     	}
     	reverse_proxy dinecaptain-web:80
     }
     ```
     The ask port (8081) answers only the certificate check and is reachable only on the edge's network.
     `*.example.com` gets one certificate per restaurant address on demand, not a wildcard certificate, so
     no DNS plugin is needed. Validate (`caddy validate`) before reloading, and check the edge's other sites
     before and after.
  3. Names on a shared network: other projects may also have containers called `web` or `api` there. The
     override gives DineCaptain's API a name of its own (`dinecaptain-api-upstream`) on its private network,
     and the web server proxies to that, never to the plain name `api`.
- **Another kind of web server holds them (nginx, Traefik):** either route by hostname at the TCP level to
  DineCaptain (set `HTTP_PORT`/`HTTPS_PORT` to spare ports), or adapt the steps above for that server.

## What has and has not been proven

| | |
| --- | --- |
| Production stack starts, serves HTTPS, issues a certificate for a restaurant's address, refuses an unknown one | CI, every change (`stack-prod` job, test certificates) |
| Backup, restore and restore drill | CI, every change, and locally |
| Load | Measured in the build sandbox only: `docs/LOAD_TEST.md` |
| Real certificates from Let's Encrypt, real DNS, real SMTP, the actual server | **Not yet.** Needs the server |
