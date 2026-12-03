"""Growth phase 2: no-code offers and loyalty points, settled through the bill (tax on the discounted value),
earned once per paid bill, reversed by refunds, released by voids, never combined with other discounts."""

import uuid

from .conftest import admin_sql
from .test_live import dish, restaurant, scan
from .test_members_takeaway import enable, host_of, join_as_member
from .test_setup import join


def key() -> str:
    return uuid.uuid4().hex


async def menu_ids(c) -> dict:
    data = (await c.get("/api/v1/offers")).json()
    return {m["name"]: m["id"] for m in data["menu"]}


async def publish(c, **offer) -> str:
    r = await c.post("/api/v1/offers", json=offer)
    assert r.status_code == 201, r.text
    oid = r.json()["created"]
    assert (await c.post(f"/api/v1/offers/{oid}/publish")).status_code == 200
    return oid


async def seated_member_with_bill(client, new_client, r, member, items: list[tuple[str, int]]) -> tuple:
    """Member at table 1, linked, orders, kitchen finishes, bill issued. Returns (guest client, bill)."""
    g = await scan(new_client, r["qr"][0])
    g.cookies.update({k: v for k, v in member.cookies.items() if k == "dc_member"})
    assert (await g.post("/api/v1/guest/member/link")).status_code == 200
    menu = (await g.get("/api/v1/guest/menu")).json()
    lines = []
    for name, qty in items:
        it = dish(menu, name)
        opts = [o["id"] for gg in it["modifier_groups"] for o in gg["options"] if o["name"] == "Mild"]
        lines.append({"item_id": it["id"], "qty": qty, "option_ids": opts})
    assert (await g.post("/api/v1/guest/orders", json={"idempotency_key": key(), "items": lines})).status_code == 201
    for t in (await client.get("/api/v1/kds/tickets")).json()["tickets"]:
        await client.post(f"/api/v1/kds/tickets/{t['order_id']}", json={"to": "ready"})
    state = (await g.post("/api/v1/guest/bill")).json()
    return g, state["bill"]


async def pay_all(client, bill_id: str, amount: int) -> str:
    r = await client.post(f"/api/v1/bills/{bill_id}/payments", json={"method": "upi", "amount_paise": amount, "idempotency_key": key()})
    assert r.status_code == 201, r.text
    t = next(t for t in r.json()["tables"] if t["bill"]["id"] == bill_id)
    return t["bill"]["payments"][-1]["id"]


async def test_offer_builder_rules_and_versions(client, new_client):
    await restaurant(client)
    ids = await menu_ids(client)
    bad = await client.post("/api/v1/offers", json={"title": "Free papad", "reward_type": "free_item"})
    assert bad.status_code == 422 and "item_id" in bad.json()["error"]["fields"]
    bad = await client.post(
        "/api/v1/offers", json={"title": "Rs 500 off", "reward_type": "fixed_amount", "amount_paise": 50000, "min_order_paise": 20000}
    )
    assert "amount_paise" in bad.json()["error"]["fields"]
    oid = await publish(
        client, title="Free papad", reward_type="free_item", item_id=ids["Masala papad"], audience="new", claim_mode="next_visit"
    )
    o = next(x for x in (await client.get("/api/v1/offers")).json()["offers"] if x["id"] == oid)
    assert o["status"] == "active" and o["version"] == 1 and o["item_name"] == "Masala papad"
    edited = await client.put(
        f"/api/v1/offers/{oid}",
        json={"title": "Free papad (members)", "reward_type": "free_item", "item_id": ids["Masala papad"], "audience": "new"},
    )
    assert next(x for x in edited.json()["offers"] if x["id"] == oid)["version"] == 2
    assert (await client.post(f"/api/v1/offers/{oid}/publish")).status_code == 409
    for step, state in (("pause", "paused"), ("resume", "active"), ("end", "expired")):
        assert next(x for x in (await client.post(f"/api/v1/offers/{oid}/{step}")).json()["offers"] if x["id"] == oid)["status"] == state
    assert (await client.post(f"/api/v1/offers/{oid}/archive")).status_code == 200
    assert all(x["id"] != oid for x in (await client.get("/api/v1/offers")).json()["offers"])
    waiter, _ = await join(client, new_client, "waiter")
    assert (await waiter.get("/api/v1/offers")).status_code == 403


