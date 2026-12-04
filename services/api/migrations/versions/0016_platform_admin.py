"""Platform admin: DineCaptain's own team sees every restaurant's health and can suspend or reactivate one.

Restaurants are sealed off from each other by row-level security, so the cross-restaurant view is a narrow pair of
security-definer functions. The API allows them only for the platform admin emails in its settings.
A suspended restaurant's staff lose access at once (memberships_for_user only returns active restaurants).

Revision ID: 0016
Revises: 0015
"""

from alembic import op

revision = "0016"
down_revision = "0015"


def upgrade() -> None:
    op.execute(r"""
create function app.platform_tenants()
returns table (id uuid, name text, slug text, status text, restaurant_type text, created_at timestamptz, owner_email text,
               staff bigint, tables bigint, orders_7d bigint, paid_7d_paise bigint, last_order_at timestamptz,
               host text, custom_domains bigint)
language sql stable security definer set search_path = public, pg_temp as $$
  select t.id, t.name, t.slug, t.status, t.restaurant_type, t.created_at,
    (select u.email from public.tenant_memberships m join auth.users u on u.id = m.user_id
       where m.tenant_id = t.id and m.role = 'owner' order by m.created_at limit 1),
    (select count(*) from public.tenant_memberships m where m.tenant_id = t.id and m.status = 'active'),
    (select count(*) from public.dining_tables d where d.tenant_id = t.id and d.archived_at is null),
    (select count(*) from public.orders o where o.tenant_id = t.id and o.created_at > now() - interval '7 days'),
    (select coalesce(sum(p.amount_paise), 0) from public.payments p where p.tenant_id = t.id and p.status = 'succeeded'
       and p.created_at > now() - interval '7 days'),
    (select max(o.created_at) from public.orders o where o.tenant_id = t.id),
    (select d.hostname from public.tenant_domains d where d.tenant_id = t.id and d.kind = 'default' and d.status = 'active' limit 1),
    (select count(*) from public.tenant_domains d where d.tenant_id = t.id and d.kind = 'custom' and d.status <> 'revoked')
  from public.tenants t order by t.created_at desc
$$;

create function app.platform_set_status(p_tenant uuid, p_status text) returns boolean
language plpgsql security definer set search_path = public, pg_temp as $$
begin
  if p_status not in ('active', 'suspended') then
    raise exception 'bad status';
  end if;
  update public.tenants set status = p_status where id = p_tenant and status <> 'closed';
  return found;
end $$;

revoke all on function app.platform_tenants(), app.platform_set_status(uuid, text) from public;
grant execute on function app.platform_tenants(), app.platform_set_status(uuid, text) to dc_app;
""")


def downgrade() -> None:
    op.execute("drop function if exists app.platform_set_status(uuid, text); drop function if exists app.platform_tenants();")
