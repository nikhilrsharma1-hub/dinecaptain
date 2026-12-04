"""Incidents: things that went wrong in service (a complaint, a breakage, an injury, equipment down), with who handled them.

Revision ID: 0021
Revises: 0020
"""

from alembic import op

revision = "0021"
down_revision = "0020"


def upgrade() -> None:
    op.execute(r"""
create table public.incidents (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null,
  outlet_id uuid not null,
  kind text not null check (kind in ('complaint', 'safety', 'equipment', 'staff', 'hygiene', 'other')),
  severity text not null default 'normal' check (severity in ('low', 'normal', 'high')),
  title text not null check (length(title) between 3 and 120),
  details text not null default '' check (length(details) <= 2000),
  table_id uuid,
  status text not null default 'open' check (status in ('open', 'resolved')),
  resolution text not null default '' check (length(resolution) <= 1000),
  reported_by uuid,
  resolved_by uuid,
  created_at timestamptz not null default now(),
  resolved_at timestamptz,
  foreign key (tenant_id, outlet_id) references public.outlets (tenant_id, id) on delete cascade,
  foreign key (tenant_id, table_id) references public.dining_tables (tenant_id, id),
  unique (tenant_id, id)
);
create index incidents_open on public.incidents (tenant_id, created_at desc);
alter table public.incidents enable row level security;
alter table public.incidents force row level security;
create policy tenant_isolation on public.incidents for all to dc_app using (tenant_id = app.tenant_id()) with check (tenant_id = app.tenant_id());
create policy outlet_scope on public.incidents as restrictive for all to dc_app
  using (app.outlet_id() is null or outlet_id = app.outlet_id()) with check (app.outlet_id() is null or outlet_id = app.outlet_id());
grant select, insert, update on public.incidents to dc_app;
""")


def downgrade() -> None:
    op.execute("drop table if exists public.incidents;")
