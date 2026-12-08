---
title: Architecture
description: Components, directory layout, data conventions, job queue and configuration layers.
---

This page describes the Phase 1 foundation. The decisions behind it are recorded as ADRs in the sidebar.

## Components

```text
 browser ──► vor (api role) ──► vor-postgres
              │  serves the SPA            ▲
              │  GET /v1/...               │
 vor (worker role) ── claims jobs ─────────┘
 vor (migrate role) ── applies migrations ─┘
```

- **vor-postgres**: PostgreSQL 18 with pgvector, pg_textsearch (preloaded), pg_trgm and unaccent. It is
  the only datastore ([ADR 0002](../../adr/0002-vor-postgres-image/)).
- **The `vor` image** runs in roles: `migrate`, `api`, `worker`, `all`, `jobs`, `openapi` and
  `effective-config` ([ADR 0008](../../adr/0008-one-image-in-roles/)). `all` runs the API and the worker in one
  process. The Lite compose file uses `migrate` then `all`; the Standard one splits `api` and `worker`.
- **The SPA** (`web/`, SvelteKit static build) is served by the API; there is no Node at runtime.
- **`@vor/client`** (`clients/ts/`) is the typed API client generated from `openapi.json`. The SPA talks
  to the API only through it.

## Directory layout

| Path | Contents |
|---|---|
| `src/vor/{core,db,api,jobs}` | backend, one folder per domain |
| `src/vor/db/migrations` | Alembic migrations, shipped inside the package |
| `postgres/` | the `vor-postgres` image |
| `deploy/` | compose files: `compose.dev.yaml`, `compose.lite.yaml`, `compose.standard.yaml` |
| `web/`, `clients/ts/` | SPA and generated client |
| `docs/` | this site |
| `scripts/` | smoke test, API generation, migration upgrade check |
| `tests/{unit,integration,repo}` | tests; `repo` checks repository policy |

## Data and tenancy conventions

- Every tenant-scoped table has `tenant_id uuid NOT NULL`, primary keys that start with `tenant_id`, and
  composite foreign keys on `(tenant_id, ...)`. A CI introspection test enforces it
  ([ADR 0003](../../adr/0003-tenant-id-convention-rls-deferred/)).
- Two database roles: `vor_owner` runs migrations and owns the objects; `vor_app` has data access only,
  and `audit_log` is append-only for it. The superuser exists only during initdb.
- Space memberships use the roles `space-owner`, `member` and `viewer`.
- Migrations are raw SQL, forward-only (`downgrade()` raises) and append-only once the first release tag
  exists ([ADR 0007](../../adr/0007-forward-only-migrations/)).
- The API contract lives under `/v1/...`; `openapi.json` is committed and checked for drift.

## Job queue

An owned `jobs` table, claimed with `FOR UPDATE SKIP LOCKED`
([ADR 0001](../../adr/0001-asyncpg-and-owned-queue/)).

`queued` → `running` → `succeeded`, or after the maximum number of attempts → `dead`. A running job holds
a lease that the worker renews with heartbeats; a reaper returns jobs with expired leases to `queued`,
and completion is fenced so a stale worker cannot overwrite a newer attempt. Failed attempts retry with
backoff. Deduplication applies among queued jobs only
([ADR 0006](../../adr/0006-dedupe-among-queued/)). LISTEN/NOTIFY wakes workers, with polling as a fallback,
and jobs are enqueued in the same transaction as the caller's data.

## Configuration layers

Deployment settings (`VOR_*` environment variables) go through pydantic-settings. Tunable settings
resolve through layers, each overriding the previous one:

`default` < `profile` (TOML) < `env` < `org` (`settings` table) < `space` (`spaces.settings`)

Every resolved value carries its provenance. The resolver is exposed only through the CLI,
`vor effective-config`; there is no HTTP endpoint for it.

## Deliberately absent until Phase 2

- Authentication, sessions and access scopes. The only HTTP surface is `GET /v1/health` plus the static
  SPA, and the app port binds to loopback by default.
- Row-level security. Tenant isolation is by convention until then.
- The organisation-level `admin` role, which arrives with user accounts.
