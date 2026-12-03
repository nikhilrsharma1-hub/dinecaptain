"""Phase 3: guest QR ordering, kitchen tickets, floor tasks with routing and escalation, table close."""

import asyncio
import uuid

from app import live
from app.events import Hub, emit

from .conftest import admin_sql, app_sql, signup
from .test_setup import join, section


async def restaurant(c, tables=2) -> dict:
    """A restaurant ready for service: one section, tables, a station and a published two-dish menu."""
    await signup(c)
    sec = await section(c)
    floor = (await c.post("/api/v1/tables/bulk", json={"section_id": sec, "count": tables})).json()
    station = (await c.post("/api/v1/stations", json={"name": "Tandoor"})).json()[0]["id"]
    cat = (await c.post("/api/v1/menu/categories", json={"name": "Starters"})).json()["categories"][0]["id"]
    tikka = {
        "category_id": cat, "name": "Paneer tikka", "price_paise": 32000, "tax_bps": 500, "station_id": station,
        "modifier_groups": [
            {"name": "Spice level", "min_select": 1, "max_select": 1, "options": [{"name": "Mild"}, {"name": "Hot"}]},
            {"name": "Add-ons", "min_select": 0, "max_select": 1, "options": [{"name": "Extra paneer", "price_delta_paise": 9000}]},
        ],
    }  # fmt: skip
    await c.post("/api/v1/menu/items", json=tikka)
    await c.post("/api/v1/menu/items", json={"category_id": cat, "name": "Masala papad", "price_paise": 9900, "tax_bps": 500})
    assert (await c.post("/api/v1/menu/publish")).status_code == 200
    tids = [t["id"] for t in floor["tables"]]
    qrs = [(await c.get(f"/api/v1/tables/{t}/qr")).json()["path"].removeprefix("/t/") for t in tids]
    return {"tenant": (await c.get("/api/v1/tenant")).json()["id"], "section": sec, "tables": tids, "qr": qrs, "station": station}


async def scan(new_client, qr: str):
    g = new_client()
    r = await g.post("/api/v1/guest/session", json={"qr_token": qr})
    assert r.status_code == 200, r.text
    return g


def dish(menu: dict, name: str) -> dict:
    return next(i for c in menu["categories"] for i in c["items"] if i["name"] == name)


def option(item: dict, name: str) -> str:
    return next(o["id"] for g in item["modifier_groups"] for o in g["options"] if o["name"] == name)


async def tikka_order(g, qty=2, key=None) -> dict:
    tikka = dish((await g.get("/api/v1/guest/menu")).json(), "Paneer tikka")
    body = {
        "idempotency_key": key or uuid.uuid4().hex,
        "items": [{"item_id": tikka["id"], "qty": qty, "option_ids": [option(tikka, "Hot"), option(tikka, "Extra paneer")]}],
        "allergy_note": "No nuts please",
    }
    r = await g.post("/api/v1/guest/orders", json=body)
    assert r.status_code == 201, r.text
    return r.json()


async def test_guest_scans_and_orders_with_server_side_prices(client, new_client):
    r = await restaurant(client)
    assert (await new_client().post("/api/v1/guest/session", json={"qr_token": "not-a-real-token"})).status_code == 404
    assert (await new_client().get("/api/v1/guest/state")).status_code == 401

    g = await scan(new_client, r["qr"][0])
    state = (await g.get("/api/v1/guest/state")).json()
    assert state["table"] == {"label": "T01", "section": "Indoor"} and state["orders"] == []
    menu = (await g.get("/api/v1/guest/menu")).json()
    tikka = dish(menu, "Paneer tikka")
    assert "station_id" not in tikka and tikka["available"] is True

    key = uuid.uuid4().hex
    state = await tikka_order(g, qty=2, key=key)
    line = state["orders"][0]["items"][0]
    # (320 + 90) x 2 = 820.00, plus 5% tax = 41.00
    assert line["unit_price_paise"] == 41000 and [m["name"] for m in line["modifiers"]] == ["Hot", "Extra paneer"]
    assert {k: state["bill"][k] for k in ("subtotal_paise", "tax_paise", "total_paise", "status")} == {
        "subtotal_paise": 82000,
        "tax_paise": 4100,
        "total_paise": 86100,
        "status": "open",
    }
    assert state["orders"][0]["number"] == 1 and state["orders"][0]["allergy_note"] == "No nuts please"

    # The same request again (a retry on a bad connection) must not order twice.
    again = await tikka_order(g, qty=2, key=key)
    assert len(again["orders"]) == 1
    # A second phone at the same table joins the same session and sees the order.
    g2 = await scan(new_client, r["qr"][0])
    assert len((await g2.get("/api/v1/guest/state")).json()["orders"]) == 1


