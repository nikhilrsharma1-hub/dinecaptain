"""QR kit: everything a restaurant needs to print its own codes, and the browse-only menu its door code opens.

Codes always carry the restaurant's included address (<name>.<base domain>), not a custom domain: if the
restaurant later changes or removes its own domain, or renames the included address, printed codes keep working.
Table codes start or join a visit at that table; the restaurant code opens the menu to browse only.
"""

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import text

from .. import live
from ..audit import audit
from ..config import get_settings
from ..db import tx
from ..deps import MANAGERS, Principal, client_ip, current_principal
from ..errors import ApiError
from ..ratelimit import hit
from ..schemas import TableAccessIn
from .workspace import logo_url

router = APIRouter(prefix="/api/v1", tags=["qr"])


def site_url(host: str) -> str:
    """https://host, or for a local install the same scheme and port as the platform address."""
    app = get_settings().public_app_url
    scheme, _, rest = app.partition("://")
    port = rest.split("/")[0].partition(":")[2]
    return f"{scheme}://{host}" + (f":{port}" if port else "")


async def kit(conn) -> dict:
    t = (
        (
            await conn.execute(
                text(
                    "select t.id tenant_id, t.name, t.table_access, b.primary_color, b.display_font, b.logo_updated_at, "
                    "(select hostname from tenant_domains where kind = 'default' and status = 'active') host "
                    "from tenants t join branding b on b.tenant_id = t.id"
                )
            )
        )
        .mappings()
        .one()
    )
    sections = (
        (await conn.execute(text("select id, name from sections where archived_at is null order by sort, created_at"))).mappings().all()
    )
    tables = (
        (
            await conn.execute(
                text("select id, section_id, label, seats, qr_token from dining_tables where archived_at is null order by label")
            )
        )
        .mappings()
        .all()
    )
    base = site_url(t["host"])
    return {
        "restaurant": {
            "name": t["name"],
            "primary_color": t["primary_color"],
            "display_font": t["display_font"],
            "logo_url": logo_url(t["tenant_id"], t["logo_updated_at"]),
        },
        "host": t["host"],
        "menu_url": f"{base}/menu",
        "table_access": t["table_access"],
        "sections": [
            {
                "id": s["id"],
                "name": s["name"],
                "tables": [
                    {"id": x["id"], "label": x["label"], "seats": x["seats"], "url": f"{base}/t/{x['qr_token']}"}
                    for x in tables
                    if x["section_id"] == s["id"]
                ],
            }
            for s in sections
        ],
    }


@router.get("/qr-kit")
async def get_kit(p: Principal = Depends(current_principal)):
    tid = p.require_role(*MANAGERS)
    async with tx(tid, p.user_id) as conn:
        return await kit(conn)


@router.patch("/tenant/table-access")
async def set_table_access(body: TableAccessIn, p: Principal = Depends(current_principal)):
    """Who can start a visit at a table: a guest scanning the code, or only staff opening the table."""
    tid = p.require_role(*MANAGERS)
    async with tx(tid, p.user_id) as conn:
        await conn.execute(text("update tenants set table_access = :a"), {"a": body.table_access})
        await audit(conn, tid, p.user_id, "tenant.table_access", body.table_access)
        return await kit(conn)


@router.get("/public/menu")
async def public_menu(request: Request, host: str = Query(max_length=253)):
    """The published menu for the restaurant at this address, to browse. Ordering needs a table's code."""
    hit("public_menu", client_ip(request), 120, 60)
    async with tx() as conn:
        tid = (await conn.execute(text("select app.tenant_id_for_host(:h)"), {"h": host.split(":")[0]})).scalar()
    if tid is None:
        raise ApiError(404, "not_found", "No restaurant at this address.")
    async with tx(tid) as conn:
        head = (
            (
                await conn.execute(
                    text(
                        "select t.name, b.primary_color, (select id from outlets where archived_at is null order by created_at limit 1) outlet "
                        "from tenants t join branding b on b.tenant_id = t.id"
                    )
                )
            )
            .mappings()
            .one()
        )
        return {
            "restaurant": {"name": head["name"], "primary_color": head["primary_color"]},
            "menu": await live.guest_menu(conn, head["outlet"]),
        }
