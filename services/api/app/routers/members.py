"""Optional membership ("rewards") and the restaurant's customer list.

Guests can always browse and order without joining. Joining needs a name and a mobile number, and the number must
be confirmed before any history or reward is shown: today by a member of staff (the guest's screen shows a code,
staff type the number and code into their app after checking the guest's phone); by WhatsApp once the restaurant
connects its own WhatsApp number (growth phase 5). Promotional WhatsApp consent is a separate, unticked choice,
recorded with its wording and version. Camera footage is never used to recognise anyone.
"""

import csv
import io
import json
import secrets
import uuid
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.responses import StreamingResponse
from sqlalchemy import text

from .. import live, loyalty, messaging
from ..audit import audit
from ..config import get_settings
from ..db import tx
from ..deps import MANAGERS, Principal, client_ip, current_principal
from ..errors import ApiError
from ..ratelimit import hit
from ..schemas import CONSENT_VERSION, CONSENT_WORDING, CustomerPatch, GrowthSettingsIn, MemberConfirmIn, MemberJoinIn
from ..security import new_token, token_hash

router = APIRouter(prefix="/api/v1", tags=["members"])

DEVICE_COOKIE = "dc_device"
MEMBER_COOKIE = "dc_member"
MEMBER_DAYS = 180
CHALLENGE_MINUTES = 15
MAX_ATTEMPTS = 5
CONFIRMERS = (*live.FLOOR, "cashier")


def _cookie(response: Response, name: str, value: str, days: int) -> None:
    response.set_cookie(name, value, max_age=days * 86400, httponly=True, secure=get_settings().cookie_secure, samesite="lax", path="/")


async def tenant_for(host: str) -> uuid.UUID:
    async with tx() as conn:
        tid = (await conn.execute(text("select app.tenant_id_for_host(:h)"), {"h": host.split(":")[0]})).scalar()
    if tid is None:
        raise ApiError(404, "not_found", "No restaurant at this address.")
    return tid


async def member_from(request: Request) -> tuple[uuid.UUID, uuid.UUID] | None:
    raw = request.cookies.get(MEMBER_COOKIE)
    if not raw:
        return None
    async with tx() as conn:
        r = (await conn.execute(text("select tenant_id, customer_id from app.member_by_token(:h)"), {"h": token_hash(raw)})).first()
    return (r.tenant_id, r.customer_id) if r else None


async def current_member(request: Request, host: str) -> tuple[uuid.UUID, uuid.UUID]:
    tid = await tenant_for(host)
    m = await member_from(request)
    if m is None or m[0] != tid:
        raise ApiError(401, "not_member", "Join or sign in to see your rewards.")
    return m


async def consent_now(conn, customer_id: uuid.UUID) -> bool:
    r = (
        await conn.execute(
            text("select granted from customer_consents where customer_id = :c order by created_at desc limit 1"), {"c": customer_id}
        )
    ).scalar()
    return bool(r)


async def record_consent(conn, tid, customer_id, granted: bool, source: str) -> None:
    """Append a yes or no, unless it repeats the current answer."""
    last = (
        await conn.execute(
            text("select granted from customer_consents where customer_id = :c order by created_at desc limit 1"), {"c": customer_id}
        )
    ).first()
    if last is not None and last.granted == granted:
        return
    await conn.execute(
        text("insert into customer_consents (tenant_id, customer_id, granted, wording, version, source) values (:t, :c, :g, :w, :v, :s)"),
        {"t": tid, "c": customer_id, "g": granted, "w": CONSENT_WORDING, "v": CONSENT_VERSION, "s": source},
    )


async def growth_settings(conn) -> dict:
    r = (
        (await conn.execute(text("select members_enabled, join_offer, takeaway_enabled, takeaway_lead_minutes, name from tenants")))
        .mappings()
        .one()
    )
    return dict(r)


# --- Public: joining -----------------------------------------------------------------------------------------


