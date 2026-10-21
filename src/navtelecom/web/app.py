"""Веб-интерфейс: графики телеметрии и управление пользователями (aiohttp)."""
from __future__ import annotations

import logging
import re
from datetime import date
from pathlib import Path

import asyncpg
from aiohttp import web

from . import auth, queries, track

log = logging.getLogger(__name__)

STATIC = Path(__file__).resolve().parent / "static"
COOKIE = "nt_session"
USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{2,64}$")

POOL = web.AppKey("pool", asyncpg.Pool)
THROTTLE = web.AppKey("throttle", auth.LoginThrottle)
CFG = web.AppKey("cfg", dict)
TZ_CACHE = web.AppKey("tz_cache", dict)

PUBLIC_PATHS = {"/login", "/api/login", "/healthz"}
OSM_TILES = "https://tile.openstreetmap.org"


def _client_ip(request: web.Request) -> str:
    return request.remote or "0.0.0.0"


def _json_error(status: int, message: str) -> web.Response:
    return web.json_response({"error": message}, status=status)


@web.middleware
async def security_headers(request: web.Request, handler):
    resp = await handler(request)
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("X-Frame-Options", "DENY")
    # Правила OSM требуют Referer у запросов тайлов — отдаём только origin сайта
    resp.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    resp.headers.setdefault(
        "Content-Security-Policy",
        f"default-src 'self'; img-src 'self' data: {OSM_TILES}; style-src 'self'; script-src 'self'; "
        "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
    # Страницы и статику браузер всегда перепроверяет (304 при неизменном файле),
    # чтобы после обновления не оставался старый app.js
    if request.path.startswith("/static/") or request.path in ("/", "/login"):
        resp.headers.setdefault("Cache-Control", "no-cache")
    return resp


@web.middleware
async def auth_middleware(request: web.Request, handler):
    path = request.path
    if path in PUBLIC_PATHS or path.startswith("/static/"):
        return await handler(request)
    async with request.app[POOL].acquire() as conn:
        user = await auth.session_user(conn, request.cookies.get(COOKIE))
    if user is None:
        if path.startswith("/api/"):
            return _json_error(401, "Требуется вход")
        raise web.HTTPFound("/login")
    request["user"] = user
    # Защита от CSRF: изменяющие запросы — только JSON с заголовком от нашего фронтенда
    if request.method not in ("GET", "HEAD") and request.headers.get("X-Requested-With") != "navtelecom":
        return _json_error(403, "Запрос отклонён")
    return await handler(request)


def _require_superuser(request: web.Request) -> None:
    if not request["user"]["is_superuser"]:
        raise web.HTTPForbidden(text="Недостаточно прав")


async def _body(request: web.Request) -> dict:
    try:
        data = await request.json()
    except Exception:
        raise web.HTTPBadRequest(text="Ожидается JSON")
    if not isinstance(data, dict):
        raise web.HTTPBadRequest(text="Ожидается JSON-объект")
    return data


# --------------------------------------------------------------------------- страницы
async def page_index(request: web.Request) -> web.FileResponse:
    return web.FileResponse(STATIC / "index.html")


async def page_login(request: web.Request) -> web.StreamResponse:
    async with request.app[POOL].acquire() as conn:
        if await auth.session_user(conn, request.cookies.get(COOKIE)):
            raise web.HTTPFound("/")
    return web.FileResponse(STATIC / "login.html")


async def healthz(request: web.Request) -> web.Response:
    return web.json_response({"ok": True})


# --------------------------------------------------------------------------- вход/выход
async def api_login(request: web.Request) -> web.Response:
    ip = _client_ip(request)
    throttle = request.app[THROTTLE]
    if throttle.blocked(ip):
        return _json_error(429, "Слишком много попыток. Попробуйте позже")
    if request.headers.get("X-Requested-With") != "navtelecom":
        return _json_error(403, "Запрос отклонён")
    data = await _body(request)
    username = str(data.get("username", "")).strip()
    password = str(data.get("password", ""))
    async with request.app[POOL].acquire() as conn:
        row = await conn.fetchrow(
            "SELECT id, password_hash, is_active FROM web_users WHERE username = $1", username)
        ok = row is not None and row["is_active"] and auth.verify_password(password, row["password_hash"])
        if not ok:
            if row is None:
                auth.verify_password(password, auth.hash_password("x" * 8))  # выравниваем время ответа
            throttle.fail(ip)
            log.warning("login failed for %r from %s", username, ip)
            return _json_error(401, "Неверный логин или пароль")
        token = await auth.create_session(conn, row["id"], ip, request.headers.get("User-Agent"))
    throttle.reset(ip)
    log.info("login %s from %s", username, ip)
    resp = web.json_response({"ok": True})
    resp.set_cookie(COOKIE, token, httponly=True, samesite="Strict",
                    secure=request.app[CFG]["secure_cookie"],
                    max_age=auth.SESSION_TTL_HOURS * 3600, path="/")
    return resp


async def api_logout(request: web.Request) -> web.Response:
    async with request.app[POOL].acquire() as conn:
        await auth.delete_session(conn, request.cookies.get(COOKIE))
    resp = web.json_response({"ok": True})
    resp.del_cookie(COOKIE, path="/")
    return resp


async def api_me(request: web.Request) -> web.Response:
    u = request["user"]
    return web.json_response({"id": u["id"], "username": u["username"],
                              "is_superuser": u["is_superuser"]})


async def api_change_own_password(request: web.Request) -> web.Response:
    data = await _body(request)
    new = str(data.get("new_password", ""))
    err = auth.validate_password(new)
    if err:
        return _json_error(400, err)
    uid = request["user"]["id"]
    async with request.app[POOL].acquire() as conn:
        cur = await conn.fetchval("SELECT password_hash FROM web_users WHERE id = $1", uid)
        if not auth.verify_password(str(data.get("old_password", "")), cur):
            return _json_error(400, "Текущий пароль указан неверно")
        await conn.execute("UPDATE web_users SET password_hash = $2 WHERE id = $1",
                           uid, auth.hash_password(new))
    return web.json_response({"ok": True})


# --------------------------------------------------------------------------- пользователи
async def api_users(request: web.Request) -> web.Response:
    _require_superuser(request)
    async with request.app[POOL].acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT u.id, u.username, u.is_superuser, u.is_active, u.created_at, u.last_login_at,
                   c.username AS created_by
            FROM web_users u LEFT JOIN web_users c ON c.id = u.created_by ORDER BY u.id
            """)
    return web.json_response([
        {"id": r["id"], "username": r["username"], "is_superuser": r["is_superuser"],
         "is_active": r["is_active"], "created_by": r["created_by"],
         "created_at": r["created_at"].isoformat(),
         "last_login_at": r["last_login_at"].isoformat() if r["last_login_at"] else None}
        for r in rows])


async def api_create_user(request: web.Request) -> web.Response:
    _require_superuser(request)
    data = await _body(request)
    username = str(data.get("username", "")).strip()
    password = str(data.get("password", ""))
    if not USERNAME_RE.match(username):
        return _json_error(400, "Логин: 2–64 символа, латиница, цифры, точка, дефис, подчёркивание")
    err = auth.validate_password(password)
    if err:
        return _json_error(400, err)
    async with request.app[POOL].acquire() as conn:
        try:
            uid = await conn.fetchval(
                """
                INSERT INTO web_users (username, password_hash, is_superuser, created_by)
                VALUES ($1, $2, $3, $4) RETURNING id
                """,
                username, auth.hash_password(password), bool(data.get("is_superuser")),
                request["user"]["id"])
        except asyncpg.UniqueViolationError:
            return _json_error(409, "Такой логин уже существует")
    log.info("user %s created by %s", username, request["user"]["username"])
    return web.json_response({"id": uid}, status=201)


async def api_update_user(request: web.Request) -> web.Response:
    _require_superuser(request)
    uid = int(request.match_info["uid"])
    data = await _body(request)
    me = request["user"]["id"]
    async with request.app[POOL].acquire() as conn:
        async with conn.transaction():
            if await conn.fetchval("SELECT 1 FROM web_users WHERE id = $1", uid) is None:
                return _json_error(404, "Пользователь не найден")
            if "password" in data:
                err = auth.validate_password(str(data["password"]))
                if err:
                    return _json_error(400, err)
                await conn.execute("UPDATE web_users SET password_hash = $2 WHERE id = $1",
                                   uid, auth.hash_password(str(data["password"])))
                await conn.execute("DELETE FROM web_sessions WHERE user_id = $1 AND $1 <> $2", uid, me)
            if "is_active" in data:
                if uid == me and not data["is_active"]:
                    return _json_error(400, "Нельзя отключить самого себя")
                await conn.execute("UPDATE web_users SET is_active = $2 WHERE id = $1",
                                   uid, bool(data["is_active"]))
                if not data["is_active"]:
                    await conn.execute("DELETE FROM web_sessions WHERE user_id = $1", uid)
            if "is_superuser" in data:
                if uid == me and not data["is_superuser"]:
                    return _json_error(400, "Нельзя снять права администратора с самого себя")
                await conn.execute("UPDATE web_users SET is_superuser = $2 WHERE id = $1",
                                   uid, bool(data["is_superuser"]))
            # Должен остаться хотя бы один активный администратор
            if not await conn.fetchval(
                    "SELECT 1 FROM web_users WHERE is_superuser AND is_active LIMIT 1"):
                raise web.HTTPConflict(text="Должен остаться хотя бы один администратор")
    log.info("user id=%s updated by %s: %s", uid, request["user"]["username"],
             sorted(k for k in data if k != "password") + (["password"] if "password" in data else []))
    return web.json_response({"ok": True})


# --------------------------------------------------------------------------- данные
async def api_devices(request: web.Request) -> web.Response:
    async with request.app[POOL].acquire() as conn:
        return web.json_response(await queries.devices(conn))


def _period_args(request: web.Request):
    """device_id, period, date, fuel_slot из запроса; ValueError — неверные параметры."""
    q = request.query
    try:
        device_id = int(q["device_id"])
        period = q.get("period", "day")
        day = date.fromisoformat(q.get("date", date.today().isoformat()))
        fuel_slot = int(q.get("fuel_slot", request.app[CFG]["fuel_slot"]))
    except (KeyError, ValueError):
        raise ValueError
    if period not in queries.PERIODS or not 1 <= fuel_slot <= 16:
        raise ValueError
    return device_id, period, day, fuel_slot


async def _timezone(request: web.Request, conn: asyncpg.Connection) -> str:
    tz = request.query.get("tz", request.app[CFG]["tz"])
    cache = request.app[TZ_CACHE]
    if tz not in cache:
        cache[tz] = await queries.valid_timezone(conn, tz)
    return tz if cache[tz] else request.app[CFG]["tz"]


async def api_series(request: web.Request) -> web.Response:
    try:
        device_id, period, day, fuel_slot = _period_args(request)
    except ValueError:
        return _json_error(400, "Неверные параметры запроса")
    async with request.app[POOL].acquire() as conn:
        tz = await _timezone(request, conn)
        data = await queries.series(conn, device_id=device_id, period=period, day=day,
                                    tz=tz, fuel_slot=fuel_slot)
    return web.json_response(data)


async def api_track(request: web.Request) -> web.Response:
    try:
        device_id, period, day, _ = _period_args(request)
    except ValueError:
        return _json_error(400, "Неверные параметры запроса")
    async with request.app[POOL].acquire() as conn:
        tz = await _timezone(request, conn)
        data = await track.track(conn, device_id=device_id, period=period, day=day, tz=tz)
    return web.json_response(data)


async def api_device_bucket(request: web.Request) -> web.Response:
    """Производительность ковша терминала, м³/ч — для расчёта объёма по времени работы (только администратор)."""
    _require_superuser(request)
    did = int(request.match_info["did"])
    data = await _body(request)
    try:
        rate = float(data["productivity_m3h"])
    except (KeyError, TypeError, ValueError):
        return _json_error(400, "Неверная производительность")
    if not 0 < rate <= 10000:
        return _json_error(400, "Производительность — от 0 до 10 000 м³/ч")
    async with request.app[POOL].acquire() as conn:
        res = await conn.execute(
            "UPDATE devices SET bucket_productivity_m3h = $2 WHERE id = $1", did, rate)
    if res.endswith(" 0"):
        return _json_error(404, "Терминал не найден")
    log.info("bucket productivity device=%s: %.2f m3/h by %s", did, rate, request["user"]["username"])
    return web.json_response({"ok": True})


# ОТКЛЮЧЕНО: параметры ковша для расчёта по счётчику циклов (объём ковша и коэффициент наполнения)
# async def api_device_bucket_cycles(request: web.Request) -> web.Response:
#     """Параметры ковша терминала: объём, м³, и коэффициент наполнения (только администратор)."""
#     _require_superuser(request)
#     did = int(request.match_info["did"])
#     data = await _body(request)
#     try:
#         volume = float(data["volume_m3"])
#         fill = float(data["fill_factor"])
#     except (KeyError, TypeError, ValueError):
#         return _json_error(400, "Неверные параметры ковша")
#     if not (0 < volume <= 50 and 0 < fill <= 2):
#         return _json_error(400, "Объём ковша — от 0 до 50 м³, коэффициент наполнения — от 0 до 2")
#     async with request.app[POOL].acquire() as conn:
#         res = await conn.execute(
#             "UPDATE devices SET bucket_volume_m3 = $2, bucket_fill_factor = $3 WHERE id = $1",
#             did, volume, fill)
#     if res.endswith(" 0"):
#         return _json_error(404, "Терминал не найден")
#     log.info("bucket params device=%s: %.3f m3 x %.2f by %s", did, volume, fill, request["user"]["username"])
#     return web.json_response({"ok": True})


# --------------------------------------------------------------------------- сборка
def build_app(pool: asyncpg.Pool, *, tz: str, fuel_slot: int, secure_cookie: bool) -> web.Application:
    app = web.Application(middlewares=[security_headers, auth_middleware], client_max_size=64 * 1024)
    app[POOL] = pool
    app[THROTTLE] = auth.LoginThrottle()
    app[CFG] = {"tz": tz, "fuel_slot": fuel_slot, "secure_cookie": secure_cookie}
    app[TZ_CACHE] = {}
    app.add_routes([
        web.get("/", page_index),
        web.get("/login", page_login),
        web.get("/healthz", healthz),
        web.post("/api/login", api_login),
        web.post("/api/logout", api_logout),
        web.get("/api/me", api_me),
        web.post("/api/me/password", api_change_own_password),
        web.get("/api/users", api_users),
        web.post("/api/users", api_create_user),
        web.patch("/api/users/{uid:\\d+}", api_update_user),
        web.get("/api/devices", api_devices),
        web.get("/api/series", api_series),
        web.get("/api/track", api_track),
        web.put("/api/devices/{did:\\d+}/bucket", api_device_bucket),
        web.static("/static", STATIC, show_index=False),
    ])
    return app
