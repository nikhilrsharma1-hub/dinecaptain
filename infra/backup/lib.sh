# Shared by backup.sh, restore.sh and restore-drill.sh. Sourced, not run.
# Talks to Postgres inside the production stack by default. For a database reachable directly (tests, a managed
# database), set BACKUP_PG_URL to its server address without a database name, e.g. postgresql://postgres@127.0.0.1:5432
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
ENV_FILE="${ENV_FILE:-$ROOT/infra/deploy/.env}"
if [ -f "$ENV_FILE" ]; then set -a; . "$ENV_FILE"; set +a; fi
DB_NAME="${DB_NAME:-dinecaptain}"
BACKUP_DIR="${BACKUP_DIR:-/var/backups/dinecaptain}"
BACKUP_KEEP_DAYS="${BACKUP_KEEP_DAYS:-14}"

say() { printf '%s %s\n' "$(date -u +%FT%TZ)" "$*"; }
die() { say "ERROR: $*" >&2; exit 1; }
need() { command -v "$1" >/dev/null 2>&1 || die "$1 is not installed"; }

# pg <tool> <database> [args...]: run psql, pg_dump or pg_restore against a database.
pg() {
  local tool="$1" db="$2"; shift 2
  if [ -n "${BACKUP_PG_URL:-}" ]; then
    "$tool" -d "$BACKUP_PG_URL/$db" "$@"
  else
    docker compose -f "$ROOT/docker-compose.prod.yml" ${COMPOSE_OVERRIDE:+-f "$ROOT/$COMPOSE_OVERRIDE"} --env-file "$ENV_FILE" exec -T db "$tool" -U postgres -d "$db" "$@"
  fi
}
sql() { pg psql "$1" -X -A -t -v ON_ERROR_STOP=1 -c "$2"; }
