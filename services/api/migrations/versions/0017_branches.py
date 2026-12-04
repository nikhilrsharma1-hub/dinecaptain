"""Branches (multi-outlet): every operational row is scoped to the branch a device is working in.

Restaurants were already sealed off from each other by row-level security on app.tenant_id. This adds a second,
restrictive policy on the tables that belong to one branch: when app.outlet_id is set (the session's chosen branch),
only that branch's rows are visible or writable. When it is unset (an owner's "all branches" view, background jobs,
single-branch restaurants), nothing changes. Customers, loyalty, offers and stock stay shared across branches.

Revision ID: 0017
Revises: 0016
"""

from alembic import op

revision = "0017"
down_revision = "0016"

SCOPED = (
    "bills", "cameras", "cashier_shifts", "dining_sessions", "dining_tables", "menu_categories", "menu_versions", "orders",
    "reservations", "sections", "shifts", "site_connectors", "stations", "tasks", "vision_workers",
)  # fmt: skip


def upgrade() -> None:
    op.execute(r"""
create function app.outlet_id() returns uuid language sql stable as $$
  select nullif(current_setting('app.outlet_id', true), '')::uuid
$$;
grant execute on function app.outlet_id() to dc_app;
alter table auth.sessions add column active_outlet_id uuid;
""")
    for t in SCOPED:
        op.execute(
            f"create policy outlet_scope on public.{t} as restrictive for all to dc_app "
            "using (app.outlet_id() is null or outlet_id = app.outlet_id()) "
            "with check (app.outlet_id() is null or outlet_id = app.outlet_id());"
        )


def downgrade() -> None:
    for t in SCOPED:
        op.execute(f"drop policy if exists outlet_scope on public.{t};")
    op.execute("alter table auth.sessions drop column if exists active_outlet_id; drop function if exists app.outlet_id();")
