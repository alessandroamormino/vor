import asyncio
import logging
from collections.abc import Awaitable, Callable, Mapping
from typing import Any

from sqlalchemy.ext.asyncio import AsyncEngine

from vor.jobs.queue import Job, claim, complete, fail, heartbeat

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
    ) -> None:
        self.engine = engine
        self.worker_id = worker_id
        self.handlers = handlers
        self.queues = queues
        self.concurrency = concurrency
        self.lease_seconds = lease_seconds
        self.poll_seconds = poll_seconds

    async def run_once(self) -> int:
        jobs = await claim(
            self.engine,
            worker_id=self.worker_id,
            queues=self.queues,
            limit=self.concurrency,
            lease_seconds=self.lease_seconds,
        )
        await asyncio.gather(*(self._run_job(j) for j in jobs))
        return len(jobs)

    async def _run_job(self, job: Job) -> None:
        # Dispatch by dict lookup only: never import a handler by string.
        handler = self.handlers.get(job.kind)
        if handler is None:
            await fail(self.engine, job.id, self.worker_id, f"unknown job kind: {job.kind}")
            return
        work = asyncio.ensure_future(handler(job))
        lost = asyncio.Event()
        beat = asyncio.create_task(self._beat(job, work, lost))
        error: str | None = None
        result: Mapping[str, Any] | None = None
        try:
            result = await work
        except asyncio.CancelledError:
            if lost.is_set():
                return  # lease lost: someone else owns the job, touch nothing
            raise  # stop path: the job stays running and the reaper recovers it after the lease
        except Exception as exc:
            error = f"{type(exc).__name__}: {exc}"
        finally:
            beat.cancel()
        # ponytail: no in-process retry; retries are rescheduled through run_at so a crash loop
        # still reaches dead
        if error is not None:
            await fail(self.engine, job.id, self.worker_id, error)
        else:
            await complete(
                self.engine, job.id, self.worker_id, None if result is None else dict(result)
            )

    async def _beat(self, job: Job, work: "asyncio.Future[Any]", lost: asyncio.Event) -> None:
        while True:
            await asyncio.sleep(self.lease_seconds / 3)
            try:
                alive = await heartbeat(self.engine, job.id, self.worker_id, self.lease_seconds)
            except Exception:
                log.warning("heartbeat failed for job %s", job.id, exc_info=True)
                continue  # transient DB error: keep trying until the lease really expires
            if not alive:
                log.warning("lease lost for job %s", job.id)
                lost.set()
                work.cancel()
                return

    async def run(self, stop: asyncio.Event) -> None:
        while not stop.is_set():
            if await self.run_once() == 0:
                try:
                    await asyncio.wait_for(stop.wait(), self.poll_seconds)
                except TimeoutError:
                    pass
