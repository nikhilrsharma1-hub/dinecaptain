"""Growth phase 1: optional membership confirmed by staff, the customer list, and takeaway through the same order,
kitchen and billing engine."""

import uuid
from datetime import UTC, datetime, timedelta

from .conftest import signup
from .test_live import dish, restaurant, scan
from .test_setup import join


def key() -> str:
    return uuid.uuid4().hex


async def host_of(c) -> str:
    return (await c.get("/api/v1/qr-kit")).json()["host"]


async def enable(c, **kw):
    r = await c.patch("/api/v1/tenant/growth", json={"members_enabled": True, "takeaway_enabled": True, "takeaway_lead_minutes": 15} | kw)
    assert r.status_code == 200, r.text
    return r.json()


async def join_as_member(owner, new_client, host, phone="98765 43210", name="Meera", marketing=False):
    guest = new_client()
    r = await guest.post(
        "/api/v1/public/members/join",
        params={"host": host},
        json={"name": name, "phone": phone, "marketing": marketing, "birthday": "08-24"},
    )
    assert r.status_code == 201, r.text
    j = r.json()
    assert (await guest.get(f"/api/v1/public/members/join/{j['challenge_id']}", params={"host": host})).json()["status"] == "pending"
    ok = await owner.post("/api/v1/members/confirm", json={"phone": phone, "code": j["code"]})
    assert ok.status_code == 200, ok.text
    assert (await guest.get(f"/api/v1/public/members/join/{j['challenge_id']}", params={"host": host})).json()["status"] == "verified"
    return guest


async def test_joining_needs_staff_to_confirm_the_number(client, new_client):
    await restaurant(client)
    host = await host_of(client)
    g = new_client()
    body = {"name": "Meera", "phone": "+91 98765 43210", "marketing": True}
    # Off until the owner switches it on.
    assert (await g.post("/api/v1/public/members/join", params={"host": host}, json=body)).json()["error"]["code"] == "members_off"
    await enable(client, join_offer="A free starter on your next visit")
    cfg = (await g.get("/api/v1/public/members/config", params={"host": host})).json()
    assert cfg["enabled"] and cfg["join_offer"].startswith("A free") and cfg["signed_in"] is False and cfg["methods"] == ["staff"]
    assert (await g.post("/api/v1/public/members/join", params={"host": host}, json=body | {"phone": "12"})).status_code == 422
    j = (await g.post("/api/v1/public/members/join", params={"host": host}, json=body)).json()
    assert len(j["code"]) == 6
    # Nothing private before confirmation.
    assert (await g.get("/api/v1/public/members/me", params={"host": host})).status_code == 401
    wrong = "000000" if j["code"] != "000000" else "111111"
    r = await client.post("/api/v1/members/confirm", json={"phone": "9876543210", "code": wrong})
    assert r.status_code == 422 and r.json()["error"]["code"] == "wrong_code"
    chef, _ = await join(client, new_client, "chef")
    assert (await chef.post("/api/v1/members/confirm", json={"phone": "9876543210", "code": j["code"]})).status_code == 403
    waiter, _ = await join(client, new_client, "waiter")
    assert (await waiter.post("/api/v1/members/confirm", json={"phone": "9876543210", "code": j["code"]})).json()["name"] == "Meera"
    # Another phone can't use the same challenge.
    assert (await new_client().get(f"/api/v1/public/members/join/{j['challenge_id']}", params={"host": host})).status_code == 404
    assert (await g.get(f"/api/v1/public/members/join/{j['challenge_id']}", params={"host": host})).json()["status"] == "verified"
    me = (await g.get("/api/v1/public/members/me", params={"host": host})).json()
    assert me["name"] == "Meera" and me["phone"] == "+919876543210" and me["marketing"] is True and me["visit_count"] == 0
    # The challenge is spent: polling again doesn't sign in another phone.
    assert (await g.get(f"/api/v1/public/members/join/{j['challenge_id']}", params={"host": host})).status_code == 404

    # Opting out is recorded, as a new entry.
    me = (await g.patch("/api/v1/public/members/me", params={"host": host}, json={"marketing": False, "anniversary": "02-14"})).json()
    assert me["marketing"] is False and me["anniversary"] == "02-14"
    cid = me["id"]
    detail = (await client.get(f"/api/v1/customers/{cid}")).json()
    assert [c["granted"] for c in detail["consents"]] == [False, True]
    assert (await g.patch("/api/v1/public/members/me", params={"host": host}, json={"birthday": "13-40"})).status_code == 422


