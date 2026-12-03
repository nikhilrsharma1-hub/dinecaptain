"""Growth phase 1: optional membership (customers who choose to join) and takeaway orders.

- customers: the restaurant's own customer list. Only people who joined and proved they control the phone number.
- customer_consents: append-only record of each promotional-WhatsApp yes or no (wording, version, source, time).
- customer_challenges: a short code that proves control of a number, sent by WhatsApp or read out to staff.
- member_tokens: a member's signed-in phone (hashed), independent of any table visit.
- A takeaway order is a visit with no table (dining_sessions.kind = 'takeaway'), so the existing order, kitchen,
  bill and payment code serves it unchanged. Its pickup progress lives on the visit.
- dining_sessions.customer_id links a visit to a member only when the member asked for it.

Revision ID: 0009
Revises: 0008
"""

from alembic import op

revision = "0009"
down_revision = "0008"

TABLES = ["customers", "customer_consents", "customer_challenges", "member_tokens"]

UP = r"""
create table public.customers (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null references public.tenants(id) on delete cascade,
  phone text not null check (phone ~ '^\+[1-9][0-9]{7,14}$'),       -- E.164
  name text not null check (length(name) between 1 and 80),
  email text check (email is null or length(email) <= 200),        -- kept for the restaurant's records only; never messaged
  birthday text check (birthday is null or birthday ~ '^(0[1-9]|1[0-2])-(0[1-9]|[12][0-9]|3[01])$'),     -- MM-DD
  anniversary text check (anniversary is null or anniversary ~ '^(0[1-9]|1[0-2])-(0[1-9]|[12][0-9]|3[01])$'),
  preferences jsonb not null default '{}'::jsonb,                  -- what the customer said, not what we inferred
  verified_at timestamptz not null default now(),
  first_visit_at timestamptz,
  last_visit_at timestamptz,
  visit_count int not null default 0,
  created_at timestamptz not null default now(),
  deleted_at timestamptz,                                          -- privacy request: details wiped, history kept anonymous
  unique (tenant_id, id)
);
create unique index customers_phone on public.customers (tenant_id, phone) where deleted_at is null;

create table public.customer_consents (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null,
  customer_id uuid not null,
  channel text not null default 'whatsapp' check (channel = 'whatsapp'),
  purpose text not null default 'marketing' check (purpose = 'marketing'),
  granted boolean not null,
  wording text not null check (length(wording) <= 500),
  version text not null check (length(version) <= 20),
  source text not null check (source in ('guest_app', 'takeaway', 'staff', 'opt_out_link', 'whatsapp_reply')),
  created_at timestamptz not null default now(),
  foreign key (tenant_id, customer_id) references public.customers (tenant_id, id) on delete cascade
);
create index customer_consents_latest on public.customer_consents (customer_id, created_at desc);

create table public.customer_challenges (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null references public.tenants(id) on delete cascade,
  phone text not null check (phone ~ '^\+[1-9][0-9]{7,14}$'),
  method text not null check (method in ('whatsapp', 'staff')),
  code_hash bytea not null,
  device_hash bytea not null,          -- the phone that asked; only it can finish joining
  pending jsonb not null default '{}'::jsonb,   -- name, birthday and consent typed while waiting, applied on success
  attempts int not null default 0,
  expires_at timestamptz not null,
  verified_at timestamptz,
  verified_by uuid,                    -- staff member, for the 'staff' method
  created_at timestamptz not null default now()
);
create index customer_challenges_device on public.customer_challenges (device_hash);

create table public.member_tokens (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null,
  customer_id uuid not null,
  token_hash bytea not null unique,
  created_at timestamptz not null default now(),
  expires_at timestamptz not null,
  foreign key (tenant_id, customer_id) references public.customers (tenant_id, id) on delete cascade
);

-- Takeaway: a visit without a table.
alter table public.dining_sessions alter column table_id drop not null;
alter table public.dining_sessions add column kind text not null default 'dine_in' check (kind in ('dine_in', 'takeaway'));
alter table public.dining_sessions add constraint dining_sessions_kind_table check ((kind = 'takeaway') = (table_id is null));
alter table public.dining_sessions add column customer_id uuid;
alter table public.dining_sessions add constraint dining_sessions_customer
  foreign key (tenant_id, customer_id) references public.customers (tenant_id, id);
alter table public.dining_sessions add column pickup_code text check (pickup_code is null or pickup_code ~ '^[0-9]{4}$');
alter table public.dining_sessions add column pickup_at timestamptz;          -- when the customer asked to collect
alter table public.dining_sessions add column pickup_state text
  check (pickup_state is null or pickup_state in ('placed', 'accepted', 'ready', 'collected', 'cancelled'));
alter table public.dining_sessions add column contact_name text check (contact_name is null or length(contact_name) between 1 and 80);
alter table public.dining_sessions add column contact_phone text check (contact_phone is null or contact_phone ~ '^\+[1-9][0-9]{7,14}$');
alter table public.dining_sessions add column status_token_hash bytea unique;  -- the customer's link to follow the order
alter table public.dining_sessions add column accepted_at timestamptz;
alter table public.dining_sessions add column ready_at timestamptz;
alter table public.dining_sessions add column collected_at timestamptz;
alter table public.dining_sessions add column cancel_reason text check (cancel_reason is null or length(cancel_reason) <= 200);
alter table public.dining_sessions add constraint dining_sessions_takeaway_fields
  check (kind = 'dine_in' or (pickup_code is not null and pickup_state is not null and contact_name is not null));
create index dining_sessions_pickup_queue on public.dining_sessions (outlet_id, pickup_state) where kind = 'takeaway';

alter table public.orders alter column table_id drop not null;
alter table public.bills alter column table_id drop not null;

alter table public.tenants add column takeaway_enabled boolean not null default false;
alter table public.tenants add column takeaway_lead_minutes int not null default 20 check (takeaway_lead_minutes between 5 and 180);
alter table public.tenants add column members_enabled boolean not null default false;
alter table public.tenants add column join_offer text not null default '' check (length(join_offer) <= 120);  -- "a free starter on your next visit"

-- A member's phone, by token (no tenant context yet when the request arrives).
create function app.member_by_token(p_hash bytea) returns table (tenant_id uuid, customer_id uuid)
language sql stable security definer set search_path = public, pg_temp as $$
  select m.tenant_id, m.customer_id from public.member_tokens m join public.customers c on c.id = m.customer_id
  where m.token_hash = p_hash and m.expires_at > now() and c.deleted_at is null
$$;
-- A takeaway customer's status link.
create function app.takeaway_by_token(p_hash bytea) returns table (tenant_id uuid, outlet_id uuid, session_id uuid)
language sql stable security definer set search_path = public, pg_temp as $$
  select s.tenant_id, s.outlet_id, s.id from public.dining_sessions s where s.status_token_hash = p_hash and s.kind = 'takeaway'
$$;
revoke all on function app.member_by_token(bytea), app.takeaway_by_token(bytea) from public;
grant execute on function app.member_by_token(bytea), app.takeaway_by_token(bytea) to dc_app;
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


def downgrade() -> None:
    op.execute(r"""
