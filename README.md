# navtelecom

Приёмник и отправитель пакетов для GPS/ГЛОНАСС-терминалов **Navtelecom SMART S-2435**.
Сервис принимает пакеты по TCP и UDP, сохраняет их без изменений в PostgreSQL,
разбирает телеметрию и отправляет терминалу ответы и команды.

> Статус: каркас проекта. Логика протокола, транспорт и хранилище ещё не реализованы.

## Стек

- Python 3.9+ и `asyncio`
- [asyncpg](https://github.com/MagicStack/asyncpg): асинхронный драйвер PostgreSQL
- [pydantic](https://docs.pydantic.dev/) v2: модели и валидация
- [python-dotenv](https://github.com/theskumar/python-dotenv): конфигурация из `.env`
- PostgreSQL 13
- systemd для запуска в production

## Структура

```
src/navtelecom/
  config.py        настройки из окружения / .env
  db.py            пул подключений asyncpg
  models.py        pydantic-модели
  protocol/        разбор и сборка пакетов (parser, builder, constants)
  transport/       TCP- и UDP-серверы на asyncio
  handlers/        обработка входящих пакетов, формирование исходящих
  storage/         запись в БД: сырые пакеты, устройства, телеметрия
  main.py          точка входа
tests/             тесты; tests/fixtures/ — дампы реальных пакетов
migrations/        миграции БД
deploy/            unit-файл systemd и скрипт установки
docs/              описание протокола и архитектуры
scripts/           вспомогательные скрипты
schema.sql         начальная схема БД
```

## Запуск для разработки

```bash
git clone https://github.com/dronky99/navtelcom_gsm.git navtelecom
cd navtelecom

python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt

cp .env.example .env        # заполните DB_DSN и LISTEN_HOST

psql -h localhost -U navt -d navtelecom -f schema.sql

PYTHONPATH=src python -m navtelecom.main
```

Порт по умолчанию — **5600** (TCP и UDP), меняется через `LISTEN_PORT_TCP` и `LISTEN_PORT_UDP`.

## Развёртывание

План, скрипты пока не написаны:

1. Установить PostgreSQL, создать БД и пользователя, применить `schema.sql`.
2. Клонировать репозиторий в `/home/deploy/navtelecom`, создать `.venv` и установить зависимости.
3. Создать `.env` с реальными значениями и правами `600`.
4. Установить `deploy/navtelecom.service` в `/etc/systemd/system/`, затем выполнить
   `systemctl daemon-reload && systemctl enable --now navtelecom`.
5. Открыть порт 5600 (TCP и UDP) в firewall.

Шаги 2–4 автоматизирует `deploy/install.sh`.

## Безопасность

`.env`, `.pgpass` и логи в git не коммитятся (см. `.gitignore`).
В `.env.example` — только шаблон без реальных значений.
