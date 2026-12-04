"""Cashier desk: bills, discounts, payments, refunds, till shifts, the daily report."""

import uuid
from datetime import UTC, date, datetime

from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from .. import billing, live
from ..audit import audit
from ..db import tx
from ..deps import MANAGERS, Principal, current_principal
from ..errors import ApiError, not_found
from ..schemas import DiscountIn, PaymentIn, ReasonIn, RefundIn, ShiftCloseIn, ShiftOpenIn
from .floor import current_outlet
from .workspace import logo_url

router = APIRouter(prefix="/api/v1", tags=["billing"])

DESK = (*live.FLOOR, "cashier")  # may see and issue bills
SHIFT_COLS = "id, opened_at, closed_at, opening_cash_paise, counted_cash_paise, note, report"


async def _shift(conn):
    return (await conn.execute(text(f"select {SHIFT_COLS} from cashier_shifts where closed_at is null"))).first()  # noqa: S608


async def desk_payload(conn, p: Principal) -> dict:
    sessions = (
        (
            await conn.execute(
                text(
                    "select s.id, s.opened_at, t.id table_id, coalesce(t.label, 'Takeaway ' || s.pickup_code) label, s.kind from dining_sessions s "
                    "left join dining_tables t on t.id = s.table_id where s.status = 'open' order by s.kind, t.label, s.opened_at"
                )
            )
        )
        .mappings()
        .all()
    )
    shift = await _shift(conn)
    return {
        "tables": [dict(s) | {"bill": await billing.bill_view(conn, s["id"])} for s in sessions],
        "shift": await billing.shift_view(conn, shift) if shift else None,
        "can": {"pay": p.role in billing.CASHIERS, "approve": p.role in billing.APPROVERS},
        "now": datetime.now(UTC),
    }


@router.get("/billing")
async def desk(p: Principal = Depends(current_principal)):
    tid = p.require_role(*DESK)
    async with tx(tid, p.user_id) as conn:
        return await desk_payload(conn, p)


@router.post("/sessions/{session_id}/bill")
async def issue_bill(session_id: uuid.UUID, p: Principal = Depends(current_principal)):
    tid = p.require_role(*DESK)
    async with tx(tid, p.user_id) as conn:
        await billing.issue(conn, tid, session_id, p.user_id)
        return await desk_payload(conn, p)


@router.put("/bills/{bill_id}/discount")
async def discount(bill_id: uuid.UUID, body: DiscountIn, p: Principal = Depends(current_principal)):
    tid = p.require_role(*billing.APPROVERS)
    if body.value and len(body.reason) < 2:
        raise ApiError(422, "validation_error", "Some fields need attention.", {"reason": "Say why this discount is given."})
    async with tx(tid, p.user_id) as conn:
        await billing.set_discount(conn, tid, bill_id, p.user_id, body.kind, body.value, body.reason)
        return await desk_payload(conn, p)


@router.post("/bills/{bill_id}/void")
async def void_bill(bill_id: uuid.UUID, body: ReasonIn, p: Principal = Depends(current_principal)):
    tid = p.require_role(*billing.APPROVERS)
    async with tx(tid, p.user_id) as conn:
        await billing.void(conn, tid, bill_id, p.user_id, body.reason)
        return await desk_payload(conn, p)


@router.post("/bills/{bill_id}/payments", status_code=201)
async def take_payment(bill_id: uuid.UUID, body: PaymentIn, p: Principal = Depends(current_principal)):
    """Cash counted at the desk, or a card/UPI payment the cashier has seen succeed on the restaurant's own terminal."""
    tid = p.require_role(*billing.CASHIERS)
    async with tx(tid, p.user_id) as conn:
        await billing.start_payment(
            conn, tid, bill_id, method=body.method, amount=body.amount_paise, tip=body.tip_paise, key=body.idempotency_key,
            source="staff", user_id=p.user_id, label=body.label,
        )  # fmt: skip
        return await desk_payload(conn, p)


