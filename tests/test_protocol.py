"""Тесты протокольного слоя на примерах из «Протокол NTCB/FLEX v6.1», Приложение A.3.

Запуск: PYTHONPATH=src python3 -m unittest discover -s tests -v
"""
import struct
import unittest

from navtelecom.protocol import builder
from navtelecom.protocol.checksum import crc8, xor_sum
from navtelecom.protocol.fields_table import FIELDS
from navtelecom.protocol.parser import (
    FlexNegotiation, FlexPacket, FlexPing, Handshake, ProtocolError, next_packet,
)
from navtelecom.protocol.records import (
    decode_field, fields_to_mask, mask_to_fields, record_size,
)

# Пример пакета согласования FLEX 2.0 (A.3)
NEG_EXAMPLE = bytes([
    0x40, 0x4E, 0x54, 0x43, 0x01, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x1A, 0x00, 0x1B, 0x19,
    0x2A, 0x3E, 0x46, 0x4C, 0x45, 0x58, 0xB0, 0x14, 0x14, 0x7A, 0xF2, 0x00, 0x20,
]) + bytes(13)

# Пример пакета телеметрии FLEX 2.0 (A.3)
A_EXAMPLE = bytes([
    0x7E, 0x41, 0x01, 0x1E, 0x00, 0x00, 0x00, 0xB0, 0x17, 0xE1, 0x1D, 0x74, 0x56,
    0x00, 0x1F, 0x14, 0x2F, 0x24,
])

# Пример дополнительного пакета FLEX 2.0 (A.3)
E_EXAMPLE = bytes.fromhex(
    "7e4501" "3900" "0a25" "10000000" "3025" "0537d755" "33" "ec36d755" "7e2df901" "3bcc1401"
    "0f070000" "00000000" "0000" "00000000" "0210" "12" + "00" * 14 + "34" "9a"
)


def handshake_packet(imei="351234567890123", idr=1, ids=0):
    payload = b"*>S:" + imei.encode()
    return builder.ntcb(payload, recipient_id=idr, sender_id=ids)


class TestChecksums(unittest.TestCase):
    def test_ntcb_header_example(self):
        self.assertEqual(xor_sum(NEG_EXAMPLE[16:]), 0x1B)
        self.assertEqual(xor_sum(NEG_EXAMPLE[:15]), 0x19)

    def test_crc8_examples(self):
        self.assertEqual(crc8(A_EXAMPLE[:-1]), 0x24)
        self.assertEqual(crc8(E_EXAMPLE[:-1]), 0x9A)

    def test_builder_reproduces_header(self):
        self.assertEqual(builder.ntcb(NEG_EXAMPLE[16:], 1, 0), NEG_EXAMPLE)


class TestFieldTable(unittest.TestCase):
    def test_all_fields_present(self):
        self.assertEqual(sorted(FIELDS), list(range(1, 256)))

    def test_known_sizes(self):
        # Сверка с PDF, Приложение A.1
        expected = {1: 4, 2: 2, 3: 4, 4: 1, 5: 1, 8: 1, 10: 4, 13: 4, 70: 8, 73: 16,
                    77: 37, 84: 3, 93: 3, 94: 6, 97: 48, 100: 2, 104: 1, 146: 3, 204: 5, 255: 8}
        for n, size in expected.items():
            self.assertEqual(FIELDS[n][1], size, n)

    def test_mask_roundtrip(self):
        fields = [1, 2, 3, 4, 7, 19, 70, 122, 255]
        self.assertEqual(mask_to_fields(fields_to_mask(fields, 255), 255), fields)


class TestNtcb(unittest.TestCase):
    def test_negotiation_example(self):
        pkt, used = next_packet(NEG_EXAMPLE, None)
        self.assertIsInstance(pkt, FlexNegotiation)
        self.assertEqual(used, len(NEG_EXAMPLE))
        self.assertEqual((pkt.protocol, pkt.protocol_version, pkt.struct_version, pkt.data_size),
                         (0xB0, 20, 20, 122))
        self.assertEqual(pkt.fields, [1, 2, 3, 4, 7, 19])

    def test_handshake(self):
        raw = handshake_packet()
        pkt, used = next_packet(raw, None)
        self.assertIsInstance(pkt, Handshake)
        self.assertEqual(pkt.imei, "351234567890123")
        self.assertEqual((pkt.recipient_id, pkt.sender_id), (1, 0))
        self.assertEqual(used, len(raw))

    def test_handshake_ack_swaps_ids(self):
        ack = builder.handshake_ack(device_id=0, server_id=1)
        self.assertEqual(ack[:4], b"@NTC")
        self.assertEqual(struct.unpack_from("<II", ack, 4), (0, 1))
        self.assertEqual(ack[16:], b"*<S")

    def test_partial_and_corrupt(self):
        raw = handshake_packet()
        self.assertIsNone(next_packet(raw[:10], None))
        self.assertIsNone(next_packet(raw[:-1], None))
        bad = bytearray(raw)
        bad[-1] ^= 0xFF
        with self.assertRaises(ProtocolError):
            next_packet(bytes(bad), None)


