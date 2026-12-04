"""Service rules the owner can change, staff availability, late-food alerts and opening hours.

- tenants.service_rules: escalation timings, how late food may run before the kitchen is alerted (defaults in code).
- tenant_memberships.availability: on duty, on break or off; only people on duty are routed new tasks.
- order_items.late_alerted_at: each late dish alerts the kitchen once.
- outlets.hours: weekly opening hours, shown to guests and used by takeaway and bookings.

Revision ID: 0019
Revises: 0018
"""

from alembic import op

revision = "0019"
down_revision = "0018"


def upgrade() -> None:
    op.execute(r"""
alter table public.tenants add column service_rules jsonb not null default '{}'::jsonb;
alter table public.tenant_memberships add column availability text not null default 'on_duty'
  check (availability in ('on_duty', 'on_break', 'off'));
alter table public.order_items add column late_alerted_at timestamptz;
alter table public.outlets add column hours jsonb;

create or replace function app.tenants_with_due_tasks()
returns table (tenant_id uuid)
language sql stable security definer set search_path = public, pg_temp as $$
  select distinct t.tenant_id from public.tasks t join public.tenants tn on tn.id = t.tenant_id
  where t.status = 'open' and t.escalation_level < 3
    and t.created_at < now() - make_interval(secs => case t.escalation_level
      when 0 then coalesce((tn.service_rules->'escalate'->>0)::int, 30)
      when 1 then coalesce((tn.service_rules->'escalate'->>1)::int, 60)
      else coalesce((tn.service_rules->'escalate'->>2)::int, 120) end)
$$;

create function app.tenants_with_late_items() returns table (tenant_id uuid)
language sql stable security definer set search_path = public, pg_temp as $$
  select distinct oi.tenant_id from public.order_items oi join public.tenants tn on tn.id = oi.tenant_id
  where oi.status in ('queued', 'preparing') and oi.late_alerted_at is null
    and oi.queued_at < now() - make_interval(mins => oi.prep_minutes + coalesce((tn.service_rules->>'late_food_minutes')::int, 5))
$$;
revoke all on function app.tenants_with_late_items() from public;
grant execute on function app.tenants_with_late_items() to dc_app;
""")


def downgrade() -> None:
    op.execute(r"""
drop function if exists app.tenants_with_late_items();
alter table public.outlets drop column if exists hours;
alter table public.order_items drop column if exists late_alerted_at;
alter table public.tenant_memberships drop column if exists availability;
alter table public.tenants drop column if exists service_rules;
""")
