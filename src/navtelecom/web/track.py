"""Трек для карты: валидные точки, отсев выбросов GPS, упрощение, стоянки и события."""
from __future__ import annotations

import math
from datetime import date
from typing import Any, Dict, List, Optional, Sequence, Tuple

import asyncpg

from .queries import PERIODS

EVENT_GPS_GO = 5897        # «Объект тронулся с места»
EVENT_GPS_STOP = 5898      # «Объект остановился»

# События, которые не показываем маркерами: служебные, таймеры, «датчик в норме»
# и начало/конец движения (они отображаются как стоянки).
HIDDEN_EVENTS = {
    0xFF00, 0xA002,                    # текущее состояние, запрос текущего состояния
    5897, 5898, 5899,                  # GPS_GO / GPS_STOP / GPS_TIMER
}
HIDDEN_ALIAS_PREFIXES = ("GPS_TIMER", "GPS_COURSE", "GPS_DIST")
HIDDEN_ALIAS_SUFFIXES = ("_N",)        # SH1_N, SH3_N … — возврат датчика в норму

MAX_SPEED_KMH = 250.0      # скорость между точками выше — считаем прыжком GPS
MIN_STOP_SEC = 120         # стоянки короче не показываем
MAX_POINTS = 8000          # предел точек трека, отдаваемых в браузер
MAX_EVENTS = 400
# Допуск упрощения трека (Рамер — Дуглас — Пекер), метры
SIMPLIFY_M = {"day": 3.0, "month": 15.0, "quarter": 30.0}

_TRACK_SQL = """
WITH bounds AS (
    SELECT date_trunc($3, $2::date::timestamp) AS s_local
), per AS (
    SELECT s_local AT TIME ZONE $4 AS s, (s_local + $5::text::interval) AT TIME ZONE $4 AS e
    FROM bounds
)
SELECT extract(epoch FROM t.recorded_at)::bigint AS ts,
       t.lat, t.lon, t.speed_kmh, t.course_deg, t.valid_nav, t.satellites, t.event_code,
       (t.params->>'mileage')::double precision AS mileage,
       e.alias, e.description
FROM telemetry t
CROSS JOIN per
LEFT JOIN event_codes e ON e.code = t.event_code
WHERE t.device_id = $1 AND t.recorded_at >= per.s AND t.recorded_at < per.e
  AND t.packet_type IN ('A', 'T', 'C', 'Q')
ORDER BY t.recorded_at, t.msg_number
"""

_LAST_SQL = """
SELECT extract(epoch FROM t.recorded_at)::bigint AS ts, t.lat, t.lon, t.speed_kmh, t.satellites
FROM telemetry t
WHERE t.device_id = $1 AND t.valid_nav AND abs(t.lat) > 0.01 AND abs(t.lon) > 0.01
ORDER BY t.recorded_at DESC LIMIT 1
"""


def haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371008.8
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(min(1.0, a)))


def _has_fix(lat, lon) -> bool:
    return lat is not None and lon is not None and abs(lat) > 0.01 and abs(lon) > 0.01


def filter_outliers(points: Sequence[Tuple[int, float, float, float]]) -> List[Tuple[int, float, float, float]]:
    """Отбрасывает прыжки GPS: точку, до которой от предыдущей принятой нужна скорость > MAX_SPEED_KMH."""
    kept: List[Tuple[int, float, float, float]] = []
    for p in points:
        if not kept:
            kept.append(p)
            continue
        t0, la0, lo0, _ = kept[-1]
        dt = p[0] - t0
        d = haversine_m(la0, lo0, p[1], p[2])
        if dt <= 0:
            if d < 1.0:
                continue            # дубликат
            if d > 50.0:
                continue            # скачок в ту же секунду
        elif d / dt * 3.6 > MAX_SPEED_KMH:
            continue
        kept.append(p)
    return kept


def simplify(points: List[Tuple[int, float, float, float]], tol_m: float) -> List[Tuple[int, float, float, float]]:
    """Упрощение Рамера — Дугласа — Пекера (итеративно) в локальной плоской проекции."""
    n = len(points)
    if n < 3 or tol_m <= 0:
        return points
    lat0 = math.radians(points[0][1])
    kx, ky = 111320.0 * math.cos(lat0), 110540.0
    xy = [(p[2] * kx, p[1] * ky) for p in points]
    keep = [False] * n
    keep[0] = keep[-1] = True
    stack = [(0, n - 1)]
    while stack:
        a, b = stack.pop()
        (ax, ay), (bx, by) = xy[a], xy[b]
        dx, dy = bx - ax, by - ay
        norm = math.hypot(dx, dy)
        best, idx = 0.0, -1
        for i in range(a + 1, b):
            px, py = xy[i]
            if norm == 0:
                dist = math.hypot(px - ax, py - ay)
            else:
                dist = abs(dy * px - dx * py + bx * ay - by * ax) / norm
            if dist > best:
                best, idx = dist, i
        if best > tol_m and idx > 0:
            keep[idx] = True
            stack.append((a, idx))
            stack.append((idx, b))
    return [p for p, k in zip(points, keep) if k]


