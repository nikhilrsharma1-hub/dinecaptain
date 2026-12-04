"""Web Push to staff phones: a task for you, an escalation, food ready to serve.

Standard Web Push (RFC 8291 message encryption, RFC 8292 VAPID), written on the `cryptography` package already used
here, so there is no extra dependency. Messages are queued in the same transaction as the task they describe and sent
by the scheduler a few seconds later, so a slow push service never delays the floor. Push is a convenience on top of
the live screens: when it fails, nothing is lost.

Only the browsers' own push services are ever contacted (see PUSH_HOSTS), never an address taken from a request.
"""

import base64
import json
import os
import time
import uuid
from urllib.parse import urlsplit

import httpx
import structlog
from cryptography.hazmat.primitives import hashes, hmac, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from sqlalchemy import text

from .config import get_settings
from .db import tx

log = structlog.get_logger("push")

# The push services of Chrome/Android/Edge, Firefox, Safari/iOS and Windows.
PUSH_HOSTS = (
    "fcm.googleapis.com",
    "updates.push.services.mozilla.com",
    "push.services.mozilla.com",
    "web.push.apple.com",
    "notify.windows.com",
)
TTL_SECONDS = 120  # a call for service is useless after a couple of minutes
MAX_FAILURES = 5
TO_USERS = "select s.id, s.endpoint, s.p256dh, s.auth from push_subscriptions s where s.user_id = any(:u)"
TO_LEADS = (
    "select s.id, s.endpoint, s.p256dh, s.auth from push_subscriptions s where s.user_id in "
    "(select user_id from tenant_memberships where status = 'active' and role in ('owner', 'manager', 'captain'))"
)


def b64u(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def unb64u(data: str) -> bytes:
    return base64.urlsafe_b64decode(data + "=" * (-len(data) % 4))


def allowed_endpoint(url: str) -> bool:
    p = urlsplit(url)
    host = (p.hostname or "").lower()
    return p.scheme == "https" and not p.username and not p.port and any(host == h or host.endswith("." + h) for h in PUSH_HOSTS)


def _vapid_key() -> ec.EllipticCurvePrivateKey | None:
    raw = get_settings().vapid_private_key
    if not raw:
        return None
    return ec.derive_private_key(int.from_bytes(unb64u(raw), "big"), ec.SECP256R1())


def public_key() -> str | None:
    """The VAPID public key browsers subscribe with (uncompressed point, base64url)."""
    key = _vapid_key()
    if key is None:
        return None
    return b64u(key.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint))


def enabled() -> bool:
    return bool(get_settings().vapid_private_key)


def _hkdf(salt: bytes, ikm: bytes, info: bytes, length: int) -> bytes:
    h = hmac.HMAC(salt, hashes.SHA256())
    h.update(ikm)
    prk = h.finalize()
    h = hmac.HMAC(prk, hashes.SHA256())
    h.update(info + b"\x01")
    return h.finalize()[:length]


def encrypt(
    payload: bytes, p256dh: str, auth: str, *, salt: bytes | None = None, server_key: ec.EllipticCurvePrivateKey | None = None
) -> bytes:
    """RFC 8291 aes128gcm: one record holding the whole message."""
    ua_public = unb64u(p256dh)
    auth_secret = unb64u(auth)
    server_key = server_key or ec.generate_private_key(ec.SECP256R1())
    as_public = server_key.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    shared = server_key.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), ua_public))
    ikm = _hkdf(auth_secret, shared, b"WebPush: info\x00" + ua_public + as_public, 32)
    salt = salt or os.urandom(16)
    cek = _hkdf(salt, ikm, b"Content-Encoding: aes128gcm\x00", 16)
    nonce = _hkdf(salt, ikm, b"Content-Encoding: nonce\x00", 12)
    body = AESGCM(cek).encrypt(nonce, payload + b"\x02", None)
    return salt + (4096).to_bytes(4, "big") + bytes([len(as_public)]) + as_public + body


