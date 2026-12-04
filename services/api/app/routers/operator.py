"""E-Operator: a plain-language read of what the system has recorded. Rules, not a model.

Every sentence is built from confirmed records (orders, tasks, payments) and says where it came from.
It never claims something was done unless a person confirmed it in the app.
"""

from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends
from sqlalchemy import text

from .. import billing, live, stock, vision
from ..db import tx
from ..deps import Principal, current_principal
from ..schemas import AskIn
from .floor import current_outlet

router = APIRouter(prefix="/api/v1/operator", tags=["operator"])

KIND = {
    "call_waiter": "a waiter",
    "water": "water",
    "bill": "the bill",
    "serve": "food to be served",
    "clean": "a reset",
    "other": "help",
    "greet": "a greeting",
}

HOW = {"cash": "in cash", "upi": "by UPI", "card": "by card", "online": "online"}
METHOD = {"cash": "cash", "upi": "UPI", "card": "card", "online": "online"}


def _mins(seconds: float) -> str:
    s = int(seconds)
    return f"{s} seconds" if s < 90 else f"{round(s / 60)} minutes"


def _rupees(paise: int) -> str:
    return f"₹{paise / 100:,.2f}".removesuffix(".00")


def _n(n: int, one: str, many: str | None = None) -> str:
    return f"{n} {one if n == 1 else many or one + 's'}"


async def facts(conn) -> dict:
    outlet = await current_outlet(conn)
    tables = (
        await conn.execute(
            text(
                "select count(*)::int total, count(*) filter (where exists (select 1 from dining_sessions s where s.table_id = t.id and s.status = 'open'))::int occupied "
                "from dining_tables t where t.archived_at is null and t.active"
            )
        )
    ).one()
    tasks = (
        (
            await conn.execute(
                text(
                    "select t.kind, t.source, t.status, t.escalation_level, extract(epoch from now() - t.created_at) age, dt.label, coalesce(pr.full_name, '') who "
                    "from tasks t join dining_tables dt on dt.id = t.table_id left join profiles pr on pr.user_id = coalesce(t.acked_by, t.primary_user) "
                    "where t.status in ('open', 'acked') order by t.created_at"
                )
            )
        )
        .mappings()
        .all()
    )
    tickets = (
        (
            await conn.execute(
                text(
                    "select o.number, coalesce(dt.label, 'Takeaway ' || ss.pickup_code) label, extract(epoch from now() - o.created_at) age, max(oi.prep_minutes) target, sum(oi.qty)::int dishes "
                    "from order_items oi join orders o on o.id = oi.order_id left join dining_tables dt on dt.id = o.table_id join dining_sessions ss on ss.id = o.session_id "
                    "where oi.status in ('queued', 'preparing') group by o.id, o.number, dt.label, ss.pickup_code, o.created_at order by o.created_at"
                )
            )
        )
        .mappings()
        .all()
    )
    day = (
        await conn.execute(
            text("select ((now() at time zone timezone)::date::timestamp at time zone timezone) a from outlets where id = :o"),
            {"o": outlet},
        )
    ).scalar_one()
    sales = await billing.takings(conn, "x.at >= :a", {"a": day})
    unpaid = (
        await conn.execute(
            text(
                "select count(*)::int n, coalesce(sum(b.total_paise - coalesce((select sum(p.amount_paise) from payments p where p.bill_id = b.id "
                "and p.status = 'succeeded'), 0)), 0)::int owed, min(extract(epoch from now() - b.issued_at)) oldest from bills b where b.status = 'issued'"
            )
        )
    ).one()
    sold_out = (
        await conn.execute(
            text("select coalesce(array_agg(name order by name), '{}') from menu_items where archived_at is null and not available")
        )
    ).scalar_one()
    orders = (await conn.execute(text("select count(*)::int from orders where created_at >= :a"), {"a": day})).scalar_one()
    now = datetime.now(UTC)
    cams = (
        (
            await conn.execute(
                text(
                    "select c.name, c.enabled, c.health, c.last_heartbeat_at, c.mapping_checked_at, "
                    "coalesce((select array_agg(t.label order by t.label) from camera_zones z join dining_tables t on t.id = z.table_id "
                    "where z.camera_id = c.id), '{}') tables from cameras c where c.archived_at is null order by c.created_at"
                )
            )
        )
        .mappings()
        .all()
    )
    cameras = [dict(c) | {"status": vision.camera_status(c, now)} for c in cams]
    seen = await vision.table_views(conn)
    paid = set(
        (
            await conn.execute(
                text(
                    "select s.table_id from dining_sessions s join bills b on b.session_id = s.id where s.status = 'open' and b.status = 'paid'"
                )
            )
        ).scalars()
    )
    labels = dict((await conn.execute(text("select id, label from dining_tables where archived_at is null"))).all())
    empty = [
        {"label": labels[t], "age": (now - v["since"]).total_seconds()}
        for t, v in seen.items()
        if t in paid and t in labels and v["state"] == "vacant" and now - v["since"] >= vision.LOOKS_EMPTY_AFTER
    ]
    stock_out = (
        await conn.execute(
            text("select coalesce(array_agg(name order by name), '{}') from menu_items where archived_at is null and stock_out")
        )
    ).scalar_one()
    return {
        "tables": tables, "tasks": [dict(t) for t in tasks], "tickets": [dict(t) for t in tickets], "sales": sales, "unpaid": unpaid,
        "sold_out": list(sold_out), "orders": orders, "cameras": cameras, "looks_empty": sorted(empty, key=lambda e: e["label"]),
        "stock": await stock.alerts(conn), "stock_out": list(stock_out), "growth": await growth_facts(conn),
    }  # fmt: skip


