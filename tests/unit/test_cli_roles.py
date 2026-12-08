import json

import pytest
from click.testing import CliRunner

from vor.cli import main
from vor.db.migrate import SchemaNotAtHead


@pytest.fixture(autouse=True)
def _no_db_url(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("VOR_DATABASE_URL", raising=False)


def test_help_lists_roles() -> None:
    out = CliRunner().invoke(main, ["--help"]).output
    for role in ("migrate", "api", "openapi", "worker", "all", "jobs"):
        assert role in out


def test_unknown_role_exits_2() -> None:
    assert CliRunner().invoke(main, ["bogus"]).exit_code == 2


@pytest.mark.parametrize("role", ["api", "migrate", "worker", "all"])
def test_db_roles_name_missing_url(role: str) -> None:
    result = CliRunner().invoke(main, [role])
    assert result.exit_code == 1
    assert "VOR_DATABASE_URL" in result.output


def test_openapi_is_deterministic_and_db_free() -> None:
    first = CliRunner().invoke(main, ["openapi"])
    second = CliRunner().invoke(main, ["openapi"])
    assert first.exit_code == 0
    assert first.output == second.output
    parsed = json.loads(first.output)
    assert parsed["info"]["version"] == "1"
    assert sorted(parsed["paths"]) == ["/v1/health"]
    assert first.output == json.dumps(parsed, indent=2, sort_keys=True) + "\n"


def test_jobs_enqueue_rejects_invalid_payload() -> None:
    result = CliRunner().invoke(main, ["jobs", "enqueue", "noop", "--payload", "{bad"])
    assert result.exit_code == 2


def _stale(_dsn: str) -> None:
    raise SchemaNotAtHead(
        "database schema is behind (0002), this vor expects 0003: run vor migrate"
    )


@pytest.mark.parametrize("role", ["api", "worker", "all"])
def test_serving_roles_refuse_a_schema_that_is_not_at_head(
    role: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("vor.cli.ensure_at_head", _stale)
    result = CliRunner().invoke(main, [role], env={"VOR_DATABASE_URL": "postgresql+asyncpg://x/y"})
    assert result.exit_code == 1
    assert "run vor migrate" in result.output
