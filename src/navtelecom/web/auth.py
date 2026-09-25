"""Пароли (scrypt), сессии и ограничение попыток входа."""
from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import time
from collections import defaultdict, deque
from typing import Deque, Dict, Optional

import asyncpg

SCRYPT_N, SCRYPT_R, SCRYPT_P, SCRYPT_LEN = 2 ** 14, 8, 1, 32
SESSION_TTL_HOURS = 24 * 7
MIN_PASSWORD_LEN = 8


def _b64(b: bytes) -> str:
    return base64.b64encode(b).decode("ascii")


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    dk = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=SCRYPT_N, r=SCRYPT_R,
                        p=SCRYPT_P, dklen=SCRYPT_LEN)
    return f"scrypt${SCRYPT_N}${SCRYPT_R}${SCRYPT_P}${_b64(salt)}${_b64(dk)}"


def verify_password(password: str, stored: str) -> bool:
    try:
        algo, n, r, p, salt_b64, hash_b64 = stored.split("$")
        if algo != "scrypt":
            return False
        expected = base64.b64decode(hash_b64)
        dk = hashlib.scrypt(password.encode("utf-8"), salt=base64.b64decode(salt_b64),
                            n=int(n), r=int(r), p=int(p), dklen=len(expected))
        return hmac.compare_digest(dk, expected)
    except (ValueError, TypeError):
        return False


def validate_password(password: str) -> Optional[str]:
    if not isinstance(password, str) or len(password) < MIN_PASSWORD_LEN:
        return f"Пароль должен быть не короче {MIN_PASSWORD_LEN} символов"
    if len(password) > 256:
        return "Слишком длинный пароль"
    return None


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("ascii")).hexdigest()


async def create_session(conn: asyncpg.Connection, user_id: int, ip: Optional[str],
                         user_agent: Optional[str]) -> str:
    token = secrets.token_urlsafe(32)
    await conn.execute(
        """
        INSERT INTO web_sessions (token_hash, user_id, expires_at, ip, user_agent)
        VALUES ($1, $2, now() + make_interval(hours => $3), $4::inet, $5)
        """,
        _token_hash(token), user_id, SESSION_TTL_HOURS, ip, (user_agent or "")[:300])
    await conn.execute("UPDATE web_users SET last_login_at = now() WHERE id = $1", user_id)
    await conn.execute("DELETE FROM web_sessions WHERE expires_at < now()")
    return token


async def session_user(conn: asyncpg.Connection, token: Optional[str]) -> Optional[asyncpg.Record]:
    if not token or len(token) > 100:
        return None
    return await conn.fetchrow(
        """
        SELECT u.id, u.username, u.is_superuser
        FROM web_sessions s JOIN web_users u ON u.id = s.user_id
        WHERE s.token_hash = $1 AND s.expires_at > now() AND u.is_active
        """,
        _token_hash(token))


async def delete_session(conn: asyncpg.Connection, token: Optional[str]) -> None:
    if token:
        await conn.execute("DELETE FROM web_sessions WHERE token_hash = $1", _token_hash(token))


class LoginThrottle:
    """Не более `limit` неудачных попыток входа с одного IP за `window` секунд."""

    def __init__(self, limit: int = 10, window: int = 900):
        self.limit = limit
        self.window = window
        self._fails: Dict[str, Deque[float]] = defaultdict(deque)

    def _prune(self, ip: str) -> Deque[float]:
        q = self._fails[ip]
        now = time.monotonic()
        while q and now - q[0] > self.window:
            q.popleft()
        return q

    def blocked(self, ip: str) -> bool:
        return len(self._prune(ip)) >= self.limit

    def fail(self, ip: str) -> None:
        self._prune(ip).append(time.monotonic())

    def reset(self, ip: str) -> None:
        self._fails.pop(ip, None)