drop function if exists app.takeaway_by_token(bytea);
drop function if exists app.member_by_token(bytea);
alter table public.tenants drop column if exists join_offer;
alter table public.tenants drop column if exists members_enabled;
alter table public.tenants drop column if exists takeaway_lead_minutes;
alter table public.tenants drop column if exists takeaway_enabled;
delete from public.dining_sessions where kind = 'takeaway';
alter table public.bills alter column table_id set not null;
alter table public.orders alter column table_id set not null;
drop index if exists public.dining_sessions_pickup_queue;
alter table public.dining_sessions drop constraint if exists dining_sessions_takeaway_fields;
alter table public.dining_sessions drop constraint if exists dining_sessions_customer;
alter table public.dining_sessions drop constraint if exists dining_sessions_kind_table;
alter table public.dining_sessions
  drop column if exists cancel_reason, drop column if exists collected_at, drop column if exists ready_at,
  drop column if exists accepted_at, drop column if exists status_token_hash, drop column if exists contact_phone,
  drop column if exists contact_name, drop column if exists pickup_state, drop column if exists pickup_at,
  drop column if exists pickup_code, drop column if exists customer_id, drop column if exists kind;
alter table public.dining_sessions alter column table_id set not null;
""")
    for t in reversed(TABLES):
        op.execute(f"drop table if exists public.{t} cascade")
