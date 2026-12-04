"""Reception: today's bookings, the walk-in waiting list, and seating guests at a table.

A booking holds a table for a time; the waiting list holds people at the door. Seating either opens the table's dining
session, the same as a waiter seating a walk-in, so everything after (orders, bill, close) is unchanged.
"""

import uuid
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import text

from .. import live
from ..audit import audit
from ..db import tx
from ..deps import Principal, client_ip, current_principal
from ..errors import ApiError, not_found
from ..events import emit
from ..ratelimit import hit
from ..schemas import BookingIn, OnlineBookingIn, PublicBookingIn, ReservationPatch, SeatIn, WaitlistIn
from .floor import current_outlet

router = APIRouter(prefix="/api/v1/reception", tags=["reception"])
public = APIRouter(prefix="/api/v1/public", tags=["public"])
BOOK_AHEAD_DAYS = 60

DESK = (*live.LEADS, "waiter", "cashier")  # whoever stands at the door
COLS = (
    "r.id, r.kind, r.source, r.name, r.phone, r.party_size, r.starts_at, r.duration_minutes, r.quote_minutes, r.table_id, "
    "dt.label table_label, r.notes, r.status, r.created_at, r.notified_at, r.seated_at"
)
ACTIVE = ("booked", "waiting", "notified")
ONE = f"select {COLS} from reservations r left join dining_tables dt on dt.id = r.table_id where r.id = :id"  # noqa: S608
SOON = timedelta(minutes=90)  # a booked table shows as held this long before the booking


async def _tz(conn, outlet_id) -> ZoneInfo:
    name = (await conn.execute(text("select timezone from outlets where id = :o"), {"o": outlet_id})).scalar_one()
    try:
        return ZoneInfo(name)
    except Exception:  # noqa: BLE001 - a bad stored zone must not break the desk
        return ZoneInfo("Asia/Kolkata")


