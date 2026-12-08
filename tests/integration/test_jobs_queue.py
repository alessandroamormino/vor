import asyncio
import os
import signal
import sys
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from tests.conftest import ROOT, MakeDatabase
from vor.core.db import default_tenant_id
from vor.db.migrate import upgrade
from vor.jobs import queue as q
from vor.jobs.queue import Job, claim, complete, enqueue, fail
from vor.jobs.worker import HANDLERS, Worker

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


async def test_fail_and_reap_with_a_queued_twin_do_not_raise(
    engine: AsyncEngine, tenant: UUID
) -> None:
    """A running job whose follow-up (same dedupe key) is already queued must still reschedule."""
    for key, lease in (
        ("fail", datetime(2999, 1, 1, tzinfo=UTC)),
        ("reap", datetime(2020, 1, 1, tzinfo=UTC)),
    ):
        job_id = await put(
            engine,
            tenant,
            dedupe_key=key,
            status="running",
            attempts=1,
            locked_by="w1",
            locked_until=lease,
        )
        twin = await put(engine, tenant, dedupe_key=key)
        if key == "fail":
            assert await fail(engine, job_id, "w1", 1, "boom") == "queued"
        else:
            assert await q.reap(engine) == 1
        r = await row(engine, job_id)
        assert (r["status"], r["dedupe_key"]) == ("queued", None)  # sheds its key, keeps retrying
        assert (await row(engine, twin))["dedupe_key"] == key


async def test_reaping_two_expired_twins_in_one_batch(engine: AsyncEngine, tenant: UUID) -> None:
    gone = datetime(2020, 1, 1, tzinfo=UTC)
    ids = [
        await put(
            engine,
            tenant,
            dedupe_key="k",
            status="running",
            attempts=1,
            locked_by="w",
            locked_until=gone,
        )
        for _ in range(2)
    ]
    assert await q.reap(engine) == 2
    keys = [(await row(engine, i))["dedupe_key"] for i in ids]
    assert keys == ["k", None]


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


async def test_unserialisable_result_is_a_recorded_failure(
    engine: AsyncEngine, tenant: UUID
) -> None:
    async def bad(job: Job) -> dict[str, Any]:
        return {"x": object()}

    job_id = await put(engine, tenant, "bad", max_attempts=1)
    await Worker(engine, worker_id="w", handlers={"bad": bad}).run_once()
    r = await row(engine, job_id)
    assert r["status"] == "dead" and r["last_error"].startswith("TypeError")


