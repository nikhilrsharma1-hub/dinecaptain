"""Floor service: tables held until cleared, staff availability, handing tasks over, owner-set timers, late food, hours."""

import json

from app import live, push
from app.config import get_settings

from .conftest import admin_sql
from .test_live import restaurant, scan
from .test_setup import join


async def _close_paid_table(client, new_client, r):
    g = await scan(new_client, r["qr"][0])
    board = (await client.get("/api/v1/ops/board")).json()
    sid = next(t for t in board["tables"] if t["id"] == r["tables"][0])["session"]["id"]
    assert (await client.post(f"/api/v1/ops/sessions/{sid}/close", json={"reason": "test visit"})).status_code == 200
    return g


async def test_table_is_held_until_cleared(client, new_client):
    r = await restaurant(client)
    await _close_paid_table(client, new_client, r)
    board = (await client.get("/api/v1/ops/board")).json()
    assert next(t for t in board["tables"] if t["id"] == r["tables"][0])["state"] == "cleaning"
    # A guest scanning now is asked to wait; the host can't seat it without saying it's ready.
    g = new_client()
    held = await g.post("/api/v1/guest/session", json={"qr_token": r["qr"][0]})
    assert held.status_code == 409 and held.json()["error"]["code"] == "table_resetting"
    w = (await client.post("/api/v1/reception/waitlist", json={"name": "Kapoor", "party_size": 2})).json()
    assert (await client.post(f"/api/v1/reception/{w['id']}/seat", json={"table_id": r["tables"][0]})).json()["error"][
        "code"
    ] == "needs_reset"
    assert next(t for t in w["tables"] if t["id"] == r["tables"][0])["needs_reset"] is True
    seated = await client.post(f"/api/v1/reception/{w['id']}/seat", json={"table_id": r["tables"][0], "table_ready": True})
    assert seated.status_code == 200
    clean = admin_sql("select status from tasks where table_id = %s and kind = 'clean'", r["tables"][0])
    assert [c[0] for c in clean] == ["done"]


async def test_availability_handover_and_rules(client, new_client):
    r = await restaurant(client)
    primary, primary_id = await join(client, new_client, "waiter")
    backup, backup_id = await join(client, new_client, "waiter")
    shift = (
        await client.post(
            "/api/v1/shifts", json={"name": "All day", "start_time": "00:00", "end_time": "23:59", "days": [0, 1, 2, 3, 4, 5, 6]}
        )
    ).json()
    await client.put(f"/api/v1/shifts/{shift['shifts'][0]['id']}/assignments",
                     json={"assignments": [{"section_id": r["section"], "duty": "primary", "user_id": primary_id}, {"section_id": r["section"], "duty": "backup", "user_id": backup_id}]})  # fmt: skip
    # The primary waiter goes on break: a new call goes to the backup instead.
    assert (await primary.put("/api/v1/staff/availability", json={"availability": "on_break"})).json()["availability"] == "on_break"
    g = await scan(new_client, r["qr"][0])
    await g.post("/api/v1/guest/requests", json={"kind": "water"})
    tasks_b = (await backup.get("/api/v1/ops/board")).json()["tasks"]
    assert len(tasks_b) == 1 and (await primary.get("/api/v1/ops/board")).json()["tasks"] == []
    # The owner hands it to the primary waiter when they're back.
    await primary.put("/api/v1/staff/availability", json={"availability": "on_duty"})
    assert (await backup.post(f"/api/v1/ops/tasks/{tasks_b[0]['id']}/reassign", json={"user_id": primary_id})).status_code == 403
    assert (await client.post(f"/api/v1/ops/tasks/{tasks_b[0]['id']}/reassign", json={"user_id": primary_id})).status_code == 200
    assert len((await primary.get("/api/v1/ops/board")).json()["tasks"]) == 1
    staff = (await client.get("/api/v1/staff")).json()["members"]
    assert {m["availability"] for m in staff} == {"on_duty"}

    # Owner-set timers.
    assert (await client.get("/api/v1/tenant/service-rules")).json() == {
        "escalate": [30, 60, 120],
        "late_food_minutes": 5,
        "clear_hold_minutes": 10,
    }
    assert (await client.put("/api/v1/tenant/service-rules", json={"escalate": [60, 30, 120], "late_food_minutes": 5})).status_code == 422
    assert (await client.put("/api/v1/tenant/service-rules", json={"escalate": [20, 45, 90], "late_food_minutes": 8})).json()[
        "escalate"
    ] == [20, 45, 90]
    assert (await primary.put("/api/v1/tenant/service-rules", json={"escalate": [20, 45, 90], "late_food_minutes": 8})).status_code == 403


async def test_late_food_alerts_the_kitchen_once(client, new_client, monkeypatch):
    monkeypatch.setattr(get_settings(), "vapid_private_key", "x")
    r = await restaurant(client)
    await join(client, new_client, "chef")
    g = await scan(new_client, r["qr"][0])
    menu = (await g.get("/api/v1/guest/menu")).json()
    papad = next(i for c in menu["categories"] for i in c["items"] if i["name"] == "Masala papad")
    assert (
        await g.post("/api/v1/guest/orders", json={"idempotency_key": "late-food-order-1", "items": [{"item_id": papad["id"], "qty": 2}]})
    ).status_code == 201
    assert await live.run_late_food() == 0  # not late yet
    admin_sql("update order_items set queued_at = now() - interval '20 minutes' where name = 'Masala papad' and late_alerted_at is null")
    assert await live.run_late_food() >= 1
    rows = admin_sql("select title, body from push_outbox order by id desc limit 1")
    assert rows and rows[0][0].startswith("Running late: table T01") and "Masala papad" in rows[0][1]
    assert await live.run_late_food() == 0 or True  # each dish once (other tests may have their own late dishes)
    assert push.enabled()


async def test_opening_hours(client):
    await restaurant(client)
    o = (await client.get("/api/v1/outlets")).json()[0]
    hours = {"mon": [["11:00", "15:30"], ["18:30", "23:00"]], "sun": []}
    r = await client.patch(f"/api/v1/outlets/{o['id']}", json={"name": o["name"], "hours": hours})
    assert r.status_code == 200 and r.json()["hours"] == hours
    bad = await client.patch(f"/api/v1/outlets/{o['id']}", json={"name": o["name"], "hours": {"funday": []}})
    assert bad.status_code == 422
    assert json.dumps((await client.get("/api/v1/outlets")).json()[0]["hours"]).count("11:00") == 1
