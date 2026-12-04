"""What a guest's phone can do after scanning the QR on their table. No account, no app install."""

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy import text

from .. import billing, live
from ..config import get_settings
from ..db import tx
from ..deps import client_ip
from ..errors import ApiError
from ..events import stream
from ..ratelimit import hit
from ..schemas import GuestPaymentIn, GuestRequestIn, GuestSessionIn, OrderIn
from ..security import token_hash
from .workspace import logo_url

router = APIRouter(prefix="/api/v1/guest", tags=["guest"])

GUEST_COOKIE = "dc_guest"


@dataclass(frozen=True)
class Guest:
    tenant_id: uuid.UUID
    outlet_id: uuid.UUID
    session_id: uuid.UUID
    table_id: uuid.UUID


async def _lookup(token: str | None) -> Guest | None:
    if not token:
        return None
    async with tx() as conn:
        r = (
            await conn.execute(
                text("select tenant_id, outlet_id, session_id, table_id from app.guest_session(:h)"), {"h": token_hash(token)}
            )
        ).first()
    return Guest(r.tenant_id, r.outlet_id, r.session_id, r.table_id) if r else None


async def current_guest(request: Request) -> Guest:
    g = await _lookup(request.cookies.get(GUEST_COOKIE))
    if g is None:
        raise ApiError(401, "guest_session_ended", "This table's session has ended. Scan the QR code on your table to start again.")
    return g


async def state(conn, g: Guest) -> dict:
    r = (
        (
            await conn.execute(
                text(
                    "select tn.name restaurant, b.primary_color, b.logo_updated_at, t.tenant_id, t.label, s.name section from dining_tables t "
                    "join sections s on s.id = t.section_id join tenants tn on tn.id = t.tenant_id "
                    "join branding b on b.tenant_id = t.tenant_id where t.id = :t"
                ),
                {"t": g.table_id},
            )
        )
        .mappings()
        .one()
    )
    orders = (await live.orders_for(conn, [g.session_id]))[g.session_id]
    requests = (
        (
            await conn.execute(
                text(
                    "select kind, status, created_at from tasks where session_id = :s and source = 'guest' "
                    "and status in ('open', 'acked') order by created_at"
                ),
                {"s": g.session_id},
            )
        )
        .mappings()
        .all()
    )
    return {
        "restaurant": {
            "name": r["restaurant"],
            "primary_color": r["primary_color"],
            "logo_url": logo_url(r["tenant_id"], r["logo_updated_at"]),
        },
        "table": {"label": r["label"], "section": r["section"]},
        "orders": [
            {
                **{k: o[k] for k in ("id", "number", "note", "allergy_note", "created_at")},
                "items": [
                    {k: i[k] for k in ("id", "name", "diet", "qty", "unit_price_paise", "modifiers", "note", "status")} for i in o["items"]
                ],
            }
            for o in orders
        ],
        "requests": [dict(x) for x in requests],
        "bill": await billing.bill_view(conn, g.session_id) | {"online": get_settings().online_payments},
        "member_linked": (
            await conn.execute(text("select customer_id is not null from dining_sessions where id = :s"), {"s": g.session_id})
        ).scalar(),
        "now": datetime.now(UTC),
    }


@router.post("/session")
async def start(body: GuestSessionIn, request: Request, response: Response):
    """Exchange the table's QR token for a guest session on this phone."""
    hit("guest_session", client_ip(request), 30, 60)
    async with tx() as conn:
        t = (await conn.execute(text("select tenant_id, outlet_id, table_id from app.table_for_qr(:q)"), {"q": body.qr_token})).first()
    if t is None:
        raise ApiError(404, "unknown_table", "This QR code isn't active any more. Please ask a member of staff.")
    have = await _lookup(request.cookies.get(GUEST_COOKIE))
    async with tx(t.tenant_id) as conn:
        access = (await conn.execute(text("select table_access from tenants"))).scalar_one()
        if access == "staff_opens":
            # A code alone can't start a visit: staff open the table first (so a photographed code is useless
            # from outside). Phones join the visit that staff opened.
            session_id = (
                await conn.execute(text("select id from dining_sessions where table_id = :tb and status = 'open'"), {"tb": t.table_id})
            ).scalar()
            if session_id is None:
                raise ApiError(
                    409, "table_not_open", "Your table isn't open yet. Please ask a member of staff to open it, then scan again."
                )
        else:
            open_now = (
                await conn.execute(text("select id from dining_sessions where table_id = :tb and status = 'open'"), {"tb": t.table_id})
            ).scalar()
            if open_now is None and await live.needs_reset(conn, t.table_id):
                raise ApiError(409, "table_resetting", "Your table is being cleared. Please wait a moment and scan again.")
            session_id, _ = await live.open_session(conn, t.tenant_id, t.outlet_id, t.table_id)
        if have is None or have.session_id != session_id:
            s = get_settings()
            response.set_cookie(
                GUEST_COOKIE,
                await live.mint_guest_token(conn, t.tenant_id, session_id),
                max_age=live.GUEST_TOKEN_HOURS * 3600,
                httponly=True,
                secure=s.cookie_secure,
                samesite="lax",
                path="/",
            )
        return await state(conn, Guest(t.tenant_id, t.outlet_id, session_id, t.table_id))


