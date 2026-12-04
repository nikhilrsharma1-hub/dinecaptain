#!/usr/bin/env bash
# Proves the newest backup can actually be restored, without touching the live database.
#   BACKUP_AGE_IDENTITY=/path/to/key.txt (or BACKUP_GPG_IDENTITY=...) infra/backup/restore-drill.sh [backup file]
# Restores into a scratch database, checks it is complete and still locked down, then removes it.
. "$(dirname "$0")/lib.sh"
file="${1:-$( (ls -1t "$BACKUP_DIR"/"$DB_NAME"-*.dump.age "$BACKUP_DIR"/"$DB_NAME"-*.dump.gpg 2>/dev/null || true) | head -1)}"
[ -f "$file" ] || die "no backup found in $BACKUP_DIR"
DRILL="${DB_NAME}_drill"
trap 'sql postgres "drop database if exists \"$DRILL\" with (force)" >/dev/null 2>&1 || true' EXIT
start=$(date +%s)
"$(dirname "$0")/restore.sh" "$file" "$DRILL" --replace

fail=0
check() { if [ "$2" = "$3" ]; then say "ok    $1: $2"; else say "FAIL  $1: restored=$2 expected=$3"; fail=1; fi; }

check "schema version" "$(sql "$DRILL" 'select version_num from alembic_version')" "$(sql "$DB_NAME" 'select version_num from alembic_version')"
tables=$(sql "$DRILL" "select count(*) from information_schema.tables where table_schema in ('public','auth','app') and table_type = 'BASE TABLE'")
check "tables" "$tables" "$(sql "$DB_NAME" "select count(*) from information_schema.tables where table_schema in ('public','auth','app') and table_type = 'BASE TABLE'")"
unlocked=$(sql "$DRILL" "select count(*) from pg_class c join pg_namespace n on n.oid = c.relnamespace join information_schema.columns col on col.table_schema = n.nspname and col.table_name = c.relname and col.column_name = 'tenant_id' where n.nspname = 'public' and c.relkind = 'r' and not (c.relrowsecurity and c.relforcerowsecurity)")
check "tenant tables without forced row-level security" "$unlocked" "0"
check "app role can bypass row-level security" "$(sql "$DRILL" "select count(*) from pg_roles where rolname = 'dc_app' and (rolbypassrls or rolsuper)")" "0"

# A backup is a moment in the past: counts may be lower than live, never higher, and never zero if live has data.
for t in public.tenants auth.users public.orders public.payments public.audit_log; do
  r=$(sql "$DRILL" "select count(*) from $t"); l=$(sql "$DB_NAME" "select count(*) from $t")
  if [ "$r" -le "$l" ] && { [ "$l" -eq 0 ] || [ "$r" -gt 0 ]; }; then say "ok    rows in $t: $r (live now: $l)"; else say "FAIL  rows in $t: restored=$r live=$l"; fail=1; fi
done

say "restore took $(( $(date +%s) - start )) seconds"
[ "$fail" = 0 ] && say "RESTORE DRILL PASSED: $(basename "$file")" || die "RESTORE DRILL FAILED"
