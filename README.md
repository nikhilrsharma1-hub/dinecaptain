# DineCaptain

A white-labelled, multi-tenant cloud restaurant platform: guest QR ordering, waiter and kitchen apps,
a live floor, and an E-Operator that turns camera and operational signals into actionable tasks.

> **Status: Phase 3 (live operations).** Restaurants can sign up, set up their profile and brand, invite staff,
> draw their floor plan, build and publish a menu, define kitchen stations, and set shifts with who covers each
> section. Guests scan the QR on their table (`/t/<token>`) to order and call for service; the kitchen works from
> the display at `/kds`; waiters get tasks on `/staff` with automatic escalation; managers watch the room on the
> live floor. Every restaurant's data is isolated by Postgres row-level security. Billing and payments come next;
> the design prototype for later screens is at `/prototype` (demo data only).

## Run it

**Everything in containers** (Postgres, API, web behind Caddy):

```bash
docker compose up --build        # then open http://localhost:8080
bash infra/smoke.sh               # optional: signs up a test restaurant through the stack
```

**For development** (hot reload). Needs Postgres 16, Python 3.13 with [uv](https://docs.astral.sh/uv/), Node 22 with pnpm:

```bash
psql -U postgres -c "create database dinecaptain" && psql -U postgres dinecaptain -f infra/postgres/init.sql
cd services/api && cp .env.example .env && uv sync && uv run alembic upgrade head
uv run uvicorn app.main:app --reload --port 8000     # API docs at http://localhost:8000/api/docs
cd ../.. && pnpm install && pnpm dev                 # http://localhost:5173 (proxies /api to :8000)
```

Without SMTP settings, emails (password resets, invites) are not sent: they are logged by the API and listed at
`/api/v1/dev/outbox` (development and test only).

## Tests

```bash
cd services/api && uv run pytest                     # API: auth, sessions, CSRF, invites, roles, cross-tenant isolation
cd apps/web && pnpm test                             # unit tests (Vitest)
pnpm e2e:app                                         # browser end-to-end on a fresh database, with axe checks
pnpm build:prototype && pnpm e2e                     # prototype flow + axe
```

API tests and `e2e:app` create their own databases; point `TEST_ADMIN_URL` at a Postgres superuser
(default `postgresql://postgres@127.0.0.1:5432/postgres`).

## Layout

| Path | What |
| --- | --- |
| `services/api` | FastAPI app, Alembic migrations, tests |
| `apps/web` | React app (`src/app`), shared UI kit (`src/ui`), design prototype (`src/proto`) |
| `infra` | Postgres role setup, Caddy config, smoke test |
| `docs` | Design system, plan, architecture decisions |

## Prototype screens (at `/prototype`)

| Route | Screen | Device |
| --- | --- | --- |
| `#eoperator` | E-Operator home: live briefing, Ask E-Operator, attention queue, kitchen load, camera coverage | Desktop / tablet |
| `#floor` | Live floor with table detail showing each state dimension separately | Desktop / tablet |
| `#guest` | Guest QR app: menu, modifiers, cart, live order status, service requests, bill with GST, tip and split | Phone, restaurant-branded |
| `#waiter` | Waiter app: task inbox with escalation timers, my tables, quick order, Hindi | Phone |
| `#kitchen` | Kitchen display: item-level tickets by station, timers against targets, allergy flags, all-day counts | Wall tablet, dark |
| `#flow` | Guest, kitchen and waiter side by side on one live service (screens 1536 px and wider) | Desktop |

All screens share one in-browser simulation (`apps/web/src/proto/store.ts`), so an order placed on the guest
phone appears on the kitchen display, and food marked ready becomes a pickup task on the waiter's phone.

## Docs

- [Design system](docs/DESIGN_SYSTEM.md)
- [Implementation plan](docs/IMPLEMENTATION.md)
- [Architecture decisions](docs/adr/): [stack and data layer](docs/adr/0001-stack-and-data-layer.md), [sessions](docs/adr/0002-sessions.md)
- [SAI reuse review](docs/SAI_REUSE.md)
