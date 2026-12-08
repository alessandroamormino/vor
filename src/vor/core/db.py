from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine
from sqlalchemy.ext.asyncio import create_async_engine as _create_async_engine


def create_engine(dsn: str) -> AsyncEngine:
    return _create_async_engine(dsn, pool_size=5, pool_pre_ping=True)


async def default_tenant_id(conn: AsyncConnection) -> UUID:
    row = (await conn.execute(text("SELECT id FROM tenants WHERE slug = 'default'"))).first()
    if row is None:
        raise RuntimeError("default tenant missing: run `vor migrate`")
    value: UUID = row[0]
    return value
