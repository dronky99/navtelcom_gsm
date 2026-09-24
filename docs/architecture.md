# Архитектура

```
 терминал ──TCP 5600──► transport/tcp_server.py ──► protocol/parser.py   (выделение пакетов из потока)
                                │                         │
                                │                         └─► protocol/records.py + fields_table.py
                                ▼                                  (разбор записей FLEX)
                        handlers/incoming.py  (Session: состояние соединения — IMEI, ID, маска)
                                │
                                ├─► storage/raw.py        → raw_packets
                                ├─► storage/devices.py    → devices, device_user_params
                                ├─► storage/telemetry.py  → telemetry
                                │         (всё в одной транзакции)
                                ▼
                        protocol/builder.py → ответ терминалу (только после COMMIT)

 handlers/outgoing.py — реестр подключений по IMEI и отправка команд NTCB
 transport/udp_server.py — журналирование UDP-датаграмм в raw_packets
```

## Принципы

* **Подтверждение после записи.** Ответ на `~A/~T/~C/~E/~X` уходит только после COMMIT.
  Если БД недоступна — соединение закрывается без ответа, данные остаются в чёрном ящике
  терминала и будут переданы повторно.
* **Идемпотентность.** Уникальный индекс `(device_id, msg_number, event_code, recorded_at)`
  отбрасывает повторы из чёрного ящика; повтор при этом подтверждается.
* **Всё сырое сохраняется.** Каждый входящий пакет, включая ошибочные (`parse_error`),
  лежит в `raw_packets` — телеметрию можно переразобрать после исправления парсера.
* **Ресинхронизация.** При мусоре или неверной CRC отбрасываются байты до следующего
  маркера (`@`, `~`, `0x7F`), соединение не рвётся.
* **Состояние на соединение.** Размер записи FLEX зависит от маски, согласованной в начале
  сеанса, поэтому парсер получает список полей из `Session`.

## Таблицы

| Таблица | Назначение |
|---|---|
| `devices` | Терминалы (автосоздание по IMEI), согласованная версия FLEX и маска |
| `raw_packets` | Все пакеты in/out с hex и ошибкой разбора |
| `telemetry` | Записи: основные величины в колонках, всё остальное — `params jsonb` |
| `event_codes` | Справочник кодов событий |
| `user_param_aliases` | Справочник псевдонимов пользовательских параметров |
| `device_user_params` | Назначение полей 207–255 на конкретном терминале |
| `telemetry_view` | Телеметрия + IMEI + расшифровка события |

## Генерация таблиц из документации Navtelecom

```bash
pip install openpyxl
python3 scripts/gen_fields.py vendor/flex_params.xlsx > src/navtelecom/protocol/fields_table.py
python3 scripts/gen_seeds.py vendor/event_codes.xlsx vendor/user_params.xlsx
```