@router.get("/public/members/config")
async def member_config(request: Request, host: str = Query(max_length=253)):
    hit("member_config", client_ip(request), 120, 60)
    tid = await tenant_for(host)
    async with tx(tid) as conn:
        g = await growth_settings(conn)
    m = await member_from(request)
    return {
        "enabled": g["members_enabled"],
        "restaurant": g["name"],
        "join_offer": g["join_offer"],
        "consent_wording": CONSENT_WORDING,
        "methods": ["staff"],  # "whatsapp" once the restaurant connects its WhatsApp number
        "signed_in": m is not None and m[0] == tid,
    }


@router.post("/public/members/join", status_code=201)
async def join(body: MemberJoinIn, request: Request, response: Response, host: str = Query(max_length=253)):
    """Start joining. Returns a six-digit code the guest shows to a member of staff, who confirms the number."""
    hit("member_join_ip", client_ip(request), 10, 3600)
    hit("member_join_phone", body.phone, 5, 3600)
    tid = await tenant_for(host)
    device = request.cookies.get(DEVICE_COOKIE) or new_token()
    code = f"{secrets.randbelow(1_000_000):06d}"
    async with tx(tid) as conn:
        if not (await growth_settings(conn))["members_enabled"]:
            raise ApiError(409, "members_off", "This restaurant isn't taking new members yet.")
        cid = (
            await conn.execute(
                text(
                    "insert into customer_challenges (tenant_id, phone, method, code_hash, device_hash, pending, expires_at, referral_code) "
                    "values (:t, :p, 'staff', :c, :d, cast(:pending as jsonb), :e, :ref) returning id"
                ),
                {
                    "t": tid, "p": body.phone, "c": token_hash(f"{body.phone}:{code}"), "d": token_hash(device),
                    "pending": json.dumps({"name": body.name, "birthday": body.birthday, "marketing": body.marketing}),
                    "e": datetime.now(UTC) + timedelta(minutes=CHALLENGE_MINUTES), "ref": (body.referral_code or "").upper() or None,
                },
            )
        ).scalar_one()  # fmt: skip
    _cookie(response, DEVICE_COOKIE, device, 365)
    return {"challenge_id": cid, "code": code, "method": "staff", "expires_in": CHALLENGE_MINUTES * 60}


@router.get("/public/members/join/{challenge_id}")
async def join_status(challenge_id: uuid.UUID, request: Request, response: Response, host: str = Query(max_length=253)):
    """The joining phone asks whether staff have confirmed it yet. On success it is signed in as the member."""
    hit("member_join_poll", client_ip(request), 120, 60)
    tid = await tenant_for(host)
    device = request.cookies.get(DEVICE_COOKIE)
    if not device:
        raise ApiError(404, "not_found", "Start joining again.")
    async with tx(tid) as conn:
        c = (
            await conn.execute(
                text("select phone, verified_at, expires_at from customer_challenges where id = :i and device_hash = :d"),
                {"i": challenge_id, "d": token_hash(device)},
            )
        ).first()
        if c is None:
            raise ApiError(404, "not_found", "Start joining again.")
        if c.verified_at is None:
            return {"status": "expired" if c.expires_at < datetime.now(UTC) else "pending"}
        customer = (
            await conn.execute(text("select id from customers where phone = :p and deleted_at is null"), {"p": c.phone})
        ).scalar_one()
        token = new_token()
        await conn.execute(
            text("insert into member_tokens (tenant_id, customer_id, token_hash, expires_at) values (:t, :c, :h, :e)"),
            {"t": tid, "c": customer, "h": token_hash(token), "e": datetime.now(UTC) + timedelta(days=MEMBER_DAYS)},
        )
        # One use: the challenge can't sign in a second phone.
        await conn.execute(text("update customer_challenges set device_hash = '\\x00'::bytea where id = :i"), {"i": challenge_id})
    _cookie(response, MEMBER_COOKIE, token, MEMBER_DAYS)
    return {"status": "verified"}