async def test_a_failing_completion_does_not_break_the_batch(
    engine: AsyncEngine, tenant: UUID, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def broken(*args: Any, **kwargs: Any) -> bool:
        raise ConnectionError("db went away")

    monkeypatch.setattr("vor.jobs.worker.complete", broken)
    ids = [await put(engine, tenant), await put(engine, tenant)]
    assert await Worker(engine, worker_id="w", concurrency=2).run_once() == 2
    assert [(await row(engine, i))["status"] for i in ids] == ["running", "running"]


async def test_a_hung_handler_times_out_into_a_recorded_failure(
    engine: AsyncEngine, tenant: UUID
) -> None:
    async def hang(job: Job) -> None:
        await asyncio.sleep(30)

    job_id = await put(engine, tenant, "hang", max_attempts=1)
    worker = Worker(engine, worker_id="w", handlers={"hang": hang}, max_runtime_seconds=0.2)
    assert await asyncio.wait_for(worker.run_once(), 3) == 1
    r = await row(engine, job_id)
    assert r["status"] == "dead" and r["last_error"].startswith("TimeoutError")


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
    assert await complete(engine, job_id, "other-worker", job.attempts) is False
    assert await fail(engine, job_id, "other-worker", job.attempts, "x") is None
    r = await row(engine, job_id)
    assert (r["status"], r["locked_by"]) == ("running", "w1")


async def test_a_stale_attempt_cannot_touch_the_reclaimed_job(
    engine: AsyncEngine, tenant: UUID
) -> None:
    """Same worker id, later attempt: the first attempt's handler is fenced out."""
    job_id = await put(engine, tenant)
    [first] = await claim(engine, worker_id="w")
    async with engine.begin() as conn:
        await conn.execute(text("UPDATE jobs SET status = 'queued', run_at = now()"))
    [second] = await claim(engine, worker_id="w")
    assert (first.attempts, second.attempts) == (1, 2)
    assert await q.heartbeat(engine, job_id, "w", first.attempts, 60) is False
    assert await fail(engine, job_id, "w", first.attempts, "stale") is None
    assert await complete(engine, job_id, "w", first.attempts) is False
    assert (await row(engine, job_id))["status"] == "running"
    assert await complete(engine, job_id, "w", second.attempts) is True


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
    assert await q.reap(engine) == 2
    retried, died = [await row(engine, i) for i in ids]
    assert (retried["status"], retried["locked_by"]) == ("queued", None)
    assert retried["last_error"] == "lease expired"
    assert died["status"] == "dead" and died["finished_at"] is not None


async def test_heartbeat_extends_only_the_owners_lease(engine: AsyncEngine, tenant: UUID) -> None:
    job_id = await put(engine, tenant)
    [job] = await claim(engine, worker_id="w1", lease_seconds=1)
    assert await q.heartbeat(engine, job_id, "w1", job.attempts, 60) is True
    assert await q.heartbeat(engine, job_id, "other", job.attempts, 60) is False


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


async def wait_for_row(
    engine: AsyncEngine, job_id: int, ok: Callable[[Any], bool], within: float
) -> Any:
    deadline = time.monotonic() + within
    while True:
        r = await row(engine, job_id)
        if ok(r) or time.monotonic() > deadline:
            return r
        await asyncio.sleep(0.05)


async def listening(engine: AsyncEngine) -> bool:
    async with engine.connect() as conn:
        n = (
            await conn.execute(
                text(
                    "SELECT count(*) FROM pg_stat_activity"
                    " WHERE datname = current_database() AND query ILIKE 'LISTEN%'"
                )
            )
        ).scalar_one()
    return bool(n)


async def run_in_background(
    worker: Worker, *, until: Callable[[], Awaitable[bool]] | None = None
) -> tuple[asyncio.Task[None], asyncio.Event]:
    stop = asyncio.Event()
    task = asyncio.create_task(worker.run(stop))
    for _ in range(100):
        if until is None or await until():
            break
        await asyncio.sleep(0.05)
    return task, stop


async def test_notify_wakes_an_idle_worker(engine: AsyncEngine, tenant: UUID) -> None:
    worker = Worker(engine, worker_id="w", poll_seconds=30)
    task, stop = await run_in_background(worker, until=lambda: listening(engine))
    try:
        async with engine.begin() as conn:
            job_id = await enqueue(conn, tenant_id=tenant, kind="noop")
        assert job_id is not None
        r = await wait_for_row(engine, job_id, lambda r: r["status"] == "succeeded", 2)
        assert r["status"] == "succeeded"
    finally:
        stop.set()
        await asyncio.wait_for(task, 2)


async def test_polling_alone_drains_the_queue(engine: AsyncEngine, tenant: UUID) -> None:
    worker = Worker(engine, worker_id="w", poll_seconds=0.2, listen=False)
    task, stop = await run_in_background(worker)
    try:
        job_id = await put(engine, tenant)
        r = await wait_for_row(engine, job_id, lambda r: r["status"] == "succeeded", 2)
        assert r["status"] == "succeeded"
    finally:
        stop.set()
        await asyncio.wait_for(task, 2)


async def test_idle_worker_reaps_on_its_poll_tick(engine: AsyncEngine, tenant: UUID) -> None:
    job_id = await put(
        engine,
        tenant,
        status="running",
        attempts=1,
        locked_by="gone",
        locked_until=datetime(2020, 1, 1, tzinfo=UTC),
    )
    worker = Worker(engine, worker_id="w", poll_seconds=0.2, listen=False)
    task, stop = await run_in_background(worker)
    try:
        r = await wait_for_row(engine, job_id, lambda r: r["status"] == "queued", 2)
        assert (r["status"], r["last_error"]) == ("queued", "lease expired")
    finally:
        stop.set()
        await asyncio.wait_for(task, 2)


async def test_a_slow_job_does_not_hold_back_the_free_slots(
    engine: AsyncEngine, tenant: UUID
) -> None:
    release = asyncio.Event()

    async def slow(job: Job) -> None:
        await release.wait()

    worker = Worker(
        engine,
        worker_id="w",
        handlers={"slow": slow, "noop": HANDLERS["noop"]},
        concurrency=2,
        poll_seconds=0.1,
        listen=False,
    )
    task, stop = await run_in_background(worker)
    try:
        slow_id = await put(engine, tenant, "slow")
        await wait_for_row(engine, slow_id, lambda r: r["status"] == "running", 2)
        quick_id = await put(engine, tenant)
        r = await wait_for_row(engine, quick_id, lambda r: r["status"] == "succeeded", 2)
        assert r["status"] == "succeeded"
        assert (await row(engine, slow_id))["status"] == "running"
    finally:
        release.set()
        stop.set()
        await asyncio.wait_for(task, 5)
    assert (await row(engine, slow_id))["status"] == "succeeded"  # stop drains in-flight jobs


async def test_a_saturated_worker_still_reaps(engine: AsyncEngine, tenant: UUID) -> None:
    release = asyncio.Event()

    async def slow(job: Job) -> None:
        await release.wait()

    gone = await put(
        engine,
        tenant,
        status="running",
        attempts=1,
        locked_by="gone",
        locked_until=datetime(2020, 1, 1, tzinfo=UTC),
    )
    worker = Worker(
        engine,
        worker_id="w",
        handlers={"slow": slow},
        concurrency=1,
        poll_seconds=0.2,
        listen=False,
    )
    task, stop = await run_in_background(worker)
    try:
        busy = await put(engine, tenant, "slow")
        await wait_for_row(engine, busy, lambda r: r["status"] == "running", 2)
        r = await wait_for_row(engine, gone, lambda r: r["last_error"] == "lease expired", 2)
        assert r["last_error"] == "lease expired"
        assert (await row(engine, busy))["status"] == "running"
    finally:
        release.set()
        stop.set()
        await asyncio.wait_for(task, 5)


async def test_two_workers_never_process_a_job_twice(engine: AsyncEngine, tenant: UUID) -> None:
    seen: list[int] = []

    async def count(job: Job) -> None:
        seen.append(job.id)
        await asyncio.sleep(0.01)

    for _ in range(20):
        await put(engine, tenant, "count")
    workers = [
        Worker(engine, worker_id=wid, handlers={"count": count}, poll_seconds=0.1, concurrency=2)
        for wid in ("all-1", "worker-1")
    ]
    started = [await run_in_background(w) for w in workers]
    try:
        for _ in range(100):
            async with engine.connect() as conn:
                done = (
                    await conn.execute(text("SELECT count(*) FROM jobs WHERE status = 'succeeded'"))
                ).scalar_one()
            if done == 20:
                break
            await asyncio.sleep(0.05)
    finally:
        for task, stop in started:
            stop.set()
            await asyncio.wait_for(task, 5)
    assert len(seen) == len(set(seen)) == 20
    assert done == 20


async def test_sigkilled_worker_job_is_recovered(
    engine: AsyncEngine, tenant: UUID, db_url: str
) -> None:
    job_id = await put(engine, tenant, "sleep", max_attempts=3)
    child = await asyncio.create_subprocess_exec(
        sys.executable, str(ROOT / "tests" / "integration" / "worker_child.py"), db_url, "child-1"
    )
    try:
        r = await wait_for_row(
            engine, job_id, lambda r: r["status"] == "running" and r["locked_by"] == "child-1", 10
        )
        assert r["locked_by"] == "child-1"
        os.kill(child.pid, signal.SIGKILL)
        await asyncio.wait_for(child.wait(), 5)

        async def fast(job: Job) -> None:
            return None

        worker = Worker(engine, worker_id="rescuer", handlers={"sleep": fast}, poll_seconds=0.2)
        task, stop = await run_in_background(worker)
        try:
            # lease (2 s) + reaper backoff (2.5-7.5 s) before the job can run again
            r = await wait_for_row(engine, job_id, lambda r: r["status"] == "succeeded", 15)
        finally:
            stop.set()
            await asyncio.wait_for(task, 5)
        assert (r["status"], r["attempts"]) == ("succeeded", 2)
        assert child.returncode == -signal.SIGKILL
    finally:
        if child.returncode is None:
            child.kill()
            await child.wait()


async def test_stop_returns_promptly_when_idle(engine: AsyncEngine) -> None:
    worker = Worker(engine, worker_id="w", poll_seconds=30)
    task, stop = await run_in_background(worker, until=lambda: listening(engine))
    stop.set()
    await asyncio.wait_for(task, 1)
