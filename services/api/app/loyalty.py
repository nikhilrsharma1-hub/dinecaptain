"""Offers and loyalty points: issuing rewards, applying them to a bill, and settling them when the bill is paid.

A reward is a bill discount (billing.apply_discount), so GST follows the discounted value and the bill stays the one
record of money. Rewards move available -> reserved (on a bill) -> redeemed (bill paid). Voiding the bill or taking
the reward off releases it; a refund that reopens a paid bill puts it back to reserved and reverses the points that
bill earned. The points ledger is append-only and every bill or reward writes its entries once (unique indexes), so
retried payments and webhooks can't add or take points twice.

Points expire after `expiry_days` without earning (if the owner sets it): one 'expire' entry for the balance then.
"""

import json
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import text

from .audit import audit
from .errors import ApiError

OFFER_COLS = (
    "id, title, description, reward_type, item_id, item_name, qty, amount_paise, percent_bps, max_discount_paise, buy_qty, bonus_points, "
    "audience, modes, min_order_paise, starts_at, ends_at, claim_mode, valid_days, per_customer_limit, total_limit, status, version"
)
TERM_KEYS = (
    "reward_type",
    "item_id",
    "item_name",
    "qty",
    "amount_paise",
    "percent_bps",
    "max_discount_paise",
    "buy_qty",
    "bonus_points",
    "min_order_paise",
    "modes",
)


def _json(v) -> str:
    return json.dumps(v, default=str)


async def program(conn) -> dict:
    r = (
        (
            await conn.execute(
                text(
                    "select enabled, earn_mode, paise_per_point, points_per_visit, min_spend_paise, modes, expiry_days from loyalty_programs"
                )
            )
        )
        .mappings()
        .first()
    )
    return (
        dict(r)
        if r
        else {
            "enabled": False,
            "earn_mode": "spend",
            "paise_per_point": 1000,
            "points_per_visit": 10,
            "min_spend_paise": 0,
            "modes": "both",
            "expiry_days": None,
        }
    )


async def balance(conn, customer_id: uuid.UUID) -> dict:
    """Points in the ledger, less points held by unredeemed rewards bought with points."""
    ledger = (
        await conn.execute(
            text("select coalesce(sum(points), 0)::int from loyalty_transactions where customer_id = :c"), {"c": customer_id}
        )
    ).scalar_one()
    held = (
        await conn.execute(
            text(
                "select coalesce(sum(points_cost), 0)::int from customer_rewards where customer_id = :c and source = 'points' and status in ('available', 'reserved')"
            ),
            {"c": customer_id},
        )
    ).scalar_one()
    return {"points": ledger - held, "ledger": ledger, "held": held}


async def expire_if_due(conn, tid: uuid.UUID, customer_id: uuid.UUID) -> None:
    p = await program(conn)
    if not p["expiry_days"]:
        return
    last = (
        await conn.execute(
            text("select max(created_at) from loyalty_transactions where customer_id = :c and kind in ('earn', 'bonus')"),
            {"c": customer_id},
        )
    ).scalar()
    if last is None or last > datetime.now(UTC) - timedelta(days=p["expiry_days"]):
        return
    b = await balance(conn, customer_id)
    if b["points"] > 0:
        await conn.execute(
            text("insert into loyalty_transactions (tenant_id, customer_id, kind, points, reason) values (:t, :c, 'expire', :p, :r)"),
            {"t": tid, "c": customer_id, "p": -b["points"], "r": f"No points earned for {p['expiry_days']} days"},
        )


# --- Offers -----------------------------------------------------------------------------------------------------


def offer_live(o: dict, now: datetime) -> bool:
    return o["status"] == "active" and (o["starts_at"] is None or o["starts_at"] <= now) and (o["ends_at"] is None or o["ends_at"] > now)


async def _in_audience(conn, o: dict, customer_id: uuid.UUID) -> bool:
    c = (await conn.execute(text("select visit_count, last_visit_at, birthday from customers where id = :c"), {"c": customer_id})).first()
    if c is None:
        return False
    now = datetime.now(UTC)
    match o["audience"]:
        case "new":
            return c.visit_count == 0
        case "returning":
            return c.visit_count >= 1
        case "inactive":
            return c.last_visit_at is not None and c.last_visit_at < now - timedelta(days=30)
        case "birthday":
            if not c.birthday:
                return False
            m, d = (int(x) for x in c.birthday.split("-"))
            for delta in range(-7, 8):
                day = (now + timedelta(days=delta)).date()
                if (day.month, day.day) == (m, d):
                    return True
            return False
    return True