@router.post("/members/confirm")
async def confirm(body: MemberConfirmIn, p: Principal = Depends(current_principal)):
    """Staff confirm a guest's number: they checked the number is on the guest's phone and typed the code it shows."""
    tid = p.require_role(*CONFIRMERS)
    hit("member_confirm", str(p.user_id), 30, 600)
    async with tx(tid, p.user_id) as conn:
        c = (
            await conn.execute(
                text(
                    "select id, code_hash, attempts, pending, referral_code from customer_challenges where phone = :p and verified_at is null "
                    "and expires_at > now() order by created_at desc limit 1 for update"
                ),
                {"p": body.phone},
            )
        ).first()
        if c is None:
            raise ApiError(404, "not_found", "No one is joining with that number right now. Ask them to start again.")
        if c.attempts >= MAX_ATTEMPTS:
            raise ApiError(409, "too_many_attempts", "Too many wrong codes. Ask them to start again.")
        if not secrets.compare_digest(c.code_hash, token_hash(f"{body.phone}:{body.code}")):
            await conn.execute(text("update customer_challenges set attempts = attempts + 1 where id = :i"), {"i": c.id})
            raise ApiError(422, "wrong_code", "That code doesn't match. Check the code on their screen.", {"code": "Doesn't match."})
        pending = c.pending or {}
        customer = (
            await conn.execute(text("select id from customers where phone = :p and deleted_at is null"), {"p": body.phone})
        ).scalar()
        if customer is None:
            customer = (
                await conn.execute(
                    text("insert into customers (tenant_id, phone, name, birthday) values (:t, :p, :n, :b) returning id"),
                    {"t": tid, "p": body.phone, "n": pending.get("name") or "Guest", "b": pending.get("birthday")},
                )
            ).scalar_one()
            await audit(conn, tid, p.user_id, "customer.joined", str(customer), {"method": "staff"})
            from . import growthops  # import cycle

            await growthops.attribute(conn, tid, customer, c.referral_code)
            await loyalty.welcome(conn, tid, customer)  # live "new member" offers, e.g. a free starter next visit
            if await messaging.automation_on(conn, "welcome"):
                await messaging.enqueue(
                    conn,
                    tid,
                    phone=body.phone,
                    customer_id=customer,
                    template_key="welcome",
                    trigger="welcome",
                    dedupe_key=f"welcome:{customer}",
                    vars={
                        "name": pending.get("name") or "there",
                        "restaurant": (await growth_settings(conn))["name"],
                        "link": await growthops.base_url(conn) + "/rewards",
                    },
                )
        await record_consent(conn, tid, customer, bool(pending.get("marketing")), "guest_app")
        await conn.execute(
            text("update customer_challenges set verified_at = now(), verified_by = :u where id = :i"), {"i": c.id, "u": p.user_id}
        )
        name = (await conn.execute(text("select name from customers where id = :c"), {"c": customer})).scalar_one()
    return {"name": name, "phone": body.phone}


# --- Public: the member's own pages ----------------------------------------------------------------------------


async def member_view(conn, customer_id: uuid.UUID) -> dict:
    c = (
        (
            await conn.execute(
                text(
                    "select id, name, phone, birthday, anniversary, preferences, visit_count, first_visit_at, last_visit_at, created_at "
                    "from customers where id = :c"
                ),
                {"c": customer_id},
            )
        )
        .mappings()
        .one()
    )
    visits = (
        (
            await conn.execute(
                text(
                    "select s.id, s.kind, s.opened_at, coalesce((select sum(total_paise) from bills b where b.session_id = s.id and b.status = 'paid'), 0) paid_paise "
                    "from dining_sessions s where s.customer_id = :c order by s.opened_at desc limit 50"
                ),
                {"c": customer_id},
            )
        )
        .mappings()
        .all()
    )
    return {**dict(c), "marketing": await consent_now(conn, customer_id), "visits": [dict(v) for v in visits]}


@router.get("/public/members/me")
async def me(request: Request, host: str = Query(max_length=253)):
    tid, cid = await current_member(request, host)
    async with tx(tid) as conn:
        return await member_view(conn, cid)


