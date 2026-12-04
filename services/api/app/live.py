"""Live service engine: dining sessions, ordering, task routing and escalation.

Routers stay thin; the rules live here so guest, waiter and kitchen paths share one implementation.
"""

import json
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import text

from . import push, stock
from .db import tx
from .errors import ApiError, not_found
from .events import emit
from .schemas import OrderIn
from .security import new_token, token_hash

LEADS = ("owner", "manager", "captain")
FLOOR = (*LEADS, "waiter")
OPS = (*FLOOR, "cleaner", "cashier")
KITCHEN = (*LEADS, "chef")

GUEST_TOKEN_HOURS = 6
# Seconds after a task is created at which it is reminded, sent to the backup, then to the captain.
# Defaults; an owner can change them in tenants.service_rules (kept in step with app.tenants_with_due_tasks(), migration 0019).
ESCALATE_AFTER = (30, 60, 120)
LATE_FOOD_MINUTES = 5


async def rules(conn) -> dict:
    """This restaurant's service rules, with defaults filled in."""
    raw = (await conn.execute(text("select service_rules from tenants"))).scalar() or {}
    esc = raw.get("escalate") or list(ESCALATE_AFTER)
    return {
        "escalate": [int(x) for x in esc][:3],
        "late_food_minutes": int(raw.get("late_food_minutes", LATE_FOOD_MINUTES)),
        "clear_hold_minutes": int(raw.get("clear_hold_minutes", CLEAR_HOLD_MINUTES)),
    }


ESCALATION_EVENT = {1: "reminded", 2: "escalated_backup", 3: "escalated_captain"}


def tax_on(amount_paise: int, bps: int) -> int:
    """Tax in whole paise, rounded half up. Integer maths only."""
    return (amount_paise * bps + 5000) // 10000


# ---------- sessions ----------


async def open_session(conn, tid: uuid.UUID, outlet_id: uuid.UUID, table_id: uuid.UUID) -> tuple[uuid.UUID, bool]:
    """The open session for a table, creating one if the table is free. Safe when two phones scan at once."""
    created = (
        await conn.execute(
            text(
                "insert into dining_sessions (tenant_id, outlet_id, table_id) values (:t, :o, :tb) "
                "on conflict (table_id) where status = 'open' do nothing returning id"
            ),
            {"t": tid, "o": outlet_id, "tb": table_id},
        )
    ).scalar()
    if created:
        await emit(conn, tid, "session", created)
        return created, True
    sid = (
        await conn.execute(text("select id from dining_sessions where table_id = :tb and status = 'open'"), {"tb": table_id})
    ).scalar_one()
    return sid, False


CLEAR_HOLD_MINUTES = 10  # default: a table waiting to be cleared holds new guests off this long (0 = never)


async def needs_reset(conn, table_id: uuid.UUID) -> bool:
    """True while the table's clear-and-reset task is open (and not forgotten for longer than the hold)."""
    return bool(
        (
            await conn.execute(
                text(
                    "select 1 from tasks where table_id = :t and kind = 'clean' and status in ('open', 'acked') "
                    "and created_at > now() - make_interval(mins => :m) limit 1"
                ),
                {"t": table_id, "m": (await rules(conn))["clear_hold_minutes"]},
            )
        ).first()
    )


async def mark_reset(conn, tid: uuid.UUID, table_id: uuid.UUID, user_id: uuid.UUID | None) -> None:
    """Staff seating guests at a table have seen it is ready: its open reset task is done."""
    ids = (
        await conn.execute(
            text(
                "update tasks set status = 'done', done_at = now(), done_by = :u, acked_at = coalesce(acked_at, now()), acked_by = coalesce(acked_by, :u) "
                "where table_id = :t and kind = 'clean' and status in ('open', 'acked') returning id"
            ),
            {"t": table_id, "u": user_id},
        )
    ).all()
    for r in ids:
        await task_event(conn, tid, r.id, "done", user_id)


