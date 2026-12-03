"""Phase 2: floor plan, kitchen stations, menu (draft, import, publish), shifts and assignments."""

import re

import psycopg
import pytest

from .conftest import PASSWORD, app_sql, signup, uniq


async def section(c, name="Indoor") -> str:
    r = await c.post("/api/v1/sections", json={"name": name})
    assert r.status_code == 201, r.text
    return next(s["id"] for s in r.json()["sections"] if s["name"] == name)


async def join(owner, new_client, role: str) -> tuple:
    email = f"{uniq()}@example.com"
    await owner.post("/api/v1/staff/invites", json={"email": email, "role": role})
    body = (await owner.get("/api/v1/dev/outbox", params={"to": email})).json()[0]["body_text"]
    c = new_client()
    me = (
        await c.post(
            "/api/v1/invites/accept",
            json={"token": re.search(r"token=([\w-]+)", body).group(1), "full_name": f"{role.title()} Person", "password": PASSWORD},
        )
    ).json()
    return c, me["user"]["id"]


async def test_sections_and_bulk_tables(client):
    await signup(client)
    sid = await section(client)
    dup = await client.post("/api/v1/sections", json={"name": "indoor"})
    assert dup.status_code == 422 and "name" in dup.json()["error"]["fields"]
    floor = (await client.post("/api/v1/tables/bulk", json={"section_id": sid, "count": 12, "seats": 4})).json()
    labels = [t["label"] for t in floor["tables"]]
    assert labels == [f"T{n:02d}" for n in range(1, 13)]
    assert len({(t["x"], t["y"]) for t in floor["tables"]}) == 12  # laid out without stacking
    # A second batch continues the numbering instead of colliding.
    floor = (await client.post("/api/v1/tables/bulk", json={"section_id": sid, "count": 2})).json()
    assert [t["label"] for t in floor["tables"]][-2:] == ["T13", "T14"]


async def test_table_edit_layout_and_delete(client):
    await signup(client)
    sid = await section(client)
    floor = (await client.post("/api/v1/tables/bulk", json={"section_id": sid, "count": 2})).json()
    a, b = floor["tables"]
    clash = await client.patch(f"/api/v1/tables/{a['id']}", json={"label": "t02"})
    assert clash.status_code == 422 and "label" in clash.json()["error"]["fields"]
    floor = (await client.patch(f"/api/v1/tables/{a['id']}", json={"label": "Window 1", "seats": 2, "shape": "round"})).json()
    t = next(t for t in floor["tables"] if t["id"] == a["id"])
    assert (t["label"], t["seats"], t["shape"]) == ("Window 1", 2, "round")
    floor = (
        await client.put("/api/v1/floor/layout", json={"tables": [{"id": a["id"], "x": 300, "y": 200, "w": 96, "h": 96, "rotation": 45}]})
    ).json()
    t = next(t for t in floor["tables"] if t["id"] == a["id"])
    assert (t["x"], t["y"], t["rotation"]) == (300, 200, 45)
    assert (
        await client.put("/api/v1/floor/layout", json={"tables": [{"id": a["id"], "x": 5000, "y": 0, "w": 96, "h": 96}]})
    ).status_code == 422
    floor = (await client.delete(f"/api/v1/tables/{b['id']}")).json()
    assert [t["id"] for t in floor["tables"]] == [a["id"]]
    # The freed label can be reused.
    assert (await client.patch(f"/api/v1/tables/{a['id']}", json={"label": "T02"})).status_code == 200


async def test_qr_token_resolves_and_rotates(client):
    me = await signup(client)
    sid = await section(client, "Terrace")
    t = (await client.post("/api/v1/tables/bulk", json={"section_id": sid, "count": 1})).json()["tables"][0]
    path = (await client.get(f"/api/v1/tables/{t['id']}/qr")).json()["path"]
    token = path.removeprefix("/t/")
    # Resolved without any tenant context, exactly as a guest's first request will be.
    row = app_sql("select tenant_id::text, label, section_name from app.table_for_qr(%s)", None, token)[0]
    assert row == (me["active"]["id"], "T01", "Terrace")
    new = (await client.post(f"/api/v1/tables/{t['id']}/qr/rotate")).json()["path"]
    assert new != path
    assert app_sql("select 1 from app.table_for_qr(%s)", None, token) == []


async def test_deleting_section_removes_its_tables(client):
    await signup(client)
    sid = await section(client)
    await client.post("/api/v1/tables/bulk", json={"section_id": sid, "count": 3})
    floor = (await client.delete(f"/api/v1/sections/{sid}")).json()
    assert floor == {"sections": [], "tables": []}


