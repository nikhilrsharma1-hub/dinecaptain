"""Password reset without email: managers hand staff a one-time link, platform admins hand owners one, and a live
server without SMTP neither pretends to email nor keeps reset links where they could leak."""

import re

from app import mail
from app.config import get_settings

from .conftest import PASSWORD, admin_sql, signup, uniq
from .test_setup import join


def token_of(link: str) -> str:
    return re.search(r"reset-password#token=([\w-]+)", link).group(1)


async def test_manager_hands_a_waiter_a_reset_link(client, new_client):
    await signup(client)
    manager, _ = await join(client, new_client, "manager")
    waiter, waiter_id = await join(client, new_client, "waiter")
    staff = (await client.get("/api/v1/staff")).json()["members"]
    waiter_email = next(m["email"] for m in staff if m["user_id"] == waiter_id)

    first = (await manager.post(f"/api/v1/staff/{waiter_id}/reset-link")).json()
    r = await manager.post(f"/api/v1/staff/{waiter_id}/reset-link")
    assert r.status_code == 200
    link = r.json()
    assert link["expires_in_hours"] == 24 and link["link"].startswith("http://app.test/reset-password#token=")
    anon = new_client()
    new_pw = "Kulfi-On-A-Stick-31"
    # A newer link replaces the older one.
    assert (await anon.post("/api/v1/auth/reset", json={"token": token_of(first["link"]), "password": new_pw})).status_code == 400
    assert (await anon.post("/api/v1/auth/reset", json={"token": token_of(link["link"]), "password": new_pw})).status_code == 204
    # The waiter's old sessions end; the new password works, the old one doesn't.
    assert (await waiter.get("/api/v1/auth/me")).status_code == 401
    assert (await anon.post("/api/v1/auth/login", json={"email": waiter_email, "password": PASSWORD})).status_code == 401
    assert (await anon.post("/api/v1/auth/login", json={"email": waiter_email, "password": new_pw})).status_code == 200
    assert admin_sql("select count(*) from audit_log where action = 'member.reset_link' and target = %s", str(waiter_id))[0][0] == 2


async def test_who_may_reset_whom(client, new_client):
    owner = await signup(client)
    manager, manager_id = await join(client, new_client, "manager")
    _, manager2_id = await join(client, new_client, "manager")
    waiter, waiter_id = await join(client, new_client, "waiter")
    _, chef_id = await join(client, new_client, "chef")

    assert (await waiter.post(f"/api/v1/staff/{chef_id}/reset-link")).status_code == 403  # staff can't
    assert (await manager.post(f"/api/v1/staff/{manager2_id}/reset-link")).status_code == 403  # only the owner resets managers
    assert (await manager.post(f"/api/v1/staff/{owner['user']['id']}/reset-link")).status_code == 403  # nobody resets the owner here
    assert (await manager.post(f"/api/v1/staff/{manager_id}/reset-link")).json()["error"]["code"] == "self_change"
    assert (await client.post(f"/api/v1/staff/{manager2_id}/reset-link")).status_code == 200  # the owner can

    await client.patch(f"/api/v1/staff/{chef_id}", json={"status": "disabled"})
    assert (await manager.post(f"/api/v1/staff/{chef_id}/reset-link")).json()["error"]["code"] == "not_active"

    # Another restaurant's manager can't reach this restaurant's people.
    other = new_client()
    await signup(other)
    assert (await other.post(f"/api/v1/staff/{waiter_id}/reset-link")).status_code == 404


async def test_an_account_shared_with_another_restaurant_is_refused(client, new_client):
    await signup(client)
    waiter, waiter_id = await join(client, new_client, "waiter")
    email = next(m["email"] for m in (await client.get("/api/v1/staff")).json()["members"] if m["user_id"] == waiter_id)

    other = new_client()
    await signup(other)
    await other.post("/api/v1/staff/invites", json={"email": email, "role": "waiter"})
    body = (await other.get("/api/v1/dev/outbox", params={"to": email})).json()[0]["body_text"]
    token = re.search(r"token=([\w-]+)", body).group(1)
    assert (await new_client().post("/api/v1/invites/accept", json={"token": token, "password": PASSWORD})).status_code == 200

    # Either restaurant resetting it would let one restaurant take over an account the other relies on.
    r = await client.post(f"/api/v1/staff/{waiter_id}/reset-link")
    assert r.status_code == 409 and r.json()["error"]["code"] == "shared_account"


async def test_platform_admin_hands_an_owner_a_reset_link(client, new_client, monkeypatch):
    admin = await signup(client)
    owner_client = new_client()
    owner = await signup(owner_client)
    tenant = (await owner_client.get("/api/v1/tenant")).json()["id"]

    assert (await client.post(f"/api/v1/admin/tenants/{tenant}/owner-reset-link", json={"reason": "called them"})).status_code == 404
    monkeypatch.setattr(get_settings(), "platform_admins", admin["user"]["email"])
    assert (await client.post(f"/api/v1/admin/tenants/{tenant}/owner-reset-link", json={"reason": ""})).status_code == 422
    r = await client.post(f"/api/v1/admin/tenants/{tenant}/owner-reset-link", json={"reason": "Called the signup number"})
    assert r.status_code == 200 and r.json()["email"] == owner["_email"]
    new_pw = "Filter-Coffee-Dawn-8"
    assert (
        await new_client().post("/api/v1/auth/reset", json={"token": token_of(r.json()["link"]), "password": new_pw})
    ).status_code == 204
    assert (await owner_client.get("/api/v1/auth/me")).status_code == 401
    assert (await new_client().post("/api/v1/auth/login", json={"email": owner["_email"], "password": new_pw})).status_code == 200
    logged = admin_sql("select meta->>'reason' from audit_log where tenant_id = %s and action = 'platform.owner_reset_link'", tenant)
    assert logged == [("Called the signup number",)]


async def test_live_server_without_email(client, new_client, monkeypatch):
    me = await signup(client)
    monkeypatch.setattr(get_settings(), "env", "production")
    monkeypatch.setattr(get_settings(), "smtp_host", None)
    before = admin_sql("select count(*) from auth.password_resets where user_id = %s", me["user"]["id"])[0][0]
    r = (await new_client().post("/api/v1/auth/forgot", json={"email": me["_email"]})).json()
    assert r["email"] is False and r["support"] is None  # no promise of an email that never comes
    assert admin_sql("select count(*) from auth.password_resets where user_id = %s", me["user"]["id"])[0][0] == before

    monkeypatch.setattr(get_settings(), "support_contact", "WhatsApp +91 90000 00000")
    other = f"{uniq()}@example.com"
    assert (await new_client().post("/api/v1/auth/forgot", json={"email": other})).json()["support"] == "WhatsApp +91 90000 00000"

    inv = (await client.post("/api/v1/staff/invites", json={"email": other, "role": "waiter"})).json()
    assert inv["emailed"] is False and "join#token=" in inv["link"]  # the manager shares the link themselves
    assert admin_sql("select count(*) from app.email_outbox where to_email = %s", other)[0][0] == 0


async def test_reset_emails_keep_no_link_once_delivered(client, new_client):
    me = await signup(client)
    await new_client().post("/api/v1/auth/forgot", json={"email": me["_email"]})
    await mail.deliver_pending(limit=500)
    rows = admin_sql("select body_text from app.email_outbox where to_email = %s and kind = 'password_reset'", me["_email"])
    assert rows and all(b == "(reset link removed)" for (b,) in rows)
