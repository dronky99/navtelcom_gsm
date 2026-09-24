"""Настройки из окружения / .env."""
from __future__ import annotations

import os
from pathlib import Path
from typing import Optional

from dotenv import load_dotenv
from pydantic import BaseModel, Field, field_validator

PROJECT_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseModel):
    db_dsn: str = Field(..., description="postgresql://user[:password]@host:port/db")
    listen_host: str = "0.0.0.0"
    listen_port_tcp: int = 5600
    listen_port_udp: Optional[int] = 5600
    log_level: str = "INFO"

    # Идентификатор сервера в заголовке NTCB (по умолчанию в терминале — 1)
    server_id: int = 1
    # Разрывать соединение, если от терминала нет данных дольше (сек)
    idle_timeout: int = 900
    # Регистрировать неизвестные IMEI автоматически
    accept_unknown_devices: bool = True
    # Сохранять hex-представление сырых пакетов (удобно для отладки)
    store_hex: bool = True

    @field_validator("listen_port_udp", mode="before")
    @classmethod
    def _empty_udp(cls, v):
        return None if v in ("", "0", 0, None) else v

    @field_validator("log_level")
    @classmethod
    def _upper(cls, v: str) -> str:
        return v.upper()


def _env(name: str) -> Optional[str]:
    v = os.environ.get(name)
    return v if v not in (None, "") else None


def load_settings(env_file: Optional[str] = None) -> Settings:
    load_dotenv(env_file or PROJECT_ROOT / ".env", override=False)
    raw = {
        "db_dsn": _env("DB_DSN"),
        "listen_host": _env("LISTEN_HOST"),
        "listen_port_tcp": _env("LISTEN_PORT_TCP"),
        "listen_port_udp": os.environ.get("LISTEN_PORT_UDP"),
        "log_level": _env("LOG_LEVEL"),
        "server_id": _env("NTCB_SERVER_ID"),
        "idle_timeout": _env("IDLE_TIMEOUT"),
        "accept_unknown_devices": _env("ACCEPT_UNKNOWN_DEVICES"),
        "store_hex": _env("STORE_HEX"),
    }
    return Settings(**{k: v for k, v in raw.items() if v is not None})
