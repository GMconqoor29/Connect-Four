#!/usr/bin/env bash
# Run as root in Ubuntu WSL. Creates only the local user's DB role and project DB.
set -euo pipefail
cd "$(dirname "$0")/.."
service postgresql start
db_user="${SUDO_USER:-ndhoang2005}"
if ! runuser -u postgres -- psql -tAc "SELECT rolname FROM pg_roles" | grep -Fxq "$db_user"; then
    runuser -u postgres -- createuser --createdb "$db_user"
fi
if ! runuser -u postgres -- psql -tAc "SELECT datname FROM pg_database" | grep -Fxq connect_four; then
    runuser -u postgres -- createdb -O "$db_user" connect_four
fi
runuser -u "$db_user" -- psql -X -v ON_ERROR_STOP=1 -d connect_four -f database/schema.sql
printf 'PostgreSQL ready. Local peer authentication: %s / connect_four\n' "$db_user"
