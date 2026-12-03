"""Referrals, feedback and reviews, WhatsApp messaging (connection, templates, automations, campaigns, webhook),
and the Customer & Growth dashboard.
"""

import secrets
import uuid
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, Query, Request, Response
from sqlalchemy import text

from .. import live, loyalty, messaging, streams
from ..audit import audit
from ..config import get_settings
from ..db import tx
from ..deps import MANAGERS, Principal, client_ip, current_principal
from ..errors import ApiError
from ..ratelimit import hit
from ..schemas import (
    AutomationIn,
    CampaignIn,
    ChannelIn,
    FeedbackIn,
    ReferralSettingsIn,
    ResolveIn,
    ReviewLinkIn,
    TemplateIn,
    TestMessageIn,
)
from . import members
from .guest import Guest, current_guest
from .qrkit import site_url

router = APIRouter(prefix="/api/v1", tags=["growth"])
ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # no 0/O or 1/I


async def base_url(conn) -> str:
    host = (await conn.execute(text("select hostname from tenant_domains where kind = 'default' and status = 'active'"))).scalar()
    return site_url(host) if host else ""


# --- Referrals -------------------------------------------------------------------------------------------------


async def referral_code(conn, tid: uuid.UUID, customer_id: uuid.UUID) -> str:
    code = (await conn.execute(text("select code from referral_codes where customer_id = :c"), {"c": customer_id})).scalar()
    while code is None:
        cand = "".join(secrets.choice(ALPHABET) for _ in range(7))
        code = (
            await conn.execute(
                text("insert into referral_codes (tenant_id, customer_id, code) values (:t, :c, :k) on conflict do nothing returning code"),
                {"t": tid, "c": customer_id, "k": cand},
            )
        ).scalar()
    return code


async def attribute(conn, tid: uuid.UUID, friend_id: uuid.UUID, code: str | None) -> None:
    """A new member who joined through a code: remember who referred them (once, never themselves)."""
    if not code:
        return
    referrer = (await conn.execute(text("select customer_id from referral_codes where code = :k"), {"k": code.upper()})).scalar()
    if referrer is None or referrer == friend_id:
        return
    await conn.execute(
        text("insert into referral_events (tenant_id, referrer_id, friend_id) values (:t, :r, :f) on conflict (friend_id) do nothing"),
        {"t": tid, "r": referrer, "f": friend_id},
    )


async def qualify(conn, tid: uuid.UUID, bill_id: uuid.UUID) -> None:
    """Called when a bill is paid: the friend's first qualifying order rewards both sides, once."""
    t = (
        await conn.execute(
            text("select referral_enabled, referral_referrer_offer, referral_friend_offer, referral_min_order_paise from tenants")
        )
    ).first()
    if not t.referral_enabled:
        return
    b = (
        await conn.execute(
            text(
                "select b.subtotal_paise, b.discount_paise, s.customer_id from bills b join dining_sessions s on s.id = b.session_id where b.id = :b"
            ),
            {"b": bill_id},
        )
    ).first()
    if b is None or b.customer_id is None or b.subtotal_paise - b.discount_paise < t.referral_min_order_paise:
        return
    ev = (
        await conn.execute(
            text(
                "update referral_events set status = 'qualified', bill_id = :b, qualified_at = now() where friend_id = :f and status = 'joined' returning referrer_id"
            ),
            {"b": bill_id, "f": b.customer_id},
        )
    ).first()
    if ev is None:
        return
    for who, offer in ((ev.referrer_id, t.referral_referrer_offer), (b.customer_id, t.referral_friend_offer)):
        if offer:
            await loyalty.issue(conn, tid, who, offer, reason=f"referral:{bill_id}")


async def reverse(conn, tid: uuid.UUID, bill_id: uuid.UUID) -> None:
    """A refund reopened the qualifying bill: the referral rewards not yet used are withdrawn."""
    ev = (
        await conn.execute(
            text("update referral_events set status = 'reversed' where bill_id = :b and status = 'qualified' returning id"), {"b": bill_id}
        )
    ).first()
    if ev is None:
        return
    await conn.execute(
        text("update customer_rewards set status = 'cancelled' where status = 'available' and terms->>'reason' = :r"),
        {"r": f"referral:{bill_id}"},
    )


