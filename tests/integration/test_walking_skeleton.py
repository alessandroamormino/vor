import asyncio

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from tests.conftest import MakeDatabase
from vor.api.app import create_app
from vor.core.settings import Settings
from vor.db.migrate import head_revision, upgrade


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
