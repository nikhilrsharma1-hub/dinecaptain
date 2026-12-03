import json
import uuid

from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from ..audit import audit
from ..db import tx
from ..deps import MANAGERS, Principal, current_principal
from ..errors import ApiError, not_found
from ..events import emit
from ..schemas import AvailabilityIn, CategoryIn, ItemIn, MenuImportIn, ReorderIn
from .floor import current_outlet, dup

router = APIRouter(prefix="/api/v1/menu", tags=["menu"])


async def draft_tree(conn) -> list[dict]:
    """The editable menu as a tree: categories → items → modifier groups → options."""
    cats = (await conn.execute(text("select id, name from menu_categories where archived_at is null order by sort, name"))).mappings().all()
    items = (await conn.execute(text(
        "select id, category_id, name, description, price_paise, tax_bps, diet, allergens, station_id, prep_minutes, available, stock_out "
        "from menu_items where archived_at is null order by sort, name"))).mappings().all()  # fmt: skip
    groups = (
        (await conn.execute(text("select id, item_id, name, min_select, max_select from modifier_groups order by sort, name")))
        .mappings()
        .all()
    )
    opts = (
        (await conn.execute(text("select id, group_id, name, price_delta_paise from modifier_options order by sort, name")))
        .mappings()
        .all()
    )
    by_group: dict = {}
    for o in opts:
        by_group.setdefault(o["group_id"], []).append({"id": str(o["id"]), "name": o["name"], "price_delta_paise": o["price_delta_paise"]})
    by_item: dict = {}
    for g in groups:
        by_item.setdefault(g["item_id"], []).append(
            {
                "id": str(g["id"]),
                "name": g["name"],
                "min_select": g["min_select"],
                "max_select": g["max_select"],
                "options": by_group.get(g["id"], []),
            }
        )
    by_cat: dict = {}
    for i in items:
        by_cat.setdefault(i["category_id"], []).append(
            {**{k: (str(v) if isinstance(v, uuid.UUID) else v) for k, v in i.items()}, "modifier_groups": by_item.get(i["id"], [])}
        )
    return [{"id": str(c["id"]), "name": c["name"], "items": by_cat.get(c["id"], [])} for c in cats]


def publishable(tree: list[dict]) -> list[dict]:
    """What guests see: drop empty categories. Sold-out is live state, not part of a published version."""
    return [
        {**c, "items": [{k: v for k, v in i.items() if k not in ("available", "stock_out")} for i in c["items"]]}
        for c in tree
        if c["items"]
    ]


def _same(snapshot: list[dict], tree: list[dict]) -> bool:
    return publishable(snapshot) == publishable(tree)


async def menu_payload(conn) -> dict:
    tree = await draft_tree(conn)
    last = (
        await conn.execute(text("select version, snapshot, item_count, published_at from menu_versions order by version desc limit 1"))
    ).first()
    return {
        "categories": tree,
        "published": {"version": last.version, "item_count": last.item_count, "published_at": last.published_at} if last else None,
        "has_unpublished_changes": last is None or not _same(last.snapshot, tree),
    }


@router.get("")
async def get_menu(p: Principal = Depends(current_principal)):
    async with tx(p.require_tenant(), p.user_id) as conn:
        return await menu_payload(conn)


@router.post("/categories", status_code=201)
async def create_category(body: CategoryIn, p: Principal = Depends(current_principal)):
    tid = p.require_role(*MANAGERS)
    try:
        async with tx(tid, p.user_id) as conn:
            await conn.execute(text(
                "insert into menu_categories (tenant_id, outlet_id, name, sort) values (:t, :o, :n, (select coalesce(max(sort), 0) + 1 from menu_categories))"),
                {"t": tid, "o": await current_outlet(conn), "n": body.name})  # fmt: skip
            return await menu_payload(conn)
    except IntegrityError:
        raise dup("name", "You already have a category with this name.") from None


@router.patch("/categories/{category_id}")
async def rename_category(category_id: uuid.UUID, body: CategoryIn, p: Principal = Depends(current_principal)):
    tid = p.require_role(*MANAGERS)
    try:
        async with tx(tid, p.user_id) as conn:
            r = await conn.execute(
                text("update menu_categories set name = :n where id = :id and archived_at is null"), {"n": body.name, "id": category_id}
            )
            if r.rowcount == 0:
                raise not_found("Category not found.")
            return await menu_payload(conn)
    except IntegrityError:
        raise dup("name", "You already have a category with this name.") from None


