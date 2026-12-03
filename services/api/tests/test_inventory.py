"""Inventory: orders use stock, dishes go out of stock and come back by themselves, and the ledger adds up."""

from .conftest import signup
from .test_live import dish, restaurant, scan
from .test_setup import join


async def stocked(c, paneer="1000", papad="10") -> dict:
    """A restaurant with two tracked ingredients: paneer (150 g per tikka) and papad (2 per masala papad)."""
    r = await restaurant(c)
    menu = (await c.get("/api/v1/menu")).json()
    items = {i["name"]: i["id"] for cat in menu["categories"] for i in cat["items"]}
    inv = (
        await c.post("/api/v1/inventory/ingredients", json={"name": "Paneer", "unit": "g", "reorder_at": "500", "opening": paneer})
    ).json()
    inv = (await c.post("/api/v1/inventory/ingredients", json={"name": "Papad", "unit": "pc", "reorder_at": "4", "opening": papad})).json()
    ing = {i["name"]: i["id"] for i in inv["ingredients"]}
    assert (
        await c.put(f"/api/v1/inventory/recipes/{items['Paneer tikka']}", json={"lines": [{"ingredient_id": ing["Paneer"], "qty": "150"}]})
    ).status_code == 200
    assert (
        await c.put(f"/api/v1/inventory/recipes/{items['Masala papad']}", json={"lines": [{"ingredient_id": ing["Papad"], "qty": "2"}]})
    ).status_code == 200
    return r | {"items": items, "ing": ing}


async def stock(c) -> dict:
    return {i["name"]: i for i in (await c.get("/api/v1/inventory")).json()["ingredients"]}


async def order(g, name: str, qty: int, key: str):
    item = dish((await g.get("/api/v1/guest/menu")).json(), name)
    opts = [grp["options"][0]["id"] for grp in item["modifier_groups"] if grp["min_select"] > 0]
    return await g.post(
        "/api/v1/guest/orders", json={"idempotency_key": key, "items": [{"item_id": item["id"], "qty": qty, "option_ids": opts}]}
    )


async def test_orders_use_stock_and_dishes_sell_out_and_return(client, new_client):
    r = await stocked(client)
    g = await scan(new_client, r["qr"][0])
    assert (await order(g, "Paneer tikka", 2, "inv-order-0001")).status_code == 201
    s = await stock(client)
    assert float(s["Paneer"]["on_hand"]) == 700 and s["Paneer"]["state"] == "ok" and float(s["Paneer"]["used_7d"]) == 300
    # The same request again (bad connection) must not use stock twice.
    assert (await order(g, "Paneer tikka", 2, "inv-order-0001")).status_code in (200, 201)
    assert float((await stock(client))["Paneer"]["on_hand"]) == 700

    # 4 more leaves 100 g: under the reorder level, and not enough for one more serving.
    assert (await order(g, "Paneer tikka", 4, "inv-order-0002")).status_code == 201
    s = await stock(client)
    assert float(s["Paneer"]["on_hand"]) == 100 and s["Paneer"]["state"] == "low"
    menu = (await g.get("/api/v1/guest/menu")).json()
    assert dish(menu, "Paneer tikka")["available"] is False and dish(menu, "Masala papad")["available"] is True
    refused = await order(g, "Paneer tikka", 1, "inv-order-0003")
    assert refused.status_code == 409 and refused.json()["error"]["code"] == "item_unavailable"

    # A delivery arrives: the dish is back without anyone touching the menu.
    inv = (
        await client.post(
            f"/api/v1/inventory/ingredients/{r['ing']['Paneer']}/movements", json={"kind": "purchase", "qty": "2000", "cost_paise": 80000}
        )
    ).json()
    assert float(next(i for i in inv["ingredients"] if i["name"] == "Paneer")["on_hand"]) == 2100
    assert dish((await g.get("/api/v1/guest/menu")).json(), "Paneer tikka")["available"] is True
    assert (
        inv["movements"][0]["kind"] == "purchase"
        and inv["movements"][0]["cost_paise"] == 80000
        and float(inv["movements"][0]["balance_after"]) == 2100
    )


