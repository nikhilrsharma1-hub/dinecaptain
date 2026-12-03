"""Custom domains: a restaurant serves DineCaptain from its own address, once it has proven it owns it.

A hostname goes live only when (1) a TXT record carries this restaurant's token and (2) the hostname resolves to
our edge. The web server asks `/api/internal/tls-ask` before requesting a certificate, so no certificate is ever
issued for a hostname that isn't live.
"""

import ipaddress
import re
import uuid

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from .. import dns
from ..audit import audit
from ..config import get_settings
from ..db import tx
from ..deps import Principal, current_principal
from ..errors import ApiError
from ..ratelimit import hit
from ..schemas import DomainIn
from ..security import new_token

router = APIRouter(prefix="/api/v1", tags=["domains"])
internal = APIRouter(prefix="/api/internal", tags=["internal"], include_in_schema=False)

MAX_CUSTOM = 3
LABEL = re.compile(r"^(?!-)[a-z0-9-]{1,63}(?<!-)$")
RESERVED_TLDS = {"localhost", "local", "internal", "test", "example", "invalid", "lan", "home", "corp", "onion", "arpa"}
TXT_PREFIX = "_dc-verify"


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
    if len(labels) < 3 or not all(LABEL.match(x) for x in labels) or labels[-1].isdigit():
        raise bad("Use a subdomain you control, like order.yourrestaurant.in.")
    if labels[-1] in RESERVED_TLDS:
        raise bad("That address can't be reached from the internet.")
    s = get_settings()
    own = [s.base_domain, s.edge_hostname, s.public_app_url.split("://")[-1].split("/")[0].split(":")[0]]
    if any(o and (h == o.lower() or h.endswith("." + o.lower())) for o in own):
        raise bad("That address belongs to DineCaptain. Use your own domain.")
    return h


def _instructions(row) -> list[dict]:
    s = get_settings()
    return [
        {"type": "CNAME", "name": row["hostname"], "value": s.edge_hostname, "purpose": "Sends visitors to DineCaptain."},
        {
            "type": "TXT",
            "name": f"{TXT_PREFIX}.{row['hostname']}",
            "value": f"dc-verify={row['verification_token']}",
            "purpose": "Proves the domain is yours.",
        },
    ]


async def payload(conn, p: Principal) -> dict:
    rows = (
        (
            await conn.execute(
                text(
                    "select id, hostname, kind, status, verification_token, verified_at, checked_at, check_detail from tenant_domains "
                    "where status <> 'revoked' order by kind desc, created_at"
                )
            )
        )
        .mappings()
        .all()
    )
    s = get_settings()
    return {
        "enabled": bool(s.edge_hostname),
        "can_manage": p.role == "owner",
        "max_custom": MAX_CUSTOM,
        "domains": [
            {
                "id": r["id"],
                "hostname": r["hostname"],
                "kind": r["kind"],
                "status": r["status"],
                "verified_at": r["verified_at"],
                "checked_at": r["checked_at"],
                "check_detail": r["check_detail"],
                # The token only matters to the owner, who has to put it in DNS.
                "records": _instructions(r) if r["kind"] == "custom" and r["status"] == "pending" and p.role == "owner" else [],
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
    hit("domain_add", str(tid), 10, 3600)
    try:
        async with tx(tid, p.user_id) as conn:
            n = (await conn.execute(text("select count(*) from tenant_domains where kind = 'custom' and status <> 'revoked'"))).scalar_one()
            if n >= MAX_CUSTOM:
                raise ApiError(409, "too_many", f"You can connect up to {MAX_CUSTOM} domains. Remove one first.")
            await conn.execute(
                text(
                    "insert into tenant_domains (tenant_id, hostname, kind, status, verification_token) values (:t, :h, 'custom', 'pending', :tok)"
                ),
                {"t": tid, "h": host, "tok": new_token()[:32]},
            )
            await audit(conn, tid, p.user_id, "domain.requested", host)
            return await payload(conn, p)
    except IntegrityError:
        raise ApiError(409, "duplicate", "You've already added that domain.", {"hostname": "You've already added that domain."}) from None


@router.post("/domains/{domain_id}/verify")
async def verify_domain(domain_id: uuid.UUID, p: Principal = Depends(current_principal)):
    """Look the domain up in DNS now. Goes live only if both records are right."""
    tid = p.require_role("owner")
    s = get_settings()
    hit("domain_verify", str(tid), 20, 600)
    async with tx(tid, p.user_id) as conn:
        row = (
            (
                await conn.execute(
                    text("select id, hostname, verification_token, status from tenant_domains where id = :id and kind = 'custom'"),
                    {"id": domain_id},
                )
            )
            .mappings()
            .first()
        )
    if row is None or row["status"] == "revoked":
        raise ApiError(404, "not_found", "That domain isn't on your list.")
    if row["status"] == "active":
        async with tx(tid, p.user_id) as conn:
            return await payload(conn, p)

    # DNS is slow and outside our control: look it up with no database transaction held open.
    host = row["hostname"]
    values = await dns.txt(f"{TXT_PREFIX}.{host}")
    owned = any(v.strip().strip('"') == f"dc-verify={row['verification_token']}" for v in values)
    edge = set(s.edge_ips) or await dns.addresses(s.edge_hostname)
    points = await dns.addresses(host)
    routed = bool(points) and bool(edge) and points <= edge
    if not owned:
        detail = "We couldn't find the TXT record yet. DNS changes can take up to an hour to show."
    elif not points:
        detail = "The TXT record is right. The CNAME record isn't there yet."
    elif not routed:
        detail = "The TXT record is right, but the domain points somewhere other than DineCaptain. Check the CNAME record."
    else:
        detail = None

    try:
        async with tx(tid, p.user_id) as conn:
            if detail is None:
                await conn.execute(
                    text(
                        "update tenant_domains set status = 'active', verified_at = now(), checked_at = now(), check_detail = null where id = :id and status = 'pending'"
                    ),
                    {"id": domain_id},
                )
                await audit(conn, tid, p.user_id, "domain.activated", host)
            else:
                await conn.execute(
                    text("update tenant_domains set checked_at = now(), check_detail = :d where id = :id"), {"id": domain_id, "d": detail}
                )
            return await payload(conn, p)
    except IntegrityError:
        # Another restaurant has already proven this hostname. Say nothing about who.
        raise ApiError(
            409, "in_use", "That domain is already connected to a DineCaptain restaurant. Contact support if it is yours."
        ) from None


@router.delete("/domains/{domain_id}")
async def remove_domain(domain_id: uuid.UUID, p: Principal = Depends(current_principal)):
    tid = p.require_role("owner")
    async with tx(tid, p.user_id) as conn:
        host = (
            await conn.execute(
                text(
                    "update tenant_domains set status = 'revoked' where id = :id and kind = 'custom' and status <> 'revoked' returning hostname"
                ),
                {"id": domain_id},
            )
        ).scalar_one_or_none()
        if host is None:
            raise ApiError(404, "not_found", "That domain isn't on your list.")
        await audit(conn, tid, p.user_id, "domain.removed", host)
        return await payload(conn, p)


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
