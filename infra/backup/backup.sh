#!/usr/bin/env bash
# Takes one encrypted backup of the database. Safe to run while the restaurant is open.
#   infra/backup/backup.sh
# Encrypts with a PUBLIC key, so this server can make backups but cannot read them:
#   BACKUP_AGE_RECIPIENT=age1...                  (age), or
#   BACKUP_GPG_PUBKEY=/path/to/public-key.asc     (gpg, already on Ubuntu; used when age isn't installed)
. "$(dirname "$0")/lib.sh"
need sha256sum
umask 077
mkdir -p "$BACKUP_DIR"
stamp=$(date -u +%Y%m%dT%H%M%SZ)
if [ -n "${BACKUP_AGE_RECIPIENT:-}" ]; then
  need age; name="$DB_NAME-$stamp.dump.age"; encrypt() { age -r "$BACKUP_AGE_RECIPIENT" -o "$1"; }
elif [ -n "${BACKUP_GPG_PUBKEY:-}" ]; then
  need gpg; [ -f "$BACKUP_GPG_PUBKEY" ] || die "BACKUP_GPG_PUBKEY file not found: $BACKUP_GPG_PUBKEY"
  name="$DB_NAME-$stamp.dump.gpg"
  encrypt() {
    local home; home=$(mktemp -d); gpg --homedir "$home" --batch --quiet --yes --trust-model always \
      --recipient-file "$BACKUP_GPG_PUBKEY" --compress-algo none --output "$1" --encrypt; local rc=$?; rm -rf "$home"; return $rc
  }
else
  die "set BACKUP_AGE_RECIPIENT (age public key) or BACKUP_GPG_PUBKEY (gpg public key file)"
fi
tmp="$BACKUP_DIR/.$name.partial"
trap 'rm -f "$tmp"' EXIT

say "backing up $DB_NAME"
set -o pipefail
pg pg_dump "$DB_NAME" --format=custom --no-owner | encrypt "$tmp"
size=$(stat -c %s "$tmp")
[ "$size" -gt 1000 ] || die "backup is only $size bytes: something is wrong, keeping older backups"
mv "$tmp" "$BACKUP_DIR/$name"
( cd "$BACKUP_DIR" && sha256sum "$name" > "$name.sha256" )
say "wrote $BACKUP_DIR/$name ($size bytes)"

if [ -n "${BACKUP_REMOTE:-}" ]; then
  need rclone
  rclone copy "$BACKUP_DIR/$name" "$BACKUP_REMOTE" && rclone copy "$BACKUP_DIR/$name.sha256" "$BACKUP_REMOTE" \
    && say "copied off this server to $BACKUP_REMOTE" || die "the off-server copy failed; the local backup is fine"
else
  say "WARNING: BACKUP_REMOTE is not set. This backup lives only on this server."
fi

# Only after a good backup: drop local ones older than the keep window.
find "$BACKUP_DIR" -maxdepth 1 -name "$DB_NAME-*.dump.*" -mtime "+$BACKUP_KEEP_DAYS" -print -delete | sed 's/^/pruned /' || true