async def test_cancelled_before_cooking_gives_stock_back_but_not_after(client, new_client):
    r = await stocked(client)
    g = await scan(new_client, r["qr"][0])
    await order(g, "Masala papad", 2, "inv-cancel-0001")
    await order(g, "Masala papad", 1, "inv-cancel-0002")
    assert float((await stock(client))["Papad"]["on_hand"]) == 4
    board = (await client.get("/api/v1/ops/board")).json()
    first, second = [o["items"][0]["id"] for t in board["tables"] if t["session"] for o in t["session"]["orders"]]
    assert (await client.post(f"/api/v1/ops/items/{first}/cancel", json={"reason": "Guest changed mind"})).status_code == 200
    assert float((await stock(client))["Papad"]["on_hand"]) == 8
    # Once the kitchen has started, the papad is used whether or not it is served.
    assert (await client.post(f"/api/v1/kds/items/{second}", json={"to": "preparing"})).status_code == 200
    assert (await client.post(f"/api/v1/ops/items/{second}/cancel", json={"reason": "Guest left"})).status_code == 200
    s = await stock(client)
    assert float(s["Papad"]["on_hand"]) == 8
    kinds = [m["kind"] for m in (await client.get("/api/v1/inventory")).json()["movements"] if m["ingredient"] == "Papad"]
    assert kinds == ["return", "usage", "usage", "count"]


async def test_waste_counts_and_never_blocking_on_a_wrong_count(client, new_client):
    r = await stocked(client, paneer="200")
    pid = r["ing"]["Paneer"]
    assert (await client.post(f"/api/v1/inventory/ingredients/{pid}/movements", json={"kind": "wastage", "qty": "50"})).status_code == 422
    inv = (
        await client.post(f"/api/v1/inventory/ingredients/{pid}/movements", json={"kind": "wastage", "qty": "50", "note": "Dropped tray"})
    ).json()
    assert float(inv["ingredients"][0]["on_hand"]) == 150 and float(inv["ingredients"][0]["wasted_7d"]) == 50
    # One serving left. A guest orders two at once: the order goes through, and the screen asks for a recount.
    g = await scan(new_client, r["qr"][0])
    assert (await order(g, "Paneer tikka", 2, "inv-waste-0001")).status_code == 201
    s = await stock(client)
    assert float(s["Paneer"]["on_hand"]) == -150 and s["Paneer"]["state"] == "recount"
    # The chef counts the shelf: 600 g really there. The ledger records the correction.
    inv = (
        await client.post(f"/api/v1/inventory/ingredients/{pid}/movements", json={"kind": "count", "qty": "600", "note": "Evening count"})
    ).json()
    move = inv["movements"][0]
    assert move["kind"] == "count" and float(move["delta"]) == 750 and float(move["balance_after"]) == 600
    assert dish((await g.get("/api/v1/guest/menu")).json(), "Paneer tikka")["available"] is True
    # Counting to zero is allowed, and sells the dish out.
    await client.post(f"/api/v1/inventory/ingredients/{pid}/movements", json={"kind": "count", "qty": "0"})
    assert (await stock(client))["Paneer"]["state"] == "out"
    assert dish((await g.get("/api/v1/guest/menu")).json(), "Paneer tikka")["available"] is False
    # Unless the manager says this ingredient shouldn't take dishes off the menu.
    await client.patch(f"/api/v1/inventory/ingredients/{pid}", json={"auto_sold_out": False})
    assert dish((await g.get("/api/v1/guest/menu")).json(), "Paneer tikka")["available"] is True


async def test_manual_sold_out_and_stock_are_independent(client, new_client):
    r = await stocked(client)
    g = await scan(new_client, r["qr"][0])
    tikka = r["items"]["Paneer tikka"]
    await client.patch(f"/api/v1/menu/items/{tikka}/availability", json={"available": False})
    await client.post(f"/api/v1/inventory/ingredients/{r['ing']['Paneer']}/movements", json={"kind": "purchase", "qty": "5000"})
    # Plenty of paneer, but the chef took the dish off by hand: it stays off.
    assert dish((await g.get("/api/v1/guest/menu")).json(), "Paneer tikka")["available"] is False
    # Removing the ingredient stops it counting.
    await client.patch(f"/api/v1/menu/items/{tikka}/availability", json={"available": True})
    await client.post(f"/api/v1/inventory/ingredients/{r['ing']['Paneer']}/movements", json={"kind": "count", "qty": "0"})
    assert dish((await g.get("/api/v1/guest/menu")).json(), "Paneer tikka")["available"] is False
    inv = (await client.delete(f"/api/v1/inventory/ingredients/{r['ing']['Paneer']}")).json()
    assert [i["name"] for i in inv["ingredients"]] == ["Papad"] and tikka not in inv["recipes"]
    assert dish((await g.get("/api/v1/guest/menu")).json(), "Paneer tikka")["available"] is True


