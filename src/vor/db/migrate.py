from importlib.resources import files

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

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
