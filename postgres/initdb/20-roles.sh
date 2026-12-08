#!/usr/bin/env bash
# Creates the two vor roles. Passwords arrive as psql variables and are never echoed.
set -euo pipefail

for v in VOR_OWNER_PASSWORD VOR_APP_PASSWORD; do
  if [ -z "${!v:-}" ]; then
    echo "20-roles.sh: $v must be set (vor_owner / vor_app need passwords)" >&2
    exit 1
  fi
done

psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" \
  -v owner_pw="$VOR_OWNER_PASSWORD" -v app_pw="$VOR_APP_PASSWORD" -v db="$POSTGRES_DB" <<'SQL'
CREATE ROLE vor_owner LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD :'owner_pw';
CREATE ROLE vor_app LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD :'app_pw';
ALTER DATABASE :"db" OWNER TO vor_owner;
ALTER SCHEMA public OWNER TO vor_owner;
REVOKE ALL ON DATABASE :"db" FROM PUBLIC;
GRANT CONNECT ON DATABASE :"db" TO vor_app;
GRANT USAGE ON SCHEMA public TO vor_app;
SQL
