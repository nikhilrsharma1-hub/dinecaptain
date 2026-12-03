#!/usr/bin/env bash
# Takes one encrypted backup of the database. Safe to run while the restaurant is open.
#   infra/backup/backup.sh
# Encrypts with the PUBLIC key in BACKUP_AGE_RECIPIENT, so this server can make backups but cannot read them.
. "$(dirname "$0")/lib.sh"
need age; need sha256sum
[ -n "${BACKUP_AGE_RECIPIENT:-}" ] || die "BACKUP_AGE_RECIPIENT is not set (an age public key, starts with age1)"
umask 077
mkdir -p "$BACKUP_DIR"
name="$DB_NAME-$(date -u +%Y%m%dT%H%M%SZ).dump.age"
tmp="$BACKUP_DIR/.$name.partial"
trap 'rm -f "$tmp"' EXIT

say "backing up $DB_NAME"
pg pg_dump "$DB_NAME" --format=custom --no-owner | age -r "$BACKUP_AGE_RECIPIENT" -o "$tmp"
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
find "$BACKUP_DIR" -maxdepth 1 -name "$DB_NAME-*.dump.age*" -mtime "+$BACKUP_KEEP_DAYS" -print -delete | sed 's/^/pruned /' || true
