"""Offers builder, loyalty programme, and using rewards: by the member (rewards page, table app) or at the desk.

Owners and managers create offers in a few steps (reward, who and when, review), publish, pause, end or archive
them. Publishing freezes a version; rewards keep the version they were issued under, and the list shows how many
are out before an edit. Rewards are used on an issued bill only, for the member linked to that visit.
"""

import json
import uuid

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import text

from .. import live, loyalty
from ..audit import audit
from ..db import tx
from ..deps import MANAGERS, Principal, current_principal
from ..errors import ApiError
from ..schemas import ActiveIn, ApplyRewardIn, LoyaltyProgramIn, OfferIn, PointsAdjustIn, RewardDefinitionIn
from . import members
from .guest import Guest, current_guest

router = APIRouter(prefix="/api/v1", tags=["offers"])
DESK = (*live.FLOOR, "cashier")


def _bad(field: str, msg: str) -> ApiError:
    return ApiError(422, "validation_error", "Some fields need attention.", {field: msg})


async def _item_name(conn, item_id: uuid.UUID | None) -> str:
    if item_id is None:
        raise _bad("item_id", "Choose the dish.")
    name = (await conn.execute(text("select name from menu_items where id = :i and archived_at is null"), {"i": item_id})).scalar()
    if name is None:
        raise _bad("item_id", "That dish isn't on the menu.")
    return name


async def _validated(conn, body: OfferIn) -> dict:
    d = body.model_dump()
    t = body.reward_type
    d["item_name"] = await _item_name(conn, body.item_id) if t in ("free_item", "buy_x_get_y") else None
    if t not in ("free_item", "buy_x_get_y"):
        d["item_id"] = None
    if t == "fixed_amount" and not body.amount_paise:
        raise _bad("amount_paise", "Enter the amount off.")
    if t == "percent" and not body.percent_bps:
        raise _bad("percent_bps", "Enter the percentage off.")
    if t == "buy_x_get_y" and not body.buy_qty:
        raise _bad("buy_qty", "Enter how many they buy.")
    if t == "bonus_points" and not body.bonus_points:
        raise _bad("bonus_points", "Enter the bonus points.")
    if t == "fixed_amount" and body.min_order_paise and body.amount_paise and body.amount_paise > body.min_order_paise:
        raise _bad("amount_paise", "The amount off is more than the minimum order. Lower it, or raise the minimum.")
    if body.starts_at and body.ends_at and body.ends_at <= body.starts_at:
        raise _bad("ends_at", "The end must be after the start.")
    for k, keep in (
        ("amount_paise", "fixed_amount"),
        ("percent_bps", "percent"),
        ("max_discount_paise", "percent"),
        ("buy_qty", "buy_x_get_y"),
        ("bonus_points", "bonus_points"),
    ):
        if t != keep:
            d[k] = None
    return d


async def offers_payload(conn) -> dict:
    sql = f"select {loyalty.OFFER_COLS}, created_at from offers where status <> 'archived' order by created_at desc"  # noqa: S608
    rows = (await conn.execute(text(sql))).mappings().all()  # noqa: S608
    out = []
    for o in rows:
        n = (
            await conn.execute(
                text(
                    "select count(*) issued, count(*) filter (where status = 'redeemed') redeemed, "
                    "count(*) filter (where status in ('available', 'reserved') and valid_until > now()) outstanding from customer_rewards where offer_id = :o"
                ),
                {"o": o["id"]},
            )
        ).one()
        out.append(dict(o) | {"issued": n.issued, "redeemed": n.redeemed, "outstanding": n.outstanding})
    menu = (
        (
            await conn.execute(
                text(
                    "select i.id, i.name, i.price_paise, c.name category from menu_items i join menu_categories c on c.id = i.category_id where i.archived_at is null order by c.sort, i.sort, i.name"
                )
            )
        )
        .mappings()
        .all()
    )
    return {"offers": out, "menu": [dict(m) for m in menu], "loyalty_enabled": (await loyalty.program(conn))["enabled"]}


@router.get("/offers")
async def list_offers(p: Principal = Depends(current_principal)):
    tid = p.require_role(*MANAGERS)
    async with tx(tid, p.user_id) as conn:
        return await offers_payload(conn)


