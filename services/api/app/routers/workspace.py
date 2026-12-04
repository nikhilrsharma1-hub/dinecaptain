import base64
import binascii
import json
import uuid

from fastapi import APIRouter, Depends, Query, Request, Response
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from .. import live
from ..audit import audit
from ..config import get_settings
from ..db import OUTLET, tx
from ..deps import MANAGERS, Principal, client_ip, current_principal
from ..errors import ApiError
from ..ratelimit import hit
from ..schemas import BrandingPatch, CopyMenuIn, LogoIn, OnboardingPatch, OutletIn, ServiceRulesIn, TenantPatch
from ..tenancy import ONBOARDING_STEPS

router = APIRouter(prefix="/api/v1", tags=["workspace"])

# The browser re-encodes the logo (at most 512 px) before upload; the server still checks what it stores.
LOGO_MAX = 256 * 1024
LOGO_MAGIC = {"image/png": (b"\x89PNG\r\n\x1a\n",), "image/jpeg": (b"\xff\xd8\xff",), "image/webp": (b"RIFF",)}


def logo_url(tenant_id, updated_at) -> str | None:
    """Public address of a restaurant's logo; the timestamp makes a new upload a new address (long cache)."""
    if updated_at is None:
        return None
    return f"/api/v1/public/logo/{tenant_id}?v={int(updated_at.timestamp())}"


# Steps that have a working screen in this release; the rest open in later phases.
LIVE_STEPS = {"profile", "brand", "floors", "cameras", "mapping", "staff", "menu", "kitchen", "applications"}
# A step can only be marked done once the thing it sets up really exists.
READY = {
    "floors": ("select 1 from dining_tables where archived_at is null limit 1", "Add at least one table first."),
    "menu": ("select 1 from menu_versions limit 1", "Publish your menu first."),
    "kitchen": ("select 1 from stations where archived_at is null limit 1", "Add at least one kitchen station first."),
    "applications": ("select 1 from dining_tables where archived_at is null limit 1", "Add tables first, so there are codes to print."),
}


@router.get("/public/config")
async def public_config():
    return {"base_domain": get_settings().base_domain}


@router.get("/public/tenant")
async def tenant_for_host(request: Request, host: str = Query(max_length=253)):
    """Public branding for a restaurant's sign-in page, looked up by hostname."""
    hit("public_tenant", client_ip(request), 60, 60)  # enough for real use, too slow for listing restaurants
    async with tx() as conn:
        r = (
            (await conn.execute(text("select name, slug, primary_color from app.tenant_for_host(:h)"), {"h": host.split(":")[0]}))
            .mappings()
            .first()
        )
    if r is None:
        raise ApiError(404, "not_found", "No restaurant at this address.")
    return dict(r)


@router.get("/tenant")
async def get_tenant(p: Principal = Depends(current_principal)):
    tid = p.require_tenant()
    async with tx(tid, p.user_id) as conn:
        t = (
            (await conn.execute(text("select id, name, slug, restaurant_type, status, table_access, created_at from tenants")))
            .mappings()
            .one()
        )
        b = (
            (
                await conn.execute(
                    text("select primary_color, display_font, receipt_header, show_endorsement, logo_updated_at from branding")
                )
            )
            .mappings()
            .one()
        )
        d = (
            (await conn.execute(text("select hostname, kind, status from tenant_domains where status <> 'revoked' order by kind")))
            .mappings()
            .all()
        )
    brand = {k: v for k, v in b.items() if k != "logo_updated_at"} | {"logo_url": logo_url(tid, b["logo_updated_at"])}
    return {**t, "branding": brand, "domains": [dict(x) for x in d]}


@router.patch("/tenant")
async def patch_tenant(body: TenantPatch, p: Principal = Depends(current_principal)):
    tid = p.require_role(*MANAGERS)
    async with tx(tid, p.user_id) as conn:
        await conn.execute(
            text("update tenants set name = coalesce(:n, name), restaurant_type = coalesce(:rt, restaurant_type)"),
            {"n": body.name, "rt": body.restaurant_type},
        )
        await audit(conn, tid, p.user_id, "tenant.updated", None, body.model_dump(exclude_none=True))
    return await get_tenant(p)


