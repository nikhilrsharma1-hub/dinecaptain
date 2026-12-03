"""Growth phase 2: no-code offers and a loyalty points programme, both settled through the bill.

- offers + offer_versions: what the owner publishes. Every publish or edit of a live offer stores a frozen version;
  rewards already issued keep the version they were issued under.
- customer_rewards: one entitlement held by one member (from an offer, or bought with points). Lifecycle:
  available -> reserved (on a bill) -> redeemed (bill paid); released back to available if the bill is voided or the
  reward is taken off; reversed back to reserved if a refund reopens the bill. Expiry is a date, not a job.
- loyalty_programs (one per restaurant), reward_definitions (the points catalogue).
- loyalty_transactions: append-only points ledger. The balance is the sum; nothing is ever overwritten. A bill earns
  once and a reward is redeemed once, whatever the retries (unique indexes).
- bills.reward_id: the reward applied to a bill. A reward is a bill discount, so GST follows the discounted value,
  and it doesn't combine with a manual discount.

Revision ID: 0010
Revises: 0009
"""

from alembic import op

revision = "0010"
down_revision = "0009"

TABLES = ["offers", "offer_versions", "customer_rewards", "loyalty_programs", "reward_definitions", "loyalty_transactions"]

UP = r"""
create table public.offers (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null references public.tenants(id) on delete cascade,
  title text not null check (length(title) between 2 and 80),
  description text not null default '' check (length(description) <= 300),
  reward_type text not null check (reward_type in ('free_item', 'fixed_amount', 'percent', 'buy_x_get_y', 'bonus_points')),
  item_id uuid,                       -- menu item for free_item and buy_x_get_y (a snapshot of the name is kept)
  item_name text,
  qty int not null default 1 check (qty between 1 and 10),
  amount_paise int check (amount_paise is null or amount_paise > 0),
  percent_bps int check (percent_bps is null or percent_bps between 100 and 10000),
  max_discount_paise int check (max_discount_paise is null or max_discount_paise > 0),
  buy_qty int check (buy_qty is null or buy_qty between 1 and 10),
  bonus_points int check (bonus_points is null or bonus_points between 1 and 100000),
  audience text not null default 'all' check (audience in ('all', 'new', 'returning', 'inactive', 'birthday')),
  modes text not null default 'both' check (modes in ('both', 'dine_in', 'takeaway')),
  min_order_paise int not null default 0 check (min_order_paise >= 0),
  starts_at timestamptz,
  ends_at timestamptz,
  claim_mode text not null default 'instant' check (claim_mode in ('instant', 'next_visit')),
  valid_days int not null default 30 check (valid_days between 1 and 365),
  per_customer_limit int not null default 1 check (per_customer_limit between 1 and 100),
  total_limit int check (total_limit is null or total_limit between 1 and 1000000),
  status text not null default 'draft' check (status in ('draft', 'active', 'paused', 'expired', 'archived')),
  version int not null default 0,
  created_by uuid,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  check (ends_at is null or starts_at is null or ends_at > starts_at),
  unique (tenant_id, id)
);

create table public.offer_versions (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null,
  offer_id uuid not null,
  version int not null,
  snapshot jsonb not null,
  created_by uuid,
  created_at timestamptz not null default now(),
  foreign key (tenant_id, offer_id) references public.offers (tenant_id, id) on delete cascade,
  unique (offer_id, version)
);

create table public.loyalty_programs (
  tenant_id uuid primary key references public.tenants(id) on delete cascade,
  enabled boolean not null default false,
  earn_mode text not null default 'spend' check (earn_mode in ('spend', 'visit')),
  paise_per_point int not null default 1000 check (paise_per_point between 100 and 1000000),   -- 1000 = 1 point per Rs 10
  points_per_visit int not null default 10 check (points_per_visit between 1 and 10000),
  min_spend_paise int not null default 0 check (min_spend_paise >= 0),
  modes text not null default 'both' check (modes in ('both', 'dine_in', 'takeaway')),
  expiry_days int check (expiry_days is null or expiry_days between 30 and 1095),               -- after the last points earned
  updated_at timestamptz not null default now()
);

create table public.reward_definitions (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null references public.tenants(id) on delete cascade,
  title text not null check (length(title) between 2 and 80),
  reward_type text not null check (reward_type in ('free_item', 'fixed_amount')),
  item_id uuid,
  item_name text,
  qty int not null default 1 check (qty between 1 and 10),
  amount_paise int check (amount_paise is null or amount_paise > 0),
  points_cost int not null check (points_cost between 1 and 1000000),
  active boolean not null default true,
  created_at timestamptz not null default now(),
  check ((reward_type = 'free_item') = (item_id is not null)),
  check ((reward_type = 'fixed_amount') = (amount_paise is not null)),
  unique (tenant_id, id)
);

create table public.customer_rewards (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null,
  customer_id uuid not null,
  source text not null check (source in ('offer', 'points')),
  offer_id uuid,
  offer_version int,
  definition_id uuid,
  title text not null,
  terms jsonb not null,              -- frozen reward parameters: type, item, qty, amount, percent, cap, buy, min order, modes
  points_cost int not null default 0,
  status text not null default 'available' check (status in ('available', 'reserved', 'redeemed', 'cancelled')),
  valid_from timestamptz not null default now(),
  valid_until timestamptz not null,
  bill_id uuid references public.bills(id),
  claimed_session_id uuid,           -- a 'next visit' reward can't be used on the visit it was claimed on
  reserved_at timestamptz,
  redeemed_at timestamptz,
  created_at timestamptz not null default now(),
  foreign key (tenant_id, customer_id) references public.customers (tenant_id, id) on delete cascade,
  foreign key (tenant_id, offer_id) references public.offers (tenant_id, id),
  foreign key (tenant_id, definition_id) references public.reward_definitions (tenant_id, id),
  check ((source = 'offer') = (offer_id is not null)),
  check (status = 'available' or status = 'cancelled' or bill_id is not null),
  unique (tenant_id, id)
);
create index customer_rewards_member on public.customer_rewards (customer_id, status);
-- One reward per bill.
create unique index customer_rewards_one_per_bill on public.customer_rewards (bill_id) where status in ('reserved', 'redeemed');

create table public.loyalty_transactions (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null,
  customer_id uuid not null,
  kind text not null check (kind in ('earn', 'redeem', 'expire', 'reverse', 'adjust', 'bonus')),
  points int not null check (points <> 0),
  bill_id uuid references public.bills(id),
  reward_id uuid references public.customer_rewards(id),
  reason text not null default '' check (length(reason) <= 200),
  created_by uuid,
  created_at timestamptz not null default now(),
  foreign key (tenant_id, customer_id) references public.customers (tenant_id, id) on delete cascade,
  check (kind <> 'adjust' or length(reason) >= 2)
);
create index loyalty_transactions_member on public.loyalty_transactions (customer_id, created_at desc);
-- A paid bill earns once; each refund-reopening reverses at most what was earned (handled in code, keyed per bill).
create unique index loyalty_earn_once on public.loyalty_transactions (bill_id) where kind = 'earn';
create unique index loyalty_redeem_once on public.loyalty_transactions (reward_id) where kind = 'redeem';
create unique index loyalty_bonus_once on public.loyalty_transactions (reward_id) where kind = 'bonus';

alter table public.bills add column reward_id uuid;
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
    op.execute("alter table public.bills drop column if exists reward_id")
    for t in reversed(TABLES):
        op.execute(f"drop table if exists public.{t} cascade")