async def mint_guest_token(conn, tid: uuid.UUID, session_id: uuid.UUID) -> str:
    token = new_token()
    await conn.execute(
        text("insert into guest_tokens (tenant_id, session_id, token_hash, expires_at) values (:t, :s, :h, :e)"),
        {"t": tid, "s": session_id, "h": token_hash(token), "e": datetime.now(UTC) + timedelta(hours=GUEST_TOKEN_HOURS)},
    )
    return token


async def close_session(conn, tid: uuid.UUID, session_id: uuid.UUID, user_id: uuid.UUID, role: str | None, reason: str = "") -> None:
    """Free a table. Once the bill is paid anyone on the floor may do it; closing an unpaid table is a lead's call, with a reason."""
    from . import billing  # billing builds on this module

    s = (
        await conn.execute(
            text("select id, table_id, outlet_id from dining_sessions where id = :id and status = 'open' for update"), {"id": session_id}
        )
    ).first()
    if s is None:
        raise not_found("This table isn't occupied.")
    bill = await billing.bill_view(conn, session_id)
    settled = bill["status"] == "paid" or bill["total_paise"] == 0
    if not settled and role not in LEADS:
        raise ApiError(403, "unpaid", "This table hasn't paid yet. Take payment first, or ask a manager to close it.")
    busy = (
        await conn.execute(
            text(
                "select count(*) from order_items oi join orders o on o.id = oi.order_id "
                "where o.session_id = :s and oi.status in ('queued', 'preparing')"
            ),
            {"s": session_id},
        )
    ).scalar_one()
    if busy:
        raise ApiError(
            409,
            "kitchen_busy",
            f"The kitchen is still preparing {busy} {'dish' if busy == 1 else 'dishes'} for this table. Finish or cancel them first.",
        )
    if not settled:
        if len(reason.strip()) < 2:
            raise ApiError(
                422, "reason_required", "Say why this table is being closed without full payment.", {"reason": "Enter a reason."}
            )
        from .audit import audit

        await audit(
            conn, tid, user_id, "session.closed_unpaid", str(session_id), {"balance_paise": bill["balance_paise"], "reason": reason.strip()}
        )
    await conn.execute(
        text(
            "update order_items oi set status = 'served', served_at = now() from orders o "
            "where o.id = oi.order_id and o.session_id = :s and oi.status = 'ready'"
        ),
        {"s": session_id},
    )
    await conn.execute(
        text("update dining_sessions set status = 'closed', closed_at = now(), closed_by = :u where id = :s"),
        {"u": user_id, "s": session_id},
    )
    # The guests' phones lose access the moment the table is closed.
    await conn.execute(text("delete from guest_tokens where session_id = :s"), {"s": session_id})
    await conn.execute(
        text("update tasks set status = 'cancelled', done_at = now(), done_by = :u where session_id = :s and status in ('open', 'acked')"),
        {"u": user_id, "s": session_id},
    )
    await create_task(conn, tid, s.outlet_id, s.table_id, "clean", "system", note="Clear and reset the table")
    if settled:
        await _invite_feedback(conn, tid, session_id)
    await emit(conn, tid, "session", session_id)


async def _invite_feedback(conn, tid: uuid.UUID, session_id: uuid.UUID) -> None:
    """A member's paid visit ended: a neutral 'how was it?' on WhatsApp, if the owner switched it on and they agreed."""
    from . import messaging

    c = (
        await conn.execute(
            text(
                "select c.id, c.name, c.phone from dining_sessions s join customers c on c.id = s.customer_id where s.id = :s and c.deleted_at is null"
            ),
            {"s": session_id},
        )
    ).first()
    if c is None or not await messaging.automation_on(conn, "feedback"):
        return
    from .routers.growthops import base_url

    name = (await conn.execute(text("select name from tenants"))).scalar_one()
    await messaging.enqueue(conn, tid, phone=c.phone, customer_id=c.id, template_key="feedback", trigger="feedback", dedupe_key=f"feedback:{session_id}",
                            vars={"name": c.name, "restaurant": name, "link": f"{await base_url(conn)}/rewards"})  # fmt: skip


# ---------- menu and orders ----------


