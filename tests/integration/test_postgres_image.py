import re

from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from tests.conftest import ROOT, MakeDatabase

DOCKERFILE_TEXT = (ROOT / "postgres" / "Dockerfile").read_text()


async def test_preload_includes_pg_textsearch(make_database: MakeDatabase) -> None:
    engine = create_async_engine(await make_database())
    async with engine.connect() as conn:
        libs = (await conn.execute(text("SHOW shared_preload_libraries"))).scalar_one()
    await engine.dispose()
    assert "pg_textsearch" in libs


async def test_extension_versions(make_database: MakeDatabase) -> None:
    engine = create_async_engine(await make_database())
    async with engine.connect() as conn:
        rows = (await conn.execute(text("SELECT extname, extversion FROM pg_extension"))).all()
    await engine.dispose()
    versions: dict[str, str] = {r[0]: r[1] for r in rows}
    for name in ("vector", "pg_textsearch", "pg_trgm", "unaccent"):
        assert name in versions
    m = re.search(r"^ARG PG_TEXTSEARCH_VERSION=(\S+)$", DOCKERFILE_TEXT, re.M)
    assert m
    assert versions["pg_textsearch"] == m.group(1)
    assert tuple(int(p) for p in versions["vector"].split(".")) >= (0, 8, 7)


async def test_bm25_partial_index_used(make_database: MakeDatabase) -> None:
    engine = create_async_engine(await make_database(), isolation_level="AUTOCOMMIT")
    async with engine.connect() as conn:
        await conn.execute(text("CREATE TABLE d (id int, lang text, t text)"))
        await conn.execute(
            text(
                "INSERT INTO d VALUES (1, 'it', 'Ho ricevuto la fattura del fornitore'),"
                " (2, 'en', 'The invoice was received from the supplier')"
            )
        )
        await conn.execute(
            text(
                "CREATE INDEX d_it ON d USING bm25 (t) WITH (text_config='italian')"
                " WHERE lang = 'it'"
            )
        )
        await conn.execute(text("SET enable_seqscan = off"))
        query = (
            "SELECT id FROM d WHERE lang='it'"
            " ORDER BY t <@> to_bm25query('fattura', 'd_it') LIMIT 5"
        )
        plan = "\n".join(r[0] for r in await conn.execute(text("EXPLAIN " + query)))
        ids = [r[0] for r in await conn.execute(text(query))]
    await engine.dispose()
    assert "Index Scan using d_it" in plan
    assert ids[0] == 1


async def test_hnsw_halfvec_nearest(make_database: MakeDatabase) -> None:
    engine = create_async_engine(await make_database(), isolation_level="AUTOCOMMIT")
    async with engine.connect() as conn:
        await conn.execute(text("CREATE TABLE v (id int, v halfvec(3))"))
        await conn.execute(
            text("INSERT INTO v VALUES (1, '[0,1,0]'), (2, '[1,0,0.1]'), (3, '[0,0,1]')")
        )
        await conn.execute(text("CREATE INDEX v_hnsw ON v USING hnsw (v halfvec_l2_ops)"))
        nearest = (
            await conn.execute(text("SELECT id FROM v ORDER BY v <-> '[1,0,0]' LIMIT 1"))
        ).scalar_one()
    await engine.dispose()
    assert nearest == 2


async def test_roles_and_owner(make_database: MakeDatabase) -> None:
    engine = create_async_engine(await make_database())
    async with engine.connect() as conn:
        roles = (
            await conn.execute(
                text(
                    "SELECT rolname, rolsuper, rolcreatedb, rolcreaterole FROM pg_roles"
                    " WHERE rolname IN ('vor_owner', 'vor_app') ORDER BY rolname"
                )
            )
        ).all()
        owner = (
            await conn.execute(
                text("SELECT pg_get_userbyid(datdba) FROM pg_database WHERE datname = 'vor'")
            )
        ).scalar_one()
    await engine.dispose()
    assert [r[0] for r in roles] == ["vor_app", "vor_owner"]
    assert all(not any(r[1:]) for r in roles)
    assert owner == "vor_owner"
