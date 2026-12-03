"""WhatsApp-only customer messaging through the restaurant's own WhatsApp Business connection.

Everything goes through message_deliveries: a trigger enqueues one row with a dedupe key (so it can't send twice),
and the background loop sends due rows. At send time a marketing message re-checks consent, respects quiet hours
(21:00-09:00, the restaurant's time) and a frequency cap (2 per member per 7 days). A disconnected channel keeps the
work queued and retries later; it is never marked sent unless the provider accepted it. Statuses then follow the
provider's webhook (sent, delivered, read, failed). A reply of STOP opts the member out of marketing at once.

Providers: 'test' records the message as sent without contacting anyone (clearly labelled in the app), for trying
the flows; 'meta' uses the WhatsApp Business Platform (Cloud API) with approved templates. The Meta adapter follows
the published API and has not been run against a live account yet.
"""

import hashlib
import hmac
import re
import uuid
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import httpx
import structlog
from sqlalchemy import text

from . import streams
from .db import tx

log = structlog.get_logger("messaging")

GRAPH = "https://graph.facebook.com/v21.0"
BACKOFF = [60, 300, 1800, 7200]  # seconds after each failed attempt
MAX_ATTEMPTS = 5
QUIET_FROM, QUIET_TO = 21, 9
FREQUENCY_CAP = 2  # marketing messages per member per 7 days
VAR_RE = re.compile(r"\{\{\s*([a-z_]+)\s*\}\}")

DEFAULT_TEMPLATES = {
    "welcome": ("transactional", "Welcome to {{restaurant}}, {{name}}! Your rewards are ready: {{link}}"),
    "pickup_ready": ("transactional", "{{name}}, your order {{code}} at {{restaurant}} is ready to collect. {{link}}"),
    "order_received": (
        "transactional",
        "Thanks {{name}}! {{restaurant}} has your takeaway order {{code}}, ready around {{time}}. {{link}}",
    ),
    "feedback": ("marketing", "Thank you for visiting {{restaurant}}, {{name}}. How was it? {{link}} Reply STOP to opt out."),
    "birthday": ("marketing", "Happy birthday from {{restaurant}}, {{name}}! A treat is waiting for you: {{link}} Reply STOP to opt out."),
    "reward_expiring": (
        "marketing",
        '{{name}}, your reward "{{reward}}" at {{restaurant}} expires on {{date}}. {{link}} Reply STOP to opt out.',
    ),
    "inactive": ("marketing", "We miss you at {{restaurant}}, {{name}}! {{link}} Reply STOP to opt out."),
    "milestone": ("marketing", "{{name}}, you've reached {{points}} points at {{restaurant}}! {{link}} Reply STOP to opt out."),
}


def variables(body: str) -> list[str]:
    """Template variables in the order they appear: Meta templates take positional parameters {{1}}, {{2}} ..."""
    seen: list[str] = []
    for v in VAR_RE.findall(body):
        if v not in seen:
            seen.append(v)
    return seen


def render(body: str, vars: dict) -> str:
    return VAR_RE.sub(lambda m: str(vars.get(m.group(1), "")), body)


async def ensure_templates(conn, tid: uuid.UUID) -> None:
    for key, (purpose, body) in DEFAULT_TEMPLATES.items():
        await conn.execute(
            text(
                "insert into message_templates (tenant_id, key, provider_name, body, purpose) values (:t, :k, :n, :b, :p) "
                "on conflict (tenant_id, key) do nothing"
            ),
            {"t": tid, "k": key, "n": f"dinecaptain_{key}", "b": body, "p": purpose},
        )


async def channel(conn) -> dict:
    r = (
        (
            await conn.execute(
                text(
                    "select provider, status, display_number, phone_number_id, access_token_enc, app_secret_enc, verify_token, last_error, connected_at from communication_channels"
                )
            )
        )
        .mappings()
        .first()
    )
    return dict(r) if r else {"provider": "none", "status": "disconnected", "display_number": None, "phone_number_id": None, "access_token_enc": None,
                              "app_secret_enc": None, "verify_token": None, "last_error": None, "connected_at": None}  # fmt: skip


async def consent(conn, customer_id: uuid.UUID | None) -> bool:
    if customer_id is None:
        return False
    r = (
        await conn.execute(
            text("select granted from customer_consents where customer_id = :c order by created_at desc limit 1"), {"c": customer_id}
        )
    ).scalar()
    return bool(r)