@router.get("/public/members/referral")
async def my_referral(request: Request, host: str = Query(max_length=253)):
    tid, cid = await members.current_member(request, host)
    async with tx(tid) as conn:
        t = (await conn.execute(text("select referral_enabled from tenants"))).scalar_one()
        if not t:
            return {"enabled": False}
        code = await referral_code(conn, tid, cid)
        n = (
            await conn.execute(
                text(
                    "select count(*) filter (where status = 'joined') joined, count(*) filter (where status = 'qualified') qualified from referral_events where referrer_id = :c"
                ),
                {"c": cid},
            )
        ).one()
        return {
            "enabled": True,
            "code": code,
            "link": f"{await base_url(conn)}/rewards?ref={code}",
            "joined": n.joined,
            "qualified": n.qualified,
        }


@router.get("/tenant/referrals")
async def get_referrals(p: Principal = Depends(current_principal)):
    tid = p.require_role(*MANAGERS)
    async with tx(tid, p.user_id) as conn:
        return await growth_settings(conn)


@router.put("/tenant/referrals")
async def set_referrals(body: ReferralSettingsIn, p: Principal = Depends(current_principal)):
    tid = p.require_role(*MANAGERS)
    async with tx(tid, p.user_id) as conn:
        for f in ("referral_referrer_offer", "referral_friend_offer"):
            oid = getattr(body, f)
            if (
                oid
                and not (
                    await conn.execute(text("select 1 from offers where id = :o and status in ('active', 'paused', 'draft')"), {"o": oid})
                ).first()
            ):
                raise ApiError(422, "validation_error", "Some fields need attention.", {f: "Choose one of your offers."})
        await conn.execute(
            text(
                "update tenants set referral_enabled = :e, referral_referrer_offer = :r, referral_friend_offer = :f, referral_min_order_paise = :m"
            ),
            {
                "e": body.referral_enabled,
                "r": body.referral_referrer_offer,
                "f": body.referral_friend_offer,
                "m": body.referral_min_order_paise,
            },
        )
        await audit(conn, tid, p.user_id, "referrals.updated", None, body.model_dump(mode="json"))
        return await growth_settings(conn)


# --- Feedback --------------------------------------------------------------------------------------------------


async def save_feedback(conn, tid: uuid.UUID, session_id: uuid.UUID, customer_id: uuid.UUID | None, body: FeedbackIn) -> dict:
    complaint = min(body.food, body.service) <= 2
    s = (await conn.execute(text("select outlet_id, table_id from dining_sessions where id = :s"), {"s": session_id})).first()
    fid = (
        await conn.execute(
            text(
                "insert into feedback (tenant_id, session_id, customer_id, food, service, comment, complaint) values (:t, :s, :c, :f, :sv, :cm, :cp) "
                "on conflict (session_id) do nothing returning id"
            ),
            {"t": tid, "s": session_id, "c": customer_id, "f": body.food, "sv": body.service, "cm": body.comment.strip(), "cp": complaint},
        )
    ).scalar()
    if fid is None:
        raise ApiError(409, "already_given", "Thanks, we already have your feedback for this visit.")
    if complaint and s.table_id is not None:
        task_id, _ = await live.create_task(
            conn,
            tid,
            s.outlet_id,
            s.table_id,
            "other",
            "system",
            note=f"Follow up on feedback: food {body.food}/5, service {body.service}/5",
        )
        await conn.execute(text("update feedback set task_id = :t where id = :f"), {"t": task_id, "f": fid})
    review = (await conn.execute(text("select google_review_url from tenants"))).scalar()
    # The same neutral invitation for everyone, whatever they rated; never rewarded.
    return {"thanks": True, "review_url": review}


