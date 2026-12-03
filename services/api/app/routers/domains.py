"""Web addresses: the included address (<name>.<base domain>) and a restaurant's own domains.

A custom hostname goes live only when (1) a TXT record carries this restaurant's token and (2) the hostname
resolves to our edge. The web server asks `/api/internal/tls-ask` before requesting a certificate, so no
certificate is ever issued for a hostname that isn't live.

The included address can be renamed. The old one stays live as a 'former' address that sends visitors on to the
new one, so QR codes already printed keep working, and it is never given to another restaurant.
"""

import ipaddress
import json
import re
import uuid

import structlog
from fastapi import APIRouter, Depends, Query, Request, Response
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from .. import domain_check
from ..audit import audit
from ..config import get_settings
from ..db import tx
from ..deps import Principal, client_ip, current_principal
from ..errors import ApiError
from ..ratelimit import hit
from ..schemas import AddressIn, DomainIn
from ..security import new_token

router = APIRouter(prefix="/api/v1", tags=["domains"])
internal = APIRouter(prefix="/api/internal", tags=["internal"], include_in_schema=False)
log = structlog.get_logger("domains")

MAX_CUSTOM = 3
MAX_FORMER = 5  # renames kept live; past this the owner should keep the name they have
LABEL = re.compile(r"^(?!-)[a-z0-9-]{1,63}(?<!-)$")
RESERVED_TLDS = {"localhost", "local", "internal", "test", "example", "invalid", "lan", "home", "corp", "onion", "arpa"}
TXT_PREFIX = domain_check.TXT_PREFIX


def normalise(raw: str) -> str:
    """A clean lowercase hostname, or a 422 that says what is wrong in plain words."""

    def bad(msg: str) -> ApiError:
        return ApiError(422, "validation_error", msg, {"hostname": msg})

    h = raw.strip().lower().rstrip(".")
    h = re.sub(r"^https?://", "", h).split("/")[0]
    if not h or len(h) > 253 or ":" in h or "@" in h or "*" in h:
        raise bad("Enter just the address, like order.yourrestaurant.in.")
    try:
        ipaddress.ip_address(h)
    except ValueError:
        pass
    else:
        raise bad("Enter a domain name, not an IP address.")
    try:
        h = h.encode("idna").decode("ascii")
    except UnicodeError:
        raise bad("That doesn't look like a domain name.") from None
    labels = h.split(".")
    if len(labels) < 2 or not all(LABEL.match(x) for x in labels) or labels[-1].isdigit():
        raise bad("That doesn't look like a domain name.")
    if labels[-1] in RESERVED_TLDS:
        raise bad("That address can't be reached from the internet.")
    s = get_settings()
    own = [s.base_domain, s.edge_hostname, s.public_app_url.split("://")[-1].split("/")[0].split(":")[0]]
    if any(o and (h == o.lower() or h.endswith("." + o.lower())) for o in own):
        raise bad("That address belongs to DineCaptain. Use your own domain.")
    if domain_check.is_apex(h) and not domain_check.edge_ipv4():
        raise bad("Use a subdomain you control, like order.yourrestaurant.in.")
    return h


def _share_path(token: str | None) -> str | None:
    return f"/dns-steps/{token}" if token else None


async def payload(conn, p: Principal) -> dict:
    rows = (
        (
            await conn.execute(
                text(
                    "select id, hostname, kind, mode, status, verification_token, verified_at, checked_at, check_detail, check_report, "
                    "share_token from tenant_domains where status <> 'revoked' "
                    "order by case kind when 'default' then 0 when 'custom' then 1 else 2 end, created_at"
                )
            )
        )
        .mappings()
        .all()
    )
    slug = (await conn.execute(text("select slug from tenants"))).scalar_one()
    s = get_settings()
    owner = p.role == "owner"
    pending = {r["id"] for r in rows if r["kind"] == "custom" and r["status"] == "pending"}
    return {
        "enabled": bool(s.edge_hostname),
        "can_manage": owner,
        "max_custom": MAX_CUSTOM,
        "base_domain": s.base_domain,
        "slug": slug,
        "edge_hostname": s.edge_hostname,
        "bare_domains": bool(domain_check.edge_ipv4()),
        "renames_left": max(0, MAX_FORMER - sum(1 for r in rows if r["kind"] == "former")),
        "domains": [
            {
                "id": r["id"],
                "hostname": r["hostname"],
                "kind": r["kind"],
                "mode": r["mode"],
                "status": r["status"],
                "verified_at": r["verified_at"],
                "checked_at": r["checked_at"],
                "check_detail": r["check_detail"],
                "check": r["check_report"] if r["id"] in pending else None,
                # The token and the shared steps only matter to the owner, who has to put them in DNS.
                "records": domain_check.records(r["hostname"], r["mode"], r["verification_token"]) if r["id"] in pending and owner else [],
                "share_path": _share_path(r["share_token"]) if r["id"] in pending and owner else None,
            }
            for r in rows
        ],
    }