async def test_order_validation(client, new_client):
    r = await restaurant(client)
    g = await scan(new_client, r["qr"][0])
    menu = (await g.get("/api/v1/guest/menu")).json()
    tikka, papad = dish(menu, "Paneer tikka"), dish(menu, "Masala papad")

    async def order(items):
        return await g.post("/api/v1/guest/orders", json={"idempotency_key": uuid.uuid4().hex, "items": items})

    missing = await order([{"item_id": tikka["id"], "qty": 1}])  # spice level is required
    assert missing.status_code == 422 and "Spice level" in missing.json()["error"]["fields"]["items.0.option_ids"]
    foreign = await order([{"item_id": papad["id"], "qty": 1, "option_ids": [option(tikka, "Hot")]}])
    assert foreign.status_code == 422
    assert (await order([{"item_id": str(uuid.uuid4()), "qty": 1}])).json()["error"]["code"] == "menu_changed"
    assert (await order([{"item_id": papad["id"], "qty": 0}])).status_code == 422
    # A client can't name its own price.
    assert (await order([{"item_id": papad["id"], "qty": 1, "unit_price_paise": 1}])).status_code == 422

    # Sold out applies at once, without publishing, and doesn't count as an unpublished change.
    sold = (await client.patch(f"/api/v1/menu/items/{papad['id']}/availability", json={"available": False})).json()
    assert sold["has_unpublished_changes"] is False
    assert dish((await g.get("/api/v1/guest/menu")).json(), "Masala papad")["available"] is False
    gone = await order([{"item_id": papad["id"], "qty": 1}])
    assert gone.status_code == 409 and gone.json()["error"]["code"] == "item_unavailable"
    assert (await g.get("/api/v1/guest/state")).json()["orders"] == []


async def test_kitchen_to_table(client, new_client):
    r = await restaurant(client)
    chef, _ = await join(client, new_client, "chef")
    waiter, _ = await join(client, new_client, "waiter")
    g = await scan(new_client, r["qr"][0])
    await tikka_order(g, qty=1)

    assert (await waiter.get("/api/v1/kds/tickets")).status_code == 403
    assert (await chef.get("/api/v1/ops/board")).status_code == 403
    kds = (await chef.get("/api/v1/kds/tickets", params={"station": r["station"]})).json()
    tk = kds["tickets"][0]
    assert (tk["table_label"], tk["status"], tk["allergy_note"]) == ("T01", "new", "No nuts please")
    assert kds["stations"][0]["open"] == 1

    item = tk["items"][0]["id"]
    kds = (await chef.post(f"/api/v1/kds/items/{item}", json={"to": "preparing"})).json()
    assert kds["tickets"][0]["status"] == "preparing"
    assert (await g.get("/api/v1/guest/state")).json()["orders"][0]["items"][0]["status"] == "preparing"
    kds = (await chef.post(f"/api/v1/kds/tickets/{tk['order_id']}", json={"to": "ready"})).json()
    assert kds["tickets"][0]["status"] == "ready"
    assert (await chef.post(f"/api/v1/kds/tickets/{tk['order_id']}", json={"to": "ready"})).status_code == 409

    # Ready food becomes one "serve" task for the floor; finishing it marks the food served.
    board = (await waiter.get("/api/v1/ops/board")).json()
    serve = [t for t in board["tasks"] if t["kind"] == "serve"]
    assert len(serve) == 1 and serve[0]["table_label"] == "T01"
    board = (await waiter.post(f"/api/v1/ops/tasks/{serve[0]['id']}/done")).json()
    assert board["tasks"] == []
    assert (await g.get("/api/v1/guest/state")).json()["orders"][0]["items"][0]["status"] == "served"
    assert (await chef.get("/api/v1/kds/tickets")).json()["tickets"] == []
    assert (await waiter.post(f"/api/v1/ops/tasks/{serve[0]['id']}/done")).status_code == 409