async def test_menu_build_and_publish(client):
    await signup(client)
    assert (await client.post("/api/v1/menu/publish")).status_code == 409  # nothing to publish yet
    st = (await client.post("/api/v1/stations", json={"name": "Tandoor"})).json()[0]
    menu = (await client.post("/api/v1/menu/categories", json={"name": "Starters"})).json()
    cid = menu["categories"][0]["id"]
    item = {
        "category_id": cid, "name": "Paneer tikka", "description": "Char-grilled cottage cheese", "price_paise": 32000, "diet": "veg",
        "allergens": ["dairy"], "station_id": st["id"], "prep_minutes": 12,
        "modifier_groups": [{"name": "Spice level", "min_select": 1, "max_select": 1, "options": [{"name": "Mild"}, {"name": "Hot", "price_delta_paise": 0}]},
                            {"name": "Add-ons", "min_select": 0, "max_select": 2, "options": [{"name": "Extra paneer", "price_delta_paise": 9000}, {"name": "Mint chutney", "price_delta_paise": 2000}]}],
    }  # fmt: skip
    menu = (await client.post("/api/v1/menu/items", json=item)).json()
    got = menu["categories"][0]["items"][0]
    assert got["price_paise"] == 32000 and [g["name"] for g in got["modifier_groups"]] == ["Spice level", "Add-ons"]
    assert got["modifier_groups"][1]["options"][0] == {
        "id": got["modifier_groups"][1]["options"][0]["id"],
        "name": "Extra paneer",
        "price_delta_paise": 9000,
    }
    assert menu["published"] is None and menu["has_unpublished_changes"] is True

    menu = (await client.post("/api/v1/menu/publish")).json()
    assert menu["published"]["version"] == 1 and menu["published"]["item_count"] == 1 and menu["has_unpublished_changes"] is False

    # Editing the draft doesn't touch what's published until the next publish.
    menu = (await client.put(f"/api/v1/menu/items/{got['id']}", json=item | {"price_paise": 34000, "modifier_groups": []})).json()
    assert menu["has_unpublished_changes"] is True and menu["published"]["version"] == 1
    snap = app_sql("select snapshot from menu_versions", menu and (await client.get("/api/v1/tenant")).json()["id"])[0][0]
    assert snap[0]["items"][0]["price_paise"] == 32000
    assert (await client.post("/api/v1/menu/publish")).json()["published"]["version"] == 2
    assert (await client.get("/api/v1/stations")).json()[0]["items"] == 1


async def test_menu_validation(client):
    await signup(client)
    cid = (await client.post("/api/v1/menu/categories", json={"name": "Mains"})).json()["categories"][0]["id"]
    base = {"category_id": cid, "name": "Dal", "price_paise": 18000}
    assert (await client.post("/api/v1/menu/items", json=base | {"price_paise": -1})).status_code == 422
    assert (await client.post("/api/v1/menu/items", json=base | {"price_paise": 180.5})).status_code == 422  # paise are whole numbers
    assert (await client.post("/api/v1/menu/items", json=base | {"allergens": ["kryptonite"]})).status_code == 422
    r = await client.post(
        "/api/v1/menu/items",
        json=base
        | {"modifier_groups": [{"name": "Size", "min_select": 1, "max_select": 3, "options": [{"name": "Half"}, {"name": "Full"}]}]},
    )
    assert r.status_code == 422 and "modifier_groups.0.max_select" in r.json()["error"]["fields"]
    assert (await client.get("/api/v1/menu")).json()["categories"][0]["items"] == []  # the failed create left nothing behind


async def test_menu_import_and_availability(client, new_client):
    await signup(client)
    rows = [
        {"category": "Breads", "name": "Butter naan", "price_paise": 6000},
        {"category": "Breads", "name": "Garlic naan", "price_paise": 7500},
        {"category": "Mains", "name": "Chicken chettinad", "price_paise": 38000, "diet": "nonveg"},
    ]
    r = (await client.post("/api/v1/menu/import", json={"rows": rows})).json()
    assert r["imported"] == {"added": 3, "skipped": 0} and [c["name"] for c in r["categories"]] == ["Breads", "Mains"]
    again = (await client.post("/api/v1/menu/import", json={"rows": rows})).json()
    assert again["imported"] == {"added": 0, "skipped": 3}
    naan = r["categories"][0]["items"][0]["id"]
    chef, _ = await join(client, new_client, "chef")
    assert (await chef.patch(f"/api/v1/menu/items/{naan}/availability", json={"available": False})).status_code == 200
    assert (await chef.delete(f"/api/v1/menu/items/{naan}")).status_code == 403
    waiter, _ = await join(client, new_client, "waiter")
    assert (await waiter.patch(f"/api/v1/menu/items/{naan}/availability", json={"available": True})).status_code == 403
    assert (await waiter.get("/api/v1/menu")).status_code == 200  # everyone on the team can read the menu


