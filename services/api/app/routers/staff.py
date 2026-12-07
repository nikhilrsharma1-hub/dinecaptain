import uuid
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from .. import live
from ..audit import audit
from ..config import get_settings
from ..db import tx
from ..deps import MANAGERS, Principal, client_ip, create_session, current_principal
from ..errors import ApiError
from ..events import emit
from ..mail import enqueue
from ..ratelimit import hit
from ..schemas import AcceptInviteIn, InviteIn, MemberPatch, StaffAvailabilityIn
from ..security import hash_password, new_token, password_problem, token_hash, verify_password
from .auth import issue_reset_link, me_payload

router = APIRouter(prefix="/api/v1", tags=["staff"])

ROLE_LABEL = {
    "owner": "Owner",
    "manager": "Manager",
    "captain": "Captain",
    "waiter": "Waiter",
    "chef": "Chef",
    "cashier": "Cashier",
    "cleaner": "Cleaner",
}


@router.get("/staff")
async def list_staff(p: Principal = Depends(current_principal)):
    tid = p.require_role(*MANAGERS)
    async with tx(tid, p.user_id) as conn:
        members = (
            (
                await conn.execute(
                    text(
                        "select m.user_id, m.role, m.status, m.availability, m.created_at, coalesce(pr.full_name, '') full_name, u.email "
                        "from tenant_memberships m join auth.users u on u.id = m.user_id left join profiles pr on pr.user_id = m.user_id "
                        "order by case m.role when 'owner' then 0 when 'manager' then 1 else 2 end, m.created_at"
                    )
                )
            )
            .mappings()
            .all()
        )
        invites = (
            (
                await conn.execute(
                    text(
                        "select id, email, role, expires_at, created_at from invites where accepted_at is null and revoked_at is null "
                        "order by created_at desc"
                    )
                )
            )
            .mappings()
            .all()
        )
    return {"members": [dict(m) for m in members], "invites": [dict(i) | {"expired": i["expires_at"] < datetime.now(UTC)} for i in invites]}


@router.post("/staff/invites", status_code=201)
async def invite(body: InviteIn, p: Principal = Depends(current_principal)):
    tid = p.require_role(*MANAGERS)
    if body.role == "manager" and p.role != "owner":
        raise ApiError(403, "forbidden", "Only the owner can invite managers.")
    hit("invite", str(tid), 60, 3600)
    s = get_settings()
    token = new_token()
    async with tx(tid, p.user_id) as conn:
        existing = (
            await conn.execute(
                text("select 1 from tenant_memberships m join auth.users u on u.id = m.user_id where u.email = :e"), {"e": body.email}
            )
        ).first()
        if existing:
            raise ApiError(409, "already_member", "This person is already on your team.", {"email": "Already on your team."})
        # Re-inviting replaces any open invite for the same email.
        await conn.execute(
            text("update invites set revoked_at = now() where email = :e and accepted_at is null and revoked_at is null"), {"e": body.email}
        )
        row = (
            (
                await conn.execute(
                    text(
                        "insert into invites (tenant_id, email, role, token_hash, invited_by, expires_at) values (:t, :e, :r, :h, :u, :x) "
                        "returning id, email, role, expires_at, created_at"
                    ),
                    {
                        "t": tid,
                        "e": body.email,
                        "r": body.role,
                        "h": token_hash(token),
                        "u": p.user_id,
                        "x": datetime.now(UTC) + timedelta(hours=s.invite_ttl_hours),
                    },
                )
            )
            .mappings()
            .one()
        )
        tname = (await conn.execute(text("select name from tenants"))).scalar_one()
        link = f"{s.public_app_url}/join#token={token}"
        if s.email_on:
            await enqueue(
                conn,
                body.email,
                f"You're invited to join {tname} on DineCaptain",
                f"{tname} has invited you to join their team as {ROLE_LABEL[body.role]}.\n\nAccept the invite "
                f"(valid for {s.invite_ttl_hours // 24} days):\n{link}\n",
                "invite",
            )
        await audit(conn, tid, p.user_id, "invite.created", body.email, {"role": body.role})
    # The link is returned once to the person who created it, so they can also share it directly (e.g. on WhatsApp).
    return dict(row) | {"expired": False, "link": link, "emailed": s.email_on}


