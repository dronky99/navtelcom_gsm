"""Контрольные суммы протокола.

* XOR — заголовок NTCB (раздел 1.1).
* CRC8 (полином 0x31, начальное значение 0xFF) — пакеты FLEX (Приложение Б).
"""
from __future__ import annotations


def xor_sum(data: bytes) -> int:
    s = 0
    for b in data:
        s ^= b
    return s


def _make_crc8_table() -> bytes:
    table = bytearray(256)
    for i in range(256):
        crc = i
        for _ in range(8):
            crc = ((crc << 1) ^ 0x31) & 0xFF if crc & 0x80 else (crc << 1) & 0xFF
        table[i] = crc
    return bytes(table)


_CRC8_TABLE = _make_crc8_table()


def crc8(data: bytes) -> int:
    crc = 0xFF
    for b in data:
        crc = _CRC8_TABLE[crc ^ b]
    return crc
