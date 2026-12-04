"""The floor team's live view: tables, tasks, taking orders, closing tables."""

import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Request
from sqlalchemy import text

from .. import billing, live, stock, vision
from ..audit import audit
from ..db import tx
from ..deps import Principal, current_principal
from ..errors import ApiError, not_found
from ..events import emit, stream
from ..schemas import CancelItemIn, CloseIn, ReassignIn, StaffOrderIn
from .floor import TABLE_COLS, current_outlet

router = APIRouter(prefix="/api/v1/ops", tags=["ops"])

TASK_COLS = (
    "t.id, t.table_id, dt.label table_label, t.session_id, t.order_id, t.kind, t.source, t.confidence, t.note, t.status, t.escalation_level, "
    "t.created_at, t.acked_at, t.acked_by, coalesce(pr.full_name, '') acked_by_name"
)


def _visible(p: Principal) -> str:
    """Which live tasks this person should see. Leads see everything; a waiter sees what was routed to them."""
    if p.role in live.LEADS:
        return "true"
    if p.role == "waiter":
        return "(t.notify_users = '{}' or :me = any(t.notify_users))"
    if p.role == "cleaner":
        return "t.kind = 'clean'"
    return "t.kind = 'bill'"  # cashier


async def board_payload(conn, p: Principal) -> dict:
    sections = (
        (await conn.execute(text("select id, name from sections where archived_at is null order by sort, created_at"))).mappings().all()
    )
    tables = (
        (await conn.execute(text(f"select {TABLE_COLS} from dining_tables where archived_at is null and active order by label")))  # noqa: S608
        .mappings()
        .all()
    )
    sessions = (await conn.execute(text("select id, table_id, opened_at from dining_sessions where status = 'open'"))).mappings().all()
    orders = await live.orders_for(conn, [s["id"] for s in sessions])
    tasks = (
        (
            await conn.execute(
                text(
                    f"select {TASK_COLS} from tasks t join dining_tables dt on dt.id = t.table_id "  # noqa: S608
                    f"left join profiles pr on pr.user_id = t.acked_by where t.status in ('open', 'acked') and {_visible(p)} "
                    "order by t.created_at"
                ),
                {"me": p.user_id} if p.role == "waiter" else {},
            )
        )
        .mappings()
        .all()
    )
    # Every table's needs, whoever they were routed to: the floor map shows the truth for the whole room.
    needs = {
        r.table_id: r
        for r in (
            await conn.execute(
                text(
                    "select table_id, count(*) filter (where kind <> 'clean') calls, count(*) filter (where kind = 'clean') cleaning, "
                    "max(escalation_level) filter (where status = 'open') level from tasks where status in ('open', 'acked') group by table_id"
                )
            )
        ).all()
    }
    by_table = {s["table_id"]: s for s in sessions}
    seen = await vision.table_views(conn)
    now = datetime.now(UTC)
    out_tables = []
    for t in tables:
        s, n = by_table.get(t["id"]), needs.get(t["id"])
        t_orders = orders.get(s["id"], []) if s else []
        items = [i for o in t_orders for i in o["items"] if i["status"] != "cancelled"]
        state = "free"
        if n and n.calls:
            state = "attention"
        elif s:
            state = "ordered" if items else "seated"
        elif n and n.cleaning:
            state = "cleaning"
        bill = await billing.bill_view(conn, s["id"]) if s else None
        view = seen.get(t["id"])
        if view:
            # Paid, and the camera has seen nobody there for a while: suggest closing. A person still decides.
            view["looks_empty"] = bool(
                s and bill["status"] == "paid" and view["state"] == "vacant" and now - view["since"] >= vision.LOOKS_EMPTY_AFTER
            )
        out_tables.append(
            {
                **t,
                "state": state,
                "vision": view,
                "level": (n.level or 0) if n else 0,
                "session": {"id": s["id"], "opened_at": s["opened_at"], "orders": t_orders, "bill": bill} if s else None,
            }
        )
    team = []
    if p.role in live.LEADS:  # leads hand tasks over, so they see who is on duty
        team = [
            dict(r)
            for r in (
                await conn.execute(
                    text(
                        "select m.user_id, m.role, m.availability, coalesce(pr.full_name, '') full_name from tenant_memberships m "
                        "left join profiles pr on pr.user_id = m.user_id where m.status = 'active' and m.role in ('owner','manager','captain','waiter','cleaner','cashier') "
                        "order by m.availability <> 'on_duty', pr.full_name"
                    )
                )
            )
            .mappings()
            .all()
        ]
    me = (await conn.execute(text("select availability from tenant_memberships where user_id = :u"), {"u": p.user_id})).scalar()
    return {
        "sections": [dict(s) for s in sections],
        "tables": out_tables,
        "tasks": [dict(t) | {"mine": t["acked_by"] == p.user_id} for t in tasks],
        "team": team,
        "my_availability": me,
        "now": now,
    }


