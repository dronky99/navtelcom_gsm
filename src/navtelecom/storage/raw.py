"""Сырые пакеты (raw_packets)."""
from __future__ import annotations

from typing import Optional

import asyncpg


async def insert_raw(conn: asyncpg.Connection, *, data: bytes, transport: str, direction: str = "in",
                     device_id: Optional[int] = None, src_ip: Optional[str] = None,
                     src_port: Optional[int] = None, packet_type: Optional[str] = None,
                     parse_error: Optional[str] = None, store_hex: bool = True) -> int:
    return await conn.fetchval(
        """
        INSERT INTO raw_packets (device_id, direction, src_ip, src_port, transport,
                                 packet_type, length, data, hex, parse_error)
        VALUES ($1, $2, $3::inet, $4, $5, $6, $7, $8, $9, $10)
        RETURNING id
        """,
        device_id, direction, src_ip, src_port, transport, packet_type,
        len(data), data, data.hex() if store_hex else None, parse_error,
    )
