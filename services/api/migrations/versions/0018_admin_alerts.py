"""Health alerts for DineCaptain's own team: find the push subscriptions of the platform admins (by email), whichever
restaurant they subscribed in. Used only by the API's health check.

Revision ID: 0018
Revises: 0017
"""

from alembic import op

revision = "0018"
down_revision = "0017"


def upgrade() -> None:
    op.execute(r"""
create function app.admin_push_targets(p_emails text[])
returns table (id uuid, endpoint text, p256dh text, auth text)
language sql stable security definer set search_path = public, pg_temp as $$
  select s.id, s.endpoint, s.p256dh, s.auth from public.push_subscriptions s join auth.users u on u.id = s.user_id
  where lower(u.email) = any(p_emails)
$$;
revoke all on function app.admin_push_targets(text[]) from public;
grant execute on function app.admin_push_targets(text[]) to dc_app;
""")


def downgrade() -> None:
    op.execute("drop function if exists app.admin_push_targets(text[]);")