async def growth_facts(conn) -> dict:
    """Customer & growth facts for the briefing, counted from records (members, rewards, takeaway, messages, feedback)."""
    q = lambda sql: conn.execute(text(sql))  # noqa: E731
    ready = (await q("select count(*) from dining_sessions where kind = 'takeaway' and pickup_state = 'ready'")).scalar_one()
    birthdays = (await q(
        "select count(*) total, count(*) filter (where coalesce((select granted from customer_consents k where k.customer_id = c.id order by k.created_at desc limit 1), false)) consented "
        "from customers c where c.deleted_at is null and c.birthday is not null and to_date(to_char(now(), 'YYYY') || '-' || c.birthday, 'YYYY-MM-DD') between current_date + 1 and current_date + 7"
    )).one()  # fmt: skip
    welcome = (
        await q(
            "select count(*) from customer_rewards r join offers o on o.id = r.offer_id where r.status = 'available' and r.valid_until > now() and o.audience = 'new'"
        )
    ).scalar_one()
    ch = (await q("select provider, status from communication_channels")).first()
    queued = (await q("select count(*) from message_deliveries where status = 'queued'")).scalar_one()
    complaints = (await q("select count(*) from feedback where complaint and resolved_at is null")).scalar_one()
    return {"takeaway_ready": ready, "birthdays": birthdays.total, "birthdays_consented": birthdays.consented, "unused_welcome": welcome,
            "channel_ok": bool(ch and ch.status == "connected"), "queued": queued, "complaints": complaints}  # fmt: skip