def _cap(points: List[Any], limit: int) -> List[Any]:
    if len(points) <= limit:
        return points
    step = len(points) / float(limit - 1)
    out = [points[int(i * step)] for i in range(limit - 1)]
    out.append(points[-1])
    return out


def _event_visible(code: Optional[int], alias: Optional[str]) -> bool:
    if code is None or code in HIDDEN_EVENTS:
        return False
    if alias:
        if alias.startswith(HIDDEN_ALIAS_PREFIXES) or alias.endswith(HIDDEN_ALIAS_SUFFIXES):
            return False
    return True


async def track(conn: asyncpg.Connection, *, device_id: int, period: str, day: date,
                tz: str) -> Dict[str, Any]:
    unit, length, _step = PERIODS[period]
    rows = await conn.fetch(_TRACK_SQL, device_id, day, unit, tz, length)

    raw_pts: List[Tuple[int, float, float, float]] = []
    stops: List[Dict[str, Any]] = []
    events: List[Dict[str, Any]] = []
    open_stop: Optional[Dict[str, Any]] = None
    last_pos: Optional[Tuple[float, float]] = None
    mileages: List[float] = []

    for r in rows:
        ts, lat, lon = r["ts"], r["lat"], r["lon"]
        fix = bool(r["valid_nav"]) and _has_fix(lat, lon)
        if fix:
            raw_pts.append((ts, lat, lon, float(r["speed_kmh"] or 0.0)))
            last_pos = (lat, lon)
        elif _has_fix(lat, lon):
            last_pos = (lat, lon)   # последние валидные координаты из записи без фиксации
        if r["mileage"] is not None and r["mileage"] > 0:
            mileages.append(r["mileage"])

        code = r["event_code"]
        if code == EVENT_GPS_STOP and open_stop is None and last_pos:
            open_stop = {"start": ts, "lat": last_pos[0], "lon": last_pos[1]}
        elif code == EVENT_GPS_GO and open_stop is not None:
            open_stop["end"] = ts
            if open_stop["end"] - open_stop["start"] >= MIN_STOP_SEC:
                stops.append(open_stop)
            open_stop = None
        elif _event_visible(code, r["alias"]) and last_pos:
            events.append({"t": ts * 1000, "lat": last_pos[0], "lon": last_pos[1],
                           "code": code, "alias": r["alias"], "text": r["description"]})

    if open_stop is not None and rows:
        open_stop["end"] = rows[-1]["ts"]
        open_stop["ongoing"] = True
        if open_stop["end"] - open_stop["start"] >= MIN_STOP_SEC:
            stops.append(open_stop)

    pts = filter_outliers(raw_pts)
    dropped = len(raw_pts) - len(pts)
    dist_m = sum(haversine_m(a[1], a[2], b[1], b[2]) for a, b in zip(pts, pts[1:]))
    max_speed = max((p[3] for p in pts), default=None)
    shown = _cap(simplify(pts, SIMPLIFY_M[period]), MAX_POINTS)

    mileage_km = None
    if len(mileages) >= 2 and max(mileages) - min(mileages) >= 0:
        mileage_km = round(max(mileages) - min(mileages), 2)

    last = await conn.fetchrow(_LAST_SQL, device_id)
    seen = await conn.fetchval("SELECT last_seen_at FROM devices WHERE id = $1", device_id)

    return {
        "points": [[t * 1000, round(la, 6), round(lo, 6), round(sp, 1)] for t, la, lo, sp in shown],
        "stats": {
            "raw_points": len(raw_pts), "filtered_out": dropped, "shown_points": len(shown),
            "distance_km": round(dist_m / 1000.0, 2), "mileage_km": mileage_km,
            "max_speed_kmh": None if max_speed is None else round(max_speed, 1),
            "stops": len(stops), "events": len(events),
        },
        "stops": [{"start": s["start"] * 1000, "end": s["end"] * 1000, "lat": s["lat"], "lon": s["lon"],
                   "duration_min": round((s["end"] - s["start"]) / 60.0, 1),
                   "ongoing": s.get("ongoing", False)} for s in stops],
        "events": events[-MAX_EVENTS:],
        "last": None if last is None else {
            "t": last["ts"] * 1000, "lat": last["lat"], "lon": last["lon"],
            "speed_kmh": last["speed_kmh"], "sats": last["satellites"]},
        "last_seen": seen.isoformat() if seen else None,
    }