async def claimable(conn, customer_id: uuid.UUID) -> list[dict]:
    """Live offers this member may claim now (audience, limits, budget), with why not when they can't."""
    now = datetime.now(UTC)
    rows = (await conn.execute(text(f"select {OFFER_COLS} from offers where status = 'active' order by created_at"))).mappings().all()  # noqa: S608
    out = []
    for o in rows:
        o = dict(o)
        if not offer_live(o, now) or not await _in_audience(conn, o, customer_id):
            continue
        mine = (
            await conn.execute(
                text("select count(*) from customer_rewards where offer_id = :o and customer_id = :c and status <> 'cancelled'"),
                {"o": o["id"], "c": customer_id},
            )
        ).scalar_one()
        if mine >= o["per_customer_limit"]:
            continue
        if o["total_limit"] is not None:
            issued = (
                await conn.execute(
                    text("select count(*) from customer_rewards where offer_id = :o and status <> 'cancelled'"), {"o": o["id"]}
                )
            ).scalar_one()
            if issued >= o["total_limit"]:
                continue
        out.append(o)
    return out


async def claim(conn, tid: uuid.UUID, customer_id: uuid.UUID, offer_id: uuid.UUID, session_id: uuid.UUID | None) -> dict:
    await conn.execute(text("select pg_advisory_xact_lock(hashtext('offer:' || :o))"), {"o": str(offer_id)})  # limits and budget, race-free
    offers = {o["id"]: o for o in await claimable(conn, customer_id)}
    o = offers.get(offer_id)
    if o is None:
        raise ApiError(409, "not_claimable", "This offer isn't available to you right now.")
    now = datetime.now(UTC)
    valid_from = now if o["claim_mode"] == "instant" else (now + timedelta(hours=3))
    terms = {k: o[k] for k in TERM_KEYS}
    rid = (
        await conn.execute(
            text(
                "insert into customer_rewards (tenant_id, customer_id, source, offer_id, offer_version, title, terms, valid_from, valid_until, claimed_session_id) "
                "values (:t, :c, 'offer', :o, :v, :title, cast(:terms as jsonb), :vf, :vu, :s) returning id"
            ),
            {"t": tid, "c": customer_id, "o": offer_id, "v": o["version"], "title": o["title"], "terms": _json(terms), "vf": valid_from,
             "vu": valid_from + timedelta(days=o["valid_days"]), "s": session_id},
        )
    ).scalar_one()  # fmt: skip
    if o["reward_type"] == "bonus_points":
        # Points arrive at once; the reward is spent as it is issued.
        await conn.execute(
            text(
                "insert into loyalty_transactions (tenant_id, customer_id, kind, points, reward_id, reason) values (:t, :c, 'bonus', :p, :r, :why)"
            ),
            {"t": tid, "c": customer_id, "p": o["bonus_points"], "r": rid, "why": o["title"][:200]},
        )
        await conn.execute(text("update customer_rewards set status = 'cancelled' where id = :r"), {"r": rid})
    return {"id": rid, "title": o["title"]}


async def welcome(conn, tid: uuid.UUID, customer_id: uuid.UUID) -> None:
    """On joining: issue live 'new member' offers that apply straight away (the free-starter-next-visit kind)."""
    for o in await claimable(conn, customer_id):
        if o["audience"] == "new":
            await claim(conn, tid, customer_id, o["id"], None)


# --- Points catalogue ------------------------------------------------------------------------------------------


async def buy_with_points(conn, tid: uuid.UUID, customer_id: uuid.UUID, definition_id: uuid.UUID) -> dict:
    await conn.execute(text("select pg_advisory_xact_lock(hashtext('points:' || :c))"), {"c": str(customer_id)})
    if not (await program(conn))["enabled"]:
        raise ApiError(409, "loyalty_off", "Points aren't running at this restaurant right now.")
    d = (await conn.execute(text("select * from reward_definitions where id = :d and active"), {"d": definition_id})).mappings().first()
    if d is None:
        raise ApiError(404, "not_found", "That reward isn't offered any more.")
    await expire_if_due(conn, tid, customer_id)
    if (await balance(conn, customer_id))["points"] < d["points_cost"]:
        raise ApiError(409, "not_enough_points", "You don't have enough points for that yet.")
    terms = {"reward_type": d["reward_type"], "item_id": d["item_id"], "item_name": d["item_name"], "qty": d["qty"], "amount_paise": d["amount_paise"],
             "min_order_paise": 0, "modes": "both"}  # fmt: skip
    rid = (
        await conn.execute(
            text(
                "insert into customer_rewards (tenant_id, customer_id, source, definition_id, title, terms, points_cost, valid_until) "
                "values (:t, :c, 'points', :d, :title, cast(:terms as jsonb), :cost, now() + interval '90 days') returning id"
            ),
            {"t": tid, "c": customer_id, "d": definition_id, "title": d["title"], "terms": _json(terms), "cost": d["points_cost"]},
        )
    ).scalar_one()
    return {"id": rid, "title": d["title"]}


