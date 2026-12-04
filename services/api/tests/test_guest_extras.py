"""Dish photos and Hindi names on the guest menu; table bookings made online."""

import base64
from datetime import UTC, datetime, timedelta

from .test_live import dish, restaurant, scan
from .test_logo import PNG

B64 = base64.b64encode(PNG).decode()


async def test_dish_photo_and_hindi_name(client, new_client):
    r = await restaurant(client)
    menu = (await client.get("/api/v1/menu")).json()
    papad = dish(menu, "Masala papad")
    upd = {
        k: papad[k]
        for k in (
            "category_id",
            "name",
            "description",
            "price_paise",
            "tax_bps",
            "diet",
            "allergens",
            "station_id",
            "prep_minutes",
            "available",
        )
    }
    assert (
        await client.put(f"/api/v1/menu/items/{papad['id']}", json=upd | {"name_hi": "मसाला पापड़", "modifier_groups": []})
    ).status_code == 200
    assert (await client.post("/api/v1/menu/publish")).status_code == 200
    m = (await client.put(f"/api/v1/menu/items/{papad['id']}/photo", json={"type": "image/png", "data": B64})).json()
    url = dish(m, "Masala papad")["photo_url"]
    assert url.startswith(f"/api/v1/public/dish/{papad['id']}?v=")
    assert m["has_unpublished_changes"] is False  # a photo doesn't need republishing
    got = await new_client().get(url)
    assert got.status_code == 200 and got.content == PNG and "immutable" in got.headers["cache-control"]
    g = await scan(new_client, r["qr"][0])
    gp = dish((await g.get("/api/v1/guest/menu")).json(), "Masala papad")
    assert gp["photo_url"] == url and gp["name_hi"] == "मसाला पापड़"
    assert (await client.put(f"/api/v1/menu/items/{papad['id']}/photo", json={"type": "image/jpeg", "data": B64})).status_code == 422


async def test_online_booking(client, new_client):
    await restaurant(client)
    host = next(d["hostname"] for d in (await client.get("/api/v1/tenant")).json()["domains"] if d["kind"] == "default")
    guest = new_client()
    info = (await guest.get("/api/v1/public/booking", params={"host": host})).json()
    assert info["enabled"] is False
    when = (datetime.now(UTC) + timedelta(days=2)).replace(hour=8, minute=0, second=0, microsecond=0)  # 13:30 IST
    body = {
        "host": host,
        "name": "Meera",
        "phone": "+91 99887 76655",
        "party_size": 4,
        "starts_at": when.isoformat(),
        "notes": "Window please",
    }
    assert (await guest.post("/api/v1/public/bookings", json=body)).json()["error"]["code"] == "booking_off"
    d = (await client.put("/api/v1/reception/online", json={"enabled": True})).json()
    assert d["online_booking"] is True
    made = await guest.post("/api/v1/public/bookings", json=body)
    assert made.status_code == 201, made.text
    day = when.astimezone(__import__("zoneinfo").ZoneInfo("Asia/Kolkata")).date().isoformat()
    rec = (await client.get("/api/v1/reception", params={"date": day})).json()
    b = next(x for x in rec["bookings"] if x["id"] == made.json()["id"])
    assert b["source"] == "online" and b["phone"] == "+919988776655" and b["notes"] == "Window please"
    # Too soon, or when the restaurant is closed, is refused.
    soon = body | {"starts_at": (datetime.now(UTC) + timedelta(minutes=5)).isoformat()}
    assert (await guest.post("/api/v1/public/bookings", json=soon)).status_code == 422
    o = (await client.get("/api/v1/outlets")).json()[0]
    await client.patch(
        f"/api/v1/outlets/{o['id']}",
        json={"name": o["name"], "hours": {d: [["18:00", "23:00"]] for d in ("mon", "tue", "wed", "thu", "fri", "sat", "sun")}},
    )
    closed = await guest.post("/api/v1/public/bookings", json=body)
    assert closed.status_code == 422 and "closed" in closed.json()["error"]["message"]
    assert (await guest.post("/api/v1/public/bookings", json=body | {"phone": ""})).status_code == 422
