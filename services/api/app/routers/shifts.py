import uuid
from datetime import time

from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from ..audit import audit
from ..db import tx
from ..deps import MANAGERS, Principal, current_principal
from ..errors import ApiError, not_found
from ..schemas import AssignmentsIn, ShiftIn
from .floor import current_outlet, dup

router = APIRouter(prefix="/api/v1", tags=["shifts"])

# Who may hold each duty. A captain or manager can cover a waiter's duty, not the other way round.
ELIGIBLE = {"primary": ("waiter", "captain"), "backup": ("waiter", "captain"), "captain": ("captain", "manager", "owner")}


async def shifts_payload(conn) -> dict:
    shifts = (await conn.execute(text(
        "select id, name, to_char(start_time, 'HH24:MI') start_time, to_char(end_time, 'HH24:MI') end_time, days "
        "from shifts where archived_at is null order by start_time, name"))).mappings().all()  # fmt: skip
    rows = (await conn.execute(text("select shift_id, section_id, duty, user_id from section_assignments"))).mappings().all()
    return {"shifts": [dict(s) for s in shifts], "assignments": [dict(r) for r in rows]}


@router.get("/shifts")
async def list_shifts(p: Principal = Depends(current_principal)):
    async with tx(p.require_tenant(), p.user_id) as conn:
        return await shifts_payload(conn)


def _vals(body: ShiftIn) -> dict:
    return {"n": body.name, "s": time.fromisoformat(body.start_time), "e": time.fromisoformat(body.end_time), "d": body.days}


@router.post("/shifts", status_code=201)
async def create_shift(body: ShiftIn, p: Principal = Depends(current_principal)):
    tid = p.require_role(*MANAGERS)
    if body.start_time == body.end_time:
        raise dup("end_time", "End time must differ from the start time.")
    try:
        async with tx(tid, p.user_id) as conn:
            await conn.execute(text(
                "insert into shifts (tenant_id, outlet_id, name, start_time, end_time, days) values (:t, :o, :n, :s, :e, :d)"),
                _vals(body) | {"t": tid, "o": await current_outlet(conn)})  # fmt: skip
            await audit(conn, tid, p.user_id, "shift.created", body.name)
            return await shifts_payload(conn)
    except IntegrityError:
        raise dup("name", "You already have a shift with this name.") from None


@router.put("/shifts/{shift_id}")
async def update_shift(shift_id: uuid.UUID, body: ShiftIn, p: Principal = Depends(current_principal)):
    tid = p.require_role(*MANAGERS)
    if body.start_time == body.end_time:
        raise dup("end_time", "End time must differ from the start time.")
    try:
        async with tx(tid, p.user_id) as conn:
            r = await conn.execute(text(
                "update shifts set name = :n, start_time = :s, end_time = :e, days = :d where id = :id and archived_at is null"),
                _vals(body) | {"id": shift_id})  # fmt: skip
            if r.rowcount == 0:
                raise not_found("Shift not found.")
            return await shifts_payload(conn)
    except IntegrityError:
        raise dup("name", "You already have a shift with this name.") from None


@router.delete("/shifts/{shift_id}")
async def delete_shift(shift_id: uuid.UUID, p: Principal = Depends(current_principal)):
    tid = p.require_role(*MANAGERS)
    async with tx(tid, p.user_id) as conn:
        r = await conn.execute(text("update shifts set archived_at = now() where id = :id and archived_at is null"), {"id": shift_id})
        if r.rowcount == 0:
            raise not_found("Shift not found.")
        await conn.execute(text("delete from section_assignments where shift_id = :id"), {"id": shift_id})
        await audit(conn, tid, p.user_id, "shift.archived", str(shift_id))
        return await shifts_payload(conn)


@router.put("/shifts/{shift_id}/assignments")
async def set_assignments(shift_id: uuid.UUID, body: AssignmentsIn, p: Principal = Depends(current_principal)):
    """Set or clear who covers each section in this shift. Changes are audited."""
    tid = p.require_role(*MANAGERS)
    async with tx(tid, p.user_id) as conn:
        if not (await conn.execute(text("select 1 from shifts where id = :id and archived_at is null"), {"id": shift_id})).first():
            raise not_found("Shift not found.")
        roles = {
            r.user_id: r.role
            for r in (await conn.execute(text("select user_id, role from tenant_memberships where status = 'active'"))).all()
        }
        sections = {r.id for r in (await conn.execute(text("select id from sections where archived_at is null"))).all()}
        for a in body.assignments:
            if a.section_id not in sections:
                raise not_found("Section not found.")
            if a.user_id is None:
                await conn.execute(text("delete from section_assignments where shift_id = :sh and section_id = :se and duty = :d"),
                                   {"sh": shift_id, "se": a.section_id, "d": a.duty})  # fmt: skip
                continue
            if roles.get(a.user_id) not in ELIGIBLE[a.duty]:
                raise ApiError(
                    422, "not_eligible", f"That person can't be assigned as {a.duty}. Check their role, or that they're still active."
                )
            await conn.execute(text(
                "insert into section_assignments (tenant_id, shift_id, section_id, duty, user_id) values (:t, :sh, :se, :d, :u) "
                "on conflict (shift_id, section_id, duty) do update set user_id = excluded.user_id, updated_at = now()"),
                {"t": tid, "sh": shift_id, "se": a.section_id, "d": a.duty, "u": a.user_id})  # fmt: skip
        await audit(conn, tid, p.user_id, "assignments.updated", str(shift_id), {"count": len(body.assignments)})
        return await shifts_payload(conn)
