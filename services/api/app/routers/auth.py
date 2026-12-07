import uuid
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from .. import features
from ..audit import audit
from ..config import get_settings
from ..db import OUTLET, tx
from ..deps import (
    MANAGERS,
    Principal,
    allowed_branches,
    branch_for,
    clear_session_cookies,
    client_ip,
    create_session,
    current_principal,
    optional_principal,
    role_in,
)
from ..errors import ApiError
from ..mail import enqueue
from ..ratelimit import hit
from ..schemas import BranchIn, ChangePasswordIn, ForgotIn, LoginIn, ProfileIn, ResetIn, SignupIn, SwitchIn
from ..security import hash_password, new_token, password_problem, token_hash, verify_password
from ..tenancy import bootstrap_tenant, free_slug, slugify

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])

BAD_LOGIN = ApiError(401, "invalid_credentials", "That email and password don't match. Try again or reset your password.")


async def me_payload(user_id: uuid.UUID, tenant_id: uuid.UUID | None, role: str | None) -> dict:
    async with tx(tenant_id, user_id) as conn:
        u = (
            await conn.execute(
                text(
                    "select u.id, u.email, coalesce(p.full_name, '') full_name, coalesce(p.language, 'en') language "
                    "from auth.users u left join profiles p on p.user_id = u.id where u.id = :u"
                ),
                {"u": user_id},
            )
        ).one()
        ws = (await conn.execute(text("select * from app.memberships_for_user(:u)"), {"u": user_id})).mappings().all()
        active = None
        if tenant_id:
            t = (
                (
                    await conn.execute(
                        text(
                            "select t.id, t.name, t.slug, t.restaurant_type, t.features, b.primary_color, b.display_font, "
                            "(select hostname from tenant_domains d where d.kind = 'default' and d.status = 'active' limit 1) host "
                            "from tenants t left join branding b on b.tenant_id = t.id where t.id = :t"
                        ),
                        {"t": tenant_id},
                    )
                )
                .mappings()
                .one()
            )
            branches = (
                (await conn.execute(text("select id, name from outlets where archived_at is null order by created_at"))).mappings().all()
            )
            scope = OUTLET.get()
            chosen = scope[1] if scope and scope[0] == tenant_id else None
            feats = features.effective(t["restaurant_type"], t["features"])
            active = {
                **{k: v for k, v in t.items() if k != "features"},
                "features": feats,
                "role": role,
                "branches": [dict(b) for b in branches],
                "branch_id": chosen,
            }
    admin = get_settings().is_platform_admin(u.email)
    return {"user": dict(u._mapping) | {"platform_admin": admin}, "workspaces": [dict(w) for w in ws], "active": active}


@router.post("/signup", status_code=201)
async def signup(body: SignupIn, request: Request, response: Response):
    hit("signup", client_ip(request), 5, 3600)
    if problem := password_problem(body.password, body.email):
        raise ApiError(422, "validation_error", "Some fields need attention.", {"password": problem})
    try:
        async with tx() as conn:
            if body.slug:
                if (await conn.execute(text("select app.slug_taken(:s)"), {"s": body.slug})).scalar():
                    raise ApiError(422, "validation_error", "Some fields need attention.", {"slug": "That address is taken. Try another."})
                slug = body.slug
            else:
                slug = await free_slug(conn, slugify(body.restaurant_name))
            user_id = (
                await conn.execute(
                    text("insert into auth.users (email, password_hash) values (:e, :h) returning id"),
                    {"e": body.email, "h": hash_password(body.password)},
                )
            ).scalar_one()
            await conn.execute(text("select set_config('app.user_id', :u, true)"), {"u": str(user_id)})
            await conn.execute(text("insert into profiles (user_id, full_name) values (:u, :n)"), {"u": user_id, "n": body.full_name})
            tid = await bootstrap_tenant(conn, owner=user_id, name=body.restaurant_name, slug=slug, restaurant_type=body.restaurant_type)
            await audit(conn, tid, user_id, "tenant.created", f"tenant:{tid}", {"slug": slug})
            await create_session(conn, request, response, user_id, tid)
    except IntegrityError as e:
        if "users_email_key" in str(e.orig):
            raise ApiError(
                409,
                "email_taken",
                "An account with this email already exists. Sign in instead.",
                {"email": "Already registered. Sign in instead."},
            ) from None
        if "slug" in str(e.orig):
            raise ApiError(422, "validation_error", "Some fields need attention.", {"slug": "That address is taken."}) from None
        raise
    return await me_payload(user_id, tid, "owner")


