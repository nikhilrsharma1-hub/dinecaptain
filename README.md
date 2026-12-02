# DineCaptain

A white-labelled, multi-tenant cloud restaurant platform: guest QR ordering, waiter and kitchen apps,
a live floor, and an E-Operator that turns camera and operational signals into actionable tasks.

> **Status: Phase 0 (design first).** This repository currently holds the design system and a clickable,
> stateful prototype of the five screens that define the product. There is no backend yet. All data is
> demo data for a fictional restaurant.

## Run it

```bash
pnpm install
pnpm dev                                   # http://localhost:5173
pnpm --filter @dinecaptain/web test        # unit tests (Vitest)
pnpm --filter @dinecaptain/web build:prototype && pnpm --filter @dinecaptain/web e2e   # Playwright + axe
```

`build:prototype` emits one self-contained `apps/web/dist-prototype/index.html` that can be opened or shared directly.

## Prototype screens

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
- [Architecture decisions](docs/adr/)
- [SAI reuse review](docs/SAI_REUSE.md)
