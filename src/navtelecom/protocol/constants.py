"""Константы протокола NTCB / FLEX (Навтелеком, «Протокол информационного обмена», v6.1)."""

NTCB_PREAMBLE = b"@NTC"
NTCB_HEADER_LEN = 16

# Идентификаторы по умолчанию (раздел 1.1): сервер = 1, устройство = 0.
DEFAULT_SERVER_ID = 1
DEFAULT_DEVICE_ID = 0

FLEX_START = 0x7E        # '~'
NTCB_START = 0x40        # '@'
FLEX_PING = 0x7F         # DEL — пинг FLEX, ответ не нужен

# Прикладные сообщения NTCB
HANDSHAKE_REQ = b"*>S"
HANDSHAKE_ACK = b"*<S"
FLEX_NEG_REQ = b"*>FLEX"
FLEX_NEG_ACK = b"*<FLEX"

FLEX_PROTOCOL_ID = 0xB0
# Поддерживаемые версии (протокол и структура данных): 1.0, 2.0, 3.0
FLEX_VERSIONS = (10, 20, 30)
FLEX_MAX_VERSION = 30
# Количество полей для версии структуры
FLEX_DATA_SIZE = {10: 69, 20: 122, 30: 255}

# Типы пакетов FLEX (второй байт после '~')
PKT_ARCHIVE = ord("A")       # ~A — массив записей чёрного ящика
PKT_URGENT = ord("T")        # ~T — внеочередное сообщение
PKT_CURRENT = ord("C")       # ~C — текущее состояние
PKT_EXT_ARCHIVE = ord("E")   # ~E — массив доп. записей (FLEX 2.0)
PKT_EXT_URGENT = ord("X")    # ~X — доп. внеочередное (FLEX 2.0)

# Код события «текущее состояние» (индекс записи = 0)
EVENT_CURRENT_STATE = 0xFF00
# Событие R_A «Запрос текущего состояния объекта» — запись, созданная по команде *?A
EVENT_STATE_REQUEST = 0xA002

# Максимальный размер пакета ~A по документации — 1,3 КБ; берём запас.
MAX_FLEX_PACKET = 64 * 1024