async def enqueue(conn, tid: uuid.UUID, *, phone: str | None, template_key: str, trigger: str, dedupe_key: str, vars: dict,
                  customer_id: uuid.UUID | None = None, campaign_id: uuid.UUID | None = None, at: datetime | None = None) -> bool:  # fmt: skip
    """Queue one message. Returns False if this trigger already queued it, or there's nowhere to send."""
    if not phone:
        return False
    await ensure_templates(conn, tid)
    purpose = (await conn.execute(text("select purpose from message_templates where key = :k"), {"k": template_key})).scalar()
    if purpose is None:
        return False
    if purpose == "marketing" and not await consent(conn, customer_id):
        return False  # never even queue marketing for someone who hasn't said yes
    import json

    r = (
        await conn.execute(
            text(
                "insert into message_deliveries (tenant_id, customer_id, phone, purpose, trigger, campaign_id, template_key, vars, dedupe_key, next_attempt_at) "
                "values (:t, :c, :p, :pur, :tr, :camp, :k, cast(:v as jsonb), :d, :at) on conflict (tenant_id, dedupe_key) do nothing returning id"
            ),
            {"t": tid, "c": customer_id, "p": phone, "pur": purpose, "tr": trigger, "camp": campaign_id, "k": template_key,
             "v": json.dumps(vars, default=str), "d": dedupe_key, "at": at or datetime.now(UTC)},
        )
    ).first()  # fmt: skip
    return r is not None


# --- Providers -------------------------------------------------------------------------------------------------


class SendError(Exception):
    def __init__(self, message: str, permanent: bool = False):
        super().__init__(message)
        self.permanent = permanent


async def _send_meta(ch: dict, tpl, to: str, vars: dict) -> str:
    token = streams.unseal(ch["access_token_enc"] or "")
    if not token or not ch["phone_number_id"]:
        raise SendError("The WhatsApp connection is missing its access details.")
    params = [{"type": "text", "text": str(vars.get(k, ""))[:1000]} for k in variables(tpl.body)]
    payload = {
        "messaging_product": "whatsapp",
        "to": to.lstrip("+"),
        "type": "template",
        "template": {
            "name": tpl.provider_name,
            "language": {"code": tpl.language},
            "components": [{"type": "body", "parameters": params}] if params else [],
        },
    }
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            r = await client.post(f"{GRAPH}/{ch['phone_number_id']}/messages", json=payload, headers={"authorization": f"Bearer {token}"})
    except httpx.HTTPError as e:
        raise SendError(f"Couldn't reach WhatsApp: {type(e).__name__}") from e
    if r.status_code >= 400:
        try:
            err = r.json().get("error", {})
        except ValueError:
            err = {}
        raise SendError(
            f"WhatsApp refused it: {err.get('message', r.status_code)}", permanent=400 <= r.status_code < 500 and r.status_code != 429
        )
    mid = (r.json().get("messages") or [{}])[0].get("id")
    if not mid:
        raise SendError("WhatsApp didn't return a message id.")
    return mid


async def send_one(ch: dict, tpl, to: str, vars: dict) -> str:
    if ch["provider"] == "test":
        return f"test-{uuid.uuid4().hex}"
    if ch["provider"] == "meta":
        return await _send_meta(ch, tpl, to, vars)
    raise SendError("WhatsApp isn't connected.")


# --- Sending ---------------------------------------------------------------------------------------------------


def _marker(conn, delivery_id):
    async def mark(status: str, error: str | None = None, provider_message_id: str | None = None, attempts: int | None = None) -> None:
        await conn.execute(
            text(
                "update message_deliveries set status = :s, error = :e, provider_message_id = coalesce(:pid, provider_message_id), "
                "attempts = coalesce(:n, attempts), updated_at = now() where id = :id"
            ),
            {"s": status, "e": error, "pid": provider_message_id, "n": attempts, "id": delivery_id},
        )

    return mark


def _quiet(now_local: datetime) -> bool:
    return now_local.hour >= QUIET_FROM or now_local.hour < QUIET_TO


def _after_quiet(now_local: datetime) -> datetime:
    nxt = now_local.replace(hour=QUIET_TO, minute=0, second=0, microsecond=0)
    if now_local.hour >= QUIET_FROM:
        nxt += timedelta(days=1)
    return nxt.astimezone(UTC)


async def _tz(conn) -> ZoneInfo:
    name = (
        await conn.execute(text("select timezone from outlets where archived_at is null order by created_at limit 1"))
    ).scalar() or "Asia/Kolkata"
    try:
        return ZoneInfo(name)
    except Exception:  # noqa: BLE001 - a bad name must not stop messaging
        return ZoneInfo("Asia/Kolkata")


