# Load test

How DineCaptain behaves when many tables order at once, and where it starts to slow down.

## What was run

`infra/loadtest/loadtest.py` signs up throwaway restaurants, then for every table plays a guest: scan the QR, load
the menu, place a three-dish order, check the order status three times, call the waiter, and repeat. Each restaurant
also keeps a live floor screen and a kitchen screen refreshing, with the kitchen marking tickets ready and staff
taking the calls. Every request goes through the real API and database, with row-level security on.

**Where:** the build sandbox, 4 shared CPUs, with the API (one process), Postgres and the load generator all on the
same machine. That makes these numbers conservative for the API, and **not** a measurement of the production server.

## Results (2026-12-03)

### Busy evening and more: 100 tables active at once, an action every 10 seconds per table

A real table does something every few minutes, so this is many times heavier than 100 real tables.

| Request | Count | Errors | Median | 95th percentile | 99th percentile | Slowest |
| --- | --- | --- | --- | --- | --- | --- |
| guest: call waiter | 221 | 0 | 13 ms | 28 ms | 72 ms | 122 ms |
| guest: menu | 100 | 0 | 11 ms | 69 ms | 181 ms | 181 ms |
| guest: order status | 663 | 0 | 13 ms | 33 ms | 77 ms | 105 ms |
| guest: place order | 221 | 0 | 20 ms | 97 ms | 175 ms | 260 ms |
| guest: scan QR | 100 | 0 | 22 ms | 195 ms | 241 ms | 241 ms |
| kitchen: mark ready | 215 | 0 | 33 ms | 98 ms | 139 ms | 232 ms |
| kitchen: tickets | 131 | 0 | 15 ms | 57 ms | 79 ms | 85 ms |
| staff: live floor | 131 | 0 | 46 ms | 120 ms | 331 ms | 339 ms |
| staff: take task | 308 | 0 | 60 ms | 156 ms | 197 ms | 215 ms |

21 requests a second, no errors. Everything a guest or waiter does answers in well under half a second.

### Finding the limit: 300 tables, an action every 2 seconds per table

| Request | Count | Errors | Median | 95th percentile | 99th percentile | Slowest |
| --- | --- | --- | --- | --- | --- | --- |
| guest: call waiter | 1569 | 0 | 797 ms | 3524 ms | 5212 ms | 7444 ms |
| guest: menu | 300 | 0 | 956 ms | 2991 ms | 3496 ms | 4766 ms |
| guest: order status | 4707 | 0 | 680 ms | 3105 ms | 4720 ms | 7749 ms |
| guest: place order | 1569 | 0 | 885 ms | 3231 ms | 4663 ms | 7443 ms |
| guest: scan QR | 300 | 0 | 2729 ms | 5466 ms | 6119 ms | 6450 ms |
| kitchen: mark ready | 237 | 0 | 605 ms | 2541 ms | 4660 ms | 7100 ms |
| kitchen: tickets | 59 | 0 | 482 ms | 2513 ms | 2964 ms | 2964 ms |
| staff: live floor | 59 | 0 | 875 ms | 2965 ms | 4217 ms | 4217 ms |
| staff: take task | 188 | 0 | 1013 ms | 3356 ms | 5249 ms | 6822 ms |

About 127 requests a second is the ceiling for one API process here. Past it, requests queue and get slow, but
**none failed and no order was lost or doubled** (orders carry a once-only key).

## What this means

- One API process is enough for the first restaurants by a wide margin.
- The first thing to do when traffic grows is run more API processes. Two things are per-process today and must move
  to a shared store (Redis) first: rate limits and the in-memory event hub's listener list. Database notifications
  already reach every process.
- Not covered: long-lived live-update connections at scale (each open screen holds one), camera workers, and the
  server's real network. Repeat this test on the staging server before opening to customers:

```bash
cd services/api
uv run python ../../infra/loadtest/loadtest.py --base https://staging.example.com --restaurants 5 --tables 20 --seconds 120 --think 10
```

Use a staging install: the test creates restaurants. Rate limits count callers by address, so from one machine
either run against an install started with `DC_RATE_LIMIT_ENABLED=false`, or expect the sign-ups to be limited.
