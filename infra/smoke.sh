#!/usr/bin/env bash
# Smoke test against a running stack (default: docker compose on :8080).
# Signs up a restaurant through the web server's /api proxy and checks the session works.
set -euo pipefail
BASE="${1:-http://localhost:8080}"
JAR="$(mktemp)"
CURL_OPTS="${CURL_OPTS:-}"   # for example -k against a test certificate
trap 'rm -f "$JAR"' EXIT
for i in $(seq 1 60); do curl $CURL_OPTS -fsS "$BASE/api/health" >/dev/null 2>&1 && break; sleep 2; done
curl $CURL_OPTS -fsS "$BASE/api/health"; echo
curl $CURL_OPTS -fsS "$BASE/login" | grep -q '<div id="root">' && echo "web: ok"
TAG="$(date +%s)"
curl $CURL_OPTS -fsS -c "$JAR" -H 'content-type: application/json' "$BASE/api/v1/auth/signup" \
  -d "{\"full_name\":\"Smoke Test\",\"email\":\"smoke$TAG@example.com\",\"password\":\"Smoke-Test-Pass-42\",\"restaurant_name\":\"Smoke $TAG\",\"accept_terms\":true}" \
  | grep -q '"role":"owner"' && echo "signup: ok"
curl $CURL_OPTS -fsS -b "$JAR" "$BASE/api/v1/tenant" | grep -q "Smoke $TAG" && echo "session + tenant: ok"
