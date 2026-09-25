"""Запуск веб-интерфейса и управление пользователями из консоли.

    PYTHONPATH=src python3 -m navtelecom.web                        # запустить веб-сервер
    PYTHONPATH=src python3 -m navtelecom.web adduser NAME [--superuser] [--password-stdin]
    PYTHONPATH=src python3 -m navtelecom.web passwd NAME [--password-stdin]
"""
from __future__ import annotations

import argparse
import asyncio
import getpass
import logging
import sys

import asyncpg
from aiohttp import web

from ..config import load_settings
from ..db import create_pool
from . import auth
from .app import USERNAME_RE, build_app


def _read_password(from_stdin: bool) -> str:
    if from_stdin:
        return sys.stdin.readline().rstrip("\n")
    p1 = getpass.getpass("Пароль: ")
    if getpass.getpass("Повторите: ") != p1:
        raise SystemExit("Пароли не совпадают")
    return p1


async def _adduser(dsn: str, name: str, password: str, superuser: bool) -> None:
    conn = await asyncpg.connect(dsn)
    try:
        await conn.execute(
            """
            INSERT INTO web_users (username, password_hash, is_superuser) VALUES ($1, $2, $3)
            """, name, auth.hash_password(password), superuser)
    finally:
        await conn.close()


async def _passwd(dsn: str, name: str, password: str) -> None:
    conn = await asyncpg.connect(dsn)
    try:
        res = await conn.execute("UPDATE web_users SET password_hash = $2 WHERE username = $1",
                                 name, auth.hash_password(password))
        if res.endswith(" 0"):
            raise SystemExit(f"Пользователь {name} не найден")
        await conn.execute(
            "DELETE FROM web_sessions WHERE user_id = (SELECT id FROM web_users WHERE username = $1)", name)
    finally:
        await conn.close()


async def _serve() -> None:
    s = load_settings()
    logging.basicConfig(level=s.log_level, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    pool = await create_pool(s.db_dsn)
    app = build_app(pool, tz=s.web_tz, fuel_slot=s.web_fuel_slot, secure_cookie=s.web_secure_cookie)
    runner = web.AppRunner(app, access_log=None)
    await runner.setup()
    site = web.TCPSite(runner, s.web_host, s.web_port)
    await site.start()
    logging.getLogger("navtelecom.web").info("web UI on http://%s:%s", s.web_host, s.web_port)
    try:
        await asyncio.Event().wait()
    finally:
        await runner.cleanup()
        await pool.close()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="navtelecom.web")
    sub = ap.add_subparsers(dest="cmd")
    a = sub.add_parser("adduser")
    a.add_argument("name")
    a.add_argument("--superuser", action="store_true")
    a.add_argument("--password-stdin", action="store_true")
    p = sub.add_parser("passwd")
    p.add_argument("name")
    p.add_argument("--password-stdin", action="store_true")
    args = ap.parse_args(argv)

    if args.cmd is None:
        asyncio.run(_serve())
        return 0
    if not USERNAME_RE.match(args.name):
        raise SystemExit("Недопустимый логин")
    password = _read_password(args.password_stdin)
    err = auth.validate_password(password)
    if err:
        raise SystemExit(err)
    dsn = load_settings().db_dsn
    if args.cmd == "adduser":
        asyncio.run(_adduser(dsn, args.name, password, args.superuser))
        print(f"Пользователь {args.name} создан" + (" (администратор)" if args.superuser else ""))
    else:
        asyncio.run(_passwd(dsn, args.name, password))
        print(f"Пароль пользователя {args.name} изменён")
    return 0


if __name__ == "__main__":
    sys.exit(main())
