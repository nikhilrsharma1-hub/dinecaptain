import uuid

from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from ..audit import audit
from ..db import tx
from ..deps import MANAGERS, Principal, current_principal
from ..errors import ApiError, not_found
from ..schemas import LayoutIn, SectionIn, StationIn, TableBulkIn, TablePatch
from ..security import new_token

router = APIRouter(prefix="/api/v1", tags=["floor"])

TABLE_COLS = "id, section_id, label, seats, shape, x, y, w, h, rotation, active"
SIZE = {"square": (96, 96), "round": (96, 96), "rect": (160, 96)}


async def current_outlet(conn) -> uuid.UUID:
    """The branch this request works in: the session's chosen branch, or the only one.

    An owner looking at "all branches" of a restaurant with several must pick one before working on the floor,
    the menu or the kitchen, so nothing lands in the wrong branch.
    """
    r = (
        await conn.execute(
            text(
                "select app.outlet_id() chosen, (select count(*) from outlets where archived_at is null) total, "
                "(select id from outlets where archived_at is null order by created_at limit 1) first"
            )
        )
    ).one()
    if r.chosen:
        return r.chosen
    if r.total > 1:
        raise ApiError(409, "choose_branch", "Choose a branch first (top of the screen).")
    return r.first


def dup(field: str, msg: str) -> ApiError:
    return ApiError(422, "validation_error", "Some fields need attention.", {field: msg})


async def floor_payload(conn) -> dict:
    sections = (
        (await conn.execute(text("select id, name, sort from sections where archived_at is null order by sort, created_at")))
        .mappings()
        .all()
    )
    tables = (
        (
            await conn.execute(text(f"select {TABLE_COLS} from dining_tables where archived_at is null order by label"))  # noqa: S608
        )
        .mappings()
        .all()
    )
    return {"sections": [dict(s) for s in sections], "tables": [dict(t) for t in tables]}


@router.get("/floor")
async def get_floor(p: Principal = Depends(current_principal)):
    async with tx(p.require_tenant(), p.user_id) as conn:
        return await floor_payload(conn)


@router.post("/sections", status_code=201)
async def create_section(body: SectionIn, p: Principal = Depends(current_principal)):
    tid = p.require_role(*MANAGERS)
    try:
        async with tx(tid, p.user_id) as conn:
            outlet = await current_outlet(conn)
            await conn.execute(text(
                "insert into sections (tenant_id, outlet_id, name, sort) values (:t, :o, :n, "
                "(select coalesce(max(sort), 0) + 1 from sections))"), {"t": tid, "o": outlet, "n": body.name})  # fmt: skip
            await audit(conn, tid, p.user_id, "section.created", body.name)
            return await floor_payload(conn)
    except IntegrityError:
        raise dup("name", "You already have a section with this name.") from None


@router.patch("/sections/{section_id}")
async def rename_section(section_id: uuid.UUID, body: SectionIn, p: Principal = Depends(current_principal)):
    tid = p.require_role(*MANAGERS)
    try:
        async with tx(tid, p.user_id) as conn:
            r = await conn.execute(
                text("update sections set name = :n where id = :id and archived_at is null"), {"n": body.name, "id": section_id}
            )
            if r.rowcount == 0:
                raise not_found("Section not found.")
            return await floor_payload(conn)
    except IntegrityError:
        raise dup("name", "You already have a section with this name.") from None


@router.delete("/sections/{section_id}")
async def delete_section(section_id: uuid.UUID, p: Principal = Depends(current_principal)):
    tid = p.require_role(*MANAGERS)
    async with tx(tid, p.user_id) as conn:
        r = await conn.execute(text("update sections set archived_at = now() where id = :id and archived_at is null"), {"id": section_id})
        if r.rowcount == 0:
            raise not_found("Section not found.")
        await conn.execute(
            text("update dining_tables set archived_at = now(), active = false where section_id = :id and archived_at is null"),
            {"id": section_id},
        )
        await conn.execute(text("delete from section_assignments where section_id = :id"), {"id": section_id})
        await audit(conn, tid, p.user_id, "section.archived", str(section_id))
        return await floor_payload(conn)


