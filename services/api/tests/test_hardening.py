"""Things that must hold on a public server."""

from app import ratelimit
from app.config import get_settings

from .conftest import signup


async def test_gateway_endpoints_vanish_when_online_payments_are_off(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "payment_provider", "none")
    r = await client.post(
        "/api/v1/payments/webhook/sandbox", content=b"{}", headers={"content-type": "application/json", "x-dc-signature": "x"}
    )
    assert r.status_code == 404
    assert (await client.get("/api/v1/pay/sandbox/anything")).status_code == 404


async def test_restaurant_lookup_by_address_is_rate_limited(client, monkeypatch):
    me = await signup(client)
    monkeypatch.setattr(get_settings(), "rate_limit_enabled", True)
    ratelimit.reset()
    codes = [(await client.get("/api/v1/public/tenant", params={"host": me["active"]["host"]})).status_code for _ in range(62)]
    ratelimit.reset()
    assert codes[:60] == [200] * 60 and codes[60:] == [429, 429]


def test_rate_limiter_forgets_old_callers(monkeypatch):
    monkeypatch.setattr(get_settings(), "rate_limit_enabled", True)
    monkeypatch.setattr(ratelimit, "MAX_KEYS", 100)
    ratelimit.reset()
    clock = [1000.0]
    monkeypatch.setattr(ratelimit.time, "monotonic", lambda: clock[0])
    for n in range(150):
        ratelimit.hit("t", f"ip{n}", 5, 60)
    clock[0] += 7200
    ratelimit.hit("t", "fresh", 5, 60)
    assert len(ratelimit._hits) == 1
    ratelimit.reset()
