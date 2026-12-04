"""Platform: signed-in devices, features by restaurant type, the restaurant's own app manifest, export and closing."""

from .test_live import restaurant
from .test_setup import join


async def test_devices(client, new_client):
    await restaurant(client)
    other = new_client()
    me = (await client.get("/api/v1/auth/me")).json()["user"]["email"]
    assert me
    s = (await client.get("/api/v1/auth/sessions")).json()["sessions"]
    assert len(s) == 1 and s[0]["current"] is True
    assert (await client.delete(f"/api/v1/auth/sessions/{s[0]['id']}")).status_code == 409
    assert (await other.get("/api/v1/auth/sessions")).status_code == 401


async def test_features_manifest_export_close(client, new_client):
    await restaurant(client)
    t = (await client.get("/api/v1/tenant")).json()
    assert t["features"]["tables"] is True and set(t["features"]) >= {"reception", "takeaway", "cameras"}
    waiter, _ = await join(client, new_client, "waiter")
    assert (await waiter.put("/api/v1/tenant/features", json={"features": {"reception": False}})).status_code == 403
    t = (await client.put("/api/v1/tenant/features", json={"features": {"reception": False, "cameras": False}})).json()
    assert t["features"]["reception"] is False and t["features"]["tables"] is True
    assert (await client.put("/api/v1/tenant/features", json={"features": {"spaceships": True}})).status_code == 422

    host = next(d["hostname"] for d in t["domains"] if d["kind"] == "default")
    m = (await new_client().get("/api/v1/public/manifest.webmanifest", headers={"host": host})).json()
    assert m["name"] == t["name"] and m["theme_color"] == t["branding"]["primary_color"]
    assert (await new_client().get("/api/v1/public/manifest.webmanifest", headers={"host": "unknown.example"})).json()[
        "name"
    ] == "DineCaptain"

    ex = await client.get("/api/v1/tenant/export")
    assert ex.status_code == 200 and "attachment" in ex.headers["content-disposition"]
    data = ex.json()
    assert data["tenant"]["name"] == t["name"] and len(data["dining_tables"]) == 2 and "qr_token" not in data["dining_tables"][0]
    assert (await waiter.get("/api/v1/tenant/export")).status_code == 403

    assert (await client.post("/api/v1/tenant/close", json={"confirm_name": "wrong"})).status_code == 422
    assert (await client.post("/api/v1/tenant/close", json={"confirm_name": t["name"], "reason": "Testing"})).json()["closed"] is True
    assert (await waiter.get("/api/v1/ops/board")).status_code in (401, 403, 409)


async def test_go_live_readiness(client):
    await restaurant(client)
    r = (await client.get("/api/v1/onboarding/readiness")).json()
    by = {c["key"]: c for c in r["checks"]}
    assert by["menu"]["ok"] and by["tables"]["ok"] and by["kitchen"]["ok"] and r["ready"] is True
    assert by["test_order"]["ok"] is False and by["test_order"]["required"] is False
    ob = (await client.patch("/api/v1/onboarding/golive", json={"status": "done"})).json()
    assert next(s for s in ob["steps"] if s["step"] == "golive")["status"] == "done"
