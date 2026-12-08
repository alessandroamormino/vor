#!/usr/bin/env bash
# Upgrade check (ADR 0007): migrate a database with the migrations of a base ref, upgrade it with the
# current ones, and compare its schema with a freshly migrated database.
#
# Usage: scripts/migration-upgrade-check.sh [--policy-only]
# Env:   MIGRATION_BASE_REF  commit to start from (CI: PR base or previous main head); when unset the
#                            latest v* tag is used, and SKIP is printed while no release exists.
#        VOR_DEV_PG_PORT     port of the deploy/compose.dev.yaml postgres (default 5432)
# --policy-only stops after ref selection and the policy line (no Docker, no uv).
set -euo pipefail

cd "$(git rev-parse --show-toplevel)"
VERSIONS=src/vor/db/migrations/versions

# 1. ref selection. CI always sets MIGRATION_BASE_REF, possibly empty or all zeros (first push).
if [ "${MIGRATION_BASE_REF+x}" = x ]; then
  if [ -z "$MIGRATION_BASE_REF" ] || [[ "$MIGRATION_BASE_REF" =~ ^0+$ ]] ||
    ! ref=$(git rev-parse --verify -q "$MIGRATION_BASE_REF^{commit}"); then
    echo "SKIP: base ref not available (${MIGRATION_BASE_REF})"
    exit 0
  fi
elif ! ref=$(git describe --tags --abbrev=0 --match 'v*' 2>/dev/null); then
  echo "SKIP: no previous release"
  exit 0
fi
label=${MIGRATION_BASE_REF:-$ref} # what the operator asked for, for messages
if ! git cat-file -e "$ref:$VERSIONS" 2>/dev/null; then
  echo "SKIP: $label has no migrations"
  exit 0
fi

# 2. policy: before the first v* tag, editing an existing revision is allowed (ADR 0007).
policy=strict
if [ -z "$(git tag -l 'v*')" ] &&
  [ -n "$(git diff --name-only --diff-filter=MDR "$ref" HEAD -- "$VERSIONS")" ]; then
  policy=baseline-editable
fi
echo "policy: $policy"
[ "${1:-}" = "--policy-only" ] && exit 0

# 3. comparison, against the compose.dev postgres.
psql_dev() { docker compose -f deploy/compose.dev.yaml exec -T postgres psql -v ON_ERROR_STOP=1 -q -U postgres "$@"; }
dump() {
  docker compose -f deploy/compose.dev.yaml exec -T postgres \
    pg_dump -U postgres --schema-only --no-owner --no-privileges "$1" |
    { grep -v -e '^\\restrict' -e '^\\unrestrict' -e '^--' || true; }
}
dsn() { echo "postgresql+asyncpg://postgres:postgres@127.0.0.1:${VOR_DEV_PG_PORT:-5432}/$1"; }

tmp=$(mktemp -d)
cleanup() {
  git worktree remove --force "$tmp/base" >/dev/null 2>&1 || true
  git worktree prune
  for db in upg_prev upg_fresh; do
    psql_dev -d postgres -c "DROP DATABASE IF EXISTS $db WITH (FORCE)" >/dev/null 2>&1 || true
  done
  rm -rf "$tmp"
}
trap cleanup EXIT

for db in upg_prev upg_fresh; do
  psql_dev -d postgres -c "DROP DATABASE IF EXISTS $db WITH (FORCE)" -c "CREATE DATABASE $db"
  psql_dev -d "$db" -f /docker-entrypoint-initdb.d/10-extensions.sql >/dev/null
done

git worktree add --detach "$tmp/base" "$ref" >/dev/null 2>&1
VOR_DATABASE_URL=$(dsn upg_prev) uv run --project "$tmp/base" vor migrate
VOR_DATABASE_URL=$(dsn upg_prev) uv run vor migrate
VOR_DATABASE_URL=$(dsn upg_fresh) uv run vor migrate

dump upg_prev >"$tmp/prev.sql"
dump upg_fresh >"$tmp/fresh.sql"
if diff -u "$tmp/prev.sql" "$tmp/fresh.sql"; then
  echo "schema identical after upgrade from $label"
elif [ "$policy" = baseline-editable ]; then
  echo "ALLOWED: $label..HEAD edits existing revisions before the first release (ADR 0007)"
else
  exit 1
fi
