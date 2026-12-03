#!/usr/bin/env bash
# Checks a production-style stack running on this machine with APP_HOST=localhost (test certificates).
# Proves: the app works over HTTPS, a restaurant's own address gets a certificate, an unknown hostname does not,
# and the internal endpoint is closed from outside.
set -euo pipefail
C=(curl -k -sS --max-time 20)
CURL_OPTS="-k" bash "$(dirname "$0")/smoke.sh" https://localhost

JAR="$(mktemp)"; trap 'rm -f "$JAR"' EXIT
TAG="p$(date +%s)"
host=$("${C[@]}" -f -c "$JAR" -H 'content-type: application/json' https://localhost/api/v1/auth/signup \
  -d "{\"full_name\":\"Smoke Test\",\"email\":\"$TAG@example.com\",\"password\":\"Smoke-Test-Pass-42\",\"restaurant_name\":\"Prod $TAG\",\"accept_terms\":true}" \
  | python3 -c 'import json,sys; print(json.load(sys.stdin)["active"]["host"])')
echo "restaurant address: $host"

"${C[@]}" -f --resolve "$host:443:127.0.0.1" "https://$host/api/health" >/dev/null && echo "restaurant address gets HTTPS: ok"
if "${C[@]}" --resolve "nobody.dinecaptain.localhost:443:127.0.0.1" https://nobody.dinecaptain.localhost/api/health >/dev/null 2>&1; then
  echo "FAIL: an unknown hostname was given a certificate"; exit 1
else echo "unknown hostname refused: ok"; fi

code=$("${C[@]}" -o /dev/null -w '%{http_code}' "https://localhost/api/internal/tls-ask?domain=$host")
[ "$code" = 404 ] && echo "internal endpoint closed from outside: ok" || { echo "FAIL: internal endpoint answered $code"; exit 1; }
"${C[@]}" -I https://localhost/login | grep -qi '^content-security-policy:' && echo "security headers: ok" || { echo "FAIL: no content security policy"; exit 1; }
code=$("${C[@]}" -o /dev/null -w '%{http_code}' https://localhost/api/docs)
[ "$code" = 404 ] && echo "API docs hidden in production: ok" || { echo "FAIL: /api/docs answered $code"; exit 1; }
