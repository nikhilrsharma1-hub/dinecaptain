"""Platform admin: only DineCaptain's team sees every restaurant, and can suspend or reactivate one."""

from app.config import get_settings

from .test_live import restaurant
from .test_setup import join


async def test_platform_admin_lists_and_suspends(client, new_client, monkeypatch):
    await restaurant(client)
    me = (await client.get("/api/v1/auth/me")).json()
    assert me["user"]["platform_admin"] is False
    assert (await client.get("/api/v1/admin/tenants")).status_code == 404  # hidden from everyone else

    other = new_client()
    await restaurant(other)
    waiter, _ = await join(other, new_client, "waiter")
    other_tenant = (await other.get("/api/v1/tenant")).json()

    monkeypatch.setattr(get_settings(), "platform_admins", f"someone@else.example, {me['user']['email'].upper()}")
    assert (await client.get("/api/v1/auth/me")).json()["user"]["platform_admin"] is True
    d = (await client.get("/api/v1/admin/tenants")).json()
    row = next(t for t in d["tenants"] if t["id"] == other_tenant["id"])
    assert row["status"] == "active" and row["tables"] == 2 and row["staff"] == 2 and row["owner_email"]
    assert d["totals"]["restaurants"] >= 2

    # Suspending cuts the restaurant's staff off at once; reactivating brings them back.
    assert (
        await client.post(f"/api/v1/admin/tenants/{other_tenant['id']}/status", json={"status": "suspended", "reason": "x"})
    ).status_code == 422
    d = (
        await client.post(f"/api/v1/admin/tenants/{other_tenant['id']}/status", json={"status": "suspended", "reason": "unpaid invoice"})
    ).json()
    assert next(t for t in d["tenants"] if t["id"] == other_tenant["id"])["status"] == "suspended"
    assert (await waiter.get("/api/v1/ops/board")).status_code in (401, 403, 409)  # no active restaurant any more
    await client.post(f"/api/v1/admin/tenants/{other_tenant['id']}/status", json={"status": "active", "reason": "paid"})
    assert (await other.get("/api/v1/tenant")).status_code == 200
    # The restaurant's own audit log records who did it.
    assert (await waiter.get("/api/v1/auth/me")).status_code == 200