@router.get("/domains")
async def list_domains(p: Principal = Depends(current_principal)):
    tid = p.require_role("owner", "manager")
    async with tx(tid, p.user_id) as conn:
        return await payload(conn, p)


@router.post("/domains", status_code=201)
async def add_domain(body: DomainIn, p: Principal = Depends(current_principal)):
    tid = p.require_role("owner")
    if not get_settings().edge_hostname:
        raise ApiError(409, "domains_off", "Custom domains aren't switched on for this installation yet.")
    host = normalise(body.hostname)
    mode = "apex" if domain_check.is_apex(host) else "cname"
    hit("domain_add", str(tid), 10, 3600)
    try:
        async with tx(tid, p.user_id) as conn:
            n = (await conn.execute(text("select count(*) from tenant_domains where kind = 'custom' and status <> 'revoked'"))).scalar_one()
            if n >= MAX_CUSTOM:
                raise ApiError(409, "too_many", f"You can connect up to {MAX_CUSTOM} domains. Remove one first.")
            await conn.execute(
                text(
                    "insert into tenant_domains (tenant_id, hostname, kind, mode, status, verification_token, share_token) "
                    "values (:t, :h, 'custom', :m, 'pending', :tok, :share)"
                ),
                {"t": tid, "h": host, "m": mode, "tok": new_token()[:32], "share": new_token()},
            )
            await audit(conn, tid, p.user_id, "domain.requested", host, {"mode": mode})
            return await payload(conn, p)
    except IntegrityError:
        raise ApiError(409, "duplicate", "You've already added that domain.", {"hostname": "You've already added that domain."}) from None


async def check_domain(tid: uuid.UUID, domain_id: uuid.UUID, user_id: uuid.UUID | None) -> str | None:
    """Look a pending domain up in DNS and record what was found. Returns its status afterwards (None if gone)."""
    async with tx(tid, user_id) as conn:
        row = (
            (
                await conn.execute(
                    text("select hostname, mode, verification_token, status from tenant_domains where id = :id and kind = 'custom'"),
                    {"id": domain_id},
                )
            )
            .mappings()
            .first()
        )
    if row is None or row["status"] == "revoked":
        return None
    if row["status"] == "active":
        return "active"
    # DNS is slow and outside our control: look it up with no database transaction held open.
    report = await domain_check.diagnose(row["hostname"], row["mode"], row["verification_token"])
    stored = {k: report[k] for k in ("ownership", "routing", "hints")}
    async with tx(tid, user_id) as conn:
        if report["live"]:
            await conn.execute(
                text(
                    "update tenant_domains set status = 'active', verified_at = now(), checked_at = now(), check_detail = null, "
                    "check_report = null where id = :id and status = 'pending'"
                ),
                {"id": domain_id},
            )
            await audit(conn, tid, user_id, "domain.activated", row["hostname"])
            return "active"
        await conn.execute(
            text("update tenant_domains set checked_at = now(), check_detail = :d, check_report = cast(:r as jsonb) where id = :id"),
            {"id": domain_id, "d": report["detail"], "r": json.dumps(stored)},
        )
        return "pending"


@router.post("/domains/{domain_id}/verify")
async def verify_domain(domain_id: uuid.UUID, p: Principal = Depends(current_principal)):
    """Look the domain up in DNS now. Goes live only if both records are right."""
    tid = p.require_role("owner")
    hit("domain_verify", str(tid), 20, 600)
    try:
        status = await check_domain(tid, domain_id, p.user_id)
    except IntegrityError:
        # Another restaurant has already proven this hostname. Say nothing about who.
        raise ApiError(
            409, "in_use", "That domain is already connected to a DineCaptain restaurant. Contact support if it is yours."
        ) from None
    if status is None:
        raise ApiError(404, "not_found", "That domain isn't on your list.")
    async with tx(tid, p.user_id) as conn:
        return await payload(conn, p)


async def recheck_pending(limit: int = 10) -> int:
    """Background: look again at domains waiting for DNS, so owners don't have to keep pressing "check"."""
    async with tx() as conn:
        due = (await conn.execute(text("select id, tenant_id from app.domains_to_recheck(:n)"), {"n": limit})).all()
    for d in due:
        try:
            await check_domain(d.tenant_id, d.id, None)
        except IntegrityError:
            pass  # someone else proved it first; the owner sees "pending" and the in-use message when they check
        except Exception as e:  # noqa: BLE001 - one bad lookup must not stop the others
            log.warning("domain_recheck_failed", error=type(e).__name__)
    return len(due)


@router.delete("/domains/{domain_id}")
async def remove_domain(domain_id: uuid.UUID, p: Principal = Depends(current_principal)):
    tid = p.require_role("owner")
    async with tx(tid, p.user_id) as conn:
        host = (
            await conn.execute(
                text(
                    "update tenant_domains set status = 'revoked', share_token = null "
                    "where id = :id and kind = 'custom' and status <> 'revoked' returning hostname"
                ),
                {"id": domain_id},
            )
        ).scalar_one_or_none()
        if host is None:
            raise ApiError(404, "not_found", "That domain isn't on your list.")
        await audit(conn, tid, p.user_id, "domain.removed", host)
        return await payload(conn, p)


