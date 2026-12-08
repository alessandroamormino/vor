import asyncio
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from tests.conftest import MakeDatabase
from vor.core.db import default_tenant_id
from vor.db.migrate import upgrade
from vor.jobs import queue as q
from vor.jobs.queue import Job, claim, complete, enqueue, fail
from vor.jobs.worker import Worker

# Queue tests commit for real (no rollback fixtures): they race connections and kill processes.


@pytest.fixture(scope="module")
async def db_url(make_database: MakeDatabase) -> str:
    url = await make_database()
    await asyncio.to_thread(upgrade, url)
    return url


@pytest.fixture(scope="module")
async def engine(db_url: str) -> AsyncIterator[AsyncEngine]:
    eng = create_async_engine(db_url, pool_size=10)
    yield eng
    await eng.dispose()


@pytest.fixture(scope="module")
async def tenant(engine: AsyncEngine) -> UUID:
    async with engine.connect() as conn:
        return await default_tenant_id(conn)


@pytest.fixture(autouse=True)
async def _clean(engine: AsyncEngine) -> None:
    async with engine.begin() as conn:
        await conn.execute(text("TRUNCATE jobs"))


async def put(engine: AsyncEngine, tenant: UUID, kind: str = "noop", **cols: Any) -> int:
    """Insert a job row directly, so tests control status, priority, locks."""
    names = ["tenant_id", "kind", *cols]
    values = ", ".join(":" + n for n in names)
    sql = f"INSERT INTO jobs ({', '.join(names)}) VALUES ({values}) RETURNING id"
    async with engine.begin() as conn:
        row = (await conn.execute(text(sql), {"tenant_id": tenant, "kind": kind, **cols})).one()
    job_id: int = row[0]
    return job_id


async def row(engine: AsyncEngine, job_id: int) -> Any:
    async with engine.connect() as conn:
        return (
            (
                await conn.execute(
                    text(
                        "SELECT *, EXTRACT(EPOCH FROM run_at - now()) AS run_in"
                        " FROM jobs WHERE id = :id"
                    ),
                    {"id": job_id},
                )
            )
            .one()
            ._mapping
        )


async def test_claim_once_under_concurrency(engine: AsyncEngine, tenant: UUID) -> None:
    for _ in range(10):
        await put(engine, tenant)
    batches = await asyncio.gather(*(claim(engine, worker_id=f"w{i}", limit=2) for i in range(8)))
    ids = [j.id for b in batches for j in b]
    assert len(ids) == len(set(ids)) <= 10
    while more := await claim(engine, worker_id="drain", limit=2):
        ids += [j.id for j in more]
    assert len(ids) == len(set(ids)) == 10


async def test_empty_queue(engine: AsyncEngine) -> None:
    assert await claim(engine, worker_id="w") == []
    assert await Worker(engine, worker_id="w").run_once() == 0


async def test_claim_order_priority_then_run_at_then_id(engine: AsyncEngine, tenant: UUID) -> None:
    when = datetime(2020, 1, 1, tzinfo=UTC)
    a = await put(engine, tenant, priority=0, run_at=when)
    b = await put(engine, tenant, priority=5, run_at=when)
    c = await put(engine, tenant, priority=0, run_at=when)
    order = [(await claim(engine, worker_id="w"))[0].id for _ in range(3)]
    assert order == [b, a, c]


async def test_dedupe_applies_to_queued_jobs_only(engine: AsyncEngine, tenant: UUID) -> None:
    async def add() -> int | None:
        async with engine.begin() as conn:
            return await enqueue(conn, tenant_id=tenant, kind="noop", dedupe_key="k")

    first = await add()
    assert first is not None
    assert await add() is None
    async with engine.connect() as conn:
        assert (await conn.execute(text("SELECT count(*) FROM jobs"))).scalar_one() == 1
    assert [j.id for j in await claim(engine, worker_id="w")] == [first]
    second = await add()
    assert second is not None and second != first
    async with engine.connect() as conn:
        assert (await conn.execute(text("SELECT count(*) FROM jobs"))).scalar_one() == 2