async def live_menu(conn, outlet_id: uuid.UUID) -> dict:
    """The published menu with today's sold-out state laid over it."""
    last = (
        await conn.execute(
            text("select version, snapshot from menu_versions where outlet_id = :o order by version desc limit 1"), {"o": outlet_id}
        )
    ).first()
    if last is None:
        raise ApiError(409, "menu_not_published", "The menu isn't available yet. Please ask a member of staff.")
    rows = (
        await conn.execute(
            text("select id, available and not stock_out as available, photo_updated_at from menu_items where archived_at is null")
        )
    ).all()
    # Sold out by hand (available = false) or because an ingredient has run out (stock_out); photos change without republishing.
    live = {str(r.id): r.available for r in rows}
    photos = {str(r.id): f"/api/v1/public/dish/{r.id}?v={int(r.photo_updated_at.timestamp())}" for r in rows if r.photo_updated_at}
    cats = [
        {
            "id": c["id"],
            "name": c["name"],
            "items": [
                {
                    **{k: v for k, v in i.items() if k != "category_id"},
                    "available": live.get(i["id"], False),
                    "photo_url": photos.get(i["id"]),
                }
                for i in c["items"]
            ],
        }
        for c in last.snapshot
    ]
    return {"version": last.version, "categories": cats}


def _guest_view(menu: dict) -> dict:
    return {
        "version": menu["version"],
        "categories": [{**c, "items": [{k: v for k, v in i.items() if k != "station_id"} for i in c["items"]]} for c in menu["categories"]],
    }


async def guest_menu(conn, outlet_id: uuid.UUID) -> dict:
    return _guest_view(await live_menu(conn, outlet_id))


def _price_line(item: dict, option_ids: list[uuid.UUID], n: int) -> tuple[int, list[dict]]:
    """Validate the chosen options against the item's groups; return the unit price and what was chosen."""
    chosen = {str(o) for o in option_ids}
    if len(chosen) != len(option_ids):
        raise ApiError(422, "validation_error", "Some fields need attention.", {f"items.{n}.option_ids": "An option was chosen twice."})
    unit, mods, seen = item["price_paise"], [], set()
    for g in item.get("modifier_groups", []):
        picked = [o for o in g["options"] if o["id"] in chosen]
        if not g["min_select"] <= len(picked) <= g["max_select"]:
            need = (
                f"Choose {g['min_select']}" if g["min_select"] == g["max_select"] else f"Choose {g['min_select']} to {g['max_select']}"
            ) + f" for {g['name']}."
            raise ApiError(422, "validation_error", "Some fields need attention.", {f"items.{n}.option_ids": need})
        for o in picked:
            unit += o["price_delta_paise"]
            mods.append({"group": g["name"], "name": o["name"], "price_delta_paise": o["price_delta_paise"]})
            seen.add(o["id"])
    if chosen - seen:
        raise ApiError(
            422,
            "validation_error",
            "Some fields need attention.",
            {f"items.{n}.option_ids": "That option isn't offered for this dish any more."},
        )
    return unit, mods


