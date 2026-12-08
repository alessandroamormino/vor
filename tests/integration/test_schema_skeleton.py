import asyncio
import uuid
from collections.abc import AsyncIterator
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from tests.conftest import MakeDatabase
from vor.db.migrate import upgrade

TA, TB = str(uuid.uuid4()), str(uuid.uuid4())
SPACE_A, SPACE_B, SPACE_A2 = (str(uuid.uuid4()) for _ in range(3))
SRC_A, SRC_B = str(uuid.uuid4()), str(uuid.uuid4())

PRINCIPAL_SQL = (
    f"INSERT INTO principals (tenant_id, kind, ref_id) VALUES ('{TA}', '{{kind}}', uuidv7())"
    " RETURNING id"
)

SEED = [
    f"INSERT INTO tenants (id, slug, name) VALUES ('{TA}', 'a', 'A'), ('{TB}', 'b', 'B')",
    f"""INSERT INTO spaces (tenant_id, id, slug, name) VALUES
        ('{TA}', '{SPACE_A}', 's1', 'S1'), ('{TA}', '{SPACE_A2}', 's2', 'S2'),
        ('{TB}', '{SPACE_B}', 's1', 'S1')""",
    f"""INSERT INTO sources (tenant_id, id, space_id, kind, name) VALUES
        ('{TA}', '{SRC_A}', '{SPACE_A}', 'upload', 'src'),
        ('{TB}', '{SRC_B}', '{SPACE_B}', 'upload', 'src')""",
]


@pytest.fixture(scope="module")
async def engine(make_database: MakeDatabase) -> AsyncIterator[AsyncEngine]:
    url = await make_database()
    await asyncio.to_thread(upgrade, url)
    eng = create_async_engine(url)
    async with eng.begin() as conn:
        for stmt in SEED:
            await conn.execute(text(stmt))
    yield eng
    await eng.dispose()


async def rejects(engine: AsyncEngine, sql: str, match: str, kind: type[DBAPIError]) -> None:
    """Run SQL in a throwaway transaction and expect the database to refuse it."""
    async with engine.connect() as conn:
        with pytest.raises(kind, match=match):
            await conn.execute(text(sql))


async def test_cross_tenant_source_to_space_rejected(engine: AsyncEngine) -> None:
    # source in tenant B pointing at tenant A's space id
    sql = f"""INSERT INTO sources (tenant_id, space_id, kind, name)
              VALUES ('{TB}', '{SPACE_A}', 'upload', 'x')"""
    await rejects(engine, sql, "foreign key", IntegrityError)


async def test_document_space_must_match_source_space(engine: AsyncEngine) -> None:
    sql = f"""INSERT INTO documents (tenant_id, space_id, source_id, external_id, path)
              VALUES ('{TA}', '{SPACE_A2}', '{SRC_A}', 'e1', '/p')"""
    await rejects(engine, sql, "foreign key", IntegrityError)


@pytest.mark.parametrize(
    "columns, values",
    [
        ("kind", "'external_user'"),
        ("kind, source_id", f"'external_group', '{SRC_A}'"),
        ("kind, external_key", "'user', 'k'"),
        ("kind", "'admin'"),
    ],
)
async def test_principal_kind_checks(engine: AsyncEngine, columns: str, values: str) -> None:
    sql = f"INSERT INTO principals (tenant_id, {columns}) VALUES ('{TA}', {values})"
    await rejects(engine, sql, "check constraint", IntegrityError)


@pytest.mark.parametrize("kind", ["user", "group", "space_token"])
async def test_local_principals_need_a_ref_and_are_unique_per_ref(
    engine: AsyncEngine, kind: str
) -> None:
    await rejects(
        engine,
        f"INSERT INTO principals (tenant_id, kind) VALUES ('{TA}', '{kind}')",
        "check constraint",
        IntegrityError,
    )
    async with engine.connect() as conn:
        ref = (await conn.execute(text("SELECT uuidv7()"))).scalar_one()
        insert = text(
            f"INSERT INTO principals (tenant_id, kind, ref_id) VALUES ('{TA}', '{kind}', :r)"
        )
        await conn.execute(insert, {"r": ref})
        with pytest.raises(IntegrityError, match="principals_local_uq"):
            await conn.execute(insert, {"r": ref})
        await conn.rollback()


