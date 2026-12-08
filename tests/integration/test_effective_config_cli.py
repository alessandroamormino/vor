import asyncio
import json
import os

import pytest
from click.testing import CliRunner
from sqlalchemy import make_url, text
from sqlalchemy.ext.asyncio import create_async_engine

from tests.conftest import MakeDatabase
from vor.cli import main
from vor.db.migrate import upgrade

SPACE_SETTINGS = {"legal": {"search.results_per_page": 5}, "bad": {"jobs.concurrency": 9}}


@pytest.fixture(scope="module")
async def cfg_url(make_database: MakeDatabase) -> str:
    """A fresh migrated database with one org override and two spaces, reached as vor_app."""
    url = await make_database()
    await asyncio.to_thread(upgrade, url)
    password = os.environ.get("VOR_TEST_APP_PASSWORD", "vor_app_dev")
    app_url = make_url(url).set(username="vor_app", password=password)
    engine = create_async_engine(app_url)
    async with engine.begin() as conn:
        tid = (await conn.execute(text("SELECT id FROM tenants WHERE slug = 'default'"))).scalar()
        await conn.execute(
            text("INSERT INTO settings (tenant_id, key, value) VALUES (:t, :k, CAST(:v AS jsonb))"),
            {"t": tid, "k": "jobs.concurrency", "v": "3"},
        )
        for slug, body in SPACE_SETTINGS.items():
            await conn.execute(
                text(
                    "INSERT INTO spaces (tenant_id, slug, name, settings) "
                    "VALUES (:t, :s, :s, CAST(:b AS jsonb))"
                ),
                {"t": tid, "s": slug, "b": json.dumps(body)},
            )
    await engine.dispose()
    return app_url.render_as_string(hide_password=False)


def _run(url: str, *args: str) -> tuple[int, str]:
    env = {"VOR_DATABASE_URL": url, "VOR_PROFILE": "lite", "VOR_MODULES__OCR__ENABLED": "true"}
    result = CliRunner().invoke(main, ["effective-config", *args], env=env)
    return result.exit_code, result.output


def test_json_shows_value_and_source_per_layer(cfg_url: str) -> None:
    code, out = _run(cfg_url, "--space", "legal", "--json")
    assert code == 0
    doc = json.loads(out)
    assert (doc["profile"], doc["space"]) == ("lite", "legal")
    got = {k: (v["value"], v["source"]) for k, v in doc["settings"].items()}
    assert got["jobs.concurrency"] == (3, "org")
    assert got["search.results_per_page"] == (5, "space:legal")
    assert got["modules.ocr.enabled"] == (True, "env")
    assert got["modules.reranker.enabled"] == (False, "profile:lite")
    assert got["privacy.external_llm"] == ("deny", "profile:lite")


def test_text_output_is_sorted_and_stable(cfg_url: str) -> None:
    code, first = _run(cfg_url)
    assert code == 0
    keys = [line.split()[0] for line in first.splitlines()]
    assert keys == sorted(keys)
    assert _run(cfg_url) == (0, first)


def test_unknown_space_exits_1(cfg_url: str) -> None:
    code, out = _run(cfg_url, "--space", "nope")
    assert code == 1
    assert "unknown space: nope" in out


def test_space_cannot_override_jobs(cfg_url: str) -> None:
    code, out = _run(cfg_url, "--space", "bad")
    assert code == 1
    assert "jobs.concurrency" in out
    assert "space" in out


def test_without_space_no_space_source(cfg_url: str) -> None:
    _, out = _run(cfg_url, "--json")
    source = json.loads(out)["settings"]["search.results_per_page"]["source"]
    assert source in ("default", "profile:lite")


async def test_worker_runs_on_resolved_jobs_values(
    cfg_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from pydantic import SecretStr

    from vor.cli import _new_worker
    from vor.core.settings import Settings

    monkeypatch.setenv("VOR_JOBS__LEASE_SECONDS", "45")
    worker = await _new_worker(cfg_url, Settings(database_url=SecretStr(cfg_url), profile="pro"))
    try:
        # concurrency from the org row (3), lease from env (45), poll from the profile default
        assert (worker.concurrency, worker.lease_seconds, worker.poll_seconds) == (3, 45, 5.0)
    finally:
        await worker.engine.dispose()
