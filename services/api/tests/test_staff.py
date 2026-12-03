import re

from .conftest import PASSWORD, signup, uniq


async def invite_token(client, email: str, role: str = "waiter") -> str:
    r = await client.post("/api/v1/staff/invites", json={"email": email, "role": role})
    assert r.status_code == 201, r.text
    body = (await client.get("/api/v1/dev/outbox", params={"to": email})).json()[0]["body_text"]
    return re.search(r"join#token=([\w-]+)", body).group(1)


async def test_invite_accept_new_user(client, new_client):
    await signup(client, restaurant_name="Coastal Curry")
    email = f"{uniq()}@example.com"
    token = await invite_token(client, email, "chef")
    guest = new_client()
    info = (await guest.get("/api/v1/invites/lookup", params={"token": token})).json()
    assert info["tenant_name"] == "Coastal Curry" and info["role"] == "chef" and info["has_account"] is False
    me = (await guest.post("/api/v1/invites/accept", json={"token": token, "full_name": "Meera Iyer", "password": PASSWORD})).json()
    assert me["active"]["role"] == "chef" and me["user"]["full_name"] == "Meera Iyer"
    # Single use.
    assert (await new_client().get("/api/v1/invites/lookup", params={"token": token})).status_code == 404
    staff = (await client.get("/api/v1/staff")).json()
    assert [m["role"] for m in staff["members"]] == ["owner", "chef"] and staff["invites"] == []
    # Chefs can't manage staff.
    assert (await guest.get("/api/v1/staff")).status_code == 403
    assert (await guest.post("/api/v1/staff/invites", json={"email": f"{uniq()}@example.com", "role": "waiter"})).status_code == 403


async def test_existing_user_joins_second_restaurant(client, new_client):
    first = await signup(client, restaurant_name="First Place")
    other = new_client()
    await signup(other, restaurant_name="Second Place")
    token = await invite_token(other, first["_email"], "manager")
    c = new_client()
    info = (await c.get("/api/v1/invites/lookup", params={"token": token})).json()
    assert info["has_account"] is True
    bad = await c.post("/api/v1/invites/accept", json={"token": token, "password": "Not-The-Password-1"})
    assert bad.status_code == 422
    me = (await c.post("/api/v1/invites/accept", json={"token": token, "password": PASSWORD})).json()
    assert me["active"]["name"] == "Second Place" and len(me["workspaces"]) == 2
    # Logging in with two workspaces asks the user to choose.
    login = (await new_client().post("/api/v1/auth/login", json={"email": first["_email"], "password": PASSWORD})).json()
    assert login["active"] is None and len(login["workspaces"]) == 2


async def test_manager_limits(client, new_client):
    await signup(client)
    mgr_email = f"{uniq()}@example.com"
    mgr = new_client()
    await mgr.post(
        "/api/v1/invites/accept",
        json={"token": await invite_token(client, mgr_email, "manager"), "full_name": "Manager Mo", "password": PASSWORD},
    )
    r = await mgr.post("/api/v1/staff/invites", json={"email": f"{uniq()}@example.com", "role": "manager"})
    assert r.status_code == 403
    assert (await mgr.post("/api/v1/staff/invites", json={"email": f"{uniq()}@example.com", "role": "captain"})).status_code == 201
    owner_id = (await client.get("/api/v1/auth/me")).json()["user"]["id"]
    assert (await mgr.patch(f"/api/v1/staff/{owner_id}", json={"status": "disabled"})).status_code == 403


async def test_reinvite_replaces_and_revoke(client):
    await signup(client)
    email = f"{uniq()}@example.com"
    old = await invite_token(client, email)
    await invite_token(client, email, "cashier")
    staff = (await client.get("/api/v1/staff")).json()
    assert len(staff["invites"]) == 1 and staff["invites"][0]["role"] == "cashier"
    assert (await client.get("/api/v1/invites/lookup", params={"token": old})).status_code == 404
    assert (await client.delete(f"/api/v1/staff/invites/{staff['invites'][0]['id']}")).status_code == 204
    assert (await client.get("/api/v1/staff")).json()["invites"] == []


async def test_cannot_invite_existing_member(client):
    me = await signup(client)
    r = await client.post("/api/v1/staff/invites", json={"email": me["_email"], "role": "waiter"})
    assert r.status_code == 409


async def test_cannot_change_self(client):
    me = await signup(client)
    assert (await client.patch(f"/api/v1/staff/{me['user']['id']}", json={"role": "waiter"})).status_code == 409