@router.patch("/tenant/branding")
async def patch_branding(body: BrandingPatch, p: Principal = Depends(current_principal)):
    tid = p.require_role(*MANAGERS)
    fields = body.model_dump(exclude_unset=True)
    if fields:
        sets = ", ".join(f"{k} = :{k}" for k in fields)  # keys come from the schema, not the client
        async with tx(tid, p.user_id) as conn:
            await conn.execute(text(f"update branding set {sets}, updated_at = now()"), fields)  # noqa: S608
            await audit(conn, tid, p.user_id, "branding.updated", None, fields)
    return await get_tenant(p)


@router.put("/tenant/branding/logo")
async def put_logo(body: LogoIn, p: Principal = Depends(current_principal)):
    tid = p.require_role(*MANAGERS)
    try:
        data = base64.b64decode(body.data, validate=True)
    except (binascii.Error, ValueError):
        raise ApiError(422, "validation_error", "That picture couldn't be read.", {"logo": "Choose a PNG, JPEG or WebP picture."}) from None
    if not data or len(data) > LOGO_MAX:
        raise ApiError(422, "validation_error", "That picture is too large.", {"logo": "Use a picture under 256 KB."})
    if not data.startswith(LOGO_MAGIC[body.type]) or (body.type == "image/webp" and data[8:12] != b"WEBP"):
        raise ApiError(
            422, "validation_error", "That file isn't the picture type it claims to be.", {"logo": "Choose a PNG, JPEG or WebP picture."}
        )
    async with tx(tid, p.user_id) as conn:
        await conn.execute(
            text("update branding set logo = :l, logo_type = :t, logo_updated_at = now(), updated_at = now()"), {"l": data, "t": body.type}
        )
        await audit(conn, tid, p.user_id, "branding.logo_set", None, {"type": body.type, "bytes": len(data)})
    return await get_tenant(p)


@router.delete("/tenant/branding/logo")
async def delete_logo(p: Principal = Depends(current_principal)):
    tid = p.require_role(*MANAGERS)
    async with tx(tid, p.user_id) as conn:
        await conn.execute(text("update branding set logo = null, logo_type = null, logo_updated_at = null, updated_at = now()"))
        await audit(conn, tid, p.user_id, "branding.logo_removed", None)
    return await get_tenant(p)


@router.get("/public/logo/{tenant_id}")
async def public_logo(tenant_id: uuid.UUID):
    """A restaurant's logo for guest pages, printed cards and bills. Served as the exact stored type, never sniffed."""
    async with tx() as conn:
        r = (await conn.execute(text("select logo, logo_type from app.tenant_logo(:t)"), {"t": tenant_id})).first()
    if r is None:
        raise ApiError(404, "not_found", "No logo.")
    return Response(
        bytes(r.logo),
        media_type=r.logo_type,
        headers={
            "cache-control": "public, max-age=31536000, immutable",
            "x-content-type-options": "nosniff",
            "content-security-policy": "default-src 'none'",
        },
    )


@router.get("/outlets")
async def outlets(p: Principal = Depends(current_principal)):
    tid = p.require_tenant()
    async with tx(tid, p.user_id) as conn:
        rows = (
            (
                await conn.execute(
                    text("select id, name, address, timezone, hours from outlets where archived_at is null order by created_at")
                )
            )
            .mappings()
            .all()
        )
    return [dict(r) for r in rows]


@router.get("/tenant/service-rules")
async def get_rules(p: Principal = Depends(current_principal)):
    tid = p.require_role(*MANAGERS)
    async with tx(tid, p.user_id) as conn:
        return await live.rules(conn)


@router.put("/tenant/service-rules")
async def put_rules(body: ServiceRulesIn, p: Principal = Depends(current_principal)):
    """How fast unanswered calls escalate, and how late food may run before the kitchen is alerted."""
    tid = p.require_role(*MANAGERS)
    async with tx(tid, p.user_id) as conn:
        await conn.execute(text("update tenants set service_rules = cast(:r as jsonb)"), {"r": json.dumps(body.model_dump())})
        await audit(conn, tid, p.user_id, "service_rules.updated", None, body.model_dump())
        return await live.rules(conn)


