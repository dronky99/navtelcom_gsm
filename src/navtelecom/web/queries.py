"""Выборки для графиков: агрегирование телеметрии по интервалам за день/месяц/квартал."""
from __future__ import annotations

from datetime import date
from typing import Any, Dict, List

import asyncpg

PERIODS = {
    # период: (date_trunc unit, длина периода, шаг агрегирования, сек)
    "day": ("day", "1 day", 300),
    "month": ("month", "1 month", 3600),
    "quarter": ("quarter", "3 months", 6 * 3600),
}

U32_NONE = 4294967295

# Escort DU-BLE через пользовательские параметры терминала
DU_ANGLE = "user_2u_1"     # угол наклона, градусы 0…180 (32768 — нет данных)
DU_BATTERY = "user_1u_1"   # напряжение батареи датчика, 0,1 В (255 — нет данных)
DU_BT = "user_1u_2"        # состояние Bluetooth: 1 — на связи, 0 — нет

# Цикл работы ковша: накопительный счётчик сработок датчика (программа ComplexEvents)
BUCKET_COUNTER = "user_2u_2"
COUNTER_NONE = 65535        # «нет данных»
COUNTER_MAX_JUMP = 1000     # прирост больше этого между соседними записями — сбой, не циклы
COUNTER_RESET_DROP = 10     # падение до 0 или на столько и больше — сброс/переполнение счётчика
BUCKET_BINS = {"day": "hour", "month": "day", "quarter": "week"}
DUT_ERROR_MIN = 65500     # 65500..65535 — коды ошибок цифрового ДУТ (Приложение Д)

_SERIES_SQL = """
WITH bounds AS (
    SELECT date_trunc($3, $2::date::timestamp) AS s_local
), per AS (
    SELECT s_local AT TIME ZONE $4 AS s,
           (s_local + $5::text::interval) AT TIME ZONE $4 AS e
    FROM bounds
), r AS (
    SELECT floor(extract(epoch FROM t.recorded_at) / $6) * $6 AS b,
           t.recorded_at,
           NULLIF((t.params->>'engine_hours')::bigint, {u32}) AS eh_s,
           NULLIF((t.params->>'can_engine_hours')::bigint, {u32}) AS can_eh_s,
           NULLIF((t.params->>'engine_hours_work')::bigint, {u32}) AS eh_work_s,
           (t.params->>'can_fuel_consumpt')::double precision AS can_fuel_l,
           (t.params->>'fs1')::double precision / 1000.0 AS ble_fuel_l,
           t.pwr_ext_mv / 1000.0 AS pwr_ext_v,
           NULLIF((t.params->>'pwr_int')::int, 65535) / 1000.0 AS pwr_int_v,
           CASE WHEN t.gsm BETWEEN 0 AND 31 THEN t.gsm END AS gsm,
           CASE WHEN (t.params->>$7)::int < {dut_err} THEN (t.params->>$7)::int END AS fuel_lvl,
           NULLIF((t.params->>$8)::int, -128) AS fuel_temp,
           (t.params->>'as1')::double precision AS tilt1,
           (t.params->>'as2')::double precision AS tilt2,
           (t.params->>'as3')::double precision AS tilt3,
           (t.params->>'as4')::double precision AS tilt4,
           CASE WHEN (t.params->>'{du_angle}')::int BETWEEN 0 AND 180
                THEN (t.params->>'{du_angle}')::int END AS du_angle,
           t.valid_nav
    FROM telemetry t, per
    WHERE t.device_id = $1 AND t.recorded_at >= per.s AND t.recorded_at < per.e
      AND t.packet_type IN ('A', 'T', 'C', 'Q')
)
SELECT b::bigint AS b, count(*) AS n,
       max(eh_s) AS eh_s, max(can_eh_s) AS can_eh_s, max(eh_work_s) AS eh_work_s,
       max(can_fuel_l) FILTER (WHERE can_fuel_l > 0) AS can_fuel_l,
       max(ble_fuel_l) FILTER (WHERE ble_fuel_l > 0) AS ble_fuel_l,
       avg(pwr_ext_v) AS pwr_ext_v, min(pwr_ext_v) AS pwr_ext_min, max(pwr_ext_v) AS pwr_ext_max,
       avg(pwr_int_v) AS pwr_int_v, min(pwr_int_v) AS pwr_int_min, max(pwr_int_v) AS pwr_int_max,
       avg(gsm) AS gsm, avg(fuel_lvl) AS fuel_lvl, avg(fuel_temp) AS fuel_temp,
       avg(tilt1) AS tilt1, avg(tilt2) AS tilt2, avg(tilt3) AS tilt3, avg(tilt4) AS tilt4,
       max(du_angle) AS du_angle,
       count(*) FILTER (WHERE valid_nav) AS nav_points
FROM r GROUP BY b ORDER BY b
""".format(u32=U32_NONE, dut_err=DUT_ERROR_MIN, du_angle=DU_ANGLE)

