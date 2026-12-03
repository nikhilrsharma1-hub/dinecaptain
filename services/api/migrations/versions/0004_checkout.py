"""Checkout: bills, payments, refunds, cashier shifts.

Revision ID: 0004
Revises: 0003
"""

from alembic import op

revision = "0004"
down_revision = "0003"

TABLES = ["cashier_shifts", "bills", "payments", "refunds"]

UP = r"""
-- A cashier's till session: opening float, what the system expects, what was counted.
create table public.cashier_shifts (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null,
  outlet_id uuid not null,
  opened_by uuid not null,
  opened_at timestamptz not null default now(),
  opening_cash_paise int not null check (opening_cash_paise >= 0),
  closed_at timestamptz,
  closed_by uuid,
  expected_cash_paise int,
  counted_cash_paise int check (counted_cash_paise >= 0),
  note text not null default '' check (length(note) <= 300),
  report jsonb,                              -- frozen at close
  foreign key (tenant_id, outlet_id) references public.outlets (tenant_id, id) on delete cascade,
  unique (tenant_id, id)
);
create unique index one_open_shift_per_outlet on public.cashier_shifts (outlet_id) where closed_at is null;

-- An issued bill is a frozen record: lines, discount and tax as they were when it was issued.
create table public.bills (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null,
  outlet_id uuid not null,
  session_id uuid not null,
  table_id uuid not null,
  invoice_seq int not null,                  -- per outlet, never reused
  status text not null default 'issued' check (status in ('issued', 'paid', 'void')),
  lines jsonb not null,                      -- [{name, qty, unit_price_paise, amount, discount, tax_bps, tax, gross, modifiers}]
  subtotal_paise int not null check (subtotal_paise >= 0),
  discount_paise int not null default 0 check (discount_paise >= 0 and discount_paise <= subtotal_paise),
  discount_reason text not null default '' check (length(discount_reason) <= 200),
  discount_by uuid,
  tax_paise int not null check (tax_paise >= 0),
  total_paise int not null check (total_paise = subtotal_paise - discount_paise + tax_paise),
  issued_at timestamptz not null default now(),
  issued_by uuid,                            -- null when the guest asked to pay from their phone
  paid_at timestamptz,
  void_at timestamptz,
  void_by uuid,
  void_reason text,
  foreign key (tenant_id, session_id) references public.dining_sessions (tenant_id, id),
  foreign key (tenant_id, table_id) references public.dining_tables (tenant_id, id),
  unique (tenant_id, id),
  unique (outlet_id, invoice_seq)
);
-- One live bill per visit. A voided bill stays on record and a new one can be issued.
create unique index one_live_bill_per_session on public.bills (session_id) where status <> 'void';

create table public.payments (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null,
  bill_id uuid not null,
  shift_id uuid,
  method text not null check (method in ('cash', 'upi', 'card', 'online')),
  -- cash: counted by the cashier. manual: card/UPI taken on the restaurant's own terminal. sandbox: test gateway.
  provider text not null check (provider in ('cash', 'manual', 'sandbox')),
  amount_paise int not null check (amount_paise > 0),          -- goes towards the bill
  tip_paise int not null default 0 check (tip_paise >= 0),     -- voluntary, kept apart from the bill
  status text not null check (status in ('pending', 'succeeded', 'failed')),
  provider_ref text unique,
  idempotency_key text not null check (length(idempotency_key) between 8 and 80),
  label text not null default '' check (length(label) <= 60),  -- e.g. "Share 2 of 3"
  source text not null check (source in ('staff', 'guest')),
  created_by uuid,
  return_path text,
  failure_reason text,
  created_at timestamptz not null default now(),
  confirmed_at timestamptz,
  foreign key (tenant_id, bill_id) references public.bills (tenant_id, id),
  foreign key (tenant_id, shift_id) references public.cashier_shifts (tenant_id, id),
  unique (tenant_id, id),
  unique (tenant_id, idempotency_key)
);
create index payments_bill on public.payments (bill_id);

create table public.refunds (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null,
  payment_id uuid not null,
  shift_id uuid,
  amount_paise int not null check (amount_paise >= 0),
  tip_paise int not null default 0 check (tip_paise >= 0),
  reason text not null check (length(reason) between 2 and 200),
  created_by uuid not null,
  created_at timestamptz not null default now(),
  check (amount_paise + tip_paise > 0),
  foreign key (tenant_id, payment_id) references public.payments (tenant_id, id),
  foreign key (tenant_id, shift_id) references public.cashier_shifts (tenant_id, id)
);
create index refunds_payment on public.refunds (payment_id);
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
-- A payment gateway calls back with only its own reference: find which restaurant the payment belongs to.
create function app.payment_tenant(p_ref text)
returns uuid language sql stable security definer set search_path = public, pg_temp as $$
  select tenant_id from public.payments where provider_ref = p_ref
$$;
revoke all on function app.payment_tenant(text) from public;
grant execute on function app.payment_tenant(text) to dc_app;
""")


def downgrade() -> None:
    op.execute("drop function if exists app.payment_tenant(text)")
    for t in reversed(TABLES):
        op.execute(f"drop table if exists public.{t} cascade")
