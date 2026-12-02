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
- [ ] Product owner sign-off on the look
