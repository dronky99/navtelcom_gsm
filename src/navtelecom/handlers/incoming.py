"""Обработка входящих пакетов одного соединения с терминалом.

Порядок для каждого пакета:
  1. сырой пакет -> raw_packets;
  2. разбор -> telemetry (в той же транзакции);
  3. только после успешного COMMIT — ответ терминалу.
Если БД недоступна, ответ не отправляется: терминал сохранит данные в чёрном ящике
и передаст их повторно после переподключения.
"""
from __future__ import annotations

import logging
import struct
import time
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

import asyncpg

from ..config import Settings
from ..models import telemetry_row
from ..protocol import builder
from ..protocol import constants as C
from ..protocol.fields_table import FIELDS
from ..protocol.parser import FlexNegotiation, FlexPacket, FlexPing, Handshake, NtcbPacket
from ..protocol.records import decode_record
from ..storage import devices as dev_store
from ..storage import raw as raw_store
from ..storage import telemetry as tel_store

log = logging.getLogger(__name__)


@dataclass
class Session:
    pool: asyncpg.Pool
    settings: Settings
    peer_ip: Optional[str]
    peer_port: Optional[int]
    transport: str = "tcp"

    device_id: Optional[int] = None
    imei: Optional[str] = None
    ntcb_device_id: int = C.DEFAULT_DEVICE_ID
    ntcb_server_id: int = C.DEFAULT_SERVER_ID
    fields: Optional[List[int]] = None
    user_params: Dict[int, Tuple[Optional[str], str]] = field(default_factory=dict)
    # Команды, которые нужно отправить терминалу после ответа на текущий пакет
    outbox: List[Tuple[bytes, str]] = field(default_factory=list)

    @property
    def tag(self) -> str:
        return f"{self.imei or '?'}@{self.peer_ip}:{self.peer_port}"

    # ------------------------------------------------------------------ helpers
    async def _raw(self, conn, data: bytes, packet_type: str, direction: str = "in",
                   error: Optional[str] = None) -> int:
        return await raw_store.insert_raw(
            conn, data=data, transport=self.transport, direction=direction,
            device_id=self.device_id, src_ip=self.peer_ip, src_port=self.peer_port,
            packet_type=packet_type, parse_error=error, store_hex=self.settings.store_hex)

    async def log_outgoing(self, data: bytes, packet_type: str) -> None:
        try:
            async with self.pool.acquire() as conn:
                await self._raw(conn, data, packet_type, direction="out")
        except Exception:  # журнал ответов не должен ронять соединение
            log.exception("%s: failed to log outgoing packet", self.tag)

    async def log_error(self, data: bytes, error: str) -> None:
        log.warning("%s: %s (%d bytes)", self.tag, error, len(data))
        async with self.pool.acquire() as conn:
            await self._raw(conn, data, "garbage", error=error)

    # ------------------------------------------------------------------ dispatch
    async def handle(self, pkt) -> Optional[bytes]:
        """Обрабатывает пакет и возвращает ответ (или None)."""
        if isinstance(pkt, FlexPing):
            return None  # пинг не сохраняем и не подтверждаем
        if isinstance(pkt, Handshake):
            return await self._on_handshake(pkt)
        if isinstance(pkt, FlexNegotiation):
            return await self._on_negotiation(pkt)
        if isinstance(pkt, FlexPacket):
            return await self._on_flex(pkt)
        if isinstance(pkt, NtcbPacket):
            return await self._on_ntcb(pkt)
        return None

    async def _on_handshake(self, pkt: Handshake) -> Optional[bytes]:
        imei = pkt.imei
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                known = await dev_store.get_device(conn, imei)
                if known is None and not self.settings.accept_unknown_devices:
                    await self._raw(conn, pkt.raw, "handshake", error="unknown device rejected")
                    log.warning("%s: unknown IMEI %s rejected", self.tag, imei)
                    return None
                if known is not None and not known["is_active"]:
                    await self._raw(conn, pkt.raw, "handshake", error="device disabled")
                    log.warning("%s: device %s disabled", self.tag, imei)
                    return None
                self.imei = imei
                # в пакете устройства: recipient = сервер, sender = устройство
                self.ntcb_server_id = pkt.recipient_id
                self.ntcb_device_id = pkt.sender_id
                self.device_id = await dev_store.upsert_on_handshake(
                    conn, imei=imei, ip=self.peer_ip, transport=self.transport,
                    ntcb_device_id=self.ntcb_device_id, ntcb_server_id=self.ntcb_server_id)
                await self._raw(conn, pkt.raw, "handshake")
            self.user_params = await dev_store.user_param_map(conn, self.device_id)
        log.info("%s: handshake ok (ident=%r)", self.tag, pkt.ident)
        return builder.handshake_ack(self.ntcb_device_id, self.ntcb_server_id)

    async def _on_negotiation(self, pkt: FlexNegotiation) -> Optional[bytes]:
        if self.device_id is None:
            await self.log_error(pkt.raw, "*>FLEX before handshake")
            return None
        pver = min(pkt.protocol_version, C.FLEX_MAX_VERSION)
        sver = min(pkt.struct_version, C.FLEX_MAX_VERSION)
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                await self._raw(conn, pkt.raw, "flex_negotiation")
                await dev_store.save_flex_settings(
                    conn, self.device_id, protocol_version=pkt.protocol_version,
                    struct_version=pkt.struct_version, data_size=pkt.data_size, mask=pkt.mask)
        if (pver, sver) == (pkt.protocol_version, pkt.struct_version):
            self.fields = pkt.fields
            log.info("%s: FLEX %d/%d, %d fields, record %d bytes", self.tag, pver, sver,
                     len(self.fields), sum(FIELDS[n][1] for n in self.fields))
            if self.settings.time_sync:
                # Запрос текущего состояния (*?A -> *#A): по нему сверяем часы терминала
                self.outbox.append((builder.ntcb_command("*?A", self.ntcb_device_id,
                                                         self.ntcb_server_id), "ntcb_cmd"))
        else:
            # Терминал пришлёт согласование заново с маской нужной версии
            log.info("%s: FLEX %d/%d requested, answering %d/%d", self.tag,
                     pkt.protocol_version, pkt.struct_version, pver, sver)
        return builder.flex_negotiation_ack(self.ntcb_device_id, self.ntcb_server_id,
                                            pkt.protocol, pver, sver)

    async def _on_flex(self, pkt: FlexPacket) -> Optional[bytes]:
        if self.device_id is None:
            await self.log_error(pkt.raw, f"~{pkt.type} before handshake")
            return None
        rows = []
        for rec in pkt.records:
            self._apply_user_params(rec)
            rows.append(telemetry_row(pkt.type, rec))
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                raw_id = await self._raw(conn, pkt.raw, pkt.type)
                await tel_store.insert_rows(conn, self.device_id, raw_id, rows)
                await dev_store.touch(conn, self.device_id)
        log.debug("%s: ~%s with %d record(s)", self.tag, pkt.type, len(rows))
        # Время терминала «сейчас» содержат запись текущего состояния (№0, 0xFF00)
        # и запись R_A (0xA002), которую терминал создаёт в ответ на *?A
        await self._check_clock([r for r in pkt.records
                                 if (r.get("msg_number") == 0
                                     and r.get("event_code") == C.EVENT_CURRENT_STATE)
                                 or r.get("event_code") == C.EVENT_STATE_REQUEST])
        if pkt.type == "A":
            return builder.ack_archive(pkt.count or 0)
        if pkt.type == "T":
            return builder.ack_urgent(pkt.event_index or 0)
        if pkt.type == "C":
            return builder.ack_current()
        if pkt.type == "E":
            return builder.ack_ext_archive(pkt.count or 0)
        if pkt.type == "X":
            return builder.ack_ext_urgent(pkt.event_index or 0)
        return None

    async def _on_ntcb(self, pkt: NtcbPacket) -> Optional[bytes]:
        # Ответ на *?A: текущее состояние в основной записи FLEX
        if pkt.payload.startswith(b"*#A") and self.fields and self.device_id is not None:
            return await self._on_current_state(pkt)
        # Ответы терминала на команды (*@..., *#..., *Z и т.п.) — журналируем.
        async with self.pool.acquire() as conn:
            await self._raw(conn, pkt.raw, "ntcb")
            if pkt.payload.startswith(b"*@SETTIME") and self.device_id is not None:
                result = pkt.payload[len(b"*@SETTIME"):].strip().decode("ascii", "replace")
                await dev_store.save_time_sync_result(conn, self.device_id, result)
                log.info("%s: *!SETTIME answered: %s", self.tag, result)
                return None
        log.info("%s: NTCB message %r", self.tag, pkt.payload[:64])
        return None

    async def _on_current_state(self, pkt: NtcbPacket) -> None:
        """*#A<запись>: сохраняем как телеметрию типа Q и сверяем часы."""
        try:
            rec, _ = decode_record(pkt.payload, self.fields, 3)
        except ValueError as e:
            await self.log_error(pkt.raw, f"*#A: {e}")
            return None
        self._apply_user_params(rec)
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                raw_id = await self._raw(conn, pkt.raw, "current_state")
                await tel_store.insert_rows(conn, self.device_id, raw_id, [telemetry_row("Q", rec)])
                await dev_store.touch(conn, self.device_id)
        log.info("%s: current state received (*#A)", self.tag)
        await self._check_clock([rec])
        return None

    # ------------------------------------------------------------------ часы терминала
    async def _check_clock(self, records) -> None:
        """Сравнивает часы терминала с сервером по записи текущего состояния.

        Записи «текущее состояние» (номер 0, событие 0xFF00 в ~A/~C, а также ответ *#A)
        формируются терминалом в момент передачи, поэтому их время — текущее время
        терминала. При расхождении больше порога ставим в очередь *!SETTIME
        (не чаще, чем раз в time_sync_cooldown сек).
        """
        cur = [r for r in records if isinstance(r.get("time"), int) and r["time"] > 0]
        if not cur or self.device_id is None:
            return
        offset = int(round(time.time() - cur[-1]["time"]))
        s = self.settings
        async with self.pool.acquire() as conn:
            await dev_store.save_clock_offset(conn, self.device_id, offset)
            if abs(offset) < s.time_sync_threshold:
                log.debug("%s: clock offset %+d s — ok", self.tag, offset)
                return
            log.warning("%s: device clock is off by %+d s (%.1f h)", self.tag, offset, offset / 3600)
            if not s.time_sync:
                return
            if not await dev_store.time_sync_allowed(conn, self.device_id, s.time_sync_cooldown):
                log.info("%s: time sync skipped (cooldown)", self.tag)
                return
            await dev_store.mark_time_sync(conn, self.device_id, offset)
        self.outbox.append((builder.settime_command(offset, self.ntcb_device_id, self.ntcb_server_id),
                            "ntcb_cmd"))
        log.info("%s: sending *!SETTIME %+d", self.tag, offset)

    # ------------------------------------------------------------------ user params
    def _apply_user_params(self, rec: dict) -> None:
        """Переинтерпретация полей 207–255 по настройкам device_user_params."""
        for n, (alias, vtype) in self.user_params.items():
            name, size = FIELDS[n][0], FIELDS[n][1]
            if name not in rec:
                continue
            u = rec[name]
            if vtype == "s":
                v = u - (1 << (8 * size)) if u >> (8 * size - 1) else u
            elif vtype == "f" and size in (4, 8):
                fmt = "<f" if size == 4 else "<d"
                v = struct.unpack(fmt, u.to_bytes(size, "little"))[0]
                v = None if v != v else round(v, 6)
            else:
                v = u
            rec[alias or f"{name}_{vtype}"] = v