@router.post("/guest/feedback", status_code=201)
async def guest_feedback(body: FeedbackIn, request: Request, g: Guest = Depends(current_guest)):
    hit("feedback", client_ip(request), 10, 600)
    async with tx(g.tenant_id) as conn:
        paid = (await conn.execute(text("select 1 from bills where session_id = :s and status = 'paid'"), {"s": g.session_id})).first()
        if not paid:
            raise ApiError(409, "not_finished", "You can rate your visit once the bill is paid.")
        cid = (await conn.execute(text("select customer_id from dining_sessions where id = :s"), {"s": g.session_id})).scalar()
        return await save_feedback(conn, g.tenant_id, g.session_id, cid, body)


@router.post("/public/takeaway/status/{token}/feedback", status_code=201)
async def takeaway_feedback(token: str, body: FeedbackIn, request: Request):
    from ..security import token_hash

    hit("feedback", client_ip(request), 10, 600)
    async with tx() as conn:
        r = (await conn.execute(text("select tenant_id, session_id from app.takeaway_by_token(:h)"), {"h": token_hash(token)})).first()
    if r is None:
        raise ApiError(404, "not_found", "Order not found.")
    async with tx(r.tenant_id) as conn:
        s = (await conn.execute(text("select pickup_state, customer_id from dining_sessions where id = :s"), {"s": r.session_id})).first()
        if s.pickup_state != "collected":
            raise ApiError(409, "not_finished", "You can rate your order once you've collected it.")
        return await save_feedback(conn, r.tenant_id, r.session_id, s.customer_id, body)


@router.post("/public/members/visits/{session_id}/feedback", status_code=201)
async def member_feedback(session_id: uuid.UUID, body: FeedbackIn, request: Request, host: str = Query(max_length=253)):
    tid, cid = await members.current_member(request, host)
    async with tx(tid) as conn:
        owner = (
            await conn.execute(text("select customer_id from dining_sessions where id = :s and status = 'closed'"), {"s": session_id})
        ).scalar()
        if owner != cid:
            raise ApiError(404, "not_found", "Visit not found.")
        return await save_feedback(conn, tid, session_id, cid, body)


@router.get("/feedback")
async def list_feedback(p: Principal = Depends(current_principal)):
    tid = p.require_role(*MANAGERS)
    async with tx(tid, p.user_id) as conn:
        rows = (
            (
                await conn.execute(
                    text(
                        "select f.id, f.food, f.service, f.comment, f.complaint, f.created_at, f.resolved_at, f.resolution, s.kind, "
                        "coalesce(t.label, 'Takeaway ' || s.pickup_code) label, c.name customer from feedback f join dining_sessions s on s.id = f.session_id "
                        "left join dining_tables t on t.id = s.table_id left join customers c on c.id = f.customer_id order by f.created_at desc limit 200"
                    )
                )
            )
            .mappings()
            .all()
        )
        avg = (
            await conn.execute(
                text(
                    "select round(avg(food), 1) food, round(avg(service), 1) service, count(*) n, count(*) filter (where complaint and resolved_at is null) open from feedback where created_at > now() - interval '30 days'"
                )
            )
        ).one()
        review = (await conn.execute(text("select google_review_url from tenants"))).scalar()
    return {"feedback": [dict(r) for r in rows], "last_30": dict(avg._mapping), "google_review_url": review}


@router.post("/feedback/{feedback_id}/resolve")
async def resolve_feedback(feedback_id: uuid.UUID, body: ResolveIn, p: Principal = Depends(current_principal)):
    tid = p.require_role(*MANAGERS)
    async with tx(tid, p.user_id) as conn:
        r = (
            await conn.execute(
                text(
                    "update feedback set resolved_at = now(), resolved_by = :u, resolution = :r where id = :f and resolved_at is null returning id"
                ),
                {"u": p.user_id, "r": body.resolution, "f": feedback_id},
            )
        ).first()
        if r is None:
            raise ApiError(409, "wrong_state", "Already resolved, or not found.")
        await audit(conn, tid, p.user_id, "feedback.resolved", str(feedback_id))
    return await list_feedback(p)


