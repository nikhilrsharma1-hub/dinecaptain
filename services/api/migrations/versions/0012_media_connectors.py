"""Cameras in the cloud: site connectors, cameras that arrive through them, and the worker's stage figures.

- site_connectors: a small program at the restaurant that reads cameras on the local network and pushes them,
  outbound only, to the cloud media server. It runs no AI. It signs in with its own revocable token (hash stored).
- cameras.source_kind 'connector': the camera's local address (sealed) goes only to its connector; the cloud worker
  reads the relayed stream from the media server.
- cameras.stages: what the S0 -> S1 ladder reports (frames looked at, model runs, model speed).

Revision ID: 0012
Revises: 0011
"""

from alembic import op

revision = "0012"
down_revision = "0011"

UP = r"""
create table public.site_connectors (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null,
  outlet_id uuid not null,
  name text not null check (length(name) between 1 and 60),
  token_hash bytea not null unique,
  version text not null default '',
  created_by uuid not null,
  created_at timestamptz not null default now(),
  last_seen_at timestamptz,
  revoked_at timestamptz,
  foreign key (tenant_id, outlet_id) references public.outlets (tenant_id, id) on delete cascade,
  unique (tenant_id, id)
);

alter table public.cameras drop constraint cameras_source_kind_check;
alter table public.cameras add constraint cameras_source_kind_check check (source_kind in ('rtsp', 'fixture', 'connector'));
alter table public.cameras add column connector_id uuid;
alter table public.cameras add constraint cameras_connector foreign key (tenant_id, connector_id) references public.site_connectors (tenant_id, id);
alter table public.cameras add constraint cameras_connector_needed check ((source_kind = 'connector') = (connector_id is not null));
alter table public.cameras add column relay_status text not null default '' check (length(relay_status) <= 200);
alter table public.cameras add column stages jsonb;

-- A connector signs in by token without a tenant context.
create function app.connector_by_token(p_hash bytea) returns table (id uuid, tenant_id uuid, outlet_id uuid)
language sql stable security definer set search_path = public, pg_temp as $$
  select id, tenant_id, outlet_id from public.site_connectors where token_hash = p_hash and revoked_at is null
$$;
revoke all on function app.connector_by_token(bytea) from public;
grant execute on function app.connector_by_token(bytea) to dc_app;
"""


def upgrade() -> None:
    op.execute(UP)
    op.execute("""
alter table public.site_connectors enable row level security;
alter table public.site_connectors force row level security;
create policy tenant_isolation on public.site_connectors for all to dc_app
  using (tenant_id = app.tenant_id()) with check (tenant_id = app.tenant_id());
grant select, insert, update, delete on public.site_connectors to dc_app;""")


def downgrade() -> None:
    op.execute(r"""
drop function if exists app.connector_by_token(bytea);
delete from public.cameras where source_kind = 'connector';
alter table public.cameras drop column if exists stages, drop column if exists relay_status;
alter table public.cameras drop constraint if exists cameras_connector_needed;
alter table public.cameras drop constraint if exists cameras_connector;
alter table public.cameras drop column if exists connector_id;
alter table public.cameras drop constraint cameras_source_kind_check;
alter table public.cameras add constraint cameras_source_kind_check check (source_kind in ('rtsp', 'fixture'));
drop table if exists public.site_connectors cascade;
""")