@router.post("/payments/{payment_id}/refund", status_code=201)
async def refund(payment_id: uuid.UUID, body: RefundIn, p: Principal = Depends(current_principal)):
    tid = p.require_role(*billing.APPROVERS)
    if body.amount_paise + body.tip_paise == 0:
        raise ApiError(422, "validation_error", "Some fields need attention.", {"amount_paise": "Enter an amount to refund."})
    async with tx(tid, p.user_id) as conn:
        await billing.refund(conn, tid, payment_id, p.user_id, body.amount_paise, body.tip_paise, body.reason)
        return await desk_payload(conn, p)


@router.get("/bills/{bill_id}/receipt")
async def receipt(bill_id: uuid.UUID, p: Principal = Depends(current_principal)):
    tid = p.require_role(*DESK)
    async with tx(tid, p.user_id) as conn:
        r = (
            (
                await conn.execute(
                    text(
                        "select b.session_id, coalesce(t.label, 'Takeaway ' || ss.pickup_code) table_label, tn.name restaurant, o.name outlet, o.address, br.receipt_header, b.tenant_id, br.logo_updated_at "
                        "from bills b left join dining_tables t on t.id = b.table_id join dining_sessions ss on ss.id = b.session_id join tenants tn on tn.id = b.tenant_id "
                        "join outlets o on o.id = b.outlet_id join branding br on br.tenant_id = b.tenant_id where b.id = :b and b.status <> 'void'"
                    ),
                    {"b": bill_id},
                )
            )
            .mappings()
            .first()
        )
        if r is None:
            raise not_found("Bill not found.")
        logo = logo_url(r["tenant_id"], r["logo_updated_at"])
        hidden = ("session_id", "tenant_id", "logo_updated_at")
        return {k: v for k, v in r.items() if k not in hidden} | {"logo_url": logo, "bill": await billing.bill_view(conn, r["session_id"])}


# ---------- till shifts ----------


@router.post("/cashier/shift/open", status_code=201)
async def open_shift(body: ShiftOpenIn, p: Principal = Depends(current_principal)):
    tid = p.require_role(*billing.CASHIERS)
    try:
        async with tx(tid, p.user_id) as conn:
            await conn.execute(
                text("insert into cashier_shifts (tenant_id, outlet_id, opened_by, opening_cash_paise) values (:t, :o, :u, :c)"),
                {"t": tid, "o": await current_outlet(conn), "u": p.user_id, "c": body.opening_cash_paise},
            )
            await audit(conn, tid, p.user_id, "shift.till_opened", None, {"opening_cash_paise": body.opening_cash_paise})
            return await desk_payload(conn, p)
    except IntegrityError:
        raise ApiError(409, "shift_open", "A till shift is already open. Close it before starting another.") from None


@router.post("/cashier/shift/close")
async def close_shift(body: ShiftCloseIn, p: Principal = Depends(current_principal)):
    """Count the drawer and freeze the shift report. A difference is recorded, never hidden."""
    tid = p.require_role(*billing.CASHIERS)
    async with tx(tid, p.user_id) as conn:
        shift = await _shift(conn)
        if shift is None:
            raise ApiError(409, "no_shift", "There's no open till shift.")
        view = await billing.shift_view(conn, shift)
        report = {
            k: view[k]
            for k in (
                "by_method",
                "sales_paise",
                "tips_paise",
                "expected_cash_paise",
                "refunds_paise",
                "discounts_paise",
                "outstanding_paise",
            )
        }
        report["difference_paise"] = body.counted_cash_paise - view["expected_cash_paise"]
        import json

        await conn.execute(
            text(
                "update cashier_shifts set closed_at = now(), closed_by = :u, counted_cash_paise = :c, expected_cash_paise = :e, note = :n, "
                "report = cast(:r as jsonb) where id = :id"
            ),
            {
                "u": p.user_id,
                "c": body.counted_cash_paise,
                "e": view["expected_cash_paise"],
                "n": body.note,
                "r": json.dumps(report),
                "id": shift.id,
            },
        )
        await audit(conn, tid, p.user_id, "shift.till_closed", str(shift.id), {"difference_paise": report["difference_paise"]})
        closed = (await conn.execute(text(f"select {SHIFT_COLS} from cashier_shifts where id = :id"), {"id": shift.id})).one()  # noqa: S608
        return await desk_payload(conn, p) | {"closed": await billing.shift_view(conn, closed)}