# Значения счётчика циклов за период + последнее значение перед периодом (точка отсчёта)
_BUCKET_SQL = """
WITH per AS (
    SELECT date_trunc($3, $2::date::timestamp) AT TIME ZONE $4 AS s,
           (date_trunc($3, $2::date::timestamp) + $5::text::interval) AT TIME ZONE $4 AS e
), c AS (
    SELECT t.recorded_at, t.msg_number, (t.params->>'{cnt}')::int AS v
    FROM telemetry t, per
    WHERE t.device_id = $1 AND t.recorded_at >= per.s AND t.recorded_at < per.e
      AND t.packet_type IN ('A', 'T', 'C', 'Q') AND t.params ? '{cnt}'
    UNION ALL
    (SELECT t.recorded_at, t.msg_number, (t.params->>'{cnt}')::int
     FROM telemetry t, per
     WHERE t.device_id = $1 AND t.recorded_at < per.s
       AND t.packet_type IN ('A', 'T', 'C', 'Q') AND t.params ? '{cnt}'
     ORDER BY t.recorded_at DESC LIMIT 1)
)
SELECT extract(epoch FROM recorded_at)::bigint AS ts,
       extract(epoch FROM date_trunc($6, recorded_at AT TIME ZONE $4) AT TIME ZONE $4)::bigint AS bin,
       v
FROM c WHERE v <> {none}
ORDER BY recorded_at, msg_number
""".format(cnt=BUCKET_COUNTER, none=COUNTER_NONE)

# Интервалы гистограммы циклов: час / сутки / неделя
_BINS_SQL = """
SELECT extract(epoch FROM g AT TIME ZONE $3)::bigint AS bin
FROM generate_series(date_trunc($4, date_trunc($2, $1::date::timestamp)),
                     date_trunc($2, $1::date::timestamp) + $5::text::interval - interval '1 second',
                     ('1 ' || $4)::interval) AS g
"""

# Состояние датчика DU-BLE на конец периода: последние известные значения
_DU_STATE_SQL = """
WITH per AS (
    SELECT (date_trunc($2, $3::date::timestamp) + $5::text::interval) AT TIME ZONE $4 AS e
)
SELECT
  (SELECT row(extract(epoch FROM t.recorded_at)::bigint, (t.params->>'{bat}')::int)
     FROM telemetry t, per
    WHERE t.device_id = $1 AND t.recorded_at < per.e AND t.packet_type IN ('A', 'T', 'C', 'Q')
      AND (t.params->>'{bat}')::int BETWEEN 1 AND 254
    ORDER BY t.recorded_at DESC LIMIT 1) AS bat,
  (SELECT row(extract(epoch FROM t.recorded_at)::bigint, (t.params->>'{bt}')::int)
     FROM telemetry t, per
    WHERE t.device_id = $1 AND t.recorded_at < per.e AND t.packet_type IN ('A', 'T', 'C', 'Q')
      AND t.params ? '{bt}'
    ORDER BY t.recorded_at DESC LIMIT 1) AS bt
""".format(bat=DU_BATTERY, bt=DU_BT)

_BOUNDS_SQL = """
SELECT extract(epoch FROM date_trunc($2, $1::date::timestamp) AT TIME ZONE $3)::bigint AS s,
       extract(epoch FROM (date_trunc($2, $1::date::timestamp) + $4::text::interval) AT TIME ZONE $3)::bigint AS e
"""


