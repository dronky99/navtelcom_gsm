"""Выделение пакетов NTCB / FLEX из TCP-потока.

Первый байт определяет тип сообщения (раздел 1.2):
  '@'  (0x40) — NTCB: 16-байтовый заголовок + данные;
  '~'  (0x7E) — FLEX: без длины, размер зависит от типа пакета и маски полей;
  0x7F        — пинг FLEX (1 байт, ответ не нужен).

Все функции чистые: получают буфер и контекст, возвращают (пакет, сколько байт съедено)
или None, если данных пока не хватает. Порча данных — ProtocolError с числом байт,
которые нужно отбросить для ресинхронизации.
"""
from __future__ import annotations

import struct
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple

from . import constants as C
from .checksum import crc8, xor_sum
from .records import decode_ext_record, decode_record, mask_to_fields, record_size


class ProtocolError(Exception):
    def __init__(self, message: str, skip: int = 1, raw: bytes = b""):
        super().__init__(message)
        self.skip = max(1, skip)
        self.raw = raw


# ---------------------------------------------------------------------------
# Пакеты
# ---------------------------------------------------------------------------
@dataclass
class NtcbPacket:
    raw: bytes
    recipient_id: int
    sender_id: int
    payload: bytes

    kind: str = "ntcb"


@dataclass
class Handshake:
    raw: bytes
    recipient_id: int
    sender_id: int
    ident: str          # строка идентификатора (содержит IMEI)

    kind: str = "handshake"

    @property
    def imei(self) -> str:
        digits = "".join(ch for ch in self.ident if ch.isdigit())
        return digits[-15:] if len(digits) >= 15 else self.ident.strip("\x00 ")


@dataclass
class FlexNegotiation:
    raw: bytes
    recipient_id: int
    sender_id: int
    protocol: int
    protocol_version: int
    struct_version: int
    data_size: int
    mask: bytes

    kind: str = "flex_negotiation"

    @property
    def fields(self) -> List[int]:
        return mask_to_fields(self.mask, self.data_size)


@dataclass
class FlexPing:
    raw: bytes = b"\x7f"
    kind: str = "ping"


@dataclass
class FlexPacket:
    raw: bytes
    type: str                        # 'A', 'T', 'C', 'E', 'X'
    records: List[Dict[str, Any]] = field(default_factory=list)
    event_index: Optional[int] = None  # для ~T / ~X
    count: Optional[int] = None        # для ~A / ~E

    kind: str = "flex"


# ---------------------------------------------------------------------------
# NTCB
# ---------------------------------------------------------------------------
_HDR = struct.Struct("<4sIIHBB")


