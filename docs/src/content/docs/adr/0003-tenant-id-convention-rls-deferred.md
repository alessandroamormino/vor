---
title: "0003: tenant_id convention, ACL role vocabulary, RLS deferred"
---

## Status

Accepted, 2026-12-07.

## Context

vor is single-organisation in practice but multi-tenant by design, and a cross-tenant leak is the
failure the product exists to prevent. Row-level security (RLS) would help, but it interacts with the
cross-tenant job claim (workers claim across tenants) and needs a `SET LOCAL` tenant helper in every
transaction, which only makes sense once the access scope exists (Phase 2).

ROADMAP Phase 1 requires ACL tables shaped for inherited permissions, and the schema must already carry
external principals and the native/inherited origin. ACL-01 names the roles of a space and of the
organisation.

## Decision

**Convention.** Every table has `tenant_id uuid NOT NULL`, primary keys are `(tenant_id, id)`, and every
foreign key between tenant tables is composite and includes `tenant_id`. Postgres then rejects a
cross-tenant reference structurally. A test introspects `pg_catalog` after `upgrade head`: any table
without `tenant_id` must be on a small allow-list (`tenants`, `alembic_version`), and any foreign key
between tenant tables that omits `tenant_id` fails. The allow-list is a reviewed diff, and a meta-test
proves the check is not vacuous.

**RLS is deferred to Phase 2.** Phase 1 ships the two roles (`vor_owner` owns objects, `vor_app` has DML
only), grants, and the convention above. Policies and the tenant-transaction helper land with the
access scope.

**Role vocabulary (ACL-01).** `space_members.role` takes exactly `space-owner`, `member` and `viewer`;
a CHECK rejects anything else, including `admin`. The organisation-level `admin` role belongs to the user
account that Phase 2 creates. No `users` table exists in Phase 1.

**`documents` and `document_acl_entries` exist in Phase 1, minimal.** Criterion 4 needs ACL tables that
carry the native/inherited origin, and an origin needs a protected object to hang on. The alternative, a
generic `acl_entries(resource_type, resource_id, ...)` table so that `documents` could wait for Phase 3,
was rejected: a polymorphic key cannot carry the composite `(tenant_id, ...)` foreign key, so the
cross-tenant guarantee and the `ON DELETE CASCADE` that ING-07 relies on would be lost, and the
one-space-per-document rule (SPC-03) would no longer be structural.

Scope limit: Phase 1 creates only the identity and ACL columns of `documents`. Content columns, chunks,
ingest state and deletion of derived data (ING-07) are Phase 3 expand migrations. No Phase 1 code path
writes a document; only tests do.

## Consequences

- A new table without `tenant_id` fails CI until it is allow-listed in a visible diff.
- Until Phase 2, tenant isolation rests on composite keys and application discipline, not on RLS.
- Phase 3 adds document columns by expand migration without touching the ACL shape.
