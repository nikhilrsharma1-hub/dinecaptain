"""Inventory: what is on the shelf, what each dish uses, and the ledger of every change."""

import uuid
from decimal import Decimal

from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from .. import stock
from ..audit import audit
from ..db import tx
from ..deps import MANAGERS, Principal, current_principal
from ..errors import ApiError, not_found
from ..schemas import IngredientIn, IngredientPatch, RecipeIn, StockMoveIn, SupplierIn

router = APIRouter(prefix="/api/v1/inventory", tags=["inventory"])

# Managers set things up. The kitchen also sees stock and records deliveries, waste and counts.
VIEW = (*MANAGERS, "chef")


def _dup(field: str, what: str) -> ApiError:
    msg = f"You already have {what} with that name."
    return ApiError(409, "duplicate", msg, {field: msg})


async def payload(conn, p: Principal) -> dict:
    ingredients = (
        (
            await conn.execute(
                text(
                    "select i.id, i.name, i.unit, i.on_hand, i.reorder_at, i.auto_sold_out, i.supplier_id, "
                    "coalesce((select -sum(delta) from stock_movements m where m.ingredient_id = i.id and m.kind in ('usage', 'return') "
                    "  and m.created_at > now() - interval '7 days'), 0) as used_7d, "
                    "coalesce((select -sum(delta) from stock_movements m where m.ingredient_id = i.id and m.kind = 'wastage' "
                    "  and m.created_at > now() - interval '7 days'), 0) as wasted_7d "
                    "from ingredients i where i.archived_at is null order by lower(i.name)"
                )
            )
        )
        .mappings()
        .all()
    )
    lines = (await conn.execute(text("select menu_item_id, ingredient_id, qty from recipe_lines order by menu_item_id"))).mappings().all()
    recipes: dict[str, list[dict]] = {}
    for ln in lines:
        recipes.setdefault(str(ln["menu_item_id"]), []).append({"ingredient_id": ln["ingredient_id"], "qty": ln["qty"]})
    dishes = (
        (
            await conn.execute(
                text(
                    "select mi.id, mi.name, c.name as category, mi.available, mi.stock_out from menu_items mi "
                    "join menu_categories c on c.id = mi.category_id where mi.archived_at is null and c.archived_at is null order by c.sort, c.name, mi.sort, mi.name"
                )
            )
        )
        .mappings()
        .all()
    )
    moves = (
        (
            await conn.execute(
                text(
                    "select m.id, m.ingredient_id, i.name as ingredient, i.unit, m.kind, m.delta, m.balance_after, m.note, m.cost_paise, m.created_at, "
                    "coalesce(pr.full_name, '') as by_name, s.name as supplier from stock_movements m join ingredients i on i.id = m.ingredient_id "
                    "left join profiles pr on pr.user_id = m.created_by left join suppliers s on s.id = m.supplier_id "
                    "order by m.created_at desc, m.id limit 80"
                )
            )
        )
        .mappings()
        .all()
    )
    suppliers = (
        (await conn.execute(text("select id, name, phone, note from suppliers where archived_at is null order by lower(name)")))
        .mappings()
        .all()
    )

    def state(i) -> str:
        return "recount" if i["on_hand"] < 0 else "out" if i["on_hand"] == 0 else "low" if i["on_hand"] <= i["reorder_at"] else "ok"

    return {
        "can_manage": p.role in MANAGERS,
        "ingredients": [dict(i) | {"state": state(i)} for i in ingredients],
        "recipes": recipes,
        "dishes": [dict(d) for d in dishes],
        "movements": [dict(m) for m in moves],
        "suppliers": [dict(s) for s in suppliers],
    }


@router.get("")
async def get_inventory(p: Principal = Depends(current_principal)):
    tid = p.require_role(*VIEW)
    async with tx(tid, p.user_id) as conn:
        return await payload(conn, p)


