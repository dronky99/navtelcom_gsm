-- Параметры ковша для расчёта объёма по счётчику циклов (блок 3 веб-интерфейса).
ALTER TABLE devices ADD COLUMN IF NOT EXISTS bucket_volume_m3   double precision;               -- объём ковша, м³
ALTER TABLE devices ADD COLUMN IF NOT EXISTS bucket_fill_factor double precision NOT NULL DEFAULT 1.0;  -- коэф. наполнения