async def place_order(
    conn,
    tid: uuid.UUID,
    outlet_id: uuid.UUID,
    session_id: uuid.UUID,
    table_id: uuid.UUID,
    source: str,
    user_id: uuid.UUID | None,
    body: OrderIn,
) -> tuple[uuid.UUID, bool]:
    """Create an order. Prices, tax and names come from the published menu on the server, never from the client."""
    # One order at a time per outlet: gives gap-free ticket numbers and makes the idempotency check race-free.
    await conn.execute(text("select pg_advisory_xact_lock(hashtext('order:' || :o))"), {"o": str(outlet_id)})
    prior = (await conn.execute(text("select id, session_id from orders where idempotency_key = :k"), {"k": body.idempotency_key})).first()
    if prior is not None:
        if prior.session_id != session_id:
            raise ApiError(409, "duplicate_request", "This order was already sent. Refresh and try again.")
        return prior.id, False

    if (await conn.execute(text("select 1 from bills where session_id = :s and status <> 'void'"), {"s": session_id})).first():
        raise ApiError(409, "bill_issued", "The bill for this table has been issued. Ask a member of staff to reopen it to order more.")
    menu = await live_menu(conn, outlet_id)
    by_id = {i["id"]: i for c in menu["categories"] for i in c["items"]}
    stations = {str(r.id): r.name for r in (await conn.execute(text("select id, name from stations where archived_at is null"))).all()}
    lines, subtotal, tax = [], 0, 0
    for n, line in enumerate(body.items):
        item = by_id.get(str(line.item_id))
        if item is None:
            raise ApiError(
                409, "menu_changed", "The menu has changed. Please review your order.", {f"items.{n}.item_id": "No longer on the menu."}
            )
        if not item["available"]:
            raise ApiError(
                409,
                "item_unavailable",
                f"{item['name']} has just sold out. Please remove it and try again.",
                {f"items.{n}.item_id": "Sold out."},
            )
        unit, mods = _price_line(item, line.option_ids, n)
        amount = unit * line.qty
        subtotal += amount
        tax += tax_on(amount, item["tax_bps"])
        station = item.get("station_id") if item.get("station_id") in stations else None
        lines.append(
            {
                "mi": item["id"],
                "name": item["name"],
                "diet": item["diet"],
                "qty": line.qty,
                "unit": unit,
                "bps": item["tax_bps"],
                "mods": json.dumps(mods),
                "note": line.note,
                "st": station,
                "stn": stations.get(station) if station else None,
                "prep": item["prep_minutes"],
            }
        )
    order_id = (
        await conn.execute(
            text(
                "insert into orders (tenant_id, outlet_id, session_id, table_id, number, source, created_by, idempotency_key, menu_version, "
                "note, allergy_note, subtotal_paise, tax_paise, total_paise) values (:t, :o, :s, :tb, "
                "(select coalesce(max(number), 0) + 1 from orders where outlet_id = :o), :src, :u, :k, :v, :note, :allergy, :sub, :tax, :total) "
                "returning id"
            ),
            {
                "t": tid, "o": outlet_id, "s": session_id, "tb": table_id, "src": source, "u": user_id, "k": body.idempotency_key,
                "v": menu["version"], "note": body.note, "allergy": body.allergy_note, "sub": subtotal, "tax": tax, "total": subtotal + tax,
            },
        )
    ).scalar_one()  # fmt: skip
    for ln in lines:
        await conn.execute(
            text(
                "insert into order_items (tenant_id, order_id, menu_item_id, name, diet, qty, unit_price_paise, tax_bps, modifiers, note, "
                "station_id, station_name, prep_minutes) values (:t, :ord, cast(:mi as uuid), :name, :diet, :qty, :unit, :bps, "
                "cast(:mods as jsonb), :note, cast(:st as uuid), :stn, :prep)"
            ),
            ln | {"t": tid, "ord": order_id},
        )
    await stock.use_for_order(conn, tid, order_id)
    await emit(conn, tid, "order", session_id)
    return order_id, True


ITEM_COLS = "id, order_id, name, diet, qty, unit_price_paise, tax_bps, modifiers, note, station_id, station_name, prep_minutes, status, queued_at, started_at, ready_at, served_at"


async def orders_for(conn, session_ids: list[uuid.UUID]) -> dict[uuid.UUID, list[dict]]:
    """Orders with their lines, grouped by dining session."""
    out: dict[uuid.UUID, list[dict]] = {s: [] for s in session_ids}
    if not session_ids:
        return out
    orders = (
        (
            await conn.execute(
                text(
                    "select id, session_id, number, source, note, allergy_note, created_at from orders "
                    "where session_id = any(:s) order by created_at, number"
                ),
                {"s": session_ids},
            )
        )
        .mappings()
        .all()
    )
    items = (
        (
            await conn.execute(
                text(f"select {ITEM_COLS} from order_items where order_id = any(:o) order by queued_at, name"),  # noqa: S608
                {"o": [o["id"] for o in orders]},
            )
        )
        .mappings()
        .all()
    )
    by_order: dict[uuid.UUID, list[dict]] = {}
    for i in items:
        by_order.setdefault(i["order_id"], []).append(dict(i))
    for o in orders:
        out[o["session_id"]].append({**o, "items": by_order.get(o["id"], [])})
    return out