def growth_lines(f: dict) -> list[dict]:
    g = f.get("growth") or {}
    out = []
    if g.get("takeaway_ready"):
        out.append(
            line(
                "attention",
                f"{_n(g['takeaway_ready'], 'takeaway order')} {'is' if g['takeaway_ready'] == 1 else 'are'} ready for collection.",
                "Takeaway",
                "/app/takeaway",
            )
        )
    if g.get("queued") and not g.get("channel_ok"):
        out.append(
            line(
                "attention",
                f"The WhatsApp connection is unavailable; {_n(g['queued'], 'eligible message')} {'is' if g['queued'] == 1 else 'are'} queued.",
                "Messages",
                "/app/growth?tab=messages",
            )
        )
    if g.get("complaints"):
        out.append(
            line(
                "attention",
                f"{_n(g['complaints'], 'complaint')} from guest feedback still need{'s' if g['complaints'] == 1 else ''} a follow-up.",
                "Feedback",
                "/app/growth?tab=feedback",
            )
        )
    if g.get("birthdays"):
        out.append(
            line(
                "normal",
                f"{_n(g['birthdays'], 'registered customer')} {'has a birthday' if g['birthdays'] == 1 else 'have birthdays'} next week; {g['birthdays_consented']} {'has' if g['birthdays_consented'] == 1 else 'have'} promotional WhatsApp consent.",
                "Customers",
                "/app/customers?segment=birthday",
            )
        )
    if g.get("unused_welcome"):
        out.append(
            line(
                "normal",
                f"{_n(g['unused_welcome'], 'welcome reward')} {'is' if g['unused_welcome'] == 1 else 'are'} unused.",
                "Offers",
                "/app/offers",
            )
        )
    return out


def _qty(q, unit: str) -> str:
    """Stock is kept in grams, millilitres and pieces; people read kilograms and litres."""
    q = float(q)
    if unit == "pc":
        return f"{q:g}"
    big = {"g": "kg", "ml": "L"}[unit]
    return f"{q / 1000:.3g} {big}" if abs(q) >= 1000 else f"{q:g} {unit}"


def stock_lines(f: dict) -> list[dict]:
    out, src, link = [], "Inventory", "/app/inventory"
    gone = [a["name"] for a in f["stock"] if a["state"] == "out"]
    if gone or f["stock_out"]:
        text_ = f"Out of stock: {', '.join(gone[:6])}." if gone else "Some ingredients can't cover another serving."
        if f["stock_out"]:
            text_ += f" Off the menu because of it: {', '.join(f['stock_out'][:6])}{' and more' if len(f['stock_out']) > 6 else ''}."
        out.append(line("attention", text_, src, link))
    wrong = [a["name"] for a in f["stock"] if a["state"] == "recount"]
    if wrong:
        out.append(
            line(
                "attention",
                f"The stock figure for {', '.join(wrong[:6])} has gone below zero, so the last count was off. Count the shelf to correct it.",
                src,
                link,
            )
        )
    low = [f"{a['name']} ({_qty(a['on_hand'], a['unit'])} left)" for a in f["stock"] if a["state"] == "low"]
    if low:
        out.append(line("normal", f"Running low: {', '.join(low[:6])}{' and more' if len(low) > 6 else ''}.", src, link))
    return out


def line(level: str, text_: str, source: str, link: str | None = None) -> dict:
    return {"level": level, "text": text_, "source": source, "link": link}


def waiting_lines(f: dict) -> list[dict]:
    out = []
    for t in f["tasks"]:
        if t["kind"] == "clean":
            continue
        who = t["who"] or "the floor team"
        if t["source"] == "camera":
            asked = (
                f"The camera sees guests at table {t['label']} and nobody has opened the table yet"
                if t["kind"] == "greet"
                else f"The camera saw what looks like a raised hand at table {t['label']} {_mins(t['age'])} ago"
            )
        else:
            asked = f"Table {t['label']} asked for {KIND[t['kind']]} {_mins(t['age'])} ago"
        if t["status"] == "open":
            level = "critical" if t["escalation_level"] >= 2 else "attention"
            stage = ["sent to " + who, "reminder sent to " + who, "passed to the backup", "passed to the captain"][t["escalation_level"]]
            out.append(
                line(
                    level,
                    f"{asked}. Task {stage}; nobody has taken it yet.",
                    "Camera" if t["source"] == "camera" else "Floor tasks",
                    "/app/live",
                )
            )
        else:
            out.append(
                line(
                    "normal",
                    f"{asked}. {who} took it and hasn't marked it done yet.",
                    "Camera" if t["source"] == "camera" else "Floor tasks",
                    "/app/live",
                )
            )
    return out


