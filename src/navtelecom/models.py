"""Преобразование разобранной записи FLEX в строку таблицы telemetry."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, Optional

from pydantic import BaseModel


class TelemetryRow(BaseModel):
    packet_type: str
    msg_number: Optional[int] = None
    event_code: Optional[int] = None
    recorded_at: datetime
    valid_nav: Optional[bool] = None
    lat: Optional[float] = None
    lon: Optional[float] = None
    altitude_m: Optional[float] = None
    speed_kmh: Optional[float] = None
    course_deg: Optional[float] = None
    satellites: Optional[int] = None
    mileage_km: Optional[float] = None
    pwr_ext_mv: Optional[int] = None
    gsm: Optional[int] = None
    params: Dict[str, Any]


# Координаты FLEX — в десятитысячных долях минуты: градусы = value / 600000
COORD_DIV = 600000.0


def _ts(v: Any, fallback: datetime) -> datetime:
    if isinstance(v, int) and v > 0:
        try:
            return datetime.fromtimestamp(v, tz=timezone.utc)
        except (OverflowError, OSError, ValueError):
            pass
    return fallback


def telemetry_row(packet_type: str, p: Dict[str, Any],
                  received_at: Optional[datetime] = None) -> TelemetryRow:
    now = received_at or datetime.now(timezone.utc)
    lat = p.get("lat")
    lon = p.get("lon")
    alt = p.get("altitude")
    valid = p.get("valid_nav")
    return TelemetryRow(
        packet_type=packet_type,
        msg_number=p.get("msg_number"),
        event_code=p.get("event_code"),
        recorded_at=_ts(p.get("time"), now),
        valid_nav=None if valid is None else bool(valid),
        lat=None if lat is None else lat / COORD_DIV,
        lon=None if lon is None else lon / COORD_DIV,
        altitude_m=None if alt is None else alt / 10.0,   # дециметры -> метры
        speed_kmh=p.get("speed"),
        course_deg=p.get("course"),
        satellites=p.get("sats"),
        mileage_km=p.get("mileage"),
        pwr_ext_mv=p.get("pwr_ext"),
        gsm=p.get("gsm"),
        params=p,
    )
