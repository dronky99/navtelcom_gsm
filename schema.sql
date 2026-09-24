-- Схема БД приёмника Navtelecom (SMART S-2435).
-- Заготовка: минимальные поля, детали — в TODO.
-- Применение: psql -h localhost -U navt -d navtelecom -f schema.sql

BEGIN;

-- ---------------------------------------------------------------------------
-- raw_packets — все принятые пакеты «как есть», до разбора.
-- Нужна для отладки парсера и повторного разбора истории.
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS raw_packets (
    id           bigserial   PRIMARY KEY,
    received_at  timestamptz NOT NULL DEFAULT now(),
    src_ip       inet,
    src_port     int,
    transport    text        CHECK (transport IN ('tcp', 'udp')),
    length       int,
    data         bytea,
    hex          text
    -- TODO: device_id bigint REFERENCES devices(id) — заполнять после handshake
    -- TODO: parsed boolean / parse_error text — статус разбора
    -- TODO: direction ('in' | 'out'), чтобы логировать и ответы сервера
);

CREATE INDEX IF NOT EXISTS raw_packets_received_at_idx ON raw_packets (received_at);

-- ---------------------------------------------------------------------------
-- devices — справочник терминалов.
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS devices (
    id           bigserial   PRIMARY KEY,
    imei         text        NOT NULL UNIQUE,
    model        text,                                -- напр. 'SMART S-2435'
    name         text,
    created_at   timestamptz NOT NULL DEFAULT now(),
    last_seen_at timestamptz
    -- TODO: firmware / protocol_version (FLEX-версия из согласования)
    -- TODO: last_ip inet, last_transport text
    -- TODO: is_active boolean
);

-- ---------------------------------------------------------------------------
-- telemetry — разобранные записи телеметрии.
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS telemetry (
    id           bigserial   PRIMARY KEY,
    device_id    bigint      NOT NULL REFERENCES devices (id),
    raw_id       bigint      REFERENCES raw_packets (id),
    recorded_at  timestamptz NOT NULL,                -- время из пакета
    received_at  timestamptz NOT NULL DEFAULT now(),  -- время приёма сервером
    lat          double precision,
    lon          double precision,
    speed_kmh    real,
    course_deg   real,
    satellites   smallint,
    extra        jsonb                                 -- прочие поля FLEX
    -- TODO: вынести в колонки часто используемые поля (напряжение питания,
    --       входы/выходы, высота, HDOP) после описания протокола в docs/protocol.md
    -- TODO: event_code, record_index (номер записи в памяти терминала)
    -- TODO: UNIQUE (device_id, recorded_at, record_index) — защита от дублей
);

CREATE INDEX IF NOT EXISTS telemetry_device_time_idx ON telemetry (device_id, recorded_at DESC);

-- TODO: партиционирование telemetry/raw_packets по времени при росте объёма
-- TODO: перенести в migrations/ после выбора инструмента миграций

COMMIT;
