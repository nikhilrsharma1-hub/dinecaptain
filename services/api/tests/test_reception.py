"""Reception: bookings hold a table for a time, the waiting list holds people at the door, seating opens the table."""

from datetime import UTC, datetime, timedelta

from .test_live import restaurant
from .test_setup import join


def at(minutes: int) -> str:
    return (datetime.now(UTC) + timedelta(minutes=minutes)).isoformat()


async def test_bookings_hold_tables_and_seat_guests(client, new_client):
    r = await restaurant(client)
    tables = (await client.get("/api/v1/reception")).json()["tables"]
    t1, t2 = tables[0]["id"], tables[1]["id"]

    b = await client.post(
        "/api/v1/reception/bookings",
        json={"name": "Mehta", "phone": "+91 98765 43210", "party_size": 6, "starts_at": at(30), "table_id": t1},
    )
    assert b.status_code == 201, b.text
    d = b.json()
    mehta = d["id"]
    assert d["counts"]["bookings"] == 1 and d["counts"]["covers"] == 6
    booking = next(x for x in d["bookings"] if x["id"] == mehta)
    assert booking["phone"] == "+919876543210" and booking["table_label"] == "T01"
    # The table shows as held, because the booking is within the next 90 minutes.
    assert next(t for t in d["tables"] if t["id"] == t1)["held_for"]["name"] == "Mehta"

    # The same table can't be booked twice around the same time; another table can.
    clash = await client.post("/api/v1/reception/bookings", json={"name": "Rao", "party_size": 2, "starts_at": at(60), "table_id": t1})
    assert clash.status_code == 409 and clash.json()["error"]["code"] == "table_taken"
    made = await client.post("/api/v1/reception/bookings", json={"name": "Rao", "party_size": 2, "starts_at": at(60), "table_id": t2})
    assert made.status_code == 201
    rao = made.json()["id"]  # may fall on tomorrow near midnight, so keep its id rather than look in today's list
    assert (
        await client.post("/api/v1/reception/bookings", json={"name": "Old", "party_size": 2, "starts_at": at(-180)})
    ).status_code == 422
    bad = await client.post("/api/v1/reception/bookings", json={"name": "X", "phone": "call me", "party_size": 2, "starts_at": at(60)})
    assert bad.status_code == 422 and "phone" in bad.json()["error"]["fields"]

    # Seating opens the table; the live floor sees it occupied.
    seated = (await client.post(f"/api/v1/reception/{mehta}/seat", json={"table_id": t1})).json()
    assert next(x for x in seated["bookings"] if x["id"] == mehta)["status"] == "seated"
    assert next(t for t in seated["tables"] if t["id"] == t1)["occupied"] is True
    board = (await client.get("/api/v1/ops/board")).json()
    assert next(t for t in board["tables"] if t["id"] == t1)["session"] is not None
    # A busy table can't be seated again, and a seated booking is finished.
    assert (await client.post(f"/api/v1/reception/{rao}/seat", json={"table_id": t1})).json()["error"]["code"] == "table_busy"
    assert (await client.post(f"/api/v1/reception/{mehta}/seat", json={"table_id": t2})).status_code == 409

    # No-show and cancel.
    after = (await client.patch(f"/api/v1/reception/{rao}", json={"status": "no_show"})).json()
    assert next(x for x in after["bookings"] if x["id"] == rao)["status"] == "no_show"

    # Only floor and desk roles use reception; a chef can't.
    chef, _ = await join(client, new_client, "chef")
    assert (await chef.get("/api/v1/reception")).status_code == 403
    waiter, _ = await join(client, new_client, "waiter")
    assert (await waiter.get("/api/v1/reception")).status_code == 200
    assert r  # restaurant fixture used


async def test_waiting_list(client, new_client):
    await restaurant(client)
    d = (await client.post("/api/v1/reception/waitlist", json={"name": "Kapoor", "party_size": 4, "quote_minutes": 15})).json()
    k = d["id"]
    assert d["counts"]["waiting"] == 1 and d["waitlist"][0]["waited_minutes"] == 0
    d = (await client.patch(f"/api/v1/reception/{k}", json={"status": "notified"})).json()
    assert d["waitlist"][0]["status"] == "notified" and d["waitlist"][0]["notified_at"] is not None
    assert (await client.patch(f"/api/v1/reception/{k}", json={"status": "booked"})).status_code == 422
    table = d["tables"][0]["id"]
    d = (await client.post(f"/api/v1/reception/{k}/seat", json={"table_id": table})).json()
    assert d["counts"]["waiting"] == 0 and d["waitlist"] == []
    # Another restaurant sees none of this.
    other = new_client()
    await restaurant(other)
    assert (await other.get("/api/v1/reception")).json()["counts"] == {"bookings": 0, "covers": 0, "waiting": 0, "waiting_covers": 0}
    assert (await other.patch(f"/api/v1/reception/{k}", json={"status": "cancelled"})).status_code == 404
