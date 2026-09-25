"""TCP-сервер приёма данных от терминалов (asyncio)."""
from __future__ import annotations

import asyncio
import logging
from typing import Optional

import asyncpg

from ..config import Settings
from ..handlers.incoming import Session
from ..handlers.outgoing import registry, wait_closed
from ..protocol.parser import FlexNegotiation, Handshake, ProtocolError, next_packet

log = logging.getLogger(__name__)

READ_CHUNK = 4096
MAX_BUFFER = 256 * 1024


class TerminalConnection:
    def __init__(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter,
                 pool: asyncpg.Pool, settings: Settings):
        peer = writer.get_extra_info("peername") or (None, None)
        self.reader = reader
        self.writer = writer
        self.settings = settings
        self.session = Session(pool=pool, settings=settings, peer_ip=peer[0], peer_port=peer[1])
        self._send_lock = asyncio.Lock()

    async def send(self, data: bytes, packet_type: Optional[str] = None) -> None:
        async with self._send_lock:
            self.writer.write(data)
            await self.writer.drain()
        if packet_type:
            await self.session.log_outgoing(data, packet_type)

    async def run(self) -> None:
        s = self.session
        log.info("connect %s:%s", s.peer_ip, s.peer_port)
        buf = bytearray()
        try:
            while True:
                try:
                    chunk = await asyncio.wait_for(self.reader.read(READ_CHUNK),
                                                   timeout=self.settings.idle_timeout)
                except asyncio.TimeoutError:
                    log.info("%s: idle timeout", s.tag)
                    break
                if not chunk:
                    break
                log.debug("%s: rx %d bytes: %s", s.tag, len(chunk), chunk[:64].hex())
                buf += chunk
                if len(buf) > MAX_BUFFER:
                    await s.log_error(bytes(buf[:1024]), "buffer overflow, dropping")
                    break
                await self._drain_buffer(buf)
        except (ConnectionResetError, BrokenPipeError):
            pass
        except (asyncpg.PostgresError, OSError) as e:
            # Ошибка БД: ответ не отправлен, терминал передаст данные повторно.
            log.error("%s: storage error, closing connection: %s", s.tag, e)
        except Exception:
            log.exception("%s: unexpected error", s.tag)
        finally:
            registry.unregister(s.imei, self)
            await wait_closed(self.writer)
            if buf:
                # Недочитанный пакет: сохраняем для разбора причин
                log.warning("%s: %d unparsed bytes at disconnect: %s",
                            s.tag, len(buf), bytes(buf[:64]).hex())
                try:
                    await s.log_error(bytes(buf), "incomplete packet at disconnect")
                except Exception:
                    log.exception("%s: failed to store unparsed tail", s.tag)
            log.info("disconnect %s", s.tag)

    async def _drain_buffer(self, buf: bytearray) -> None:
        s = self.session
        while buf:
            try:
                res = next_packet(bytes(buf), s.fields)
            except ProtocolError as e:
                bad = e.raw or bytes(buf[: e.skip])
                del buf[: e.skip]
                await s.log_error(bad, str(e))
                continue
            if res is None:
                return
            pkt, used = res
            del buf[:used]
            reply = await s.handle(pkt)
            if isinstance(pkt, Handshake) and s.imei:
                registry.register(s.imei, self)
            if reply is not None:
                kind = "ack" if pkt.kind == "flex" else f"{pkt.kind}_ack"
                await self.send(reply, None if kind == "ack" else kind)
            elif isinstance(pkt, Handshake) and s.imei is None:
                # Отказ в регистрации — разрываем соединение
                raise ConnectionResetError
            # Команды, поставленные в очередь при обработке (например, *!SETTIME)
            while s.outbox:
                data, ptype = s.outbox.pop(0)
                await self.send(data, ptype)
            if isinstance(pkt, FlexNegotiation) and s.fields is None:
                log.debug("%s: waiting for renegotiation", s.tag)


async def start_tcp_server(pool: asyncpg.Pool, settings: Settings) -> asyncio.AbstractServer:
    async def _client(reader, writer):
        await TerminalConnection(reader, writer, pool, settings).run()

    server = await asyncio.start_server(_client, settings.listen_host, settings.listen_port_tcp)
    log.info("TCP listening on %s:%s", settings.listen_host, settings.listen_port_tcp)
    return server
