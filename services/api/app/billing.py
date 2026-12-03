"""Checkout engine: bills, discounts, payments, refunds, cashier shifts.

All money is integer paise. A bill is issued once and frozen; payments move it to paid; nothing here trusts
an amount computed by a client or claimed by a gateway without checking it against our own record.
"""

import hashlib
import hmac
import json
import uuid
from datetime import UTC, datetime

from sqlalchemy import text

from . import loyalty
from .audit import audit
from .config import get_settings
from .db import tx
from .errors import ApiError, not_found
from .events import emit
from .live import tax_on
from .security import new_token

CASHIERS = ("owner", "manager", "captain", "cashier")
APPROVERS = ("owner", "manager")  # discounts, refunds, voids
PENDING_MINUTES = 15  # how long an unfinished online payment holds part of the balance


# ---------- arithmetic ----------


def compute(items: list[dict], discount_paise: int = 0) -> dict:
    """Bill lines and totals. The discount is spread across lines in proportion, so tax follows each line's own rate.

    Rounding is deterministic: each line gets its floor share, and the leftover paise go to the first lines.
    """
    lines = [
        {
            "name": i["name"],
            "qty": i["qty"],
            "unit_price_paise": i["unit_price_paise"],
            "modifiers": [m["name"] for m in i.get("modifiers") or []],
            "tax_bps": i["tax_bps"],
            "amount_paise": i["unit_price_paise"] * i["qty"],
        }
        for i in items
    ]
    subtotal = sum(ln["amount_paise"] for ln in lines)
    discount = max(0, min(discount_paise, subtotal))
    shares = [discount * ln["amount_paise"] // subtotal if subtotal else 0 for ln in lines]
    left = discount - sum(shares)
    for n in range(len(lines)):
        if left <= 0:
            break
        if shares[n] < lines[n]["amount_paise"]:
            shares[n] += 1
            left -= 1
    tax = 0
    for ln, share in zip(lines, shares, strict=True):
        net = ln["amount_paise"] - share
        ln["discount_paise"] = share
        ln["tax_paise"] = tax_on(net, ln["tax_bps"])
        ln["gross_paise"] = net + ln["tax_paise"]
        tax += ln["tax_paise"]
    return {
        "lines": lines,
        "subtotal_paise": subtotal,
        "discount_paise": discount,
        "tax_paise": tax,
        "total_paise": subtotal - discount + tax,
    }


def discount_amount(subtotal: int, kind: str, value: int) -> int:
    """`percent` takes basis points (1000 = 10%); `amount` takes paise."""
    return min(subtotal, subtotal * value // 10000 if kind == "percent" else value)


# ---------- reading ----------

BILL_COLS = "id, session_id, table_id, invoice_seq, status, lines, subtotal_paise, discount_paise, discount_reason, tax_paise, total_paise, issued_at, paid_at, reward_id"


async def live_bill(conn, session_id: uuid.UUID, lock: bool = False):
    return (
        await conn.execute(
            text(f"select {BILL_COLS} from bills where session_id = :s and status <> 'void'{' for update' if lock else ''}"),  # noqa: S608
            {"s": session_id},
        )
    ).first()


async def _items(conn, session_id: uuid.UUID) -> list[dict]:
    rows = (
        (
            await conn.execute(
                text(
                    "select oi.name, oi.qty, oi.unit_price_paise, oi.tax_bps, oi.modifiers, oi.status from order_items oi "
                    "join orders o on o.id = oi.order_id where o.session_id = :s and oi.status <> 'cancelled' order by o.created_at, oi.queued_at, oi.name"
                ),
                {"s": session_id},
            )
        )
        .mappings()
        .all()
    )
    return [dict(r) for r in rows]


async def money_in(conn, bill_id: uuid.UUID) -> dict:
    """What has been paid towards a bill, what is on hold, and each payment with its refunds."""
    pays = (
        (
            await conn.execute(
                text(
                    "select p.id, p.method, p.provider, p.amount_paise, p.tip_paise, p.status, p.label, p.source, p.created_at, p.confirmed_at, "
                    "coalesce((select sum(r.amount_paise) from refunds r where r.payment_id = p.id), 0)::int refunded_paise, "
                    "coalesce((select sum(r.tip_paise) from refunds r where r.payment_id = p.id), 0)::int tip_refunded_paise, "
                    "(p.status = 'pending' and p.created_at > now() - make_interval(mins => :m)) holding "
                    "from payments p where p.bill_id = :b order by p.created_at"
                ),
                {"b": bill_id, "m": PENDING_MINUTES},
            )
        )
        .mappings()
        .all()
    )
    paid = sum(p["amount_paise"] - p["refunded_paise"] for p in pays if p["status"] == "succeeded")
    held = sum(p["amount_paise"] for p in pays if p["holding"])
    return {
        "payments": [dict(p) for p in pays if p["status"] != "failed" and (p["status"] != "pending" or p["holding"])],
        "paid_paise": paid,
        "held_paise": held,
    }


def invoice_number(seq: int) -> str:
    return f"INV-{seq:06d}"


async def bill_view(conn, session_id: uuid.UUID) -> dict:
    """The bill for a visit: the issued record if there is one, otherwise a running preview."""
    b = await live_bill(conn, session_id)
    if b is None:
        c = compute(await _items(conn, session_id))
        return c | {
            "id": None, "status": "open", "invoice_number": None, "discount_reason": "", "issued_at": None, "paid_at": None,
            "paid_paise": 0, "held_paise": 0, "balance_paise": c["total_paise"], "payments": [],
        }  # fmt: skip
    m = await money_in(conn, b.id)
    return {
        "id": b.id, "status": b.status, "invoice_number": invoice_number(b.invoice_seq), "lines": b.lines,
        "subtotal_paise": b.subtotal_paise, "discount_paise": b.discount_paise, "discount_reason": b.discount_reason, "reward_id": b.reward_id,
        "tax_paise": b.tax_paise, "total_paise": b.total_paise, "issued_at": b.issued_at, "paid_at": b.paid_at,
        "balance_paise": b.total_paise - m["paid_paise"],
    } | m  # fmt: skip


# ---------- bill lifecycle ----------


async def issue(conn, tid: uuid.UUID, session_id: uuid.UUID, user_id: uuid.UUID | None) -> uuid.UUID:
    s = (
        await conn.execute(
            text("select id, outlet_id, table_id from dining_sessions where id = :s and status = 'open' for update"), {"s": session_id}
        )
    ).first()
    if s is None:
        raise not_found("This table isn't occupied.")
    existing = await live_bill(conn, session_id)
    if existing is not None:
        return existing.id
    items = await _items(conn, session_id)
    if not items:
        raise ApiError(409, "nothing_to_bill", "Nothing has been ordered at this table yet.")
    cooking = sum(1 for i in items if i["status"] in ("queued", "preparing"))
    if cooking:
        raise ApiError(
            409,
            "kitchen_busy",
            f"The kitchen is still preparing {cooking} {'dish' if cooking == 1 else 'dishes'}. The bill can be issued once they're ready.",
        )
    c = compute(items)
    await conn.execute(text("select pg_advisory_xact_lock(hashtext('invoice:' || :o))"), {"o": str(s.outlet_id)})
    bill_id = (
        await conn.execute(
            text(
                "insert into bills (tenant_id, outlet_id, session_id, table_id, invoice_seq, lines, subtotal_paise, tax_paise, total_paise, issued_by) "
                "values (:t, :o, :s, :tb, (select coalesce(max(invoice_seq), 0) + 1 from bills where outlet_id = :o), cast(:l as jsonb), :sub, :tax, :tot, :u) "
                "returning id"
            ),
            {"t": tid, "o": s.outlet_id, "s": session_id, "tb": s.table_id, "l": json.dumps(c["lines"]), "sub": c["subtotal_paise"],
             "tax": c["tax_paise"], "tot": c["total_paise"], "u": user_id},
        )
    ).scalar_one()  # fmt: skip
    await audit(conn, tid, user_id, "bill.issued", str(bill_id), {"total_paise": c["total_paise"]})
    await emit(conn, tid, "bill", session_id)
    return bill_id


async def _bill(conn, bill_id: uuid.UUID):
    b = (await conn.execute(text(f"select {BILL_COLS} from bills where id = :b for update"), {"b": bill_id})).first()  # noqa: S608
    if b is None:
        raise not_found("Bill not found.")
    return b


async def lock_bill(conn, bill_id: uuid.UUID):
    return await _bill(conn, bill_id)


async def set_discount(conn, tid: uuid.UUID, bill_id: uuid.UUID, user_id: uuid.UUID, kind: str, value: int, reason: str) -> None:
    b = await _bill(conn, bill_id)
    m = await money_in(conn, bill_id)
    if b.status != "issued" or m["paid_paise"] or m["held_paise"]:
        raise ApiError(409, "bill_locked", "A discount can't change once a payment has been taken. Refund first, or void the bill.")
    if b.reward_id:
        raise ApiError(409, "has_reward", "A member's reward is on this bill. Take the reward off first: discounts don't combine.")
    await apply_discount(conn, tid, b, discount_amount(b.subtotal_paise, kind, value), reason, user_id)


async def apply_discount(conn, tid: uuid.UUID, b, amount: int, reason: str, user_id: uuid.UUID | None) -> None:
    """Re-spread a discount across the frozen bill lines (tax follows the discounted value). Callers check the bill is open."""
    c = compute(
        [{"name": ln["name"], "qty": ln["qty"], "unit_price_paise": ln["unit_price_paise"], "tax_bps": ln["tax_bps"],
          "modifiers": [{"name": n} for n in ln["modifiers"]]} for ln in b.lines],
        amount,
    )  # fmt: skip
    await conn.execute(
        text(
            "update bills set lines = cast(:l as jsonb), discount_paise = :d, discount_reason = :r, discount_by = :u, tax_paise = :tax, "
            "total_paise = :tot where id = :b"
        ),
        {"l": json.dumps(c["lines"]), "d": c["discount_paise"], "r": reason if amount else "", "u": user_id if amount else None,
         "tax": c["tax_paise"], "tot": c["total_paise"], "b": b.id},
    )  # fmt: skip
    await audit(conn, tid, user_id, "bill.discount", str(b.id), {"discount_paise": c["discount_paise"], "reason": reason})
    if c["total_paise"] == 0:
        await conn.execute(text("update bills set status = 'paid', paid_at = now() where id = :b"), {"b": b.id})
        await loyalty.on_paid(conn, tid, b.id)
    await emit(conn, tid, "bill", b.session_id)


async def void(conn, tid: uuid.UUID, bill_id: uuid.UUID, user_id: uuid.UUID, reason: str) -> None:
    b = await _bill(conn, bill_id)
    m = await money_in(conn, bill_id)
    if b.status == "void":
        return
    if m["paid_paise"] or m["held_paise"]:
        raise ApiError(409, "bill_has_payments", "Refund the payments on this bill before voiding it.")
    await loyalty.release(conn, tid, bill_id, user_id, voided=True)
    await conn.execute(
        text("update bills set status = 'void', void_at = now(), void_by = :u, void_reason = :r where id = :b"),
        {"u": user_id, "r": reason, "b": bill_id},
    )
    await audit(conn, tid, user_id, "bill.voided", str(bill_id), {"reason": reason})
    await emit(conn, tid, "bill", b.session_id)


async def _settle(conn, tid: uuid.UUID, bill_id: uuid.UUID) -> None:
    """Mark the bill paid when nothing is left to pay, or back to issued when a refund reopens it."""
    b = await _bill(conn, bill_id)
    if b.status == "void":
        return
    paid = (await money_in(conn, bill_id))["paid_paise"]
    if paid >= b.total_paise and b.status != "paid":
        await conn.execute(text("update bills set status = 'paid', paid_at = now() where id = :b"), {"b": bill_id})
        await loyalty.on_paid(conn, tid, bill_id)
    elif paid < b.total_paise and b.status == "paid":
        await conn.execute(text("update bills set status = 'issued', paid_at = null where id = :b"), {"b": bill_id})
        await loyalty.on_reopened(conn, tid, bill_id)
    await emit(conn, tid, "bill", b.session_id)


# ---------- payments ----------


async def open_shift_id(conn) -> uuid.UUID | None:
    return (await conn.execute(text("select id from cashier_shifts where closed_at is null order by opened_at desc limit 1"))).scalar()


async def start_payment(
    conn, tid: uuid.UUID, bill_id: uuid.UUID, *, method: str, amount: int, tip: int, key: str, source: str, user_id: uuid.UUID | None,
    label: str = "", return_path: str | None = None,
) -> dict:  # fmt: skip
    """Record a payment against a bill. Cash and terminal payments succeed at once; online ones wait for the gateway."""
    prior = (
        await conn.execute(text("select id, bill_id, status, provider_ref from payments where idempotency_key = :k"), {"k": key})
    ).first()
    if prior is not None:
        if prior.bill_id != bill_id:
            raise ApiError(409, "duplicate_request", "This payment was already sent. Refresh and try again.")
        return {"id": prior.id, "status": prior.status, "provider_ref": prior.provider_ref, "created": False}
    b = await _bill(conn, bill_id)  # row lock: two phones paying at once are checked one after the other
    if b.status != "issued":
        raise ApiError(409, "bill_not_payable", "This bill is already paid." if b.status == "paid" else "This bill was cancelled.")
    m = await money_in(conn, bill_id)
    available = b.total_paise - m["paid_paise"] - m["held_paise"]
    if amount > available:
        raise ApiError(
            409, "over_balance",
            "Someone else is paying part of this bill right now. Refresh to see what's left." if m["held_paise"] else "That's more than is left to pay on this bill.",
            {"amount_paise": f"At most {available} paise can be paid now."},
        )  # fmt: skip
    online = method == "online"
    if online and not get_settings().online_payments:
        raise ApiError(409, "online_unavailable", "Online payment isn't set up for this restaurant. Please pay at the counter.")
    provider = "sandbox" if online else "cash" if method == "cash" else "manual"
    ref = f"sbx_{new_token(18)}" if online else None
    pid = (
        await conn.execute(
            text(
                "insert into payments (tenant_id, bill_id, shift_id, method, provider, amount_paise, tip_paise, status, provider_ref, idempotency_key, "
                "label, source, created_by, return_path, confirmed_at) values (:t, :b, :sh, :m, :p, :a, :tip, :st, :ref, :k, :l, :src, :u, :ret, :c) "
                "returning id"
            ),
            {"t": tid, "b": bill_id, "sh": None if online else await open_shift_id(conn), "m": method, "p": provider, "a": amount, "tip": tip,
             "st": "pending" if online else "succeeded", "ref": ref, "k": key, "l": label, "src": source, "u": user_id, "ret": return_path,
             "c": None if online else datetime.now(UTC)},
        )
    ).scalar_one()  # fmt: skip
    if not online:
        await audit(conn, tid, user_id, "payment.recorded", str(pid), {"method": method, "amount_paise": amount, "tip_paise": tip})
        await _settle(conn, tid, bill_id)
    return {"id": pid, "status": "pending" if online else "succeeded", "provider_ref": ref, "created": True}


async def refund(conn, tid: uuid.UUID, payment_id: uuid.UUID, user_id: uuid.UUID, amount: int, tip: int, reason: str) -> None:
    p = (
        await conn.execute(
            text("select id, bill_id, amount_paise, tip_paise, status, method from payments where id = :p for update"), {"p": payment_id}
        )
    ).first()
    if p is None:
        raise not_found("Payment not found.")
    if p.status != "succeeded":
        raise ApiError(409, "not_refundable", "Only a completed payment can be refunded.")
    done = (
        await conn.execute(
            text("select coalesce(sum(amount_paise), 0)::int a, coalesce(sum(tip_paise), 0)::int tips from refunds where payment_id = :p"),
            {"p": payment_id},
        )
    ).one()
    if amount > p.amount_paise - done.a or tip > p.tip_paise - done.tips:
        raise ApiError(409, "over_refund", "That's more than is left to refund on this payment.")
    await conn.execute(
        text(
            "insert into refunds (tenant_id, payment_id, shift_id, amount_paise, tip_paise, reason, created_by) values (:t, :p, :sh, :a, :tip, :r, :u)"
        ),
        {
            "t": tid,
            "p": payment_id,
            "sh": await open_shift_id(conn) if p.method == "cash" else None,
            "a": amount,
            "tip": tip,
            "r": reason,
            "u": user_id,
        },
    )
    await audit(conn, tid, user_id, "payment.refunded", str(payment_id), {"amount_paise": amount, "tip_paise": tip, "reason": reason})
    await _settle(conn, tid, p.bill_id)


# ---------- gateway callbacks ----------


def sign(body: bytes) -> str:
    return hmac.new(get_settings().payment_webhook_secret.encode(), body, hashlib.sha256).hexdigest()


async def process_webhook(body: bytes, signature: str) -> str:
    """Apply a gateway callback. Verified by signature, checked against our own record, and safe to receive twice."""
    if not hmac.compare_digest(sign(body), signature or ""):
        raise ApiError(401, "bad_signature", "Signature check failed.")
    try:
        ev = json.loads(body)
        ref, status, amount = str(ev["ref"]), ev["status"], int(ev["amount_paise"])
    except (ValueError, KeyError, TypeError):
        raise ApiError(422, "bad_payload", "Unreadable payment event.") from None
    if status not in ("succeeded", "failed"):
        raise ApiError(422, "bad_payload", "Unknown payment status.")
    async with tx() as conn:
        tid = (await conn.execute(text("select app.payment_tenant(:r)"), {"r": ref})).scalar()
    if tid is None:
        raise not_found("Unknown payment.")
    async with tx(tid) as conn:
        p = (
            await conn.execute(
                text("select id, bill_id, amount_paise, tip_paise, status from payments where provider_ref = :r for update"), {"r": ref}
            )
        ).one()
        if p.status != "pending":
            return "duplicate"  # already applied: acknowledge so the gateway stops retrying
        if status == "succeeded" and amount != p.amount_paise + p.tip_paise:
            await conn.execute(
                text("update payments set status = 'failed', failure_reason = 'amount_mismatch', confirmed_at = now() where id = :p"),
                {"p": p.id},
            )
            await audit(conn, tid, None, "payment.mismatch", str(p.id), {"expected": p.amount_paise + p.tip_paise, "got": amount})
            await _settle(conn, tid, p.bill_id)
            return "mismatch"
        await conn.execute(
            text("update payments set status = :s, failure_reason = :f, confirmed_at = now() where id = :p"),
            {"s": status, "f": None if status == "succeeded" else str(ev.get("reason") or "declined")[:100], "p": p.id},
        )
        if status == "succeeded":
            await audit(
                conn,
                tid,
                None,
                "payment.confirmed",
                str(p.id),
                {"method": "online", "amount_paise": p.amount_paise, "tip_paise": p.tip_paise},
            )
        await _settle(conn, tid, p.bill_id)
    return "applied"


# ---------- cashier shifts and reports ----------


async def takings(conn, where: str, params: dict) -> dict:
    """Money recorded in a period, by method. `where` filters on the alias `x.at`."""
    rows = (
        await conn.execute(
            text(
                "select method, coalesce(sum(amount), 0)::int amount, coalesce(sum(tip), 0)::int tip, count(*) filter (where kind = 'pay')::int n from ("  # noqa: S608
                "  select p.method, p.amount_paise amount, p.tip_paise tip, p.confirmed_at at, p.shift_id, 'pay' kind from payments p where p.status = 'succeeded' "
                "  union all "
                "  select p.method, -r.amount_paise, -r.tip_paise, r.created_at, r.shift_id, 'refund' from refunds r join payments p on p.id = r.payment_id"
                f") x where {where} group by method"
            ),
            params,
        )
    ).all()
    by = {m: {"amount_paise": 0, "tip_paise": 0, "count": 0} for m in ("cash", "upi", "card", "online")}
    for r in rows:
        by[r.method] = {"amount_paise": r.amount, "tip_paise": r.tip, "count": r.n}
    return {
        "by_method": by,
        "sales_paise": sum(v["amount_paise"] for v in by.values()),
        "tips_paise": sum(v["tip_paise"] for v in by.values()),
    }


async def shift_view(conn, shift) -> dict:
    if shift.closed_at is not None and shift.report is not None:
        return {"id": shift.id, "opened_at": shift.opened_at, "closed_at": shift.closed_at, "opening_cash_paise": shift.opening_cash_paise,
                "counted_cash_paise": shift.counted_cash_paise, "note": shift.note} | shift.report  # fmt: skip
    t = await takings(conn, "x.shift_id = :s", {"s": shift.id})
    refunds = (
        await conn.execute(
            text("select coalesce(sum(amount_paise + tip_paise), 0)::int from refunds where created_at >= :a"), {"a": shift.opened_at}
        )
    ).scalar_one()
    discounts = (
        await conn.execute(
            text("select coalesce(sum(discount_paise), 0)::int from bills where status <> 'void' and issued_at >= :a"),
            {"a": shift.opened_at},
        )
    ).scalar_one()
    outstanding = (
        await conn.execute(
            text(
                "select coalesce(sum(b.total_paise - coalesce((select sum(p.amount_paise) from payments p where p.bill_id = b.id and p.status = 'succeeded'), 0) "
                "+ coalesce((select sum(r.amount_paise) from refunds r join payments p on p.id = r.payment_id where p.bill_id = b.id), 0)), 0)::int "
                "from bills b where b.status = 'issued'"
            )
        )
    ).scalar_one()
    cash = t["by_method"]["cash"]
    return {
        "id": shift.id, "opened_at": shift.opened_at, "closed_at": shift.closed_at, "opening_cash_paise": shift.opening_cash_paise,
        "counted_cash_paise": shift.counted_cash_paise, "note": shift.note,
        "expected_cash_paise": shift.opening_cash_paise + cash["amount_paise"] + cash["tip_paise"],
        "refunds_paise": refunds, "discounts_paise": discounts, "outstanding_paise": outstanding,
    } | t  # fmt: skip