# ---------- daily report ----------


@router.get("/reports/daily")
async def daily(day: date | None = None, p: Principal = Depends(current_principal)):
    """One trading day at the outlet, in its own timezone, from recorded payments and confirmed orders only."""
    tid = p.require_role(*MANAGERS)
    async with tx(tid, p.user_id) as conn:
        outlet = await current_outlet(conn)
        r = (
            await conn.execute(
                text(
                    "select timezone, coalesce(cast(:d as date), (now() at time zone timezone)::date) d, "
                    "(coalesce(cast(:d as date), (now() at time zone timezone)::date)::timestamp at time zone timezone) a, "
                    "((coalesce(cast(:d as date), (now() at time zone timezone)::date) + 1)::timestamp at time zone timezone) b from outlets where id = :o"
                ),
                {"d": day, "o": outlet},
            )
        ).one()
        span = {"a": r.a, "b": r.b}
        t = await billing.takings(conn, "x.at >= :a and x.at < :b", span)
        one = lambda sql: conn.execute(text(sql), span)  # noqa: E731
        bills = (await one("select count(*)::int n, coalesce(sum(total_paise), 0)::int total, coalesce(sum(discount_paise), 0)::int discounts "
                           "from bills where status <> 'void' and issued_at >= :a and issued_at < :b")).one()  # fmt: skip
        refunds = (
            await one("select coalesce(sum(amount_paise + tip_paise), 0)::int from refunds where created_at >= :a and created_at < :b")
        ).scalar_one()
        orders = (await one("select count(*)::int from orders where created_at >= :a and created_at < :b")).scalar_one()
        visits = (await one("select count(*)::int from dining_sessions where opened_at >= :a and opened_at < :b")).scalar_one()
        prep = (
            await one("select avg(extract(epoch from ready_at - queued_at)) from order_items where ready_at >= :a and ready_at < :b")
        ).scalar()
        tasks = (await one("select count(*)::int n, avg(extract(epoch from acked_at - created_at)) filter (where acked_at is not null) ack, "
                           "count(*) filter (where escalation_level >= 2)::int escalated from tasks "
                           "where created_at >= :a and created_at < :b and kind <> 'clean'")).one()  # fmt: skip
        top = (await one("select oi.name, sum(oi.qty)::int qty, sum(oi.qty * oi.unit_price_paise)::int amount from order_items oi "
                         "join orders o on o.id = oi.order_id where o.created_at >= :a and o.created_at < :b and oi.status <> 'cancelled' "
                         "group by oi.name order by qty desc, amount desc limit 8")).mappings().all()  # fmt: skip
        hours = (
            await conn.execute(
                text(
                    "select extract(hour from p.confirmed_at at time zone :tz)::int h, sum(p.amount_paise)::int amount from payments p "
                    "where p.status = 'succeeded' and p.confirmed_at >= :a and p.confirmed_at < :b group by 1 order by 1"
                ),
                span | {"tz": r.timezone},
            )
        ).all()
        return {
            "day": r.d, "timezone": r.timezone,
            "bills": bills.n, "billed_paise": bills.total, "average_bill_paise": bills.total // bills.n if bills.n else 0,
            "discounts_paise": bills.discounts, "refunds_paise": refunds, "orders": orders, "visits": visits,
            "avg_prep_seconds": round(prep) if prep is not None else None,
            "tasks": tasks.n, "avg_ack_seconds": round(tasks.ack) if tasks.ack is not None else None, "escalated": tasks.escalated,
            "top_dishes": [dict(x) for x in top], "by_hour": [{"hour": h.h, "amount_paise": h.amount} for h in hours],
        } | t  # fmt: skip
