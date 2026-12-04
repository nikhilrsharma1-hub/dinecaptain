"""Guest extras: dish photos and Hindi dish names, and table bookings made online by guests.

Revision ID: 0020
Revises: 0019
"""

from alembic import op

revision = "0020"
down_revision = "0019"


def upgrade() -> None:
    op.execute(r"""
alter table public.menu_items add column name_hi text not null default '' check (length(name_hi) <= 80);
alter table public.menu_items add column description_hi text not null default '' check (length(description_hi) <= 300);
alter table public.menu_items add column photo bytea check (photo is null or octet_length(photo) <= 262144);
alter table public.menu_items add column photo_type text check (photo_type in ('image/png', 'image/jpeg', 'image/webp'));
alter table public.menu_items add column photo_updated_at timestamptz;
alter table public.menu_items add constraint menu_items_photo_pair check ((photo is null) = (photo_type is null));

alter table public.reservations add column source text not null default 'staff' check (source in ('staff', 'online'));
alter table public.tenants add column online_booking boolean not null default false;

create function app.dish_photo(p_item uuid) returns table (photo bytea, photo_type text)
language sql stable security definer set search_path = public, pg_temp as $$
  select i.photo, i.photo_type from public.menu_items i join public.tenants t on t.id = i.tenant_id
  where i.id = p_item and i.photo is not null and i.archived_at is null and t.status = 'active'
$$;
revoke all on function app.dish_photo(uuid) from public;
grant execute on function app.dish_photo(uuid) to dc_app;
""")


def downgrade() -> None:
    op.execute(r"""
drop function if exists app.dish_photo(uuid);
alter table public.tenants drop column if exists online_booking;
alter table public.reservations drop column if exists source;
alter table public.menu_items drop constraint if exists menu_items_photo_pair;
alter table public.menu_items drop column if exists photo_updated_at, drop column if exists photo_type, drop column if exists photo,
  drop column if exists description_hi, drop column if exists name_hi;
""")
