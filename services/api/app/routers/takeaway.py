"""Takeaway: order ahead from the restaurant's own link, collect at the counter. No delivery.

A takeaway order is a visit with no table, so the order, kitchen ticket, bill and payment code are the same as
for dine-in. The kitchen sees "Takeaway 4821 · Asha". When every dish is ready the order becomes ready to collect;
staff hand it over against the 4-digit pickup code once the bill is paid.
"""

import secrets
import uuid
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import text

from .. import billing, live, messaging
from ..audit import audit
from ..db import tx
from ..deps import Principal, client_ip, current_principal
from ..errors import ApiError
from ..events import emit
from ..ratelimit import hit
from ..schemas import CancelTakeawayIn, PickupIn, TakeawayOrderIn
from ..security import new_token, token_hash
from . import members

router = APIRouter(prefix="/api/v1", tags=["takeaway"])

DESK = (*live.FLOOR, "cashier")
QUEUE_VIEW = (*DESK, "chef")
STATES = ("placed", "accepted", "ready", "collected", "cancelled")


async def _base(conn) -> str:
    from .qrkit import site_url

    host = (await conn.execute(text("select hostname from tenant_domains where kind = 'default' and status = 'active'"))).scalar()
    return site_url(host) if host else ""


async def _outlet(conn) -> uuid.UUID:
    return (await conn.execute(text("select id from outlets where archived_at is null order by created_at limit 1"))).scalar_one()


@router.get("/public/takeaway")
async def takeaway_page(request: Request, host: str = Query(max_length=253)):
    hit("takeaway_page", client_ip(request), 120, 60)
    tid = await members.tenant_for(host)
    async with tx(tid) as conn:
        g = await members.growth_settings(conn)
        head = (await conn.execute(text("select b.primary_color from branding b"))).scalar_one()
        out = {
            "enabled": g["takeaway_enabled"],
            "restaurant": {"name": g["name"], "primary_color": head},
            "lead_minutes": g["takeaway_lead_minutes"],
        }
        if g["takeaway_enabled"]:
            out["menu"] = await live.guest_menu(conn, await _outlet(conn))
    return out


@router.post("/public/takeaway/orders", status_code=201)
async def place(body: TakeawayOrderIn, request: Request, host: str = Query(max_length=253)):
    hit("takeaway_order_ip", client_ip(request), 10, 600)
    hit("takeaway_order_phone", body.phone, 6, 3600)
    tid = await members.tenant_for(host)
    member = await members.member_from(request)
    token = new_token()
    async with tx(tid) as conn:
        g = await members.growth_settings(conn)
        if not g["takeaway_enabled"]:
            raise ApiError(409, "takeaway_off", "This restaurant isn't taking takeaway orders online right now.")
        earliest = datetime.now(UTC) + timedelta(minutes=g["takeaway_lead_minutes"])
        pickup = body.pickup_at.astimezone(UTC) if body.pickup_at else earliest
        if pickup < earliest - timedelta(minutes=1):
            raise ApiError(
                422, "validation_error", "Some fields need attention.",
                {"pickup_at": f"The earliest pickup is in {g['takeaway_lead_minutes']} minutes."},
            )  # fmt: skip
        if pickup > datetime.now(UTC) + timedelta(hours=12):
            raise ApiError(422, "validation_error", "Some fields need attention.", {"pickup_at": "Choose a time today."})
        prior = (await conn.execute(text("select session_id from orders where idempotency_key = :k"), {"k": body.idempotency_key})).first()
        if prior is not None:
            raise ApiError(409, "duplicate_request", "This order was already sent. Check your messages for the pickup link.")
        outlet = await _outlet(conn)
        code = f"{secrets.randbelow(10_000):04d}"
        sid = (
            await conn.execute(
                text(
                    "insert into dining_sessions (tenant_id, outlet_id, table_id, kind, pickup_code, pickup_at, pickup_state, contact_name, "
                    "contact_phone, status_token_hash) values (:t, :o, null, 'takeaway', :code, :at, 'placed', :n, :p, :h) returning id"
                ),
                {"t": tid, "o": outlet, "code": code, "at": pickup, "n": body.name, "p": body.phone, "h": token_hash(token)},
            )
        ).scalar_one()
        await live.place_order(conn, tid, outlet, sid, None, "guest", None, body)
        if member and member[0] == tid:
            await members.link_visit(conn, sid, member[1])
        if await messaging.automation_on(conn, "pickup_ready"):
            await messaging.enqueue(conn, tid, phone=body.phone, customer_id=member[1] if member and member[0] == tid else None, template_key="order_received",
                                    trigger="order_received", dedupe_key=f"received:{sid}",
                                    vars={"name": body.name, "restaurant": g["name"], "code": code, "time": pickup.isoformat(), "link": f"{await _base(conn)}/pickup/{token}"})  # fmt: skip
        await emit(conn, tid, "takeaway", sid)
    return {"status_path": f"/pickup/{token}", "pickup_code": code, "pickup_at": pickup}


