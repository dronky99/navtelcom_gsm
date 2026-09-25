"""Терминалы (devices) и назначение пользовательских параметров."""
from __future__ import annotations

from typing import Dict, Optional, Tuple

import asyncpg


async def get_device(conn: asyncpg.Connection, imei: str) -> Optional[asyncpg.Record]:
    return await conn.fetchrow("SELECT * FROM devices WHERE imei = $1", imei)


async def upsert_on_handshake(conn: asyncpg.Connection, *, imei: str, ip: Optional[str],
                              transport: str, ntcb_device_id: int, ntcb_server_id: int) -> int:
    return await conn.fetchval(
        """
        INSERT INTO devices (imei, last_seen_at, last_ip, last_transport, ntcb_device_id, ntcb_server_id)
        VALUES ($1, now(), $2::inet, $3, $4, $5)
        ON CONFLICT (imei) DO UPDATE SET
            last_seen_at = now(), last_ip = EXCLUDED.last_ip, last_transport = EXCLUDED.last_transport,
            ntcb_device_id = EXCLUDED.ntcb_device_id, ntcb_server_id = EXCLUDED.ntcb_server_id
        RETURNING id
        """,
        imei, ip, transport, ntcb_device_id, ntcb_server_id,
    )


async def save_flex_settings(conn: asyncpg.Connection, device_id: int, *, protocol_version: int,
                             struct_version: int, data_size: int, mask: bytes) -> None:
    await conn.execute(
        """
        UPDATE devices SET flex_protocol_version = $2, flex_struct_version = $3,
                           flex_data_size = $4, flex_mask = $5, last_seen_at = now()
        WHERE id = $1
        """,
        device_id, protocol_version, struct_version, data_size, mask,
    )


async def touch(conn: asyncpg.Connection, device_id: int) -> None:
    await conn.execute("UPDATE devices SET last_seen_at = now() WHERE id = $1", device_id)


async def user_param_map(conn: asyncpg.Connection, device_id: int) -> Dict[int, Tuple[Optional[str], str]]:
    """flex_field -> (alias, value_type) для полей 207–255 этого терминала."""
    rows = await conn.fetch(
        "SELECT flex_field, alias, value_type FROM device_user_params WHERE device_id = $1", device_id)
    return {r["flex_field"]: (r["alias"], r["value_type"]) for r in rows}


async def save_clock_offset(conn: asyncpg.Connection, device_id: int, offset: int) -> None:
    await conn.execute(
        "UPDATE devices SET clock_offset_sec = $2, clock_checked_at = now() WHERE id = $1",
        device_id, offset)


async def time_sync_allowed(conn: asyncpg.Connection, device_id: int, cooldown_sec: int) -> bool:
    """True, если поправку этому терминалу не отправляли последние cooldown_sec секунд."""
    return bool(await conn.fetchval(
        """
        SELECT time_sync_at IS NULL OR time_sync_at < now() - make_interval(secs => $2)
        FROM devices WHERE id = $1
        """, device_id, cooldown_sec))


async def mark_time_sync(conn: asyncpg.Connection, device_id: int, offset: int) -> None:
    await conn.execute(
        """
        UPDATE devices SET time_sync_at = now(), time_sync_offset = $2, time_sync_result = NULL
        WHERE id = $1
        """, device_id, offset)


async def save_time_sync_result(conn: asyncpg.Connection, device_id: int, result: str) -> None:
    await conn.execute("UPDATE devices SET time_sync_result = $2 WHERE id = $1", device_id, result[:32])