@router.post("/outlets", status_code=201)
async def add_outlet(body: OutletIn, p: Principal = Depends(current_principal)):
    """A new branch. Owners and managers can work in it at once; staff are added to it from Staff."""
    tid = p.require_role(*MANAGERS)
    OUTLET.set(None)  # this works across branches
    try:
        async with tx(tid, p.user_id) as conn:
            oid = (
                await conn.execute(
                    text("insert into outlets (tenant_id, name, address, timezone) values (:t, :n, :a, :tz) returning id"),
                    {"t": tid, "n": body.name, "a": body.address, "tz": body.timezone},
                )
            ).scalar_one()
            await conn.execute(
                text(
                    "insert into outlet_memberships (tenant_id, outlet_id, user_id) select :t, :o, user_id from tenant_memberships "
                    "where status = 'active' and role in ('owner', 'manager') on conflict do nothing"
                ),
                {"t": tid, "o": oid},
            )
            await audit(conn, tid, p.user_id, "outlet.added", str(oid), {"name": body.name})
    except IntegrityError:
        raise ApiError(
            422, "validation_error", "Some fields need attention.", {"name": "You already have a branch with this name."}
        ) from None
    return {"id": oid, "outlets": await outlets(p)}


@router.post("/outlets/{outlet_id}/copy-menu")
async def copy_menu(outlet_id: uuid.UUID, body: CopyMenuIn, p: Principal = Depends(current_principal)):
    """Copy another branch's kitchen stations and menu (dishes, prices, options) into this one, unpublished.

    The new branch can change prices or dishes afterwards and publishes when ready."""
    tid = p.require_role(*MANAGERS)
    if body.from_outlet_id == outlet_id:
        raise ApiError(422, "validation_error", "Choose a different branch to copy from.")
    OUTLET.set(None)
    async with tx(tid, p.user_id) as conn:
        found = (
            await conn.execute(
                text("select count(*) from outlets where id = any(:ids) and archived_at is null"), {"ids": [outlet_id, body.from_outlet_id]}
            )
        ).scalar_one()
        if found != 2:
            raise ApiError(404, "not_found", "Branch not found.")
        if (
            await conn.execute(text("select 1 from menu_categories where outlet_id = :o and archived_at is null limit 1"), {"o": outlet_id})
        ).first():
            raise ApiError(409, "menu_exists", "This branch already has a menu. Copy only into a branch with an empty menu.")
        # Stations by name (reuse one the branch already has).
        await conn.execute(
            text(
                "insert into stations (tenant_id, outlet_id, name) select :t, :to, s.name from stations s where s.outlet_id = :from and s.archived_at is null "
                "and not exists (select 1 from stations x where x.outlet_id = :to and x.archived_at is null and lower(x.name) = lower(s.name))"
            ),
            {"t": tid, "to": outlet_id, "from": body.from_outlet_id},
        )
        cats = (
            await conn.execute(
                text("select id, name, sort from menu_categories where outlet_id = :f and archived_at is null"), {"f": body.from_outlet_id}
            )
        ).all()
        items_copied = 0
        for c in cats:
            new_cat = (
                await conn.execute(
                    text("insert into menu_categories (tenant_id, outlet_id, name, sort) values (:t, :o, :n, :s) returning id"),
                    {"t": tid, "o": outlet_id, "n": c.name, "s": c.sort},
                )
            ).scalar_one()
            items = (
                (await conn.execute(text("select * from menu_items where category_id = :c and archived_at is null"), {"c": c.id}))
                .mappings()
                .all()
            )
            for it in items:
                station = None
                if it["station_id"]:
                    station = (
                        await conn.execute(
                            text(
                                "select x.id from stations x join stations s on lower(s.name) = lower(x.name) "
                                "where s.id = :s and x.outlet_id = :o and x.archived_at is null limit 1"
                            ),
                            {"s": it["station_id"], "o": outlet_id},
                        )
                    ).scalar()
                new_item = (
                    await conn.execute(
                        text(
                            "insert into menu_items (tenant_id, category_id, name, description, price_paise, tax_bps, diet, allergens, station_id, prep_minutes, available, sort) "
                            "values (:t, :c, :n, :d, :p, :tax, :diet, :al, :st, :prep, :av, :so) returning id"
                        ),
                        {"t": tid, "c": new_cat, "n": it["name"], "d": it["description"], "p": it["price_paise"], "tax": it["tax_bps"], "diet": it["diet"],
                         "al": it["allergens"], "st": station, "prep": it["prep_minutes"], "av": it["available"], "so": it["sort"]},
                    )
                ).scalar_one()  # fmt: skip
                items_copied += 1
                for g in (await conn.execute(text("select * from modifier_groups where item_id = :i"), {"i": it["id"]})).mappings().all():
                    new_g = (
                        await conn.execute(
                            text(
                                "insert into modifier_groups (tenant_id, item_id, name, min_select, max_select, sort) values (:t, :i, :n, :mi, :ma, :so) returning id"
                            ),
                            {"t": tid, "i": new_item, "n": g["name"], "mi": g["min_select"], "ma": g["max_select"], "so": g["sort"]},
                        )
                    ).scalar_one()
                    await conn.execute(
                        text(
                            "insert into modifier_options (tenant_id, group_id, name, price_delta_paise, sort) "
                            "select :t, :g, name, price_delta_paise, sort from modifier_options where group_id = :old"
                        ),
                        {"t": tid, "g": new_g, "old": g["id"]},
                    )
        await audit(conn, tid, p.user_id, "outlet.menu_copied", str(outlet_id), {"from": str(body.from_outlet_id), "items": items_copied})
    return {"categories": len(cats), "items": items_copied}


