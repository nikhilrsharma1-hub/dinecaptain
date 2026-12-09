#!/usr/bin/env bash
# Fetches the connector downloads this version of DineCaptain expects (from the GitHub release connector-v<VERSION>),
# checks each file's SHA-256 against the release's manifest, and puts them where the API serves them from.
#   infra/deploy/fetch-connector.sh            (run by deploy.sh; safe to run again)
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
cd "$ROOT"
REPO="${CONNECTOR_REPO:-nikhilrsharma1-hub/dinecaptain}"
DEST="${CONNECTOR_DOWNLOADS:-./downloads/connector}"
V=$(sed -n 's/^VERSION = "\(.*\)"/\1/p' services/connector/dcconnector.py)
BASE="https://github.com/$REPO/releases/download/connector-v$V"
mkdir -p "$DEST"
if [ -f "$DEST/manifest.json" ] && grep -q "\"version\": \"$V\"" "$DEST/manifest.json"; then echo "connector $V already here"; exit 0; fi
TMP=$(mktemp -d); trap 'rm -rf "$TMP"' EXIT
curl -fsSL --retry 3 -o "$TMP/manifest.json" "$BASE/manifest.json" || { echo "connector $V isn't published yet (the GitHub build may still be running)"; exit 1; }
python3 - "$TMP" "$BASE" <<'PY'
import hashlib, json, os, sys, urllib.request
tmp, base = sys.argv[1], sys.argv[2]
m = json.load(open(os.path.join(tmp, "manifest.json")))
for k, f in m["files"].items():
    name = os.path.basename(f["file"])
    path = os.path.join(tmp, name)
    urllib.request.urlretrieve(f"{base}/{name}", path)
    got = hashlib.sha256(open(path, "rb").read()).hexdigest()
    if got != f["sha256"]:
        sys.exit(f"{name}: checksum doesn't match the manifest")
    print(f"{k}: {name} {f['size']} bytes ok")
PY
# Files first, the manifest last, so the API never offers a file that isn't there yet.
find "$TMP" -maxdepth 1 -name 'DineCaptainConnector-*' -exec cp {} "$DEST/" \;
cp "$TMP/manifest.json" "$DEST/manifest.json"
chmod 644 "$DEST"/*
echo "connector $V ready in $DEST"