@router.patch("/public/members/me")
async def patch_me(body: CustomerPatch, request: Request, host: str = Query(max_length=253)):
    tid, cid = await current_member(request, host)
    fields = body.model_dump(exclude_unset=True)
    marketing = fields.pop("marketing", None)
    async with tx(tid) as conn:
        if "preferences" in fields:
            fields["preferences"] = json.dumps(fields["preferences"] or {})
        if fields:
            sets = ", ".join(f"{k} = cast(:{k} as jsonb)" if k == "preferences" else f"{k} = :{k}" for k in fields)
            await conn.execute(text(f"update customers set {sets} where id = :cid"), fields | {"cid": cid})  # noqa: S608 - keys from the schema
        if marketing is not None:
            await record_consent(conn, tid, cid, marketing, "guest_app")
        return await member_view(conn, cid)


@router.post("/public/members/signout", status_code=204)
async def signout(request: Request, response: Response):
    raw = request.cookies.get(MEMBER_COOKIE)
    m = await member_from(request)
    if raw and m:
        async with tx(m[0]) as conn:
            await conn.execute(text("delete from member_tokens where token_hash = :h"), {"h": token_hash(raw)})
    response.delete_cookie(MEMBER_COOKIE, path="/")


@router.delete("/public/members/me", status_code=204)
async def forget_me(request: Request, response: Response, host: str = Query(max_length=253)):
    """Privacy request from the member: name, number and preferences are wiped; anonymous visit totals remain."""
    tid, cid = await current_member(request, host)
    async with tx(tid) as conn:
        await forget(conn, tid, cid, None)
    response.delete_cookie(MEMBER_COOKIE, path="/")


async def forget(conn, tid, cid, user_id) -> None:
    await conn.execute(text("delete from member_tokens where customer_id = :c"), {"c": cid})
    await record_consent(conn, tid, cid, False, "guest_app" if user_id is None else "staff")
    await conn.execute(
        text(
            "update customers set name = 'Deleted', phone = '+10000000000', email = null, birthday = null, anniversary = null, "
            "preferences = '{}'::jsonb, deleted_at = now() where id = :c"
        ),
        {"c": cid},
    )
    await audit(conn, tid, user_id, "customer.forgotten", str(cid))


# --- Owner and manager: the customer list ----------------------------------------------------------------------

SEGMENTS = {
    "all": "true",
    "new": "c.visit_count <= 1",
    "repeat": "c.visit_count >= 2",
    "inactive": "c.last_visit_at < now() - interval '30 days'",
    "frequent": "c.visit_count >= 5",
    "birthday": "c.birthday is not null and to_date(to_char(now(), 'YYYY') || '-' || c.birthday, 'YYYY-MM-DD') "
    "between current_date and current_date + 14",
    "opted_in": "(select granted from customer_consents k where k.customer_id = c.id order by k.created_at desc limit 1)",
}


@router.get("/customers")
async def customers(segment: str = "all", q: str = Query(default="", max_length=80), p: Principal = Depends(current_principal)):
    tid = p.require_role(*MANAGERS)
    if segment not in SEGMENTS:
        raise ApiError(422, "validation_error", "Unknown group.")
    async with tx(tid, p.user_id) as conn:
        sql = (
            "select c.id, c.name, c.phone, c.visit_count, c.last_visit_at, c.created_at, c.birthday, "  # noqa: S608 - segment from a fixed list
            "coalesce((select granted from customer_consents k where k.customer_id = c.id order by k.created_at desc limit 1), false) marketing, "
            "coalesce((select sum(b.total_paise) from bills b join dining_sessions s on s.id = b.session_id "
            "where s.customer_id = c.id and b.status = 'paid'), 0) spend_paise "
            "from customers c where c.deleted_at is null and (" + SEGMENTS[segment] + ") "
            "and (:q = '' or c.name ilike '%' || :q || '%' or c.phone like '%' || :q || '%') "
            "order by c.last_visit_at desc nulls last, c.created_at desc limit 500"
        )
        rows = (await conn.execute(text(sql), {"q": q.strip()})).mappings().all()
        counts = {
            k: (await conn.execute(text(f"select count(*) from customers c where c.deleted_at is null and ({v})"))).scalar_one()  # noqa: S608
            for k, v in SEGMENTS.items()
        }
        g = await growth_settings(conn)
    return {"customers": [dict(r) for r in rows], "counts": counts, "can_export": p.role == "owner", "settings": g}


