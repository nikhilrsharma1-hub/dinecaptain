"""Incidents log: anyone on the team records what went wrong; leads resolve it with what was done."""

import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends
from sqlalchemy import text

from .. import live
from ..audit import audit
from ..db import tx
from ..deps import Principal, current_principal
from ..errors import ApiError, not_found
from ..events import emit
from ..schemas import IncidentIn, IncidentResolveIn
from .floor import current_outlet

router = APIRouter(prefix="/api/v1/incidents", tags=["incidents"])
COLS = (
    "i.id, i.kind, i.severity, i.title, i.details, i.table_id, t.label table_label, i.status, i.resolution, i.created_at, i.resolved_at, "
    "coalesce(rp.full_name, '') reported_by_name, coalesce(rs.full_name, '') resolved_by_name"
)
LIST = (
    f"select {COLS} from incidents i left join dining_tables t on t.id = i.table_id "  # noqa: S608
    "left join profiles rp on rp.user_id = i.reported_by left join profiles rs on rs.user_id = i.resolved_by "
    "order by i.status = 'resolved', i.created_at desc limit 200"
)


async def payload(conn) -> dict:
    rows = (await conn.execute(text(LIST))).mappings().all()
    return {"incidents": [dict(r) for r in rows], "open": sum(r["status"] == "open" for r in rows), "now": datetime.now(UTC)}


@router.get("")
async def list_incidents(p: Principal = Depends(current_principal)):
    tid = p.require_role(*live.OPS, "chef")
    async with tx(tid, p.user_id) as conn:
        return await payload(conn)


@router.post("", status_code=201)
async def report(body: IncidentIn, p: Principal = Depends(current_principal)):
    tid = p.require_role(*live.OPS, "chef")
    async with tx(tid, p.user_id) as conn:
        outlet = await current_outlet(conn)
        if body.table_id and not (await conn.execute(text("select 1 from dining_tables where id = :t"), {"t": body.table_id})).first():
            raise ApiError(422, "validation_error", "That table doesn't exist.", {"table_id": "Choose a table."})
        iid = (
            await conn.execute(
                text(
                    "insert into incidents (tenant_id, outlet_id, kind, severity, title, details, table_id, reported_by) "
                    "values (:t, :o, :k, :s, :ti, :d, :tb, :u) returning id"
                ),
                {
                    "t": tid,
                    "o": outlet,
                    "k": body.kind,
                    "s": body.severity,
                    "ti": body.title,
                    "d": body.details,
                    "tb": body.table_id,
                    "u": p.user_id,
                },
            )
        ).scalar_one()
        await audit(conn, tid, p.user_id, "incident.reported", str(iid), {"kind": body.kind, "severity": body.severity})
        await emit(conn, tid, "incident", None)
        return await payload(conn) | {"id": iid}


@router.post("/{incident_id}/resolve")
async def resolve(incident_id: uuid.UUID, body: IncidentResolveIn, p: Principal = Depends(current_principal)):
    tid = p.require_role(*live.LEADS)
    async with tx(tid, p.user_id) as conn:
        r = await conn.execute(
            text(
                "update incidents set status = 'resolved', resolution = :r, resolved_by = :u, resolved_at = now() where id = :id and status = 'open'"
            ),
            {"r": body.resolution, "u": p.user_id, "id": incident_id},
        )
        if r.rowcount == 0:
            raise not_found("Open incident not found.")
        await audit(conn, tid, p.user_id, "incident.resolved", str(incident_id))
        await emit(conn, tid, "incident", None)
        return await payload(conn)