def parse_ntcb(buf: bytes):
    if len(buf) < C.NTCB_HEADER_LEN:
        return None
    pre, idr, ids, n, csd, csp = _HDR.unpack_from(buf, 0)
    if pre != C.NTCB_PREAMBLE:
        raise ProtocolError("bad NTCB preamble", 1)
    if xor_sum(buf[:15]) != csp:
        raise ProtocolError("bad NTCB header checksum", 1, bytes(buf[:16]))
    total = C.NTCB_HEADER_LEN + n
    if len(buf) < total:
        return None
    payload = bytes(buf[C.NTCB_HEADER_LEN:total])
    raw = bytes(buf[:total])
    if xor_sum(payload) != csd:
        raise ProtocolError("bad NTCB data checksum", total, raw)

    if payload.startswith(C.HANDSHAKE_REQ):
        ident = payload[len(C.HANDSHAKE_REQ):]
        if ident.startswith(b":"):
            ident = ident[1:]
        return Handshake(raw, idr, ids, ident.decode("ascii", "replace")), total

    if payload.startswith(C.FLEX_NEG_REQ):
        p = payload[len(C.FLEX_NEG_REQ):]
        if len(p) < 4:
            raise ProtocolError("short *>FLEX", total, raw)
        protocol, pver, sver, data_size = p[0], p[1], p[2], p[3]
        mask = p[4: 4 + (data_size + 7) // 8]
        return FlexNegotiation(raw, idr, ids, protocol, pver, sver, data_size, mask), total

    return NtcbPacket(raw, idr, ids, payload), total


# ---------------------------------------------------------------------------
# FLEX
# ---------------------------------------------------------------------------
def _check_crc(buf: bytes, end: int) -> bytes:
    """end — индекс байта CRC. Возвращает сырой пакет (включая CRC)."""
    raw = bytes(buf[: end + 1])
    if crc8(raw[:-1]) != raw[-1]:
        raise ProtocolError(f"bad CRC8 in ~{chr(raw[1])}", end + 1, raw)
    return raw


def parse_flex(buf: bytes, fields: Optional[Sequence[int]]):
    if len(buf) < 2:
        return None
    t = buf[1]

    if t in (C.PKT_ARCHIVE, C.PKT_URGENT, C.PKT_CURRENT):
        if not fields:
            raise ProtocolError("FLEX telemetry before negotiation", len(buf), bytes(buf))
        rsize = record_size(fields)

    if t == C.PKT_ARCHIVE:            # ~A <size:U8> <records> <crc8>
        if len(buf) < 3:
            return None
        cnt = buf[2]
        end = 3 + cnt * rsize
        if end + 1 > C.MAX_FLEX_PACKET:
            raise ProtocolError("~A too large", 2)
        if len(buf) < end + 1:
            return None
        raw = _check_crc(buf, end)
        recs, pos = [], 3
        for _ in range(cnt):
            r, pos = decode_record(raw, fields, pos)
            recs.append(r)
        return FlexPacket(raw, "A", recs, count=cnt), end + 1

    if t == C.PKT_URGENT:             # ~T <index:U32> <record> <crc8>
        end = 6 + rsize
        if len(buf) < end + 1:
            return None
        raw = _check_crc(buf, end)
        (idx,) = struct.unpack_from("<I", raw, 2)
        r, _ = decode_record(raw, fields, 6)
        return FlexPacket(raw, "T", [r], event_index=idx), end + 1

    if t == C.PKT_CURRENT:            # ~C <record> <crc8>
        end = 2 + rsize
        if len(buf) < end + 1:
            return None
        raw = _check_crc(buf, end)
        r, _ = decode_record(raw, fields, 2)
        return FlexPacket(raw, "C", [r]), end + 1

    if t == C.PKT_EXT_ARCHIVE:        # ~E <count:U8> { <len:U16> <data> }* <crc8>
        if len(buf) < 3:
            return None
        cnt = buf[2]
        pos = 3
        for _ in range(cnt):
            if len(buf) < pos + 2:
                return None
            (ln,) = struct.unpack_from("<H", buf, pos)
            pos += 2 + ln
            if pos > C.MAX_FLEX_PACKET:
                raise ProtocolError("~E too large", 2)
        if len(buf) < pos + 1:
            return None
        raw = _check_crc(buf, pos)
        recs, p = [], 3
        for _ in range(cnt):
            r, p = decode_ext_record(raw, p)
            recs.append(r)
        return FlexPacket(raw, "E", recs, count=cnt), pos + 1

    if t == C.PKT_EXT_URGENT:         # ~X <index:U32> <len:U16> <data> <crc8>
        if len(buf) < 8:
            return None
        (ln,) = struct.unpack_from("<H", buf, 6)
        end = 8 + ln
        if len(buf) < end + 1:
            return None
        raw = _check_crc(buf, end)
        (idx,) = struct.unpack_from("<I", raw, 2)
        r, _ = decode_ext_record(raw, 6)
        return FlexPacket(raw, "X", [r], event_index=idx), end + 1

    # Служебные сообщения FLEX 2.0 (~Q, ~I, ~N, ...) без описания длины —
    # границу пакета определить нельзя: отбрасываем буфер до следующего маркера.
    raise ProtocolError(f"unsupported FLEX message ~{chr(t) if 32 <= t < 127 else hex(t)}",
                        _next_marker(buf, 1), bytes(buf[: _next_marker(buf, 1)]))


def _next_marker(buf: bytes, start: int) -> int:
    for i in range(start, len(buf)):
        if buf[i] in (C.NTCB_START, C.FLEX_START, C.FLEX_PING):
            return i
    return len(buf)


# ---------------------------------------------------------------------------
# Общая точка входа
# ---------------------------------------------------------------------------
def next_packet(buf: bytes, fields: Optional[Sequence[int]]) -> Optional[Tuple[Any, int]]:
    """Извлекает следующий пакет из начала буфера.

    Возвращает (packet, consumed) или None, если нужно больше данных.
    Бросает ProtocolError(skip=N) — вызывающий код отбрасывает N байт.
    """
    if not buf:
        return None
    b0 = buf[0]
    if b0 == C.FLEX_PING:
        return FlexPing(), 1
    if b0 == C.NTCB_START:
        return parse_ntcb(buf)
    if b0 == C.FLEX_START:
        return parse_flex(buf, fields)
    skip = _next_marker(buf, 1)
    raise ProtocolError("garbage before packet marker", skip, bytes(buf[:skip]))