@router.post("/offers", status_code=201)
async def create_offer(body: OfferIn, p: Principal = Depends(current_principal)):
    tid = p.require_role(*MANAGERS)
    async with tx(tid, p.user_id) as conn:
        d = await _validated(conn, body)
        cols = ", ".join(d)
        vals = ", ".join(f":{k}" for k in d)
        sql = f"insert into offers (tenant_id, created_by, {cols}) values (:t, :u, {vals}) returning id"  # noqa: S608 - keys from the schema
        oid = (await conn.execute(text(sql), d | {"t": tid, "u": p.user_id})).scalar_one()
        await audit(conn, tid, p.user_id, "offer.created", str(oid), {"title": body.title})
        return await offers_payload(conn) | {"created": oid}


async def _snapshot(conn, tid, oid, user_id) -> None:
    o = (await conn.execute(text(f"select {loyalty.OFFER_COLS} from offers where id = :o"), {"o": oid})).mappings().one()  # noqa: S608
    v = o["version"] + 1
    await conn.execute(text("update offers set version = :v, updated_at = now() where id = :o"), {"v": v, "o": oid})
    await conn.execute(
        text("insert into offer_versions (tenant_id, offer_id, version, snapshot, created_by) values (:t, :o, :v, cast(:s as jsonb), :u)"),
        {"t": tid, "o": oid, "v": v, "s": json.dumps(dict(o) | {"version": v}, default=str), "u": user_id},
    )


@router.put("/offers/{offer_id}")
async def edit_offer(offer_id: uuid.UUID, body: OfferIn, p: Principal = Depends(current_principal)):
    """Edit an offer. A live offer gets a new version; rewards already issued keep their own terms."""
    tid = p.require_role(*MANAGERS)
    async with tx(tid, p.user_id) as conn:
        status = (await conn.execute(text("select status from offers where id = :o"), {"o": offer_id})).scalar()
        if status is None or status == "archived":
            raise ApiError(404, "not_found", "Offer not found.")
        d = await _validated(conn, body)
        sets = ", ".join(f"{k} = :{k}" for k in d)
        await conn.execute(text(f"update offers set {sets}, updated_at = now() where id = :oid"), d | {"oid": offer_id})  # noqa: S608
        if status in ("active", "paused"):
            await _snapshot(conn, tid, offer_id, p.user_id)
        await audit(conn, tid, p.user_id, "offer.edited", str(offer_id))
        return await offers_payload(conn)


TRANSITIONS = {
    "publish": (("draft",), "active"),
    "pause": (("active",), "paused"),
    "resume": (("paused",), "active"),
    "end": (("active", "paused"), "expired"),
    "archive": (("draft", "expired", "paused"), "archived"),
}


@router.post("/offers/{offer_id}/{action}")
async def offer_action(offer_id: uuid.UUID, action: str, p: Principal = Depends(current_principal)):
    tid = p.require_role(*MANAGERS)
    if action not in TRANSITIONS:
        raise ApiError(404, "not_found", "Unknown action.")
    frm, to = TRANSITIONS[action]
    async with tx(tid, p.user_id) as conn:
        r = (
            await conn.execute(
                text("update offers set status = :to, updated_at = now() where id = :o and status = any(:f) returning id"),
                {"o": offer_id, "to": to, "f": list(frm)},
            )
        ).first()
        if r is None:
            raise ApiError(409, "wrong_state", "That can't be done to this offer now.")
        if action == "publish":
            await _snapshot(conn, tid, offer_id, p.user_id)
        await audit(conn, tid, p.user_id, f"offer.{action}", str(offer_id))
        return await offers_payload(conn)


# --- Loyalty programme -----------------------------------------------------------------------------------------


async def loyalty_payload(conn) -> dict:
    defs = (
        (
            await conn.execute(
                text(
                    "select id, title, reward_type, item_id, item_name, qty, amount_paise, points_cost, active from reward_definitions order by points_cost"
                )
            )
        )
        .mappings()
        .all()
    )
    stats = (
        await conn.execute(
            text(
                "select coalesce(sum(points) filter (where kind in ('earn', 'bonus', 'adjust') and points > 0), 0)::int given, "
                "coalesce(-sum(points) filter (where kind = 'redeem'), 0)::int used, count(distinct customer_id) members from loyalty_transactions"
            )
        )
    ).one()
    return {"program": await loyalty.program(conn), "rewards": [dict(d) for d in defs], "stats": dict(stats._mapping)}