async def test_requests_route_to_the_assigned_waiter_and_escalate(client, new_client):
    r = await restaurant(client)
    primary, primary_id = await join(client, new_client, "waiter")
    backup, backup_id = await join(client, new_client, "waiter")
    captain, captain_id = await join(client, new_client, "captain")
    other, _ = await join(client, new_client, "waiter")
    shift = (
        await client.post(
            "/api/v1/shifts", json={"name": "All day", "start_time": "00:00", "end_time": "23:59", "days": [0, 1, 2, 3, 4, 5, 6]}
        )
    ).json()
    duties = [("primary", primary_id), ("backup", backup_id), ("captain", captain_id)]
    assign = await client.put(
        f"/api/v1/shifts/{shift['shifts'][0]['id']}/assignments",
        json={"assignments": [{"section_id": r["section"], "duty": d, "user_id": u} for d, u in duties]},
    )
    assert assign.status_code == 200, assign.text

    g = await scan(new_client, r["qr"][0])
    assert (await g.post("/api/v1/guest/requests", json={"kind": "call_waiter"})).status_code == 201
    # Tapping again while the first call is live doesn't create a second task.
    state = (await g.post("/api/v1/guest/requests", json={"kind": "call_waiter"})).json()
    assert [(q["kind"], q["status"]) for q in state["requests"]] == [("call_waiter", "open")]

    async def tasks(c):
        return (await c.get("/api/v1/ops/board")).json()["tasks"]

    assert len(await tasks(primary)) == 1 and await tasks(backup) == [] and await tasks(other) == []
    assert len(await tasks(captain)) == 1  # leads always see the whole floor
    task = (await tasks(primary))[0]["id"]
    assert (await backup.post(f"/api/v1/ops/tasks/{task}/ack")).status_code == 404  # not routed to them yet

    def age(seconds: int):
        admin_sql("update tasks set created_at = now() - make_interval(secs => %s) where id = %s", seconds, task)

    async def run_escalations() -> int:
        """One scheduler tick, counting only this restaurant: other tests share the database and may leave overdue tasks."""

        def moves() -> int:
            sql = "select count(*) from task_events where task_id = %s and (event = 'reminded' or event like 'escalated_%%')"
            return app_sql(sql, r["tenant"], task)[0][0]

        before = moves()
        await live.run_escalations()
        return moves() - before

    assert await run_escalations() == 0
    age(31)
    assert await run_escalations() == 1
    assert (await tasks(primary))[0]["escalation_level"] == 1 and await tasks(backup) == []
    age(61)
    await live.run_escalations()
    assert (await tasks(backup))[0]["escalation_level"] == 2 and await tasks(other) == []
    age(121)
    await live.run_escalations()
    assert (await tasks(captain))[0]["escalation_level"] == 3
    table = next(t for t in (await client.get("/api/v1/ops/board")).json()["tables"] if t["label"] == "T01")
    assert (table["state"], table["level"]) == ("attention", 3)
    events = [e[0] for e in app_sql("select event from task_events where task_id = %s order by id", r["tenant"], task)]
    assert events == ["created", "reminded", "escalated_backup", "escalated_captain"]

    # Taking the task stops the clock and tells the guest someone is coming.
    board = (await backup.post(f"/api/v1/ops/tasks/{task}/ack")).json()
    assert board["tasks"][0]["status"] == "acked" and board["tasks"][0]["mine"] is True
    assert (await primary.post(f"/api/v1/ops/tasks/{task}/ack")).status_code == 409
    age(600)
    assert await run_escalations() == 0
    assert (await g.get("/api/v1/guest/state")).json()["requests"][0]["status"] == "acked"
    await backup.post(f"/api/v1/ops/tasks/{task}/done")
    assert (await g.get("/api/v1/guest/state")).json()["requests"] == []


async def test_unassigned_requests_reach_all_floor_staff(client, new_client):
    r = await restaurant(client)
    w1, _ = await join(client, new_client, "waiter")
    w2, _ = await join(client, new_client, "waiter")
    g = await scan(new_client, r["qr"][1])
    await g.post("/api/v1/guest/requests", json={"kind": "water", "note": "Two glasses"})
    for w in (w1, w2):
        t = (await w.get("/api/v1/ops/board")).json()["tasks"]
        assert [(x["kind"], x["note"], x["table_label"]) for x in t] == [("water", "Two glasses", "T02")]


