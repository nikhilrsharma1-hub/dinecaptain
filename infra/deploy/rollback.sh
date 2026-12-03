#!/usr/bin/env bash
# Starts the previous version's containers again. The database is left as it is.
#   infra/deploy/rollback.sh
# Use when a new version misbehaves. If the problem is bad data rather than bad code, restore a backup instead
# (infra/backup/restore.sh, see docs/DEPLOY.md).
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
cd "$ROOT"
ENV_FILE="${ENV_FILE:-infra/deploy/.env}"
[ -f "$ENV_FILE" ] && { set -a; . "$ENV_FILE"; set +a; }
PREVIOUS="$(cat infra/deploy/.release.previous 2>/dev/null || true)"
[ -n "$PREVIOUS" ] || { echo "No previous version is recorded on this server."; exit 1; }
docker image inspect "dinecaptain-api:$PREVIOUS" >/dev/null 2>&1 || { echo "The image for $PREVIOUS is no longer on this server. Check out that commit and run deploy.sh instead."; exit 1; }
echo "Going back to $PREVIOUS"
RELEASE="$PREVIOUS" docker compose -f docker-compose.prod.yml ${COMPOSE_OVERRIDE:+-f "$COMPOSE_OVERRIDE"} --env-file "$ENV_FILE" up -d --wait --wait-timeout 180 api web
cat infra/deploy/.release > infra/deploy/.release.rolled-back-from 2>/dev/null || true
echo "$PREVIOUS" > infra/deploy/.release
echo "Running $PREVIOUS"
