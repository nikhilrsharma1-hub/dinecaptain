from .conftest import signup


async def test_branding_and_onboarding(client):
    await signup(client)
    r = await client.patch("/api/v1/tenant/branding", json={"primary_color": "#B4462B", "display_font": "Young Serif"})
    assert r.status_code == 200 and r.json()["branding"]["primary_color"] == "#b4462b"
    bad = await client.patch("/api/v1/tenant/branding", json={"primary_color": "red"})
    assert bad.status_code == 422 and "primary_color" in bad.json()["error"]["fields"]
    ob = (await client.patch("/api/v1/onboarding/brand", json={"status": "done"})).json()
    assert next(s for s in ob["steps"] if s["step"] == "brand")["status"] == "done" and ob["done"] == 1
    r = await client.patch("/api/v1/onboarding/golive", json={"status": "done"})  # go live: needs a menu, tables and a kitchen first
    assert r.status_code == 409 and r.json()["error"]["code"] == "not_ready"
    assert (await client.patch("/api/v1/onboarding/nonsense", json={"status": "done"})).status_code in (404, 409, 422)
    r = await client.patch("/api/v1/onboarding/applications", json={"status": "done"})  # QR codes: needs tables first
    assert r.status_code == 409 and r.json()["error"]["code"] == "not_ready"
    assert (await client.patch("/api/v1/onboarding/cameras", json={"status": "skipped"})).status_code == 200
    assert (await client.patch("/api/v1/onboarding/nope", json={"status": "done"})).status_code == 404


async def test_onboarding_data_merges(client):
    await signup(client)
    await client.patch("/api/v1/onboarding/profile", json={"data": {"seats": 40}})
    ob = (await client.patch("/api/v1/onboarding/profile", json={"status": "done", "data": {"cuisine": "Kerala"}})).json()
    s = next(s for s in ob["steps"] if s["step"] == "profile")
    assert s["data"] == {"seats": 40, "cuisine": "Kerala"} and s["status"] == "done"


async def test_public_tenant_lookup(client, new_client):
    me = await signup(client, restaurant_name="Host Lookup House")
    r = await new_client().get("/api/v1/public/tenant", params={"host": me["active"]["host"] + ":5173"})
    assert r.status_code == 200 and r.json()["name"] == "Host Lookup House"
    assert (await new_client().get("/api/v1/public/tenant", params={"host": "nobody.example.com"})).status_code == 404


async def test_extra_fields_rejected(client):
    await signup(client)
    r = await client.patch("/api/v1/tenant", json={"name": "Okay Name", "status": "suspended"})
    assert r.status_code == 422


async def test_tenant_patch_and_outlet(client):
    await signup(client)
    assert (await client.patch("/api/v1/tenant", json={"name": "Renamed Rasoi"})).json()["name"] == "Renamed Rasoi"
    oid = (await client.get("/api/v1/outlets")).json()[0]["id"]
    r = await client.patch(f"/api/v1/outlets/{oid}", json={"name": "Indiranagar", "address": "12th Main, Bengaluru"})
    assert r.json()["name"] == "Indiranagar"
