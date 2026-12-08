import asyncio
import os
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from pathlib import Path

import pytest
from sqlalchemy import make_url, text
from sqlalchemy.ext.asyncio import create_async_engine

from vor.db.migrate import upgrade

ROOT = Path(__file__).resolve().parent.parent
EXTENSIONS_SQL = ROOT / "postgres" / "initdb" / "10-extensions.sql"


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    for item in items:
        parts = item.path.relative_to(ROOT).parts
        if parts[:2] == ("tests", "integration"):
            item.add_marker(pytest.mark.integration)
        elif parts[:2] == ("tests", "repo"):
            item.add_marker(pytest.mark.repo)


@pytest.fixture(scope="session")
def admin_url() -> str:
    url = os.environ.get("VOR_TEST_DATABASE_URL")
    if not url:
        msg = "VOR_TEST_DATABASE_URL is not set"
        if os.environ.get("CI"):
            pytest.fail(msg + " (CI must never skip integration tests)")
        pytest.skip(msg)
    return url


MakeDatabase = Callable[..., Awaitable[str]]


@pytest.fixture(scope="session")
async def make_database(admin_url: str) -> AsyncIterator[MakeDatabase]:
    """Factory: create a throwaway vor_test_<hex> database and return its URL."""
    created: list[str] = []
    admin = create_async_engine(admin_url, isolation_level="AUTOCOMMIT")

    async def make(extensions: bool = True) -> str:
        name = f"vor_test_{uuid.uuid4().hex[:8]}"
        async with admin.connect() as conn:
            await conn.execute(text(f'CREATE DATABASE "{name}"'))
        created.append(name)
        url = make_url(admin_url).set(database=name)
        if extensions:
            engine = create_async_engine(url, isolation_level="AUTOCOMMIT")
            async with engine.connect() as conn:
                for stmt in EXTENSIONS_SQL.read_text().split(";"):
                    if stmt.strip():
                        await conn.execute(text(stmt))
            await engine.dispose()
        return url.render_as_string(hide_password=False)

    yield make

    async with admin.connect() as conn:
        for name in created:
            await conn.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
    await admin.dispose()


@pytest.fixture(scope="session")
async def migrated_url(make_database: MakeDatabase) -> str:
    url = await make_database()
    await asyncio.to_thread(upgrade, url)
    return url


@pytest.fixture(scope="session")
def app_role_url(migrated_url: str) -> str:
    password = os.environ.get("VOR_TEST_APP_PASSWORD", "vor_app_dev")
    url = make_url(migrated_url).set(username="vor_app", password=password)
    return url.render_as_string(hide_password=False)