async def status_view(conn, sid: uuid.UUID) -> dict:
    s = (
        (
            await conn.execute(
                text(
                    "select s.id, s.pickup_code, s.pickup_at, s.pickup_state, s.contact_name, s.opened_at, s.accepted_at, s.ready_at, "
                    "s.collected_at, s.cancel_reason, tn.name restaurant, b.primary_color from dining_sessions s "
                    "join tenants tn on tn.id = s.tenant_id join branding b on b.tenant_id = s.tenant_id where s.id = :s"
                ),
                {"s": sid},
            )
        )
        .mappings()
        .one()
    )
    orders = (await live.orders_for(conn, [sid]))[sid]
    bill = await billing.bill_view(conn, sid)
    return {
        **{
            k: s[k]
            for k in (
                "id",
                "pickup_code",
                "pickup_at",
                "pickup_state",
                "contact_name",
                "opened_at",
                "accepted_at",
                "ready_at",
                "collected_at",
                "cancel_reason",
            )
        },
        "restaurant": {"name": s["restaurant"], "primary_color": s["primary_color"]},
        "items": [{k: i[k] for k in ("name", "qty", "unit_price_paise", "modifiers", "status")} for o in orders for i in o["items"]],
        "number": orders[0]["number"] if orders else None,
        "bill": {
            k: bill.get(k)
            for k in ("id", "subtotal_paise", "tax_paise", "total_paise", "paid_paise", "balance_paise", "status")
            if k in bill
        },
    }


@router.get("/public/takeaway/status/{token}")
async def status(token: str, request: Request):
    hit("takeaway_status", client_ip(request), 120, 60)
    async with tx() as conn:
        r = (await conn.execute(text("select tenant_id, session_id from app.takeaway_by_token(:h)"), {"h": token_hash(token)})).first()
    if r is None:
        raise ApiError(404, "not_found", "We couldn't find this order. Check the link you were given.")
    async with tx(r.tenant_id) as conn:
        return await status_view(conn, r.session_id)


# --- Staff -----------------------------------------------------------------------------------------------------


async def queue(conn) -> dict:
    rows = (
        (
            await conn.execute(
                text(
                    "select s.id from dining_sessions s where s.kind = 'takeaway' and (s.pickup_state in ('placed', 'accepted', 'ready') "
                    "or (s.pickup_state in ('collected', 'cancelled') and coalesce(s.collected_at, s.closed_at, s.opened_at) > now() - interval '12 hours')) "
                    "order by case s.pickup_state when 'ready' then 0 when 'placed' then 1 when 'accepted' then 2 else 3 end, s.pickup_at"
                )
            )
        )
        .scalars()
        .all()
    )
    out = []
    for sid in rows:
        v = await status_view(conn, sid)
        v.pop("restaurant")
        phone = (await conn.execute(text("select contact_phone from dining_sessions where id = :s"), {"s": sid})).scalar()
        out.append(v | {"contact_phone": phone})
    g = await members.growth_settings(conn)
    return {"orders": out, "enabled": g["takeaway_enabled"], "lead_minutes": g["takeaway_lead_minutes"], "now": datetime.now(UTC)}


@router.get("/takeaway")
async def get_queue(p: Principal = Depends(current_principal)):
    tid = p.require_role(*QUEUE_VIEW)
    async with tx(tid, p.user_id) as conn:
        return await queue(conn)


async def _move(conn, sid: uuid.UUID, frm: tuple[str, ...], to: str, extra: str = "", params: dict | None = None) -> None:
    sql = (
        "update dining_sessions set pickup_state = :to"  # noqa: S608 - extra is a fixed fragment from this module
        + extra
        + " where id = :s and kind = 'takeaway' and pickup_state = any(:f) returning id"
    )
    r = (await conn.execute(text(sql), {"s": sid, "to": to, "f": list(frm)} | (params or {}))).first()
    if r is None:
        raise ApiError(409, "wrong_state", "That order has already moved on. Refresh to see where it is.")


@router.post("/takeaway/{session_id}/accept")
async def accept(session_id: uuid.UUID, p: Principal = Depends(current_principal)):
    tid = p.require_role(*DESK)
    async with tx(tid, p.user_id) as conn:
        await _move(conn, session_id, ("placed",), "accepted", ", accepted_at = now()")
        await emit(conn, tid, "takeaway", session_id)
        return await queue(conn)


