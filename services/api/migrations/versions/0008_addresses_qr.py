"""Restaurant addresses and QR kit: renamable included address, own-domain guide data, table access mode.

- An included address that is renamed stays live as kind 'former', so codes printed with it keep working
  (the web app sends visitors on to the current address). A former name is never given to another restaurant.
- A custom domain records how it is connected: a subdomain by CNAME, or a bare domain by A record.
- A share token lets the owner send DNS steps to whoever manages the domain, without an account.
- tenants.table_access: 'guest_starts' (scanning a free table starts a visit) or 'staff_opens' (staff open
  the table first; a scanned code alone can't start a visit from outside the restaurant).

Revision ID: 0008
Revises: 0007
"""

from alembic import op

revision = "0008"
down_revision = "0007"


def upgrade() -> None:
    op.execute(r"""
alter table public.tenant_domains drop constraint tenant_domains_kind_check;
alter table public.tenant_domains add constraint tenant_domains_kind_check check (kind in ('default', 'former', 'custom'));
alter table public.tenant_domains add column mode text not null default 'cname' check (mode in ('cname', 'apex'));
alter table public.tenant_domains add column share_token text;
alter table public.tenant_domains add column check_report jsonb;
create unique index tenant_domains_share_token on public.tenant_domains (share_token) where share_token is not null;
-- One current included address per restaurant.
create unique index tenant_domains_one_default on public.tenant_domains (tenant_id) where kind = 'default' and status = 'active';

alter table public.tenants add column table_access text not null default 'guest_starts'
  check (table_access in ('guest_starts', 'staff_opens'));

-- A name is taken if a restaurant uses it now or used it before (its printed codes still point there).
create or replace function app.slug_taken(p_slug text) returns boolean
language sql stable security definer set search_path = public, pg_temp as $$
  select exists (select 1 from public.tenants where slug = p_slug)
      or exists (select 1 from public.tenant_domains
                 where kind in ('default', 'former') and status = 'active' and split_part(hostname, '.', 1) = p_slug)
$$;

-- Which restaurant a name belonged to before, if any (only that restaurant may take it back).
create function app.slug_owner(p_slug text) returns uuid
language sql stable security definer set search_path = public, pg_temp as $$
  select coalesce(
    (select id from public.tenants where slug = p_slug),
    (select tenant_id from public.tenant_domains
     where kind in ('default', 'former') and status = 'active' and split_part(hostname, '.', 1) = p_slug limit 1))
$$;

-- Where a live hostname should send visitors: null when it is already the place to be,
-- otherwise the restaurant's current included address (for a renamed one).
create function app.canonical_host(p_host text) returns text
language sql stable security definer set search_path = public, pg_temp as $$
  select c.hostname
  from public.tenant_domains f
  join public.tenants t on t.id = f.tenant_id and t.status = 'active'
  join public.tenant_domains c on c.tenant_id = f.tenant_id and c.kind = 'default' and c.status = 'active'
  where f.hostname = lower(p_host) and f.kind = 'former' and f.status = 'active'
$$;

-- DNS steps shared with a restaurant's web person: only what they need to type, for a request still open.
create function app.domain_by_share_token(p_token text)
returns table (id uuid, tenant_id uuid, restaurant text, hostname text, mode text, status text,
               verification_token text, check_detail text, check_report jsonb, checked_at timestamptz)
language sql stable security definer set search_path = public, pg_temp as $$
  select d.id, d.tenant_id, t.name, d.hostname, d.mode, d.status, d.verification_token, d.check_detail, d.check_report, d.checked_at
  from public.tenant_domains d join public.tenants t on t.id = d.tenant_id
  where d.share_token = p_token and d.kind = 'custom' and d.status in ('pending', 'active') and t.status = 'active'
$$;

-- Pending custom domains across all restaurants, for the background DNS re-check (a week at most).
create function app.domains_to_recheck(p_limit int) returns table (id uuid, tenant_id uuid)
language sql stable security definer set search_path = public, pg_temp as $$
  select d.id, d.tenant_id from public.tenant_domains d join public.tenants t on t.id = d.tenant_id
  where d.kind = 'custom' and d.status = 'pending' and t.status = 'active' and d.created_at > now() - interval '7 days'
    and (d.checked_at is null or d.checked_at < now() - interval '5 minutes')
  order by d.checked_at nulls first limit p_limit
$$;

-- The restaurant behind a hostname, for the public browse-only menu.
create function app.tenant_id_for_host(p_host text) returns uuid
language sql stable security definer set search_path = public, pg_temp as $$
  select d.tenant_id from public.tenant_domains d join public.tenants t on t.id = d.tenant_id
  where d.hostname = lower(p_host) and d.status = 'active' and t.status = 'active'
$$;

revoke all on function app.slug_owner(text), app.canonical_host(text), app.domain_by_share_token(text),
  app.domains_to_recheck(int), app.tenant_id_for_host(text) from public;
grant execute on function app.slug_owner(text), app.canonical_host(text), app.domain_by_share_token(text),
  app.domains_to_recheck(int), app.tenant_id_for_host(text) to dc_app;
""")


def downgrade() -> None:
    op.execute(r"""
drop function if exists app.tenant_id_for_host(text);
drop function if exists app.domains_to_recheck(int);
drop function if exists app.domain_by_share_token(text);
drop function if exists app.canonical_host(text);
drop function if exists app.slug_owner(text);
create or replace function app.slug_taken(p_slug text) returns boolean
language sql stable security definer set search_path = public, pg_temp as $$
  select exists (select 1 from public.tenants where slug = p_slug)
$$;
alter table public.tenants drop column if exists table_access;
drop index if exists public.tenant_domains_one_default;
drop index if exists public.tenant_domains_share_token;
alter table public.tenant_domains drop column if exists check_report;
alter table public.tenant_domains drop column if exists share_token;
alter table public.tenant_domains drop column if exists mode;
delete from public.tenant_domains where kind = 'former';
alter table public.tenant_domains drop constraint tenant_domains_kind_check;
alter table public.tenant_domains add constraint tenant_domains_kind_check check (kind in ('default', 'custom'));
""")