async def test_member_privacy_and_isolation(client, new_client):
    await restaurant(client)
    host = await host_of(client)
    await enable(client)
    g = await join_as_member(client, new_client, host, phone="9811122233", name="=HYPERLINK(1)")
    # Another restaurant can't see this member, and the member's sign-in doesn't work there.
    other = new_client()
    await restaurant(other)
    other_host = await host_of(other)
    await enable(other)
    assert (await other.get("/api/v1/customers")).json()["customers"] == []
    assert (await g.get("/api/v1/public/members/me", params={"host": other_host})).status_code == 401
    # Export: owner only, and a name can't run as a spreadsheet formula.
    manager, _ = await join(client, new_client, "manager")
    assert (await manager.get("/api/v1/customers.csv")).status_code == 403
    csv = (await client.get("/api/v1/customers.csv")).text
    assert "'=HYPERLINK(1)" in csv and "+919811122233" in csv
    # The member deletes their details.
    assert (await g.delete("/api/v1/public/members/me", params={"host": host})).status_code == 204
    assert (await g.get("/api/v1/public/members/me", params={"host": host})).status_code == 401
    assert (await client.get("/api/v1/customers")).json()["customers"] == []
    # The number can join again later, as a new member.
    await join_as_member(client, new_client, host, phone="9811122233", name="Back again")
    assert [c["name"] for c in (await client.get("/api/v1/customers")).json()["customers"]] == ["Back again"]


async def test_takeaway_uses_the_kitchen_and_bill_and_hands_over_against_the_code(client, new_client):
    await restaurant(client)
    host = await host_of(client)
    anon = new_client()
    assert (await anon.get("/api/v1/public/takeaway", params={"host": host})).json()["enabled"] is False
    await enable(client)
    page = (await anon.get("/api/v1/public/takeaway", params={"host": host})).json()
    papad = dish(page["menu"], "Masala papad")
    order = {
        "name": "Ravi",
        "phone": "9000011111",
        "idempotency_key": key(),
        "items": [{"item_id": papad["id"], "qty": 2, "option_ids": []}],
    }
    too_soon = (datetime.now(UTC) + timedelta(minutes=5)).isoformat()
    bad = await anon.post("/api/v1/public/takeaway/orders", params={"host": host}, json=order | {"pickup_at": too_soon})
    assert bad.status_code == 422 and "pickup_at" in bad.json()["error"]["fields"]
    placed = await anon.post("/api/v1/public/takeaway/orders", params={"host": host}, json=order)
    assert placed.status_code == 201, placed.text
    p = placed.json()
    assert len(p["pickup_code"]) == 4 and p["status_path"].startswith("/pickup/")
    token = p["status_path"].rsplit("/", 1)[1]
    # A retry of the same request doesn't order twice.
    assert (await anon.post("/api/v1/public/takeaway/orders", params={"host": host}, json=order)).status_code == 409
    st = (await anon.get(f"/api/v1/public/takeaway/status/{token}")).json()
    assert st["pickup_state"] == "placed" and st["items"][0]["name"] == "Masala papad" and st["bill"]["total_paise"] > 0

    # The kitchen sees it as a takeaway ticket; the queue at the desk too.
    kds = (await client.get("/api/v1/kds/tickets")).json()
    tk = next(t for t in kds["tickets"] if t["takeaway"])
    assert tk["table_label"] == f"Takeaway {p['pickup_code']}" and tk["contact_name"] == "Ravi"
    q = (await client.get("/api/v1/takeaway")).json()
    sid = q["orders"][0]["id"]
    assert q["orders"][0]["pickup_state"] == "placed" and q["orders"][0]["contact_phone"] == "+919000011111"
    assert (await client.post(f"/api/v1/takeaway/{sid}/accept")).json()["orders"][0]["pickup_state"] == "accepted"
    # Last dish ready -> ready to collect, and no waiter task is created for a takeaway.
    await client.post(f"/api/v1/kds/tickets/{tk['order_id']}", json={"to": "ready"})
    assert (await anon.get(f"/api/v1/public/takeaway/status/{token}")).json()["pickup_state"] == "ready"
    assert not any(t.get("order_id") == tk["order_id"] for t in (await client.get("/api/v1/ops/board")).json()["tasks"])

    # Hand over only when paid, and only against the right code.
    assert (await client.post(f"/api/v1/takeaway/{sid}/collect", json={"code": p["pickup_code"]})).json()["error"]["code"] == "unpaid"
    desk = (await client.post(f"/api/v1/sessions/{sid}/bill")).json()
    bill = next(s["bill"] for s in desk["tables"] if s["id"] == sid)
    assert next(s["label"] for s in desk["tables"] if s["id"] == sid) == f"Takeaway {p['pickup_code']}"
    pay = await client.post(
        f"/api/v1/bills/{bill['id']}/payments", json={"method": "upi", "amount_paise": bill["total_paise"], "idempotency_key": key()}
    )
    assert pay.status_code == 201, pay.text
    wrong = "0000" if p["pickup_code"] != "0000" else "1111"
    assert (await client.post(f"/api/v1/takeaway/{sid}/collect", json={"code": wrong})).json()["error"]["code"] == "wrong_code"
    done = (await client.post(f"/api/v1/takeaway/{sid}/collect", json={"code": p["pickup_code"]})).json()
    assert next(o for o in done["orders"] if o["id"] == sid)["pickup_state"] == "collected"
    assert (await anon.get(f"/api/v1/public/takeaway/status/{token}")).json()["pickup_state"] == "collected"
    assert not any(t["takeaway"] for t in (await client.get("/api/v1/kds/tickets")).json()["tickets"])
    # Payments show the takeaway in the E-Operator timeline instead of breaking it.
    assert (await client.get("/api/v1/operator/briefing")).status_code == 200
    timeline = (await client.get("/api/v1/operator/timeline")).json()
    assert any(f"Takeaway {p['pickup_code']}" in str(e) for e in timeline.get("events", timeline))


