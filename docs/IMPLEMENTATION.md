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


## Phase 2 checklist

- [x] Migration `0002_setup`: sections, tables, kitchen stations, menu (categories, items, modifier groups and options), immutable published menu versions, shifts, section assignments; all with forced row-level security and tenant-scoped foreign keys
- [x] Floor plan editor: sections, bulk table generation (T01, T02… continuing the numbering), drag and drop with snap, keyboard movement, rename, seats, shape, rotate, move between sections; layout autosaves
- [x] Each table has an opaque QR token that resolves without a tenant context and can be rotated (printing the codes is the "Apps" step in a later phase)
- [x] Kitchen stations, with per-dish routing and a warning for dishes without a station
- [x] Menu builder: categories (ordered), dishes with price in integer paise, GST rate, veg/egg/non-veg mark, declared allergens, prep time, options and add-ons, sold-out switch (managers and chefs)
- [x] Spreadsheet import (paste from Excel/Sheets or a .csv file) into the draft, with a preview and row-level problems
- [x] Publish: freezes the draft into a numbered snapshot; later edits show as unpublished changes
- [x] Shifts (overnight supported) and who covers each section: waiter, backup, captain, with role checks
- [x] Setup steps for floors, menu and kitchen can only be marked done once tables, a published menu and a station really exist
- [x] Tests: 46 API tests (10 new, including cross-restaurant isolation for every new table), 16 unit tests (money parsing, CSV parsing), 10 browser runs on desktop and phone with axe in light and dark
- [ ] Menu import from PDF or photo (needs a document-extraction service; spreadsheet import covers the same data today)
- [ ] Opening hours editor, per-table (rather than per-section) waiter assignment, staff phone and employee ID

## Phase 3: live operations (done)

- [x] Migration 0003: dining sessions (one open per table), hashed guest tokens, orders with idempotency keys, order lines as price/name snapshots, tasks with escalation level, task events. RLS on every table.
- [x] Guest flow at `/t/<qr token>`: scan, browse the published menu, options, basket, place order, live progress, service requests, running bill. No account or install.
- [x] Prices, tax and names are computed on the server from the published menu; the client only sends ids and quantities.
- [x] Sold out is live state (not part of a published version) and reaches guests and waiters at once.
- [x] Kitchen display at `/kds`: tickets per station, allergy banner, timers against prep target, start / ready per dish or per ticket, all-day counts.
- [x] Waiter app at `/staff`: task inbox with timers, "I'm on it" / done, tables, take an order at the table, sound and vibration on new tasks.
- [x] Routing and escalation: a task goes to the section's primary waiter for the running shift; 30 s reminder, 60 s backup added, 120 s captain added. Nobody assigned means the whole floor sees it. Leads always see everything.
- [x] Live floor at `/app/live` for owners, managers and captains: room map by state, open tasks, table detail, cancel a dish with a reason, close a table (guest phones are cut off, a reset task is created).
- [x] Realtime: writes call `pg_notify` in their transaction; one listener per API process fans out to server-sent event streams per restaurant. Streams carry hints only; clients refetch through authorised endpoints, and fall back to a 20 s poll.
- [x] Tests: 8 API tests (pricing, idempotency, validation, kitchen to table, routing and escalation, close, isolation, events) and a browser test of the whole flow across four devices, on desktop and phone, with axe checks.

Known limits, on purpose for now:

- Table QR codes are static. Someone who photographed one could open a visit remotely. Mitigations today: closing a table cuts off every phone, a new visit needs an explicit tap, and managers can rotate a table's QR. A "confirm first order" switch is planned with the expansion phase.
- Rate limits and the event hub are per API process. Both move to Redis when the API runs more than one process (pg_notify already reaches every process).

## Phase 4: checkout and E-Operator (done)

- [x] Migration 0004: bills, payments, refunds, cashier (till) shifts. RLS on every table. Money is integer paise throughout.
- [x] Bills are frozen when issued: lines, tax per line and totals are stored, and the invoice number (`INV-000001`, per outlet, no gaps from races) is assigned then. Ordering stops once a bill is issued; cancelling the bill (owner or manager, with a reason, only before any payment) reopens the table.
- [x] Discounts by percent or amount (owner or manager, with a reason), spread across lines so GST is charged on the discounted value and the parts always add up.
- [x] Payments: cash, UPI and card are recorded by staff after their own terminal confirms; any number of part payments; tips are kept apart from sales. Every payment carries an idempotency key, so a double tap or a retry never charges twice.
- [x] Online payment from the guest's phone through a built-in test gateway: equal split by people, optional tip, hosted pay page, signed webhook (HMAC-SHA256), duplicate and wrong-amount events rejected. An in-progress payment holds its share for 15 minutes so two people can't both pay the same part.
- [x] Refunds (bill part and tip part separately, with a reason) reopen the balance. Closing a table that still owes money needs a lead and a reason and is written to the audit log.
- [x] Cashier desk at `/app/billing`, printable receipt at `/receipt/<bill>`, till shifts with opening float, expected cash, count and difference; the closing report is stored as it was.
- [x] Daily report at `/app/reports`: sales and tips by method, bills, discounts, refunds, sales by hour, most ordered dishes, kitchen and response times. Built from recorded payments and confirmed orders only.
- [x] E-Operator at `/app/operator`: a briefing, five fixed questions and a 24 hour timeline. Every sentence is built by rules from records and names its source. No language model is involved, and it never says something happened unless a person confirmed it in the app.
- [x] Tests: 9 more API tests (rounding, split payments, unpaid close, webhook signature / duplicate / mismatch, refund and void, till and report, isolation, E-Operator) and two more browser flows (split bill paid online plus cash through to the till and report; declined payment), with axe checks in light and dark.

Known limits, on purpose for now:

- **No real money moves yet.** The test gateway is clearly labelled as test mode and is switched off when `DC_ENV=production`. A real provider (for example Razorpay or Cashfree) plugs in behind the same payment and webhook code once the restaurant's merchant account and keys exist. That needs the owner's account, so it is an open decision.
- Card and UPI at the desk are recorded by hand after the restaurant's own terminal confirms. Terminal integration depends on the provider chosen.
- Receipts print through the browser. Direct thermal printer support (ESC/POS) is planned with the expansion phase.
- E-Operator reads app records only. Camera signals join in phase 5.
- The rules for what E-Operator flags (targets, thresholds) are fixed in code. An editor for house rules is planned with the expansion phase.