@router.put("/tenant/review-link")
async def set_review_link(body: ReviewLinkIn, p: Principal = Depends(current_principal)):
    tid = p.require_role(*MANAGERS)
    async with tx(tid, p.user_id) as conn:
        await conn.execute(text("update tenants set google_review_url = :u"), {"u": body.google_review_url})
    return await list_feedback(p)


# --- WhatsApp messaging ----------------------------------------------------------------------------------------


async def growth_settings(conn) -> dict:
    t = (
        (
            await conn.execute(
                text(
                    "select referral_enabled, referral_referrer_offer, referral_friend_offer, referral_min_order_paise, google_review_url from tenants"
                )
            )
        )
        .mappings()
        .one()
    )
    return dict(t)


async def messaging_payload(conn, tid: uuid.UUID) -> dict:
    await messaging.ensure_templates(conn, tid)
    ch = await messaging.channel(conn)
    templates = (
        (await conn.execute(text("select key, provider_name, language, body, purpose, approved from message_templates order by key")))
        .mappings()
        .all()
    )
    rules = {
        r.trigger: dict(r._mapping) for r in (await conn.execute(text("select trigger, enabled, offset_days from automation_rules"))).all()
    }
    recent = (
        (
            await conn.execute(
                text(
                    "select d.id, d.trigger, d.template_key, d.purpose, d.status, d.error, d.created_at, d.updated_at, coalesce(c.name, '') customer, right(d.phone, 4) phone_end from message_deliveries d left join customers c on c.id = d.customer_id order by d.created_at desc limit 100"
                )
            )
        )
        .mappings()
        .all()
    )
    counts = {
        r.status: r.n
        for r in (
            await conn.execute(
                text("select status, count(*) n from message_deliveries where created_at > now() - interval '30 days' group by status")
            )
        ).all()
    }
    campaigns = (
        (
            await conn.execute(
                text(
                    "select c.id, c.name, c.segment, c.status, c.scheduled_at, c.sent_at, c.audience_count, t.key template_key, (select count(*) from message_deliveries d where d.campaign_id = c.id and d.status in ('sent', 'delivered', 'read')) sent, (select count(*) from message_deliveries d where d.campaign_id = c.id and d.status in ('delivered', 'read')) delivered from campaigns c join message_templates t on t.id = c.template_id order by c.created_at desc limit 50"
                )
            )
        )
        .mappings()
        .all()
    )
    return {
        "channel": {k: ch[k] for k in ("provider", "status", "display_number", "phone_number_id", "last_error", "connected_at")} | {
            "has_token": bool(ch["access_token_enc"]), "verify_token": ch["verify_token"],
            "webhook_url": f"{get_settings().public_app_url}/api/v1/webhooks/whatsapp"},
        "templates": [dict(t) for t in templates],
        "automations": [{"trigger": k, **rules.get(k, {"enabled": False, "offset_days": 0})} for k in ("welcome", "pickup_ready", "feedback", "birthday", "reward_expiring", "inactive")],
        "deliveries": [dict(r) for r in recent],
        "counts": counts,
        "campaigns": [dict(c) for c in campaigns],
        "queued": counts.get("queued", 0),
    }  # fmt: skip


@router.get("/messaging")
async def get_messaging(p: Principal = Depends(current_principal)):
    tid = p.require_role(*MANAGERS)
    async with tx(tid, p.user_id) as conn:
        return await messaging_payload(conn, tid)


