"""Branches: each device works in one branch; tables, menu and kitchen are scoped to it; customers stay shared."""

from .test_live import dish, restaurant, scan
from .test_setup import join


async def test_branches_scope_floor_menu_and_kitchen(client, new_client):
    r = await restaurant(client)
    waiter, _ = await join(client, new_client, "waiter")  # joined while there was one branch
    one = (await client.get("/api/v1/outlets")).json()[0]["id"]
    assert (await client.get("/api/v1/auth/me")).json()["active"]["branch_id"] is None  # one branch: no scope at all

    waiter_try = await waiter.post("/api/v1/outlets", json={"name": "Koramangala"})
    assert waiter_try.status_code == 403
    made = await client.post("/api/v1/outlets", json={"name": "Koramangala", "address": "80 Feet Rd"})
    assert made.status_code == 201
    two = made.json()["id"]
    assert (await client.post("/api/v1/outlets", json={"name": "Koramangala"})).status_code == 422

    # With two branches an owner may look at all of them, but must pick one before changing anything.
    assert (await client.post("/api/v1/sections", json={"name": "Patio"})).json()["error"]["code"] == "choose_branch"
    me = (await client.post("/api/v1/auth/branch", json={"outlet_id": two})).json()
    assert me["active"]["branch_id"] == two and len(me["active"]["branches"]) == 2
    assert (await client.get("/api/v1/floor")).json()["tables"] == []
    sec = (await client.post("/api/v1/sections", json={"name": "Indoor"})).json()["sections"][0]["id"]  # same name, other branch: fine
    t2 = (await client.post("/api/v1/tables/bulk", json={"section_id": sec, "count": 2})).json()["tables"]
    assert [t["label"] for t in t2] == ["T01", "T02"]

    # Copy branch one's menu, publish it here.
    copied = (await client.post(f"/api/v1/outlets/{two}/copy-menu", json={"from_outlet_id": one})).json()
    assert copied["items"] == 2 and copied["categories"] == 1
    assert (await client.post(f"/api/v1/outlets/{two}/copy-menu", json={"from_outlet_id": one})).json()["error"]["code"] == "menu_exists"
    menu = (await client.get("/api/v1/menu")).json()
    assert sum(len(c["items"]) for c in menu["categories"]) == 2
    assert menu["categories"][0]["items"][0]["station_id"] is not None  # stations copied and mapped
    assert (await client.post("/api/v1/menu/publish")).status_code == 200

    # A guest at branch two's table orders; only branch two's kitchen sees it.
    qr2 = (await client.get(f"/api/v1/tables/{t2[0]['id']}/qr")).json()["path"].removeprefix("/t/")
    g = await scan(new_client, qr2)
    item = dish((await g.get("/api/v1/guest/menu")).json(), "Masala papad")  # copied from branch one
    assert (
        await g.post("/api/v1/guest/orders", json={"idempotency_key": "branch-two-order-1", "items": [{"item_id": item["id"], "qty": 1}]})
    ).status_code == 201
    assert len((await client.get("/api/v1/kds/tickets")).json()["tickets"]) == 1
    await client.post("/api/v1/auth/branch", json={"outlet_id": one})
    assert (await client.get("/api/v1/kds/tickets")).json()["tickets"] == []
    assert len((await client.get("/api/v1/floor")).json()["tables"]) == 2  # branch one's own tables

    # The waiter belongs to branch one only: works there automatically, can't switch to branch two.
    assert (await waiter.get("/api/v1/auth/me")).json()["active"]["branch_id"] == one
    assert (await waiter.post("/api/v1/auth/branch", json={"outlet_id": two})).status_code == 404
    assert (await waiter.post("/api/v1/auth/branch", json={"outlet_id": None})).status_code == 403
    board = (await waiter.get("/api/v1/ops/board")).json()
    assert {t["id"] for t in board["tables"]}.isdisjoint({t["id"] for t in t2})
    assert r["qr"]