async def test_welcome_reward_applies_on_the_bill_with_tax_on_the_discounted_value(client, new_client):
    r = await restaurant(client)
    host = await host_of(client)
    await enable(client)
    ids = await menu_ids(client)
    await publish(client, title="Welcome: free papad", reward_type="free_item", item_id=ids["Masala papad"], audience="new")
    await client.put("/api/v1/loyalty", json={"enabled": True, "earn_mode": "spend", "paise_per_point": 1000})
    member = await join_as_member(client, new_client, host, phone="9844455566")
    mine = (await member.get("/api/v1/public/members/rewards", params={"host": host})).json()
    assert [x["title"] for x in mine["rewards"]] == ["Welcome: free papad"] and mine["points"] == 0

    g, bill = await seated_member_with_bill(client, new_client, r, member, [("Paneer tikka", 1), ("Masala papad", 2)])
    rewards = (await g.get("/api/v1/guest/rewards")).json()
    assert rewards["member"]["name"] == "Meera" and len(rewards["rewards"]) == 1
    applied = (await g.post("/api/v1/guest/rewards/apply", json={"reward_id": rewards["rewards"][0]["id"]})).json()
    b = applied["bill"]
    # One papad (Rs 99) is free; the tax on its line falls to zero; the other papad and the tikka are taxed as usual.
    assert b["discount_paise"] == 9900 and b["discount_reason"] == "Reward: Welcome: free papad"
    assert b["subtotal_paise"] == 32000 + 19800 and b["total_paise"] == b["subtotal_paise"] - 9900 + b["tax_paise"]
    assert b["tax_paise"] < bill["tax_paise"]
    # Rewards don't combine with a manual discount, and the reward can't be used twice.
    assert (await client.put(f"/api/v1/bills/{b['id']}/discount", json={"kind": "percent", "value": 1000, "reason": "Regular"})).json()[
        "error"
    ]["code"] == "has_reward"
    # Paid: the reward is used and points are earned on what was spent before tax.
    await pay_all(client, b["id"], b["total_paise"])
    mine = (await member.get("/api/v1/public/members/rewards", params={"host": host})).json()
    assert mine["rewards"] == [] and mine["points"] == (32000 + 19800 - 9900) // 1000
    assert [h["kind"] for h in mine["history"]] == ["earn"]


async def test_refund_reverses_points_and_void_releases_the_reward(client, new_client):
    r = await restaurant(client)
    host = await host_of(client)
    await enable(client)
    await client.put("/api/v1/loyalty", json={"enabled": True, "earn_mode": "visit", "points_per_visit": 25})
    await publish(client, title="Rs 50 off", reward_type="fixed_amount", amount_paise=5000, min_order_paise=10000)
    member = await join_as_member(client, new_client, host, phone="9855566677")
    offers = (await member.get("/api/v1/public/members/rewards", params={"host": host})).json()["offers"]
    mine_id = (await member.get("/api/v1/public/members/me", params={"host": host})).json()["id"]
    claimed = (await member.post(f"/api/v1/public/members/offers/{offers[0]['id']}/claim", params={"host": host})).json()
    rid = claimed["rewards"][0]["id"]
    # Once per member.
    assert (await member.post(f"/api/v1/public/members/offers/{offers[0]['id']}/claim", params={"host": host})).status_code == 409

    g, bill = await seated_member_with_bill(client, new_client, r, member, [("Paneer tikka", 1)])
    desk = (await client.get(f"/api/v1/sessions/{(await client.get('/api/v1/billing')).json()['tables'][0]['id']}/rewards")).json()
    assert desk["member"]["name"] == "Meera" and desk["rewards"][0]["id"] == rid
    b = (await client.post(f"/api/v1/bills/{bill['id']}/reward", json={"reward_id": rid})).json()["bill"]
    assert b["discount_paise"] == 5000
    pid = await pay_all(client, b["id"], b["total_paise"])
    assert (await member.get("/api/v1/public/members/rewards", params={"host": host})).json()["points"] == 25
    # A refund reopens the bill: the points come off and the reward is back on the bill, not lost.
    assert (await client.post(f"/api/v1/payments/{pid}/refund", json={"amount_paise": 1000, "reason": "Cold dish"})).status_code == 201
    mine = (await member.get("/api/v1/public/members/rewards", params={"host": host})).json()
    assert mine["points"] == 0 and mine["rewards"][0]["status"] == "reserved"
    # Paid again: points again, once.
    await pay_all(client, b["id"], 1000)
    assert (await member.get("/api/v1/public/members/rewards", params={"host": host})).json()["points"] == 25
    # Refund everything and void: the reward is free to use another day.
    view = (await client.get("/api/v1/billing")).json()["tables"][0]["bill"]
    for pay in view["payments"]:
        left = pay["amount_paise"] - pay.get("refunded_paise", 0)
        if left > 0:
            await client.post(f"/api/v1/payments/{pay['id']}/refund", json={"amount_paise": left, "reason": "Void"})
    assert (await client.post(f"/api/v1/bills/{b['id']}/void", json={"reason": "Wrong table"})).status_code == 200
    mine = (await member.get("/api/v1/public/members/rewards", params={"host": host})).json()
    assert mine["rewards"][0]["status"] == "available" and mine["points"] == 0
    points = admin_sql(
        "select t.kind, t.points from loyalty_transactions t join customers c on c.id = t.customer_id "
        "where c.id = %s and t.reward_id is null order by t.created_at",
        mine_id,
    )
    assert [p[0] for p in points] == ["earn", "reverse", "adjust", "reverse"]