# --- On the bill -----------------------------------------------------------------------------------------------


async def discount_for(conn, reward, bill, session) -> int:
    """How much this reward takes off this bill, or an ApiError saying plainly why it can't be used."""
    t = reward.terms
    now = datetime.now(UTC)
    if reward.valid_from > now:
        raise ApiError(409, "not_yet", "This reward can be used from your next visit.")
    if reward.valid_until <= now:
        raise ApiError(409, "expired", "This reward has expired.")
    if reward.claimed_session_id is not None and reward.claimed_session_id == session.id and reward.source == "offer":
        raise ApiError(409, "not_yet", "This reward can be used from your next visit.")
    if t.get("modes", "both") not in ("both", session.kind):
        raise ApiError(409, "wrong_mode", "This reward is for " + ("dine-in" if t["modes"] == "dine_in" else "takeaway") + " orders.")
    if bill.subtotal_paise < (t.get("min_order_paise") or 0):
        raise ApiError(409, "below_minimum", f"This reward needs an order of at least Rs {(t['min_order_paise'] or 0) // 100}.")
    kind = t["reward_type"]
    if kind == "fixed_amount":
        return min(t["amount_paise"], bill.subtotal_paise)
    if kind == "percent":
        amt = bill.subtotal_paise * t["percent_bps"] // 10000
        return min(amt, t["max_discount_paise"] or amt)
    if kind in ("free_item", "buy_x_get_y"):
        units = (
            await conn.execute(
                text(
                    "select oi.unit_price_paise, oi.qty from order_items oi join orders o on o.id = oi.order_id "
                    "where o.session_id = :s and oi.menu_item_id = cast(:i as uuid) and oi.status <> 'cancelled' order by oi.unit_price_paise"
                ),
                {"s": session.id, "i": t["item_id"]},
            )
        ).all()
        prices = [u.unit_price_paise for u in units for _ in range(u.qty)]
        need = t["qty"] + (t.get("buy_qty") or 0 if kind == "buy_x_get_y" else 0)
        if len(prices) < need:
            what = f"{need} × {t['item_name']}" if need > 1 else t["item_name"]
            raise ApiError(409, "item_not_ordered", f"Add {what} to the order to use this reward.")
        return sum(prices[: t["qty"]])  # the cheapest ones are free
    raise ApiError(409, "not_applicable", "This reward can't be used on a bill.")


async def apply(
    conn, tid: uuid.UUID, bill_id: uuid.UUID, reward_id: uuid.UUID, user_id: uuid.UUID | None, customer_id: uuid.UUID | None = None
) -> None:
    from . import billing  # import cycle: billing settles rewards

    b = await billing.lock_bill(conn, bill_id)
    m = await billing.money_in(conn, bill_id)
    if b.status != "issued" or m["paid_paise"] or m["held_paise"]:
        raise ApiError(409, "bill_locked", "A reward can't be added once a payment has been taken.")
    if b.discount_paise and not b.reward_id:
        raise ApiError(409, "has_discount", "This bill already has a discount. Rewards don't combine with other discounts.")
    s = (await conn.execute(text("select id, kind, customer_id from dining_sessions where id = :s"), {"s": b.session_id})).first()
    r = (await conn.execute(text("select * from customer_rewards where id = :r for update"), {"r": reward_id})).first()
    if r is None or s.customer_id is None or r.customer_id != s.customer_id or (customer_id is not None and r.customer_id != customer_id):
        raise ApiError(404, "not_found", "That reward isn't on this visit's member.")
    if r.status != "available":
        raise ApiError(409, "not_available", "That reward has already been used.")
    if b.reward_id:
        await release(conn, tid, bill_id, user_id)
        b = await billing.lock_bill(conn, bill_id)
    amount = await discount_for(conn, r, b, s)
    await conn.execute(
        text("update customer_rewards set status = 'reserved', bill_id = :b, reserved_at = now() where id = :r"),
        {"b": bill_id, "r": reward_id},
    )
    await conn.execute(text("update bills set reward_id = :r where id = :b"), {"r": reward_id, "b": bill_id})
    await billing.apply_discount(conn, tid, b, amount, f"Reward: {r.title}", user_id)
    await audit(conn, tid, user_id, "reward.applied", str(reward_id), {"bill": str(bill_id), "discount_paise": amount})


