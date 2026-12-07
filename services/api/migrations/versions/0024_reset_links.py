"""Password reset without email: managers hand a one-time reset link to their staff, platform admins to owners.

A manager may only reset an account that belongs to their restaurant alone: an account that is also a member of
another restaurant (in any status) is refused, so one restaurant's manager can never take over an account another
restaurant relies on. `app.user_other_tenants` answers that across restaurants without exposing any of them.

Also removes reset links already sitting in the email outbox: a sent (or, without SMTP, logged) reset email keeps no
usable link in the database.

Revision ID: 0024
Revises: 0023
"""

from alembic import op

revision = "0024"
down_revision = "0023"


def upgrade() -> None:
    op.execute(r"""
create function app.user_other_tenants(p_user uuid, p_tenant uuid) returns bigint
language sql stable security definer set search_path = public, pg_temp as $$
  select count(*) from public.tenant_memberships where user_id = p_user and tenant_id <> p_tenant
$$;
revoke all on function app.user_other_tenants(uuid, uuid) from public;
grant execute on function app.user_other_tenants(uuid, uuid) to dc_app;

create function app.tenant_owner(p_tenant uuid) returns table (user_id uuid, email text)
language sql stable security definer set search_path = public, pg_temp as $$
  select u.id, u.email::text from public.tenant_memberships m join auth.users u on u.id = m.user_id
  where m.tenant_id = p_tenant and m.role = 'owner' and m.status = 'active' order by m.created_at limit 1
$$;
revoke all on function app.tenant_owner(uuid) from public;
grant execute on function app.tenant_owner(uuid) to dc_app;

update app.email_outbox set body_text = '(reset link removed)' where kind = 'password_reset' and sent_at is not null;
""")


def downgrade() -> None:
    op.execute("drop function if exists app.tenant_owner(uuid); drop function if exists app.user_other_tenants(uuid, uuid);")
