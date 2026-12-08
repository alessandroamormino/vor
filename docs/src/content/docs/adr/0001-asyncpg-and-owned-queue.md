---
title: "0001: asyncpg and an owned SKIP LOCKED queue"
---

## Status

Accepted, 2026-12-07.

## Context

vor must stay resellable, so every runtime dependency needs a permissive licence. The obvious Postgres
driver for Python, psycopg 3, is LGPL-3.0. That is not AGPL, but it is not on the permissive allow-list
either. Procrastinate, the best off-the-shelf Postgres job queue, hard-depends on psycopg, and the PGMQ
client does too. Redis (with Celery, RQ or arq) would be a second datastore, which the project
constraints forbid: Postgres is the only database.

Ingest needs a queue whose enqueue is transactional with the data that caused it (insert a document and
its parse job atomically), so a queue living in the same database is the right shape anyway.

## Decision

- The database driver is asyncpg (Apache-2.0), used directly and through SQLAlchemy Core.
- The job queue is owned code: one `jobs` table, claimed with `SELECT ... FOR UPDATE SKIP LOCKED`,
  woken by `LISTEN/NOTIFY` with a polling fallback, leases kept alive by a heartbeat, completion fenced
  by `locked_by`, a reaper requeueing expired leases, and exponential backoff with jitter.
- Retries count `attempts` at claim time, so a crash-looping job reaches `dead` instead of cycling.
- No transaction is held while a handler runs.
- Procrastinate stays the documented fallback if the LGPL policy is ever relaxed.

## Consequences

- About 300 lines of queue code to own and test, in exchange for no LGPL dependency and a transactional
  enqueue.
- Workers need a dedicated, non-pooled connection for `LISTEN`; transaction-mode pgbouncer in front of
  the worker would silently stop notifications, so the poll fallback is mandatory.
- Anything that wants a different driver (for example a tool that only speaks psycopg) is not usable in
  the runtime closure and must be rejected by the licence gate (see ADR 0004).
