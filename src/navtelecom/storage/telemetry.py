"""Разобранная телеметрия (telemetry)."""
from __future__ import annotations

from typing import Iterable, Optional

import asyncpg

from ..models import TelemetryRow

_INSERT = """
INSERT INTO telemetry (device_id, raw_id, packet_type, msg_number, event_code, recorded_at,
                       valid_nav, lat, lon, altitude_m, speed_kmh, course_deg, satellites,
                       mileage_km, pwr_ext_mv, gsm, params)
VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13, $14, $15, $16, $17)
ON CONFLICT (device_id, msg_number, event_code, recorded_at) DO NOTHING
"""


async def insert_rows(conn: asyncpg.Connection, device_id: int, raw_id: Optional[int],
                      rows: Iterable[TelemetryRow]) -> None:
    args = [
        (device_id, raw_id, r.packet_type, r.msg_number, r.event_code, r.recorded_at,
         r.valid_nav, r.lat, r.lon, r.altitude_m, r.speed_kmh, r.course_deg, r.satellites,
         r.mileage_km, r.pwr_ext_mv, r.gsm, r.params)
        for r in rows
    ]
    if args:
        await conn.executemany(_INSERT, args)
