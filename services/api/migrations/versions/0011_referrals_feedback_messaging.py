"""Growth phase 3: referrals, feedback and review links, and WhatsApp-only customer messaging.

- referral_codes / referral_events: a member's personal code; a friend who joins through it is attributed once,
  and rewards go out only after the friend's first qualifying paid order (reversed if that bill is refunded).
- feedback: private food and service ratings for a finished visit; complaints become a follow-up for a manager.
  The Google review link is offered to everyone the same way, whatever their rating, and never rewarded.
- communication_channels: the restaurant's own WhatsApp Business connection (credentials encrypted, backend only).
- message_templates, automation_rules, campaigns: what the owner controls.
- message_deliveries: every message, with a dedupe key so a trigger sends at most once, and its real status
  (queued, sent, delivered, read, failed, opted_out, skipped). Nothing is marked sent unless the provider accepted it.

Revision ID: 0011
Revises: 0010
"""

from alembic import op

revision = "0011"
down_revision = "0010"

TABLES = [
    "referral_codes", "referral_events", "feedback", "communication_channels", "message_templates", "automation_rules",
    "campaigns", "message_deliveries",
]  # fmt: skip

UP = r"""
create table public.referral_codes (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null,
  customer_id uuid not null,
  code text not null check (code ~ '^[A-Z0-9]{6,10}$'),
  created_at timestamptz not null default now(),
  foreign key (tenant_id, customer_id) references public.customers (tenant_id, id) on delete cascade,
  unique (tenant_id, code),
  unique (customer_id)
);

create table public.referral_events (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null,
  referrer_id uuid not null,
  friend_id uuid not null,
  status text not null default 'joined' check (status in ('joined', 'qualified', 'reversed')),
  bill_id uuid references public.bills(id),
  created_at timestamptz not null default now(),
  qualified_at timestamptz,
  foreign key (tenant_id, referrer_id) references public.customers (tenant_id, id) on delete cascade,
  foreign key (tenant_id, friend_id) references public.customers (tenant_id, id) on delete cascade,
  check (referrer_id <> friend_id),
  unique (friend_id)                       -- a friend counts for one referrer, once
);

alter table public.tenants add column referral_enabled boolean not null default false;
alter table public.tenants add column referral_referrer_offer uuid;   -- offer issued to the member who referred
alter table public.tenants add column referral_friend_offer uuid;     -- offer issued to the friend
alter table public.tenants add column referral_min_order_paise int not null default 0 check (referral_min_order_paise >= 0);
alter table public.tenants add column google_review_url text check (google_review_url is null or google_review_url ~ '^https://');
alter table public.customer_challenges add column referral_code text;

create table public.feedback (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null,
  session_id uuid not null unique,
  customer_id uuid,
  food int not null check (food between 1 and 5),
  service int not null check (service between 1 and 5),
  comment text not null default '' check (length(comment) <= 1000),
  complaint boolean not null default false,
  task_id uuid,
  resolved_at timestamptz,
  resolved_by uuid,
  resolution text check (resolution is null or length(resolution) <= 500),
  created_at timestamptz not null default now(),
  foreign key (tenant_id, session_id) references public.dining_sessions (tenant_id, id) on delete cascade
);
create index feedback_recent on public.feedback (tenant_id, created_at desc);

create table public.communication_channels (
  tenant_id uuid primary key references public.tenants(id) on delete cascade,
  provider text not null default 'none' check (provider in ('none', 'test', 'meta')),
  status text not null default 'disconnected' check (status in ('disconnected', 'connected', 'error')),
  display_number text,
  phone_number_id text,
  access_token_enc text,                  -- Fernet-sealed; never sent to a browser
  app_secret_enc text,                    -- for webhook signatures
  verify_token text,                      -- for the provider's webhook check
  last_error text,
  connected_at timestamptz,
  updated_at timestamptz not null default now()
);

create table public.message_templates (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null references public.tenants(id) on delete cascade,
  key text not null check (key ~ '^[a-z0-9_]{2,40}$'),        -- welcome, pickup_ready, feedback, birthday, reward_expiring, inactive, milestone, or a campaign's own
  provider_name text not null check (length(provider_name) between 1 and 512),   -- the approved template name at the provider
  language text not null default 'en' check (length(language) between 2 and 10),
  body text not null check (length(body) between 1 and 1024),  -- preview with {{name}}, {{restaurant}}, {{link}} ...
  purpose text not null check (purpose in ('transactional', 'marketing')),
  approved boolean not null default false,
  updated_at timestamptz not null default now(),
  unique (tenant_id, key),
  unique (tenant_id, id)
);

create table public.automation_rules (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null references public.tenants(id) on delete cascade,
  trigger text not null check (trigger in ('welcome', 'pickup_ready', 'feedback', 'birthday', 'reward_expiring', 'inactive', 'milestone')),
  enabled boolean not null default false,
  template_id uuid,
  offset_days int not null default 0 check (offset_days between 0 and 60),
  offer_id uuid,
  updated_at timestamptz not null default now(),
  foreign key (tenant_id, template_id) references public.message_templates (tenant_id, id),
  unique (tenant_id, trigger)
);

create table public.campaigns (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null references public.tenants(id) on delete cascade,
  name text not null check (length(name) between 2 and 80),
  template_id uuid not null,
  segment text not null,
  offer_id uuid,
  scheduled_at timestamptz,
  status text not null default 'draft' check (status in ('draft', 'scheduled', 'sending', 'sent', 'cancelled')),
  audience_count int,
  created_by uuid,
  created_at timestamptz not null default now(),
  sent_at timestamptz,
  foreign key (tenant_id, template_id) references public.message_templates (tenant_id, id),
  unique (tenant_id, id)
);

create table public.message_deliveries (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null references public.tenants(id) on delete cascade,
  customer_id uuid,
  phone text not null,
  purpose text not null check (purpose in ('transactional', 'marketing')),
  trigger text not null,
  campaign_id uuid,
  template_key text not null,
  vars jsonb not null default '{}'::jsonb,
  dedupe_key text not null,
  status text not null default 'queued' check (status in ('queued', 'sent', 'delivered', 'read', 'failed', 'opted_out', 'skipped')),
  provider_message_id text unique,
  error text,
  attempts int not null default 0,
  next_attempt_at timestamptz not null default now(),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  unique (tenant_id, dedupe_key)
);
create index message_deliveries_due on public.message_deliveries (next_attempt_at) where status = 'queued';
create index message_deliveries_recent on public.message_deliveries (tenant_id, created_at desc);

-- Background work runs without a tenant: it may only learn which tenants have something due.
create function app.tenants_with_due_messages() returns table (tenant_id uuid)
language sql stable security definer set search_path = public, pg_temp as $$
  select distinct tenant_id from public.message_deliveries where status = 'queued' and next_attempt_at <= now()
  union select distinct tenant_id from public.campaigns where status = 'scheduled' and scheduled_at <= now()
  union select tenant_id from public.automation_rules where enabled and trigger in ('birthday', 'reward_expiring', 'inactive')
$$;
-- The provider's webhook arrives without a tenant: find the channel by its phone number id or verify token.
create function app.channel_by_number(p_number_id text) returns table (tenant_id uuid, app_secret_enc text)
language sql stable security definer set search_path = public, pg_temp as $$
  select tenant_id, app_secret_enc from public.communication_channels where provider = 'meta' and phone_number_id = p_number_id
$$;
create function app.channel_verify_token_exists(p_token text) returns boolean
language sql stable security definer set search_path = public, pg_temp as $$
  select exists (select 1 from public.communication_channels where provider = 'meta' and verify_token = p_token)
$$;
create function app.delivery_by_provider_id(p_id text) returns table (tenant_id uuid, delivery_id uuid)
language sql stable security definer set search_path = public, pg_temp as $$
  select tenant_id, id from public.message_deliveries where provider_message_id = p_id
$$;
revoke all on function app.tenants_with_due_messages(), app.channel_by_number(text), app.channel_verify_token_exists(text), app.delivery_by_provider_id(text) from public;
grant execute on function app.tenants_with_due_messages(), app.channel_by_number(text), app.channel_verify_token_exists(text), app.delivery_by_provider_id(text) to dc_app;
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
drop function if exists app.delivery_by_provider_id(text);
drop function if exists app.channel_verify_token_exists(text);
drop function if exists app.channel_by_number(text);
drop function if exists app.tenants_with_due_messages();
alter table public.customer_challenges drop column if exists referral_code;
alter table public.tenants drop column if exists google_review_url, drop column if exists referral_min_order_paise,
  drop column if exists referral_friend_offer, drop column if exists referral_referrer_offer, drop column if exists referral_enabled;
""")
    for t in reversed(TABLES):
        op.execute(f"drop table if exists public.{t} cascade")