async def test_shifts_and_assignments(client, new_client):
    owner = await signup(client)
    sid = await section(client)
    _, waiter = await join(client, new_client, "waiter")
    _, captain = await join(client, new_client, "captain")
    _, chef = await join(client, new_client, "chef")
    sh = (
        await client.post("/api/v1/shifts", json={"name": "Dinner", "start_time": "18:00", "end_time": "01:00", "days": [4, 5, 6, 5]})
    ).json()
    shift = sh["shifts"][0]
    assert shift["days"] == [4, 5, 6] and shift["end_time"] == "01:00"
    assert (
        await client.post("/api/v1/shifts", json={"name": "Bad", "start_time": "25:00", "end_time": "01:00", "days": [1]})
    ).status_code == 422
    assert (
        await client.post("/api/v1/shifts", json={"name": "Same", "start_time": "10:00", "end_time": "10:00", "days": [1]})
    ).status_code == 422
    url = f"/api/v1/shifts/{shift['id']}/assignments"
    r = await client.put(
        url,
        json={
            "assignments": [
                {"section_id": sid, "duty": "primary", "user_id": waiter},
                {"section_id": sid, "duty": "captain", "user_id": captain},
            ]
        },
    )
    assert r.status_code == 200 and len(r.json()["assignments"]) == 2
    # A chef can't be a table's waiter, and a waiter can't be the escalation captain.
    assert (await client.put(url, json={"assignments": [{"section_id": sid, "duty": "backup", "user_id": chef}]})).status_code == 422
    assert (await client.put(url, json={"assignments": [{"section_id": sid, "duty": "captain", "user_id": waiter}]})).status_code == 422
    # Replacing the primary keeps exactly one primary; clearing removes it.
    r = await client.put(url, json={"assignments": [{"section_id": sid, "duty": "primary", "user_id": captain}]})
    assert [a["user_id"] for a in r.json()["assignments"] if a["duty"] == "primary"] == [captain]
    r = await client.put(url, json={"assignments": [{"section_id": sid, "duty": "primary", "user_id": None}]})
    assert [a["duty"] for a in r.json()["assignments"]] == ["captain"]
    assert (
        await client.put(url, json={"assignments": [{"section_id": sid, "duty": "captain", "user_id": owner["user"]["id"]}]})
    ).status_code == 200
    assert (await client.delete(f"/api/v1/shifts/{shift['id']}")).json() == {"shifts": [], "assignments": []}


async def test_onboarding_steps_need_real_setup(client):
    await signup(client)
    for step in ("floors", "menu", "kitchen"):
        r = await client.patch(f"/api/v1/onboarding/{step}", json={"status": "done"})
        assert r.status_code == 409 and r.json()["error"]["code"] == "not_ready"
    sid = await section(client)
    await client.post("/api/v1/tables/bulk", json={"section_id": sid, "count": 1})
    assert (await client.patch("/api/v1/onboarding/floors", json={"status": "done"})).status_code == 200


async def test_setup_is_isolated_between_restaurants(client, new_client):
    a = (await signup(client))["active"]["id"]
    a_sec = await section(client)
    a_table = (await client.post("/api/v1/tables/bulk", json={"section_id": a_sec, "count": 1})).json()["tables"][0]["id"]
    a_cat = (await client.post("/api/v1/menu/categories", json={"name": "Mains"})).json()["categories"][0]["id"]
    a_shift = (await client.post("/api/v1/shifts", json={"name": "Lunch", "start_time": "11:00", "end_time": "16:00", "days": [0]})).json()[
        "shifts"
    ][0]["id"]
    other = new_client()
    b = (await signup(other))["active"]["id"]
    b_sec = await section(other)
    assert (await other.get("/api/v1/floor")).json()["tables"] == []
    assert (await other.get("/api/v1/menu")).json()["categories"] == []
    assert (await other.post("/api/v1/tables/bulk", json={"section_id": a_sec, "count": 1})).status_code == 404
    assert (await other.patch(f"/api/v1/tables/{a_table}", json={"label": "Mine"})).status_code == 404
    assert (await other.get(f"/api/v1/tables/{a_table}/qr")).status_code == 404
    assert (await other.post("/api/v1/menu/items", json={"category_id": a_cat, "name": "Sneaky", "price_paise": 100})).status_code == 422
    assert (await other.put(f"/api/v1/shifts/{a_shift}/assignments", json={"assignments": []})).status_code == 404
    # B's own table can't be moved into A's section.
    b_table = (await other.post("/api/v1/tables/bulk", json={"section_id": b_sec, "count": 1})).json()["tables"][0]["id"]
    assert (await other.patch(f"/api/v1/tables/{b_table}", json={"section_id": a_sec})).status_code == 404
    # And in the database itself: B's context sees none of A's rows in any phase 2 table.
    for t in ("sections", "dining_tables", "menu_categories", "shifts"):
        assert app_sql(f"select count(*) from {t} where tenant_id = %s", b, a)[0][0] == 0
    with pytest.raises((psycopg.errors.InsufficientPrivilege, psycopg.errors.ForeignKeyViolation)):
        app_sql("insert into menu_items (tenant_id, category_id, name, price_paise) values (%s, %s, 'x', 1)", b, b, a_cat)
