"""Features by restaurant type: which parts of the app a restaurant uses (a cloud kitchen has no tables or reception).

Defaults come from the restaurant type at sign-up; the owner can switch any of them on or off later.

Revision ID: 0022
Revises: 0021
"""

from alembic import op

revision = "0022"
down_revision = "0021"


def upgrade() -> None:
    op.execute(r"""
alter table public.tenants add column features jsonb not null default '{}'::jsonb;
alter table public.tenants add column closed_at timestamptz;
alter table public.tenants add column close_reason text;

create or replace function app.tenant_manifest(p_host text)
returns table (tenant_id uuid, name text, primary_color text, logo_updated_at timestamptz)
language sql stable security definer set search_path = public, pg_temp as $$
  select t.id, t.name, coalesce(b.primary_color, '#282c80'), b.logo_updated_at
  from public.tenant_domains d join public.tenants t on t.id = d.tenant_id left join public.branding b on b.tenant_id = t.id
  where d.hostname = lower(p_host) and d.status in ('active', 'verified') and t.status = 'active'
$$;
revoke all on function app.tenant_manifest(text) from public;
grant execute on function app.tenant_manifest(text) to dc_app;
""")


def downgrade() -> None:
    op.execute(r"""
drop function if exists app.tenant_manifest(text);
alter table public.tenants drop column if exists close_reason, drop column if exists closed_at, drop column if exists features;
""")
