#!/usr/bin/env bash
# Smoke test against a running stack (default: docker compose on :8080).
# Signs up a restaurant through the web server's /api proxy and checks the session works.
set -euo pipefail
BASE="${1:-http://localhost:8080}"
JAR="$(mktemp)"
trap 'rm -f "$JAR"' EXIT
for i in $(seq 1 60); do curl -fsS "$BASE/api/health" >/dev/null 2>&1 && break; sleep 2; done
curl -fsS "$BASE/api/health"; echo
curl -fsS "$BASE/login" | grep -q '<div id="root">' && echo "web: ok"
TAG="$(date +%s)"
curl -fsS -c "$JAR" -H 'content-type: application/json' "$BASE/api/v1/auth/signup" \
  -d "{\"full_name\":\"Smoke Test\",\"email\":\"smoke$TAG@example.com\",\"password\":\"Smoke-Test-Pass-42\",\"restaurant_name\":\"Smoke $TAG\",\"accept_terms\":true}" \
  | grep -q '"role":"owner"' && echo "signup: ok"
curl -fsS -b "$JAR" "$BASE/api/v1/tenant" | grep -q "Smoke $TAG" && echo "session + tenant: ok"