@router.post("/ingredients", status_code=201)
async def add_ingredient(body: IngredientIn, p: Principal = Depends(current_principal)):
    tid = p.require_role(*MANAGERS)
    try:
        async with tx(tid, p.user_id) as conn:
            iid = (
                await conn.execute(
                    text(
                        "insert into ingredients (tenant_id, name, unit, reorder_at, auto_sold_out, supplier_id) values (:t, :n, :u, :r, :a, :s) returning id"
                    ),
                    {"t": tid, "n": body.name, "u": body.unit, "r": body.reorder_at, "a": body.auto_sold_out, "s": body.supplier_id},
                )
            ).scalar_one()
            if body.opening > 0:
                await stock.move(conn, tid, iid, "count", body.opening, user_id=p.user_id, note="Opening stock")
            return await payload(conn, p)
    except IntegrityError as e:
        if "suppliers" in str(e.orig):
            raise ApiError(
                422, "validation_error", "Some fields need attention.", {"supplier_id": "Choose a supplier from your list."}
            ) from None
        raise _dup("name", "an ingredient") from None


@router.patch("/ingredients/{ingredient_id}")
async def edit_ingredient(ingredient_id: uuid.UUID, body: IngredientPatch, p: Principal = Depends(current_principal)):
    tid = p.require_role(*MANAGERS)
    try:
        async with tx(tid, p.user_id) as conn:
            r = await conn.execute(
                text(
                    "update ingredients set name = coalesce(:n, name), reorder_at = coalesce(:r, reorder_at), auto_sold_out = coalesce(:a, auto_sold_out), "
                    "supplier_id = case when :clear then null else coalesce(:s, supplier_id) end, updated_at = now() where id = :id and archived_at is null"
                ),
                {
                    "n": body.name,
                    "r": body.reorder_at,
                    "a": body.auto_sold_out,
                    "s": body.supplier_id,
                    "clear": body.clear_supplier,
                    "id": ingredient_id,
                },
            )
            if r.rowcount == 0:
                raise not_found("Ingredient not found.")
            await stock.refresh_sold_out(conn, tid, ingredient_ids=[ingredient_id])
            return await payload(conn, p)
    except IntegrityError as e:
        if "suppliers" in str(e.orig):
            raise ApiError(
                422, "validation_error", "Some fields need attention.", {"supplier_id": "Choose a supplier from your list."}
            ) from None
        raise _dup("name", "an ingredient") from None


@router.delete("/ingredients/{ingredient_id}")
async def remove_ingredient(ingredient_id: uuid.UUID, p: Principal = Depends(current_principal)):
    """Stops tracking it. Its history stays; recipes that used it simply no longer count it."""
    tid = p.require_role(*MANAGERS)
    async with tx(tid, p.user_id) as conn:
        name = (
            await conn.execute(
                text("update ingredients set archived_at = now() where id = :id and archived_at is null returning name"),
                {"id": ingredient_id},
            )
        ).scalar_one_or_none()
        if name is None:
            raise not_found("Ingredient not found.")
        dishes = [
            r[0]
            for r in (
                await conn.execute(text("select menu_item_id from recipe_lines where ingredient_id = :i"), {"i": ingredient_id})
            ).all()
        ]
        await conn.execute(text("delete from recipe_lines where ingredient_id = :i"), {"i": ingredient_id})
        if dishes:
            await stock.refresh_sold_out(conn, tid, menu_item_ids=dishes)
        await audit(conn, tid, p.user_id, "inventory.ingredient_removed", name)
        return await payload(conn, p)


@router.post("/ingredients/{ingredient_id}/movements", status_code=201)
async def record(ingredient_id: uuid.UUID, body: StockMoveIn, p: Principal = Depends(current_principal)):
    """A delivery, waste, or a count of what is really on the shelf."""
    tid = p.require_role(*VIEW)
    if body.kind != "count" and body.qty == 0:
        raise ApiError(422, "validation_error", "Some fields need attention.", {"qty": "Enter how much."})
    if body.kind == "wastage" and len(body.note) < 2:
        raise ApiError(422, "validation_error", "Some fields need attention.", {"note": "Say briefly what happened."})
    try:
        async with tx(tid, p.user_id) as conn:
            row = (
                await conn.execute(
                    text("select name, on_hand from ingredients where id = :id and archived_at is null for update"), {"id": ingredient_id}
                )
            ).first()
            if row is None:
                raise not_found("Ingredient not found.")
            delta = {"purchase": body.qty, "wastage": -body.qty, "count": body.qty - row.on_hand}[body.kind]
            purchase = body.kind == "purchase"
            await stock.move(
                conn, tid, ingredient_id, body.kind, Decimal(delta), user_id=p.user_id, note=body.note,
                supplier_id=body.supplier_id if purchase else None, cost_paise=body.cost_paise if purchase else None,
            )  # fmt: skip
            if body.kind != "purchase":  # stock leaving or being corrected is worth a trail
                await audit(
                    conn,
                    tid,
                    p.user_id,
                    f"inventory.{body.kind}",
                    row.name,
                    {"qty": str(body.qty), "was": str(row.on_hand), "note": body.note},
                )
            await stock.refresh_sold_out(conn, tid, ingredient_ids=[ingredient_id])
            return await payload(conn, p)
    except IntegrityError:
        raise ApiError(
            422, "validation_error", "Some fields need attention.", {"supplier_id": "Choose a supplier from your list."}
        ) from None


