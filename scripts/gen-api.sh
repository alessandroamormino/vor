#!/usr/bin/env bash
# Regenerate openapi.json + clients/ts/src/schema.d.ts, or (--check) fail on drift.
set -euo pipefail
cd "$(dirname "$0")/.."

if [[ "${1:-}" == "--check" ]]; then
  tmp=$(mktemp -d)
  trap 'rm -rf "$tmp"' EXIT
  uv run vor openapi --out "$tmp/openapi.json"
  clients/ts/node_modules/.bin/openapi-typescript "$tmp/openapi.json" -o "$tmp/schema.d.ts" >/dev/null
  if cmp -s "$tmp/openapi.json" openapi.json && cmp -s "$tmp/schema.d.ts" clients/ts/src/schema.d.ts; then
    exit 0
  fi
  echo "OpenAPI drift: run scripts/gen-api.sh" >&2
  exit 1
fi

uv run vor openapi --out openapi.json
npm --prefix clients/ts run generate
