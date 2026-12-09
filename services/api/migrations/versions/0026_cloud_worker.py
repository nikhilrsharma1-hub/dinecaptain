"""DineCaptain's own cloud AI worker: one program that reads every restaurant's cloud-readable cameras.

Until now a vision worker belonged to one restaurant and signed in with that restaurant's token, so someone had to
create a token and run a program per restaurant. The cloud worker signs in with one platform key (never a
restaurant's), asks which branches have cameras it can read, and works for each through a "DineCaptain cloud" worker
row made for that branch, so the heartbeat, health and readings work exactly as for a restaurant's own worker.

- vision_workers.cloud: the row is DineCaptain's cloud worker for that branch (no usable token, made by the system).
- app.cloud_outlets(): branches with at least one enabled camera the cloud can read (through a site connector, or a
  stream meant to be reached over the internet) and no worker of their own heard from in the last two minutes.
- app.cloud_worker(tenant, outlet): that branch's cloud worker row, made on first use.

Revision ID: 0026
Revises: 0025
"""

from alembic import op

revision = "0026"
down_revision = "0025"


def upgrade() -> None:
    op.execute(r"""
alter table public.vision_workers add column cloud boolean not null default false;
alter table public.vision_workers alter column created_by drop not null;
create unique index vision_workers_one_cloud on public.vision_workers (outlet_id) where cloud and revoked_at is null;

create function app.cloud_outlets() returns table (tenant_id uuid, outlet_id uuid)
language sql stable security definer set search_path = public, pg_temp as $$
  select distinct c.tenant_id, c.outlet_id from public.cameras c
  join public.outlets o on o.id = c.outlet_id and o.archived_at is null
  where c.archived_at is null and c.enabled
    and (c.source_kind = 'connector' or (c.source_kind = 'rtsp' and c.network = 'internet'))
    and not exists (
      select 1 from public.vision_workers w
      where w.outlet_id = c.outlet_id and not w.cloud and w.revoked_at is null and w.last_seen_at > now() - interval '2 minutes')
$$;
revoke all on function app.cloud_outlets() from public;
grant execute on function app.cloud_outlets() to dc_app;

create function app.cloud_worker(p_tenant uuid, p_outlet uuid) returns uuid
language plpgsql volatile security definer set search_path = public, pg_temp as $$
declare wid uuid;
begin
  if not exists (select 1 from public.outlets where id = p_outlet and tenant_id = p_tenant and archived_at is null) then
    return null;
  end if;
  select id into wid from public.vision_workers where outlet_id = p_outlet and cloud and revoked_at is null;
  if wid is null then
    insert into public.vision_workers (tenant_id, outlet_id, name, token_hash, cloud)
    values (p_tenant, p_outlet, 'DineCaptain cloud', sha256(gen_random_uuid()::text::bytea || gen_random_uuid()::text::bytea), true)
    on conflict do nothing returning id into wid;
    if wid is null then
      select id into wid from public.vision_workers where outlet_id = p_outlet and cloud and revoked_at is null;
    end if;
  end if;
  return wid;
end $$;
revoke all on function app.cloud_worker(uuid, uuid) from public;
grant execute on function app.cloud_worker(uuid, uuid) to dc_app;
""")


def downgrade() -> None:
    op.execute(r"""
drop function if exists app.cloud_worker(uuid, uuid);
drop function if exists app.cloud_outlets();
delete from public.vision_workers where cloud;
drop index if exists public.vision_workers_one_cloud;
alter table public.vision_workers drop column if exists cloud;
""")
