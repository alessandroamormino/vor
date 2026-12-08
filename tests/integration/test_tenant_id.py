"""tenant_id convention guard (ADR 0003): introspects pg_catalog, so it sees every table."""

import asyncio

from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from tests.conftest import MakeDatabase
from vor.db.migrate import upgrade

# The only tables allowed to have no tenant_id. Adding to this list must be a visible diff.
GLOBAL_TABLES = "ARRAY['alembic_version','tenants']"

_HAS_TENANT_ID = """EXISTS (
  SELECT 1 FROM pg_attribute a
  WHERE a.attrelid = c.oid AND a.attname = 'tenant_id'
    AND a.attnotnull AND NOT a.attisdropped AND a.atttypid = 'uuid'::regtype)"""

_PUBLIC_TABLES = """FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE n.nspname = 'public' AND c.relkind IN ('r','p') AND NOT c.relispartition"""

# Tables lacking a NOT NULL uuid tenant_id (missing, nullable or wrong type all count).
TENANT_CHECK_SQL = (
    f"SELECT c.relname {_PUBLIC_TABLES} AND c.relname <> ALL ({GLOBAL_TABLES}) "
    f"AND NOT {_HAS_TENANT_ID} ORDER BY c.relname"
)

# Tenant-scoped tables, to keep the check above from passing on an empty schema.
TENANT_TABLES_SQL = f"SELECT count(*) {_PUBLIC_TABLES} AND {_HAS_TENANT_ID}"
MIN_TENANT_TABLES = 12

# FKs between two tenant-scoped tables whose key columns omit tenant_id.
FK_TENANT_CHECK_SQL = """
SELECT con.conrelid::regclass::text AS tbl, con.conname
FROM pg_constraint con
JOIN pg_attribute ta ON ta.attrelid = con.conrelid AND ta.attname = 'tenant_id'
JOIN pg_attribute ra ON ra.attrelid = con.confrelid AND ra.attname = 'tenant_id'
WHERE con.contype = 'f' AND NOT (ta.attnum = ANY (con.conkey))
ORDER BY 1, 2
"""


async def _rows(url: str, sql: str, *setup: str) -> list[tuple[object, ...]]:
    engine = create_async_engine(url)
    try:
        async with engine.begin() as conn:
            for stmt in setup:
                await conn.execute(text(stmt))
            return [tuple(r) for r in (await conn.execute(text(sql))).all()]
    finally:
        await engine.dispose()


async def test_every_table_has_a_not_null_uuid_tenant_id(migrated_url: str) -> None:
    assert await _rows(migrated_url, TENANT_CHECK_SQL) == []


async def test_no_fk_between_tenant_tables_omits_tenant_id(migrated_url: str) -> None:
    assert await _rows(migrated_url, FK_TENANT_CHECK_SQL) == []


async def test_check_is_not_vacuous(migrated_url: str) -> None:
    ((count,),) = await _rows(migrated_url, TENANT_TABLES_SQL)
    assert isinstance(count, int) and count >= MIN_TENANT_TABLES


async def test_meta_planted_tables_are_reported(make_database: MakeDatabase) -> None:
    url = await make_database()
    await asyncio.to_thread(upgrade, url)
    rows = await _rows(
        url,
        TENANT_CHECK_SQL,
        "CREATE TABLE notatenant_table (id int)",
        "CREATE TABLE nullable_tenant (tenant_id uuid)",
        "CREATE TABLE text_tenant (tenant_id text NOT NULL)",
    )
    assert [r[0] for r in rows] == ["notatenant_table", "nullable_tenant", "text_tenant"]


async def test_meta_planted_fk_without_tenant_id_is_reported(make_database: MakeDatabase) -> None:
    url = await make_database()
    await asyncio.to_thread(upgrade, url)
    rows = await _rows(
        url,
        FK_TENANT_CHECK_SQL,
        "CREATE TABLE fk_parent (tenant_id uuid NOT NULL, id uuid UNIQUE)",
        "CREATE TABLE fk_child (tenant_id uuid NOT NULL, parent_id uuid REFERENCES fk_parent (id))",
    )
    assert [r[0] for r in rows] == ["fk_child"]
