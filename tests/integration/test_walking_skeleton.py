import asyncio
import json

import pytest
from click.testing import CliRunner
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import text

from tests.conftest import MakeDatabase
from vor.api.app import create_app
from vor.cli import main
from vor.core.db import create_engine
from vor.core.settings import Settings
from vor.db.migrate import head_revision, upgrade
from vor.jobs.queue import stats
from vor.jobs.worker import Worker


def test_health_reads_live_revision_as_vor_app(app_role_url: str) -> None:
    settings = Settings(database_url=SecretStr(app_role_url))
    with TestClient(create_app(settings)) as client:
        resp = client.get("/v1/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok", "schema_revision": head_revision()}


def test_health_503_when_database_unreachable(app_role_url: str) -> None:
    dead = app_role_url.rsplit("@", 1)[0] + "@127.0.0.1:1/vor"
    with TestClient(create_app(Settings(database_url=SecretStr(dead)))) as client:
        resp = client.get("/v1/health")
    assert resp.status_code == 503
    assert resp.json() == {"status": "unavailable", "schema_revision": None}
    assert "Error" not in resp.text and "Exception" not in resp.text


async def test_migration_without_extensions_names_the_image(make_database: MakeDatabase) -> None:
    url = await make_database(extensions=False)
    with pytest.raises(Exception, match="use the vor-postgres image"):
        await asyncio.to_thread(upgrade, url)


def test_noop_job_enqueued_by_cli_is_drained_by_worker(app_role_url: str) -> None:
    env = {"VOR_DATABASE_URL": app_role_url}
    assert CliRunner().invoke(main, ["jobs", "enqueue", "noop"], env=env).exit_code == 0

    async def drain() -> tuple[int, dict[str, int], object]:
        engine = create_engine(app_role_url)
        try:
            n = await Worker(engine, worker_id="t").run_once()
            async with engine.connect() as conn:
                result = (await conn.execute(text("SELECT result FROM jobs"))).scalar_one()
            return n, await stats(engine), result
        finally:
            await engine.dispose()

    processed, counts, result = asyncio.run(drain())
    assert processed == 1
    assert counts["succeeded"] == 1
    assert (json.loads(result) if isinstance(result, str) else result) == {"ok": True}
    stats_out = CliRunner().invoke(main, ["jobs", "stats"], env=env)
    assert json.loads(stats_out.output)["succeeded"] == 1