def kitchen_lines(f: dict) -> list[dict]:
    late = [t for t in f["tickets"] if t["age"] > t["target"] * 60]
    out = [
        line("critical" if t["age"] > t["target"] * 90 else "attention",
             f"Order #{t['number']} for {t['label'] if t['label'].startswith('Takeaway') else 'table ' + t['label']} has been in the kitchen {_mins(t['age'])}, past its {t['target']} minute target.", "Kitchen display", "/kds")
        for t in late
    ]  # fmt: skip
    cooking = sum(t["dishes"] for t in f["tickets"])
    if cooking and not late:
        out.append(
            line(
                "normal",
                f"The kitchen is working on {_n(cooking, 'dish', 'dishes')} across {_n(len(f['tickets']), 'order')}, all within target.",
                "Kitchen display",
                "/kds",
            )
        )
    return out


def money_lines(f: dict) -> list[dict]:
    s, u = f["sales"], f["unpaid"]
    out = []
    if u.n:
        level = "attention" if (u.oldest or 0) > 900 else "normal"
        out.append(
            line(level, f"{_n(u.n, 'bill')} issued and not fully paid yet, {_rupees(u.owed)} outstanding.", "Billing", "/app/billing")
        )
    if s["sales_paise"] or f["orders"]:
        by = ", ".join(f"{METHOD[k]} {_rupees(v['amount_paise'])}" for k, v in s["by_method"].items() if v["amount_paise"])
        out.append(
            line(
                "normal",
                f"Recorded sales today: {_rupees(s['sales_paise'])} from {_n(f['orders'], 'order')}" + (f" ({by})." if by else "."),
                "Payments",
                "/app/reports",
            )
        )
    return out


def camera_lines(f: dict) -> list[dict]:
    cams = f["cameras"]
    if not cams:
        return [
            line(
                "normal",
                "No cameras are connected, so nothing here comes from video. Everything above is from what guests and staff did in the app.",
                "System",
                "/app/cameras",
            )
        ]
    out = []
    for c in cams:
        tables = ", ".join(c["tables"][:6]) + (" and more" if len(c["tables"]) > 6 else "")
        cover = f" Its tables ({tables}) show as unknown, not empty." if c["tables"] else ""
        if c["status"] == "offline":
            out.append(
                line(
                    "attention",
                    f"Camera {c['name']} stopped reporting {_mins((datetime.now(UTC) - c['last_heartbeat_at']).total_seconds())} ago.{cover} "
                    "QR and waiter calls still work.",
                    "Camera health",
                    "/app/cameras",
                )
            )
        elif c["status"] in ("frozen", "dark", "unreachable"):
            what = {
                "frozen": "is showing a frozen picture",
                "dark": "is showing a black picture",
                "unreachable": "can't be reached by the worker",
            }
            out.append(line("attention", f"Camera {c['name']} {what[c['status']]}.{cover}", "Camera health", "/app/cameras"))
        elif c["status"] in ("ok", "degraded") and c["tables"] and c["mapping_checked_at"] is None:
            out.append(
                line(
                    "normal",
                    f"Camera {c['name']} is connected, but its table areas haven't been confirmed, so it isn't raising tasks yet.",
                    "Camera setup",
                    "/app/cameras",
                )
            )
    for e in f["looks_empty"]:
        out.append(
            line(
                "normal",
                f"Table {e['label']} has paid and the camera has seen it empty for {_mins(e['age'])}. Close it once someone has checked.",
                "Camera",
                "/app/live",
            )
        )
    live_cams = [c for c in cams if c["status"] in ("ok", "degraded") and c["mapping_checked_at"] is not None]
    covered = sum(len(c["tables"]) for c in live_cams)
    out.append(
        line(
            "normal",
            f"{_n(len(live_cams), 'camera')} of {len(cams)} live, covering {covered} of {_n(f['tables'].total, 'table')}. "
            "Camera readings are estimates; staff confirm what actually happened.",
            "Camera health",
            "/app/cameras",
        )
    )
    return out


