#!/usr/bin/env python3
"""Эмулятор терминала Navtelecom для проверки сервера.

Проводит полный сеанс: handshake -> согласование FLEX 3.0 -> ~A (2 записи) -> ~T -> ~C
-> пинг -> ~E, и проверяет ответы сервера.

    PYTHONPATH=src python3 scripts/emulate_terminal.py [host] [port] [imei]
"""
from __future__ import annotations

import socket
import struct
import sys
import time

from navtelecom.protocol import builder
from navtelecom.protocol.checksum import crc8
from navtelecom.protocol.records import fields_to_mask

HOST = sys.argv[1] if len(sys.argv) > 1 else "127.0.0.1"
PORT = int(sys.argv[2]) if len(sys.argv) > 2 else 5600
IMEI = sys.argv[3] if len(sys.argv) > 3 else "860000000000001"

# Поля: номер записи, событие, время, статус, модули1, GSM, навигация, время координат,
# широта, долгота, высота, скорость, курс, пробег, питание осн./рез., входы, выходы, LBS
FIELDS = [1, 2, 3, 4, 5, 7, 8, 9, 10, 11, 12, 13, 14, 15, 19, 20, 29, 31, 77]


def record(idx: int, event: int, t: int, lat_deg: float, lon_deg: float, speed: float) -> bytes:
    lat = int(round(lat_deg * 600000))
    lon = int(round(lon_deg * 600000))
    nav = 0b1 | 0b10 | (12 << 2)                   # приёмник вкл, навигация валидна, 12 спутников
    lbs = struct.pack("<IHHHb", 20561, 7710, 250, 1, -67) + bytes(22) + struct.pack("<I", t)
    return (struct.pack("<IHIBBBB", idx, event, t, 0, 0b10100001, 25, nav)
            + struct.pack("<Iiiif", t, lat, lon, 2150, speed)
            + struct.pack("<Hf", 187, 12345.678)
            + struct.pack("<HH", 12600, 4100)
            + bytes([0b00000101, 0b00000010])
            + lbs)


def flex(body: bytes) -> bytes:
    return body + bytes([crc8(body)])


def recv_exact(s: socket.socket, n: int) -> bytes:
    data = b""
    while len(data) < n:
        chunk = s.recv(n - len(data))
        if not chunk:
            raise ConnectionError("server closed connection")
        data += chunk
    return data


def expect(s: socket.socket, want: bytes, what: str) -> None:
    got = recv_exact(s, len(want))
    status = "OK " if got == want else "FAIL"
    print(f"[{status}] {what}: {got.hex()}")
    if got != want:
        raise SystemExit(1)


def main() -> None:
    now = int(time.time())
    with socket.create_connection((HOST, PORT), timeout=10) as s:
        # 1. handshake
        s.sendall(builder.ntcb(b"*>S:" + IMEI.encode(), recipient_id=1, sender_id=0))
        expect(s, builder.handshake_ack(device_id=0, server_id=1), "handshake *<S")

        # 2. согласование FLEX 3.0
        mask = fields_to_mask(FIELDS, 255)
        s.sendall(builder.ntcb(b"*>FLEX" + bytes([0xB0, 30, 30, 255]) + mask, 1, 0))
        expect(s, builder.flex_negotiation_ack(0, 1, 0xB0, 30, 30), "FLEX *<FLEX 3.0")

        # 3. ~A с двумя записями (Москва, Красная площадь -> рядом)
        recs = record(101, 0x17B0, now - 60, 55.753930, 37.620795, 0.0) + \
            record(102, 0x3002, now - 30, 55.754500, 37.621900, 23.5)
        a = flex(b"~A\x02" + recs)
        # отправляем кусками, как это бывает в TCP
        s.sendall(a[:10]); time.sleep(0.05); s.sendall(a[10:])
        expect(s, builder.ack_archive(2), "~A x2")

        # 4. ~T внеочередное
        s.sendall(flex(b"~T" + struct.pack("<I", 103) + record(103, 0x1001, now - 10, 55.7546, 37.6220, 5.0)))
        expect(s, builder.ack_urgent(103), "~T")

        # 5. ~C текущее состояние (индекс 0, событие 0xFF00)
        s.sendall(flex(b"~C" + record(0, 0xFF00, now, 55.7547, 37.6221, 7.2)))
        expect(s, builder.ack_current(), "~C")

        # 6. пинг — без ответа
        s.sendall(b"\x7f")

        # 7. ~E доп. запись: ключ Touch Memory
        static = struct.pack("<IHIBIiiifHf", 104, 0x2530, now, 0b1 | 0b10 | (9 << 2), now,
                             int(55.7547 * 600000), int(37.6221 * 600000), 2150, 0.0, 0, 12345.7)
        dyn = bytes([1, 8]) + struct.pack("<Q", 0x01A2B3C4D5E6F701)
        body = bytes([10, len(static)]) + static + dyn
        s.sendall(flex(b"~E\x01" + struct.pack("<H", len(body)) + body))
        expect(s, builder.ack_ext_archive(1), "~E")

        # 8. повтор ~A (проверка дедупликации — сервер обязан подтвердить)
        s.sendall(a)
        expect(s, builder.ack_archive(2), "~A repeat (dedup)")
    print("session complete")


if __name__ == "__main__":
    main()
