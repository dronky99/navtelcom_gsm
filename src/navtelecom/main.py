"""Точка входа: PYTHONPATH=src python3 -m navtelecom.main"""
from __future__ import annotations

import asyncio
import logging
import signal

from .config import load_settings
from .db import create_pool
from .transport.tcp_server import start_tcp_server
from .transport.udp_server import start_udp_server

log = logging.getLogger("navtelecom")


async def run() -> None:
    settings = load_settings()
    logging.basicConfig(
        level=settings.log_level,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    pool = await create_pool(settings.db_dsn)
    tcp = await start_tcp_server(pool, settings)
    udp = await start_udp_server(pool, settings) if settings.listen_port_udp else None

    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop.set)
        except NotImplementedError:
            pass
    log.info("navtelecom receiver started")
    await stop.wait()

    log.info("shutting down")
    tcp.close()
    await tcp.wait_closed()
    if udp is not None:
        udp.close()
    await pool.close()


def main() -> None:
    asyncio.run(run())


if __name__ == "__main__":
    main()