async def test_roles_validation_and_isolation(client, new_client):
    r = await stocked(client)
    chef, _ = await join(client, new_client, "chef")
    waiter, _ = await join(client, new_client, "waiter")
    stranger = new_client()
    await signup(stranger)
    pid = r["ing"]["Paneer"]
    # The kitchen can see stock and record a delivery, but not change the setup.
    assert (await chef.get("/api/v1/inventory")).json()["can_manage"] is False
    assert (await chef.post(f"/api/v1/inventory/ingredients/{pid}/movements", json={"kind": "purchase", "qty": "100"})).status_code == 201
    assert (await chef.post("/api/v1/inventory/ingredients", json={"name": "Salt", "unit": "g"})).status_code == 403
    assert (await waiter.get("/api/v1/inventory")).status_code == 403
    # Another restaurant sees nothing of this one and can't touch it.
    assert (await stranger.get("/api/v1/inventory")).json()["ingredients"] == []
    assert (
        await stranger.post(f"/api/v1/inventory/ingredients/{pid}/movements", json={"kind": "purchase", "qty": "100"})
    ).status_code == 404
    assert (await stranger.put(f"/api/v1/inventory/recipes/{r['items']['Paneer tikka']}", json={"lines": []})).status_code == 404
    other = (await stranger.post("/api/v1/inventory/ingredients", json={"name": "Paneer", "unit": "g"})).json()["ingredients"][0]["id"]
    bad = await client.put(
        f"/api/v1/inventory/recipes/{r['items']['Paneer tikka']}", json={"lines": [{"ingredient_id": other, "qty": "1"}]}
    )
    assert bad.status_code == 422
    # Validation.
    assert (await client.post("/api/v1/inventory/ingredients", json={"name": "paneer", "unit": "g"})).status_code == 409
    assert (await client.post("/api/v1/inventory/ingredients", json={"name": "Oil", "unit": "cups"})).status_code == 422
    assert (await client.post(f"/api/v1/inventory/ingredients/{pid}/movements", json={"kind": "usage", "qty": "5"})).status_code == 422
    assert (await client.post(f"/api/v1/inventory/ingredients/{pid}/movements", json={"kind": "purchase", "qty": "-5"})).status_code == 422
    dup = [{"ingredient_id": pid, "qty": "1"}, {"ingredient_id": pid, "qty": "2"}]
    assert (await client.put(f"/api/v1/inventory/recipes/{r['items']['Paneer tikka']}", json={"lines": dup})).status_code == 422
    # Suppliers.
    inv = (await client.post("/api/v1/inventory/suppliers", json={"name": "Amul Dairy", "phone": "98200 00000"})).json()
    sid = inv["suppliers"][0]["id"]
    assert (await client.post("/api/v1/inventory/suppliers", json={"name": "amul dairy"})).status_code == 409
    inv = (await client.patch(f"/api/v1/inventory/ingredients/{pid}", json={"supplier_id": sid})).json()
    assert next(i for i in inv["ingredients"] if i["id"] == pid)["supplier_id"] == sid
    inv = (await client.delete(f"/api/v1/inventory/suppliers/{sid}")).json()
    assert inv["suppliers"] == [] and next(i for i in inv["ingredients"] if i["id"] == pid)["supplier_id"] is None


async def test_e_operator_reports_stock_in_plain_words(client, new_client):
    r = await stocked(client, paneer="2600", papad="3")
    g = await scan(new_client, r["qr"][0])
    await order(g, "Masala papad", 1, "inv-op-0001")  # 1 left: can't make another
    await client.post(f"/api/v1/inventory/ingredients/{r['ing']['Paneer']}/movements", json={"kind": "count", "qty": "450"})
    lines = {x["text"]: x for x in (await client.get("/api/v1/operator/briefing")).json()["lines"]}
    out = next(t for t in lines if t.startswith("Some ingredients can't cover another serving."))
    assert (
        "Off the menu because of it: Masala papad." in out and lines[out]["level"] == "attention" and lines[out]["link"] == "/app/inventory"
    )
    assert "Running low: Paneer (450 g left), Papad (1 left)." in lines
    await client.post(f"/api/v1/inventory/ingredients/{r['ing']['Paneer']}/movements", json={"kind": "count", "qty": "0"})
    texts = [x["text"] for x in (await client.get("/api/v1/operator/briefing")).json()["lines"]]
    assert any(t.startswith("Out of stock: Paneer. Off the menu because of it: Masala papad, Paneer tikka.") for t in texts)
