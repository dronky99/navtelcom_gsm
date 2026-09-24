-- Схема БД приёмника Navtelecom (SMART S-2435, протокол NTCB/FLEX).
-- Идемпотентна: применяется командой
--   PYTHONPATH=src python3 -m navtelecom.db migrate
-- (она же накатывает справочники из migrations/).

BEGIN;

-- ---------------------------------------------------------------------------
-- devices — терминалы. Создаются автоматически при первом handshake.
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS devices (
    id                    bigserial   PRIMARY KEY,
    imei                  text        NOT NULL UNIQUE,
    model                 text,                        -- напр. 'SMART S-2435'
    name                  text,
    is_active             boolean     NOT NULL DEFAULT true,
    created_at            timestamptz NOT NULL DEFAULT now(),
    last_seen_at          timestamptz,
    last_ip               inet,
    last_transport        text,
    ntcb_device_id        bigint,                      -- идентификатор устройства из заголовка NTCB
    ntcb_server_id        bigint,                      -- идентификатор сервера из заголовка NTCB
    flex_protocol_version smallint,                    -- 10 / 20 / 30
    flex_struct_version   smallint,
    flex_data_size        smallint,                    -- число полей в маске
    flex_mask             bytea                        -- битовая маска передаваемых полей
);

-- ---------------------------------------------------------------------------
-- raw_packets — все пакеты «как есть» (входящие и ответы сервера).
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS raw_packets (
    id           bigserial   PRIMARY KEY,
    received_at  timestamptz NOT NULL DEFAULT now(),
    device_id    bigint      REFERENCES devices (id),
    direction    text        NOT NULL DEFAULT 'in' CHECK (direction IN ('in', 'out')),
    src_ip       inet,
    src_port     int,
    transport    text        CHECK (transport IN ('tcp', 'udp')),
    packet_type  text,                                 -- handshake, flex_negotiation, A, T, C, E, X, ping, ntcb, garbage
    length       int,
    data         bytea,
    hex          text,
    parse_error  text
);

CREATE INDEX IF NOT EXISTS raw_packets_received_at_idx ON raw_packets (received_at);
CREATE INDEX IF NOT EXISTS raw_packets_device_idx      ON raw_packets (device_id, received_at);

-- ---------------------------------------------------------------------------
-- telemetry — разобранные записи (~A, ~T, ~C — основные; ~E, ~X — дополнительные).
-- Основные величины вынесены в колонки, полный набор параметров — в params
-- (имена ключей — как в «FLEX Parameters Description», напр. msg_number, lat, sats, cell_id).
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS telemetry (
    id           bigserial        PRIMARY KEY,
    device_id    bigint           NOT NULL REFERENCES devices (id),
    raw_id       bigint           REFERENCES raw_packets (id),
    packet_type  char(1)          NOT NULL,            -- A, T, C, E, X
    msg_number   bigint,                               -- сквозной номер записи (0 — текущее состояние)
    event_code   int,                                  -- см. event_codes
    recorded_at  timestamptz      NOT NULL,            -- время события из записи
    received_at  timestamptz      NOT NULL DEFAULT now(),
    valid_nav    boolean,
    lat          double precision,                     -- градусы
    lon          double precision,                     -- градусы
    altitude_m   real,
    speed_kmh    real,
    course_deg   real,
    satellites   smallint,
    mileage_km   double precision,
    pwr_ext_mv   int,
    gsm          smallint,
    params       jsonb            NOT NULL
);

-- Защита от дублей: чёрный ящик может передать запись повторно.
CREATE UNIQUE INDEX IF NOT EXISTS telemetry_dedup_idx
    ON telemetry (device_id, msg_number, event_code, recorded_at);
CREATE INDEX IF NOT EXISTS telemetry_device_time_idx ON telemetry (device_id, recorded_at DESC);

-- ---------------------------------------------------------------------------
-- Справочники (заполняются из migrations/)
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS event_codes (
    code         int  PRIMARY KEY,
    code_hex     text NOT NULL,
    alias        text,
    description  text,
    note         text
);

CREATE TABLE IF NOT EXISTS user_param_aliases (
    alias        text PRIMARY KEY,                     -- напр. sc1
    grp          text,
    description  text,
    value_type   text,                                 -- 1u, 2s, 4f, ... (см. «Пользовательские параметры»)
    source       text,
    note         text
);

-- Назначение пользовательских полей FLEX 207–255 на конкретном терминале
-- (задаётся в конфигурации устройства и по протоколу не передаётся).
CREATE TABLE IF NOT EXISTS device_user_params (
    device_id    bigint   NOT NULL REFERENCES devices (id),
    flex_field   smallint NOT NULL CHECK (flex_field BETWEEN 207 AND 255),
    alias        text     REFERENCES user_param_aliases (alias),
    value_type   text     NOT NULL DEFAULT 'u' CHECK (value_type IN ('u', 's', 'f')),
    PRIMARY KEY (device_id, flex_field)
);

CREATE TABLE IF NOT EXISTS schema_migrations (
    name        text        PRIMARY KEY,
    applied_at  timestamptz NOT NULL DEFAULT now()
);

-- Удобное представление: телеметрия с расшифровкой события.
CREATE OR REPLACE VIEW telemetry_view AS
SELECT t.id, d.imei, t.packet_type, t.msg_number, t.event_code, e.alias AS event_alias,
       e.description AS event_description, t.recorded_at, t.received_at, t.valid_nav,
       t.lat, t.lon, t.altitude_m, t.speed_kmh, t.course_deg, t.satellites,
       t.mileage_km, t.pwr_ext_mv, t.gsm, t.params
FROM telemetry t
JOIN devices d ON d.id = t.device_id
LEFT JOIN event_codes e ON e.code = t.event_code;

COMMIT;
