"""Cameras and vision: workers, cameras, table zones, observations.

Revision ID: 0005
Revises: 0004
"""

from alembic import op

revision = "0005"
down_revision = "0004"

TABLES = ["vision_workers", "cameras", "camera_zones", "vision_events", "table_observations"]

UP = r"""
-- A vision worker is a separate program (in the cloud or on a small computer at the restaurant) that reads the
-- camera streams and sends structured observations. It signs in with a token; only the hash is stored.
create table public.vision_workers (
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

create table public.cameras (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null,
  outlet_id uuid not null,
  section_id uuid,
  name text not null check (length(name) between 1 and 60),
  -- rtsp: a network camera or recorder channel. fixture: a recorded test clip (never in production).
  source_kind text not null check (source_kind in ('rtsp', 'fixture')),
  -- internet: the stream is reachable from outside, so private addresses are refused.
  -- onsite: the worker runs inside the restaurant's network and may use private addresses.
  network text not null default 'onsite' check (network in ('internet', 'onsite')),
  -- The full stream address, including any username and password, encrypted. Never sent to browsers.
  stream_enc text not null,
  -- What people see instead: host and path only.
  stream_label text not null,
  enabled boolean not null default true,
  modules text[] not null default '{occupancy,raised_hand}',
  -- Reported by the worker.
  health text not null default 'never' check (health in ('never', 'ok', 'degraded', 'frozen', 'dark', 'unreachable')),
  health_detail text not null default '',
  last_heartbeat_at timestamptz,
  last_frame_at timestamptz,
  fps real,
  width int,
  height int,
  -- One still frame for drawing table areas on. Replaced each time, never accumulated.
  snapshot bytea,
  snapshot_at timestamptz,
  -- A picture is only taken when a manager asks for one.
  snapshot_requested_at timestamptz,
  -- Bumped whenever table areas change, so the worker and old observations can be told apart.
  mapping_version int not null default 1,
  mapping_checked_at timestamptz,
  mapping_checked_by uuid,
  created_at timestamptz not null default now(),
  archived_at timestamptz,
  foreign key (tenant_id, outlet_id) references public.outlets (tenant_id, id) on delete cascade,
  foreign key (tenant_id, section_id) references public.sections (tenant_id, id),
  unique (tenant_id, id),
  check (snapshot is null or octet_length(snapshot) <= 400000)
);
create index cameras_outlet on public.cameras (tenant_id, outlet_id) where archived_at is null;

-- The area of the picture where a table's guests sit. Points are fractions (0 to 1) of the frame.
create table public.camera_zones (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null,
  camera_id uuid not null,
  table_id uuid not null,
  polygon jsonb not null,
  created_at timestamptz not null default now(),
  foreign key (tenant_id, camera_id) references public.cameras (tenant_id, id) on delete cascade,
  foreign key (tenant_id, table_id) references public.dining_tables (tenant_id, id) on delete cascade,
  -- One camera is the authority for a table, so two cameras can never count the same guests twice.
  unique (table_id)
);
create index camera_zones_camera on public.camera_zones (camera_id);

-- Everything a worker reported, and what the system did about it.
create table public.vision_events (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null,
  camera_id uuid not null,
  table_id uuid,
  kind text not null check (kind in ('occupancy', 'raised_hand')),
  confidence real not null check (confidence between 0 and 1),
  payload jsonb not null default '{}',
  observed_at timestamptz not null,
  received_at timestamptz not null default now(),
  mapping_version int not null,
  model text not null default '',
  idempotency_key text not null check (length(idempotency_key) between 8 and 80),
  outcome text not null check (outcome in ('recorded', 'task_created', 'duplicate_request', 'low_confidence', 'unchecked_mapping', 'stale', 'module_off')),
  task_id uuid,
  foreign key (tenant_id, camera_id) references public.cameras (tenant_id, id) on delete cascade,
  unique (tenant_id, idempotency_key)
);
create index vision_events_recent on public.vision_events (tenant_id, received_at desc);

-- What the camera currently believes about a table. Separate from the dining session on purpose:
-- a camera never opens, closes or pays a table.
create table public.table_observations (
  table_id uuid primary key,
  tenant_id uuid not null,
  camera_id uuid not null,
  state text not null check (state in ('occupied', 'vacant')),
  guest_count int not null default 0 check (guest_count between 0 and 50),
  confidence real not null,
  since timestamptz not null,
  observed_at timestamptz not null,
  foreign key (tenant_id, table_id) references public.dining_tables (tenant_id, id) on delete cascade,
  foreign key (tenant_id, camera_id) references public.cameras (tenant_id, id) on delete cascade
);

alter table public.tasks drop constraint tasks_kind_check;
alter table public.tasks add constraint tasks_kind_check check (kind in ('call_waiter', 'water', 'bill', 'serve', 'clean', 'other', 'greet'));
alter table public.tasks drop constraint tasks_source_check;
alter table public.tasks add constraint tasks_source_check check (source in ('guest', 'kitchen', 'staff', 'system', 'camera'));
-- How sure the camera was, for tasks it raised. Null for everything people did themselves.
alter table public.tasks add column confidence real;
"""


def upgrade() -> None:
    op.execute(UP)
    for t in TABLES:
        op.execute(f"""
alter table public.{t} enable row level security;
alter table public.{t} force row level security;
create policy tenant_isolation on public.{t} for all to dc_app
  using (tenant_id = app.tenant_id()) with check (tenant_id = app.tenant_id());
grant select, insert, update, delete on public.{t} to dc_app;""")
    op.execute(r"""
-- A worker signs in with only its token: find which restaurant and outlet it belongs to.
create function app.vision_worker(p_hash bytea)
returns table (id uuid, tenant_id uuid, outlet_id uuid)
language sql stable security definer set search_path = public, pg_temp as $$
  select id, tenant_id, outlet_id from public.vision_workers where token_hash = p_hash and revoked_at is null
$$;
revoke all on function app.vision_worker(bytea) from public;
grant execute on function app.vision_worker(bytea) to dc_app;
""")


def downgrade() -> None:
    op.execute("drop function if exists app.vision_worker(bytea)")
    op.execute("alter table public.tasks drop column if exists confidence")
    for t in reversed(TABLES):
        op.execute(f"drop table if exists public.{t} cascade")