@router.put("/messaging/channel")
async def set_channel(body: ChannelIn, p: Principal = Depends(current_principal)):
    """Owner only. Credentials are sealed before storage and never sent back to a browser."""
    tid = p.require_role("owner")
    async with tx(tid, p.user_id) as conn:
        cur = await messaging.channel(conn)
        if body.provider == "meta":
            if (
                not body.phone_number_id
                or not (body.access_token or cur["access_token_enc"])
                or not (body.app_secret or cur["app_secret_enc"])
            ):
                raise ApiError(
                    422,
                    "validation_error",
                    "Some fields need attention.",
                    {"access_token": "Enter the phone number id, access token and app secret from Meta."},
                )
        status = "connected" if body.provider in ("test", "meta") else "disconnected"
        await conn.execute(
            text(
                "insert into communication_channels (tenant_id, provider, status, display_number, phone_number_id, access_token_enc, app_secret_enc, verify_token, connected_at) "
                "values (:t, :p, :s, :d, :n, :tok, :sec, :v, case when :s = 'connected' then now() end) on conflict (tenant_id) do update set "
                "provider = excluded.provider, status = excluded.status, display_number = excluded.display_number, phone_number_id = excluded.phone_number_id, "
                "access_token_enc = coalesce(excluded.access_token_enc, communication_channels.access_token_enc), "
                "app_secret_enc = coalesce(excluded.app_secret_enc, communication_channels.app_secret_enc), "
                "verify_token = coalesce(communication_channels.verify_token, excluded.verify_token), last_error = null, connected_at = excluded.connected_at, updated_at = now()"
            ),
            {"t": tid, "p": body.provider, "s": status, "d": body.display_number, "n": body.phone_number_id,
             "tok": streams.seal(body.access_token) if body.access_token else None, "sec": streams.seal(body.app_secret) if body.app_secret else None,
             "v": secrets.token_urlsafe(24)},
        )  # fmt: skip
        await audit(conn, tid, p.user_id, "messaging.channel", None, {"provider": body.provider})
        return await messaging_payload(conn, tid)


@router.post("/messaging/test", status_code=201)
async def send_test(body: TestMessageIn, p: Principal = Depends(current_principal)):
    """Send the welcome template to a number of the owner's choosing, now."""
    tid = p.require_role("owner")
    hit("messaging_test", str(tid), 10, 3600)
    async with tx(tid, p.user_id) as conn:
        name = (await conn.execute(text("select name from tenants"))).scalar_one()
        await messaging.enqueue(conn, tid, phone=body.phone, template_key="welcome", trigger="test", dedupe_key=f"test:{uuid.uuid4()}",
                                vars={"name": "there", "restaurant": name, "link": await base_url(conn)})  # fmt: skip
    await messaging.dispatch(tid)
    async with tx(tid, p.user_id) as conn:
        return await messaging_payload(conn, tid)


@router.put("/messaging/templates/{key}")
async def set_template(key: str, body: TemplateIn, p: Principal = Depends(current_principal)):
    tid = p.require_role(*MANAGERS)
    async with tx(tid, p.user_id) as conn:
        await messaging.ensure_templates(conn, tid)
        r = (await conn.execute(text("update message_templates set provider_name = :n, language = :l, body = :b, approved = :a, updated_at = now() where key = :k returning id"),
                                {"n": body.provider_name, "l": body.language, "b": body.body, "a": body.approved, "k": key})).first()  # fmt: skip
        if r is None:
            raise ApiError(404, "not_found", "Template not found.")
        return await messaging_payload(conn, tid)


@router.put("/messaging/automations/{trigger}")
async def set_automation(trigger: str, body: AutomationIn, p: Principal = Depends(current_principal)):
    tid = p.require_role(*MANAGERS)
    if trigger not in ("welcome", "pickup_ready", "feedback", "birthday", "reward_expiring", "inactive"):
        raise ApiError(404, "not_found", "Unknown automation.")
    async with tx(tid, p.user_id) as conn:
        await messaging.ensure_templates(conn, tid)
        tpl = (await conn.execute(text("select id from message_templates where key = :k"), {"k": trigger})).scalar()
        await conn.execute(
            text(
                "insert into automation_rules (tenant_id, trigger, enabled, template_id, offset_days) values (:t, :tr, :e, :tpl, :o) "
                "on conflict (tenant_id, trigger) do update set enabled = excluded.enabled, offset_days = excluded.offset_days, template_id = excluded.template_id, updated_at = now()"
            ),
            {"t": tid, "tr": trigger, "e": body.enabled, "tpl": tpl, "o": body.offset_days},
        )
        await audit(conn, tid, p.user_id, "messaging.automation", trigger, body.model_dump())
        return await messaging_payload(conn, tid)


