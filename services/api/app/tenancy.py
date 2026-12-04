"""Creating a restaurant workspace: one transaction, scoped to the new tenant from the first insert."""

import json
import re
import unicodedata
import uuid

from sqlalchemy import text

from . import features
from .config import get_settings
from .schemas import RESERVED_SLUGS

ONBOARDING_STEPS = [
    "profile",
    "brand",
    "floors",
    "cameras",
    "mapping",
    "staff",
    "menu",
    "kitchen",
    "billing",
    "applications",
    "eoperator",
    "golive",
]


def slugify(name: str) -> str:
    s = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    s = re.sub(r"[^a-z0-9]+", "-", s).strip("-")[:40].strip("-")
    if len(s) < 3:
        s = (s + "-restaurant").strip("-")
    return s


async def free_slug(conn, base: str) -> str:
    cand, n = base, 1
    while cand in RESERVED_SLUGS or (await conn.execute(text("select app.slug_taken(:s)"), {"s": cand})).scalar():
        n += 1
        suffix = f"-{n}"
        cand = base[: 40 - len(suffix)].rstrip("-") + suffix
    return cand


async def bootstrap_tenant(conn, *, owner: uuid.UUID, name: str, slug: str, restaurant_type: str | None) -> uuid.UUID:
    """Caller has already checked the slug. Sets the transaction's tenant context to the new tenant."""
    tid = uuid.uuid4()
    await conn.execute(text("select set_config('app.tenant_id', :t, true)"), {"t": str(tid)})
    await conn.execute(
        text(
            "insert into tenants (id, name, slug, restaurant_type, created_by, features) values (:id, :n, :s, :rt, :u, cast(:f as jsonb))"
        ),
        {"id": tid, "n": name, "s": slug, "rt": restaurant_type, "u": owner, "f": json.dumps(features.defaults(restaurant_type))},
    )
    await conn.execute(
        text("insert into tenant_domains (tenant_id, hostname, kind, status, verified_at) values (:t, :h, 'default', 'active', now())"),
        {"t": tid, "h": f"{slug}.{get_settings().base_domain}"},
    )
    outlet = (
        await conn.execute(text("insert into outlets (tenant_id, name) values (:t, :n) returning id"), {"t": tid, "n": name})
    ).scalar_one()
    await conn.execute(text("insert into tenant_memberships (tenant_id, user_id, role) values (:t, :u, 'owner')"), {"t": tid, "u": owner})
    await conn.execute(
        text("insert into outlet_memberships (tenant_id, outlet_id, user_id) values (:t, :o, :u)"), {"t": tid, "o": outlet, "u": owner}
    )
    await conn.execute(text("insert into branding (tenant_id) values (:t)"), {"t": tid})
    await conn.execute(
        text("insert into onboarding_steps (tenant_id, step) select :t, unnest(cast(:steps as text[]))"),
        {"t": tid, "steps": ONBOARDING_STEPS},
    )
    return tid
