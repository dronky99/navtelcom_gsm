"""Протокол NTCB / FLEX (Навтелеком)."""
from .parser import (  # noqa: F401
    FlexNegotiation, FlexPacket, FlexPing, Handshake, NtcbPacket, ProtocolError, next_packet,
)