@router.put("/recipes/{menu_item_id}")
async def set_recipe(menu_item_id: uuid.UUID, body: RecipeIn, p: Principal = Depends(current_principal)):
    """What one serving of this dish uses. Replaces the whole list."""
    tid = p.require_role(*MANAGERS)
    ids = [ln.ingredient_id for ln in body.lines]
    if len(set(ids)) != len(ids):
        raise ApiError(422, "validation_error", "Each ingredient can appear once in a recipe.")
    async with tx(tid, p.user_id) as conn:
        if not (await conn.execute(text("select 1 from menu_items where id = :id and archived_at is null"), {"id": menu_item_id})).first():
            raise not_found("Dish not found.")
        known = {
            r[0]
            for r in (
                await conn.execute(text("select id from ingredients where id = any(:ids) and archived_at is null"), {"ids": ids})
            ).all()
        }
        if known != set(ids):
            raise ApiError(422, "validation_error", "One of these ingredients no longer exists. Reload and try again.")
        await conn.execute(text("delete from recipe_lines where menu_item_id = :m"), {"m": menu_item_id})
        for ln in body.lines:
            await conn.execute(
                text("insert into recipe_lines (tenant_id, menu_item_id, ingredient_id, qty) values (:t, :m, :i, :q)"),
                {"t": tid, "m": menu_item_id, "i": ln.ingredient_id, "q": ln.qty},
            )
        await stock.refresh_sold_out(conn, tid, menu_item_ids=[menu_item_id])
        return await payload(conn, p)


@router.post("/suppliers", status_code=201)
async def add_supplier(body: SupplierIn, p: Principal = Depends(current_principal)):
    tid = p.require_role(*MANAGERS)
    try:
        async with tx(tid, p.user_id) as conn:
            await conn.execute(
                text("insert into suppliers (tenant_id, name, phone, note) values (:t, :n, :ph, :note)"),
                {"t": tid, "n": body.name, "ph": body.phone, "note": body.note},
            )
            return await payload(conn, p)
    except IntegrityError:
        raise _dup("name", "a supplier") from None


@router.patch("/suppliers/{supplier_id}")
async def edit_supplier(supplier_id: uuid.UUID, body: SupplierIn, p: Principal = Depends(current_principal)):
    tid = p.require_role(*MANAGERS)
    try:
        async with tx(tid, p.user_id) as conn:
            r = await conn.execute(
                text("update suppliers set name = :n, phone = :ph, note = :note where id = :id and archived_at is null"),
                {"n": body.name, "ph": body.phone, "note": body.note, "id": supplier_id},
            )
            if r.rowcount == 0:
                raise not_found("Supplier not found.")
            return await payload(conn, p)
    except IntegrityError:
        raise _dup("name", "a supplier") from None


@router.delete("/suppliers/{supplier_id}")
async def remove_supplier(supplier_id: uuid.UUID, p: Principal = Depends(current_principal)):
    tid = p.require_role(*MANAGERS)
    async with tx(tid, p.user_id) as conn:
        r = await conn.execute(text("update suppliers set archived_at = now() where id = :id and archived_at is null"), {"id": supplier_id})
        if r.rowcount == 0:
            raise not_found("Supplier not found.")
        await conn.execute(text("update ingredients set supplier_id = null where supplier_id = :id"), {"id": supplier_id})
        return await payload(conn, p)