def briefing_lines(f: dict) -> list[dict]:
    t = f["tables"]
    out = waiting_lines(f) + kitchen_lines(f) + growth_lines(f)
    resets = sum(1 for x in f["tasks"] if x["kind"] == "clean")
    if resets:
        out.append(line("normal", f"{_n(resets, 'table')} waiting to be cleared and reset.", "Floor tasks", "/app/live"))
    out += money_lines(f)
    out.append(line("normal", f"{t.occupied} of {_n(t.total, 'table')} occupied.", "Dining sessions", "/app/live"))
    if f["sold_out"]:
        out.append(
            line(
                "normal",
                f"Marked sold out: {', '.join(f['sold_out'][:6])}{' and more' if len(f['sold_out']) > 6 else ''}.",
                "Menu",
                "/app/menu",
            )
        )
    out += stock_lines(f)
    out += camera_lines(f)
    order = {"critical": 0, "attention": 1, "normal": 2}
    return sorted(out, key=lambda x: order[x["level"]])


@router.get("/briefing")
async def briefing(p: Principal = Depends(current_principal)):
    tid = p.require_role(*live.LEADS)
    async with tx(tid, p.user_id) as conn:
        f = await facts(conn)
    lines = briefing_lines(f)
    urgent = sum(1 for x in lines if x["level"] != "normal")
    if f["tables"].total == 0:
        headline = "Add your tables and publish a menu to start service."
    elif urgent:
        headline = f"{_n(urgent, 'thing')} need{'s' if urgent == 1 else ''} attention right now."
    elif f["tables"].occupied:
        headline = "Service is running smoothly."
    else:
        headline = "The floor is quiet. Nothing is waiting."
    return {"headline": headline, "lines": lines, "generated_at": datetime.now(UTC), "now": datetime.now(UTC)}


TIMELINE_SQL = """
select * from (
  select e.at, case e.event when 'created' then 'task_created' else e.event end kind, t.kind detail, dt.label table_label,
         coalesce(pr.full_name, '') who, null::int amount, t.source note
  from task_events e join tasks t on t.id = e.task_id join dining_tables dt on dt.id = t.table_id left join profiles pr on pr.user_id = e.actor
  union all
  select o.created_at, 'order', o.source, coalesce(dt.label, 'Takeaway ' || ss.pickup_code), coalesce(pr.full_name, ''), o.total_paise, '#' || o.number
  from orders o left join dining_tables dt on dt.id = o.table_id join dining_sessions ss on ss.id = o.session_id left join profiles pr on pr.user_id = o.created_by
  union all
  select p.confirmed_at, 'payment', p.method, coalesce(dt.label, 'Takeaway ' || ss.pickup_code), coalesce(pr.full_name, ''), p.amount_paise + p.tip_paise, null
  from payments p join bills b on b.id = p.bill_id left join dining_tables dt on dt.id = b.table_id join dining_sessions ss on ss.id = b.session_id left join profiles pr on pr.user_id = p.created_by
  where p.status = 'succeeded'
  union all
  select r.created_at, 'refund', p.method, coalesce(dt.label, 'Takeaway ' || ss.pickup_code), coalesce(pr.full_name, ''), r.amount_paise + r.tip_paise, r.reason
  from refunds r join payments p on p.id = r.payment_id join bills b on b.id = p.bill_id left join dining_tables dt on dt.id = b.table_id join dining_sessions ss on ss.id = b.session_id
  left join profiles pr on pr.user_id = r.created_by
  union all
  select a.at, a.action, null, dt.label, coalesce(pr.full_name, ''), (a.meta->>'balance_paise')::int, a.meta->>'reason'
  from audit_log a join dining_sessions s on s.id::text = a.target join dining_tables dt on dt.id = s.table_id
  left join profiles pr on pr.user_id = a.actor_user_id where a.action in ('session.closed', 'session.closed_unpaid')
  union all
  select a.at, a.action, a.target, null, coalesce(pr.full_name, ''), null, a.meta->>'reason'
  from audit_log a left join profiles pr on pr.user_id = a.actor_user_id where a.action = 'order.item_cancelled'
) x where at > now() - interval '24 hours' order by at desc limit 80
"""