def bill(orders: list[dict]) -> dict:
    """Running total for a session. Cancelled lines cost nothing."""
    sub = tax = 0
    for o in orders:
        for i in o["items"]:
            if i["status"] != "cancelled":
                amount = i["unit_price_paise"] * i["qty"]
                sub += amount
                tax += tax_on(amount, i["tax_bps"])
    return {"subtotal_paise": sub, "tax_paise": tax, "total_paise": sub + tax}


# ---------- tasks ----------

# The shift that is running right now at the outlet (in its own timezone), including shifts that cross midnight.
DUTY_SQL = """
with n as (select (now() at time zone o.timezone) as ts from outlets o where o.id = :o),
     d as (select ts::time as tm, extract(isodow from ts)::int - 1 as today, (extract(isodow from ts)::int + 5) % 7 as yesterday from n)
select a.duty, a.user_id
from section_assignments a
join shifts s on s.id = a.shift_id and s.archived_at is null and s.outlet_id = :o
join tenant_memberships m on m.user_id = a.user_id and m.status = 'active' and m.availability = 'on_duty'
cross join d
where a.section_id = :sec and (
     (s.start_time < s.end_time and d.tm >= s.start_time and d.tm < s.end_time and d.today = any(s.days))
  or (s.start_time > s.end_time and ((d.tm >= s.start_time and d.today = any(s.days)) or (d.tm < s.end_time and d.yesterday = any(s.days))))
)
order by s.start_time
"""


async def duties(conn, outlet_id: uuid.UUID, table_id: uuid.UUID) -> dict[str, uuid.UUID]:
    sec = (await conn.execute(text("select section_id from dining_tables where id = :t"), {"t": table_id})).scalar_one()
    out: dict[str, uuid.UUID] = {}
    for r in (await conn.execute(text(DUTY_SQL), {"o": outlet_id, "sec": sec})).all():
        out.setdefault(r.duty, r.user_id)
    return out


async def task_event(conn, tid: uuid.UUID, task_id: uuid.UUID, event: str, actor: uuid.UUID | None = None) -> None:
    await conn.execute(
        text("insert into task_events (tenant_id, task_id, event, actor) values (:t, :k, :e, :a)"),
        {"t": tid, "k": task_id, "e": event, "a": actor},
    )


async def create_task(
    conn,
    tid: uuid.UUID,
    outlet_id: uuid.UUID,
    table_id: uuid.UUID,
    kind: str,
    source: str,
    *,
    session_id: uuid.UUID | None = None,
    order_id: uuid.UUID | None = None,
    note: str = "",
    confidence: float | None = None,
) -> tuple[uuid.UUID, bool]:
    """Create a task and send it to the section's primary waiter. Returns (task id, created?).

    A guest repeating a request that is still live gets the existing task back instead of a second one.
    """
    duty = await duties(conn, outlet_id, table_id)
    # Only people on duty are listed; when the primary waiter is on a break, the backup takes it first.
    primary = duty.get("primary") or duty.get("backup")
    task_id = (
        await conn.execute(
            text(
                "insert into tasks (tenant_id, outlet_id, table_id, session_id, order_id, kind, source, note, primary_user, backup_user, "
                "captain_user, notify_users, confidence) values (:t, :o, :tb, :s, :ord, :k, :src, :n, :p, :b, :c, :notify, :conf) "
                "on conflict (session_id, kind) where status in ('open', 'acked') and source = 'guest' do nothing returning id"
            ),
            {
                "t": tid, "o": outlet_id, "tb": table_id, "s": session_id, "ord": order_id, "k": kind, "src": source, "n": note,
                "p": primary, "b": duty.get("backup"), "c": duty.get("captain"), "notify": [primary] if primary else [], "conf": confidence,
            },
        )
    ).scalar()  # fmt: skip
    if task_id is None:
        existing = (
            await conn.execute(
                text("select id from tasks where session_id = :s and kind = :k and source = 'guest' and status in ('open', 'acked')"),
                {"s": session_id, "k": kind},
            )
        ).scalar_one()
        return existing, False
    await task_event(conn, tid, task_id, "created")
    await emit(conn, tid, "task", session_id)
    await _push_task(conn, tid, table_id, kind, [primary] if primary else [], f"task-{task_id}", note)
    return task_id, True