@router.post("/takeaway/{session_id}/ready")
async def mark_ready(session_id: uuid.UUID, p: Principal = Depends(current_principal)):
    """By hand, for orders the kitchen display didn't track (it is set by itself when the last dish is ready)."""
    tid = p.require_role(*QUEUE_VIEW)
    async with tx(tid, p.user_id) as conn:
        await _move(conn, session_id, ("placed", "accepted"), "ready", ", ready_at = now(), accepted_at = coalesce(accepted_at, now())")
        await emit(conn, tid, "takeaway", session_id)
        return await queue(conn)


@router.post("/takeaway/{session_id}/collect")
async def collect(session_id: uuid.UUID, body: PickupIn, p: Principal = Depends(current_principal)):
    """Hand over. The customer says their pickup code; the bill must be paid first."""
    tid = p.require_role(*DESK)
    async with tx(tid, p.user_id) as conn:
        s = (
            await conn.execute(
                text("select pickup_code, pickup_state from dining_sessions where id = :s and kind = 'takeaway'"), {"s": session_id}
            )
        ).first()
        if s is None:
            raise ApiError(404, "not_found", "Order not found.")
        if body.code is None or not secrets.compare_digest(body.code, s.pickup_code):
            raise ApiError(422, "wrong_code", "That pickup code doesn't match this order.", {"code": "Doesn't match."})
        bill = await billing.bill_view(conn, session_id)
        if bill.get("total_paise", 0) > 0 and bill.get("status") != "paid":
            raise ApiError(409, "unpaid", "Take payment first: issue the bill and record the payment at the billing desk.")
        await _move(conn, session_id, ("ready", "accepted", "placed"), "collected", ", collected_at = now()")
        await conn.execute(
            text(
                "update order_items set status = 'served', served_at = now() where order_id in (select id from orders where session_id = :s) and status <> 'cancelled'"
            ),
            {"s": session_id},
        )
        await conn.execute(
            text("update dining_sessions set status = 'closed', closed_at = now(), closed_by = :u where id = :s"),
            {"s": session_id, "u": p.user_id},
        )
        await audit(conn, tid, p.user_id, "takeaway.collected", str(session_id))
        await emit(conn, tid, "takeaway", session_id)
        return await queue(conn)


@router.post("/takeaway/{session_id}/cancel")
async def cancel(session_id: uuid.UUID, body: CancelTakeawayIn, p: Principal = Depends(current_principal)):
    tid = p.require_role(*live.LEADS, "cashier")
    async with tx(tid, p.user_id) as conn:
        bill = await billing.bill_view(conn, session_id)
        if bill.get("paid_paise", 0) > 0:
            raise ApiError(409, "paid", "Money has been taken for this order. Refund it at the billing desk first.")
        await _move(conn, session_id, ("placed", "accepted", "ready"), "cancelled", ", cancel_reason = :reason", {"reason": body.reason})
        await conn.execute(
            text(
                "update order_items set status = 'cancelled' where order_id in (select id from orders where session_id = :s) and status in ('queued', 'preparing', 'ready')"
            ),
            {"s": session_id},
        )
        await conn.execute(text("update bills set status = 'void', void_at = now(), void_by = :u, void_reason = :r where session_id = :s and status = 'issued'"),
                           {"s": session_id, "u": p.user_id, "r": body.reason})  # fmt: skip
        await conn.execute(
            text("update dining_sessions set status = 'closed', closed_at = now(), closed_by = :u where id = :s"),
            {"s": session_id, "u": p.user_id},
        )
        await audit(conn, tid, p.user_id, "takeaway.cancelled", str(session_id), {"reason": body.reason})
        await emit(conn, tid, "takeaway", session_id)
        return await queue(conn)


async def kitchen_finished(conn, tid: uuid.UUID, session_id: uuid.UUID) -> None:
    """Called by the kitchen display: when a takeaway order's last dish is ready, it's ready to collect."""
    left = (
        await conn.execute(
            text(
                "select count(*) from order_items where order_id in (select id from orders where session_id = :s) and status in ('queued', 'preparing')"
            ),
            {"s": session_id},
        )
    ).scalar_one()
    if left == 0:
        r = (
            await conn.execute(
                text(
                    "update dining_sessions set pickup_state = 'ready', ready_at = now(), accepted_at = coalesce(accepted_at, now()) "
                    "where id = :s and pickup_state in ('placed', 'accepted') returning contact_name, contact_phone, pickup_code, customer_id"
                ),
                {"s": session_id},
            )
        ).first()
        if r and await messaging.automation_on(conn, "pickup_ready"):
            name = (await conn.execute(text("select name from tenants"))).scalar_one()
            await messaging.enqueue(conn, tid, phone=r.contact_phone, customer_id=r.customer_id, template_key="pickup_ready", trigger="pickup_ready",
                                    dedupe_key=f"ready:{session_id}", vars={"name": r.contact_name, "restaurant": name, "code": r.pickup_code, "link": await _base(conn)})  # fmt: skip
        await emit(conn, tid, "takeaway", session_id)
