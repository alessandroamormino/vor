import asyncio
import json
import logging
from collections.abc import Awaitable, Callable, Mapping
from typing import Any

import asyncpg
from sqlalchemy.ext.asyncio import AsyncEngine

from vor.jobs.queue import Job, claim, complete, fail, heartbeat, reap

log = logging.getLogger(__name__)

Handler = Callable[[Job], Awaitable[Mapping[str, Any] | None]]


async def noop(job: Job) -> dict[str, bool]:
    return {"ok": True}


HANDLERS: dict[str, Handler] = {"noop": noop}


class Worker:
    def __init__(
        self,
        engine: AsyncEngine,
        *,
        worker_id: str,
        handlers: Mapping[str, Handler] = HANDLERS,
        queues: tuple[str, ...] = ("default",),
        concurrency: int = 1,
        lease_seconds: float = 30,
        poll_seconds: float = 5.0,
        max_runtime_seconds: float = 3600,
        listen: bool = True,
    ) -> None:
        self.engine = engine
        self.worker_id = worker_id
        self.handlers = handlers
        self.queues = queues
        self.concurrency = concurrency
        self.lease_seconds = lease_seconds
        self.poll_seconds = poll_seconds
        # ponytail: one global ceiling, not a registry setting; per-kind when a handler needs it
        self.max_runtime_seconds = max_runtime_seconds
        self.listen = listen
        self._running: set[asyncio.Task[None]] = set()

    async def _fill(self) -> list["asyncio.Task[None]"]:
        """Claim as many jobs as there are free slots and start them without waiting."""
        free = self.concurrency - len(self._running)
        if free <= 0:
            return []
        jobs = await claim(
            self.engine,
            worker_id=self.worker_id,
            queues=self.queues,
            limit=free,
            lease_seconds=self.lease_seconds,
        )
        tasks = [asyncio.create_task(self._run_job(j)) for j in jobs]
        for task in tasks:
            self._running.add(task)
            task.add_done_callback(self._finished)
        return tasks

    def _finished(self, task: "asyncio.Task[None]") -> None:
        self._running.discard(task)
        if not task.cancelled() and (exc := task.exception()) is not None:
            log.error("job task crashed", exc_info=exc)

    async def run_once(self) -> int:
        """Claim up to the free slots and wait for those jobs to finish."""
        tasks = await self._fill()
        await asyncio.gather(*tasks, return_exceptions=True)
        return len(tasks)

    async def _run_job(self, job: Job) -> None:
        # Dispatch by dict lookup only: never import a handler by string.
        handler = self.handlers.get(job.kind)
        if handler is None:
            await fail(
                self.engine, job.id, self.worker_id, job.attempts, f"unknown job kind: {job.kind}"
            )
            return
        work = asyncio.ensure_future(handler(job))
        lost = asyncio.Event()
        beat = asyncio.create_task(self._beat(job, work, lost))
        error: str | None = None
        result: Mapping[str, Any] | None = None
        try:
            result = await asyncio.wait_for(work, self.max_runtime_seconds)
            json.dumps(result)  # a result that cannot be stored is a failure of the job
        except asyncio.CancelledError:
            if lost.is_set():
                return  # lease lost: someone else owns the job, touch nothing
            raise  # stop path: the job stays running and the reaper recovers it after the lease
        except TimeoutError:
            error = f"TimeoutError: exceeded {self.max_runtime_seconds:g}s max runtime"
        except Exception as exc:
            error = f"{type(exc).__name__}: {exc}"
        finally:
            beat.cancel()
        # ponytail: no in-process retry; retries are rescheduled through run_at so a crash loop
        # still reaches dead
        try:
            if error is not None:
                await fail(self.engine, job.id, self.worker_id, job.attempts, error)
            else:
                await complete(
                    self.engine,
                    job.id,
                    self.worker_id,
                    job.attempts,
                    None if result is None else dict(result),
                )
        except Exception:
            # Transient DB error: the lease expires and the reaper reschedules the job.
            log.exception("could not record the outcome of job %s", job.id)

    async def _beat(self, job: Job, work: "asyncio.Future[Any]", lost: asyncio.Event) -> None:
        while True:
            await asyncio.sleep(self.lease_seconds / 3)
            try:
                alive = await heartbeat(
                    self.engine, job.id, self.worker_id, job.attempts, self.lease_seconds
                )
            except Exception:
                log.warning("heartbeat failed for job %s", job.id, exc_info=True)
                continue  # transient DB error: keep trying until the lease really expires
            if not alive:
                log.warning("lease lost for job %s", job.id)
                lost.set()
                work.cancel()
                return

    async def _listen(self, wake: asyncio.Event) -> Any:
        """Open the dedicated LISTEN connection. Never a pooled one: LISTEN silently stops there."""
        dsn = self.engine.url.set(drivername="postgresql").render_as_string(hide_password=False)
        try:
            conn = await asyncpg.connect(dsn)
        except Exception as exc:  # the DSN holds the password: log the class only
            log.warning("job listener unavailable (%s); polling only", type(exc).__name__)
            return None
        await conn.add_listener("vor_jobs", lambda *_: wake.set())
        return conn

    async def _idle(self, stop: asyncio.Event, wake: asyncio.Event) -> None:
        """Wait for a wake-up, stop, a job finishing (frees a slot) or the poll timeout."""
        waiting = [asyncio.create_task(wake.wait()), asyncio.create_task(stop.wait())]
        try:
            await asyncio.wait(
                [*waiting, *self._running],
                timeout=self.poll_seconds,
                return_when=asyncio.FIRST_COMPLETED,
            )
        finally:
            for task in waiting:
                task.cancel()

    async def run(self, stop: asyncio.Event) -> None:
        wake = asyncio.Event()
        conn: Any = None
        next_listen = 0.0
        next_reap = 0.0
        loop = asyncio.get_running_loop()
        try:
            while not stop.is_set():
                # At most one reconnect attempt per poll tick; polling covers the gap.
                if (
                    self.listen
                    and (conn is None or conn.is_closed())
                    and loop.time() >= next_listen
                ):
                    next_listen = loop.time() + self.poll_seconds
                    conn = await self._listen(wake)
                # On a clock, not on idleness: a saturated worker must still recover crashed jobs.
                # Every worker reaps; SKIP LOCKED makes it safe.
                if loop.time() >= next_reap:
                    next_reap = loop.time() + min(self.poll_seconds, self.lease_seconds / 2)
                    try:
                        await reap(self.engine)
                    except Exception:
                        log.exception("reaper tick failed")
                wake.clear()  # before claiming, so a NOTIFY during _fill is not lost
                try:
                    if await self._fill():
                        continue
                except Exception:
                    log.exception("worker iteration failed")
                await self._idle(stop, wake)
            # Stop: let in-flight jobs finish; the reaper recovers them if the process dies first.
            await asyncio.gather(*self._running, return_exceptions=True)
        finally:
            for task in self._running:  # only non-empty when run() itself was cancelled
                task.cancel()
            if conn is not None and not conn.is_closed():
                await conn.close()