def vapid_header(endpoint: str) -> str:
    key = _vapid_key()
    assert key is not None
    p = urlsplit(endpoint)
    header = b64u(json.dumps({"typ": "JWT", "alg": "ES256"}).encode())
    claims = b64u(
        json.dumps({"aud": f"{p.scheme}://{p.netloc}", "exp": int(time.time()) + 12 * 3600, "sub": "mailto:ops@dinecaptain.com"}).encode()
    )
    signing = f"{header}.{claims}".encode()
    r, s = decode_dss_signature(key.sign(signing, ec.ECDSA(hashes.SHA256())))
    jwt = f"{header}.{claims}.{b64u(r.to_bytes(32, 'big') + s.to_bytes(32, 'big'))}"
    return f"vapid t={jwt}, k={public_key()}"


async def queue(conn, tid: uuid.UUID, users: list, title: str, body: str, url: str, tag: str) -> None:
    """Queue a notification for these people, in the caller's transaction. An empty list means the floor leads."""
    if not enabled():
        return
    await conn.execute(
        text("insert into push_outbox (tenant_id, users, title, body, url, tag) values (:t, :u, :ti, :b, :url, :tag)"),
        {"t": tid, "u": [u for u in users if u], "ti": title[:80], "b": body[:160], "url": url[:200], "tag": tag[:60]},
    )


async def _send(client: httpx.AsyncClient, sub, message: bytes) -> str:
    if not allowed_endpoint(sub.endpoint):
        return "gone"
    try:
        r = await client.post(
            sub.endpoint,
            content=encrypt(message, sub.p256dh, sub.auth),
            headers={
                "content-encoding": "aes128gcm",
                "ttl": str(TTL_SECONDS),
                "urgency": "high",
                "authorization": vapid_header(sub.endpoint),
            },
        )
    except httpx.HTTPError:
        return "failed"
    if r.status_code in (404, 410):
        return "gone"  # the phone unsubscribed or the app was removed
    return "ok" if r.status_code < 300 else "failed"


async def drain(limit: int = 50) -> int:
    """One scheduler tick: send what is queued. Per restaurant, rows claimed with SKIP LOCKED."""
    if not enabled():
        return 0
    async with tx() as conn:
        tenants = [r.tenant_id for r in (await conn.execute(text("select tenant_id from app.tenants_with_push()"))).all()]
    sent = 0
    async with httpx.AsyncClient(timeout=6, follow_redirects=False, trust_env=False) as client:
        for tid in tenants:
            async with tx(tid) as conn:
                rows = (
                    await conn.execute(
                        text("select id, users, title, body, url, tag from push_outbox order by id limit :n for update skip locked"),
                        {"n": limit},
                    )
                ).all()
                for row in rows:
                    query = TO_USERS if row.users else TO_LEADS
                    subs = (await conn.execute(text(query), {"u": row.users})).all()
                    message = json.dumps({"title": row.title, "body": row.body, "url": row.url, "tag": row.tag}).encode()
                    for sub in subs:
                        result = await _send(client, sub, message)
                        if result == "ok":
                            sent += 1
                            await conn.execute(
                                text("update push_subscriptions set last_ok_at = now(), failures = 0 where id = :id"), {"id": sub.id}
                            )
                        elif result == "gone":
                            await conn.execute(text("delete from push_subscriptions where id = :id"), {"id": sub.id})
                        else:
                            await conn.execute(text("update push_subscriptions set failures = failures + 1 where id = :id"), {"id": sub.id})
                    await conn.execute(text("delete from push_outbox where id = :id"), {"id": row.id})
                await conn.execute(text("delete from push_subscriptions where failures >= :m"), {"m": MAX_FAILURES})
                # Anything older than its usefulness is dropped rather than sent late.
                await conn.execute(text("delete from push_outbox where created_at < now() - interval '5 minutes'"))
    if sent:
        log.info("push_sent", count=sent)
    return sent