@router.delete("/categories/{category_id}")
async def delete_category(category_id: uuid.UUID, p: Principal = Depends(current_principal)):
    tid = p.require_role(*MANAGERS)
    async with tx(tid, p.user_id) as conn:
        r = await conn.execute(
            text("update menu_categories set archived_at = now() where id = :id and archived_at is null"), {"id": category_id}
        )
        if r.rowcount == 0:
            raise not_found("Category not found.")
        await conn.execute(
            text("update menu_items set archived_at = now() where category_id = :id and archived_at is null"), {"id": category_id}
        )
        await audit(conn, tid, p.user_id, "menu.category_archived", str(category_id))
        return await menu_payload(conn)


@router.put("/categories/order")
async def reorder_categories(body: ReorderIn, p: Principal = Depends(current_principal)):
    tid = p.require_role(*MANAGERS)
    async with tx(tid, p.user_id) as conn:
        for n, cid in enumerate(body.ids):
            await conn.execute(text("update menu_categories set sort = :n where id = :id"), {"n": n, "id": cid})
        return await menu_payload(conn)


async def write_groups(conn, tid: uuid.UUID, item_id: uuid.UUID, body: ItemIn) -> None:
    await conn.execute(text("delete from modifier_groups where item_id = :i"), {"i": item_id})
    for gn, g in enumerate(body.modifier_groups):
        if g.max_select > len(g.options):
            raise ApiError(422, "validation_error", "Some fields need attention.",
                           {f"modifier_groups.{gn}.max_select": "Can't be more than the number of options."})  # fmt: skip
        gid = (await conn.execute(text(
            "insert into modifier_groups (tenant_id, item_id, name, min_select, max_select, sort) values (:t, :i, :n, :mn, :mx, :s) returning id"),
            {"t": tid, "i": item_id, "n": g.name, "mn": g.min_select, "mx": g.max_select, "s": gn})).scalar_one()  # fmt: skip
        for on, o in enumerate(g.options):
            await conn.execute(text(
                "insert into modifier_options (tenant_id, group_id, name, price_delta_paise, sort) values (:t, :g, :n, :p, :s)"),
                {"t": tid, "g": gid, "n": o.name, "p": o.price_delta_paise, "s": on})  # fmt: skip


ITEM_SET = ("category_id", "name", "description", "price_paise", "tax_bps", "diet", "allergens", "station_id", "prep_minutes", "available")


@router.post("/items", status_code=201)
async def create_item(body: ItemIn, p: Principal = Depends(current_principal)):
    tid = p.require_role(*MANAGERS)
    vals = body.model_dump(include=set(ITEM_SET))
    try:
        async with tx(tid, p.user_id) as conn:
            item_id = (await conn.execute(text(
                f"insert into menu_items (tenant_id, {', '.join(ITEM_SET)}, sort) values (:t, {', '.join(':' + k for k in ITEM_SET)}, "  # noqa: S608
                "(select coalesce(max(sort), 0) + 1 from menu_items where category_id = :category_id)) returning id"),
                vals | {"t": tid})).scalar_one()  # fmt: skip
            await write_groups(conn, tid, item_id, body)
            return await menu_payload(conn)
    except IntegrityError:
        raise dup("category_id", "Choose a category (and station) from your own menu.") from None


@router.put("/items/{item_id}")
async def update_item(item_id: uuid.UUID, body: ItemIn, p: Principal = Depends(current_principal)):
    tid = p.require_role(*MANAGERS)
    vals = body.model_dump(include=set(ITEM_SET))
    try:
        async with tx(tid, p.user_id) as conn:
            r = await conn.execute(text(
                f"update menu_items set {', '.join(f'{k} = :{k}' for k in ITEM_SET)}, updated_at = now() where id = :id and archived_at is null"),  # noqa: S608
                vals | {"id": item_id})  # fmt: skip
            if r.rowcount == 0:
                raise not_found("Dish not found.")
            await write_groups(conn, tid, item_id, body)
            return await menu_payload(conn)
    except IntegrityError:
        raise dup("category_id", "Choose a category (and station) from your own menu.") from None


