# DineCaptain architecture

One multi-tenant cloud application serves every restaurant. All processing, including camera analysis, runs in the
cloud; the only thing at a restaurant is an optional site connector (no AI) for cameras on its private network.

```
Guests' phones ─┐                       ┌─ Web (Caddy + React app) ─┐
Staff devices ──┼─ HTTPS ─ shared edge ─┤                           ├─ API (FastAPI) ── PostgreSQL 16 (RLS)
Restaurant PC ──┘   proxy (on-demand    └───────────────────────────┘        │
 (site connector)    TLS for custom                                          ├─ scheduler (escalations, push,
                     domains)                                                │   late food, WhatsApp, domains, health)
                                                                             └─ vision worker (optional, cloud)
```

## Services (docker-compose.prod.yml)

| Service | What it does |
|---|---|
| `web` | Caddy serving the built React app and proxying `/api/*` (and `/media/*` when the media server runs). Behind the shared edge it serves plain HTTP; the edge does TLS. |
| `api` | FastAPI: every business rule, auth, tenancy, and a background scheduler (escalations, Web Push, late-food alerts, WhatsApp, domain re-checks, server health). |
| `db` | PostgreSQL 16. Row-level security on every tenant table (`app.tenant_id`), plus a restrictive branch policy (`app.outlet_id`). |
| `vision` (profile) | Cloud camera worker: S0 change watcher → S1 YOLOX person detector → pose only for people at tables → S2 table rules. |
| `media` (profile) | MediaMTX for relayed video, when the restaurant's video port can be opened. Not needed for picture mode. |

## Tenancy and isolation

- A **tenant** is a restaurant business; an **outlet** is a branch. Every scoped row carries `tenant_id`, and branch rows carry `outlet_id`.
- The API sets `app.tenant_id` (and `app.outlet_id` for the session's branch) in each transaction; Postgres policies do the filtering, so a wrong query can't leak another restaurant's rows.
- Cross-tenant lookups that must happen without a tenant (QR codes, hostnames, tokens, background jobs) go through narrow `security definer` functions in the `app` schema.
- Guests get a short-lived token bound to one dining session; staff use cookie sessions with CSRF protection.

## Domains

Each restaurant gets `<name>.dinecaptain.com`; owners can add their own domain (CNAME + TXT ownership record). The edge
proxy asks the API (`/api/internal/tls-ask`) before issuing a certificate, so only verified names get one. Domain checks
query public resolvers directly.

## Cameras (SAI-style connector)

- **Picture mode (default):** the connector on a restaurant PC reads each camera on the LAN with ffmpeg and posts about
  one JPEG a second to `/api/v1/connector/frames/{camera}` over outgoing HTTPS. Only the newest picture is kept
  (`camera_frames`). The cloud worker reads it from `/vision/frames/{camera}`; managers see a near-live view.
- **Video relay (optional):** when the media server's RTSP(S) port is open, the connector relays video unchanged and
  the worker reads it inside the private network; live view is HLS.
- Pairing: a manager makes a one-time 8-character code; the connector exchanges it for its own token.

## Real time

Server-sent events (`/ops/events`) driven by Postgres `LISTEN/NOTIFY`; screens refetch on events. Web Push (VAPID,
RFC 8291) reaches staff phones for tasks and late food; messages are queued in the same transaction and sent by the scheduler.

## Money

Integer paise everywhere; bills are immutable once issued (price snapshots, per-outlet invoice sequence); payments and
refunds are idempotent; loyalty is an append-only ledger.
