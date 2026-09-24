"""Пул подключений asyncpg и применение схемы/миграций.

    PYTHONPATH=src python3 -m navtelecom.db migrate   # применить schema.sql и migrations/*.sql
"""
from __future__ import annotations

import asyncio
import json
import logging
import sys

import asyncpg

from .config import PROJECT_ROOT, load_settings

log = logging.getLogger(__name__)


async def _init_conn(conn: asyncpg.Connection) -> None:
    await conn.set_type_codec("jsonb", encoder=json.dumps, decoder=json.loads, schema="pg_catalog")


async def create_pool(dsn: str) -> asyncpg.Pool:
    return await asyncpg.create_pool(dsn, min_size=1, max_size=10, init=_init_conn)


async def migrate(dsn: str) -> None:
    conn = await asyncpg.connect(dsn)
    try:
        schema = (PROJECT_ROOT / "schema.sql").read_text(encoding="utf-8")
        await conn.execute(schema)
        log.info("schema.sql applied")
        applied = {r["name"] for r in await conn.fetch("SELECT name FROM schema_migrations")}
        for path in sorted((PROJECT_ROOT / "migrations").glob("*.sql")):
            if path.name in applied:
                continue
            async with conn.transaction():
                await conn.execute(path.read_text(encoding="utf-8"))
                await conn.execute("INSERT INTO schema_migrations (name) VALUES ($1)", path.name)
            log.info("migration applied: %s", path.name)
    finally:
        await conn.close()


def _cli(argv) -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    if len(argv) < 2 or argv[1] != "migrate":
        print(__doc__)
        return 2
    asyncio.run(migrate(load_settings().db_dsn))
    return 0


if __name__ == "__main__":
    sys.exit(_cli(sys.argv))