async def dispatch(tid: uuid.UUID, limit: int = 50) -> int:
    """Send this restaurant's due messages. Returns how many were handled."""
    async with tx(tid) as conn:
        ch = await channel(conn)
        tz = await _tz(conn)
        rows = (
            await conn.execute(
                text(
                    "select id, customer_id, phone, purpose, template_key, vars, attempts from message_deliveries "
                    "where status = 'queued' and next_attempt_at <= now() order by next_attempt_at limit :n for update skip locked"
                ),
                {"n": limit},
            )
        ).all()
        if rows and (ch["provider"] == "none" or ch["status"] != "connected"):
            # Keep the work; try again in 10 minutes. The owner sees the queue and the reason.
            await conn.execute(
                text(
                    "update message_deliveries set next_attempt_at = now() + interval '10 minutes', error = 'WhatsApp isn''t connected' where id = any(:ids)"
                ),
                {"ids": [r.id for r in rows]},
            )
            return len(rows)
        now_local = datetime.now(tz)
        for r in rows:
            mark = _marker(conn, r.id)

            tpl = (
                await conn.execute(
                    text("select provider_name, language, body, approved from message_templates where key = :k"), {"k": r.template_key}
                )
            ).first()
            if tpl is None:
                await mark("failed", "The template no longer exists.")
                continue
            if ch["provider"] == "meta" and not tpl.approved:
                await mark("failed", "This template isn't marked as approved by WhatsApp.")
                continue
            if r.purpose == "marketing":
                if not await consent(conn, r.customer_id):
                    await mark("opted_out", "No WhatsApp consent at send time.")
                    continue
                if _quiet(now_local):
                    await conn.execute(
                        text("update message_deliveries set next_attempt_at = :at where id = :id"),
                        {"at": _after_quiet(now_local), "id": r.id},
                    )
                    continue
                recent = (
                    await conn.execute(
                        text(
                            "select count(*) from message_deliveries where customer_id = :c and purpose = 'marketing' "
                            "and status in ('sent', 'delivered', 'read') and updated_at > now() - interval '7 days'"
                        ),
                        {"c": r.customer_id},
                    )
                ).scalar_one()
                if recent >= FREQUENCY_CAP:
                    await mark("skipped", f"Frequency cap: {FREQUENCY_CAP} offers in 7 days already.")
                    continue
            try:
                mid = await send_one(ch, tpl, r.phone, r.vars or {})
            except SendError as e:
                n = r.attempts + 1
                if e.permanent or n >= MAX_ATTEMPTS:
                    await mark("failed", str(e)[:500], attempts=n)
                else:
                    await conn.execute(
                        text(
                            "update message_deliveries set attempts = :n, error = :e, next_attempt_at = now() + make_interval(secs => :b), updated_at = now() where id = :id"
                        ),
                        {"n": n, "e": str(e)[:500], "b": BACKOFF[min(n - 1, len(BACKOFF) - 1)], "id": r.id},
                    )
                continue
            await mark("sent", None, provider_message_id=mid, attempts=r.attempts + 1)
        return len(rows)


# --- Automations (daily kinds) and campaigns -------------------------------------------------------------------


async def run_automations(conn, tid: uuid.UUID, base_url: str) -> None:
    rules = {
        r.trigger: r
        for r in (await conn.execute(text("select trigger, enabled, offset_days, offer_id from automation_rules where enabled"))).all()
    }
    name = (await conn.execute(text("select name from tenants"))).scalar_one()
    today = datetime.now(await _tz(conn)).date()
    if "birthday" in rules:
        target = today + timedelta(days=rules["birthday"].offset_days)
        rows = (
            await conn.execute(
                text("select id, name, phone from customers where deleted_at is null and birthday = :b"), {"b": target.strftime("%m-%d")}
            )
        ).all()
        for c in rows:
            await enqueue(conn, tid, phone=c.phone, customer_id=c.id, template_key="birthday", trigger="birthday",
                          dedupe_key=f"birthday:{c.id}:{target.year}", vars={"name": c.name, "restaurant": name, "link": f"{base_url}/rewards"})  # fmt: skip
    if "reward_expiring" in rules:
        days = rules["reward_expiring"].offset_days or 3
        rows = (
            await conn.execute(
                text(
                    "select r.id, r.title, r.valid_until, c.id cid, c.name, c.phone from customer_rewards r join customers c on c.id = r.customer_id "
                    "where r.status = 'available' and c.deleted_at is null and r.valid_until between now() and now() + make_interval(days => :d)"
                ),
                {"d": days},
            )
        ).all()
        for r in rows:
            await enqueue(conn, tid, phone=r.phone, customer_id=r.cid, template_key="reward_expiring", trigger="reward_expiring", dedupe_key=f"expiring:{r.id}",
                          vars={"name": r.name, "restaurant": name, "reward": r.title, "date": r.valid_until.date().isoformat(), "link": f"{base_url}/rewards"})  # fmt: skip
    if "inactive" in rules:
        days = max(rules["inactive"].offset_days, 30)
        rows = (
            await conn.execute(
                text(
                    "select id, name, phone from customers where deleted_at is null and last_visit_at < now() - make_interval(days => :d)"
                ),
                {"d": days},
            )
        ).all()
        for c in rows:
            # At most once per 30-day period per member.
            await enqueue(conn, tid, phone=c.phone, customer_id=c.id, template_key="inactive", trigger="inactive",
                          dedupe_key=f"inactive:{c.id}:{today.toordinal() // 30}", vars={"name": c.name, "restaurant": name, "link": f"{base_url}/rewards"})  # fmt: skip