@router.post("/tables/bulk", status_code=201)
async def bulk_tables(body: TableBulkIn, p: Principal = Depends(current_principal)):
    """Create `count` tables labelled prefix+number, skipping labels already in use, laid out in a tidy grid."""
    tid = p.require_role(*MANAGERS)
    async with tx(tid, p.user_id) as conn:
        outlet = await current_outlet(conn)
        if not (await conn.execute(text("select 1 from sections where id = :s and archived_at is null"), {"s": body.section_id})).first():
            raise not_found("Section not found.")
        taken = {r[0] for r in (await conn.execute(text("select lower(label) from dining_tables where archived_at is null"))).all()}
        existing = (
            await conn.execute(
                text("select count(*) from dining_tables where section_id = :s and archived_at is null"), {"s": body.section_id}
            )
        ).scalar_one()
        if len(taken) + body.count > 300:
            raise ApiError(409, "limit", "A restaurant can have up to 300 tables.")
        w, h = SIZE[body.shape]
        width = max(2, len(str(body.start + body.count - 1)))
        n, made = body.start, 0
        while made < body.count:
            label = f"{body.prefix}{n:0{width}d}"
            n += 1
            if label.lower() in taken:
                continue
            slot = existing + made
            col, row = slot % 6, slot // 6
            await conn.execute(text(
                "insert into dining_tables (tenant_id, outlet_id, section_id, label, seats, shape, x, y, w, h) "
                "values (:t, :o, :s, :l, :seats, :shape, :x, :y, :w, :h)"),
                {"t": tid, "o": outlet, "s": body.section_id, "l": label, "seats": body.seats, "shape": body.shape,
                 "x": min(1200 - w, 48 + col * 184), "y": min(800 - h, 48 + (row % 5) * 144), "w": w, "h": h})  # fmt: skip
            made += 1
        await audit(conn, tid, p.user_id, "tables.created", str(body.section_id), {"count": body.count})
        return await floor_payload(conn)


@router.patch("/tables/{table_id}")
async def patch_table(table_id: uuid.UUID, body: TablePatch, p: Principal = Depends(current_principal)):
    tid = p.require_role(*MANAGERS)
    fields = body.model_dump(exclude_unset=True)
    if "shape" in fields:
        fields["w"], fields["h"] = SIZE[fields["shape"]]
    if not fields:
        raise ApiError(422, "validation_error", "Nothing to change.")
    sets = ", ".join(f"{k} = :{k}" for k in fields)  # keys come from the schema, not the client
    try:
        async with tx(tid, p.user_id) as conn:
            r = await conn.execute(
                text(f"update dining_tables set {sets} where id = :id and archived_at is null"),  # noqa: S608
                fields | {"id": table_id},
            )
            if r.rowcount == 0:
                raise not_found("Table not found.")
            return await floor_payload(conn)
    except IntegrityError as e:
        if "tables_live_label" in str(e.orig):
            raise dup("label", "Another table already has this label.") from None
        raise not_found("Section not found.") from None


@router.delete("/tables/{table_id}")
async def delete_table(table_id: uuid.UUID, p: Principal = Depends(current_principal)):
    tid = p.require_role(*MANAGERS)
    async with tx(tid, p.user_id) as conn:
        r = await conn.execute(
            text("update dining_tables set archived_at = now(), active = false where id = :id and archived_at is null"), {"id": table_id}
        )
        if r.rowcount == 0:
            raise not_found("Table not found.")
        await audit(conn, tid, p.user_id, "table.archived", str(table_id))
        return await floor_payload(conn)