async def release(conn, tid: uuid.UUID, bill_id: uuid.UUID, user_id: uuid.UUID | None, *, voided: bool = False) -> None:
    """Take the reward off the bill (or the bill was voided): the reward is available again."""
    from . import billing

    b = await billing.lock_bill(conn, bill_id)
    if not b.reward_id:
        return
    await conn.execute(
        text("update customer_rewards set status = 'available', bill_id = null, reserved_at = null where id = :r and status = 'reserved'"),
        {"r": b.reward_id},
    )
    await conn.execute(text("update bills set reward_id = null where id = :b"), {"b": bill_id})
    if not voided:
        m = await billing.money_in(conn, bill_id)
        if m["paid_paise"] or m["held_paise"]:
            raise ApiError(409, "bill_locked", "A reward can't be taken off once a payment has been taken.")
        await billing.apply_discount(conn, tid, b, 0, "", user_id)
    await audit(conn, tid, user_id, "reward.released", str(b.reward_id), {"bill": str(bill_id), "voided": voided})


async def on_paid(conn, tid: uuid.UUID, bill_id: uuid.UUID) -> None:
    """The bill is fully paid: the reward is used, and the member earns points. Safe to call more than once."""
    b = (
        await conn.execute(
            text("select id, session_id, subtotal_paise, discount_paise, reward_id from bills where id = :b"), {"b": bill_id}
        )
    ).first()
    s = (await conn.execute(text("select kind, customer_id from dining_sessions where id = :s"), {"s": b.session_id})).first()
    if b.reward_id:
        r = (
            await conn.execute(
                text(
                    "update customer_rewards set status = 'redeemed', redeemed_at = now() where id = :r and status = 'reserved' returning customer_id, points_cost"
                ),
                {"r": b.reward_id},
            )
        ).first()
        if r and r.points_cost:
            await conn.execute(
                text(
                    "insert into loyalty_transactions (tenant_id, customer_id, kind, points, bill_id, reward_id, reason) values (:t, :c, 'redeem', :p, :b, :r, 'Reward used') "
                    "on conflict (reward_id) where kind = 'redeem' do nothing"
                ),
                {"t": tid, "c": r.customer_id, "p": -r.points_cost, "b": bill_id, "r": b.reward_id},
            )
    if s.customer_id is None:
        return
    from .routers import growthops  # import cycle

    await growthops.qualify(conn, tid, bill_id)
    p = await program(conn)
    if not p["enabled"] or p["modes"] not in ("both", s.kind):
        return
    spend = b.subtotal_paise - b.discount_paise  # before tax, after discounts; tips are never part of a bill
    if spend < p["min_spend_paise"]:
        return
    pts = spend // p["paise_per_point"] if p["earn_mode"] == "spend" else p["points_per_visit"]
    if pts <= 0:
        return
    net = (
        await conn.execute(
            text(
                "select coalesce(sum(points), 0)::int from loyalty_transactions where bill_id = :b and kind in ('earn', 'reverse', 'adjust')"
            ),
            {"b": bill_id},
        )
    ).scalar_one()
    if net > 0:
        return  # already earned and not reversed
    first = (await conn.execute(text("select 1 from loyalty_transactions where bill_id = :b and kind = 'earn'"), {"b": bill_id})).first()
    await expire_if_due(conn, tid, s.customer_id)
    await conn.execute(
        text("insert into loyalty_transactions (tenant_id, customer_id, kind, points, bill_id, reason) values (:t, :c, :k, :p, :b, :why)"),
        {
            "t": tid,
            "c": s.customer_id,
            "k": "earn" if first is None else "adjust",
            "p": pts,
            "b": bill_id,
            "why": "" if first is None else "Bill paid again after a refund",
        },
    )


