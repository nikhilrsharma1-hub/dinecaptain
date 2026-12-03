"""Foundation: identity, tenants, outlets, memberships, sessions, domains, onboarding, invites, audit.

Revision ID: 0001
Revises:
"""

from alembic import op

revision = "0001"
down_revision = None

TENANT_TABLES = [
    "tenants",
    "tenant_domains",
    "outlets",
    "tenant_memberships",
    "outlet_memberships",
    "branding",
    "onboarding_steps",
    "invites",
    "audit_log",
]

UP = r"""
create extension if not exists pgcrypto;

-- The application role must exist (created by infra/postgres/init.sql). It owns nothing and cannot bypass RLS.
do $$ begin
  if not exists (select 1 from pg_roles where rolname = 'dc_app') then
    raise exception 'role dc_app is missing: run infra/postgres/init.sql first';
  end if;
end $$;

create schema if not exists auth;
create schema if not exists app;

-- Current tenant/user for this transaction, set by the API with set_config(..., true).
create function app.tenant_id() returns uuid language sql stable as
  $$ select nullif(current_setting('app.tenant_id', true), '')::uuid $$;
create function app.user_id() returns uuid language sql stable as
  $$ select nullif(current_setting('app.user_id', true), '')::uuid $$;

-- ---------- identity (auth schema: only the API reads it; passwords never leave it) ----------
create table auth.users (
  id uuid primary key default gen_random_uuid(),
  email text not null,
  password_hash text not null,
  email_verified_at timestamptz,
  disabled_at timestamptz,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  constraint email_shape check (email = lower(email) and position('@' in email) > 1)
);
create unique index users_email_key on auth.users (email);

create table auth.sessions (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users(id) on delete cascade,
  token_hash bytea not null unique,
  csrf_hash bytea not null,
  active_tenant_id uuid,
  user_agent text,
  ip inet,
  created_at timestamptz not null default now(),
  last_seen_at timestamptz not null default now(),
  expires_at timestamptz not null,
  revoked_at timestamptz
);
create index sessions_user_idx on auth.sessions (user_id) where revoked_at is null;

create table auth.password_resets (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users(id) on delete cascade,
  token_hash bytea not null unique,
  expires_at timestamptz not null,
  used_at timestamptz,
  created_at timestamptz not null default now()
);

create table public.profiles (
  user_id uuid primary key references auth.users(id) on delete cascade,
  full_name text not null default '' check (length(full_name) <= 120),
  language text not null default 'en' check (language in ('en', 'hi')),
  updated_at timestamptz not null default now()
);

-- ---------- tenancy ----------
create table public.tenants (
  id uuid primary key default gen_random_uuid(),
  name text not null check (length(name) between 2 and 80),
  slug text not null unique check (slug ~ '^[a-z0-9](?:[a-z0-9-]{1,38}[a-z0-9])$'),
  restaurant_type text,
  status text not null default 'active' check (status in ('active', 'suspended', 'closed')),
  created_by uuid references auth.users(id),
  created_at timestamptz not null default now(),
  archived_at timestamptz
);

create table public.tenant_domains (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null references public.tenants(id) on delete cascade,
  hostname text not null check (hostname = lower(hostname)),
  kind text not null check (kind in ('default', 'custom')),
  status text not null default 'pending' check (status in ('pending', 'verified', 'active', 'revoked')),
  verification_token text,
  verified_at timestamptz,
  created_at timestamptz not null default now()
);
-- One live mapping per hostname across all tenants.
create unique index tenant_domains_live_host on public.tenant_domains (hostname) where status <> 'revoked';

create table public.outlets (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null references public.tenants(id) on delete cascade,
  name text not null check (length(name) between 1 and 80),
  timezone text not null default 'Asia/Kolkata',
  address text,
  opening_hours jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now(),
  archived_at timestamptz,
  unique (tenant_id, id),
  unique (tenant_id, name)
);

create table public.tenant_memberships (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null references public.tenants(id) on delete cascade,
  user_id uuid not null references auth.users(id) on delete cascade,
  role text not null check (role in ('owner', 'manager', 'captain', 'waiter', 'chef', 'cashier', 'cleaner')),
  status text not null default 'active' check (status in ('active', 'disabled')),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  unique (tenant_id, user_id)
);

create table public.outlet_memberships (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null,
  outlet_id uuid not null,
  user_id uuid not null references auth.users(id) on delete cascade,
  status text not null default 'active' check (status in ('active', 'disabled')),
  created_at timestamptz not null default now(),
  -- tenant-scoped FK: an outlet membership can never point at another tenant's outlet
  foreign key (tenant_id, outlet_id) references public.outlets (tenant_id, id) on delete cascade,
  unique (outlet_id, user_id)
);

create table public.branding (
  tenant_id uuid primary key references public.tenants(id) on delete cascade,
  primary_color text not null default '#282c80' check (primary_color ~ '^#[0-9a-f]{6}$'),
  logo_path text,
  display_font text not null default 'Plus Jakarta Sans',
  receipt_header text,
  show_endorsement boolean not null default true,
  updated_at timestamptz not null default now()
);

create table public.onboarding_steps (
  tenant_id uuid not null references public.tenants(id) on delete cascade,
  step text not null check (step in ('profile','brand','floors','cameras','mapping','staff','menu','kitchen','billing','applications','eoperator','golive')),
  status text not null default 'not_started' check (status in ('not_started', 'in_progress', 'done', 'skipped')),
  data jsonb not null default '{}'::jsonb,
  updated_at timestamptz not null default now(),
  primary key (tenant_id, step)
);

create table public.invites (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null references public.tenants(id) on delete cascade,
  email text not null check (email = lower(email)),
  role text not null check (role in ('manager', 'captain', 'waiter', 'chef', 'cashier', 'cleaner')),
  token_hash bytea not null unique,
  invited_by uuid references auth.users(id),
  expires_at timestamptz not null,
  accepted_at timestamptz,
  revoked_at timestamptz,
  created_at timestamptz not null default now()
);
create unique index invites_one_open_per_email on public.invites (tenant_id, email) where accepted_at is null and revoked_at is null;

create table public.audit_log (
  id bigint generated always as identity primary key,
  tenant_id uuid references public.tenants(id) on delete cascade,
  actor_user_id uuid,
  action text not null,
  target text,
  meta jsonb not null default '{}'::jsonb,
  at timestamptz not null default now()
);
create index audit_tenant_at on public.audit_log (tenant_id, at desc);

-- Platform-level mail queue (no tenant data beyond the address and message).
create table app.email_outbox (
  id bigint generated always as identity primary key,
  to_email text not null,
  subject text not null,
  body_text text not null,
  kind text not null,
  created_at timestamptz not null default now(),
  sent_at timestamptz,
  attempts int not null default 0,
  last_error text
);

-- ---------- functions that must work before a tenant is known ----------
-- Look up the tenant for a hostname (public login page branding). Returns only public fields.
create function app.tenant_for_host(p_host text)
returns table (tenant_id uuid, name text, slug text, primary_color text, status text)
language sql stable security definer set search_path = public, pg_temp as $$
  select t.id, t.name, t.slug, coalesce(b.primary_color, '#282c80'), t.status
  from public.tenant_domains d join public.tenants t on t.id = d.tenant_id
  left join public.branding b on b.tenant_id = t.id
  where d.hostname = lower(p_host) and d.status in ('active', 'verified') and t.status = 'active'
$$;

-- Workspaces a signed-in user belongs to (for routing after login). Caller must pass its own user id;
-- the API only ever passes the id of the authenticated session.
create function app.memberships_for_user(p_user uuid)
returns table (tenant_id uuid, tenant_name text, slug text, role text)
language sql stable security definer set search_path = public, pg_temp as $$
  select t.id, t.name, t.slug, m.role
  from public.tenant_memberships m join public.tenants t on t.id = m.tenant_id
  where m.user_id = p_user and m.status = 'active' and t.status = 'active'
  order by m.created_at
$$;

create function app.slug_taken(p_slug text) returns boolean
language sql stable security definer set search_path = public, pg_temp as $$
  select exists (select 1 from public.tenants where slug = p_slug)
$$;

-- Find an open invite by token hash (the invitee has no tenant context yet).
create function app.invite_by_token(p_hash bytea)
returns table (id uuid, tenant_id uuid, tenant_name text, email text, role text, expires_at timestamptz)
language sql stable security definer set search_path = public, pg_temp as $$
  select i.id, i.tenant_id, t.name, i.email, i.role, i.expires_at
  from public.invites i join public.tenants t on t.id = i.tenant_id
  where i.token_hash = p_hash and i.accepted_at is null and i.revoked_at is null and i.expires_at > now()
$$;

revoke all on function app.tenant_for_host(text), app.memberships_for_user(uuid), app.slug_taken(text), app.invite_by_token(bytea) from public;
"""

