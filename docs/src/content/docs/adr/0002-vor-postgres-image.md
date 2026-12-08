---
title: "0002: the custom vor-postgres image"
---

## Status

Accepted, 2026-12-07.

## Context

vor needs pgvector (dense vectors, HNSW) and pg_textsearch (BM25) in the same Postgres. Neither
extension is marked trusted, so a non-superuser gets `permission denied to create extension` for both,
while `pg_trgm`, `unaccent` and `pgcrypto` work. pg_textsearch also has to be listed in
`shared_preload_libraries`, and a compose `command:` override must not be able to drop that setting.
pg_textsearch is distributed as release zips (one per PG major and architecture), not through apt.

## Decision

- Ship `vor-postgres`, built from the official `postgres` image: pgvector from the PGDG apt repository,
  pg_textsearch from the upstream release zip.
- The zip is verified by sha256, pinned per PG major and per architecture. An unknown combination fails
  the build naming it. A version bump edits the version ARG plus the four digest ARGs (amd64 and arm64,
  PG 18 and PG 19); Dependabot does not track them.
- Extensions are created by the bootstrap superuser in an init script, never by the migrations' role.
  Migrations only assert that the extensions exist.
- The preload flag is injected by an entrypoint wrapper, so a `command:` override keeps it.
- PG 18 is the default. PG 19 is buildable for amd64 and arm64 and runs as an informational CI leg
  (`test-pg19`) outside `ci-success`. PG 17 is not pinned and does not build.
- amd64 is built on every PR; arm64 is built only in the release matrix.

## Consequences

- A managed Postgres that cannot preload pg_textsearch is not supported by the BM25 path; the native
  full-text fallback stays behind the same retrieval interface.
- Bumping pg_textsearch is a deliberate, reviewed edit of five lines, with the new digests read from the
  release asset metadata and not from a first download.
- Two images (`vor`, `vor-postgres`) are released and signed together.
