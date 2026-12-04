"""Staff phones subscribe to Web Push here; the sending lives in app.push."""

from fastapi import APIRouter, Depends
from sqlalchemy import text

from .. import push
from ..audit import audit
from ..db import tx
from ..deps import Principal, current_principal
from ..errors import ApiError
from ..schemas import PushSubIn, PushUnsubIn

router = APIRouter(prefix="/api/v1/push", tags=["push"])


@router.get("/config")
async def config(p: Principal = Depends(current_principal)):
    p.require_tenant()
    return {"enabled": push.enabled(), "public_key": push.public_key()}


@router.post("/subscriptions", status_code=201)
async def subscribe(body: PushSubIn, p: Principal = Depends(current_principal)):
    tid = p.require_tenant()
    if not push.enabled():
        raise ApiError(409, "push_off", "Notifications aren't switched on for this installation yet.")
    if not push.allowed_endpoint(body.endpoint):
        raise ApiError(
            422, "validation_error", "This browser's notification service isn't supported.", {"endpoint": "Unsupported push service."}
        )
    async with tx(tid, p.user_id) as conn:
        await conn.execute(
            text(
                "insert into push_subscriptions (tenant_id, user_id, endpoint, p256dh, auth, user_agent) values (:t, :u, :e, :k, :a, :ua) "
                "on conflict (tenant_id, endpoint) do update set user_id = excluded.user_id, p256dh = excluded.p256dh, auth = excluded.auth, "
                "user_agent = excluded.user_agent, failures = 0"
            ),
            {"t": tid, "u": p.user_id, "e": body.endpoint, "k": body.keys.p256dh, "a": body.keys.auth, "ua": body.user_agent},
        )
        await audit(conn, tid, p.user_id, "push.subscribed", None, {"agent": body.user_agent[:60]})
    return {"ok": True}


@router.post("/unsubscribe")
async def unsubscribe(body: PushUnsubIn, p: Principal = Depends(current_principal)):
    tid = p.require_tenant()
    async with tx(tid, p.user_id) as conn:
        await conn.execute(
            text("delete from push_subscriptions where endpoint = :e and user_id = :u"), {"e": body.endpoint, "u": p.user_id}
        )
    return {"ok": True}


@router.post("/test")
async def test(p: Principal = Depends(current_principal)):
    """Send a test notification to every device of the signed-in person."""
    tid = p.require_tenant()
    async with tx(tid, p.user_id) as conn:
        n = (await conn.execute(text("select count(*) from push_subscriptions where user_id = :u"), {"u": p.user_id})).scalar_one()
        if n == 0:
            raise ApiError(409, "no_device", "Switch on notifications on this device first.")
        await push.queue(conn, tid, [p.user_id], "DineCaptain", "Notifications are working on this device.", "/app", "test")
    return {"ok": True, "devices": n}