async def on_reopened(conn, tid: uuid.UUID, bill_id: uuid.UUID) -> None:
    """A refund reopened a paid bill: points it earned are reversed and its reward goes back to reserved."""
    from .routers import growthops  # import cycle

    await growthops.reverse(conn, tid, bill_id)
    b = (await conn.execute(text("select reward_id from bills where id = :b"), {"b": bill_id})).first()
    rows = (
        await conn.execute(
            text(
                "select customer_id, coalesce(sum(points), 0)::int net from loyalty_transactions where bill_id = :b and kind in ('earn', 'reverse', 'adjust') group by customer_id"
            ),
            {"b": bill_id},
        )
    ).all()
    for r in rows:
        if r.net > 0:
            await conn.execute(
                text(
                    "insert into loyalty_transactions (tenant_id, customer_id, kind, points, bill_id, reason) values (:t, :c, 'reverse', :p, :b, 'Refund')"
                ),
                {"t": tid, "c": r.customer_id, "p": -r.net, "b": bill_id},
            )
    if b and b.reward_id:
        r = (
            await conn.execute(
                text(
                    "update customer_rewards set status = 'reserved', redeemed_at = null where id = :r and status = 'redeemed' returning customer_id, points_cost"
                ),
                {"r": b.reward_id},
            )
        ).first()
        if r and r.points_cost:
            # Give the points back while the reward is unused again; they're taken when the bill is paid again.
            await conn.execute(
                text(
                    "insert into loyalty_transactions (tenant_id, customer_id, kind, points, bill_id, reward_id, reason) values (:t, :c, 'adjust', :p, :b, :r, 'Refund: reward back on the bill')"
                ),
                {"t": tid, "c": r.customer_id, "p": r.points_cost, "b": bill_id, "r": b.reward_id},
            )


async def member_summary(conn, tid: uuid.UUID, customer_id: uuid.UUID) -> dict:
    await expire_if_due(conn, tid, customer_id)
    p = await program(conn)
    bal = await balance(conn, customer_id)
    rewards = (
        (
            await conn.execute(
                text(
                    "select id, source, title, terms, points_cost, status, valid_from, valid_until, bill_id from customer_rewards "
                    "where customer_id = :c and status in ('available', 'reserved') and valid_until > now() order by valid_until"
                ),
                {"c": customer_id},
            )
        )
        .mappings()
        .all()
    )
    history = (
        (
            await conn.execute(
                text(
                    "select kind, points, reason, created_at from loyalty_transactions where customer_id = :c order by created_at desc limit 30"
                ),
                {"c": customer_id},
            )
        )
        .mappings()
        .all()
    )
    catalogue = (
        (
            await conn.execute(
                text(
                    "select id, title, reward_type, item_name, qty, amount_paise, points_cost from reward_definitions where active order by points_cost"
                )
            )
        )
        .mappings()
        .all()
    )
    return {
        "program": p if p["enabled"] else None,
        "points": bal["points"],
        "rewards": [dict(r) for r in rewards],
        "offers": [
            {
                k: o[k]
                for k in ("id", "title", "description", "reward_type", "claim_mode", "valid_days", "min_order_paise", "modes", "ends_at")
            }
            for o in await claimable(conn, customer_id)
        ],
        "catalogue": [dict(c) for c in catalogue] if p["enabled"] else [],
        "history": [dict(h) for h in history],
    }


async def issue(conn, tid: uuid.UUID, customer_id: uuid.UUID, offer_id: uuid.UUID, *, reason: str) -> uuid.UUID | None:
    """Issue an offer's reward on the restaurant's behalf (referrals): audience and per-member limits don't apply,
    the offer must be live and its total budget is respected. The reason is kept in the terms (used to withdraw it)."""
    await conn.execute(text("select pg_advisory_xact_lock(hashtext('offer:' || :o))"), {"o": str(offer_id)})
    o = (await conn.execute(text(f"select {OFFER_COLS} from offers where id = :o"), {"o": offer_id})).mappings().first()  # noqa: S608
    if o is None or not offer_live(dict(o), datetime.now(UTC)):
        return None
    if o["total_limit"] is not None:
        issued = (
            await conn.execute(text("select count(*) from customer_rewards where offer_id = :o and status <> 'cancelled'"), {"o": offer_id})
        ).scalar_one()
        if issued >= o["total_limit"]:
            return None
    terms = {k: o[k] for k in TERM_KEYS} | {"reason": reason}
    rid = (
        await conn.execute(
            text(
                "insert into customer_rewards (tenant_id, customer_id, source, offer_id, offer_version, title, terms, valid_until) "
                "values (:t, :c, 'offer', :o, :v, :title, cast(:terms as jsonb), now() + make_interval(days => :d)) returning id"
            ),
            {
                "t": tid,
                "c": customer_id,
                "o": offer_id,
                "v": o["version"],
                "title": o["title"],
                "terms": _json(terms),
                "d": o["valid_days"],
            },
        )
    ).scalar_one()
    if o["reward_type"] == "bonus_points":
        await conn.execute(
            text(
                "insert into loyalty_transactions (tenant_id, customer_id, kind, points, reward_id, reason) values (:t, :c, 'bonus', :p, :r, :why)"
            ),
            {"t": tid, "c": customer_id, "p": o["bonus_points"], "r": rid, "why": o["title"][:200]},
        )
        await conn.execute(text("update customer_rewards set status = 'cancelled' where id = :r"), {"r": rid})
    return rid
