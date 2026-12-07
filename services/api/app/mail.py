import asyncio
from email.message import EmailMessage

import aiosmtplib
import structlog
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from .config import get_settings
from .db import tx

log = structlog.get_logger("mail")


async def enqueue(conn: AsyncConnection, to: str, subject: str, body: str, kind: str) -> None:
    """Queue in the same transaction as the change that caused it (outbox pattern)."""
    await conn.execute(
        text("insert into app.email_outbox (to_email, subject, body_text, kind) values (:to, :s, :b, :k)"),
        {"to": to, "s": subject, "b": body, "k": kind},
    )


async def _send(to: str, subject: str, body: str) -> None:
    s = get_settings()
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = s.smtp_from, to, subject
    msg.set_content(body)
    await aiosmtplib.send(
        msg,
        hostname=s.smtp_host,
        port=s.smtp_port,
        username=s.smtp_user,
        password=s.smtp_password,
        start_tls=s.smtp_port == 587,
        timeout=20,
    )


async def deliver_pending(limit: int = 20) -> int:
    s = get_settings()
    sent = 0
    async with tx() as conn:
        rows = (
            await conn.execute(
                text(
                    "select id, to_email, subject, body_text, kind from app.email_outbox "
                    "where sent_at is null and attempts < 5 order by id limit :n for update skip locked"
                ),
                {"n": limit},
            )
        ).all()
        for r in rows:
            try:
                if s.smtp_host:
                    await _send(r.to_email, r.subject, r.body_text)
                    note = None
                elif not s.is_prod:
                    # No SMTP on a developer machine: log it so the developer can follow the link.
                    log.info("email.dev_logged", to=r.to_email, kind=r.kind, subject=r.subject, body=r.body_text)
                    note = "dev: logged, not sent"
                else:
                    # A live server without SMTP never writes an email's contents (links, codes) to its logs.
                    log.info("email.not_sent_no_smtp", kind=r.kind)
                    note = "no SMTP: not sent"
                await conn.execute(
                    text(
                        "update app.email_outbox set sent_at = now(), attempts = attempts + 1, last_error = :e, "
                        "body_text = case when kind = 'password_reset' then '(reset link removed)' else body_text end where id = :id"
                    ),
                    {"id": r.id, "e": note},
                )
                sent += 1
            except Exception as e:  # noqa: BLE001 - record and retry later
                log.warning("email.failed", id=r.id, error=str(e))
                await conn.execute(
                    text("update app.email_outbox set attempts = attempts + 1, last_error = :e where id = :id"),
                    {"id": r.id, "e": str(e)[:500]},
                )
    return sent


async def worker(stop: asyncio.Event) -> None:
    while not stop.is_set():
        try:
            await deliver_pending()
        except Exception as e:  # noqa: BLE001
            log.warning("email.worker_error", error=str(e))
        try:
            await asyncio.wait_for(stop.wait(), timeout=5)
        except TimeoutError:
            pass