@router.patch("/items/{item_id}/availability")
async def set_availability(item_id: uuid.UUID, body: AvailabilityIn, p: Principal = Depends(current_principal)):
    """Chefs can mark a dish sold out, as well as managers."""
    tid = p.require_role(*MANAGERS, "chef")
    async with tx(tid, p.user_id) as conn:
        r = await conn.execute(
            text("update menu_items set available = :a, updated_at = now() where id = :id and archived_at is null"),
            {"a": body.available, "id": item_id},
        )
        if r.rowcount == 0:
            raise not_found("Dish not found.")
        await emit(conn, tid, "menu")  # guests' phones and the waiter app pick it up straight away
        return await menu_payload(conn)


@router.delete("/items/{item_id}")
async def delete_item(item_id: uuid.UUID, p: Principal = Depends(current_principal)):
    tid = p.require_role(*MANAGERS)
    async with tx(tid, p.user_id) as conn:
        r = await conn.execute(text("update menu_items set archived_at = now() where id = :id and archived_at is null"), {"id": item_id})
        if r.rowcount == 0:
            raise not_found("Dish not found.")
        return await menu_payload(conn)


@router.post("/import")
async def import_menu(body: MenuImportIn, p: Principal = Depends(current_principal)):
    """Add dishes from a spreadsheet into the draft. Nothing is published; existing dishes with the same name are skipped."""
    tid = p.require_role(*MANAGERS)
    async with tx(tid, p.user_id) as conn:
        outlet = await current_outlet(conn)
        cats = {
            r.name.lower(): r.id for r in (await conn.execute(text("select id, name from menu_categories where archived_at is null"))).all()
        }
        have = {
            (r.category_id, r.name.lower())
            for r in (await conn.execute(text("select category_id, name from menu_items where archived_at is null"))).all()
        }
        added = skipped = 0
        for row in body.rows:
            cid = cats.get(row.category.lower())
            if cid is None:
                cid = (await conn.execute(text(
                    "insert into menu_categories (tenant_id, outlet_id, name, sort) values (:t, :o, :n, (select coalesce(max(sort), 0) + 1 from menu_categories)) returning id"),
                    {"t": tid, "o": outlet, "n": row.category})).scalar_one()  # fmt: skip
                cats[row.category.lower()] = cid
            if (cid, row.name.lower()) in have:
                skipped += 1
                continue
            await conn.execute(text(
                "insert into menu_items (tenant_id, category_id, name, description, price_paise, diet, sort) values (:t, :c, :n, :d, :p, :diet, "
                "(select coalesce(max(sort), 0) + 1 from menu_items where category_id = :c))"),
                {"t": tid, "c": cid, "n": row.name, "d": row.description, "p": row.price_paise, "diet": row.diet})  # fmt: skip
            have.add((cid, row.name.lower()))
            added += 1
        await audit(conn, tid, p.user_id, "menu.imported", None, {"added": added, "skipped": skipped})
        return await menu_payload(conn) | {"imported": {"added": added, "skipped": skipped}}


@router.post("/publish")
async def publish(p: Principal = Depends(current_principal)):
    tid = p.require_role(*MANAGERS)
    async with tx(tid, p.user_id) as conn:
        outlet = await current_outlet(conn)
        snap = publishable(await draft_tree(conn))
        count = sum(len(c["items"]) for c in snap)
        if count == 0:
            raise ApiError(409, "empty_menu", "Add at least one dish before publishing.")
        # Serialise publishes per outlet so two managers can't mint the same version number.
        await conn.execute(text("select pg_advisory_xact_lock(hashtext(:o))"), {"o": str(outlet)})
        await conn.execute(text(
            "insert into menu_versions (tenant_id, outlet_id, version, snapshot, item_count, published_by) values (:t, :o, "
            "(select coalesce(max(version), 0) + 1 from menu_versions where outlet_id = :o), cast(:s as jsonb), :c, :u)"),
            {"t": tid, "o": outlet, "s": json.dumps(snap), "c": count, "u": p.user_id})  # fmt: skip
        await audit(conn, tid, p.user_id, "menu.published", None, {"items": count})
        return await menu_payload(conn)
