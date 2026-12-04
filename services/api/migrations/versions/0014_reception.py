"""Reception: table bookings and the walk-in waiting list.

One table for both: a booking has a time; a waiting-list entry has none and a quoted wait. Seating either opens the table's
dining session, exactly as a waiter seating guests does.

Revision ID: 0014
Revises: 0013
"""

from alembic import op

revision = "0014"
down_revision = "0013"


def upgrade() -> None:
    op.execute(r"""
create table public.reservations (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null,
  outlet_id uuid not null,
  kind text not null check (kind in ('booking', 'waitlist')),
  name text not null check (length(name) between 1 and 80),
  phone text check (phone is null or phone ~ '^\+?[0-9]{6,15}$'),
  party_size int not null check (party_size between 1 and 60),
  starts_at timestamptz,
  duration_minutes int not null default 90 check (duration_minutes between 15 and 480),
  quote_minutes int check (quote_minutes is null or quote_minutes between 0 and 240),
  table_id uuid,
  notes text not null default '' check (length(notes) <= 300),
  status text not null check (status in ('booked', 'waiting', 'notified', 'seated', 'cancelled', 'no_show')),
  session_id uuid,
  created_by uuid,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  notified_at timestamptz,
  seated_at timestamptz,
  check ((kind = 'booking') = (starts_at is not null)),
  check (kind = 'booking' or status <> 'booked'),
  check (kind = 'waitlist' or status not in ('waiting', 'notified')),
  foreign key (tenant_id, outlet_id) references public.outlets (tenant_id, id) on delete cascade,
  foreign key (tenant_id, table_id) references public.dining_tables (tenant_id, id),
  foreign key (tenant_id, session_id) references public.dining_sessions (tenant_id, id),
  unique (tenant_id, id)
);
create index reservations_day on public.reservations (tenant_id, starts_at) where kind = 'booking';
create index reservations_waiting on public.reservations (tenant_id, created_at) where status in ('waiting', 'notified');
alter table public.reservations enable row level security;
alter table public.reservations force row level security;
create policy tenant_isolation on public.reservations for all to dc_app
  using (tenant_id = app.tenant_id()) with check (tenant_id = app.tenant_id());
grant select, insert, update on public.reservations to dc_app;
""")


def downgrade() -> None:
    op.execute("drop table if exists public.reservations cascade;")