@router.get("/loyalty")
async def get_loyalty(p: Principal = Depends(current_principal)):
    tid = p.require_role(*MANAGERS)
    async with tx(tid, p.user_id) as conn:
        return await loyalty_payload(conn)


@router.put("/loyalty")
async def set_loyalty(body: LoyaltyProgramIn, p: Principal = Depends(current_principal)):
    tid = p.require_role(*MANAGERS)
    d = body.model_dump()
    async with tx(tid, p.user_id) as conn:
        cols = ", ".join(d)
        await conn.execute(
            text(f"insert into loyalty_programs (tenant_id, {cols}) values (:t, {', '.join(':' + k for k in d)}) on conflict (tenant_id) do update set "  # noqa: S608
                 + ", ".join(f"{k} = excluded.{k}" for k in d) + ", updated_at = now()"),
            d | {"t": tid},
        )  # fmt: skip
        await audit(conn, tid, p.user_id, "loyalty.updated", None, d)
        return await loyalty_payload(conn)


@router.post("/loyalty/rewards", status_code=201)
async def add_reward_definition(body: RewardDefinitionIn, p: Principal = Depends(current_principal)):
    tid = p.require_role(*MANAGERS)
    async with tx(tid, p.user_id) as conn:
        name = await _item_name(conn, body.item_id) if body.reward_type == "free_item" else None
        if body.reward_type == "fixed_amount" and not body.amount_paise:
            raise _bad("amount_paise", "Enter the amount off.")
        await conn.execute(
            text("insert into reward_definitions (tenant_id, title, reward_type, item_id, item_name, qty, amount_paise, points_cost) values (:t, :ti, :rt, :i, :n, :q, :a, :c)"),
            {"t": tid, "ti": body.title, "rt": body.reward_type, "i": body.item_id if name else None, "n": name, "q": body.qty,
             "a": body.amount_paise if body.reward_type == "fixed_amount" else None, "c": body.points_cost},
        )  # fmt: skip
        return await loyalty_payload(conn)


@router.patch("/loyalty/rewards/{definition_id}")
async def toggle_reward_definition(definition_id: uuid.UUID, body: ActiveIn, p: Principal = Depends(current_principal)):
    tid = p.require_role(*MANAGERS)
    async with tx(tid, p.user_id) as conn:
        await conn.execute(text("update reward_definitions set active = :a where id = :d"), {"a": body.active, "d": definition_id})
        return await loyalty_payload(conn)


@router.post("/customers/{customer_id}/points")
async def adjust_points(customer_id: uuid.UUID, body: PointsAdjustIn, p: Principal = Depends(current_principal)):
    """A correction by hand, always with a reason, in the ledger and the audit log."""
    tid = p.require_role(*MANAGERS)
    if body.points == 0:
        raise _bad("points", "Enter points to add or take off.")
    async with tx(tid, p.user_id) as conn:
        if not (await conn.execute(text("select 1 from customers where id = :c and deleted_at is null"), {"c": customer_id})).first():
            raise ApiError(404, "not_found", "Customer not found.")
        if body.points < 0 and (await loyalty.balance(conn, customer_id))["points"] + body.points < 0:
            raise _bad("points", "That would take the balance below zero.")
        await conn.execute(
            text(
                "insert into loyalty_transactions (tenant_id, customer_id, kind, points, reason, created_by) values (:t, :c, 'adjust', :p, :r, :u)"
            ),
            {"t": tid, "c": customer_id, "p": body.points, "r": body.reason, "u": p.user_id},
        )
        await audit(conn, tid, p.user_id, "points.adjusted", str(customer_id), {"points": body.points, "reason": body.reason})
        return await loyalty.member_summary(conn, tid, customer_id)


@router.get("/customers/{customer_id}/loyalty")
async def customer_loyalty(customer_id: uuid.UUID, p: Principal = Depends(current_principal)):
    tid = p.require_role(*MANAGERS)
    async with tx(tid, p.user_id) as conn:
        return await loyalty.member_summary(conn, tid, customer_id)


# --- The member ------------------------------------------------------------------------------------------------


@router.get("/public/members/rewards")
async def my_rewards(request: Request, host: str = Query(max_length=253)):
    tid, cid = await members.current_member(request, host)
    async with tx(tid) as conn:
        return await loyalty.member_summary(conn, tid, cid)