@router.get("/customers/{customer_id}")
async def customer(customer_id: uuid.UUID, p: Principal = Depends(current_principal)):
    tid = p.require_role(*MANAGERS)
    async with tx(tid, p.user_id) as conn:
        if not (await conn.execute(text("select 1 from customers where id = :c and deleted_at is null"), {"c": customer_id})).first():
            raise ApiError(404, "not_found", "Customer not found.")
        view = await member_view(conn, customer_id)
        consents = (
            (
                await conn.execute(
                    text(
                        "select granted, version, source, created_at from customer_consents where customer_id = :c order by created_at desc"
                    ),
                    {"c": customer_id},
                )
            )
            .mappings()
            .all()
        )
    return view | {"consents": [dict(c) for c in consents]}


@router.get("/customers.csv")
async def export(p: Principal = Depends(current_principal)):
    """Owner only: the customer list as a spreadsheet. Recorded in the audit log."""
    tid = p.require_role("owner")
    async with tx(tid, p.user_id) as conn:
        rows = (
            await conn.execute(
                text(
                    "select c.name, c.phone, c.birthday, c.visit_count, c.last_visit_at, "
                    "coalesce((select granted from customer_consents k where k.customer_id = c.id order by k.created_at desc limit 1), false) "
                    "from customers c where c.deleted_at is null order by c.name"
                )
            )
        ).all()
        await audit(conn, tid, p.user_id, "customers.exported", None, {"rows": len(rows)})
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["Name", "Mobile", "Birthday (MM-DD)", "Visits", "Last visit", "WhatsApp offers"])
    for r in rows:
        w.writerow([_safe(r[0]), r[1], r[2] or "", r[3], r[4].date().isoformat() if r[4] else "", "yes" if r[5] else "no"])
    return StreamingResponse(
        iter([buf.getvalue()]), media_type="text/csv", headers={"content-disposition": 'attachment; filename="customers.csv"'}
    )


def _safe(v: str) -> str:
    """Stop a name like =HYPERLINK(...) running as a formula when the file is opened in a spreadsheet."""
    return "'" + v if v[:1] in ("=", "+", "-", "@", "\t", "\r") else v


@router.post("/customers/{customer_id}/forget", status_code=204)
async def forget_customer(customer_id: uuid.UUID, p: Principal = Depends(current_principal)):
    tid = p.require_role("owner")
    async with tx(tid, p.user_id) as conn:
        if not (await conn.execute(text("select 1 from customers where id = :c and deleted_at is null"), {"c": customer_id})).first():
            raise ApiError(404, "not_found", "Customer not found.")
        await forget(conn, tid, customer_id, p.user_id)


@router.patch("/tenant/growth")
async def set_growth(body: GrowthSettingsIn, p: Principal = Depends(current_principal)):
    tid = p.require_role(*MANAGERS)
    fields = body.model_dump(exclude_none=True)
    async with tx(tid, p.user_id) as conn:
        if fields:
            sets = ", ".join(f"{k} = :{k}" for k in fields)
            await conn.execute(text(f"update tenants set {sets}"), fields)  # noqa: S608 - keys from the schema
            await audit(conn, tid, p.user_id, "tenant.growth", None, fields)
        return await growth_settings(conn)


# --- Linking a visit -------------------------------------------------------------------------------------------


async def link_visit(conn, session_id: uuid.UUID, customer_id: uuid.UUID) -> bool:
    """Attach a visit to a member once. Returns False if it already belonged to someone."""
    linked = (
        await conn.execute(
            text("update dining_sessions set customer_id = :c where id = :s and customer_id is null returning opened_at"),
            {"c": customer_id, "s": session_id},
        )
    ).first()
    if linked is None:
        return False
    await conn.execute(
        text(
            "update customers set visit_count = visit_count + 1, last_visit_at = greatest(coalesce(last_visit_at, :t), :t), "
            "first_visit_at = least(coalesce(first_visit_at, :t), :t) where id = :c"
        ),
        {"c": customer_id, "t": linked.opened_at},
    )
    return True
