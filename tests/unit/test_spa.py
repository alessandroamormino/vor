from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from vor.api.app import create_app
from vor.core.settings import Settings

MARKER = "data-vor-shell"


@pytest.fixture
def client(tmp_path: Path) -> TestClient:
    (tmp_path / "index.html").write_text(f"<html {MARKER}></html>")
    (tmp_path / "_app").mkdir()
    (tmp_path / "_app" / "app.js").write_text("console.log('vor');")
    return TestClient(create_app(Settings(web_dir=tmp_path)))


def test_root(client: TestClient) -> None:
    r = client.get("/")
    assert r.status_code == 200 and MARKER in r.text


def test_client_route_falls_back_to_index(client: TestClient) -> None:
    r = client.get("/spaces/abc")
    assert r.status_code == 200 and MARKER in r.text


def test_asset(client: TestClient) -> None:
    r = client.get("/_app/app.js")
    assert r.status_code == 200 and "console.log" in r.text


def test_api_paths_never_fall_back(client: TestClient) -> None:
    r = client.get("/v1/nope")
    assert r.status_code == 404 and MARKER not in r.text


def test_traversal_is_contained(client: TestClient) -> None:
    r = client.get("/%2e%2e/%2e%2e/etc/passwd")
    assert r.status_code in (200, 404)
    assert "root:" not in r.text
    if r.status_code == 200:
        assert MARKER in r.text


def test_health_unchanged(client: TestClient) -> None:
    r = client.get("/v1/health")
    assert r.status_code == 503 and r.json()["status"] == "unavailable"