class TestFlex(unittest.TestCase):
    FIELDS_EX = [1, 2, 3, 4, 7, 19]

    def test_archive_example(self):
        self.assertEqual(record_size(self.FIELDS_EX), 14)
        pkt, used = next_packet(A_EXAMPLE, self.FIELDS_EX)
        self.assertIsInstance(pkt, FlexPacket)
        self.assertEqual(used, len(A_EXAMPLE))
        self.assertEqual(pkt.type, "A")
        self.assertEqual(pkt.count, 1)
        r = pkt.records[0]
        self.assertEqual(r["msg_number"], 30)
        self.assertEqual(r["event_code"], 6064)
        self.assertEqual(r["time"], 1450450401)
        self.assertEqual(r["status"], 0)
        self.assertEqual(r["gsm"], 31)
        self.assertEqual(r["pwr_ext"], 12052)

    def test_ext_archive_example(self):
        pkt, used = next_packet(E_EXAMPLE, None)
        self.assertEqual(used, len(E_EXAMPLE))
        self.assertEqual(pkt.type, "E")
        r = pkt.records[0]
        self.assertEqual(r["msg_number"], 16)
        self.assertEqual(r["event_code"], 0x2530)
        self.assertEqual(r["ext_version"], 10)
        self.assertEqual(r["tacho_card_hex"], "12" + "00" * 14 + "34")

    def test_ping(self):
        pkt, used = next_packet(b"\x7f~A", [1])
        self.assertIsInstance(pkt, FlexPing)
        self.assertEqual(used, 1)

    def test_split_stream(self):
        stream = b"\x7f" + A_EXAMPLE + A_EXAMPLE
        buf = b""
        got = []
        for i in range(0, len(stream), 5):
            buf += stream[i:i + 5]
            while True:
                res = next_packet(buf, self.FIELDS_EX)
                if res is None:
                    break
                pkt, used = res
                buf = buf[used:]
                got.append(pkt.kind)
        self.assertEqual(got, ["ping", "flex", "flex"])
        self.assertEqual(buf, b"")

    def test_bad_crc(self):
        bad = bytearray(A_EXAMPLE)
        bad[-1] ^= 1
        with self.assertRaises(ProtocolError) as cm:
            next_packet(bytes(bad), self.FIELDS_EX)
        self.assertEqual(cm.exception.skip, len(A_EXAMPLE))

    def test_urgent_and_current(self):
        rec = A_EXAMPLE[3:-1]
        t_body = b"~T" + struct.pack("<I", 30) + rec
        t_pkt = t_body + bytes([crc8(t_body)])
        pkt, _ = next_packet(t_pkt, self.FIELDS_EX)
        self.assertEqual((pkt.type, pkt.event_index), ("T", 30))
        c_body = b"~C" + rec
        pkt, _ = next_packet(c_body + bytes([crc8(c_body)]), self.FIELDS_EX)
        self.assertEqual(pkt.type, "C")
        self.assertEqual(pkt.records[0]["gsm"], 31)

    def test_settime_command(self):
        pkt = builder.settime_command(63174, device_id=0, server_id=1)
        self.assertEqual(pkt[16:], b"*!SETTIME +63174")
        self.assertEqual(struct.unpack_from("<II", pkt, 4), (0, 1))
        self.assertEqual(builder.settime_command(-30, 0, 1)[16:], b"*!SETTIME -30")

    def test_acks(self):
        self.assertEqual(builder.ack_archive(1)[:3], b"~A\x01")
        a = builder.ack_archive(1)
        self.assertEqual(a[-1], crc8(a[:-1]))
        self.assertEqual(builder.ack_current()[:2], b"~C")
        self.assertEqual(len(builder.ack_urgent(5)), 7)


class TestFieldDecoding(unittest.TestCase):
    def test_coordinates_example(self):
        # 55° 42,2389' -> 33422389
        r = decode_field(10, struct.pack("<i", 33422389))
        self.assertAlmostEqual(r["lat"] / 600000, 55 + 42.2389 / 60, places=6)

    def test_nav_state_bits(self):
        r = decode_field(8, bytes([0b00101011]))  # вкл, валидно, 10 спутников
        self.assertEqual((r["nav_rcvr_state"], r["valid_nav"], r["sats"]), (1, 1, 10))

    def test_can_fuel(self):
        self.assertEqual(decode_field(53, struct.pack("<H", 0x8000 | 55)), {"can_fuel_lvl": 55})
        self.assertEqual(decode_field(53, struct.pack("<H", 1234)), {"can_fuel_vlm": 1234})
        self.assertEqual(decode_field(53, struct.pack("<H", 0x7FFF)), {})

    def test_lbs(self):
        raw = struct.pack("<IHHHb", 12345, 100, 250, 1, -70) + bytes(22) + struct.pack("<I", 1700000000)
        r = decode_field(77, raw)
        self.assertEqual((r["cell_id"], r["mcc"], r["rx_level"], r["lbs_time"]),
                         (12345, 250, -70, 1700000000))

    def test_every_field_decodes(self):
        for n, (_name, size, *_rest) in FIELDS.items():
            out = decode_field(n, bytes(range(size)))
            self.assertIsInstance(out, dict, n)


if __name__ == "__main__":
    unittest.main()
