-- Run once per database server as a superuser, before migrations.
-- The application role cannot own tables and cannot bypass row-level security.
do $$ begin
  if not exists (select 1 from pg_roles where rolname = 'dc_app') then
    create role dc_app login password 'dc_app' nosuperuser nocreatedb nocreaterole nobypassrls;
  end if;
end $$;
-- In production, change the password via a secret: ALTER ROLE dc_app PASSWORD '...';