@router.post("/login")
async def login(body: LoginIn, request: Request, response: Response):
    ip = client_ip(request)
    hit("login-ip", ip, 50, 900)
    hit("login", f"{ip}:{body.email}", 8, 900)
    async with tx() as conn:
        u = (await conn.execute(text("select id, password_hash, disabled_at from auth.users where email = :e"), {"e": body.email})).first()
        if not verify_password(body.password, u.password_hash if u else None) or u.disabled_at is not None:
            raise BAD_LOGIN
        ws = (await conn.execute(text("select tenant_id, role from app.memberships_for_user(:u)"), {"u": u.id})).all()
        tid = ws[0].tenant_id if len(ws) == 1 else None
        await create_session(conn, request, response, u.id, tid)
    return await me_payload(u.id, tid, ws[0].role if tid else None)


@router.post("/logout", status_code=204)
async def logout(response: Response, p: Principal | None = Depends(optional_principal)):
    if p:
        async with tx() as conn:
            await conn.execute(text("update auth.sessions set revoked_at = now() where id = :id"), {"id": p.session_id})
    clear_session_cookies(response)


@router.get("/sessions")
async def my_sessions(p: Principal = Depends(current_principal)):
    """The devices signed in to this account."""
    async with tx() as conn:
        rows = (
            (
                await conn.execute(
                    text(
                        "select id, user_agent, host(ip) ip, created_at, last_seen_at from auth.sessions "
                        "where user_id = :u and revoked_at is null and expires_at > now() order by last_seen_at desc"
                    ),
                    {"u": p.user_id},
                )
            )
            .mappings()
            .all()
        )
    return {"sessions": [dict(r) | {"current": r["id"] == p.session_id} for r in rows]}


@router.delete("/sessions/{session_id}", status_code=204)
async def end_session(session_id: uuid.UUID, p: Principal = Depends(current_principal)):
    """Sign out one device (not this one: use Sign out for that)."""
    if session_id == p.session_id:
        raise ApiError(409, "current_session", "That's this device. Use Sign out instead.")
    async with tx() as conn:
        r = await conn.execute(
            text("update auth.sessions set revoked_at = now() where id = :id and user_id = :u and revoked_at is null"),
            {"id": session_id, "u": p.user_id},
        )
    if r.rowcount == 0:
        raise ApiError(404, "not_found", "That device isn't signed in.")


@router.post("/logout-all", status_code=204)
async def logout_all(response: Response, p: Principal = Depends(current_principal)):
    async with tx() as conn:
        await conn.execute(text("update auth.sessions set revoked_at = now() where user_id = :u and revoked_at is null"), {"u": p.user_id})
    clear_session_cookies(response)


@router.get("/me")
async def me(p: Principal = Depends(current_principal)):
    return await me_payload(p.user_id, p.tenant_id, p.role)


@router.patch("/me")
async def update_me(body: ProfileIn, p: Principal = Depends(current_principal)):
    async with tx(p.tenant_id, p.user_id) as conn:
        await conn.execute(
            text(
                "insert into profiles (user_id, full_name, language) values (:u, coalesce(:n, ''), coalesce(:l, 'en')) "
                "on conflict (user_id) do update set full_name = coalesce(:n, profiles.full_name), "
                "language = coalesce(:l, profiles.language), updated_at = now()"
            ),
            {"u": p.user_id, "n": body.full_name, "l": body.language},
        )
    return await me_payload(p.user_id, p.tenant_id, p.role)


@router.post("/switch")
async def switch(body: SwitchIn, p: Principal = Depends(current_principal)):
    async with tx() as conn:
        role = await role_in(conn, p.user_id, body.tenant_id)
        if role is None:
            raise ApiError(404, "not_found", "Restaurant not found.")
        await conn.execute(
            text("update auth.sessions set active_tenant_id = :t, active_outlet_id = null where id = :id"),
            {"t": body.tenant_id, "id": p.session_id},
        )
        branch = await branch_for(conn, body.tenant_id, p.user_id, role, None)
    OUTLET.set((body.tenant_id, branch) if branch else None)
    return await me_payload(p.user_id, body.tenant_id, role)


