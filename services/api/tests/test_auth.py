import re

from app import ratelimit
from app.config import get_settings

from .conftest import PASSWORD, admin_sql, signup, uniq


async def test_health(client):
    r = await client.get("/api/health")
    assert r.status_code == 200 and r.json()["db"] == "ok"
    assert r.headers["x-request-id"]


async def test_signup_bootstraps_workspace(client):
    me = await signup(client, restaurant_name="Café Mosaic", restaurant_type="cafe")
    assert me["active"]["role"] == "owner"
    assert me["active"]["slug"].startswith("cafe-mosaic")
    assert me["active"]["host"] == f"{me['active']['slug']}.dinecaptain.localhost"
    assert "httponly" in client.cookies.jar._cookies.__repr__().lower() or client.cookies.get("dc_session")
    ob = (await client.get("/api/v1/onboarding")).json()
    assert ob["total"] == 12 and ob["done"] == 0
    outlets = (await client.get("/api/v1/outlets")).json()
    assert [o["name"] for o in outlets] == ["Café Mosaic"]
    # Owner password is stored as Argon2id, never plain text.
    h = admin_sql("select password_hash from auth.users where email = %s", me["_email"])[0][0]
    assert h.startswith("$argon2id$") and PASSWORD not in h


async def test_session_cookie_flags(client):
    tag = uniq()
    r = await client.post(
        "/api/v1/auth/signup",
        json={
            "full_name": "Asha Rao",
            "email": f"{tag}@example.com",
            "password": PASSWORD,
            "restaurant_name": f"Flags {tag}",
            "accept_terms": True,
        },
    )
    cookies = r.headers.get_list("set-cookie")
    session = next(c for c in cookies if c.startswith("dc_session="))
    csrf = next(c for c in cookies if c.startswith("dc_csrf="))
    assert "HttpOnly" in session and "SameSite=lax" in session
    assert "HttpOnly" not in csrf


async def test_duplicate_slug_gets_suffix(client, new_client):
    a = await signup(client, restaurant_name="Same Name Dhaba")
    b = await signup(new_client(), restaurant_name="Same Name Dhaba")
    assert a["active"]["slug"] != b["active"]["slug"]


async def test_explicit_taken_slug_is_field_error(client, new_client):
    a = await signup(client)
    r = await new_client().post(
        "/api/v1/auth/signup",
        json={
            "full_name": "B B",
            "email": f"{uniq()}@example.com",
            "password": PASSWORD,
            "restaurant_name": "Other",
            "slug": a["active"]["slug"],
            "accept_terms": True,
        },
    )
    assert r.status_code == 422 and "slug" in r.json()["error"]["fields"]


async def test_signup_validation(client):
    r = await client.post(
        "/api/v1/auth/signup", json={"full_name": "A", "email": "nope", "password": "short", "restaurant_name": "X", "accept_terms": False}
    )
    assert r.status_code == 422
    f = r.json()["error"]["fields"]
    assert {"full_name", "email", "restaurant_name", "accept_terms"} <= set(f)


async def test_weak_password_rejected(client):
    r = await client.post(
        "/api/v1/auth/signup",
        json={
            "full_name": "Asha",
            "email": f"{uniq()}@example.com",
            "password": "password123",
            "restaurant_name": "Weak Co",
            "accept_terms": True,
        },
    )
    assert r.status_code == 422 and "password" in r.json()["error"]["fields"]


async def test_duplicate_email(client, new_client):
    me = await signup(client)
    r = await new_client().post(
        "/api/v1/auth/signup",
        json={"full_name": "Asha", "email": me["_email"].upper(), "password": PASSWORD, "restaurant_name": "Dup", "accept_terms": True},
    )
    assert r.status_code == 409 and r.json()["error"]["code"] == "email_taken"


async def test_login_logout_cycle(client, new_client):
    me = await signup(client)
    assert (await client.post("/api/v1/auth/logout")).status_code == 204
    assert (await client.get("/api/v1/auth/me")).status_code == 401
    c2 = new_client()
    bad = await c2.post("/api/v1/auth/login", json={"email": me["_email"], "password": "Wrong-password-1"})
    assert bad.status_code == 401 and bad.json()["error"]["code"] == "invalid_credentials"
    unknown = await c2.post("/api/v1/auth/login", json={"email": f"{uniq()}@example.com", "password": PASSWORD})
    assert unknown.json()["error"] == {**bad.json()["error"], "request_id": unknown.json()["error"]["request_id"]}
    ok = await c2.post("/api/v1/auth/login", json={"email": me["_email"].upper(), "password": PASSWORD})
    assert ok.status_code == 200 and ok.json()["active"]["role"] == "owner"


