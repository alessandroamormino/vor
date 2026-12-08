"""Owned Postgres job queue. Every statement is text() with bind parameters; never interpolate."""

import json
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

STATUSES = ("queued", "running", "succeeded", "dead")
ERROR_MAX = 2000

# fail() and reap() share this SET clause so backoff and dead logic cannot diverge.
# attempts is counted at claim, so a crash loop still reaches 'dead'.
# dedupe_key: a follow-up with the same key may already be queued while this job ran (see the
# jobs_dedupe index). Requeueing under the same key would violate that index, so the returning
# job sheds its key; the queued twin already covers any change that arrived meanwhile. Two expired
# twins reaped in one statement see neither as queued, so the higher id sheds its key.
_RESCHEDULE_SET = """
    dedupe_key = CASE WHEN dedupe_key IS NOT NULL AND EXISTS (
        SELECT 1 FROM jobs twin
        WHERE twin.tenant_id = jobs.tenant_id AND twin.queue = jobs.queue
          AND twin.dedupe_key = jobs.dedupe_key
          AND (twin.status = 'queued'
               OR (twin.status = 'running' AND twin.locked_until < now() AND twin.id < jobs.id))
      ) THEN NULL ELSE dedupe_key END,
    status = CASE WHEN attempts >= max_attempts THEN 'dead' ELSE 'queued' END,
    run_at = now() + make_interval(
        secs => LEAST(300, 5 * power(2, attempts - 1)) * (0.5 + random())),
    locked_by = NULL,
    locked_until = NULL,
    last_error = :error,
    finished_at = CASE WHEN attempts >= max_attempts THEN now() END
"""


@dataclass(frozen=True)
class Job:
    id: int
    tenant_id: UUID
    kind: str
    payload: dict[str, Any]
    attempts: int
    max_attempts: int


def _load(value: Any) -> dict[str, Any]:
    loaded = json.loads(value) if isinstance(value, str) else value
    return dict(loaded or {})


async def enqueue(
    conn: AsyncConnection,
    *,
    tenant_id: UUID,
    kind: str,
    payload: dict[str, Any] | None = None,
    queue: str = "default",
    dedupe_key: str | None = None,
    max_attempts: int = 5,
) -> int | None:
    """Insert in the caller's transaction. Returns None when deduplicated against a queued job."""
    row = (
        await conn.execute(
            text(
                """
                INSERT INTO jobs (tenant_id, queue, kind, payload, dedupe_key, max_attempts)
                VALUES (:tenant, :queue, :kind, CAST(:payload AS jsonb), :dedupe, :max_attempts)
                ON CONFLICT (tenant_id, queue, dedupe_key)
                  WHERE dedupe_key IS NOT NULL AND status = 'queued' DO NOTHING
                RETURNING id
                """
            ),
            {
                "tenant": tenant_id,
                "queue": queue,
                "kind": kind,
                "payload": json.dumps(payload or {}),
                "dedupe": dedupe_key,
                "max_attempts": max_attempts,
            },
        )
    ).first()
    if row is None:
        return None
    # Delivered on commit of the caller's transaction.
    await conn.execute(text("SELECT pg_notify('vor_jobs', :queue)"), {"queue": queue})
    job_id: int = row[0]
    return job_id


async def claim(
    engine: AsyncEngine,
    *,
    worker_id: str,
    queues: tuple[str, ...] = ("default",),
    limit: int = 1,
    lease_seconds: float = 30,
) -> list[Job]:
    async with engine.begin() as conn:
        rows = (
            await conn.execute(
                text(
                    """
                    WITH c AS (
                      SELECT id FROM jobs
                      WHERE status = 'queued' AND queue = ANY(CAST(:queues AS text[]))
                        AND run_at <= now()
                      ORDER BY priority DESC, run_at, id
                      FOR UPDATE SKIP LOCKED
                      LIMIT :limit
                    )
                    UPDATE jobs j SET
                      status = 'running',
                      attempts = attempts + 1,
                      locked_by = :worker,
                      locked_until = now() + make_interval(secs => CAST(:lease AS double precision))
                    FROM c WHERE j.id = c.id
                    RETURNING j.id, j.tenant_id, j.kind, j.payload, j.attempts, j.max_attempts
                    """
                ),
                {
                    "queues": list(queues),
                    "limit": limit,
                    "worker": worker_id,
                    "lease": lease_seconds,
                },
            )
        ).all()
    # Order within one batch is unspecified; claim order holds across calls (limit=1).
    return [Job(r[0], r[1], r[2], _load(r[3]), r[4], r[5]) for r in rows]


async def complete(
    engine: AsyncEngine,
    job_id: int,
    worker_id: str,
    attempts: int,
    result: dict[str, Any] | None = None,
) -> bool:
    """Fenced on locked_by and attempts: a worker that lost its lease changes nothing."""
    async with engine.begin() as conn:
        res = await conn.execute(
            text(
                """
                UPDATE jobs SET status = 'succeeded', finished_at = now(),
                  result = CAST(:result AS jsonb), locked_by = NULL, locked_until = NULL
                WHERE id = :id AND locked_by = :worker AND attempts = :attempts
                  AND status = 'running'
                """
            ),
            {
                "id": job_id,
                "worker": worker_id,
                "attempts": attempts,
                "result": None if result is None else json.dumps(result),
            },
        )
    return res.rowcount == 1


async def fail(
    engine: AsyncEngine, job_id: int, worker_id: str, attempts: int, error: str
) -> str | None:
    """Fenced. Returns the new status ('queued' or 'dead'), or None when the lease was lost."""
    async with engine.begin() as conn:
        row = (
            await conn.execute(
                text(
                    f"UPDATE jobs SET {_RESCHEDULE_SET} "  # constant fragment, no values
                    "WHERE id = :id AND locked_by = :worker AND attempts = :attempts "
                    "AND status = 'running' RETURNING status"
                ),
                {
                    "id": job_id,
                    "worker": worker_id,
                    "attempts": attempts,
                    "error": error[:ERROR_MAX],
                },
            )
        ).first()
    return None if row is None else str(row[0])


async def heartbeat(
    engine: AsyncEngine, job_id: int, worker_id: str, attempts: int, lease_seconds: float
) -> bool:
    """Extend the lease. False means the lease was lost and the handler must stop."""
    async with engine.begin() as conn:
        res = await conn.execute(
            text(
                """
                UPDATE jobs SET locked_until = now() + make_interval(
                  secs => CAST(:lease AS double precision))
                WHERE id = :id AND locked_by = :worker AND attempts = :attempts
                  AND status = 'running'
                """
            ),
            {"id": job_id, "worker": worker_id, "attempts": attempts, "lease": lease_seconds},
        )
    return res.rowcount == 1


async def reap(engine: AsyncEngine) -> int:
    """Reschedule (or kill) running jobs whose lease expired. Safe to call from every worker."""
    async with engine.begin() as conn:
        res = await conn.execute(
            text(
                f"UPDATE jobs SET {_RESCHEDULE_SET} WHERE id IN ("  # constant fragment, no values
                "SELECT id FROM jobs WHERE status = 'running' AND locked_until < now() "
                "FOR UPDATE SKIP LOCKED)"
            ),
            {"error": "lease expired"},
        )
    return int(res.rowcount)


async def stats(engine: AsyncEngine) -> dict[str, int]:
    async with engine.connect() as conn:
        rows = (await conn.execute(text("SELECT status, count(*) FROM jobs GROUP BY status"))).all()
    out = dict.fromkeys(STATUSES, 0)
    out.update({str(s): int(n) for s, n in rows})
    return out
