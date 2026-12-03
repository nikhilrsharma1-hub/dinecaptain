"""Live operations: dining sessions, guest tokens, orders, kitchen items, tasks with escalation.

Revision ID: 0003
Revises: 0002
"""

from alembic import op

revision = "0003"
down_revision = "0002"

TABLES = ["dining_sessions", "guest_tokens", "orders", "order_items", "tasks", "task_events"]

UP = r"""
-- A party sitting at a table, from first scan/seat until the table is cleared.
create table public.dining_sessions (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null,
  outlet_id uuid not null,
  table_id uuid not null,
  status text not null default 'open' check (status in ('open', 'closed')),
  opened_at timestamptz not null default now(),
  closed_at timestamptz,
  closed_by uuid,
  foreign key (tenant_id, table_id) references public.dining_tables (tenant_id, id),
  foreign key (tenant_id, outlet_id) references public.outlets (tenant_id, id) on delete cascade,
  unique (tenant_id, id)
);
-- At most one open session per table.
create unique index one_open_session_per_table on public.dining_sessions (table_id) where status = 'open';

-- What a guest's phone holds after scanning the QR. Stored hashed; dies with the session.
create table public.guest_tokens (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null,
  session_id uuid not null,
  token_hash bytea not null unique,
  created_at timestamptz not null default now(),
  expires_at timestamptz not null,
  foreign key (tenant_id, session_id) references public.dining_sessions (tenant_id, id) on delete cascade
);

create table public.orders (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null,
  outlet_id uuid not null,
  session_id uuid not null,
  table_id uuid not null,
  number int not null,                       -- short human number, per outlet
  source text not null check (source in ('guest', 'staff')),
  created_by uuid,                           -- staff user, when source = 'staff'
  -- The client sends a fresh key per order; a retry with the same key returns the first order.
  idempotency_key text not null check (length(idempotency_key) between 8 and 80),
  menu_version int not null,
  note text not null default '' check (length(note) <= 300),
  allergy_note text not null default '' check (length(allergy_note) <= 300),
  subtotal_paise int not null check (subtotal_paise >= 0),
  tax_paise int not null check (tax_paise >= 0),
  total_paise int not null check (total_paise = subtotal_paise + tax_paise),
  created_at timestamptz not null default now(),
  foreign key (tenant_id, session_id) references public.dining_sessions (tenant_id, id),
  foreign key (tenant_id, table_id) references public.dining_tables (tenant_id, id),
  unique (tenant_id, id),
  unique (tenant_id, idempotency_key),
  unique (outlet_id, number)
);
create index orders_session on public.orders (session_id);

-- One row per ordered line. Name, price and tax are snapshots: later menu edits never change a placed order.
create table public.order_items (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null,
  order_id uuid not null,
  menu_item_id uuid not null,
  name text not null,
  diet text not null,
  qty int not null check (qty between 1 and 50),
  unit_price_paise int not null check (unit_price_paise >= 0),   -- base price + chosen options
  tax_bps int not null,
  modifiers jsonb not null default '[]'::jsonb,                   -- [{group, name, price_delta_paise}]
  note text not null default '' check (length(note) <= 200),
  station_id uuid,
  station_name text,
  prep_minutes int not null,
  status text not null default 'queued' check (status in ('queued', 'preparing', 'ready', 'served', 'cancelled')),
  queued_at timestamptz not null default now(),
  started_at timestamptz,
  ready_at timestamptz,
  served_at timestamptz,
  cancelled_at timestamptz,
  cancel_reason text,
  foreign key (tenant_id, order_id) references public.orders (tenant_id, id) on delete cascade,
  unique (tenant_id, id)
);
create index order_items_kitchen on public.order_items (tenant_id, station_id, status) where status in ('queued', 'preparing', 'ready');
create index order_items_order on public.order_items (order_id);

-- One unit of work for the floor team: a guest call, food to carry, a table to reset.
create table public.tasks (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null,
  outlet_id uuid not null,
  table_id uuid not null,
  session_id uuid,
  order_id uuid,
  kind text not null check (kind in ('call_waiter', 'water', 'bill', 'serve', 'clean', 'other')),
  source text not null check (source in ('guest', 'kitchen', 'staff', 'system')),
  note text not null default '' check (length(note) <= 300),
  status text not null default 'open' check (status in ('open', 'acked', 'done', 'cancelled')),
  -- 0 sent to the primary waiter, 1 reminded (30 s), 2 backup added (60 s), 3 captain added (120 s)
  escalation_level int not null default 0 check (escalation_level between 0 and 3),
  primary_user uuid,
  backup_user uuid,
  captain_user uuid,
  -- Everyone who should currently see this task. Empty means "all floor staff" (nobody was assigned).
  notify_users uuid[] not null default '{}',
  created_at timestamptz not null default now(),
  acked_at timestamptz,
  acked_by uuid,
  done_at timestamptz,
  done_by uuid,
  foreign key (tenant_id, table_id) references public.dining_tables (tenant_id, id),
  foreign key (tenant_id, outlet_id) references public.outlets (tenant_id, id) on delete cascade,
  unique (tenant_id, id)
);
create index tasks_live on public.tasks (tenant_id, status, created_at) where status in ('open', 'acked');
-- A guest tapping "call waiter" twice must not create two tasks.
create unique index one_live_request_per_kind on public.tasks (session_id, kind) where status in ('open', 'acked') and source = 'guest';

create table public.task_events (
  id bigint generated always as identity primary key,
  tenant_id uuid not null,
  task_id uuid not null,
  event text not null,          -- created, reminded, escalated_backup, escalated_captain, acked, done, cancelled
  actor uuid,
  at timestamptz not null default now(),
  foreign key (tenant_id, task_id) references public.tasks (tenant_id, id) on delete cascade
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
    op.execute(r"""
-- A guest's request arrives with only its token: find which restaurant and session it belongs to.
create function app.guest_session(p_hash bytea)
returns table (tenant_id uuid, outlet_id uuid, session_id uuid, table_id uuid)
language sql stable security definer set search_path = public, pg_temp as $$
  select s.tenant_id, s.outlet_id, s.id, s.table_id
  from public.guest_tokens g join public.dining_sessions s on s.id = g.session_id
  where g.token_hash = p_hash and g.expires_at > now() and s.status = 'open'
$$;
revoke all on function app.guest_session(bytea) from public;
grant execute on function app.guest_session(bytea) to dc_app;

-- The escalation scheduler runs without a tenant: it may only see which tenants have overdue tasks,
-- then does the real work inside each tenant's own context.
create function app.tenants_with_due_tasks()
returns table (tenant_id uuid)
language sql stable security definer set search_path = public, pg_temp as $$
  select distinct t.tenant_id from public.tasks t
  where t.status = 'open' and t.escalation_level < 3
    and t.created_at < now() - make_interval(secs => case t.escalation_level when 0 then 30 when 1 then 60 else 120 end)
$$;
revoke all on function app.tenants_with_due_tasks() from public;
grant execute on function app.tenants_with_due_tasks() to dc_app;
""")


def downgrade() -> None:
    op.execute("drop function if exists app.tenants_with_due_tasks(); drop function if exists app.guest_session(bytea)")
    for t in reversed(TABLES):
        op.execute(f"drop table if exists public.{t} cascade")
