"""Сборка ответов и команд сервера."""
from __future__ import annotations

import struct

from . import constants as C
from .checksum import crc8, xor_sum


def ntcb(payload: bytes, recipient_id: int, sender_id: int,
         preamble: bytes = C.NTCB_PREAMBLE) -> bytes:
    """Пакет NTCB: 16-байтовый заголовок + данные (раздел 1.1)."""
    hdr = struct.pack("<4sIIH", preamble, recipient_id, sender_id, len(payload))
    hdr += bytes([xor_sum(payload)])
    hdr += bytes([xor_sum(hdr)])
    return hdr + payload


# --- Ответы на сообщения устройства. Идентификаторы меняются местами: -----------
# в пакете устройства recipient = сервер, sender = устройство.

def handshake_ack(device_id: int, server_id: int) -> bytes:
    return ntcb(C.HANDSHAKE_ACK, recipient_id=device_id, sender_id=server_id)


def flex_negotiation_ack(device_id: int, server_id: int, protocol: int,
                         protocol_version: int, struct_version: int) -> bytes:
    payload = C.FLEX_NEG_ACK + bytes([protocol, protocol_version, struct_version])
    return ntcb(payload, recipient_id=device_id, sender_id=server_id)


def _flex(body: bytes) -> bytes:
    return body + bytes([crc8(body)])


def ack_archive(count: int) -> bytes:           # ~A<size><crc8>
    return _flex(b"~A" + bytes([count & 0xFF]))


def ack_urgent(event_index: int) -> bytes:      # ~T<eventindex><crc8>
    return _flex(b"~T" + struct.pack("<I", event_index))


def ack_current() -> bytes:                     # ~C<crc8>
    return _flex(b"~C")


def ack_ext_archive(count: int) -> bytes:       # ~E<count><crc8>
    return _flex(b"~E" + bytes([count & 0xFF]))


def ack_ext_urgent(event_index: int) -> bytes:  # ~X<eventindex><crc8>
    return _flex(b"~X" + struct.pack("<I", event_index))


def ntcb_command(text: str, device_id: int, server_id: int) -> bytes:
    """Текстовая команда NTCB, например '*?V', '*!1Y', '*!SYNC'."""
    return ntcb(text.encode("ascii"), recipient_id=device_id, sender_id=server_id)


def settime_command(offset_sec: int, device_id: int, server_id: int) -> bytes:
    """Корректировка часов терминала: *!SETTIME <±сек> (раздел 2.1 протокола)."""
    return ntcb_command(f"*!SETTIME {int(offset_sec):+d}", device_id, server_id)
