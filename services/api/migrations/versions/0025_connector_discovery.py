"""One-click site connector (SAI Connector style): download, it finds the cameras itself, add them with one login.

- site_connectors.found: what the connector found on its own network (devices, networks, when), as it reported it.
- site_connectors.pair_code_enc: the current one-time code, sealed, so the download can carry it in its file name
  and the page can show the same code (its hash is what pairing checks).
- connector_jobs: requests for a connector, picked up when it next checks in: "scan" (search the network again) and
  "read" (read one found device's camera list with the login the owner typed). The login is sealed, sent only to that
  connector, and wiped when the cameras are added or after 30 minutes.

Revision ID: 0025
Revises: 0024
"""

from alembic import op

revision = "0025"
down_revision = "0024"


def upgrade() -> None:
    op.execute(r"""
alter table public.site_connectors add column found jsonb;
alter table public.site_connectors add column found_at timestamptz;
alter table public.site_connectors add column scanning boolean not null default false;
alter table public.site_connectors add column platform text not null default '' check (length(platform) <= 60);
alter table public.site_connectors add column pair_code_enc text;
alter table public.site_connectors add column watch_until timestamptz;

create table public.connector_jobs (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null,
  connector_id uuid not null,
  kind text not null check (kind in ('scan', 'read')),
  host text check (length(host) <= 45),
  login_enc text,
  status text not null default 'waiting' check (status in ('waiting', 'sent', 'done', 'failed', 'added')),
  result jsonb,
  error text check (length(error) <= 300),
  created_by uuid not null,
  created_at timestamptz not null default now(),
  sent_at timestamptz,
  done_at timestamptz,
  foreign key (tenant_id, connector_id) references public.site_connectors (tenant_id, id) on delete cascade
);
create index connector_jobs_open on public.connector_jobs (connector_id, created_at) where status in ('waiting', 'sent');
alter table public.connector_jobs enable row level security;
alter table public.connector_jobs force row level security;
create policy tenant_isolation on public.connector_jobs for all to dc_app using (tenant_id = app.tenant_id()) with check (tenant_id = app.tenant_id());
grant select, insert, update, delete on public.connector_jobs to dc_app;
""")


def downgrade() -> None:
    op.execute(r"""
drop table if exists public.connector_jobs;
alter table public.site_connectors drop column if exists watch_until, drop column if exists pair_code_enc,
  drop column if exists platform, drop column if exists scanning, drop column if exists found_at, drop column if exists found;
""")
