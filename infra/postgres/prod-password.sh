#!/bin/sh
# Runs once, when the production database is first created: gives the application role its real password.
set -eu
: "${DC_APP_PASSWORD:?DC_APP_PASSWORD is required}"
psql -v ON_ERROR_STOP=1 -U postgres -d postgres -v pw="$DC_APP_PASSWORD" <<'SQL'
alter role dc_app password :'pw';
SQL