@router.get("/board")
async def board(p: Principal = Depends(current_principal)):
    tid = p.require_role(*live.OPS)
    async with tx(tid, p.user_id) as conn:
        return await board_payload(conn, p)


@router.get("/events")
async def events(request: Request, p: Principal = Depends(current_principal)):
    return stream(request, p.require_tenant())


@router.get("/menu")
async def menu(p: Principal = Depends(current_principal)):
    tid = p.require_role(*live.FLOOR)
    async with tx(tid, p.user_id) as conn:
        return await live.guest_menu(conn, await current_outlet(conn))


async def _table(conn, table_id: uuid.UUID):
    t = (
        await conn.execute(
            text("select id, outlet_id from dining_tables where id = :id and archived_at is null and active"), {"id": table_id}
        )
    ).first()
    if t is None:
        raise not_found("Table not found.")
    return t


@router.post("/tables/{table_id}/seat")
async def seat(table_id: uuid.UUID, p: Principal = Depends(current_principal)):
    """Mark a table occupied before anyone has ordered."""
    tid = p.require_role(*live.FLOOR)
    async with tx(tid, p.user_id) as conn:
        t = await _table(conn, table_id)
        await live.mark_reset(conn, tid, t.id, p.user_id)  # seating guests means the table was ready
        await live.open_session(conn, tid, t.outlet_id, t.id)
        return await board_payload(conn, p)


@router.post("/orders", status_code=201)
async def take_order(body: StaffOrderIn, p: Principal = Depends(current_principal)):
    """A waiter taking the order at the table. Opens the table if it was free."""
    tid = p.require_role(*live.FLOOR)
    async with tx(tid, p.user_id) as conn:
        t = await _table(conn, body.table_id)
        session_id, _ = await live.open_session(conn, tid, t.outlet_id, t.id)
        await live.place_order(conn, tid, t.outlet_id, session_id, t.id, "staff", p.user_id, body)
        return await board_payload(conn, p)


async def _task(conn, p: Principal, task_id: uuid.UUID):
    t = (
        await conn.execute(
            text(
                "select t.id, t.kind, t.status, t.order_id, t.session_id from tasks t "  # noqa: S608
                f"where t.id = :id and {_visible(p)} for update"
            ),
            {"id": task_id} | ({"me": p.user_id} if p.role == "waiter" else {}),
        )
    ).first()
    if t is None:
        raise not_found("Task not found.")
    if t.status not in ("open", "acked"):
        raise ApiError(409, "task_closed", "Someone has already dealt with this.")
    return t


@router.post("/tasks/{task_id}/ack")
async def ack(task_id: uuid.UUID, p: Principal = Depends(current_principal)):
    """ "I'm on it": stops the escalation and shows everyone who took it."""
    tid = p.require_role(*live.OPS)
    async with tx(tid, p.user_id) as conn:
        t = await _task(conn, p, task_id)
        if t.status == "acked":
            raise ApiError(409, "task_taken", "Someone else has already taken this.")
        await conn.execute(
            text("update tasks set status = 'acked', acked_at = now(), acked_by = :u where id = :id"), {"u": p.user_id, "id": t.id}
        )
        await live.task_event(conn, tid, t.id, "acked", p.user_id)
        await emit(conn, tid, "task", t.session_id)
        return await board_payload(conn, p)