async def boom(job: Job) -> None:
    raise ValueError("boom")


async def test_failing_handler_backs_off_then_dies(engine: AsyncEngine, tenant: UUID) -> None:
    worker = Worker(engine, worker_id="w", handlers={"boom": boom})
    retry = await put(engine, tenant, "boom", max_attempts=3)
    assert await worker.run_once() == 1
    r = await row(engine, retry)
    assert (r["status"], r["attempts"]) == ("queued", 1)
    assert r["last_error"].startswith("ValueError: boom")
    assert r["locked_by"] is None
    assert 2.0 <= r["run_in"] <= 7.5  # 5 s base * jitter (0.5..1.5), minus elapsed time

    dead = await put(engine, tenant, "boom", max_attempts=1)
    assert await worker.run_once() == 1
    d = await row(engine, dead)
    assert d["status"] == "dead" and d["finished_at"] is not None


async def test_unknown_kind_fails_the_job(engine: AsyncEngine, tenant: UUID) -> None:
    job_id = await put(engine, tenant, "nope", max_attempts=1)
    await Worker(engine, worker_id="w").run_once()
    r = await row(engine, job_id)
    assert r["last_error"] == "unknown job kind: nope"
    assert r["status"] == "dead"


async def test_completion_and_failure_are_fenced(engine: AsyncEngine, tenant: UUID) -> None:
    job_id = await put(engine, tenant)
    [job] = await claim(engine, worker_id="w1")
    assert job.id == job_id
    assert await complete(engine, job_id, "other-worker") is False
    assert await fail(engine, job_id, "other-worker", "x") is None
    r = await row(engine, job_id)
    assert (r["status"], r["locked_by"]) == ("running", "w1")


async def test_reaper_requeues_or_kills_expired_leases(engine: AsyncEngine, tenant: UUID) -> None:
    expired = "now() - interval '1 minute'"
    async with engine.begin() as conn:
        ids = []
        for attempts in (1, 3):
            ids.append(
                (
                    await conn.execute(
                        text(
                            "INSERT INTO jobs (tenant_id, kind, status, attempts, max_attempts,"
                            f" locked_by, locked_until) VALUES (:t, 'noop', 'running', {attempts},"
                            f" 3, 'dead-worker', {expired}) RETURNING id"
                        ),
                        {"t": tenant},
                    )
                ).scalar_one()
            )
    assert await q.reap(engine) == 2  # type: ignore[attr-defined]
    retried, died = (await row(engine, i) for i in ids)
    assert (retried["status"], retried["locked_by"]) == ("queued", None)
    assert retried["last_error"] == "lease expired"
    assert died["status"] == "dead" and died["finished_at"] is not None


async def test_heartbeat_extends_only_the_owners_lease(engine: AsyncEngine, tenant: UUID) -> None:
    job_id = await put(engine, tenant)
    await claim(engine, worker_id="w1", lease_seconds=1)
    assert await q.heartbeat(engine, job_id, "w1", 60) is True  # type: ignore[attr-defined]
    assert await q.heartbeat(engine, job_id, "other", 60) is False  # type: ignore[attr-defined]


async def test_lost_lease_cancels_the_handler(engine: AsyncEngine, tenant: UUID) -> None:
    cancelled = asyncio.Event()

    async def slow(job: Job) -> None:
        try:
            await asyncio.sleep(30)
        except asyncio.CancelledError:
            cancelled.set()
            raise

    job_id = await put(engine, tenant, "slow")
    worker = Worker(engine, worker_id="w1", handlers={"slow": slow}, lease_seconds=1.5)
    run = asyncio.create_task(worker.run_once())
    await asyncio.sleep(0.3)
    async with engine.begin() as conn:
        await conn.execute(
            text("UPDATE jobs SET locked_by = 'thief' WHERE id = :id"), {"id": job_id}
        )
    await asyncio.wait_for(cancelled.wait(), 2)
    assert await asyncio.wait_for(run, 2) == 1
    r = await row(engine, job_id)
    assert (r["status"], r["locked_by"]) == ("running", "thief")
