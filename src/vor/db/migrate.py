import asyncio
from importlib.resources import files
from typing import Literal

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, create_async_engine

# Re-applied after every migration run, in the same transaction, so new tables are covered.
APP_GRANTS_SQL = """
DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'vor_app') THEN
    GRANT USAGE ON SCHEMA public TO vor_app;
    GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO vor_app;
    GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO vor_app;
    IF to_regclass('public.audit_log') IS NOT NULL THEN
      REVOKE UPDATE, DELETE, TRUNCATE ON audit_log FROM vor_app;
    END IF;
  END IF;
END
$$
"""


def alembic_config(dsn: str) -> Config:
    cfg = Config()
    cfg.set_main_option("script_location", str(files("vor.db") / "migrations"))
    cfg.attributes["url"] = dsn
    return cfg


def upgrade(dsn: str, revision: str = "head") -> None:
    """Synchronous: env.py calls asyncio.run, so async callers use asyncio.to_thread."""
    command.upgrade(alembic_config(dsn), revision)


def head_revision() -> str:
    head = ScriptDirectory.from_config(alembic_config("")).get_current_head()
    if head is None:
        raise RuntimeError("no migrations found")
    return head


async def current_revision(conn: AsyncConnection) -> str | None:
    row = (await conn.execute(text("SELECT version_num FROM alembic_version"))).first()
    return None if row is None else str(row[0])


SchemaStatus = Literal["current", "behind", "unknown", "empty"]


class SchemaNotAtHead(RuntimeError):
    pass


async def schema_status(conn: AsyncConnection) -> tuple[SchemaStatus, str | None]:
    """Compare the database revision with this code's head: empty, behind, current or unknown."""
    if (await conn.execute(text("SELECT to_regclass('public.alembic_version')"))).scalar() is None:
        return "empty", None
    rev = await current_revision(conn)
    if rev is None:
        return "empty", None
    if rev == head_revision():
        return "current", rev
    known = ScriptDirectory.from_config(alembic_config("")).get_revision(rev) is not None
    return ("behind" if known else "unknown"), rev


async def _status(dsn: str) -> tuple[SchemaStatus, str | None]:
    engine = create_async_engine(dsn)
    try:
        async with engine.connect() as conn:
            return await schema_status(conn)
    finally:
        await engine.dispose()


def ensure_at_head(dsn: str) -> None:
    """Refuse to serve against any schema but head. Sync: call before an event loop starts."""
    status, rev = asyncio.run(_status(dsn))
    if status != "current":
        raise SchemaNotAtHead(
            f"database schema is {status} ({rev}), this vor expects {head_revision()}: "
            "run vor migrate"
        )