@router.get("/campaigns/preview")
async def campaign_preview(segment: str, p: Principal = Depends(current_principal)):
    """How many members a campaign would reach: the group, with WhatsApp consent, not deleted."""
    tid = p.require_role(*MANAGERS)
    if segment not in members.SEGMENTS:
        raise ApiError(422, "validation_error", "Unknown group.")
    async with tx(tid, p.user_id) as conn:
        sql = (
            "select count(*) from customers c where c.deleted_at is null and (" + members.SEGMENTS[segment] + ") "  # noqa: S608 - fixed list
            "and coalesce((select granted from customer_consents k where k.customer_id = c.id order by k.created_at desc limit 1), false)"
        )
        n = (await conn.execute(text(sql))).scalar_one()
    return {"segment": segment, "reach": n}


@router.post("/campaigns", status_code=201)
async def create_campaign(body: CampaignIn, p: Principal = Depends(current_principal)):
    tid = p.require_role(*MANAGERS)
    if body.segment not in members.SEGMENTS:
        raise ApiError(422, "validation_error", "Some fields need attention.", {"segment": "Choose a group."})
    async with tx(tid, p.user_id) as conn:
        tpl = (await conn.execute(text("select id, purpose from message_templates where key = :k"), {"k": body.template_key})).first()
        if tpl is None or tpl.purpose != "marketing":
            raise ApiError(422, "validation_error", "Some fields need attention.", {"template_key": "Choose a marketing template."})
        when = body.scheduled_at or datetime.now(UTC)
        await conn.execute(
            text(
                "insert into campaigns (tenant_id, name, template_id, segment, scheduled_at, status, created_by) values (:t, :n, :tpl, :s, :at, 'scheduled', :u)"
            ),
            {"t": tid, "n": body.name, "tpl": tpl.id, "s": body.segment, "at": when, "u": p.user_id},
        )
        await audit(conn, tid, p.user_id, "campaign.scheduled", body.name, {"segment": body.segment, "at": when.isoformat()})
        return await messaging_payload(conn, tid)


@router.post("/campaigns/{campaign_id}/cancel")
async def cancel_campaign(campaign_id: uuid.UUID, p: Principal = Depends(current_principal)):
    tid = p.require_role(*MANAGERS)
    async with tx(tid, p.user_id) as conn:
        r = (
            await conn.execute(
                text("update campaigns set status = 'cancelled' where id = :c and status = 'scheduled' returning id"), {"c": campaign_id}
            )
        ).first()
        if r is None:
            raise ApiError(409, "wrong_state", "Only a scheduled campaign can be cancelled.")
        await conn.execute(
            text(
                "update message_deliveries set status = 'skipped', error = 'Campaign cancelled' where campaign_id = :c and status = 'queued'"
            ),
            {"c": campaign_id},
        )
        return await messaging_payload(conn, tid)


@router.get("/webhooks/whatsapp")
async def webhook_verify(
    mode: str = Query(alias="hub.mode", default=""),
    token: str = Query(alias="hub.verify_token", default=""),
    challenge: str = Query(alias="hub.challenge", default=""),
):
    """Meta's one-time check when the webhook is set up: echo the challenge if the verify token is one of ours."""
    async with tx() as conn:
        ok = (
            mode == "subscribe"
            and token
            and (await conn.execute(text("select app.channel_verify_token_exists(:t)"), {"t": token})).scalar()
        )
    if not ok:
        raise ApiError(403, "forbidden", "Not a known webhook.")
    return Response(content=challenge[:200], media_type="text/plain")