@router.post("/public/members/offers/{offer_id}/claim")
async def claim_offer(offer_id: uuid.UUID, request: Request, host: str = Query(max_length=253)):
    tid, cid = await members.current_member(request, host)
    async with tx(tid) as conn:
        await loyalty.claim(conn, tid, cid, offer_id, None)
        return await loyalty.member_summary(conn, tid, cid)


@router.post("/public/members/catalogue/{definition_id}/buy")
async def buy_reward(definition_id: uuid.UUID, request: Request, host: str = Query(max_length=253)):
    tid, cid = await members.current_member(request, host)
    async with tx(tid) as conn:
        await loyalty.buy_with_points(conn, tid, cid, definition_id)
        return await loyalty.member_summary(conn, tid, cid)


# --- Using a reward on a bill ----------------------------------------------------------------------------------


async def _session_member(conn, session_id: uuid.UUID) -> uuid.UUID | None:
    return (await conn.execute(text("select customer_id from dining_sessions where id = :s"), {"s": session_id})).scalar()


async def _bill_rewards(conn, tid, session_id: uuid.UUID) -> dict:
    from .. import billing

    cid = await _session_member(conn, session_id)
    bill = await billing.bill_view(conn, session_id)
    if cid is None:
        return {"member": None, "rewards": [], "bill": bill}
    summary = await loyalty.member_summary(conn, tid, cid)
    name = (await conn.execute(text("select name from customers where id = :c"), {"c": cid})).scalar()
    return {"member": {"name": name, "points": summary["points"]}, "rewards": summary["rewards"], "bill": bill}


@router.get("/guest/rewards")
async def guest_rewards(g: Guest = Depends(current_guest)):
    async with tx(g.tenant_id) as conn:
        return await _bill_rewards(conn, g.tenant_id, g.session_id)


async def _live_bill_id(conn, session_id: uuid.UUID) -> uuid.UUID:
    bid = (await conn.execute(text("select id from bills where session_id = :s and status <> 'void'"), {"s": session_id})).scalar()
    if bid is None:
        raise ApiError(409, "no_bill", "Ask for the bill first, then add your reward.")
    return bid


@router.post("/guest/rewards/apply")
async def guest_apply(body: ApplyRewardIn, request: Request, g: Guest = Depends(current_guest)):
    m = await members.member_from(request)
    if m is None or m[0] != g.tenant_id:
        raise ApiError(401, "not_member", "Sign in to rewards on this phone to use a reward.")
    async with tx(g.tenant_id) as conn:
        await loyalty.apply(conn, g.tenant_id, await _live_bill_id(conn, g.session_id), body.reward_id, None, customer_id=m[1])
        return await _bill_rewards(conn, g.tenant_id, g.session_id)


@router.delete("/guest/rewards")
async def guest_release(request: Request, g: Guest = Depends(current_guest)):
    m = await members.member_from(request)
    if m is None or m[0] != g.tenant_id:
        raise ApiError(401, "not_member", "Sign in to rewards on this phone.")
    async with tx(g.tenant_id) as conn:
        await loyalty.release(conn, g.tenant_id, await _live_bill_id(conn, g.session_id), None)
        return await _bill_rewards(conn, g.tenant_id, g.session_id)


@router.get("/sessions/{session_id}/rewards")
async def desk_rewards(session_id: uuid.UUID, p: Principal = Depends(current_principal)):
    tid = p.require_role(*DESK)
    async with tx(tid, p.user_id) as conn:
        return await _bill_rewards(conn, tid, session_id)


@router.post("/bills/{bill_id}/reward")
async def desk_apply(bill_id: uuid.UUID, body: ApplyRewardIn, p: Principal = Depends(current_principal)):
    tid = p.require_role(*DESK)
    async with tx(tid, p.user_id) as conn:
        await loyalty.apply(conn, tid, bill_id, body.reward_id, p.user_id)
        sid = (await conn.execute(text("select session_id from bills where id = :b"), {"b": bill_id})).scalar_one()
        return await _bill_rewards(conn, tid, sid)


@router.delete("/bills/{bill_id}/reward")
async def desk_release(bill_id: uuid.UUID, p: Principal = Depends(current_principal)):
    tid = p.require_role(*DESK)
    async with tx(tid, p.user_id) as conn:
        await loyalty.release(conn, tid, bill_id, p.user_id)
        sid = (await conn.execute(text("select session_id from bills where id = :b"), {"b": bill_id})).scalar_one()
        return await _bill_rewards(conn, tid, sid)
