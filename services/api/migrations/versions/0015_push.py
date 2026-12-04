"""Web Push for staff phones: each device's subscription, and a short-lived outbox the scheduler sends from.

Revision ID: 0015
Revises: 0014
"""

from alembic import op

revision = "0015"
down_revision = "0014"


def upgrade() -> None:
    op.execute(r"""
create table public.push_subscriptions (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null references public.tenants(id) on delete cascade,
  user_id uuid not null references auth.users(id) on delete cascade,
  endpoint text not null check (length(endpoint) between 20 and 1000 and endpoint like 'https://%'),
  p256dh text not null check (length(p256dh) between 80 and 100),
  auth text not null check (length(auth) between 16 and 30),
  user_agent text not null default '' check (length(user_agent) <= 200),
  failures int not null default 0,
  created_at timestamptz not null default now(),
  last_ok_at timestamptz,
  unique (tenant_id, endpoint)
);
create index push_subscriptions_user on public.push_subscriptions (tenant_id, user_id);

create table public.push_outbox (
  id bigint generated always as identity primary key,
  tenant_id uuid not null references public.tenants(id) on delete cascade,
  users uuid[] not null default '{}',
  title text not null,
  body text not null,
  url text not null,
  tag text not null,
  created_at timestamptz not null default now()
);
create index push_outbox_tenant on public.push_outbox (tenant_id, id);

alter table public.push_subscriptions enable row level security;
alter table public.push_subscriptions force row level security;
create policy tenant_isolation on public.push_subscriptions for all to dc_app
  using (tenant_id = app.tenant_id()) with check (tenant_id = app.tenant_id());
grant select, insert, update, delete on public.push_subscriptions to dc_app;
alter table public.push_outbox enable row level security;
alter table public.push_outbox force row level security;
create policy tenant_isolation on public.push_outbox for all to dc_app
  using (tenant_id = app.tenant_id()) with check (tenant_id = app.tenant_id());
grant select, insert, update, delete on public.push_outbox to dc_app;  -- update: rows are claimed with FOR UPDATE SKIP LOCKED

create function app.tenants_with_push() returns table (tenant_id uuid)
language sql stable security definer set search_path = public, pg_temp as $$
  select distinct o.tenant_id from public.push_outbox o
$$;
revoke all on function app.tenants_with_push() from public;
grant execute on function app.tenants_with_push() to dc_app;
""")


def downgrade() -> None:
    op.execute("""
drop function if exists app.tenants_with_push();
drop table if exists public.push_outbox;
drop table if exists public.push_subscriptions;
""")