@router.post("/tasks/{task_id}/done")
async def done(task_id: uuid.UUID, p: Principal = Depends(current_principal)):
    tid = p.require_role(*live.OPS)
    async with tx(tid, p.user_id) as conn:
        t = await _task(conn, p, task_id)
        await conn.execute(
            text(
                "update tasks set status = 'done', done_at = now(), done_by = :u, acked_at = coalesce(acked_at, now()), "
                "acked_by = coalesce(acked_by, :u) where id = :id"
            ),
            {"u": p.user_id, "id": t.id},
        )
        if t.kind == "serve" and t.order_id:
            # Carrying the food to the table is what marks it served.
            await conn.execute(
                text("update order_items set status = 'served', served_at = now() where order_id = :o and status = 'ready'"),
                {"o": t.order_id},
            )
        await live.task_event(conn, tid, t.id, "done", p.user_id)
        await emit(conn, tid, "task", t.session_id)
        return await board_payload(conn, p)


@router.post("/tasks/{task_id}/reassign")
async def reassign(task_id: uuid.UUID, body: ReassignIn, p: Principal = Depends(current_principal)):
    """Hand a task to someone else (a lead's call), e.g. at a shift change or when a waiter is busy."""
    tid = p.require_role(*live.LEADS)
    async with tx(tid, p.user_id) as conn:
        t = await _task(conn, p, task_id)
        ok = (
            await conn.execute(
                text(
                    "select 1 from tenant_memberships where user_id = :u and status = 'active' and role in ('owner','manager','captain','waiter','cleaner','cashier')"
                ),
                {"u": body.user_id},
            )
        ).first()
        if ok is None:
            raise not_found("Staff member not found.")
        await conn.execute(
            text(
                "update tasks set primary_user = :u, notify_users = array[:u]::uuid[], acked_at = null, acked_by = null, status = 'open' where id = :id"
            ),
            {"u": body.user_id, "id": t.id},
        )
        await live.task_event(conn, tid, t.id, "reassigned", p.user_id)
        info = (await conn.execute(text("select table_id, kind from tasks where id = :id"), {"id": t.id})).first()
        await live._push_task(conn, tid, info.table_id, info.kind, [body.user_id], f"task-{t.id}", prefix="Handed to you: ")
        await emit(conn, tid, "task", t.session_id)
        return await board_payload(conn, p)


@router.post("/items/{item_id}/cancel")
async def cancel_item(item_id: uuid.UUID, body: CancelItemIn, p: Principal = Depends(current_principal)):
    """Take a dish off an order before it's cooked. Leads only, with a reason, and audited."""
    tid = p.require_role(*live.LEADS)
    async with tx(tid, p.user_id) as conn:
        r = (
            await conn.execute(
                text(
                    "with was as (select id, status from order_items where id = :id for update) "
                    "update order_items oi set status = 'cancelled', cancelled_at = now(), cancel_reason = :r from orders o, was "
                    "where oi.id = was.id and o.id = oi.order_id and was.status in ('queued', 'preparing') "
                    "returning oi.name, o.session_id, o.number, was.status as was"
                ),
                {"r": body.reason, "id": item_id},
            )
        ).first()
        if r is None:
            raise ApiError(409, "too_late", "This dish is already cooked or served, so it can't be cancelled here.")
        if r.was == "queued":  # the kitchen hadn't started, so nothing was used
            await stock.give_back(conn, tid, item_id, p.user_id)
        await audit(conn, tid, p.user_id, "order.item_cancelled", r.name, {"order": r.number, "reason": body.reason})
        await emit(conn, tid, "order", r.session_id)
        return await board_payload(conn, p)


@router.post("/sessions/{session_id}/close")
async def close(session_id: uuid.UUID, body: CloseIn | None = None, p: Principal = Depends(current_principal)):
    """Free the table once the guests have left. Paid tables: anyone on the floor. Unpaid: a lead, with a reason."""
    tid = p.require_role(*live.FLOOR, "cashier")
    async with tx(tid, p.user_id) as conn:
        await live.close_session(conn, tid, session_id, p.user_id, p.role, body.reason if body else "")
        await audit(conn, tid, p.user_id, "session.closed", str(session_id))
        return await board_payload(conn, p)
