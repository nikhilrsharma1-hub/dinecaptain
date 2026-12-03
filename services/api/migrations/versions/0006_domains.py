"""Custom domains: pending requests no longer reserve a hostname; live-host lookup for HTTPS issuance.

Revision ID: 0006
Revises: 0005
"""

from alembic import op

revision = "0006"
down_revision = "0005"


def upgrade() -> None:
    op.execute(r"""
-- Before: any non-revoked row held the hostname, so an unverified request could block the real owner.
-- Now only a hostname whose ownership was proven is exclusive. A restaurant can't list the same name twice.
drop index public.tenant_domains_live_host;
create unique index tenant_domains_live_host on public.tenant_domains (hostname) where status in ('verified', 'active');
create unique index tenant_domains_one_request on public.tenant_domains (tenant_id, hostname) where status <> 'revoked';
alter table public.tenant_domains add column checked_at timestamptz;
alter table public.tenant_domains add column check_detail text;

-- Asked by the web server before it requests an HTTPS certificate for a hostname. Only says yes or no.
create function app.host_is_live(p_host text) returns boolean
language sql stable security definer set search_path = public, pg_temp as $$
  select exists (
    select 1 from public.tenant_domains d join public.tenants t on t.id = d.tenant_id
    where d.hostname = lower(p_host) and d.status = 'active' and t.status = 'active')
$$;
revoke all on function app.host_is_live(text) from public;
grant execute on function app.host_is_live(text) to dc_app;

-- Only live hostnames show a restaurant's sign-in branding (was: verified or active).
create or replace function app.tenant_for_host(p_host text)
returns table (tenant_id uuid, name text, slug text, primary_color text, status text)
language sql stable security definer set search_path = public, pg_temp as $$
  select t.id, t.name, t.slug, coalesce(b.primary_color, '#282c80'), t.status
  from public.tenant_domains d join public.tenants t on t.id = d.tenant_id
  left join public.branding b on b.tenant_id = t.id
  where d.hostname = lower(p_host) and d.status = 'active' and t.status = 'active'
$$;
""")


def downgrade() -> None:
    op.execute(r"""
create or replace function app.tenant_for_host(p_host text)
returns table (tenant_id uuid, name text, slug text, primary_color text, status text)
language sql stable security definer set search_path = public, pg_temp as $$
  select t.id, t.name, t.slug, coalesce(b.primary_color, '#282c80'), t.status
  from public.tenant_domains d join public.tenants t on t.id = d.tenant_id
  left join public.branding b on b.tenant_id = t.id
  where d.hostname = lower(p_host) and d.status in ('active', 'verified') and t.status = 'active'
$$;
drop function if exists app.host_is_live(text);
alter table public.tenant_domains drop column if exists check_detail;
alter table public.tenant_domains drop column if exists checked_at;
drop index if exists public.tenant_domains_one_request;
drop index if exists public.tenant_domains_live_host;
create unique index tenant_domains_live_host on public.tenant_domains (hostname) where status <> 'revoked';
""")