def _r(v, nd=3):
    return None if v is None else round(float(v), nd)


def _counter(rows, key: str, scale: float = 1.0) -> Dict[str, Any]:
    """Накопительный счётчик: значения по интервалам, приращения, итог за период."""
    pts = [(r["b"] * 1000, r[key] / scale) for r in rows if r[key] is not None]
    inc = []
    for (t0, v0), (t1, v1) in zip(pts, pts[1:]):
        d = v1 - v0
        inc.append((t1, d if d >= 0 else None, (t1 - t0) / 3.6e6))
    total = None
    if len(pts) >= 2:
        total = sum(d for _, d, _ in inc if d is not None)
    return {
        "points": [[t, _r(v)] for t, v in pts],
        "increments": [[t, _r(d)] for t, d, _ in inc],
        "rate": [[t, _r(d / h) if d is not None and h > 0 else None] for t, d, h in inc],
        "total": _r(total),
        "last": _r(pts[-1][1]) if pts else None,
    }


def cycle_increments(points) -> List[tuple]:
    """[(ts, значение счётчика)] по времени → [(индекс точки, прирост циклов)].

    Первая точка — точка отсчёта. Небольшое падение (запоздавшая запись) пропускается,
    падение до 0 или на COUNTER_RESET_DROP и больше — сброс/переполнение: считаем от нуля.
    Скачок больше COUNTER_MAX_JUMP — сбой: новая точка отсчёта без циклов.
    """
    out: List[tuple] = []
    prev = None
    for i, (_, v) in enumerate(points):
        if prev is None:
            prev = v
            continue
        d = v - prev
        if 0 <= d <= COUNTER_MAX_JUMP:
            if d:
                out.append((i, d))
            prev = v
        elif d > COUNTER_MAX_JUMP:
            prev = v
        elif v == 0 or -d >= COUNTER_RESET_DROP:
            if 0 < v <= COUNTER_MAX_JUMP:
                out.append((i, v))
            prev = v
    return out


async def bucket_cycles(conn: asyncpg.Connection, *, device_id: int, period: str, day: date,
                        tz: str, start: int, end: int) -> Dict[str, Any]:
    """Циклы ковша за период по счётчику BUCKET_COUNTER, по интервалам; параметры ковша терминала."""
    unit, length, _ = PERIODS[period]
    bin_unit = BUCKET_BINS[period]
    rows = await conn.fetch(_BUCKET_SQL, device_id, day, unit, tz, length, bin_unit)
    cfg = await conn.fetchrow(
        "SELECT bucket_volume_m3, bucket_fill_factor FROM devices WHERE id = $1", device_id)
    in_period = [r for r in rows if r["ts"] >= start]
    res: Dict[str, Any] = {
        "source": BUCKET_COUNTER, "bin": bin_unit, "has_data": bool(in_period),
        "total": None, "bins": [], "ranges": [],
        "counter": rows[-1]["v"] if rows else None,
        "counter_t": rows[-1]["ts"] * 1000 if rows else None,
        "volume_m3": cfg["bucket_volume_m3"] if cfg else None,
        "fill_factor": cfg["bucket_fill_factor"] if cfg else 1.0,
    }
    if not in_period:
        return res
    bins = [r["bin"] for r in await conn.fetch(_BINS_SQL, day, unit, tz, bin_unit, length)]
    counts = dict.fromkeys(bins, 0)
    for i, inc in cycle_increments([(r["ts"], r["v"]) for r in rows]):
        if rows[i]["ts"] >= start:
            counts[rows[i]["bin"]] = counts.get(rows[i]["bin"], 0) + inc
    edges = [max(b, start) for b in bins] + [end]
    for k, b in enumerate(bins):
        s0, e0 = edges[k], edges[k + 1]
        res["bins"].append([(s0 + e0) * 500, counts[b]])
        res["ranges"].append([s0 * 1000, e0 * 1000])
    res["total"] = sum(counts.values())
    return res


def _series(rows, key: str, nd: int = 3) -> List[list]:
    return [[r["b"] * 1000, _r(r[key], nd)] for r in rows if r[key] is not None]