async def test_one_everyone_principal_per_tenant(engine: AsyncEngine) -> None:
    async with engine.connect() as conn:
        for tenant in (TA, TB):
            await conn.execute(
                text(f"INSERT INTO principals (tenant_id, kind) VALUES ('{tenant}', 'everyone')")
            )
        with pytest.raises(IntegrityError, match="principals_everyone_uq"):
            await conn.execute(
                text(f"INSERT INTO principals (tenant_id, kind) VALUES ('{TA}', 'everyone')")
            )
        await conn.rollback()


async def test_acl_origin_check(engine: AsyncEngine) -> None:
    sql = f"""INSERT INTO documents (tenant_id, space_id, source_id, external_id, path, acl_origin)
              VALUES ('{TA}', '{SPACE_A}', '{SRC_A}', 'e1', '/p', 'bogus')"""
    await rejects(engine, sql, "check constraint", IntegrityError)


async def test_deleting_document_cascades_to_acl_entries(engine: AsyncEngine) -> None:
    async with engine.connect() as conn:
        doc = (
            await conn.execute(
                text(
                    f"""INSERT INTO documents (tenant_id, space_id, source_id, external_id, path)
                        VALUES ('{TA}', '{SPACE_A}', '{SRC_A}', 'e1', '/p') RETURNING id"""
                )
            )
        ).scalar_one()
        principal = (await conn.execute(text(PRINCIPAL_SQL.format(kind="everyone")))).scalar_one()
        for origin in ("native", "inherited"):
            await conn.execute(
                text(
                    f"""INSERT INTO document_acl_entries
                        (tenant_id, document_id, principal_id, source_id, origin)
                        VALUES ('{TA}', :d, :p, '{SRC_A}', '{origin}')"""
                ),
                {"d": doc, "p": principal},
            )
        count = "SELECT count(*) FROM document_acl_entries WHERE document_id = :d"
        assert (await conn.execute(text(count), {"d": doc})).scalar_one() == 2
        await conn.execute(text("DELETE FROM documents WHERE id = :d"), {"d": doc})
        assert (await conn.execute(text(count), {"d": doc})).scalar_one() == 0
        await conn.rollback()


async def _app_fails(url: str, sql: str) -> None:
    eng = create_async_engine(url)
    try:
        async with eng.connect() as conn:
            with pytest.raises(DBAPIError, match="permission denied"):
                await conn.execute(text(sql))
    finally:
        await eng.dispose()


async def test_vor_app_audit_log_is_append_only(app_role_url: str) -> None:
    eng = create_async_engine(app_role_url)
    try:
        async with eng.begin() as conn:
            await conn.execute(
                text("INSERT INTO audit_log (tenant_id, action) SELECT id, 'probe' FROM tenants")
            )
    finally:
        await eng.dispose()
    for sql in (
        "UPDATE audit_log SET action = 'x'",
        "DELETE FROM audit_log",
        "TRUNCATE audit_log",
        "CREATE TABLE vor_app_probe (x int)",
    ):
        await _app_fails(app_role_url, sql)


@pytest.mark.parametrize(
    "role, ok",
    [
        ("space-owner", True),
        ("member", True),
        ("viewer", True),
        ("admin", False),
        ("editor", False),
    ],
)
async def test_space_member_roles(engine: AsyncEngine, role: str, ok: bool) -> None:
    async with engine.connect() as conn:
        principal: Any = (await conn.execute(text(PRINCIPAL_SQL.format(kind="user")))).scalar_one()
        sql = text(
            f"""INSERT INTO space_members (tenant_id, space_id, principal_id, role)
                VALUES ('{TA}', '{SPACE_A}', :p, '{role}')"""
        )
        if ok:
            await conn.execute(sql, {"p": principal})
        else:
            with pytest.raises(IntegrityError, match="check constraint"):
                await conn.execute(sql, {"p": principal})
        await conn.rollback()
