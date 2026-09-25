# navtelecom

Приёмник пакетов для GPS/ГЛОНАСС-терминалов **Navtelecom SMART S-2435** по протоколу **NTCB/FLEX**
(FLEX 1.0–3.0). Принимает данные по TCP и сохраняет в PostgreSQL сырые пакеты вместе с разобранной
телеметрией. Каждый пакет подтверждается терминалу только после записи в БД.
Веб-интерфейс показывает графики по технике и управляет пользователями.

- Протокол: [docs/protocol.md](docs/protocol.md)
- Архитектура: [docs/architecture.md](docs/architecture.md)
- Эксплуатация (сервер, службы, БД, терминал, задачи): [docs/operations.md](docs/operations.md)

## Что умеет

- Handshake (`*>S`), согласование FLEX (`*>FLEX`, версии 1.0–3.0, любая маска полей).
- Пакеты `~A`, `~T`, `~C` (основные записи, все 255 полей FLEX 3.0) и `~E`, `~X` (доп. записи FLEX 2.0).
- Пинг `0x7F`, ресинхронизация после мусора или неверной CRC, дедупликация повторов из чёрного ящика.
- Справочники: 687 кодов событий и 729 псевдонимов пользовательских параметров.
- Журнал всех пакетов (вход и выход) в `raw_packets`.
- Веб-интерфейс: графики за день/месяц/квартал, вход по логину и паролю, управление пользователями.
- UDP принимается и только журналируется. Отправка команд терминалу (`handlers/outgoing.py`) — заготовка на следующий этап.

## Стек

- Python 3.9+, `asyncio`
- [asyncpg](https://github.com/MagicStack/asyncpg), [pydantic](https://docs.pydantic.dev/) v2, [python-dotenv](https://github.com/theskumar/python-dotenv), [aiohttp](https://docs.aiohttp.org/)
- [Chart.js](https://www.chartjs.org/) 4.5 и [Leaflet](https://leafletjs.com/) 1.9.4 (лежат в `web/static/vendor`, внешние CDN не нужны)
- подложка карты — тайлы OpenStreetMap (`tile.openstreetmap.org`), грузятся браузером пользователя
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
  web/                 веб-интерфейс: app (aiohttp), auth, queries, static (HTML/JS/CSS)
  main.py              точка входа приёмника
tests/                 unittest на примерах из протокола
scripts/               эмулятор терминала, генераторы таблиц, run_dev.sh
migrations/            справочники, пользователи веб-интерфейса
deploy/                systemd units (navtelecom, navtelecom-web), install.sh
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
PYTHONPATH=src python -m navtelecom.web           # веб-интерфейс на :8080

# в другом терминале — эмуляция сеанса терминала
PYTHONPATH=src python scripts/emulate_terminal.py 127.0.0.1 5600
```

## Развёртывание

```bash
cd /home/deploy/navtelecom
./deploy/install.sh     # venv, зависимости, тесты, миграции, systemd (navtelecom.service)
sudo systemctl link $PWD/deploy/navtelecom-web.service
sudo systemctl enable --now navtelecom-web
```

Затем:

- откройте порты 5600/TCP (терминалы) и 8080/TCP (веб) в firewall и у хостинга;
- в терминале через NTC Configurator укажите IP сервера, порт 5600, протокол FLEX 3.0 и отключите шифрование.

Логи: `journalctl -u navtelecom -f`, `journalctl -u navtelecom-web -f`.

## Веб-интерфейс

Адрес: `http://<IP сервера>:8080`. Блоки графиков:

| № | Блок | Источник |
|---|---|---|
| 1 | Моточасы | поле 37 (датчик работы), иначе 67 (CAN) или 205 |
| 2 | Расход топлива: накопительный и моментальный (л/ч) | поле 54 (CAN) или BLE-расходомер `fs1` |
| 3 | Цикл работы ковша (только время работы, простой не отображается) | пока заглушка |
| 4 | Позиционирование | карта OpenStreetMap: трек по скорости, стоянки, события, последняя позиция |
| 5 | Напряжение основного и резервного питания | поля 19, 20 |
| 6 | Уровень GSM | поле 7 |
| 7 | Уровень топлива Escort TD-BLE | слот цифрового ДУТ `WEB_FUEL_SLOT` (по умолчанию №1) |
| 8 | Углы наклона Escort DU-BLE | пользовательские параметры `as1…as4` (через `device_user_params`) |

Пользователи:

```bash
# создать администратора / сменить пароль из консоли
PYTHONPATH=src .venv/bin/python -m navtelecom.web adduser NAME --superuser
PYTHONPATH=src .venv/bin/python -m navtelecom.web passwd NAME
```

Из интерфейса администратор добавляет пользователей, отключает их, меняет пароли и роли.
Пароли хранятся как хеши scrypt, сессии — в таблице `web_sessions` (cookie HttpOnly, SameSite=Strict).
Интерфейс работает по HTTP: для доступа из интернета поставьте перед ним HTTPS (nginx + сертификат)
и включите `WEB_SECURE_COOKIE=true`.

## Полезные запросы

```sql
-- последние точки
SELECT imei, recorded_at, event_alias, lat, lon, speed_kmh, satellites
FROM telemetry_view ORDER BY recorded_at DESC LIMIT 20;

-- ошибки разбора
SELECT received_at, src_ip, packet_type, parse_error, hex
FROM raw_packets WHERE parse_error IS NOT NULL ORDER BY id DESC LIMIT 20;

-- назначить пользовательское поле: поле 223 (user_2u_1) = as1 (угол Escort DU-BLE, знаковое)
INSERT INTO device_user_params (device_id, flex_field, alias, value_type)
SELECT id, 223, 'as1', 's' FROM devices WHERE imei = '<IMEI>';
```

## Безопасность

`.env`, `.pgpass` и логи в git не попадают (см. `.gitignore`). Пароль БД хранится в `~/.pgpass`, в `DB_DSN` его можно не указывать.
