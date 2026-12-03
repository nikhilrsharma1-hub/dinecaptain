"""Restaurant A must never see or change restaurant B's data: through the API, and in the database itself."""

import re

import psycopg
import pytest

from .conftest import PASSWORD, app_sql, signup, uniq


async def test_api_only_returns_own_tenant(client, new_client):
    a = await signup(client, restaurant_name="Alpha Kitchen")
    b_client = new_client()
    b = await signup(b_client, restaurant_name="Bravo Bistro")
    assert (await client.get("/api/v1/tenant")).json()["name"] == "Alpha Kitchen"
    assert (await b_client.get("/api/v1/tenant")).json()["name"] == "Bravo Bistro"
    # A cannot switch into B's workspace, even knowing its id.
    r = await client.post("/api/v1/auth/switch", json={"tenant_id": b["active"]["id"]})
    assert r.status_code == 404
    # A cannot edit B's outlet by id: RLS hides it, so it's "not found".
    b_outlet = (await b_client.get("/api/v1/outlets")).json()[0]["id"]
    r = await client.patch(f"/api/v1/outlets/{b_outlet}", json={"name": "Taken over"})
    assert r.status_code == 404
    assert (await b_client.get("/api/v1/outlets")).json()[0]["name"] == "Bravo Bistro"
    assert a["active"]["id"] != b["active"]["id"]


async def test_staff_and_invites_scoped(client, new_client):
    await signup(client)
    b_client = new_client()
    await signup(b_client)
    await b_client.post("/api/v1/staff/invites", json={"email": f"{uniq()}@example.com", "role": "waiter"})
    a_staff = (await client.get("/api/v1/staff")).json()
    assert len(a_staff["members"]) == 1 and a_staff["invites"] == []
    b_invite = (await b_client.get("/api/v1/staff")).json()["invites"][0]["id"]
    assert (await client.delete(f"/api/v1/staff/invites/{b_invite}")).status_code == 404


async def test_rls_in_database(client, new_client):
    a = (await signup(client))["active"]["id"]
    b = (await signup(new_client()))["active"]["id"]
    # No tenant context: the app role sees nothing at all.
    assert app_sql("select count(*) from tenants")[0][0] == 0
    assert app_sql("select count(*) from outlets")[0][0] == 0
    # Tenant A context sees exactly A, even when asking for B explicitly.
    assert app_sql("select id::text from tenants", a) == [(a,)]
    assert app_sql("select count(*) from outlets where tenant_id = %s", a, b)[0][0] == 0
    assert app_sql("update branding set primary_color = '#000000' where tenant_id = %s returning 1", a, b) == []


async def test_rls_blocks_cross_tenant_writes(client, new_client):
    a = (await signup(client))["active"]["id"]
    b = (await signup(new_client()))["active"]["id"]
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        app_sql("insert into outlets (tenant_id, name) values (%s, 'Sneaky')", a, b)


async def test_outlet_membership_cannot_point_at_other_tenant(client, new_client):
    a_me = await signup(client)
    a = a_me["active"]["id"]
    b_client = new_client()
    await signup(b_client)
    b_outlet = (await b_client.get("/api/v1/outlets")).json()[0]["id"]
    # Even inside A's context, A can't attach someone to B's outlet (composite tenant FK + RLS).
    with pytest.raises((psycopg.errors.ForeignKeyViolation, psycopg.errors.InsufficientPrivilege)):
        app_sql("insert into outlet_memberships (tenant_id, outlet_id, user_id) values (%s, %s, %s)", a, a, b_outlet, a_me["user"]["id"])


async def test_app_role_cannot_bypass_rls():
    row = app_sql("select rolbypassrls, rolsuper from pg_roles where rolname = current_user")[0]
    assert row == (False, False)
    # And it doesn't own the tables (owners skip RLS unless FORCE is set; we set FORCE too).
    owners = app_sql("select distinct tableowner from pg_tables where schemaname = 'public'")
    assert ("dc_app",) not in owners


async def test_disabled_member_loses_access(client, new_client):
    owner = await signup(client)
    email = f"{uniq()}@example.com"
    await client.post("/api/v1/staff/invites", json={"email": email, "role": "waiter"})
    body = (await client.get("/api/v1/dev/outbox", params={"to": email})).json()[0]["body_text"]
    token = re.search(r"join#token=([\w-]+)", body).group(1)
    waiter = new_client()
    me = (await waiter.post("/api/v1/invites/accept", json={"token": token, "full_name": "Ravi Kumar", "password": PASSWORD})).json()
    assert me["active"]["role"] == "waiter"
    await client.patch(f"/api/v1/staff/{me['user']['id']}", json={"status": "disabled"})
    r = await waiter.get("/api/v1/tenant")
    assert r.status_code == 409  # signed in, but no longer has a restaurant
    assert (await waiter.post("/api/v1/auth/switch", json={"tenant_id": owner["active"]["id"]})).status_code == 404
