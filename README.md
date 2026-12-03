# DineCaptain

A white-labelled, multi-tenant cloud restaurant platform: guest QR ordering, waiter and kitchen apps,
a live floor, and an E-Operator that turns camera and operational signals into actionable tasks.

> **Status: Phase 6 (ready to deploy; not yet on a server).** Restaurants can sign up, set up their brand, staff, floor plan, menu,
> stations and shifts. Guests scan the QR on their table (`/t/<token>`) to order, call for service, split the bill and
> pay; the kitchen works from `/kds`; waiters get tasks on `/staff` with automatic escalation; managers watch the live
> floor; the cashier issues bills, takes payments and closes the till at `/app/billing`; owners get a daily report and
> E-Operator's plain-language briefing. Inventory at `/app/inventory` takes stock off as orders come in and
> takes a dish off the menu when it can't be made. Existing CCTV can be connected at `/app/cameras` so a raised hand or an
> ungreeted table becomes a task for staff. Every restaurant's data is isolated by Postgres row-level security.
>
> **QR codes and addresses:** owners print branded table cards and a restaurant menu code at `/app/qr`, choose whether
> staff open tables before a code works, rename their included `<name>` address without breaking printed codes, and connect
> their own domain or subdomain with step-by-step DNS help they can forward to their web person.
>
> **Online payments run on a built-in test gateway: no real money moves.** A real provider is connected once a
> merchant account exists.
>
> **Cameras are a pilot.** The logic is tested on scripted scenes, not yet on real footage; see
> [docs/VISION_EVAL.md](docs/VISION_EVAL.md) and [services/vision](services/vision/README.md). Cameras only suggest:
> they never open, close or bill a table.
>
> **Deployment** is scripted and checked in CI: [docs/DEPLOY.md](docs/DEPLOY.md). Restaurants can connect their own
> domain under Settings once the platform is on its public address.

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
cd services/api && uv run pytest                     # API: auth, isolation, ordering, escalation, billing, payments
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
