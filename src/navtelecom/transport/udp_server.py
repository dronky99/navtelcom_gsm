"""UDP-приёмник.

Работа FLEX поверх UDP в протоколе не описана, поэтому датаграммы только
сохраняются в raw_packets (с попыткой определить тип пакета) — без ответов.
"""
from __future__ import annotations

import asyncio
import logging

import asyncpg

from ..config import Settings
from ..protocol.parser import ProtocolError, next_packet
from ..storage import raw as raw_store

log = logging.getLogger(__name__)


class _UdpProtocol(asyncio.DatagramProtocol):
    def __init__(self, pool: asyncpg.Pool, settings: Settings):
        self.pool = pool
        self.settings = settings

    def datagram_received(self, data: bytes, addr) -> None:
        asyncio.ensure_future(self._store(data, addr))

    async def _store(self, data: bytes, addr) -> None:
        ptype, err = None, None
        try:
            res = next_packet(data, None)
            ptype = res[0].kind if res else "partial"
        except ProtocolError as e:
            ptype, err = "unknown", str(e)
        try:
            async with self.pool.acquire() as conn:
                await raw_store.insert_raw(conn, data=data, transport="udp", src_ip=addr[0],
                                           src_port=addr[1], packet_type=ptype, parse_error=err,
                                           store_hex=self.settings.store_hex)
            log.info("UDP %s:%s %d bytes (%s)", addr[0], addr[1], len(data), ptype)
        except Exception:
            log.exception("UDP store failed")


async def start_udp_server(pool: asyncpg.Pool, settings: Settings):
    loop = asyncio.get_running_loop()
    transport, _ = await loop.create_datagram_endpoint(
        lambda: _UdpProtocol(pool, settings),
        local_addr=(settings.listen_host, settings.listen_port_udp))
    log.info("UDP listening on %s:%s (raw logging only)", settings.listen_host, settings.listen_port_udp)
    return transport
