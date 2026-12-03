import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from fastapi import Depends, Request, Response
from sqlalchemy import text

from .config import get_settings
from .db import tx
from .errors import ApiError, forbidden
from .security import new_token, safe_equal, token_hash

SESSION_COOKIE = "dc_session"
CSRF_COOKIE = "dc_csrf"
CSRF_HEADER = "x-csrf-token"
UNSAFE = {"POST", "PUT", "PATCH", "DELETE"}

MANAGERS = ("owner", "manager")


@dataclass(frozen=True)
class Principal:
    user_id: uuid.UUID
    session_id: uuid.UUID
    email: str
    tenant_id: uuid.UUID | None
    role: str | None

    def require_tenant(self) -> uuid.UUID:
        if self.tenant_id is None:
            raise ApiError(409, "no_workspace", "Choose a restaurant first.")
        return self.tenant_id

    def require_role(self, *roles: str) -> uuid.UUID:
        tid = self.require_tenant()
        if self.role not in roles:
            raise forbidden()
        return tid


def client_ip(request: Request) -> str:
    return request.client.host if request.client else "0.0.0.0"  # noqa: S104 - placeholder when no peer address


def set_session_cookies(response: Response, token: str, csrf: str) -> None:
    s = get_settings()
    max_age = s.session_ttl_hours * 3600
    response.set_cookie(SESSION_COOKIE, token, max_age=max_age, httponly=True, secure=s.cookie_secure, samesite="lax", path="/")
    # Readable by the web app, which echoes it in the X-CSRF-Token header on every write.
    response.set_cookie(CSRF_COOKIE, csrf, max_age=max_age, httponly=False, secure=s.cookie_secure, samesite="lax", path="/")


def clear_session_cookies(response: Response) -> None:
    response.delete_cookie(SESSION_COOKIE, path="/")
    response.delete_cookie(CSRF_COOKIE, path="/")


async def create_session(conn, request: Request, response: Response, user_id: uuid.UUID, tenant_id: uuid.UUID | None) -> None:
    s = get_settings()
    token, csrf = new_token(), new_token(24)
    await conn.execute(
        text(
            "insert into auth.sessions (user_id, token_hash, csrf_hash, active_tenant_id, user_agent, ip, expires_at) "
            "values (:u, :th, :ch, :t, :ua, cast(:ip as inet), :exp)"
        ),
        {
            "u": user_id,
            "th": token_hash(token),
            "ch": token_hash(csrf),
            "t": tenant_id,
            "ua": (request.headers.get("user-agent") or "")[:300],
            "ip": client_ip(request),
            "exp": datetime.now(UTC) + timedelta(hours=s.session_ttl_hours),
        },
    )
    set_session_cookies(response, token, csrf)


async def role_in(conn, user_id: uuid.UUID, tenant_id: uuid.UUID) -> str | None:
    row = (
        await conn.execute(text("select role from app.memberships_for_user(:u) where tenant_id = :t"), {"u": user_id, "t": tenant_id})
    ).first()
    return row.role if row else None


async def optional_principal(request: Request) -> Principal | None:
    token = request.cookies.get(SESSION_COOKIE)
    if not token:
        return None
    s = get_settings()
    async with tx() as conn:
        row = (
            await conn.execute(
                text(
                    "select s.id, s.user_id, s.csrf_hash, s.active_tenant_id, s.last_seen_at, u.email "
                    "from auth.sessions s join auth.users u on u.id = s.user_id "
                    "where s.token_hash = :th and s.revoked_at is null and s.expires_at > now() "
                    "and s.last_seen_at > now() - make_interval(hours => :idle) and u.disabled_at is null"
                ),
                {"th": token_hash(token), "idle": s.session_idle_hours},
            )
        ).first()
        if row is None:
            return None
        if request.method in UNSAFE:
            sent = request.headers.get(CSRF_HEADER, "")
            if not sent or not safe_equal(token_hash(sent).hex(), bytes(row.csrf_hash).hex()):
                raise ApiError(403, "csrf_failed", "Your session check failed. Refresh the page and try again.")
        if datetime.now(UTC) - row.last_seen_at > timedelta(minutes=5):
            await conn.execute(text("update auth.sessions set last_seen_at = now() where id = :id"), {"id": row.id})
        tenant_id, role = row.active_tenant_id, None
        if tenant_id is not None:
            role = await role_in(conn, row.user_id, tenant_id)
            if role is None:  # membership removed or disabled since the session started
                tenant_id = None
    return Principal(row.user_id, row.id, row.email, tenant_id, role)


async def current_principal(p: Principal | None = Depends(optional_principal)) -> Principal:
    if p is None:
        raise ApiError(401, "unauthenticated", "Please sign in.")
    return p