PUSH_TEXT = {
    "call_waiter": "A guest is asking for a waiter", "water": "Water requested", "bill": "Bill requested", "serve": "Food is ready to serve",
    "clean": "Table needs clearing", "greet": "New guests to greet", "other": "Needs attention",
}  # fmt: skip


async def _push_task(conn, tid, table_id, kind: str, users: list, tag: str, note: str = "", prefix: str = "") -> None:
    label = (await conn.execute(text("select label from dining_tables where id = :t"), {"t": table_id})).scalar() or ""
    body = PUSH_TEXT.get(kind, "Needs attention") + (f": {note}" if note else "")
    await push.queue(conn, tid, users, f"{prefix}Table {label}", body, "/staff", tag)


async def escalate(conn, tid: uuid.UUID) -> int:
    """Move every overdue open task of this restaurant up one level. Runs inside the tenant's own transaction."""
    due = (
        await conn.execute(
            text(
                "select id, session_id, escalation_level, backup_user, captain_user, notify_users from tasks "
                "where status = 'open' and escalation_level < 3 and created_at < now() - make_interval(secs => "
                "case escalation_level when 0 then cast(:a as int) when 1 then cast(:b as int) else cast(:c as int) end) for update skip locked"
            ),
            dict(zip("abc", (await rules(conn))["escalate"], strict=True)),
        )
    ).all()
    for t in due:
        level = t.escalation_level + 1
        notify = list(t.notify_users)
        extra = {2: t.backup_user, 3: t.captain_user}.get(level)
        if notify and extra and extra not in notify:  # an empty list already means "everyone on the floor"
            notify.append(extra)
        await conn.execute(
            text("update tasks set escalation_level = :l, notify_users = :n where id = :id"), {"l": level, "n": notify, "id": t.id}
        )
        await task_event(conn, tid, t.id, ESCALATION_EVENT[level])
        await emit(conn, tid, "task", t.session_id)
        info = (await conn.execute(text("select table_id, kind from tasks where id = :id"), {"id": t.id})).first()
        if info:
            await _push_task(conn, tid, info.table_id, info.kind, notify, f"task-{t.id}", prefix="Still waiting: ")
    return len(due)


async def alert_late_food(conn, tid: uuid.UUID) -> int:
    """Each dish running past its target (plus the grace the owner set) alerts the kitchen staff once."""
    grace = (await rules(conn))["late_food_minutes"]
    late = (
        await conn.execute(
            text(
                "update order_items oi set late_alerted_at = now() from orders o, dining_tables t "
                "where o.id = oi.order_id and t.id = o.table_id and oi.status in ('queued', 'preparing') and oi.late_alerted_at is null "
                "and oi.queued_at < now() - make_interval(mins => oi.prep_minutes + :g) returning oi.name, oi.qty, oi.station_name, t.label"
            ),
            {"g": grace},
        )
    ).all()
    if not late:
        return 0
    chefs = [
        r.user_id
        for r in (await conn.execute(text("select user_id from tenant_memberships where status = 'active' and role = 'chef'"))).all()
    ]
    for r in late:
        where = f" ({r.station_name})" if r.station_name else ""
        await push.queue(
            conn,
            tid,
            chefs,
            f"Running late: table {r.label}",
            f"{r.qty} × {r.name}{where} is past its target time.",
            "/kds",
            f"late-{r.label}-{r.name}",
        )
    await emit(conn, tid, "kitchen", None)
    return len(late)


async def run_late_food() -> int:
    async with tx() as conn:
        tenants = [r.tenant_id for r in (await conn.execute(text("select tenant_id from app.tenants_with_late_items()"))).all()]
    n = 0
    for tid in tenants:
        async with tx(tid) as conn:
            n += await alert_late_food(conn, tid)
    return n


async def run_escalations() -> int:
    """One scheduler tick. Without a tenant it may only learn which restaurants have overdue tasks."""
    async with tx() as conn:
        tenants = [r.tenant_id for r in (await conn.execute(text("select tenant_id from app.tenants_with_due_tasks()"))).all()]
    moved = 0
    for tid in tenants:
        async with tx(tid) as conn:
            moved += await escalate(conn, tid)
    return moved
