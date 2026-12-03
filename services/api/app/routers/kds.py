"""Kitchen display: tickets per station, start and ready."""

import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends
from sqlalchemy import text

from .. import live
from ..db import tx
from ..deps import Principal, current_principal
from ..errors import ApiError
from ..events import emit
from ..schemas import AdvanceIn
from . import takeaway

router = APIRouter(prefix="/api/v1/kds", tags=["kitchen"])


async def kds_payload(conn, station: uuid.UUID | None) -> dict:
    stations = (await conn.execute(text("select id, name from stations where archived_at is null order by sort, name"))).mappings().all()
    rows = (
        (
            await conn.execute(
                text(
                    "select oi.id, oi.order_id, oi.name, oi.diet, oi.qty, oi.modifiers, oi.note, oi.status, oi.station_id, oi.station_name, "
                    "oi.prep_minutes, oi.queued_at, oi.started_at, oi.ready_at, o.number, o.note order_note, o.allergy_note, o.created_at, "
                    "o.source, coalesce(t.label, 'Takeaway ' || ss.pickup_code) table_label, ss.kind, ss.contact_name, ss.pickup_at from order_items oi join orders o on o.id = oi.order_id "
                    "left join dining_tables t on t.id = o.table_id join dining_sessions ss on ss.id = o.session_id "
                    "where oi.status in ('queued', 'preparing', 'ready') and (ss.kind = 'dine_in' or ss.pickup_state in ('placed', 'accepted', 'ready')) "
                    "order by o.created_at, o.number, oi.name"
                )
            )
        )
        .mappings()
        .all()
    )
    counts: dict[str, int] = {}
    tickets: dict[uuid.UUID, dict] = {}
    for r in rows:
        if r["status"] != "ready":
            counts[str(r["station_id"])] = counts.get(str(r["station_id"]), 0) + 1
        if station is not None and r["station_id"] != station:
            continue
        tk = tickets.setdefault(
            r["order_id"],
            {
                "order_id": r["order_id"],
                "number": r["number"],
                "table_label": r["table_label"],
                "takeaway": r["kind"] == "takeaway",
                "contact_name": r["contact_name"],
                "pickup_at": r["pickup_at"],
                "source": r["source"],
                "note": r["order_note"],
                "allergy_note": r["allergy_note"],
                "created_at": r["created_at"],
                "items": [],
            },
        )
        tk["items"].append(
            {
                k: r[k]
                for k in (
                    "id",
                    "name",
                    "diet",
                    "qty",
                    "modifiers",
                    "note",
                    "status",
                    "station_name",
                    "prep_minutes",
                    "started_at",
                    "ready_at",
                )
            }
        )
    out = []
    for tk in tickets.values():
        states = {i["status"] for i in tk["items"]}
        tk["status"] = "ready" if states == {"ready"} else "preparing" if "preparing" in states or "ready" in states else "new"
        tk["prep_minutes"] = max(i["prep_minutes"] for i in tk["items"])
        out.append(tk)
    return {
        "stations": [dict(s) | {"open": counts.get(str(s["id"]), 0)} for s in stations],
        "unassigned": counts.get("None", 0),
        "open": sum(counts.values()),
        "tickets": out,
        "now": datetime.now(UTC),
    }


@router.get("/tickets")
async def tickets(station: uuid.UUID | None = None, p: Principal = Depends(current_principal)):
    tid = p.require_role(*live.KITCHEN)
    async with tx(tid, p.user_id) as conn:
        return await kds_payload(conn, station)


async def _advance(conn, tid: uuid.UUID, where: str, params: dict, to: str) -> None:
    """Move kitchen lines forward, and call a waiter once a station has finished its part of an order."""
    if to == "preparing":
        sql = f"update order_items oi set status = 'preparing', started_at = now() where {where} and oi.status = 'queued' returning oi.order_id, oi.station_id"  # noqa: S608
    else:
        sql = (
            "update order_items oi set status = 'ready', ready_at = now(), started_at = coalesce(oi.started_at, now()) "  # noqa: S608
            f"where {where} and oi.status in ('queued', 'preparing') returning oi.order_id, oi.station_id"
        )
    moved = (await conn.execute(text(sql), params)).all()
    if not moved:
        raise ApiError(409, "nothing_to_do", "That's already been done.")
    order_ids = {m.order_id for m in moved}
    for oid in order_ids:
        o = (await conn.execute(text("select session_id, table_id, outlet_id, number from orders where id = :o"), {"o": oid})).one()
        if to == "ready" and o.table_id is None:
            await takeaway.kitchen_finished(conn, tid, o.session_id)  # no waiter to call: it's ready to collect
        elif to == "ready":
            for st in {m.station_id for m in moved if m.order_id == oid}:
                left = (
                    await conn.execute(
                        text(
                            "select count(*) from order_items where order_id = :o and station_id is not distinct from cast(:st as uuid) "
                            "and status in ('queued', 'preparing')"
                        ),
                        {"o": oid, "st": st},
                    )
                ).scalar_one()
                waiting = (
                    await conn.execute(
                        text("select 1 from tasks where order_id = :o and kind = 'serve' and status in ('open', 'acked')"), {"o": oid}
                    )
                ).first()
                if left == 0 and waiting is None:
                    await live.create_task(
                        conn,
                        tid,
                        o.outlet_id,
                        o.table_id,
                        "serve",
                        "kitchen",
                        session_id=o.session_id,
                        order_id=oid,
                        note=f"Order #{o.number} is ready",
                    )
        await emit(conn, tid, "kitchen", o.session_id)


@router.post("/items/{item_id}")
async def advance_item(item_id: uuid.UUID, body: AdvanceIn, p: Principal = Depends(current_principal)):
    tid = p.require_role(*live.KITCHEN)
    async with tx(tid, p.user_id) as conn:
        await _advance(conn, tid, "oi.id = :id", {"id": item_id}, body.to)
        return await kds_payload(conn, body.station_id)


@router.post("/tickets/{order_id}")
async def advance_ticket(order_id: uuid.UUID, body: AdvanceIn, p: Principal = Depends(current_principal)):
    """Bump a whole ticket (this station's lines, or every line when no station is given)."""
    tid = p.require_role(*live.KITCHEN)
    async with tx(tid, p.user_id) as conn:
        await _advance(
            conn,
            tid,
            "oi.order_id = :o and (cast(:st as uuid) is null or oi.station_id = cast(:st as uuid))",
            {"o": order_id, "st": body.station_id},
            body.to,
        )
        return await kds_payload(conn, body.station_id)
