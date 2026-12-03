# Implementation plan

Full reasoning, risks and open decisions are in the planning doc shared in the project thread. Summary:

| Phase | Scope | Exit gate |
| --- | --- | --- |
| 0 Design first | Design system, clickable prototype of 5 key screens, ADRs, SAI review | Product owner signs off the prototypes |
| 1 Foundation | Monorepo, CI, Docker Compose, Postgres, Redis, FastAPI; signup/login/reset/logout; tenants, roles, row-level security; default workspace URL | Cross-tenant isolation tests pass |
| 2 Restaurant setup | Resumable onboarding, floor editor, tables, staff invites, shifts, assignments, menu builder | Demo restaurant set up entirely in the UI |
| 3 Live operations | Guest QR PWA, waiter PWA, station KDS, orders with idempotency + outbox, unified tasks, escalation, realtime + push | QR order reaches the right station and waiter |
| 4 Checkout + E-Operator | Bills, splits, cash + gateway sandbox, refunds, shift close, table reset, briefings, owner reports | Full dining session passes end to end |
| 5 Cameras + vision | Media ingress, camera registry, connector, mapping studio, occupancy, raised hand, camera health | Precision, recall and latency measured on fixtures |
| 6 Production deploy | Staging on the VPS, base and custom domains, on-demand TLS, backups, restore drill, security review, load test | Restore drill and load test pass |
| 7 Expansion | Staff entry/exit, kitchen pass, hygiene/safety, inventory, POS adapters, multi-outlet | Each module validated on site |

## Phase 0 checklist

- [x] Design tokens, light and dark, with automated contrast checks
- [x] White-label brand derivation with AA guarantee (unit tested)
- [x] Clickable prototype: E-Operator, live floor, guest app, waiter app, kitchen display, service flow
- [x] Shared simulation: item-level routing, task state machine, escalation (30 s reminder, 60 s backup, 120 s captain)
- [x] Playwright end-to-end flow (guest → kitchen → waiter) and axe accessibility scans on every screen, phone and desktop
- [x] ADR 0001 (stack and data layer), SAI reuse review
- [x] Product owner sign-off on the look (2026-12-03: "Continue to create")

## Phase 1 checklist

- [x] FastAPI service with typed errors, request IDs, JSON logs, health check, OpenAPI at `/api/docs` (not in production)
- [x] Postgres schema via Alembic: users, sessions, resets, profiles, tenants, domains, outlets, memberships, branding, onboarding, invites, audit log, email outbox
- [x] Row-level security on every tenant table, forced, with the API connecting as `dc_app` (no owner rights, no `BYPASSRLS`)
- [x] Sign-up creates the restaurant in one transaction: tenant, default address `{slug}.{base domain}`, first outlet, owner, branding, 12 onboarding steps
- [x] Login, logout, sign out everywhere, forgot and reset password, change password, profile ([ADR 0002](adr/0002-sessions.md))
- [x] Staff invites by email (and shareable link), accept as new or existing user, roles, deactivate and restore
- [x] Onboarding: restaurant profile, brand and look (with live guest-app preview and contrast guard), invite team; later steps visible and marked by phase
- [x] Web app: sign-up, sign-in, recovery, invite acceptance, restaurant picker, overview, setup, staff, settings; light and dark; phone and desktop
- [x] Tests: 36 API tests (auth, sessions, CSRF, rate limits, invites, roles, cross-tenant isolation through the API and directly in SQL as `dc_app`), browser end-to-end on desktop and phone with axe checks in light and dark
- [x] Docker Compose (Postgres, API, Caddy) with a smoke test in CI
- [ ] Redis (arrives with live operations in phase 3; not needed yet)

