---
title: "0007: forward-only migrations and upgrade checks"
---

## Status

Accepted, 2026-12-07.

## Context

Schema changes ship inside images that operators upgrade in place. Downgrades of a database that has
since received data are not safe, and generated downgrade code gives a false sense of reversibility.
Alembic autogenerate also cannot see the objects vor relies on (extensions, `bm25` and `hnsw` indexes,
grants). There is no previous release yet, so a pure "upgrade from the last release" check has nothing
to compare against.

## Decision

- Migrations are forward-only and follow expand/contract: add nullable or defaulted structures first,
  move code and data, remove old structures in a later release.
- Every revision's `downgrade()` raises. There is no `alembic.ini` and no autogenerate; a new revision
  starts as a copy of the latest revision file and is written by hand, with explicit SQL.
- The baseline revision is editable until the first `v*` tag. A tag freezes every revision it contains;
  from then on migrations are append-only.
- CI runs two upgrade checks through `scripts/migration-upgrade-check.sh`. The first upgrades a database
  with the migrations of the latest `v*` tag and then with the current ones, and compares a schema-only
  dump against a fresh database; it prints SKIP until the first release exists. The second does the same
  against a base ref given in `MIGRATION_BASE_REF`, which is the PR base, or the previous `main` head on
  a push, so every PR and push is checked.
- Before the first tag, a diff caused by editing an existing revision is reported as ALLOWED so the
  baseline stays editable. Any other diff fails, and every diff after the first tag fails.
- A stairway test upgrades revision by revision and runs the tenant check after each step.

## Consequences

- Rolling back means restoring a backup and running the older image, never a downgrade.
- Contributors cannot fix a shipped migration; they add a new one.
- The first release tag is a policy event: it turns the baseline immutable.