def describe(r) -> tuple[str, str]:
    """(level, sentence) for one recorded event."""
    label = r["table_label"] or ""
    takeaway = label.startswith("Takeaway")
    table, place, who, k = (
        (label if takeaway else f"Table {label}"),
        (label if takeaway else f"table {label}"),
        r["who"] or "Someone",
        r["kind"],
    )
    if k == "task_created":
        if r["note"] == "camera":
            seen = "guests seated at a table nobody has opened" if r["detail"] == "greet" else "what looks like a raised hand"
            return "normal", f"{table}: the camera saw {seen}. Task created."
        return "normal", f"{table} needs {KIND.get(r['detail'], 'help')}. Task created."
    if k == "reminded":
        return "attention", f"{table}: no answer after 30 seconds. Reminder sent."
    if k == "escalated_backup":
        return "attention", f"{table}: no answer after 60 seconds. Passed to the backup waiter."
    if k == "escalated_captain":
        return "critical", f"{table}: no answer after 2 minutes. Passed to the captain."
    if k == "acked":
        return "normal", f"{who} took the task at {place}."
    if k == "done":
        return "normal", f"{who} marked the task at {place} done."
    if k == "order":
        return (
            "normal",
            f"Order {r['note']} placed at {place} ({'guest phone' if r['detail'] == 'guest' else who}), {_rupees(r['amount'])}.",
        )
    if k == "payment":
        return "normal", f"{table} paid {_rupees(r['amount'])} {HOW[r['detail']]}."
    if k == "refund":
        return "attention", f"{who} refunded {_rupees(r['amount'])} at {place}: {r['note']}."
    if k == "session.closed_unpaid":
        return "critical", f"{who} closed {place} with {_rupees(r['amount'] or 0)} unpaid: {r['note']}."
    if k == "session.closed":
        return "normal", f"{who} closed {place}."
    if k == "order.item_cancelled":
        return "attention", f"{who} cancelled {r['detail']}: {r['note']}."
    return "normal", k


@router.get("/timeline")
async def timeline(p: Principal = Depends(current_principal)):
    tid = p.require_role(*live.LEADS)
    async with tx(tid, p.user_id) as conn:
        rows = (await conn.execute(text(TIMELINE_SQL))).mappings().all()
    out = []
    closed_unpaid = {(r["at"], r["table_label"]) for r in rows if r["kind"] == "session.closed_unpaid"}
    for r in rows:
        if r["kind"] == "cancelled" or (
            r["kind"] == "session.closed"
            and any(t == r["table_label"] and abs((a - r["at"]).total_seconds()) < 2 for a, t in closed_unpaid)
        ):
            continue
        level, sentence = describe(r)
        out.append({"at": r["at"], "level": level, "text": sentence})
    return {"events": out, "now": datetime.now(UTC)}


