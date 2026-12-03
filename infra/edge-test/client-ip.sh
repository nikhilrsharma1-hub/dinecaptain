#!/usr/bin/env bash
# Behind a shared proxy, each guest must keep their own address: per-address limits (sign-up: 5 an hour)
# must count one guest, not everyone, and a forged X-Forwarded-For from a guest must not reset the count.
# Runs two long-lived curl containers (so each keeps one address) on the proxy's network.
#   bash infra/edge-test/client-ip.sh <edge-container> <edge-network>
set -euo pipefail
EDGE="${1:-test-edge}"; NET="${2:-edge}"
EDGE_IP="$(docker inspect -f "{{(index .NetworkSettings.Networks \"$NET\").IPAddress}}" "$EDGE")"
for c in client-a client-b; do
  docker rm -f "$c" >/dev/null 2>&1 || true
  docker run -d --name "$c" --network "$NET" --entrypoint sleep curlimages/curl:8.11.1 600 >/dev/null
done
trap 'docker rm -f client-a client-b >/dev/null 2>&1 || true' EXIT
signup() { # signup <client-name> [extra curl args...]: prints the HTTP status
  local who="$1"; shift
  docker exec "$who" curl -k -sS -o /dev/null -w '%{http_code}' \
    --resolve "localhost:443:$EDGE_IP" -H 'content-type: application/json' "$@" https://localhost/api/v1/auth/signup \
    -d "{\"full_name\":\"IP Test\",\"email\":\"ip$RANDOM$RANDOM@example.com\",\"password\":\"Ip-Test-Pass-42\",\"restaurant_name\":\"IP $RANDOM\",\"accept_terms\":true}"
}
codes=""
for _ in 1 2 3 4 5 6; do codes="$codes $(signup client-a)"; done
echo "client A, six sign-ups:$codes"
[ "$(echo "$codes" | awk '{print $NF}')" = 429 ] || { echo "FAIL: client A was never limited"; exit 1; }
[ "$(signup client-a -H 'X-Forwarded-For: 198.51.100.7')" = 429 ] && echo "forged X-Forwarded-For ignored: ok" \
  || { echo "FAIL: a forged X-Forwarded-For escaped the limit"; exit 1; }
[ "$(signup client-b)" = 201 ] && echo "client B unaffected by client A's limit: ok" \
  || { echo "FAIL: client B was limited too, so every guest shares one address"; exit 1; }
