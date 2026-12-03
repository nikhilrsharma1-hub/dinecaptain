"""Stock rules: every change goes through the ledger, and dishes go out of stock (and come back) by themselves.

Stock numbers are a kitchen's best estimate. So an order is never refused because of them: if a count turns out
wrong, on-hand goes negative and the screen asks for a recount. What the numbers do drive is the "sold out" mark
on dishes whose ingredients can't cover one more serving, which staff can see and override by recounting.
"""

import uuid
from decimal import Decimal

from sqlalchemy import text

from .events import emit


async def move(
    conn,
    tid: uuid.UUID,
    ingredient_id: uuid.UUID,
    kind: str,
    delta: Decimal,
    *,
    user_id: uuid.UUID | None = None,
    note: str = "",
    supplier_id: uuid.UUID | None = None,
    cost_paise: int | None = None,
    order_item_id: uuid.UUID | None = None,
) -> bool:
    """Write one ledger line and bring on_hand along. False if this order line was already counted."""
    if order_item_id is not None:
        seen = await conn.execute(
            text("select 1 from stock_movements where order_item_id = :oi and ingredient_id = :i and kind = :k"),
            {"oi": order_item_id, "i": ingredient_id, "k": kind},
        )
        if seen.first():
            return False
    balance = (
        await conn.execute(
            text("update ingredients set on_hand = on_hand + :d, updated_at = now() where id = :i returning on_hand"),
            {"d": delta, "i": ingredient_id},
        )
    ).scalar_one()
    await conn.execute(
        text(
            "insert into stock_movements (tenant_id, ingredient_id, kind, delta, balance_after, note, supplier_id, cost_paise, order_item_id, "
            "created_by) values (:t, :i, :k, :d, :b, :n, :s, :c, :oi, :u)"
        ),
        {
            "t": tid,
            "i": ingredient_id,
            "k": kind,
            "d": delta,
            "b": balance,
            "n": note,
            "s": supplier_id,
            "c": cost_paise,
            "oi": order_item_id,
            "u": user_id,
        },
    )
    return True


async def refresh_sold_out(
    conn, tid: uuid.UUID, ingredient_ids: list[uuid.UUID] | None = None, menu_item_ids: list[uuid.UUID] | None = None
) -> bool:
    """Recompute which dishes can't be made. Tells every open screen if anything changed."""
    changed = (
        await conn.execute(
            text(
                "with want as (select mi.id, exists (select 1 from recipe_lines r join ingredients i on i.id = r.ingredient_id "
                "  where r.menu_item_id = mi.id and i.archived_at is null and i.auto_sold_out and i.on_hand < r.qty) as out "
                "  from menu_items mi where mi.archived_at is null "
                "  and (cast(:ing as uuid[]) is null or mi.id in (select menu_item_id from recipe_lines where ingredient_id = any(cast(:ing as uuid[])))) "
                "  and (cast(:items as uuid[]) is null or mi.id = any(cast(:items as uuid[])))) "
                "update menu_items mi set stock_out = want.out, updated_at = now() from want where want.id = mi.id and mi.stock_out <> want.out "
                "returning mi.id"
            ),
            {"ing": ingredient_ids, "items": menu_item_ids},
        )
    ).all()
    if changed:
        await emit(conn, tid, "menu")
    return bool(changed)


async def use_for_order(conn, tid: uuid.UUID, order_id: uuid.UUID) -> None:
    """A confirmed order uses its recipes' ingredients."""
    rows = (
        await conn.execute(
            text(
                "select oi.id order_item_id, r.ingredient_id, r.qty * oi.qty as amount, oi.name from order_items oi "
                "join recipe_lines r on r.menu_item_id = oi.menu_item_id join ingredients i on i.id = r.ingredient_id and i.archived_at is null "
                "where oi.order_id = :o and oi.status <> 'cancelled' order by r.ingredient_id"
            ),
            {"o": order_id},
        )
    ).all()
    for r in rows:
        await move(conn, tid, r.ingredient_id, "usage", -r.amount, order_item_id=r.order_item_id, note=r.name)
    if rows:
        await refresh_sold_out(conn, tid, ingredient_ids=list({r.ingredient_id for r in rows}))


async def give_back(conn, tid: uuid.UUID, order_item_id: uuid.UUID, user_id: uuid.UUID | None) -> None:
    """A dish cancelled before the kitchen started it: its ingredients were never used."""
    rows = (
        await conn.execute(
            text("select ingredient_id, -delta as amount, note from stock_movements where order_item_id = :oi and kind = 'usage'"),
            {"oi": order_item_id},
        )
    ).all()
    for r in rows:
        await move(
            conn, tid, r.ingredient_id, "return", r.amount, order_item_id=order_item_id, user_id=user_id, note=f"Cancelled: {r.note}"
        )
    if rows:
        await refresh_sold_out(conn, tid, ingredient_ids=[r.ingredient_id for r in rows])


async def alerts(conn) -> list[dict]:
    """Ingredients that are out, running low, or whose count has gone below zero."""
    rows = (
        await conn.execute(
            text(
                "select i.id, i.name, i.unit, i.on_hand, i.reorder_at, "
                "(select count(*) from menu_items mi where mi.archived_at is null and mi.stock_out and mi.id in "
                "  (select menu_item_id from recipe_lines r where r.ingredient_id = i.id and i.on_hand < r.qty)) as dishes_out "
                "from ingredients i where i.archived_at is null and (i.on_hand <= i.reorder_at or i.on_hand <= 0) order by i.on_hand - i.reorder_at, i.name"
            )
        )
    ).mappings()
    return [dict(r) | {"state": "recount" if r["on_hand"] < 0 else "out" if r["on_hand"] == 0 else "low"} for r in rows]
