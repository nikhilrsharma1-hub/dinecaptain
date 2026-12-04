#!/usr/bin/env bash
# Restores a backup into a database.
#   infra/backup/restore.sh <backup.dump.age|backup.dump.gpg> <target-database> [--replace]
# Needs the PRIVATE key: BACKUP_AGE_IDENTITY=/path/to/key.txt (age) or BACKUP_GPG_IDENTITY=/path/to/private-key.asc (gpg)
# By default the target must not exist. --replace drops it first; replacing the live database also needs
# CONFIRM=<database name>, and the API should be stopped (docker compose stop api) so nothing writes meanwhile.
. "$(dirname "$0")/lib.sh"
need sha256sum
file="${1:-}"; target="${2:-}"; replace="${3:-}"
[ -f "$file" ] && [ -n "$target" ] || die "usage: restore.sh <backup.dump.age> <target-database> [--replace]"
[[ "$target" =~ ^[a-z_][a-z0-9_]{0,62}$ ]] || die "target database name must be lowercase letters, digits and _"
case "$file" in
  *.gpg) need gpg; [ -f "${BACKUP_GPG_IDENTITY:-}" ] || die "set BACKUP_GPG_IDENTITY to the private key file"
    decrypt() { local home; home=$(mktemp -d); gpg --homedir "$home" --batch --quiet --import "$BACKUP_GPG_IDENTITY" \
      && gpg --homedir "$home" --batch --quiet --pinentry-mode loopback --passphrase "" --decrypt "$file"; local rc=$?; rm -rf "$home"; return $rc; } ;;
  *) need age; [ -f "${BACKUP_AGE_IDENTITY:-}" ] || die "set BACKUP_AGE_IDENTITY to the private key file"
    decrypt() { age -d -i "$BACKUP_AGE_IDENTITY" "$file"; } ;;
esac
if [ -f "$file.sha256" ]; then
  ( cd "$(dirname "$file")" && sha256sum -c --quiet "$(basename "$file").sha256" ) || die "checksum does not match: the backup file is damaged"
fi

exists=$(sql postgres "select count(*) from pg_database where datname = '$target'")
if [ "$exists" != "0" ]; then
  [ "$replace" = "--replace" ] || die "database $target already exists (pass --replace to overwrite it)"
  if [ "$target" = "$DB_NAME" ] && [ "${CONFIRM:-}" != "$DB_NAME" ]; then
    die "refusing to replace the live database. Stop the API, then run again with CONFIRM=$DB_NAME"
  fi
  say "dropping $target"
  sql postgres "drop database \"$target\" with (force)" >/dev/null
fi
sql postgres "create database \"$target\"" >/dev/null
say "restoring $(basename "$file") into $target"
set -o pipefail
decrypt | pg pg_restore "$target" --no-owner --exit-on-error
say "restored into $target"
