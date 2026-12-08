---
title: Local development
description: Set up the toolchain, run the dev database, tests, drift gate and smoke test.
---

## Prerequisites

Docker (with Compose), [uv](https://docs.astral.sh/uv/) and Node 24.

## Backend

```sh
uv sync
docker compose -f deploy/compose.dev.yaml up -d --build --wait
```

The dev database listens on `127.0.0.1:5432` with fixed throwaway passwords. To run against PostgreSQL 19
instead, prefix both the build and the test run with `PG_MAJOR=19`:

```sh
PG_MAJOR=19 docker compose -f deploy/compose.dev.yaml up -d --build --wait
```

Run the tests. Integration tests create throwaway databases and skip when the variable is unset:

```sh
export VOR_TEST_DATABASE_URL=postgresql+asyncpg://postgres:postgres@localhost:5432/postgres
uv run pytest
```

Run the roles by hand. The owner URL applies migrations; the app URL runs the stack:

```sh
export VOR_DATABASE_URL=postgresql+asyncpg://vor_owner:vor_owner_dev@localhost:5432/vor
uv run vor migrate
export VOR_DATABASE_URL=postgresql+asyncpg://vor_app:vor_app_dev@localhost:5432/vor
uv run vor all
```

## Web and client

```sh
npm ci --prefix clients/ts
npm --prefix clients/ts run build
npm ci --prefix web
npm --prefix web run dev
```

The Vite dev server proxies `/v1` to the API on port 8000.

## OpenAPI contract

After any API change regenerate the spec and the client types, and commit the result:

```sh
scripts/gen-api.sh
```

CI runs the drift gate, which you can run yourself:

```sh
scripts/gen-api.sh --check
```

## Writing a migration

Copy the latest file in `src/vor/db/migrations/versions/`, bump `revision` and `down_revision`, write the
SQL, and keep `downgrade()` raising. Then check that upgrading from the base commit gives the same schema
as a fresh database ([ADR 0007](../../adr/0007-forward-only-migrations/)):

```sh
MIGRATION_BASE_REF=origin/main scripts/migration-upgrade-check.sh
```

## Smoke test

Builds the image, starts the stack, and checks migration, health, a `noop` job and the SPA:

```sh
scripts/smoke.sh lite
```

## Docs

```sh
npm ci --prefix docs
npm --prefix docs run dev
```