@router.post("/branch")
async def choose_branch(body: BranchIn, p: Principal = Depends(current_principal)):
    """Work in one branch on this device, or (owners and managers) see all branches together."""
    tid = p.require_tenant()
    async with tx() as conn:
        allowed = await allowed_branches(conn, tid, p.user_id, p.role or "")
        if body.outlet_id is None and p.role not in MANAGERS:
            raise ApiError(403, "forbidden", "Choose your branch.")
        if body.outlet_id is not None and body.outlet_id not in allowed:
            raise ApiError(404, "not_found", "Branch not found.")
        await conn.execute(text("update auth.sessions set active_outlet_id = :o where id = :id"), {"o": body.outlet_id, "id": p.session_id})
        branch = await branch_for(conn, tid, p.user_id, p.role or "", body.outlet_id)
    OUTLET.set((tid, branch) if branch else None)
    return await me_payload(p.user_id, tid, p.role)


async def issue_reset_link(conn, user_id: uuid.UUID, minutes: int) -> str:
    """A one-time link that sets a new password. Any earlier unused link for the account stops working."""
    s = get_settings()
    token = new_token()
    await conn.execute(text("update auth.password_resets set used_at = now() where user_id = :u and used_at is null"), {"u": user_id})
    await conn.execute(
        text("insert into auth.password_resets (user_id, token_hash, expires_at) values (:u, :h, :x)"),
        {"u": user_id, "h": token_hash(token), "x": datetime.now(UTC) + timedelta(minutes=minutes)},
    )
    return f"{s.public_app_url}/reset-password#token={token}"


@router.post("/forgot", status_code=202)
async def forgot(body: ForgotIn, request: Request):
    """Always 202, whether or not the email has an account (no account enumeration). `email` says whether this
    service sends email at all; when it doesn't, no link is made and the page tells people to ask their manager."""
    hit("forgot-ip", client_ip(request), 10, 3600)
    hit("forgot", body.email, 3, 3600)
    s = get_settings()
    if not s.email_on:
        return {"ok": True, "email": False, "support": s.support_contact or None}
    async with tx() as conn:
        u = (await conn.execute(text("select id from auth.users where email = :e and disabled_at is null"), {"e": body.email})).first()
        if u:
            link = await issue_reset_link(conn, u.id, s.reset_ttl_minutes)
            await enqueue(
                conn,
                body.email,
                "Reset your DineCaptain password",
                f"Someone asked to reset the password for this email.\n\nReset it here (valid for "
                f"{s.reset_ttl_minutes} minutes):\n{link}\n\nIf this wasn't you, ignore this email. "
                "Your password stays the same.",
                "password_reset",
            )
    return {"ok": True, "email": True}


@router.post("/reset", status_code=204)
async def reset(body: ResetIn, request: Request):
    hit("reset", client_ip(request), 10, 900)
    async with tx() as conn:
        r = (
            await conn.execute(
                text(
                    "select r.id, r.user_id, u.email from auth.password_resets r join auth.users u on u.id = r.user_id "
                    "where r.token_hash = :h and r.used_at is null and r.expires_at > now() for update of r"
                ),
                {"h": token_hash(body.token)},
            )
        ).first()
        if r is None:
            raise ApiError(400, "invalid_token", "This reset link has expired or was already used. Ask for a new one.")
        if problem := password_problem(body.password, r.email):
            raise ApiError(422, "validation_error", "Some fields need attention.", {"password": problem})
        await conn.execute(
            text("update auth.users set password_hash = :h, updated_at = now() where id = :u"),
            {"h": hash_password(body.password), "u": r.user_id},
        )
        await conn.execute(text("update auth.password_resets set used_at = now() where user_id = :u and used_at is null"), {"u": r.user_id})
        # A reset signs out every device: whoever had the old password loses access.
        await conn.execute(text("update auth.sessions set revoked_at = now() where user_id = :u and revoked_at is null"), {"u": r.user_id})


@router.post("/password", status_code=204)
async def change_password(body: ChangePasswordIn, request: Request, response: Response, p: Principal = Depends(current_principal)):
    hit("password", str(p.user_id), 5, 900)
    async with tx() as conn:
        h = (await conn.execute(text("select password_hash from auth.users where id = :u"), {"u": p.user_id})).scalar_one()
        if not verify_password(body.current_password, h):
            raise ApiError(
                422, "validation_error", "Some fields need attention.", {"current_password": "That's not your current password."}
            )
        if problem := password_problem(body.new_password, p.email):
            raise ApiError(422, "validation_error", "Some fields need attention.", {"new_password": problem})
        await conn.execute(
            text("update auth.users set password_hash = :h, updated_at = now() where id = :u"),
            {"h": hash_password(body.new_password), "u": p.user_id},
        )
        await conn.execute(
            text("update auth.sessions set revoked_at = now() where user_id = :u and id <> :s and revoked_at is null"),
            {"u": p.user_id, "s": p.session_id},
        )
