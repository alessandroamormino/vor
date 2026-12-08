import asyncio
import json
import logging
import os
import signal
import socket
from pathlib import Path
from typing import Any
from uuid import uuid4

import click
import uvicorn

from vor.api.app import create_app
from vor.core.config.resolve import ConfigError, Resolved, load_effective_config
from vor.core.db import create_engine, default_tenant_id
from vor.core.settings import MissingDatabaseURL, Settings
from vor.db.migrate import SchemaNotAtHead, ensure_at_head, head_revision, upgrade
from vor.jobs.queue import enqueue, stats
from vor.jobs.worker import Worker

log = logging.getLogger(__name__)


def _dsn(settings: Settings) -> str:
    try:
        return settings.database_dsn()
    except MissingDatabaseURL as exc:
        raise click.ClickException(str(exc)) from exc


def _serving_dsn(settings: Settings) -> str:
    """DSN for a serving role, after checking the schema is exactly at head."""
    dsn = _dsn(settings)
    try:
        ensure_at_head(dsn)
    except SchemaNotAtHead as exc:
        raise click.ClickException(str(exc)) from exc
    return dsn


@click.group()
@click.version_option(package_name="vor")
def main() -> None:
    """vor: self-hosted retrieval platform."""


@main.command()
@click.option("--check", is_flag=True, help="Exit 0 only if the schema is at head; never migrates.")
def migrate(check: bool) -> None:
    """Apply database migrations (run as vor_owner)."""
    dsn = _dsn(Settings())
    if check:
        try:
            ensure_at_head(dsn)
        except SchemaNotAtHead as exc:
            raise click.ClickException(str(exc)) from exc
        click.echo(f"schema current ({head_revision()})")
        return
    upgrade(dsn)
    click.echo(f"migrated to {head_revision()}")


@main.command()
def api() -> None:
    """Serve the HTTP API."""
    settings = Settings()
    _serving_dsn(settings)
    server = uvicorn.Server(
        uvicorn.Config(create_app(settings), host=settings.http_host, port=settings.http_port)
    )
    asyncio.run(server.serve())


async def _new_worker(dsn: str, settings: Settings) -> Worker:
    """A worker running on the resolved jobs.* configuration."""
    engine = create_engine(dsn)
    try:
        async with engine.connect() as conn:
            cfg = await load_effective_config(conn, settings.profile, os.environ)
    except ConfigError as exc:
        await engine.dispose()
        raise click.ClickException(str(exc)) from exc
    except BaseException:
        await engine.dispose()
        raise
    for key in ("jobs.concurrency", "jobs.lease_seconds", "jobs.poll_seconds"):
        log.info("%s = %s (%s)", key, cfg[key].value, cfg[key].source)
    return Worker(
        engine,
        # unique per process: containers share hostnames and pid 1
        worker_id=f"{socket.gethostname()}:{os.getpid()}:{uuid4().hex[:8]}",
        concurrency=cfg["jobs.concurrency"].value,
        lease_seconds=cfg["jobs.lease_seconds"].value,
        poll_seconds=cfg["jobs.poll_seconds"].value,
    )


async def _run_worker(dsn: str, settings: Settings) -> None:
    worker = await _new_worker(dsn, settings)
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, stop.set)
    try:
        await worker.run(stop)
    finally:
        await worker.engine.dispose()


@main.command()
def worker() -> None:
    """Run the job worker."""
    settings = Settings()
    asyncio.run(_run_worker(_serving_dsn(settings), settings))


async def _run_all(settings: Settings, dsn: str) -> None:
    worker = await _new_worker(dsn, settings)
    stop = asyncio.Event()
    server = uvicorn.Server(
        uvicorn.Config(create_app(settings), host=settings.http_host, port=settings.http_port)
    )
    task = asyncio.create_task(worker.run(stop))
    # A crashed worker must not leave a half-alive process: stop the API too.
    task.add_done_callback(lambda _: setattr(server, "should_exit", True))
    try:
        await server.serve()  # uvicorn handles SIGTERM/SIGINT
    finally:
        stop.set()
        try:
            await task
        finally:
            await worker.engine.dispose()


@main.command(name="all")
def all_() -> None:
    """Serve the API and run the worker in one process."""
    settings = Settings()
    asyncio.run(_run_all(settings, _serving_dsn(settings)))


def _payload(_ctx: click.Context, _param: click.Parameter, value: str) -> dict[str, Any]:
    try:
        parsed = json.loads(value)
    except json.JSONDecodeError as exc:
        raise click.BadParameter(f"invalid JSON: {exc}") from exc
    if not isinstance(parsed, dict):
        raise click.BadParameter("must be a JSON object")
    return parsed


@main.group()
def jobs() -> None:
    """Inspect and feed the job queue."""


@jobs.command(name="enqueue")
@click.argument("kind")
@click.option("--payload", default="{}", callback=_payload, help="JSON object.")
@click.option("--dedupe-key", default=None)
@click.option("--queue", default="default")
def jobs_enqueue(kind: str, payload: dict[str, Any], dedupe_key: str | None, queue: str) -> None:
    """Enqueue a job of KIND."""
    dsn = _dsn(Settings())

    async def go() -> int | None:
        engine = create_engine(dsn)
        try:
            async with engine.begin() as conn:
                return await enqueue(
                    conn,
                    tenant_id=await default_tenant_id(conn),
                    kind=kind,
                    payload=payload,
                    queue=queue,
                    dedupe_key=dedupe_key,
                )
        finally:
            await engine.dispose()

    job_id = asyncio.run(go())
    click.echo("deduplicated" if job_id is None else str(job_id))


@jobs.command(name="stats")
def jobs_stats() -> None:
    """Print job counts per status as JSON."""
    dsn = _dsn(Settings())

    async def go() -> dict[str, int]:
        engine = create_engine(dsn)
        try:
            return await stats(engine)
        finally:
            await engine.dispose()

    click.echo(json.dumps(asyncio.run(go())))


@main.command(name="effective-config")
@click.option("--space", "space_slug", default=None, help="Include this space's overrides.")
@click.option("--json", "as_json", is_flag=True, help="Machine-readable output.")
def effective_config(space_slug: str | None, as_json: bool) -> None:
    """Show every setting with its value and the layer it came from."""
    settings = Settings()
    dsn = _dsn(settings)

    async def go() -> dict[str, Resolved]:
        engine = create_engine(dsn)
        try:
            async with engine.connect() as conn:
                return await load_effective_config(conn, settings.profile, os.environ, space_slug)
        finally:
            await engine.dispose()

    try:
        cfg = asyncio.run(go())
    except ConfigError as exc:
        raise click.ClickException(str(exc)) from exc
    if as_json:
        body = {k: {"value": r.value, "source": r.source} for k, r in cfg.items()}
        doc = {"profile": settings.profile, "space": space_slug, "settings": body}
        click.echo(json.dumps(doc, indent=2, sort_keys=True))
        return
    rows = [(k, json.dumps(r.value), r.source) for k, r in cfg.items()]
    widths = [max(len(r[i]) for r in rows) for i in (0, 1)]
    for key, value, source in rows:
        click.echo(f"{key:<{widths[0]}}  {value:<{widths[1]}}  {source}")


@main.command()
@click.option("--out", type=click.Path(path_type=Path), default=None, help="Write to a file.")
def openapi(out: Path | None) -> None:
    """Print the deterministic OpenAPI spec (needs no database)."""
    text = json.dumps(create_app().openapi(), indent=2, sort_keys=True) + "\n"
    if out is None:
        click.echo(text, nl=False)
    else:
        out.write_text(text)
