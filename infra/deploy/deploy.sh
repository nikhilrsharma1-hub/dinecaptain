#!/usr/bin/env bash
# Builds and starts (or updates) the production stack on this server.
#   infra/deploy/deploy.sh
# Steps: check settings, back up the database, build this version, start it, check it answers, remember the version.
# If the new version does not come up healthy, the previous one is started again.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
cd "$ROOT"
ENV_FILE="${ENV_FILE:-infra/deploy/.env}"
[ -f "$ENV_FILE" ] || { echo "Create $ENV_FILE from infra/deploy/.env.production.example first."; exit 1; }
[ "$(stat -c %a "$ENV_FILE")" = "600" ] || { echo "$ENV_FILE holds secrets: run chmod 600 $ENV_FILE"; exit 1; }
set -a; . "$ENV_FILE"; set +a
STATE=infra/deploy/.release
PREVIOUS="$(cat "$STATE" 2>/dev/null || true)"
export RELEASE="${RELEASE:-$(git rev-parse --short=12 HEAD)}"
# COMPOSE_OVERRIDE (in the settings file) adds a second compose file, e.g. docker-compose.edge.yml behind a shared proxy.
# The cloud AI worker is built and started too when its key is set (DC_CLOUD_WORKER_TOKEN); otherwise it stays off.
EXTRA=""; PROFILE=""
if [ -n "${DC_CLOUD_WORKER_TOKEN:-}" ]; then EXTRA="vision"; PROFILE="--profile vision"; fi
dc() { docker compose -f docker-compose.prod.yml ${COMPOSE_OVERRIDE:+-f "$COMPOSE_OVERRIDE"} --env-file "$ENV_FILE" $PROFILE "$@"; }
say() { printf '\n== %s\n' "$*"; }

say "Checking settings"
dc config --quiet

if dc ps --status running --services 2>/dev/null | grep -qx db; then
  say "Backing up the database before changing anything"
  infra/backup/backup.sh
else
  say "First install: no database to back up yet"
fi

say "Fetching the site connector downloads"
infra/deploy/fetch-connector.sh || echo "WARNING: connector downloads not updated; the Cameras page says so until they are."

say "Building version $RELEASE"
dc build --pull api web $EXTRA

say "Starting"
# The API applies database changes as it starts. They are written to be safe for the previous version too.
if ! dc up -d --wait --wait-timeout 180 db api web $EXTRA; then
  echo "The new version did not become healthy. Recent API log:"
  dc logs --no-color --tail 60 api || true
  if [ -n "$PREVIOUS" ] && [ "$PREVIOUS" != "$RELEASE" ]; then
    say "Going back to $PREVIOUS"
    RELEASE="$PREVIOUS" dc up -d --wait --wait-timeout 180 api web || true  # the AI worker stays down until the next good deploy
  fi
  exit 1
fi

ok=0
if [ -n "${COMPOSE_OVERRIDE:-}" ]; then
  # Behind a shared proxy nothing listens on this server's ports: ask the web container itself.
  say "Checking it answers inside the stack (the shared proxy handles HTTPS)"
  for _ in $(seq 1 30); do
    if dc exec -T web wget -q -O /dev/null --header "Host: $APP_HOST" http://127.0.0.1:80/api/health 2>/dev/null; then ok=1; break; fi
    sleep 4
  done
  if [ "$ok" = 1 ]; then echo "healthy"; else echo "WARNING: the web container is not answering. Check: docker compose logs web api"; fi
else
  say "Checking it answers on https://$APP_HOST"
  for _ in $(seq 1 30); do
    if curl -fsS --max-time 5 --resolve "$APP_HOST:${HTTPS_PORT:-443}:127.0.0.1" "https://$APP_HOST:${HTTPS_PORT:-443}/api/health" >/dev/null 2>&1; then ok=1; break; fi
    sleep 4
  done
  if [ "$ok" = 1 ]; then echo "healthy"; else echo "WARNING: not answering over HTTPS yet. If this is the first start, the certificate can take a minute; check: docker compose -f docker-compose.prod.yml logs web"; fi
fi

echo "$RELEASE" > "$STATE"
[ -z "$PREVIOUS" ] || [ "$PREVIOUS" = "$RELEASE" ] || echo "$PREVIOUS" > "$STATE.previous"
say "Version $RELEASE is running${PREVIOUS:+ (was $PREVIOUS)}"
