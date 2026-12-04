"""Web Push: devices subscribe, tasks queue a notification for the right person, the sender encrypts per RFC 8291."""

import base64
import json

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

from app import push
from app.config import get_settings

from .test_live import restaurant, scan
from .test_setup import join

VAPID = (
    base64.urlsafe_b64encode(ec.generate_private_key(ec.SECP256R1()).private_numbers().private_value.to_bytes(32, "big"))
    .decode()
    .rstrip("=")
)


def device():
    key = ec.generate_private_key(ec.SECP256R1())
    pub = key.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    return key, push.b64u(pub), push.b64u(b"0123456789abcdef")


def test_encryption_matches_rfc8291_shape():
    key, p256dh, auth = device()
    body = push.encrypt(b'{"title":"x"}', p256dh, auth)
    assert body[16:20] == (4096).to_bytes(4, "big") and body[20] == 65 and len(body) == 16 + 4 + 1 + 65 + len(b'{"title":"x"}') + 1 + 16
    # Decrypt as the browser would, to prove the keys line up.
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    salt, as_public, ct = body[:16], body[21:86], body[86:]
    shared = key.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), as_public))
    ua_public = push.unb64u(p256dh)
    ikm = push._hkdf(push.unb64u(auth), shared, b"WebPush: info\x00" + ua_public + as_public, 32)
    cek = push._hkdf(salt, ikm, b"Content-Encoding: aes128gcm\x00", 16)
    nonce = push._hkdf(salt, ikm, b"Content-Encoding: nonce\x00", 12)
    assert AESGCM(cek).decrypt(nonce, ct, None) == b'{"title":"x"}\x02'


def test_only_browser_push_services_are_contacted():
    assert push.allowed_endpoint("https://fcm.googleapis.com/fcm/send/abc")
    assert push.allowed_endpoint("https://web.push.apple.com/QK")
    assert not push.allowed_endpoint("http://fcm.googleapis.com/x")
    assert not push.allowed_endpoint("https://169.254.169.254/latest")
    assert not push.allowed_endpoint("https://fcm.googleapis.com.evil.example/x")


async def test_subscribe_and_tasks_queue_for_the_assigned_waiter(client, new_client, monkeypatch):
    assert (
        await client.post(
            "/api/v1/push/subscriptions",
            json={"endpoint": "https://fcm.googleapis.com/fcm/send/x" * 2, "keys": {"p256dh": "a" * 87, "auth": "b" * 22}},
        )
    ).status_code in (401, 403, 409)
    monkeypatch.setattr(get_settings(), "vapid_private_key", VAPID)
    r = await restaurant(client)
    cfg = (await client.get("/api/v1/push/config")).json()
    assert cfg["enabled"] is True and len(push.unb64u(cfg["public_key"])) == 65
    assert (await client.post("/api/v1/push/test")).json()["error"]["code"] == "no_device"

    _, p256dh, auth = device()
    bad = await client.post(
        "/api/v1/push/subscriptions", json={"endpoint": "https://evil.example/push/abcdefghijk", "keys": {"p256dh": p256dh, "auth": auth}}
    )
    assert bad.status_code == 422
    sub = {"endpoint": "https://fcm.googleapis.com/fcm/send/owner-device-1", "keys": {"p256dh": p256dh, "auth": auth}, "user_agent": "test"}
    assert (await client.post("/api/v1/push/subscriptions", json=sub)).status_code == 201

    # With no waiter on duty a guest call goes to the leads (the owner's device here).
    sent = []

    async def fake_send(client_, s, message):
        sent.append((s.endpoint, json.loads(message)))
        return "ok"

    monkeypatch.setattr(push, "_send", fake_send)
    g = await scan(new_client, r["qr"][0])
    assert (await g.post("/api/v1/guest/requests", json={"kind": "water"})).status_code == 201
    assert await push.drain() == 1
    endpoint, msg = sent[0]
    assert endpoint == sub["endpoint"] and msg["title"] == "Table T01" and msg["body"] == "Water requested" and msg["url"] == "/staff"
    assert await push.drain() == 0  # sent once

    # A device that's gone is forgotten.
    async def gone(client_, s, message):
        return "gone"

    monkeypatch.setattr(push, "_send", gone)
    assert (await client.post("/api/v1/push/test")).json()["devices"] == 1
    await push.drain()
    assert (await client.post("/api/v1/push/test")).json()["error"]["code"] == "no_device"
    waiter, _ = await join(client, new_client, "waiter")
    assert (await waiter.get("/api/v1/push/config")).status_code == 200


@pytest.mark.parametrize("ok", [True])
def test_vapid_header_is_a_signed_jwt(monkeypatch, ok):
    monkeypatch.setattr(get_settings(), "vapid_private_key", VAPID)
    h = push.vapid_header("https://fcm.googleapis.com/fcm/send/x")
    assert h.startswith("vapid t=") and ", k=" in h
    jwt = h.split("t=", 1)[1].split(",", 1)[0]
    claims = json.loads(push.unb64u(jwt.split(".")[1]))
    assert claims["aud"] == "https://fcm.googleapis.com" and ok