@router.patch("/outlets/{outlet_id}")
async def patch_outlet(outlet_id: str, body: OutletIn, p: Principal = Depends(current_principal)):
    tid = p.require_role(*MANAGERS)
    try:
        async with tx(tid, p.user_id) as conn:
            r = (
                (
                    await conn.execute(
                        text(
                            "update outlets set name = :n, address = :a, timezone = :tz, hours = coalesce(cast(:h as jsonb), hours) where id = cast(:id as uuid) "
                            "returning id, name, address, timezone, hours"
                        ),
                        {
                            "n": body.name,
                            "a": body.address,
                            "tz": body.timezone,
                            "id": outlet_id,
                            "h": json.dumps(body.hours) if body.hours is not None else None,
                        },
                    )
                )
                .mappings()
                .first()
            )
    except IntegrityError:
        raise ApiError(
            422, "validation_error", "Some fields need attention.", {"name": "You already have an outlet with this name."}
        ) from None
    if r is None:
        raise ApiError(404, "not_found", "Outlet not found.")
    return dict(r)


@router.get("/onboarding")
async def onboarding(p: Principal = Depends(current_principal)):
    tid = p.require_tenant()
    async with tx(tid, p.user_id) as conn:
        rows = {r.step: r for r in (await conn.execute(text("select step, status, data, updated_at from onboarding_steps"))).all()}
    steps = [{"step": s, "status": rows[s].status, "data": rows[s].data, "available": s in LIVE_STEPS} for s in ONBOARDING_STEPS]
    done = sum(1 for s in steps if s["status"] in ("done", "skipped"))
    return {"steps": steps, "done": done, "total": len(steps)}


@router.patch("/onboarding/{step}")
async def patch_onboarding(step: str, body: OnboardingPatch, p: Principal = Depends(current_principal)):
    tid = p.require_role(*MANAGERS)
    if step not in ONBOARDING_STEPS:
        raise ApiError(404, "not_found", "Unknown setup step.")
    if body.status == "done" and step not in LIVE_STEPS:
        raise ApiError(409, "step_unavailable", "This step opens in a later release.")
    async with tx(tid, p.user_id) as conn:
        if body.status == "done" and step in READY:
            sql, why = READY[step]
            if not (await conn.execute(text(sql))).first():
                raise ApiError(409, "not_ready", why)
        await conn.execute(
            text(
                "update onboarding_steps set status = coalesce(:s, status), "
                "data = case when cast(:d as jsonb) is null then data else data || cast(:d as jsonb) end, "
                "updated_at = now() where step = :step"
            ),
            {"s": body.status, "d": json.dumps(body.data) if body.data is not None else None, "step": step},
        )
        await audit(conn, tid, p.user_id, "onboarding.updated", step, {"status": body.status})
    return await onboarding(p)
