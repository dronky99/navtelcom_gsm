-- Контроль и корректировка часов терминала (*!SETTIME).
ALTER TABLE devices ADD COLUMN IF NOT EXISTS clock_offset_sec  int;          -- время сервера минус время терминала
ALTER TABLE devices ADD COLUMN IF NOT EXISTS clock_checked_at  timestamptz;  -- когда измерено
ALTER TABLE devices ADD COLUMN IF NOT EXISTS time_sync_at      timestamptz;  -- когда отправлен *!SETTIME
ALTER TABLE devices ADD COLUMN IF NOT EXISTS time_sync_offset  int;          -- отправленная поправка, сек
ALTER TABLE devices ADD COLUMN IF NOT EXISTS time_sync_result  text;         -- ответ терминала: OK / FAIL