async def test_points_catalogue_and_adjustments(client, new_client):
    r = await restaurant(client)
    host = await host_of(client)
    await enable(client)
    ids = await menu_ids(client)
    await client.put("/api/v1/loyalty", json={"enabled": True, "earn_mode": "spend", "paise_per_point": 100})  # 1 point per rupee
    lo = (
        await client.post(
            "/api/v1/loyalty/rewards",
            json={"title": "Free papad", "reward_type": "free_item", "item_id": ids["Masala papad"], "points_cost": 200},
        )
    ).json()
    papad = lo["rewards"][0]
    member = await join_as_member(client, new_client, host, phone="9866677788")
    cid = (await member.get("/api/v1/public/members/me", params={"host": host})).json()["id"]
    assert (await member.post(f"/api/v1/public/members/catalogue/{papad['id']}/buy", params={"host": host})).json()["error"][
        "code"
    ] == "not_enough_points"
    assert (await client.post(f"/api/v1/customers/{cid}/points", json={"points": -5, "reason": "Test"})).status_code == 422
    after = (await client.post(f"/api/v1/customers/{cid}/points", json={"points": 250, "reason": "Welcome gift from the owner"})).json()
    assert after["points"] == 250
    bought = (await member.post(f"/api/v1/public/members/catalogue/{papad['id']}/buy", params={"host": host})).json()
    assert bought["points"] == 50 and bought["rewards"][0]["points_cost"] == 200  # held, not yet spent
    # Using it needs the dish on the order.
    g, bill = await seated_member_with_bill(client, new_client, r, member, [("Paneer tikka", 1)])
    rid = bought["rewards"][0]["id"]
    assert (await g.post("/api/v1/guest/rewards/apply", json={"reward_id": rid})).json()["error"]["code"] == "item_not_ordered"
    # The same reward can't sit on two bills; another member can't use it.
    stranger = await join_as_member(client, new_client, host, phone="9877788899", name="Other")
    g.cookies.update({k: v for k, v in stranger.cookies.items() if k == "dc_member"})
    assert (await g.post("/api/v1/guest/rewards/apply", json={"reward_id": rid})).status_code == 404
    waiter, _ = await join(client, new_client, "waiter")
    assert (await waiter.post(f"/api/v1/customers/{cid}/points", json={"points": 10, "reason": "Nice"})).status_code == 403


async def test_percent_cap_buy_x_get_y_and_isolation(client, new_client):
    r = await restaurant(client)
    host = await host_of(client)
    await enable(client)
    ids = await menu_ids(client)
    await publish(client, title="20% off, up to Rs 30", reward_type="percent", percent_bps=2000, max_discount_paise=3000, modes="dine_in")
    await publish(client, title="Buy 2 papad, 1 free", reward_type="buy_x_get_y", item_id=ids["Masala papad"], buy_qty=2, qty=1)
    member = await join_as_member(client, new_client, host, phone="9888899900")
    offers = (await member.get("/api/v1/public/members/rewards", params={"host": host})).json()["offers"]
    for o in offers:
        await member.post(f"/api/v1/public/members/offers/{o['id']}/claim", params={"host": host})
    mine = {x["title"]: x["id"] for x in (await member.get("/api/v1/public/members/rewards", params={"host": host})).json()["rewards"]}
    g, bill = await seated_member_with_bill(client, new_client, r, member, [("Paneer tikka", 1), ("Masala papad", 2)])
    assert (await g.post("/api/v1/guest/rewards/apply", json={"reward_id": mine["Buy 2 papad, 1 free"]})).json()["error"][
        "code"
    ] == "item_not_ordered"
    b = (await g.post("/api/v1/guest/rewards/apply", json={"reward_id": mine["20% off, up to Rs 30"]})).json()["bill"]
    assert b["discount_paise"] == 3000  # 20% of Rs 518 is over the Rs 30 cap
    # Taking it off restores the bill and frees the reward.
    b = (await g.delete("/api/v1/guest/rewards")).json()["bill"]
    assert b["discount_paise"] == 0 and b["reward_id"] is None
    # Another restaurant can't see or claim these offers.
    other = new_client()
    await restaurant(other)
    other_host = await host_of(other)
    await enable(other)
    assert (await member.get("/api/v1/public/members/rewards", params={"host": other_host})).status_code == 401
    assert (await other.get("/api/v1/offers")).json()["offers"] == []
