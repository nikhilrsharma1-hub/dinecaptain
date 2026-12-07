"""Platform admin for DineCaptain's own team: every restaurant at a glance, and suspend or reactivate one."""

import uuid
from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import Field
from sqlalchemy import text

from .. import health
from ..audit import audit
from ..config import get_settings
from ..db import tx
from ..deps import Principal, current_principal
from ..errors import ApiError, not_found
from ..schemas import In
from .auth import issue_reset_link

router = APIRouter(prefix="/api/v1/admin", tags=["admin"])


class ReasonIn(In):
    reason: str = Field(min_length=3, max_length=200)


class StatusIn(In):
    status: Literal["active", "suspended"]
    reason: str = Field(min_length=3, max_length=200)


def require_admin(p: Principal = Depends(current_principal)) -> Principal:
    if not get_settings().is_platform_admin(p.email):
        raise ApiError(404, "not_found", "Not found.")  # don't reveal that the admin area exists
    return p


async def _list(conn) -> dict:
    rows = (await conn.execute(text("select * from app.platform_tenants()"))).mappings().all()
    tenants = [dict(r) for r in rows]
    return {
        "tenants": tenants,
        "totals": {
            "restaurants": len(tenants),
            "active": sum(t["status"] == "active" for t in tenants),
            "ordering_7d": sum(t["orders_7d"] > 0 for t in tenants),
            "orders_7d": sum(t["orders_7d"] for t in tenants),
            "paid_7d_paise": sum(t["paid_7d_paise"] for t in tenants),
        },
    }


@router.get("/tenants")
async def tenants(p: Principal = Depends(require_admin)):
    async with tx(None, p.user_id) as conn:
        return await _list(conn)


@router.post("/tenants/{tenant_id}/status")
async def set_status(tenant_id: uuid.UUID, body: StatusIn, p: Principal = Depends(require_admin)):
    async with tx(None, p.user_id) as conn:
        ok = (await conn.execute(text("select app.platform_set_status(:t, :s)"), {"t": tenant_id, "s": body.status})).scalar_one()
        if not ok:
            raise not_found("Restaurant not found.")
    async with tx(tenant_id, p.user_id) as conn:
        await audit(conn, tenant_id, p.user_id, f"platform.{body.status}", str(tenant_id), {"reason": body.reason, "by": p.email})
    async with tx(None, p.user_id) as conn:
        return await _list(conn)


@router.post("/tenants/{tenant_id}/owner-reset-link")
async def owner_reset_link(tenant_id: uuid.UUID, body: ReasonIn, p: Principal = Depends(require_admin)):
    """A one-time password link (24 hours) for a restaurant owner who is locked out, to send them yourself after
    checking who they are (call the number they signed up with). Recorded in that restaurant's audit log."""
    s = get_settings()
    async with tx(tenant_id, p.user_id) as conn:  # the link and its audit record land together
        o = (await conn.execute(text("select * from app.tenant_owner(:t)"), {"t": tenant_id})).first()
        if o is None:
            raise not_found("No owner found for this restaurant.")
        if o.user_id == p.user_id:
            raise ApiError(409, "self_change", "Change your own password from your account menu.")
        link = await issue_reset_link(conn, o.user_id, s.reset_link_hours * 60)
        await audit(conn, tenant_id, p.user_id, "platform.owner_reset_link", str(o.user_id), {"reason": body.reason, "by": p.email})
    return {"link": link, "expires_in_hours": s.reset_link_hours, "email": o.email}


@router.get("/health")
async def server_health(p: Principal = Depends(require_admin)):
    snap = await health.snapshot()
    return snap | {"problems": list(health.problems(snap).values())}