GRANTS = r"""
grant usage on schema auth, app to dc_app;
grant select, insert, update, delete on all tables in schema public to dc_app;
grant select, insert, update on auth.users, auth.sessions, auth.password_resets to dc_app;
grant select, insert, update on app.email_outbox to dc_app;
grant usage on all sequences in schema public, app to dc_app;
grant execute on function app.tenant_id(), app.user_id(), app.tenant_for_host(text), app.memberships_for_user(uuid), app.slug_taken(text), app.invite_by_token(bytea) to dc_app;
"""


def rls_sql() -> str:
    out = []
    for t in TENANT_TABLES:
        col = "id" if t == "tenants" else "tenant_id"
        out.append(f"""
alter table public.{t} enable row level security;
alter table public.{t} force row level security;
create policy tenant_isolation on public.{t} for all to dc_app
  using ({col} = app.tenant_id()) with check ({col} = app.tenant_id());""")
    # Profiles: a user sees their own profile, plus profiles of people in the current tenant.
    out.append("""
alter table public.profiles enable row level security;
alter table public.profiles force row level security;
create policy own_profile on public.profiles for all to dc_app
  using (user_id = app.user_id()) with check (user_id = app.user_id());
create policy tenant_colleagues on public.profiles for select to dc_app
  using (exists (select 1 from public.tenant_memberships m where m.user_id = profiles.user_id and m.tenant_id = app.tenant_id()));
""")
    return "\n".join(out)


def upgrade() -> None:
    op.execute(UP)
    op.execute(rls_sql())
    op.execute(GRANTS)


def downgrade() -> None:
    op.execute("""
drop schema app cascade;
drop table if exists public.audit_log, public.invites, public.onboarding_steps, public.branding, public.outlet_memberships,
  public.tenant_memberships, public.outlets, public.tenant_domains, public.tenants, public.profiles cascade;
drop schema auth cascade;
""")