@router.patch("/tenant/address")
async def rename_address(body: AddressIn, p: Principal = Depends(current_principal)):
    """Change the included address. The old one keeps working and sends visitors to the new one."""
    tid = p.require_role("owner")
    base = get_settings().base_domain
    new = body.slug
    hit("address_rename", str(tid), 5, 86400)
    try:
        async with tx(tid, p.user_id) as conn:
            current = (await conn.execute(text("select slug from tenants"))).scalar_one()
            if new == current:
                return await payload(conn, p)
            holder = (await conn.execute(text("select app.slug_owner(:s)"), {"s": new})).scalar()
            if holder is not None and holder != tid:
                raise ApiError(422, "validation_error", "Some fields need attention.", {"slug": "That address is taken. Try another."})
            formers = (
                await conn.execute(text("select count(*) from tenant_domains where kind = 'former' and status = 'active'"))
            ).scalar_one()
            back = holder == tid  # taking back one of our own earlier names
            if not back and formers >= MAX_FORMER:
                raise ApiError(409, "too_many_renames", "This address has been changed too many times. Keep the one you have.")
            await conn.execute(text("update tenant_domains set kind = 'former' where kind = 'default' and status = 'active'"))
            if back:
                await conn.execute(
                    text("update tenant_domains set kind = 'default' where kind = 'former' and status = 'active' and hostname = :h"),
                    {"h": f"{new}.{base}"},
                )
            else:
                await conn.execute(
                    text(
                        "insert into tenant_domains (tenant_id, hostname, kind, status, verified_at) values (:t, :h, 'default', 'active', now())"
                    ),
                    {"t": tid, "h": f"{new}.{base}"},
                )
            await conn.execute(text("update tenants set slug = :s"), {"s": new})
            await audit(conn, tid, p.user_id, "address.renamed", f"{new}.{base}", {"from": f"{current}.{base}"})
            return await payload(conn, p)
    except IntegrityError:
        raise ApiError(422, "validation_error", "Some fields need attention.", {"slug": "That address is taken. Try another."}) from None


@router.get("/public/host")
async def public_host(request: Request, host: str = Query(max_length=253)):
    """Where this hostname should send visitors: {"canonical": null} if here, or the restaurant's current address."""
    hit("public_host", client_ip(request), 300, 60)
    async with tx() as conn:
        canonical = (await conn.execute(text("select app.canonical_host(:h)"), {"h": host.split(":")[0]})).scalar()
    return {"canonical": canonical}


@router.get("/public/dns-steps/{token}")
async def dns_steps(token: str, request: Request):
    """The DNS steps an owner shared with whoever manages their domain. Records and status only; no account access."""
    hit("dns_steps", client_ip(request), 60, 60)
    if len(token) > 100:
        raise ApiError(404, "not_found", "This link isn't valid any more. Ask the restaurant for a new one.")
    async with tx() as conn:
        r = (await conn.execute(text("select * from app.domain_by_share_token(:t)"), {"t": token})).mappings().first()
    if r is None:
        raise ApiError(404, "not_found", "This link isn't valid any more. Ask the restaurant for a new one.")
    return {
        "restaurant": r["restaurant"],
        "hostname": r["hostname"],
        "mode": r["mode"],
        "status": r["status"],
        "zone": domain_check.zone_of(r["hostname"]),
        "records": domain_check.records(r["hostname"], r["mode"], r["verification_token"]) if r["status"] == "pending" else [],
        "check_detail": r["check_detail"],
        "check": r["check_report"],
        "checked_at": r["checked_at"],
    }


@router.post("/public/dns-steps/{token}/check")
async def dns_steps_check(token: str, request: Request):
    """The web person can check their work without an account. Same lookup as the owner's button."""
    hit("dns_steps_check", client_ip(request), 10, 600)
    async with tx() as conn:
        r = (await conn.execute(text("select id, tenant_id from app.domain_by_share_token(:t)"), {"t": token})).first()
    if r is None:
        raise ApiError(404, "not_found", "This link isn't valid any more. Ask the restaurant for a new one.")
    try:
        await check_domain(r.tenant_id, r.id, None)
    except IntegrityError:
        raise ApiError(409, "in_use", "That domain is already connected to another DineCaptain restaurant.") from None
    return await dns_steps(token, request)


@internal.get("/tls-ask")
async def tls_ask(domain: str = Query(max_length=253)):
    """For the web server only (it is not reachable from outside): may a certificate be issued for this hostname?"""
    host = domain.strip().lower().rstrip(".")
    # The platform's own address is always allowed: the web server asks about it too.
    if host == get_settings().public_app_url.split("://")[-1].split("/")[0].split(":")[0].lower():
        return Response(status_code=200)
    async with tx() as conn:
        ok = (await conn.execute(text("select app.host_is_live(:h)"), {"h": host})).scalar_one()
    return Response(status_code=200 if ok else 403)
