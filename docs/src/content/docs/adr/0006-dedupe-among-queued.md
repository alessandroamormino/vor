---
title: "0006: queue dedupe applies among queued jobs only"
---

## Status

Accepted, 2026-12-07.

## Context

Enqueue is idempotent through a `dedupe_key`: enqueuing the same key twice must not create two jobs.
The architecture notes proposed a partial unique index over `queued` and `running` rows. Consider a
document that changes while its ingest job is already running. The running job read the old content. If
the new enqueue is dropped because a `running` row exists, the change is lost until some later,
unrelated trigger.

## Decision

The unique index is `(tenant_id, queue, dedupe_key) WHERE dedupe_key IS NOT NULL AND status = 'queued'`.
Enqueue uses `ON CONFLICT ... DO NOTHING` against that predicate. A job that arrives while another with
the same key is running is accepted as a follow-up run; a job that arrives while another is still
waiting is coalesced into it.

## Consequences

- No update is lost: the worst case is one extra run after a long-running one.
- Handlers must be idempotent and must tolerate two runs for the same key in sequence (never in
  parallel for the same lease).
- Burst enqueues still collapse: 100 enqueues over 10 keys leave 10 rows.
