# navtelecom

Приёмник пакетов для GPS/ГЛОНАСС-терминалов **Navtelecom SMART S-2435** по протоколу **NTCB/FLEX**
(FLEX 1.0–3.0). Принимает данные по TCP и сохраняет в PostgreSQL сырые пакеты вместе с разобранной
телеметрией. Каждый пакет подтверждается терминалу только после записи в БД.

- Протокол: [docs/protocol.md](docs/protocol.md)
- Архитектура: [docs/architecture.md](docs/architecture.md)

## Что умеет

- Handshake (`*>S`), согласование FLEX (`*>FLEX`, версии 1.0–3.0, любая маска полей).
- Пакеты `~A`, `~T`, `~C` (основные записи, все 255 полей FLEX 3.0) и `~E`, `~X` (доп. записи FLEX 2.0).
- Пинг `0x7F`, ресинхронизация после мусора или неверной CRC, дедупликация повторов из чёрного ящика.
- Справочники: 687 кодов событий и 729 псевдонимов пользовательских параметров.
- Журнал всех пакетов (вход и выход) в `raw_packets`.
- UDP принимается и только журналируется. Отправка команд терминалу (`handlers/outgoing.py`) — заготовка на следующий этап.

## Стек

- Python 3.9+, `asyncio`
- [asyncpg](https://github.com/MagicStack/asyncpg), [pydantic](https://docs.pydantic.dev/) v2, [python-dotenv](https://github.com/theskumar/python-dotenv)
- PostgreSQL 13+
- systemd

## Структура

```
src/navtelecom/
  config.py            настройки из .env
  db.py                пул asyncpg; `python -m navtelecom.db migrate`
  models.py            запись FLEX -> строка telemetry (единицы, координаты)
  protocol/            checksum, constants, parser, builder, records, fields_table (255 полей)
  transport/           tcp_server (основной), udp_server (журнал)
  handlers/            incoming (сессия терминала), outgoing (реестр подключений, команды)
  storage/             raw_packets, devices, telemetry
  main.py              точка входа
tests/                 unittest на примерах из протокола
scripts/               эмулятор терминала, генераторы таблиц, run_dev.sh
migrations/            справочники (коды событий, пользовательские параметры)
deploy/                systemd unit, install.sh
vendor/                таблицы Navtelecom (xlsx), по которым сгенерирован код
schema.sql             схема БД (идемпотентная)
```

## Запуск для разработки

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env                              # заполните DB_DSN и LISTEN_HOST

PYTHONPATH=src python -m unittest discover -s tests -v
PYTHONPATH=src python -m navtelecom.db migrate    # схема + справочники
./scripts/run_dev.sh                              # приёмник в консоли

# в другом терминале — эмуляция сеанса терминала
PYTHONPATH=src python scripts/emulate_terminal.py 127.0.0.1 5600
```

## Развёртывание

```bash
cd /home/deploy/navtelecom
./deploy/install.sh     # venv, зависимости, тесты, миграции, systemd (navtelecom.service)
```

Затем:

- откройте порт 5600/TCP в firewall и у хостинга;
- в терминале через NTC Configurator укажите IP сервера, порт 5600, протокол FLEX 3.0 и отключите шифрование.

Логи: `journalctl -u navtelecom -f`.

## Полезные запросы

```sql
-- последние точки
SELECT imei, recorded_at, event_alias, lat, lon, speed_kmh, satellites
FROM telemetry_view ORDER BY recorded_at DESC LIMIT 20;

-- ошибки разбора
SELECT received_at, src_ip, packet_type, parse_error, hex
FROM raw_packets WHERE parse_error IS NOT NULL ORDER BY id DESC LIMIT 20;

-- назначить пользовательское поле: поле 238 (user_4u_1) = sc3 (float)
INSERT INTO device_user_params (device_id, flex_field, alias, value_type)
SELECT id, 238, 'sc3', 'f' FROM devices WHERE imei = '<IMEI>';
```

## Безопасность

`.env`, `.pgpass` и логи в git не попадают (см. `.gitignore`). Пароль БД хранится в `~/.pgpass`, в `DB_DSN` его можно не указывать.
