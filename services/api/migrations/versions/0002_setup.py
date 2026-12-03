"""Restaurant setup: sections, tables, kitchen stations, menu (draft + published versions), shifts, assignments.

Revision ID: 0002
Revises: 0001
"""

from alembic import op

revision = "0002"
down_revision = "0001"

TABLES = [
    "sections", "dining_tables", "stations", "menu_categories", "menu_items", "modifier_groups", "modifier_options",
    "menu_versions", "shifts", "section_assignments",
]  # fmt: skip

UP = r"""
create table public.sections (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null,
  outlet_id uuid not null,
  name text not null check (length(name) between 1 and 60),
  sort int not null default 0,
  created_at timestamptz not null default now(),
  archived_at timestamptz,
  foreign key (tenant_id, outlet_id) references public.outlets (tenant_id, id) on delete cascade,
  unique (tenant_id, id)
);
create unique index sections_live_name on public.sections (outlet_id, lower(name)) where archived_at is null;

-- "dining_tables" because TABLE is a reserved word. The id is immutable; labels can be renamed freely.
create table public.dining_tables (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null,
  outlet_id uuid not null,
  section_id uuid not null,
  label text not null check (length(label) between 1 and 12),
  seats int not null default 4 check (seats between 1 and 40),
  shape text not null default 'square' check (shape in ('square', 'round', 'rect')),
  -- Layout in abstract floor units (a 1200 x 800 canvas), independent of any camera coordinates.
  x int not null default 0 check (x between 0 and 1200),
  y int not null default 0 check (y between 0 and 800),
  w int not null default 96 check (w between 48 and 400),
  h int not null default 96 check (h between 48 and 400),
  rotation int not null default 0 check (rotation between 0 and 359),
  -- Opaque token printed in the table's QR code. Rotating it invalidates old printed codes.
  qr_token text not null unique default encode(gen_random_bytes(16), 'hex'),
  active boolean not null default true,
  created_at timestamptz not null default now(),
  archived_at timestamptz,
  foreign key (tenant_id, outlet_id) references public.outlets (tenant_id, id) on delete cascade,
  foreign key (tenant_id, section_id) references public.sections (tenant_id, id) on delete cascade,
  unique (tenant_id, id)
);
create unique index tables_live_label on public.dining_tables (outlet_id, lower(label)) where archived_at is null;

create table public.stations (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null,
  outlet_id uuid not null,
  name text not null check (length(name) between 1 and 40),
  sort int not null default 0,
  archived_at timestamptz,
  foreign key (tenant_id, outlet_id) references public.outlets (tenant_id, id) on delete cascade,
  unique (tenant_id, id)
);
create unique index stations_live_name on public.stations (outlet_id, lower(name)) where archived_at is null;

create table public.menu_categories (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null,
  outlet_id uuid not null,
  name text not null check (length(name) between 1 and 60),
  sort int not null default 0,
  archived_at timestamptz,
  foreign key (tenant_id, outlet_id) references public.outlets (tenant_id, id) on delete cascade,
  unique (tenant_id, id)
);
create unique index categories_live_name on public.menu_categories (outlet_id, lower(name)) where archived_at is null;

create table public.menu_items (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null,
  category_id uuid not null,
  name text not null check (length(name) between 1 and 80),
  description text not null default '' check (length(description) <= 300),
  -- Money is always integer paise. Never floats.
  price_paise int not null check (price_paise between 0 and 100000000),
  tax_bps int not null default 500 check (tax_bps between 0 and 2800),
  diet text not null default 'veg' check (diet in ('veg', 'egg', 'nonveg')),
  allergens text[] not null default '{}',
  station_id uuid,
  prep_minutes int not null default 15 check (prep_minutes between 1 and 180),
  available boolean not null default true,
  sort int not null default 0,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  archived_at timestamptz,
  foreign key (tenant_id, category_id) references public.menu_categories (tenant_id, id) on delete cascade,
  foreign key (tenant_id, station_id) references public.stations (tenant_id, id),
  unique (tenant_id, id)
);
create index menu_items_category on public.menu_items (category_id) where archived_at is null;

create table public.modifier_groups (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null,
  item_id uuid not null,
  name text not null check (length(name) between 1 and 60),
  min_select int not null default 0 check (min_select between 0 and 20),
  max_select int not null default 1 check (max_select between 1 and 20),
  sort int not null default 0,
  check (min_select <= max_select),
  foreign key (tenant_id, item_id) references public.menu_items (tenant_id, id) on delete cascade,
  unique (tenant_id, id)
);

create table public.modifier_options (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null,
  group_id uuid not null,
  name text not null check (length(name) between 1 and 60),
  price_delta_paise int not null default 0 check (price_delta_paise between 0 and 10000000),
  sort int not null default 0,
  foreign key (tenant_id, group_id) references public.modifier_groups (tenant_id, id) on delete cascade
);

-- Publishing freezes the draft menu into an immutable snapshot. Guests and orders only ever read a published version.
create table public.menu_versions (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null,
  outlet_id uuid not null,
  version int not null,
  snapshot jsonb not null,
  item_count int not null,
  published_by uuid,
  published_at timestamptz not null default now(),
  foreign key (tenant_id, outlet_id) references public.outlets (tenant_id, id) on delete cascade,
  unique (outlet_id, version)
);

create table public.shifts (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null,
  outlet_id uuid not null,
  name text not null check (length(name) between 1 and 40),
  start_time time not null,
  end_time time not null,  -- earlier than start_time means the shift ends the next day
  days smallint[] not null default '{0,1,2,3,4,5,6}' check (days <@ array[0,1,2,3,4,5,6]::smallint[] and cardinality(days) > 0),
  archived_at timestamptz,
  foreign key (tenant_id, outlet_id) references public.outlets (tenant_id, id) on delete cascade,
  unique (tenant_id, id)
);
create unique index shifts_live_name on public.shifts (outlet_id, lower(name)) where archived_at is null;

-- Who covers a section during a shift. One primary, one backup and one captain per (shift, section),
-- so there can never be two contradictory primaries.
create table public.section_assignments (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null,
  shift_id uuid not null,
  section_id uuid not null,
  duty text not null check (duty in ('primary', 'backup', 'captain')),
  user_id uuid not null,
  updated_at timestamptz not null default now(),
  foreign key (tenant_id, shift_id) references public.shifts (tenant_id, id) on delete cascade,
  foreign key (tenant_id, section_id) references public.sections (tenant_id, id) on delete cascade,
  foreign key (tenant_id, user_id) references public.tenant_memberships (tenant_id, user_id) on delete cascade,
  unique (shift_id, section_id, duty)
);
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
    # Guests scan a QR before any tenant is known: resolve the token to public table facts only.
    op.execute(r"""
create function app.table_for_qr(p_token text)
returns table (tenant_id uuid, outlet_id uuid, table_id uuid, label text, section_name text)
language sql stable security definer set search_path = public, pg_temp as $$
  select t.tenant_id, t.outlet_id, t.id, t.label, s.name
  from public.dining_tables t join public.sections s on s.id = t.section_id
  join public.tenants tn on tn.id = t.tenant_id
  where t.qr_token = p_token and t.active and t.archived_at is null and tn.status = 'active'
$$;
revoke all on function app.table_for_qr(text) from public;
grant execute on function app.table_for_qr(text) to dc_app;
""")


def downgrade() -> None:
    op.execute("drop function if exists app.table_for_qr(text)")
    for t in reversed(TABLES):
        op.execute(f"drop table if exists public.{t} cascade")
