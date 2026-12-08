"""Subprocess worker for the SIGKILL recovery test: python worker_child.py DSN WORKER_ID."""

import asyncio
import sys

from vor.core.db import create_engine
from vor.jobs.queue import Job
from vor.jobs.worker import Worker


async def sleep(job: Job) -> None:
    await asyncio.sleep(30)


async def main(dsn: str, worker_id: str) -> None:
    worker = Worker(
        create_engine(dsn),
        worker_id=worker_id,
        handlers={"sleep": sleep},
        lease_seconds=2,
        poll_seconds=0.2,
    )
    await worker.run(asyncio.Event())


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1], sys.argv[2]))
