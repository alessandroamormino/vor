import asyncio

from alembic.script import ScriptDirectory
from click.testing import CliRunner
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from tests.conftest import MakeDatabase
from tests.integration.test_tenant_id import TENANT_CHECK_SQL
from vor.cli import main
from vor.db.migrate import alembic_config, head_revision, upgrade

APP_CAN_SELECT_ALL = """
SELECT c.relname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE n.nspname = 'public' AND c.relkind = 'r'
  AND NOT has_table_privilege('vor_app', c.oid, 'SELECT')
"""


async def _query(url: str, sql: str) -> list[tuple[object, ...]]:
    engine = create_async_engine(url)
    try:
        async with engine.connect() as conn:
            return [tuple(r) for r in (await conn.execute(text(sql))).all()]
    finally:
        await engine.dispose()


def _revisions() -> list[str]:
    script = ScriptDirectory.from_config(alembic_config(""))
    return [rev.revision for rev in reversed(list(script.walk_revisions()))]


async def test_stairway_upgrade_one_revision_at_a_time(make_database: MakeDatabase) -> None:
    url = await make_database()
    revisions = _revisions()
    assert revisions[:3] == ["0001", "0002", "0003"]
    for revision in revisions:
        await asyncio.to_thread(upgrade, url, revision)
        assert await _query(url, "SELECT version_num FROM alembic_version") == [(revision,)]
        assert await _query(url, TENANT_CHECK_SQL) == []
        assert await _query(url, APP_CAN_SELECT_ALL) == []
    await asyncio.to_thread(upgrade, url)  # at head: a no-op
    assert await _query(url, "SELECT version_num FROM alembic_version") == [(head_revision(),)]


async def test_migrate_check_exits_1_until_head(make_database: MakeDatabase) -> None:
    url = await make_database()
    env = {"VOR_DATABASE_URL": url}
    empty = await asyncio.to_thread(CliRunner().invoke, main, ["migrate", "--check"], env=env)
    assert empty.exit_code == 1 and "run vor migrate" in empty.output
    await asyncio.to_thread(upgrade, url, "0002")
    behind = await asyncio.to_thread(CliRunner().invoke, main, ["migrate", "--check"], env=env)
    assert behind.exit_code == 1 and "run vor migrate" in behind.output
    await asyncio.to_thread(upgrade, url)
    current = await asyncio.to_thread(CliRunner().invoke, main, ["migrate", "--check"], env=env)
    assert current.exit_code == 0 and head_revision() in current.output
