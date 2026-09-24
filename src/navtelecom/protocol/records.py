"""Разбор телеметрических записей FLEX.

Основная запись (~A, ~T, ~C) — последовательность полей FLEX, для которых установлен
бит в маске, согласованной при подключении (Приложение A.1). Разделителей и длин нет:
размер записи = сумма размеров включённых полей.

Дополнительная запись (~E, ~X, FLEX 2.0) — самоописываемая (Приложение A.2).
"""
from __future__ import annotations

import struct
from typing import Any, Dict, List, Sequence, Tuple

from .fields_table import FIELDS

_FMT = {
    "u8": ("<B", 1), "i8": ("<b", 1),
    "u16": ("<H", 2), "i16": ("<h", 2),
    "u32": ("<I", 4), "i32": ("<i", 4),
    "u64": ("<Q", 8), "i64": ("<q", 8),
    "f32": ("<f", 4), "f64": ("<d", 8),
}


def mask_to_fields(mask: bytes, data_size: int) -> List[int]:
    """Номера полей FLEX, включённых в битовой маске.

    Поле 1 — старший бит первого байта (раздел 1.2.1, «Структура битового поля»).
    """
    fields = []
    for i in range(min(data_size, len(mask) * 8, 255)):
        if mask[i // 8] >> (7 - i % 8) & 1:
            fields.append(i + 1)
    return fields


def fields_to_mask(fields: Sequence[int], data_size: int) -> bytes:
    mask = bytearray((data_size + 7) // 8)
    for n in fields:
        i = n - 1
        mask[i // 8] |= 1 << (7 - i % 8)
    return bytes(mask)


def record_size(fields: Sequence[int]) -> int:
    return sum(FIELDS[n][1] for n in fields)


def _unpack(fmt: str, data: bytes, offset: int):
    code, _ = _FMT[fmt]
    return struct.unpack_from(code, data, offset)[0]


def _clean_float(v: float):
    # NaN/inf недопустимы в JSON — сохраняем как None
    if v != v or v in (float("inf"), float("-inf")):
        return None
    return round(v, 6)


def decode_field(n: int, raw: bytes) -> Dict[str, Any]:
    """Декодирует одно поле FLEX в словарь «имя параметра → значение»."""
    name, size, fmt, _title, subs, bits = FIELDS[n]
    out: Dict[str, Any] = {}

    if n in (53, 66):
        # Бит 15: 1 — значение в % (0..100), 0 — объём в 0,1 л. 0x7FFF — не считывается.
        v = int.from_bytes(raw, "little")
        value = v & 0x7FFF
        if value == 0x7FFF:
            return out
        if v & 0x8000:
            out["can_fuel_lvl" if n == 53 else "can_dfl_level"] = value
        else:
            out["can_fuel_vlm" if n == 53 else "can_dfl_volume"] = value
        return out

    if subs:
        for sname, off, sfmt in subs:
            v = _unpack(sfmt, raw, off)
            out[sname] = _clean_float(v) if sfmt in ("f32", "f64") else v
    if bits:
        # Битовое поле: целое значение (часть до подполей) + разбивка по битам
        bit_bytes = raw if not subs else raw[: min(o for _, o, _ in subs)]
        v = int.from_bytes(bit_bytes, "little")
        out[name] = v
        for bname, lo, hi in bits:
            out[bname] = (v >> lo) & ((1 << (hi - lo + 1)) - 1)
    if not subs and not bits:
        v = _unpack(fmt, raw, 0)
        out[name] = _clean_float(v) if fmt in ("f32", "f64") else v
    return out


def decode_record(data: bytes, fields: Sequence[int], offset: int = 0) -> Tuple[Dict[str, Any], int]:
    """Разбирает одну основную запись. Возвращает (параметры, новое смещение)."""
    params: Dict[str, Any] = {}
    pos = offset
    for n in fields:
        size = FIELDS[n][1]
        chunk = data[pos: pos + size]
        if len(chunk) < size:
            raise ValueError(f"record truncated at field {n}")
        params.update(decode_field(n, chunk))
        pos += size
    return params, pos


# ---------------------------------------------------------------------------
# Дополнительная запись FLEX 2.0 (Приложение A.2)
# ---------------------------------------------------------------------------
_EXT_STATIC = struct.Struct("<IHIBIiiifHf")  # 37 байт статической части v1.0

EXT_DYNAMIC_TYPES = {1: "touch_key", 2: "tacho_card", 3: "rfid"}


def decode_ext_record(data: bytes, offset: int = 0) -> Tuple[Dict[str, Any], int]:
    """Разбирает доп. запись: U16 длина + (версия, длина статики, статика, динамика)."""
    if len(data) - offset < 2:
        raise ValueError("ext record truncated")
    (total,) = struct.unpack_from("<H", data, offset)
    body = data[offset + 2: offset + 2 + total]
    if len(body) < total or total < 2:
        raise ValueError("ext record truncated")
    version, static_len = body[0], body[1]
    static = body[2: 2 + static_len]
    params: Dict[str, Any] = {"ext_version": version}
    if static_len >= _EXT_STATIC.size:
        (msg_number, event_code, t, nav, lvt, lat, lon, alt, speed, course, mileage) = \
            _EXT_STATIC.unpack_from(static, 0)
        params.update(
            msg_number=msg_number, event_code=event_code, time=t,
            nav_state=nav, nav_rcvr_state=nav & 1, valid_nav=(nav >> 1) & 1, sats=nav >> 2,
            last_valid_time=lvt, lat=lat, lon=lon, altitude=alt,
            speed=_clean_float(speed), course=course, mileage=_clean_float(mileage),
        )
    dyn = body[2 + static_len:]
    items = []
    p = 0
    while p + 2 <= len(dyn):
        typ, ln = dyn[p], dyn[p + 1]
        val = dyn[p + 2: p + 2 + ln]
        p += 2 + ln
        kind = EXT_DYNAMIC_TYPES.get(typ, f"type_{typ}")
        if typ in (1, 3) and ln == 8:
            v = int.from_bytes(val, "little")
            params[kind] = v
            params[f"{kind}_hex"] = f"{v:016X}"
        elif typ == 2:
            params[kind] = val.rstrip(b"\x00").decode("ascii", "replace")
            params[f"{kind}_hex"] = val.hex()
        else:
            items.append({"type": typ, "hex": val.hex()})
    if items:
        params["dynamic"] = items
    return params, offset + 2 + total