@router.delete("/staff/invites/{invite_id}", status_code=204)
async def revoke_invite(invite_id: uuid.UUID, p: Principal = Depends(current_principal)):
    tid = p.require_role(*MANAGERS)
    async with tx(tid, p.user_id) as conn:
        r = (
            await conn.execute(
                text("update invites set revoked_at = now() where id = :id and accepted_at is null and revoked_at is null returning email"),
                {"id": invite_id},
            )
        ).first()
        if r is None:
            raise ApiError(404, "not_found", "Invite not found.")
        await audit(conn, tid, p.user_id, "invite.revoked", r.email)


@router.patch("/staff/{user_id}")
async def patch_member(user_id: uuid.UUID, body: MemberPatch, p: Principal = Depends(current_principal)):
    tid = p.require_role(*MANAGERS)
    if user_id == p.user_id:
        raise ApiError(409, "self_change", "You can't change your own role or access.")
    async with tx(tid, p.user_id) as conn:
        m = (await conn.execute(text("select role from tenant_memberships where user_id = :u"), {"u": user_id})).first()
        if m is None:
            raise ApiError(404, "not_found", "Team member not found.")
        if m.role == "owner" or ((m.role == "manager" or body.role == "manager") and p.role != "owner"):
            raise ApiError(403, "forbidden", "Only the owner can change managers.")
        await conn.execute(
            text(
                "update tenant_memberships set role = coalesce(:r, role), status = coalesce(:s, status), "
                "updated_at = now() where user_id = :u"
            ),
            {"r": body.role, "s": body.status, "u": user_id},
        )
        if body.status == "disabled":
            # Deactivated staff lose this restaurant immediately; their sessions here are dropped.
            await conn.execute(
                text("update auth.sessions set active_tenant_id = null where user_id = :u and active_tenant_id = :t"),
                {"u": user_id, "t": tid},
            )
        await audit(conn, tid, p.user_id, "member.updated", str(user_id), body.model_dump(exclude_none=True))
    return await list_staff(p)


@router.post("/staff/{user_id}/reset-link")
async def staff_reset_link(user_id: uuid.UUID, p: Principal = Depends(current_principal)):
    """A one-time link (24 hours) for a team member who forgot their password, for the manager to hand over in
    person or on WhatsApp. Managers reset staff, the owner also resets managers; nobody resets the owner here.
    Accounts that also belong to another restaurant are refused: one restaurant can't take over another's account."""
    tid = p.require_role(*MANAGERS)
    hit("staff-reset", str(p.user_id), 20, 3600)
    if user_id == p.user_id:
        raise ApiError(409, "self_change", "Change your own password from your account menu.")
    s = get_settings()
    async with tx(tid, p.user_id) as conn:
        m = (
            await conn.execute(
                text(
                    "select m.role, m.status, u.email, coalesce(pr.full_name, '') full_name from tenant_memberships m "
                    "join auth.users u on u.id = m.user_id left join profiles pr on pr.user_id = m.user_id where m.user_id = :u"
                ),
                {"u": user_id},
            )
        ).first()
        if m is None:
            raise ApiError(404, "not_found", "Team member not found.")
        if m.role == "owner":
            raise ApiError(403, "forbidden", "The owner's password can't be reset here. Contact DineCaptain support.")
        if m.role == "manager" and p.role != "owner":
            raise ApiError(403, "forbidden", "Only the owner can reset a manager's password.")
        if m.status != "active":
            raise ApiError(409, "not_active", "Turn this person's access back on first.")
        if (await conn.execute(text("select app.user_other_tenants(:u, :t)"), {"u": user_id, "t": tid})).scalar_one():
            raise ApiError(
                409,
                "shared_account",
                "This account is also used at another restaurant, so it can't be reset from here. "
                "Ask them to use Forgot password, or contact DineCaptain support.",
            )
        link = await issue_reset_link(conn, user_id, s.reset_link_hours * 60)
        await audit(conn, tid, p.user_id, "member.reset_link", str(user_id))
    return {"link": link, "expires_in_hours": s.reset_link_hours, "name": m.full_name or m.email}


@router.put("/staff/availability")
async def my_availability(body: StaffAvailabilityIn, p: Principal = Depends(current_principal)):
    """On duty, on break or off. Only people on duty get new tasks; open tasks stay where they are."""
    tid = p.require_tenant()
    async with tx(tid, p.user_id) as conn:
        await conn.execute(
            text("update tenant_memberships set availability = :a, updated_at = now() where user_id = :u"),
            {"a": body.availability, "u": p.user_id},
        )
        await audit(conn, tid, p.user_id, "staff.availability", str(p.user_id), {"availability": body.availability})
        await emit(conn, tid, "task", None)
    return {"availability": body.availability}