async def test_waiter_takes_an_order_and_table_is_closed(client, new_client):
    r = await restaurant(client)
    waiter, _ = await join(client, new_client, "waiter")
    chef, _ = await join(client, new_client, "chef")
    papad = dish((await waiter.get("/api/v1/ops/menu")).json(), "Masala papad")
    order = {"table_id": r["tables"][0], "idempotency_key": uuid.uuid4().hex, "items": [{"item_id": papad["id"], "qty": 3}]}
    board = (await waiter.post("/api/v1/ops/orders", json=order)).json()
    table = board["tables"][0]
    assert table["state"] == "ordered" and table["session"]["bill"]["total_paise"] == 29700 + 1485
    session = table["session"]["id"]
    # A guest scanning now joins the table the waiter opened.
    g = await scan(new_client, r["qr"][0])
    assert len((await g.get("/api/v1/guest/state")).json()["orders"]) == 1

    assert (await waiter.post(f"/api/v1/ops/sessions/{session}/close")).status_code == 403
    busy = await client.post(f"/api/v1/ops/sessions/{session}/close")
    assert busy.status_code == 409 and busy.json()["error"]["code"] == "kitchen_busy"

    # A lead cancels one line with a reason; the bill follows.
    item = table["session"]["orders"][0]["items"][0]["id"]
    assert (await waiter.post(f"/api/v1/ops/items/{item}/cancel", json={"reason": "Guest changed mind"})).status_code == 403
    board = (await client.post(f"/api/v1/ops/items/{item}/cancel", json={"reason": "Guest changed mind"})).json()
    assert board["tables"][0]["session"]["bill"]["total_paise"] == 0
    assert (await chef.get("/api/v1/kds/tickets")).json()["tickets"] == []

    board = (await client.post(f"/api/v1/ops/sessions/{session}/close")).json()
    assert board["tables"][0]["state"] == "cleaning" and board["tables"][0]["session"] is None
    assert [t["kind"] for t in board["tasks"]] == ["clean"]
    # The guest's phone is cut off the moment the table closes.
    assert (await g.get("/api/v1/guest/state")).json()["error"]["code"] == "guest_session_ended"
    cleaner, _ = await join(client, new_client, "cleaner")
    task = (await cleaner.get("/api/v1/ops/board")).json()["tasks"][0]["id"]
    board = (await cleaner.post(f"/api/v1/ops/tasks/{task}/done")).json()
    assert board["tables"][0]["state"] == "free"


async def test_live_data_is_isolated_between_restaurants(client, new_client):
    a = await restaurant(client)
    g = await scan(new_client, a["qr"][0])
    await tikka_order(g)
    await g.post("/api/v1/guest/requests", json={"kind": "bill"})
    task = (await client.get("/api/v1/ops/board")).json()["tasks"][0]["id"]
    session = (await client.get("/api/v1/ops/board")).json()["tables"][0]["session"]["id"]

    other = new_client()
    b = await restaurant(other)
    board = (await other.get("/api/v1/ops/board")).json()
    assert board["tasks"] == [] and all(t["session"] is None for t in board["tables"])
    assert (await other.get("/api/v1/kds/tickets")).json()["tickets"] == []
    assert (await other.post(f"/api/v1/ops/tasks/{task}/ack")).status_code == 404
    assert (await other.post(f"/api/v1/ops/sessions/{session}/close")).status_code == 404
    # A's guest can't order onto B's table, and B's database view holds none of A's rows.
    taken = await other.post("/api/v1/ops/orders", json={"table_id": a["tables"][0], "idempotency_key": uuid.uuid4().hex, "items": []})
    assert taken.status_code in (404, 422)
    for table in ("orders", "order_items", "tasks", "dining_sessions", "guest_tokens", "task_events"):
        assert app_sql(f"select count(*) from {table}", b["tenant"])[0][0] == 0  # noqa: S608
        assert app_sql(f"select count(*) from {table}")[0][0] == 0  # noqa: S608 - no tenant, no rows


async def test_events_reach_only_the_right_restaurant(client):
    r = await restaurant(client)
    hub, stop = Hub(), asyncio.Event()
    mine, theirs = hub.subscribe(uuid.UUID(r["tenant"])), hub.subscribe(uuid.uuid4())
    job = asyncio.create_task(hub.run(stop))
    try:
        assert (await asyncio.wait_for(mine.get(), 5))["k"] == "resync"  # listener is connected
        await asyncio.wait_for(theirs.get(), 5)
        from app.db import tx

        async with tx(uuid.UUID(r["tenant"])) as conn:
            await emit(conn, uuid.UUID(r["tenant"]), "task")
        assert (await asyncio.wait_for(mine.get(), 5))["k"] == "task"
        assert theirs.empty()
    finally:
        stop.set()
        await job