async def launch_due_campaigns(conn, tid: uuid.UUID, base_url: str) -> None:
    from .routers.members import SEGMENTS

    name = (await conn.execute(text("select name from tenants"))).scalar_one()
    due = (
        await conn.execute(
            text(
                "select id, template_id, segment from campaigns where status = 'scheduled' and scheduled_at <= now() for update skip locked"
            )
        )
    ).all()
    for c in due:
        key = (await conn.execute(text("select key from message_templates where id = :t"), {"t": c.template_id})).scalar_one()
        where = SEGMENTS.get(c.segment, "false")
        sql = "select c.id, c.name, c.phone from customers c where c.deleted_at is null and (" + where + ")"  # noqa: S608 - segment from a fixed list
        n = 0
        for m in (await conn.execute(text(sql))).all():
            if await enqueue(conn, tid, phone=m.phone, customer_id=m.id, template_key=key, trigger="campaign", campaign_id=c.id,
                             dedupe_key=f"campaign:{c.id}:{m.id}", vars={"name": m.name, "restaurant": name, "link": f"{base_url}/rewards"}):  # fmt: skip
                n += 1
        await conn.execute(
            text("update campaigns set status = 'sent', sent_at = now(), audience_count = :n where id = :c"), {"n": n, "c": c.id}
        )


async def tick() -> None:
    """Background: campaigns due, daily automations (deduplicated, so running often is harmless), then sending."""
    from .routers.qrkit import site_url

    async with tx() as conn:
        tenants = (await conn.execute(text("select tenant_id from app.tenants_with_due_messages()"))).scalars().all()
    for tid in tenants:
        try:
            async with tx(tid) as conn:
                host = (
                    await conn.execute(text("select hostname from tenant_domains where kind = 'default' and status = 'active'"))
                ).scalar()
                base = site_url(host) if host else ""
                await launch_due_campaigns(conn, tid, base)
                await run_automations(conn, tid, base)
            await dispatch(tid)
        except Exception as e:  # noqa: BLE001 - one restaurant's problem must not stop the others
            log.warning("messaging_tick_failed", error=type(e).__name__)


# --- Provider webhook ------------------------------------------------------------------------------------------


def signature_ok(app_secret: str, body: bytes, header: str | None) -> bool:
    if not header or not header.startswith("sha256="):
        return False
    expected = hmac.new(app_secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, header.removeprefix("sha256="))


RANK = {"queued": 0, "sent": 1, "delivered": 2, "read": 3}


async def apply_status(provider_id: str, status: str, error: str | None) -> None:
    async with tx() as conn:
        r = (await conn.execute(text("select tenant_id, delivery_id from app.delivery_by_provider_id(:p)"), {"p": provider_id})).first()
    if r is None:
        return
    async with tx(r.tenant_id) as conn:
        cur = (
            await conn.execute(text("select status from message_deliveries where id = :d for update"), {"d": r.delivery_id})
        ).scalar_one()
        if status == "failed":
            await conn.execute(
                text("update message_deliveries set status = 'failed', error = :e, updated_at = now() where id = :d"),
                {"d": r.delivery_id, "e": (error or "Failed")[:500]},
            )
        elif status in RANK and RANK.get(cur, -1) < RANK[status]:  # statuses can arrive out of order; never step back
            await conn.execute(
                text("update message_deliveries set status = :s, updated_at = now() where id = :d"), {"d": r.delivery_id, "s": status}
            )


async def opt_out(tid: uuid.UUID, phone: str) -> None:
    from .routers.members import record_consent

    async with tx(tid) as conn:
        c = (await conn.execute(text("select id from customers where phone = :p and deleted_at is null"), {"p": phone})).scalar()
        if c is None:
            return
        await record_consent(conn, tid, c, False, "whatsapp_reply")
        await conn.execute(
            text(
                "update message_deliveries set status = 'opted_out', error = 'Replied STOP', updated_at = now() where customer_id = :c and status = 'queued' and purpose = 'marketing'"
            ),
            {"c": c},
        )


async def automation_on(conn, trigger: str) -> bool:
    return bool((await conn.execute(text("select enabled from automation_rules where trigger = :t"), {"t": trigger})).scalar())