async def devices(conn: asyncpg.Connection) -> List[Dict[str, Any]]:
    rows = await conn.fetch(
        """
        SELECT d.id, d.imei, d.name, d.model, d.last_seen_at, count(t.id) AS records
        FROM devices d LEFT JOIN telemetry t ON t.device_id = d.id
        WHERE d.is_active GROUP BY d.id ORDER BY d.last_seen_at DESC NULLS LAST
        """)
    return [{"id": r["id"], "imei": r["imei"], "name": r["name"] or r["imei"],
             "model": r["model"], "records": r["records"],
             "last_seen": r["last_seen_at"].isoformat() if r["last_seen_at"] else None}
            for r in rows]


async def series(conn: asyncpg.Connection, *, device_id: int, period: str, day: date,
                 tz: str, fuel_slot: int) -> Dict[str, Any]:
    unit, length, step = PERIODS[period]
    lvl_key = f"rs485fuel_level{fuel_slot}"
    temp_key = f"rs485fuel_temp{fuel_slot}"
    rows = await conn.fetch(_SERIES_SQL, device_id, day, unit, tz, length, step, lvl_key, temp_key)
    b = await conn.fetchrow(_BOUNDS_SQL, day, unit, tz, length)

    # Моточасы: берём первый источник, в котором есть данные
    motohours = None
    for key, label in (("eh_s", "Моточасы по датчику работы (поле 37)"),
                       ("can_eh_s", "Моточасы по CAN (поле 67)"),
                       ("eh_work_s", "Моточасы под нагрузкой (поле 205)")):
        c = _counter(rows, key, 3600.0)
        if c["points"] and (c["last"] or 0) > 0:
            motohours = dict(c, source=label)
            break

    fuel = None
    for key, label in (("can_fuel_l", "CAN: полный расход топлива (поле 54)"),
                       ("ble_fuel_l", "BLE-расходомер fs1")):
        c = _counter(rows, key)
        if c["points"]:
            fuel = dict(c, source=label)
            break

    tilt = {f"as{i}": _series(rows, f"tilt{i}", 1) for i in range(1, 5)}
    tilt = {k: v for k, v in tilt.items() if v}
    du = _series(rows, "du_angle", 0)
    if du:
        tilt = {"du": du, **tilt}

    st = await conn.fetchrow(_DU_STATE_SQL, device_id, unit, day, tz, length)
    sensor = {
        "battery_v": None if st["bat"] is None else round(st["bat"][1] / 10.0, 1),
        "battery_t": None if st["bat"] is None else st["bat"][0] * 1000,
        "bt_online": None if st["bt"] is None else st["bt"][1] == 1,
        "bt_t": None if st["bt"] is None else st["bt"][0] * 1000,
    }

    return {
        "period": {"start": b["s"] * 1000, "end": b["e"] * 1000, "step_sec": step,
                   "kind": period, "tz": tz},
        "records": sum(r["n"] for r in rows),
        "motohours": motohours,
        "fuel_consumption": fuel,
        "bucket_cycles": await bucket_cycles(conn, device_id=device_id, period=period, day=day,
                                             tz=tz, start=b["s"], end=b["e"]),
        "position": {"points_with_fix": sum(r["nav_points"] for r in rows)},
        "power": {
            "ext": _series(rows, "pwr_ext_v"), "ext_min": _series(rows, "pwr_ext_min"),
            "ext_max": _series(rows, "pwr_ext_max"),
            "int": _series(rows, "pwr_int_v"), "int_min": _series(rows, "pwr_int_min"),
            "int_max": _series(rows, "pwr_int_max"),
        },
        "gsm": _series(rows, "gsm", 1),
        "fuel_level": {"slot": fuel_slot, "level": _series(rows, "fuel_lvl", 1),
                       "temp": _series(rows, "fuel_temp", 1)},
        "tilt": tilt,
        "tilt_sensor": sensor,
    }


async def valid_timezone(conn: asyncpg.Connection, tz: str) -> bool:
    return bool(await conn.fetchval("SELECT 1 FROM pg_timezone_names WHERE name = $1", tz))
