"""Restaurant logo, kept in the database (small, re-encoded by the browser before upload).

A public, read-only lookup serves it to guest pages, sign-in pages, printed QR cards and bills without a session.

Revision ID: 0013
Revises: 0012
"""

from alembic import op

revision = "0013"
down_revision = "0012"


def upgrade() -> None:
    op.execute(r"""
alter table public.branding add column logo bytea check (logo is null or octet_length(logo) <= 262144);
alter table public.branding add column logo_type text check (logo_type in ('image/png', 'image/jpeg', 'image/webp'));
alter table public.branding add column logo_updated_at timestamptz;
alter table public.branding add constraint branding_logo_pair check ((logo is null) = (logo_type is null));

create function app.tenant_logo(p_tenant uuid) returns table (logo bytea, logo_type text, logo_updated_at timestamptz)
language sql stable security definer set search_path = public, pg_temp as $$
  select b.logo, b.logo_type, b.logo_updated_at from public.branding b
  join public.tenants t on t.id = b.tenant_id
  where b.tenant_id = p_tenant and b.logo is not null and t.status <> 'closed'
$$;
revoke all on function app.tenant_logo(uuid) from public;
grant execute on function app.tenant_logo(uuid) to dc_app;
""")


def downgrade() -> None:
    op.execute(r"""
drop function if exists app.tenant_logo(uuid);
alter table public.branding drop constraint if exists branding_logo_pair;
alter table public.branding drop column if exists logo_updated_at, drop column if exists logo_type, drop column if exists logo;
""")