@router.put("/floor/layout")
async def save_layout(body: LayoutIn, p: Principal = Depends(current_principal)):
    tid = p.require_role(*MANAGERS)
    async with tx(tid, p.user_id) as conn:
        for t in body.tables:
            await conn.execute(
                text(
                    "update dining_tables set x = :x, y = :y, w = :w, h = :h, rotation = :rotation where id = :id and archived_at is null"
                ),
                t.model_dump(),
            )
        return await floor_payload(conn)


@router.get("/tables/{table_id}/qr")
async def table_qr(table_id: uuid.UUID, p: Principal = Depends(current_principal)):
    tid = p.require_role(*MANAGERS)
    async with tx(tid, p.user_id) as conn:
        r = (
            await conn.execute(text("select label, qr_token from dining_tables where id = :id and archived_at is null"), {"id": table_id})
        ).first()
    if r is None:
        raise not_found("Table not found.")
    return {"label": r.label, "path": f"/t/{r.qr_token}"}


@router.post("/tables/{table_id}/qr/rotate")
async def rotate_qr(table_id: uuid.UUID, p: Principal = Depends(current_principal)):
    """Issue a new QR token. The old printed code stops working immediately."""
    tid = p.require_role(*MANAGERS)
    token = new_token(16)
    async with tx(tid, p.user_id) as conn:
        r = (
            await conn.execute(
                text("update dining_tables set qr_token = :q where id = :id and archived_at is null returning label"),
                {"q": token, "id": table_id},
            )
        ).first()
        if r is None:
            raise not_found("Table not found.")
        await audit(conn, tid, p.user_id, "table.qr_rotated", r.label)
    return {"label": r.label, "path": f"/t/{token}"}


# ---------- kitchen stations ----------
async def stations_payload(conn) -> list[dict]:
    rows = (await conn.execute(text(
        "select s.id, s.name, (select count(*) from menu_items i where i.station_id = s.id and i.archived_at is null) items "
        "from stations s where s.archived_at is null order by s.sort, s.name"))).mappings().all()  # fmt: skip
    return [dict(r) for r in rows]


@router.get("/stations")
async def list_stations(p: Principal = Depends(current_principal)):
    async with tx(p.require_tenant(), p.user_id) as conn:
        return await stations_payload(conn)


@router.post("/stations", status_code=201)
async def create_station(body: StationIn, p: Principal = Depends(current_principal)):
    tid = p.require_role(*MANAGERS)
    try:
        async with tx(tid, p.user_id) as conn:
            await conn.execute(text(
                "insert into stations (tenant_id, outlet_id, name, sort) values (:t, :o, :n, (select coalesce(max(sort), 0) + 1 from stations))"),
                {"t": tid, "o": await current_outlet(conn), "n": body.name})  # fmt: skip
            return await stations_payload(conn)
    except IntegrityError:
        raise dup("name", "You already have a station with this name.") from None


@router.patch("/stations/{station_id}")
async def rename_station(station_id: uuid.UUID, body: StationIn, p: Principal = Depends(current_principal)):
    tid = p.require_role(*MANAGERS)
    try:
        async with tx(tid, p.user_id) as conn:
            r = await conn.execute(
                text("update stations set name = :n where id = :id and archived_at is null"), {"n": body.name, "id": station_id}
            )
            if r.rowcount == 0:
                raise not_found("Station not found.")
            return await stations_payload(conn)
    except IntegrityError:
        raise dup("name", "You already have a station with this name.") from None


@router.delete("/stations/{station_id}")
async def delete_station(station_id: uuid.UUID, p: Principal = Depends(current_principal)):
    tid = p.require_role(*MANAGERS)
    async with tx(tid, p.user_id) as conn:
        r = await conn.execute(text("update stations set archived_at = now() where id = :id and archived_at is null"), {"id": station_id})
        if r.rowcount == 0:
            raise not_found("Station not found.")
        # Items routed here fall back to "no station" and show up as needing routing.
        await conn.execute(text("update menu_items set station_id = null where station_id = :id"), {"id": station_id})
        return await stations_payload(conn)