@router.post("/ask")
async def ask(body: AskIn, p: Principal = Depends(current_principal)):
    """Fixed, read-only questions answered from records. No free-form queries, no model."""
    tid = p.require_role(*live.LEADS)
    async with tx(tid, p.user_id) as conn:
        f = await facts(conn)
    q = body.question
    if q == "attention":
        lines = [x for x in briefing_lines(f) if x["level"] != "normal"] or [
            line("normal", "Nothing needs attention right now.", "Floor tasks")
        ]
    elif q == "sales":
        lines = money_lines(f) or [line("normal", "No sales recorded yet today.", "Payments", "/app/reports")]
    elif q == "waiting":
        lines = waiting_lines(f) or [line("normal", "No table is waiting for anything.", "Floor tasks", "/app/live")]
    elif q == "kitchen":
        lines = kitchen_lines(f) or [line("normal", "The kitchen has no open tickets.", "Kitchen display", "/kds")]
    elif q in ("bookings", "duty", "incidents"):
        async with tx(tid, p.user_id) as conn:
            lines = await extra_lines(conn, q)
    else:
        by: dict[str, list] = {}
        for t in f["tasks"]:
            by.setdefault(t["who"] or "Unassigned (whole floor)", []).append(t)
        lines = [
            line(
                "normal",
                f"{who}: {_n(len(ts), 'open task')} ({', '.join('table ' + t['label'] for t in ts[:5])}).",
                "Floor tasks",
                "/app/live",
            )
            for who, ts in by.items()
        ] or [line("normal", "Nobody has an open task.", "Floor tasks", "/app/live")]
    return {"question": q, "lines": lines, "generated_at": datetime.now(UTC)}


async def extra_lines(conn, q: str) -> list[dict]:
    """Bookings and the waiting list today, who is on duty, open incidents: each from its own records."""
    if q == "bookings":
        tz = (await conn.execute(text("select timezone from outlets where archived_at is null order by created_at limit 1"))).scalar_one()
        rows = (
            await conn.execute(
                text(
                    "select name, party_size, starts_at, status from reservations where kind = 'booking' and status = 'booked' "
                    "and (starts_at at time zone :tz)::date = (now() at time zone :tz)::date and starts_at > now() - interval '1 hour' order by starts_at limit 8"
                ),
                {"tz": tz},
            )
        ).all()
        waiting = (
            await conn.execute(
                text("select count(*), coalesce(sum(party_size), 0) from reservations where status in ('waiting', 'notified')")
            )
        ).one()
        out = [
            line(
                "normal",
                f"{r.name}, {_n(r.party_size, 'guest')} at {r.starts_at.astimezone(ZoneInfo(tz)).strftime('%I:%M %p').lstrip('0')}.",
                "Reception",
                "/app/reception",
            )
            for r in rows
        ]
        out = out or [line("normal", "No more bookings today.", "Reception", "/app/reception")]
        if waiting[0]:
            out.insert(
                0,
                line(
                    "attention",
                    f"{_n(waiting[0], 'party', 'parties')} ({_n(waiting[1], 'guest')}) waiting at the door.",
                    "Reception",
                    "/app/reception",
                ),
            )
        return out
    if q == "duty":
        rows = (
            await conn.execute(
                text(
                    "select coalesce(p.full_name, '') name, m.role, m.availability from tenant_memberships m left join profiles p on p.user_id = m.user_id "
                    "where m.status = 'active' and m.role <> 'owner' order by m.availability, m.role"
                )
            )
        ).all()
        label = {"on_duty": "on duty", "on_break": "on a break", "off": "off"}
        groups: dict[str, list[str]] = {}
        for r in rows:
            groups.setdefault(r.availability, []).append(r.name or r.role)
        return [
            line("normal" if k == "on_duty" else "attention", f"{label[k].capitalize()}: {', '.join(v)}.", "Staff", "/app/staff")
            for k, v in groups.items()
        ] or [line("normal", "No staff have joined yet.", "Staff", "/app/staff")]
    rows = (
        await conn.execute(text("select title, severity, created_at from incidents where status = 'open' order by created_at desc limit 8"))
    ).all()
    return [
        line("critical" if r.severity == "high" else "attention", f"Open incident: {r.title}.", "Incidents", "/app/incidents") for r in rows
    ] or [line("normal", "No open incidents.", "Incidents", "/app/incidents")]