async def test_takeaway_cancel_and_member_link(client, new_client):
    r = await restaurant(client)
    host = await host_of(client)
    await enable(client)
    member = await join_as_member(client, new_client, host, phone="9822233344")
    page = (await member.get("/api/v1/public/takeaway", params={"host": host})).json()
    tikka = dish(page["menu"], "Paneer tikka")
    opt = next(o["id"] for g in tikka["modifier_groups"] for o in g["options"] if o["name"] == "Mild")
    p = (await member.post(
        "/api/v1/public/takeaway/orders", params={"host": host},
        json={"name": "Meera", "phone": "9822233344", "idempotency_key": key(), "items": [{"item_id": tikka["id"], "qty": 1, "option_ids": [opt]}]},
    )).json()  # fmt: skip
    # A member's takeaway counts as a visit.
    me = (await member.get("/api/v1/public/members/me", params={"host": host})).json()
    assert me["visit_count"] == 1 and me["visits"][0]["kind"] == "takeaway"
    sid = (await client.get("/api/v1/takeaway")).json()["orders"][0]["id"]
    waiter, _ = await join(client, new_client, "waiter")
    assert (await waiter.post(f"/api/v1/takeaway/{sid}/cancel", json={"reason": "Customer called"})).status_code == 403
    done = (await client.post(f"/api/v1/takeaway/{sid}/cancel", json={"reason": "Customer called"})).json()
    assert next(o for o in done["orders"] if o["id"] == sid)["pickup_state"] == "cancelled"
    assert not any(t["takeaway"] for t in (await client.get("/api/v1/kds/tickets")).json()["tickets"])
    assert (await client.post(f"/api/v1/takeaway/{sid}/collect", json={"code": p["pickup_code"]})).status_code == 409

    # At a table: a member adds the visit to their rewards with one tap (and only theirs).
    g = await scan(new_client, r["qr"][0])
    g.cookies.update({k: v for k, v in member.cookies.items() if k == "dc_member"})
    assert (await g.post("/api/v1/guest/member/link")).json()["member_linked"] is True
    assert (await member.get("/api/v1/public/members/me", params={"host": host})).json()["visit_count"] == 2
    stranger = await join_as_member(client, new_client, host, phone="9833344455", name="Other")
    g.cookies.update({k: v for k, v in stranger.cookies.items() if k == "dc_member"})
    assert (await g.post("/api/v1/guest/member/link")).json()["error"]["code"] == "already_linked"
    # The customer list: groups and counts.
    lst = (await client.get("/api/v1/customers", params={"segment": "repeat"})).json()
    assert [c["name"] for c in lst["customers"]] == ["Meera"] and lst["counts"]["all"] == 2
    assert (await client.get("/api/v1/customers", params={"q": "983334"})).json()["customers"][0]["name"] == "Other"
    assert (await client.get("/api/v1/customers", params={"segment": "nope"})).status_code == 422


async def test_takeaway_off_and_roles(client, new_client):
    await signup(client)
    host = await host_of(client)
    order = {
        "name": "X",
        "phone": "9000000000",
        "idempotency_key": key(),
        "items": [{"item_id": str(uuid.uuid4()), "qty": 1, "option_ids": []}],
    }
    assert (await new_client().post("/api/v1/public/takeaway/orders", params={"host": host}, json=order)).json()["error"][
        "code"
    ] == "takeaway_off"
    assert (await new_client().get("/api/v1/public/takeaway", params={"host": "nobody.example.org"})).status_code == 404
    waiter, _ = await join(client, new_client, "waiter")
    assert (await waiter.patch("/api/v1/tenant/growth", json={"takeaway_enabled": True})).status_code == 403
