"""Camera pictures over HTTPS (SAI Connector style): no open ports, no VPN.

The site connector sends each camera's latest JPEG (about one a second) to the API over the restaurant's ordinary
outgoing HTTPS. The cloud vision worker reads the latest picture; managers see a near-live view from it. Only the
newest picture per camera is kept (each upload overwrites the last). Connectors can also pair with a short one-time
code typed on site instead of a long token.

Revision ID: 0023
Revises: 0022
"""

from alembic import op

revision = "0023"
down_revision = "0022"


def upgrade() -> None:
    op.execute(r"""
create table public.camera_frames (
  camera_id uuid primary key,
  tenant_id uuid not null,
  jpeg bytea not null check (octet_length(jpeg) <= 600000),
  width int, height int,
  captured_at timestamptz not null,
  updated_at timestamptz not null default now(),
  foreign key (tenant_id, camera_id) references public.cameras (tenant_id, id) on delete cascade
);
alter table public.camera_frames enable row level security;
alter table public.camera_frames force row level security;
create policy tenant_isolation on public.camera_frames for all to dc_app using (tenant_id = app.tenant_id()) with check (tenant_id = app.tenant_id());
grant select, insert, update, delete on public.camera_frames to dc_app;

alter table public.site_connectors add column pair_code_hash bytea;
alter table public.site_connectors add column pair_expires_at timestamptz;
alter table public.site_connectors alter column token_hash drop not null;

create function app.connector_by_pair_code(p_hash bytea) returns table (id uuid, tenant_id uuid)
language sql stable security definer set search_path = public, pg_temp as $$
  select id, tenant_id from public.site_connectors
  where pair_code_hash = p_hash and pair_expires_at > now() and revoked_at is null
$$;
revoke all on function app.connector_by_pair_code(bytea) from public;
grant execute on function app.connector_by_pair_code(bytea) to dc_app;
""")


def downgrade() -> None:
    op.execute(r"""
drop function if exists app.connector_by_pair_code(bytea);
alter table public.site_connectors drop column if exists pair_expires_at, drop column if exists pair_code_hash;
drop table if exists public.camera_frames;
""")
