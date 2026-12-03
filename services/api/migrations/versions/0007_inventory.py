"""Inventory: ingredients, suppliers, recipes and a stock ledger. Dishes go out of stock by themselves.

Revision ID: 0007
Revises: 0006
"""

from alembic import op

revision = "0007"
down_revision = "0006"

TABLES = ["suppliers", "ingredients", "recipe_lines", "stock_movements"]

UP = r"""
create table public.suppliers (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null references public.tenants(id) on delete cascade,
  name text not null check (length(name) between 1 and 80),
  phone text not null default '' check (length(phone) <= 30),
  note text not null default '' check (length(note) <= 200),
  created_at timestamptz not null default now(),
  archived_at timestamptz,
  unique (tenant_id, id)
);
create unique index suppliers_name on public.suppliers (tenant_id, lower(name)) where archived_at is null;

create table public.ingredients (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null references public.tenants(id) on delete cascade,
  name text not null check (length(name) between 1 and 80),
  -- Quantities are always kept in the base unit: grams, millilitres or pieces. Screens show kg and litres.
  unit text not null check (unit in ('g', 'ml', 'pc')),
  -- Kept in step with the ledger below, in the same transaction. Can go negative: that means the count is off.
  on_hand numeric(14,3) not null default 0,
  reorder_at numeric(14,3) not null default 0 check (reorder_at >= 0),
  -- When stock can't cover one serving, mark the dishes that need it as sold out.
  auto_sold_out boolean not null default true,
  supplier_id uuid,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  archived_at timestamptz,
  foreign key (tenant_id, supplier_id) references public.suppliers (tenant_id, id),
  unique (tenant_id, id)
);
create unique index ingredients_name on public.ingredients (tenant_id, lower(name)) where archived_at is null;

-- What one serving of a dish uses.
create table public.recipe_lines (
  tenant_id uuid not null references public.tenants(id) on delete cascade,
  menu_item_id uuid not null,
  ingredient_id uuid not null,
  qty numeric(12,3) not null check (qty > 0 and qty <= 1000000),
  primary key (menu_item_id, ingredient_id),
  foreign key (tenant_id, menu_item_id) references public.menu_items (tenant_id, id) on delete cascade,
  foreign key (tenant_id, ingredient_id) references public.ingredients (tenant_id, id) on delete cascade
);
create index recipe_lines_ingredient on public.recipe_lines (ingredient_id);

-- Every change to stock, never edited afterwards. on_hand is the running total of delta.
create table public.stock_movements (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null references public.tenants(id) on delete cascade,
  ingredient_id uuid not null,
  kind text not null check (kind in ('purchase', 'usage', 'return', 'wastage', 'count')),
  delta numeric(14,3) not null,
  balance_after numeric(14,3) not null,
  note text not null default '' check (length(note) <= 200),
  supplier_id uuid,
  cost_paise bigint check (cost_paise >= 0),
  order_item_id uuid references public.order_items(id) on delete set null,
  created_by uuid,
  created_at timestamptz not null default now(),
  foreign key (tenant_id, ingredient_id) references public.ingredients (tenant_id, id) on delete cascade,
  foreign key (tenant_id, supplier_id) references public.suppliers (tenant_id, id)
);
create index stock_movements_recent on public.stock_movements (tenant_id, created_at desc);
create index stock_movements_ingredient on public.stock_movements (ingredient_id, created_at desc);
-- An order line uses (and gives back) each ingredient at most once, however often the request is retried.
create unique index stock_movements_once on public.stock_movements (order_item_id, ingredient_id, kind) where order_item_id is not null;

-- Set by the stock rules, separate from the manual "sold out" switch so neither overwrites the other.
alter table public.menu_items add column stock_out boolean not null default false;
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
    op.execute("alter table public.menu_items drop column if exists stock_out")
    for t in reversed(TABLES):
        op.execute(f"drop table if exists public.{t} cascade")
