"""Load test: many tables ordering at once, with kitchen and floor screens open.

Run from services/api (it has httpx):
    uv run python ../../infra/loadtest/loadtest.py --base http://127.0.0.1:8000 --restaurants 5 --tables 20 --seconds 60 --think 3

It signs up throwaway restaurants, so point it at a staging or local install, never at production.
Rate limits count callers by address, and here every caller shares one: start the API with DC_RATE_LIMIT_ENABLED=false.
"""

import argparse
import asyncio
import random
import statistics
import time
import uuid
from collections import defaultdict

import httpx

PASSWORD = "Load-Test-Pass-42"  # noqa: S105 - throwaway accounts on a test install


class Client(httpx.AsyncClient):
    """Like the web app: cookies, and the CSRF cookie echoed as a header on writes."""

    async def request(self, method, url, **kw):
        csrf = self.cookies.get("dc_csrf")
        if csrf and method.upper() in {"POST", "PATCH", "PUT", "DELETE"}:
            kw["headers"] = {**(kw.get("headers") or {}), "x-csrf-token": csrf}
        return await super().request(method, url, **kw)


class Stats:
    def __init__(self):
        self.ms, self.errors, self.started = defaultdict(list), defaultdict(int), time.perf_counter()

    async def call(self, name: str, coro):
        t = time.perf_counter()
        try:
            r = await coro
            ok = r.status_code < 400
        except httpx.HTTPError:
            r, ok = None, False
        self.ms[name].append((time.perf_counter() - t) * 1000)
        if not ok:
            self.errors[name] += 1
        return r if ok else None

    def report(self) -> str:
        took = time.perf_counter() - self.started
        rows = ["| Request | Count | Errors | Median | 95th percentile | 99th percentile | Slowest |", "| --- | --- | --- | --- | --- | --- | --- |"]
        total = 0
        for name in sorted(self.ms):
            v = sorted(self.ms[name])
            total += len(v)
            p95, p99 = (v[min(len(v) - 1, int(len(v) * q))] for q in (0.95, 0.99))
            rows.append(f"| {name} | {len(v)} | {self.errors[name]} | {statistics.median(v):.0f} ms | {p95:.0f} ms | {p99:.0f} ms | {v[-1]:.0f} ms |")
        rows.append(f"\n{total} requests in {took:.0f} s ({total / took:.0f} a second), {sum(self.errors.values())} errors.")
        return "\n".join(rows)


async def setup(base: str, tables: int) -> dict:
    """One restaurant ready for service. Returns the owner's client and each table's QR token."""
    c = Client(base_url=base, timeout=30)
    tag = uuid.uuid4().hex[:8]
    r = await c.post("/api/v1/auth/signup", json={"full_name": "Load Test", "email": f"load.{tag}@example.com", "password": PASSWORD, "restaurant_name": f"Load {tag}", "accept_terms": True})
    r.raise_for_status()
    sec = (await c.post("/api/v1/sections", json={"name": "Hall"})).json()["sections"][0]["id"]
    floor = (await c.post("/api/v1/tables/bulk", json={"section_id": sec, "count": tables})).json()["tables"]
    station = (await c.post("/api/v1/stations", json={"name": "Kitchen"})).json()[0]["id"]
    cat = (await c.post("/api/v1/menu/categories", json={"name": "Mains"})).json()["categories"][0]["id"]
    for n in range(30):
        (await c.post("/api/v1/menu/items", json={"category_id": cat, "name": f"Dish {n + 1}", "price_paise": 15000 + n * 500, "tax_bps": 500, "station_id": station})).raise_for_status()
    (await c.post("/api/v1/menu/publish")).raise_for_status()
    qrs = [(await c.get(f"/api/v1/tables/{t['id']}/qr")).json()["path"].removeprefix("/t/") for t in floor]
    return {"owner": c, "qrs": qrs}


async def guest(base: str, qr: str, stats: Stats, until: float, think: float) -> None:
    await asyncio.sleep(random.uniform(0, think))  # noqa: S311 - spreading arrivals, not security
    async with Client(base_url=base, timeout=30) as g:
        if not await stats.call("guest: scan QR", g.post("/api/v1/guest/session", json={"qr_token": qr})):
            return
        menu = await stats.call("guest: menu", g.get("/api/v1/guest/menu"))
        items = [i["id"] for c in menu.json()["categories"] for i in c["items"]] if menu else []
        while time.perf_counter() < until and items:
            body = {"idempotency_key": uuid.uuid4().hex, "items": [{"item_id": i, "qty": random.randint(1, 3), "option_ids": []} for i in random.sample(items, 3)]}  # noqa: S311
            await stats.call("guest: place order", g.post("/api/v1/guest/orders", json=body))
            for _ in range(3):
                await asyncio.sleep(think * random.uniform(0.5, 1.5))  # noqa: S311
                await stats.call("guest: order status", g.get("/api/v1/guest/state"))
            await stats.call("guest: call waiter", g.post("/api/v1/guest/requests", json={"kind": "call_waiter"}))


async def staff(owner: Client, stats: Stats, until: float) -> None:
    """A floor screen and a kitchen screen kept fresh, with the kitchen clearing tickets and the floor answering calls."""
    while time.perf_counter() < until:
        board = await stats.call("staff: live floor", owner.get("/api/v1/ops/board"))
        tickets = await stats.call("kitchen: tickets", owner.get("/api/v1/kds/tickets"))
        if tickets:
            for t in [t for t in tickets.json().get("tickets", []) if t["status"] != "ready"][:5]:
                await stats.call("kitchen: mark ready", owner.post(f"/api/v1/kds/tickets/{t['order_id']}", json={"to": "ready"}))
        if board:
            for task in [t for t in board.json().get("tasks", []) if t["status"] == "open"][:5]:
                await stats.call("staff: take task", owner.post(f"/api/v1/ops/tasks/{task['id']}/ack"))
        await asyncio.sleep(2)


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:8000")
    ap.add_argument("--restaurants", type=int, default=5)
    ap.add_argument("--tables", type=int, default=20)
    ap.add_argument("--seconds", type=int, default=60)
    ap.add_argument("--think", type=float, default=3.0, help="seconds a guest waits between actions")
    a = ap.parse_args()
    places = [await setup(a.base, a.tables) for _ in range(a.restaurants)]
    stats = Stats()
    until = time.perf_counter() + a.seconds
    jobs = [guest(a.base, qr, stats, until, a.think) for p in places for qr in p["qrs"]] + [staff(p["owner"], stats, until) for p in places]
    await asyncio.gather(*jobs)
    print(f"{a.restaurants} restaurants, {a.restaurants * a.tables} tables ordering at once, a guest action every {a.think:g} s per table, {a.seconds} s.\n")
    print(stats.report())


if __name__ == "__main__":
    asyncio.run(main())