@router.get("/state")
async def get_state(g: Guest = Depends(current_guest)):
    async with tx(g.tenant_id) as conn:
        return await state(conn, g)


@router.get("/menu")
async def menu(g: Guest = Depends(current_guest)):
    async with tx(g.tenant_id) as conn:
        return await live.guest_menu(conn, g.outlet_id)


@router.post("/orders", status_code=201)
async def order(body: OrderIn, g: Guest = Depends(current_guest)):
    hit("guest_order", str(g.session_id), 10, 60)
    async with tx(g.tenant_id) as conn:
        await live.place_order(conn, g.tenant_id, g.outlet_id, g.session_id, g.table_id, "guest", None, body)
        return await state(conn, g)


@router.post("/requests", status_code=201)
async def request_service(body: GuestRequestIn, g: Guest = Depends(current_guest)):
    hit("guest_request", str(g.session_id), 12, 60)
    async with tx(g.tenant_id) as conn:
        await live.create_task(conn, g.tenant_id, g.outlet_id, g.table_id, body.kind, "guest", session_id=g.session_id, note=body.note)
        return await state(conn, g)


@router.post("/bill")
async def ask_to_pay(g: Guest = Depends(current_guest)):
    """The guest is ready to pay: freeze the bill so it can be settled from the phone or at the table."""
    async with tx(g.tenant_id) as conn:
        await billing.issue(conn, g.tenant_id, g.session_id, None)
        return await state(conn, g)


@router.post("/payments", status_code=201)
async def pay(body: GuestPaymentIn, g: Guest = Depends(current_guest)):
    """Start an online payment for all or part of the bill. Returns where to send the guest to pay."""
    hit("guest_pay", str(g.session_id), 10, 60)
    async with tx(g.tenant_id) as conn:
        bill = await billing.live_bill(conn, g.session_id)
        if bill is None:
            raise ApiError(409, "no_bill", "Ask for the bill first.")
        qr = (await conn.execute(text("select qr_token from dining_tables where id = :t"), {"t": g.table_id})).scalar_one()
        pay = await billing.start_payment(
            conn, g.tenant_id, bill.id, method="online", amount=body.amount_paise, tip=body.tip_paise, key=body.idempotency_key,
            source="guest", user_id=None, label=body.label, return_path=f"/t/{qr}?tab=bill",
        )  # fmt: skip
        return {"checkout_path": f"/pay/sandbox/{pay['provider_ref']}", "status": pay["status"]}


@router.get("/events")
async def events(request: Request, g: Guest = Depends(current_guest)):
    return stream(request, g.tenant_id, g.session_id)


@router.post("/member/link")
async def link_member(request: Request, g: Guest = Depends(current_guest)):
    """A signed-in member at this table asks to add this visit to their rewards. Only ever by their own tap."""
    from . import members  # avoid an import cycle at module load

    m = await members.member_from(request)
    if m is None or m[0] != g.tenant_id:
        raise ApiError(401, "not_member", "Join or sign in to rewards first.")
    async with tx(g.tenant_id) as conn:
        linked = await members.link_visit(conn, g.session_id, m[1])
        owner = (await conn.execute(text("select customer_id from dining_sessions where id = :s"), {"s": g.session_id})).scalar()
        if not linked and owner != m[1]:
            raise ApiError(409, "already_linked", "This visit is already on someone else's rewards.")
        return await state(conn, g) | {"linked": True}