async def test_old_session_token_is_dead_after_logout(client, new_client):
    await signup(client)
    token = client.cookies.get("dc_session")
    await client.post("/api/v1/auth/logout")
    thief = new_client()
    thief.cookies.set("dc_session", token)
    assert (await thief.get("/api/v1/auth/me")).status_code == 401


async def test_csrf_required_for_writes(client, new_client):
    await signup(client)
    raw = new_client()
    raw.cookies.set("dc_session", client.cookies.get("dc_session"))
    r = await raw.patch("/api/v1/tenant", json={"name": "Hijacked"}, headers={"x-csrf-token": "forged"})
    assert r.status_code == 403 and r.json()["error"]["code"] == "csrf_failed"
    # A cross-site form post (non-JSON) is refused outright.
    r = await client.post("/api/v1/auth/logout-all", content="a=b", headers={"content-type": "application/x-www-form-urlencoded"})
    assert r.status_code == 415


async def test_logout_all(client, new_client):
    me = await signup(client)
    other = new_client()
    await other.post("/api/v1/auth/login", json={"email": me["_email"], "password": PASSWORD})
    assert (await other.get("/api/v1/auth/me")).status_code == 200
    await client.post("/api/v1/auth/logout-all")
    assert (await other.get("/api/v1/auth/me")).status_code == 401


async def test_forgot_and_reset(client, new_client):
    me = await signup(client)
    unknown = await new_client().post("/api/v1/auth/forgot", json={"email": f"{uniq()}@example.com"})
    assert unknown.status_code == 202
    r = await new_client().post("/api/v1/auth/forgot", json={"email": me["_email"]})
    assert r.status_code == 202
    mail = (await client.get("/api/v1/dev/outbox", params={"to": me["_email"]})).json()[0]
    assert mail["kind"] == "password_reset"
    token = re.search(r"reset-password#token=([\w-]+)", mail["body_text"]).group(1)
    assert mail["body_text"].count("http://app.test/reset-password#token=") == 1
    c = new_client()
    weak = await c.post("/api/v1/auth/reset", json={"token": token, "password": "abc"})
    assert weak.status_code == 422
    new_pw = "Masala-Dosa-Morning-7"
    assert (await c.post("/api/v1/auth/reset", json={"token": token, "password": new_pw})).status_code == 204
    # Single use, and existing sessions are signed out.
    assert (await c.post("/api/v1/auth/reset", json={"token": token, "password": new_pw})).status_code == 400
    assert (await client.get("/api/v1/auth/me")).status_code == 401
    assert (await c.post("/api/v1/auth/login", json={"email": me["_email"], "password": PASSWORD})).status_code == 401
    assert (await c.post("/api/v1/auth/login", json={"email": me["_email"], "password": new_pw})).status_code == 200


async def test_expired_reset_token(client, new_client):
    me = await signup(client)
    await new_client().post("/api/v1/auth/forgot", json={"email": me["_email"]})
    token = re.search(
        r"token=([\w-]+)", (await client.get("/api/v1/dev/outbox", params={"to": me["_email"]})).json()[0]["body_text"]
    ).group(1)
    admin_sql(
        "update auth.password_resets set expires_at = now() - interval '1 minute' "
        "where user_id = (select id from auth.users where email = %s)",
        me["_email"],
    )
    r = await new_client().post("/api/v1/auth/reset", json={"token": token, "password": "Another-Strong-Pass-9"})
    assert r.status_code == 400


async def test_change_password_keeps_current_session(client, new_client):
    me = await signup(client)
    other = new_client()
    await other.post("/api/v1/auth/login", json={"email": me["_email"], "password": PASSWORD})
    r = await client.post("/api/v1/auth/password", json={"current_password": PASSWORD, "new_password": "Fresh-Chutney-Recipe-3"})
    assert r.status_code == 204
    assert (await client.get("/api/v1/auth/me")).status_code == 200
    assert (await other.get("/api/v1/auth/me")).status_code == 401


async def test_idle_session_expires(client):
    me = await signup(client)
    admin_sql(
        "update auth.sessions set last_seen_at = now() - interval '4 days' where user_id = (select id from auth.users where email = %s)",
        me["_email"],
    )
    assert (await client.get("/api/v1/auth/me")).status_code == 401


async def test_login_rate_limit(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "rate_limit_enabled", True)
    ratelimit.reset()
    email = f"{uniq()}@example.com"
    codes = [(await client.post("/api/v1/auth/login", json={"email": email, "password": "x"})).status_code for _ in range(9)]
    assert codes[:8] == [401] * 8 and codes[8] == 429
    ratelimit.reset()


async def test_profile_update(client):
    await signup(client)
    r = await client.patch("/api/v1/auth/me", json={"full_name": "Asha R.", "language": "hi"})
    assert r.json()["user"]["full_name"] == "Asha R." and r.json()["user"]["language"] == "hi"
