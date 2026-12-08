#!/usr/bin/env bash
# Walking-skeleton acceptance: migrate -> health at head -> noop job drained -> SPA served.
# Usage: scripts/smoke.sh lite|standard   (env: SMOKE_PORT, default 8000)
set -euo pipefail

variant="${1:-}"
case "$variant" in lite | standard) ;; *) echo "usage: $0 lite|standard" >&2; exit 2 ;; esac

cd "$(dirname "$0")/.."
file="deploy/compose.$variant.yaml"
svc=vor
[ "$variant" = standard ] && svc=api

POSTGRES_PASSWORD=$(openssl rand -hex 16)
VOR_OWNER_PASSWORD=$(openssl rand -hex 16)
VOR_APP_PASSWORD=$(openssl rand -hex 16)
export POSTGRES_PASSWORD VOR_OWNER_PASSWORD VOR_APP_PASSWORD
export COMPOSE_PROJECT_NAME="vor-smoke-$variant"
export VOR_HTTP_PORT="${SMOKE_PORT:-8000}"
base="http://127.0.0.1:$VOR_HTTP_PORT"

dc() { docker compose -f "$file" "$@"; }
cleanup() { dc down -v --remove-orphans >/dev/null 2>&1 || true; }
trap cleanup EXIT
fail() { echo "SMOKE FAIL: $*" >&2; dc logs --tail 100 >&2 || true; exit 1; }

# poll SECONDS DESCRIPTION CMD...: retry CMD once a second until it succeeds.
poll() {
  local deadline=$((SECONDS + $1)) what=$2
  shift 2
  until "$@" >/dev/null 2>&1; do
    [ "$SECONDS" -lt "$deadline" ] || fail "timeout waiting for $what"
    sleep 1
  done
}

health_ok() { curl -fsS "$base/v1/health" | python3 -c 'import json,sys; sys.exit(json.load(sys.stdin)["status"] != "ok")'; }
jobs_done() { dc exec -T "$svc" vor jobs stats | python3 -c 'import json,sys; sys.exit(json.load(sys.stdin).get("succeeded", 0) < 1)'; }

dc up -d --build
poll 120 "/v1/health to report ok" health_ok

code=$(dc ps -a --format '{{.ExitCode}}' migrate)
[ "$code" = 0 ] || fail "migrate exited with $code"

head=$(dc exec -T "$svc" python -c 'from vor.db.migrate import head_revision; print(head_revision())')
rev=$(curl -fsS "$base/v1/health" | python3 -c 'import json,sys; print(json.load(sys.stdin)["schema_revision"])')
[ "$rev" = "$head" ] || fail "schema_revision $rev != head $head"

dc exec -T "$svc" vor jobs enqueue noop >/dev/null
poll 60 "the noop job to succeed" jobs_done

for path in / /spaces/x; do
  curl -fsS "$base$path" | grep -q data-vor-shell || fail "SPA marker missing at $path"
done

echo "SMOKE OK $variant"
