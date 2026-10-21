-- Производительность ковша для расчёта объёма по времени работы (блок 3 веб-интерфейса).
-- Колонки bucket_volume_m3 / bucket_fill_factor (0005) — от расчёта по счётчику циклов, сейчас не используются.
ALTER TABLE devices ADD COLUMN IF NOT EXISTS bucket_productivity_m3h double precision;  -- м³/ч
