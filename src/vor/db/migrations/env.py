import asyncio

from alembic import context
from sqlalchemy import pool, text
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import create_async_engine

from vor.db.migrate import APP_GRANTS_SQL


def _run(connection: Connection) -> None:
    # raw-SQL migrations: no autogenerate, no metadata
    context.configure(connection=connection, target_metadata=None)
    with context.begin_transaction():
        context.run_migrations()
        connection.execute(text(APP_GRANTS_SQL))


async def _online() -> None:
    engine = create_async_engine(context.config.attributes["url"], poolclass=pool.NullPool)
    async with engine.connect() as conn:
        await conn.run_sync(_run)
    await engine.dispose()


if context.is_offline_mode():
    raise SystemExit("offline mode unsupported")
asyncio.run(_online())