@router.post("/webhooks/whatsapp")
async def webhook(request: Request):
    """Statuses and replies from Meta. Signed with the restaurant's app secret; anything unsigned is ignored."""
    raw = await request.body()
    try:
        payload = await request.json()
    except ValueError:
        raise ApiError(400, "bad_request", "Not JSON.") from None
    for entry in payload.get("entry", []):
        for change in entry.get("changes", []):
            value = change.get("value") or {}
            number_id = (value.get("metadata") or {}).get("phone_number_id")
            async with tx() as conn:
                ch = (
                    await conn.execute(text("select tenant_id, app_secret_enc from app.channel_by_number(:n)"), {"n": str(number_id or "")})
                ).first()
            secret = streams.unseal(ch.app_secret_enc) if ch and ch.app_secret_enc else None
            if not ch or not secret or not messaging.signature_ok(secret, raw, request.headers.get("x-hub-signature-256")):
                continue
            for st in value.get("statuses", []):
                err = (st.get("errors") or [{}])[0].get("title") if st.get("status") == "failed" else None
                await messaging.apply_status(str(st.get("id")), str(st.get("status")), err)
            for msg in value.get("messages", []):
                body = ((msg.get("text") or {}).get("body") or "").strip().upper()
                if body in ("STOP", "UNSUBSCRIBE", "STOP ALL"):
                    await messaging.opt_out(ch.tenant_id, "+" + str(msg.get("from", "")).lstrip("+"))
    return {"ok": True}


# --- Customer & Growth dashboard -------------------------------------------------------------------------------


@router.get("/growth/summary")
async def growth_summary(p: Principal = Depends(current_principal)):
    """Real counts from this restaurant's records. Repeat figures count identified members only."""
    tid = p.require_role(*MANAGERS)
    async with tx(tid, p.user_id) as conn:
        q = lambda sql: conn.execute(text(sql))  # noqa: E731
        members_row = (
            await q(
                "select count(*) total, count(*) filter (where created_at > now() - interval '30 days') new_30, count(*) filter (where visit_count >= 2) repeat from customers where deleted_at is null"
            )
        ).one()
        visits = (
            await q("select count(*) from dining_sessions where customer_id is not null and opened_at > now() - interval '30 days'")
        ).scalar_one()
        repeat_sales = (await q(
            "select coalesce(sum(b.total_paise), 0)::bigint from bills b join dining_sessions s on s.id = b.session_id join customers c on c.id = s.customer_id "
            "where b.status = 'paid' and b.paid_at > now() - interval '30 days' and c.visit_count >= 2"
        )).scalar_one()  # fmt: skip
        rewards = (
            await q(
                "select count(*) filter (where created_at > now() - interval '30 days') issued, count(*) filter (where status = 'redeemed' and redeemed_at > now() - interval '30 days') redeemed from customer_rewards"
            )
        ).one()
        refs = (
            await q(
                "select count(*) filter (where status = 'joined') joined, count(*) filter (where status = 'qualified') qualified from referral_events where created_at > now() - interval '30 days'"
            )
        ).one()
        msgs = {
            r.status: r.n
            for r in (
                await q(
                    "select status, count(*) n from message_deliveries where created_at > now() - interval '30 days' and trigger <> 'test' group by status"
                )
            ).all()
        }
        opt_outs = (
            await q(
                "select count(*) from customer_consents where granted = false and created_at > now() - interval '30 days' and source in ('whatsapp_reply', 'guest_app')"
            )
        ).scalar_one()
        fb = (
            await q(
                "select round(avg(food), 1) food, round(avg(service), 1) service, count(*) filter (where complaint and resolved_at is null) open from feedback where created_at > now() - interval '30 days'"
            )
        ).one()
        takeaway = (
            await q(
                "select count(*) filter (where pickup_state = 'ready') ready, count(*) filter (where opened_at > now() - interval '30 days') orders_30 from dining_sessions where kind = 'takeaway'"
            )
        ).one()
    return {
        "members": dict(members_row._mapping), "identified_visits_30": visits, "repeat_sales_paise_30": repeat_sales,
        "rewards_30": dict(rewards._mapping), "referrals_30": dict(refs._mapping), "messages_30": msgs, "opt_outs_30": opt_outs,
        "feedback_30": dict(fb._mapping), "takeaway": dict(takeaway._mapping), "since": (datetime.now(UTC) - timedelta(days=30)).date().isoformat(),
    }  # fmt: skip