async def payload(conn, day: date | None = None) -> dict:
    outlet = await current_outlet(conn)
    tz = await _tz(conn, outlet)
    now = datetime.now(UTC)
    day = day or now.astimezone(tz).date()
    start = datetime.combine(day, time.min, tz)
    end = start + timedelta(days=1)
    bookings = (
        (
            await conn.execute(
                text(
                    f"select {COLS} from reservations r left join dining_tables dt on dt.id = r.table_id "  # noqa: S608
                    "where r.kind = 'booking' and r.starts_at >= :a and r.starts_at < :b order by r.starts_at, r.created_at"
                ),
                {"a": start, "b": end},
            )
        )
        .mappings()
        .all()
    )
    waiting = (
        (
            await conn.execute(
                text(
                    f"select {COLS} from reservations r left join dining_tables dt on dt.id = r.table_id "  # noqa: S608
                    "where r.kind = 'waitlist' and r.status in ('waiting', 'notified') order by r.created_at"
                )
            )
        )
        .mappings()
        .all()
    )
    tables = (
        (
            await conn.execute(
                text(
                    "select t.id, t.label, t.seats, s.name section, "
                    "exists (select 1 from dining_sessions d where d.table_id = t.id and d.status = 'open') occupied, "
                    "exists (select 1 from tasks k where k.table_id = t.id and k.kind = 'clean' and k.status in ('open', 'acked') "
                    "and k.created_at > now() - make_interval(mins => :hold)) needs_reset "
                    "from dining_tables t join sections s on s.id = t.section_id "
                    "where t.archived_at is null and t.active and s.archived_at is null order by s.sort, t.label"
                ),
                {"hold": (await live.rules(conn))["clear_hold_minutes"]},
            )
        )
        .mappings()
        .all()
    )
    upcoming = (
        (
            await conn.execute(
                text(
                    "select table_id, id, name, party_size, starts_at from reservations where kind = 'booking' and status = 'booked' "
                    "and table_id is not null and starts_at < :until and starts_at + make_interval(mins => duration_minutes) > :now "
                    "order by starts_at"
                ),
                {"until": now + SOON, "now": now},
            )
        )
        .mappings()
        .all()
    )
    held: dict = {}
    for u in upcoming:
        held.setdefault(u["table_id"], dict(u))
    live_bookings = [b for b in bookings if b["status"] in ACTIVE]
    online = (await conn.execute(text("select online_booking from tenants"))).scalar()
    return {
        "online_booking": online,
        "date": day.isoformat(),
        "timezone": str(tz),
        "bookings": [dict(b) for b in bookings],
        "waitlist": [dict(w) | {"waited_minutes": int((now - w["created_at"]).total_seconds() // 60)} for w in waiting],
        "tables": [
            dict(t) | {"held_for": {k: v for k, v in held[t["id"]].items() if k != "table_id"} if t["id"] in held else None} for t in tables
        ],
        "counts": {
            "bookings": len(live_bookings),
            "covers": sum(b["party_size"] for b in live_bookings),
            "waiting": len(waiting),
            "waiting_covers": sum(w["party_size"] for w in waiting),
        },
        "now": now,
    }


async def _check_table(conn, table_id, starts_at, minutes, ignore=None) -> None:
    """A table can't hold two bookings at overlapping times."""
    ok = (await conn.execute(text("select 1 from dining_tables where id = :t and archived_at is null"), {"t": table_id})).first()
    if ok is None:
        raise ApiError(422, "validation_error", "That table doesn't exist.", {"table_id": "Choose a table."})
    clash = (
        await conn.execute(
            text(
                "select name, starts_at from reservations where table_id = :t and kind = 'booking' and status = 'booked' "
                "and id is distinct from :ignore and starts_at < :end and starts_at + make_interval(mins => duration_minutes) > :start limit 1"
            ),
            {"t": table_id, "ignore": ignore, "start": starts_at, "end": starts_at + timedelta(minutes=minutes)},
        )
    ).first()
    if clash:
        raise ApiError(
            409, "table_taken", f"That table is already booked for {clash.name} around then.", {"table_id": "Choose another table or time."}
        )


@router.get("")
async def reception(day: date | None = Query(default=None, alias="date"), p: Principal = Depends(current_principal)):
    tid = p.require_role(*DESK)
    async with tx(tid, p.user_id) as conn:
        return await payload(conn, day)


@router.post("/bookings", status_code=201)
async def add_booking(body: BookingIn, p: Principal = Depends(current_principal)):
    tid = p.require_role(*DESK)
    if body.starts_at < datetime.now(UTC) - timedelta(hours=1):
        raise ApiError(422, "validation_error", "That time has already passed.", {"starts_at": "Choose a time from now on."})
    async with tx(tid, p.user_id) as conn:
        outlet = await current_outlet(conn)
        if body.table_id:
            await _check_table(conn, body.table_id, body.starts_at, body.duration_minutes)
        rid = (
            await conn.execute(
                text(
                    "insert into reservations (tenant_id, outlet_id, kind, name, phone, party_size, starts_at, duration_minutes, table_id, notes, status, created_by) "
                    "values (:t, :o, 'booking', :n, :ph, :ps, :s, :d, :tb, :no, 'booked', :u) returning id"
                ),
                {"t": tid, "o": outlet, "n": body.name, "ph": body.phone, "ps": body.party_size, "s": body.starts_at,
                 "d": body.duration_minutes, "tb": body.table_id, "no": body.notes, "u": p.user_id},
            )
        ).scalar_one()  # fmt: skip
        await audit(conn, tid, p.user_id, "reservation.booked", str(rid), {"party": body.party_size, "at": body.starts_at.isoformat()})
        await emit(conn, tid, "reception", None)
        return await payload(conn, body.starts_at.astimezone(await _tz(conn, outlet)).date()) | {"id": rid}


@router.post("/waitlist", status_code=201)
async def add_waiting(body: WaitlistIn, p: Principal = Depends(current_principal)):
    tid = p.require_role(*DESK)
    async with tx(tid, p.user_id) as conn:
        outlet = await current_outlet(conn)
        rid = (
            await conn.execute(
                text(
                    "insert into reservations (tenant_id, outlet_id, kind, name, phone, party_size, quote_minutes, notes, status, created_by) "
                    "values (:t, :o, 'waitlist', :n, :ph, :ps, :q, :no, 'waiting', :u) returning id"
                ),
                {"t": tid, "o": outlet, "n": body.name, "ph": body.phone, "ps": body.party_size, "q": body.quote_minutes,
                 "no": body.notes, "u": p.user_id},
            )
        ).scalar_one()  # fmt: skip
        await audit(conn, tid, p.user_id, "reservation.waitlisted", str(rid), {"party": body.party_size})
        await emit(conn, tid, "reception", None)
        return await payload(conn) | {"id": rid}


async def _get(conn, rid: uuid.UUID):
    r = (await conn.execute(text(ONE), {"id": rid})).mappings().first()
    if r is None:
        raise not_found("Booking not found.")
    return r


@router.patch("/{rid}")
async def update(rid: uuid.UUID, body: ReservationPatch, p: Principal = Depends(current_principal)):
    tid = p.require_role(*DESK)
    async with tx(tid, p.user_id) as conn:
        r = await _get(conn, rid)
        if r["status"] in ("seated", "cancelled", "no_show") and body.status is None:
            raise ApiError(409, "closed", "This booking is finished; it can't be changed.")
        if body.status in ("booked",) and r["kind"] != "booking" or body.status in ("waiting", "notified") and r["kind"] != "waitlist":
            raise ApiError(422, "validation_error", "That status doesn't fit this entry.")
        if body.status in ("booked", "waiting", "notified") and r["status"] == "seated":
            raise ApiError(409, "closed", "These guests are already seated.")
        fields = body.model_dump(exclude_unset=True, exclude={"clear_table"})
        if body.clear_table:
            fields["table_id"] = None
        starts = fields.get("starts_at", r["starts_at"])
        table = fields.get("table_id", r["table_id"])
        if r["kind"] == "booking" and table and ("table_id" in fields or "starts_at" in fields or "duration_minutes" in fields):
            await _check_table(conn, table, starts, fields.get("duration_minutes", r["duration_minutes"]), ignore=rid)
        if r["kind"] == "waitlist":
            fields.pop("starts_at", None)
        if fields:
            sets = ", ".join(f"{k} = :{k}" for k in fields)  # keys come from the schema
            extra = ", notified_at = now()" if body.status == "notified" else ""
            await conn.execute(text(f"update reservations set {sets}{extra}, updated_at = now() where id = :id"), fields | {"id": rid})  # noqa: S608
            await audit(
                conn,
                tid,
                p.user_id,
                f"reservation.{body.status or 'updated'}",
                str(rid),
                {k: str(v) for k, v in fields.items() if k != "phone"},
            )
            await emit(conn, tid, "reception", None)
        day = None
        if r["kind"] == "booking":
            day = starts.astimezone(await _tz(conn, await current_outlet(conn))).date()
        return await payload(conn, day)


@router.post("/{rid}/seat")
async def seat(rid: uuid.UUID, body: SeatIn, p: Principal = Depends(current_principal)):
    """Seat a booking or a waiting party: opens the table, as a waiter seating guests would."""
    tid = p.require_role(*DESK)
    async with tx(tid, p.user_id) as conn:
        r = await _get(conn, rid)
        if r["status"] not in ACTIVE:
            raise ApiError(409, "closed", "This booking is finished.")
        t = (
            await conn.execute(
                text("select id, outlet_id from dining_tables where id = :id and archived_at is null and active"), {"id": body.table_id}
            )
        ).first()
        if t is None:
            raise not_found("Table not found.")
        busy = (await conn.execute(text("select 1 from dining_sessions where table_id = :t and status = 'open'"), {"t": t.id})).first()
        if busy:
            raise ApiError(409, "table_busy", "Someone is still seated at that table. Close it first or choose another.")
        if await live.needs_reset(conn, t.id):
            if not body.table_ready:
                raise ApiError(409, "needs_reset", "That table hasn't been cleared yet. Check it is ready, then seat the guests.")
            await live.mark_reset(conn, tid, t.id, p.user_id)
        sid, _ = await live.open_session(conn, tid, t.outlet_id, t.id)
        await conn.execute(
            text(
                "update reservations set status = 'seated', table_id = :t, session_id = :s, seated_at = now(), updated_at = now() where id = :id"
            ),
            {"t": t.id, "s": sid, "id": rid},
        )
        await audit(conn, tid, p.user_id, "reservation.seated", str(rid), {"table": str(t.id)})
        await emit(conn, tid, "reception", None)
        day = r["starts_at"].astimezone(await _tz(conn, t.outlet_id)).date() if r["starts_at"] else None
        return await payload(conn, day)


async def _host_tenant(conn, host: str):
    t = (await conn.execute(text("select tenant_id, name from app.tenant_for_host(:h)"), {"h": host.split(":")[0]})).first()
    if t is None:
        raise ApiError(404, "not_found", "No restaurant at this address.")
    return t


def _open_at(hours: dict | None, local: datetime) -> bool:
    """True if the restaurant is open at this local time (always true when hours aren't set)."""
    if not hours:
        return True
    day = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")[local.weekday()]
    hm = local.strftime("%H:%M")
    return any(a <= hm < b if a < b else (hm >= a or hm < b) for a, b in hours.get(day, []))


@public.get("/booking")
async def booking_info(request: Request, host: str = Query(max_length=253)):
    """What a guest needs to book online: whether bookings are open, opening hours and the time zone."""
    hit("public_booking_info", client_ip(request), 60, 60)
    async with tx() as conn:
        t = await _host_tenant(conn, host)
    async with tx(t.tenant_id) as conn:
        on = (await conn.execute(text("select online_booking from tenants"))).scalar_one()
        o = (
            (
                await conn.execute(
                    text("select id, name, timezone, hours from outlets where archived_at is null order by created_at limit 1")
                )
            )
            .mappings()
            .one()
        )
    return {
        "restaurant": t.name,
        "enabled": on,
        "branch": o["name"],
        "timezone": o["timezone"],
        "hours": o["hours"],
        "max_party": 20,
        "days_ahead": BOOK_AHEAD_DAYS,
    }


@public.post("/bookings", status_code=201)
async def book(body: PublicBookingIn, request: Request):
    """A guest books a table. It lands on the reception screen; the restaurant calls back if it can't seat them."""
    hit("public_booking", client_ip(request), 5, 3600)  # a handful per hour per address: enough for a family, too slow for spam
    async with tx() as conn:
        t = await _host_tenant(conn, body.host)
    async with tx(t.tenant_id) as conn:
        if not (await conn.execute(text("select online_booking from tenants"))).scalar_one():
            raise ApiError(409, "booking_off", "This restaurant isn't taking bookings online. Please call them.")
        o = (
            (await conn.execute(text("select id, timezone, hours from outlets where archived_at is null order by created_at limit 1")))
            .mappings()
            .one()
        )
        tz = ZoneInfo(o["timezone"]) if o["timezone"] else ZoneInfo("Asia/Kolkata")
        now = datetime.now(UTC)
        if body.starts_at < now + timedelta(minutes=30) or body.starts_at > now + timedelta(days=BOOK_AHEAD_DAYS):
            raise ApiError(
                422,
                "validation_error",
                "Choose a time at least 30 minutes from now.",
                {"starts_at": f"Between 30 minutes and {BOOK_AHEAD_DAYS} days from now."},
            )
        if not _open_at(o["hours"], body.starts_at.astimezone(tz)):
            raise ApiError(
                422, "validation_error", "The restaurant is closed then.", {"starts_at": "Choose a time when the restaurant is open."}
            )
        rid = (
            await conn.execute(
                text(
                    "insert into reservations (tenant_id, outlet_id, kind, source, name, phone, party_size, starts_at, notes, status) "
                    "values (:t, :o, 'booking', 'online', :n, :ph, :ps, :s, :no, 'booked') returning id"
                ),
                {
                    "t": t.tenant_id,
                    "o": o["id"],
                    "n": body.name,
                    "ph": body.phone,
                    "ps": body.party_size,
                    "s": body.starts_at,
                    "no": body.notes,
                },
            )
        ).scalar_one()
        await audit(conn, t.tenant_id, None, "reservation.booked_online", str(rid), {"party": body.party_size})
        await emit(conn, t.tenant_id, "reception", None)
    return {"id": rid, "restaurant": t.name, "starts_at": body.starts_at, "party_size": body.party_size}


@router.put("/online")
async def set_online(body: OnlineBookingIn, p: Principal = Depends(current_principal)):
    tid = p.require_role("owner", "manager")
    async with tx(tid, p.user_id) as conn:
        await conn.execute(text("update tenants set online_booking = :e"), {"e": body.enabled})
        await audit(conn, tid, p.user_id, "reception.online_booking", None, {"enabled": body.enabled})
        return await payload(conn)
