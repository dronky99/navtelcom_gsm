"""Исходящие команды на терминалы.

Реестр активных TCP-соединений по IMEI и отправка текстовых команд NTCB
(`*?V`, `*!1Y`, `*!SYNC` и т.п., см. Приложение Г протокола).
Интерфейс для вызова команд извне (HTTP/CLI) — следующий этап.
"""
from __future__ import annotations

import asyncio
import logging
from typing import Dict, Optional

from ..protocol import builder

log = logging.getLogger(__name__)


class ConnectionRegistry:
    def __init__(self) -> None:
        self._by_imei: Dict[str, "object"] = {}

    def register(self, imei: str, conn) -> None:
        old = self._by_imei.get(imei)
        if old is not None and old is not conn:
            log.info("%s: replacing previous connection", imei)
        self._by_imei[imei] = conn

    def unregister(self, imei: Optional[str], conn) -> None:
        if imei and self._by_imei.get(imei) is conn:
            del self._by_imei[imei]

    def get(self, imei: str):
        return self._by_imei.get(imei)

    def online(self):
        return sorted(self._by_imei)


registry = ConnectionRegistry()


async def send_command(imei: str, text: str) -> bool:
    """Отправляет текстовую команду NTCB. False — терминал не подключён."""
    conn = registry.get(imei)
    if conn is None:
        return False
    s = conn.session
    data = builder.ntcb_command(text, s.ntcb_device_id, s.ntcb_server_id)
    await conn.send(data, "ntcb_cmd")
    log.info("%s: command sent %r", imei, text)
    return True


async def wait_closed(writer: asyncio.StreamWriter) -> None:
    try:
        writer.close()
        await writer.wait_closed()
    except Exception:
        pass