@router.put("/staff/{user_id}/availability")
async def set_availability(user_id: uuid.UUID, body: StaffAvailabilityIn, p: Principal = Depends(current_principal)):
    tid = p.require_role(*live.LEADS)
    async with tx(tid, p.user_id) as conn:
        r = (
            await conn.execute(
                text("update tenant_memberships set availability = :a, updated_at = now() where user_id = :u returning user_id"),
                {"a": body.availability, "u": user_id},
            )
        ).first()
        if r is None:
            raise ApiError(404, "not_found", "Staff member not found.")
        await audit(conn, tid, p.user_id, "staff.availability", str(user_id), {"availability": body.availability})
        await emit(conn, tid, "task", None)
    return {"availability": body.availability}


@router.get("/invites/lookup")
async def lookup_invite(token: str, request: Request):
    hit("invite-lookup", client_ip(request), 30, 900)
    async with tx() as conn:
        r = (
            (await conn.execute(text("select tenant_name, email, role, expires_at from app.invite_by_token(:h)"), {"h": token_hash(token)}))
            .mappings()
            .first()
        )
        if r is None:
            raise ApiError(404, "invalid_token", "This invite has expired or was already used. Ask your manager for a new one.")
        has_account = (await conn.execute(text("select 1 from auth.users where email = :e"), {"e": r["email"]})).first() is not None
    return dict(r) | {"has_account": has_account}


@router.post("/invites/accept")
async def accept_invite(body: AcceptInviteIn, request: Request, response: Response):
    hit("invite-accept", client_ip(request), 10, 900)
    try:
        async with tx() as conn:
            inv = (
                await conn.execute(text("select id, tenant_id, email, role from app.invite_by_token(:h)"), {"h": token_hash(body.token)})
            ).first()
            if inv is None:
                raise ApiError(404, "invalid_token", "This invite has expired or was already used. Ask your manager for a new one.")
            u = (
                await conn.execute(text("select id, password_hash, disabled_at from auth.users where email = :e"), {"e": inv.email})
            ).first()
            if u:
                if not verify_password(body.password, u.password_hash) or u.disabled_at is not None:
                    raise ApiError(
                        422, "validation_error", "Some fields need attention.", {"password": "That's not the password for this account."}
                    )
                user_id = u.id
            else:
                if not body.full_name:
                    raise ApiError(422, "validation_error", "Some fields need attention.", {"full_name": "Tell us your name."})
                if problem := password_problem(body.password, inv.email):
                    raise ApiError(422, "validation_error", "Some fields need attention.", {"password": problem})
                user_id = (
                    await conn.execute(
                        text("insert into auth.users (email, password_hash, email_verified_at) values (:e, :h, now()) returning id"),
                        {"e": inv.email, "h": hash_password(body.password)},
                    )
                ).scalar_one()
            await conn.execute(
                text("select set_config('app.tenant_id', :t, true), set_config('app.user_id', :u, true)"),
                {"t": str(inv.tenant_id), "u": str(user_id)},
            )
            if not u:
                await conn.execute(text("insert into profiles (user_id, full_name) values (:u, :n)"), {"u": user_id, "n": body.full_name})
            await conn.execute(
                text("insert into tenant_memberships (tenant_id, user_id, role) values (:t, :u, :r)"),
                {"t": inv.tenant_id, "u": user_id, "r": inv.role},
            )
            await conn.execute(
                text(
                    "insert into outlet_memberships (tenant_id, outlet_id, user_id) "
                    "select :t, id, :u from outlets where archived_at is null"
                ),
                {"t": inv.tenant_id, "u": user_id},
            )
            await conn.execute(text("update invites set accepted_at = now() where id = :id"), {"id": inv.id})
            await audit(conn, inv.tenant_id, user_id, "invite.accepted", inv.email, {"role": inv.role})
            await create_session(conn, request, response, user_id, inv.tenant_id)
    except IntegrityError:
        raise ApiError(409, "already_member", "You're already on this team. Sign in instead.") from None
    return await me_payload(user_id, inv.tenant_id, inv.role)
