"use strict";

const TZ = Intl.DateTimeFormat().resolvedOptions().timeZone || "Asia/Yekaterinburg";
const state = { device: null, period: "day", date: todayISO(), me: null };
const charts = {};

// ---------------------------------------------------------------- утилиты
function todayISO() {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}
function $(sel, root = document) { return root.querySelector(sel); }
function cssVar(name) { return getComputedStyle(document.documentElement).getPropertyValue(name).trim(); }
function fmt(v, nd = 1) { return v === null || v === undefined ? "—" : Number(v).toLocaleString("ru-RU", { maximumFractionDigits: nd, minimumFractionDigits: nd }); }
function last(series) { return series && series.length ? series[series.length - 1][1] : null; }
function store(k, v) { try { localStorage.setItem(k, v); } catch (e) { /* нет хранилища */ } }
function load(k) { try { return localStorage.getItem(k); } catch (e) { return null; } }

async function api(path, opts = {}) {
  const r = await fetch(path, {
    ...opts,
    headers: { "Content-Type": "application/json", "X-Requested-With": "navtelecom", ...(opts.headers || {}) },
  });
  if (r.status === 401) { location.href = "/login"; throw new Error("unauthorized"); }
  const text = await r.text();
  let data = null;
  try { data = text ? JSON.parse(text) : null; } catch (e) { data = { error: text }; }
  if (!r.ok) throw new Error((data && data.error) || `Ошибка ${r.status}`);
  return data;
}

function shiftDate(iso, period, dir) {
  const [y, m, d] = iso.split("-").map(Number);
  const dt = new Date(y, m - 1, d);
  if (period === "day") dt.setDate(dt.getDate() + dir);
  else if (period === "month") { dt.setDate(1); dt.setMonth(dt.getMonth() + dir); }
  else { dt.setDate(1); dt.setMonth(dt.getMonth() + 3 * dir); }
  return `${dt.getFullYear()}-${String(dt.getMonth() + 1).padStart(2, "0")}-${String(dt.getDate()).padStart(2, "0")}`;
}

function periodTitle(p) {
  const s = new Date(p.start);
  if (p.kind === "day") return s.toLocaleDateString("ru-RU", { day: "numeric", month: "long", year: "numeric", weekday: "long" });
  if (p.kind === "month") return s.toLocaleDateString("ru-RU", { month: "long", year: "numeric" });
  return `${Math.floor(s.getMonth() / 3) + 1}-й квартал ${s.getFullYear()} г.`;
}

// ---------------------------------------------------------------- графики
function tickFormatter(kind) {
  const f = kind === "day"
    ? new Intl.DateTimeFormat("ru-RU", { hour: "2-digit", minute: "2-digit" })
    : new Intl.DateTimeFormat("ru-RU", { day: "2-digit", month: "2-digit" });
  return (v) => f.format(new Date(v));
}
const tooltipDate = new Intl.DateTimeFormat("ru-RU", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" });

function drawChart(key, canvas, datasets, period, yOpts = {}) {
  if (charts[key]) charts[key].destroy();
  const text = cssVar("--muted"), grid = cssVar("--grid");
  const scales = {
    x: {
      type: "linear", min: period.start, max: period.end,
      ticks: {
        color: text, maxTicksLimit: 10, callback: tickFormatter(period.kind),
        // шаг от начала периода (локальная полночь): 3 ч / 5 дней / 7 дней
        stepSize: { day: 3 * 3600e3, month: 5 * 86400e3, quarter: 7 * 86400e3 }[period.kind],
      },
      grid: { color: grid },
    },
    y: { grid: { color: grid }, ...yOpts.y, ticks: { color: text, ...(yOpts.y && yOpts.y.ticks) } },
  };
  if (yOpts.y2) scales.y2 = { position: "right", ticks: { color: text }, grid: { drawOnChartArea: false }, ...yOpts.y2 };
  charts[key] = new Chart(canvas, {
    type: "line",
    data: { datasets },
    options: {
      responsive: true, maintainAspectRatio: false, animation: false, parsing: false,
      interaction: { mode: "nearest", axis: "x", intersect: false },
      plugins: {
        legend: { display: datasets.length > 1, labels: { color: text, boxWidth: 12 } },
        tooltip: {
          callbacks: {
            title: yOpts.title || ((items) => items.length ? tooltipDate.format(new Date(items[0].parsed.x)) : ""),
            label: yOpts.label || ((c) => `${c.dataset.label}: ${fmt(c.parsed.y, 2)}`),
          },
        },
      },
      scales,
      elements: { point: { radius: 0, hoverRadius: 4 }, line: { borderWidth: 2, tension: 0.15 } },
    },
  });
}

function ds(label, series, color, extra = {}) {
  return {
    label, data: (series || []).map(([x, y]) => ({ x, y })),
    borderColor: color, backgroundColor: color, spanGaps: false, ...extra,
  };
}

function setEmpty(cardId, message) {
  const card = document.getElementById(cardId);
  const empty = $(".empty", card);
  if (message) {
    card.classList.add("is-empty");
    empty.textContent = message;
    empty.hidden = false;
  } else {
    card.classList.remove("is-empty");
    empty.hidden = true;
  }
}

// ---------------------------------------------------------------- отрисовка блоков
function render(d) {
  const p = d.period;
  $("#period-title").textContent = `${periodTitle(p)} · часовой пояс ${p.tz}`;
  $("#kpi-records").textContent = d.records.toLocaleString("ru-RU");
  $("#kpi-motohours").textContent = d.motohours ? fmt(d.motohours.total, 1) : "—";
  $("#kpi-fuel").textContent = d.fuel_consumption ? fmt(d.fuel_consumption.total, 1) : "—";
  $("#kpi-ext").textContent = fmt(last(d.power.ext), 2);
  $("#kpi-int").textContent = fmt(last(d.power.int), 2);
  const g = last(d.gsm);
  $("#kpi-gsm").textContent = g === null ? "—" : `${Math.round(g)} / 31`;

  // 1. Моточасы
  const mh = document.getElementById("card-motohours");
  if (d.motohours) {
    $("[data-sub]", mh).textContent = `${d.motohours.source}. Показание: ${fmt(d.motohours.last, 1)} ч, наработка за период: ${fmt(d.motohours.total, 1)} ч`;
    setEmpty("card-motohours", null);
    drawChart("mh", $("canvas", mh), [ds("Моточасы, ч", d.motohours.points, cssVar("--s1"))], p);
  } else {
    $("[data-sub]", mh).textContent = "Поля 37 / 67 / 205";
    setEmpty("card-motohours", "Нет данных о моточасах за период. Проверьте, что в терминале настроен датчик работы двигателя или CAN.");
  }

  // 2. Расход топлива
  const fc = document.getElementById("card-fuel");
  if (d.fuel_consumption) {
    $("[data-sub]", fc).textContent = `${d.fuel_consumption.source}. За период: ${fmt(d.fuel_consumption.total, 1)} л`;
    setEmpty("card-fuel", null);
    drawChart("fuelTotal", $("canvas[data-chart=total]", fc), [ds("Расход, л", d.fuel_consumption.points, cssVar("--s2"))], p);
    drawChart("fuelRate", $("canvas[data-chart=rate]", fc), [ds("Расход, л/ч", d.fuel_consumption.rate, cssVar("--s3"), { stepped: true })], p, { y: { min: 0 } });
  } else {
    $("[data-sub]", fc).textContent = "CAN (поле 54) или BLE-расходомер";
    setEmpty("card-fuel", "Нет данных о расходе топлива за период. Источник: CAN-шина или расходомер — сейчас не подключены.");
  }

  // 3. Цикл работы ковша — время работы по статусу датчика (расчёт по счётчику циклов отключён)
  renderBucket(d.bucket_work, p);

  // 5. Питание
  const pw = document.getElementById("card-power");
  if (d.power.ext.length || d.power.int.length) {
    setEmpty("card-power", null);
    drawChart("power", $("canvas", pw), [
      ds("Основное, В", d.power.ext, cssVar("--s1")),
      ds("Резервное, В", d.power.int, cssVar("--s2")),
    ], p, { y: { min: 0 } });
  } else setEmpty("card-power", "Нет данных за период");

  // 6. GSM
  const gs = document.getElementById("card-gsm");
  if (d.gsm.length) {
    setEmpty("card-gsm", null);
    drawChart("gsm", $("canvas", gs), [ds("GSM", d.gsm, cssVar("--s3"))], p, {
      y: { min: 0, max: 31 },
      label: (c) => `GSM: ${fmt(c.parsed.y, 0)} (≈ ${Math.round(-113 + 2 * c.parsed.y)} дБм)`,
    });
  } else setEmpty("card-gsm", "Нет данных за период");

  // 7. Уровень топлива (Escort TD-BLE → слот ДУТ)
  const fl = document.getElementById("card-fuellevel");
  $("[data-sub]", fl).textContent = `Слот ДУТ №${d.fuel_level.slot}: уровень (отн. ед. или 0,1 л при тарировке) и температура, °C`;
  if (d.fuel_level.level.length) {
    setEmpty("card-fuellevel", null);
    drawChart("fuelLevel", $("canvas", fl), [
      ds("Уровень", d.fuel_level.level, cssVar("--s1"), { yAxisID: "y" }),
      ds("Температура, °C", d.fuel_level.temp, cssVar("--s2"), { yAxisID: "y2" }),
    ], p, { y: { min: 0 }, y2: {} });
  } else setEmpty("card-fuellevel", `Нет данных от датчика в слоте ДУТ №${d.fuel_level.slot} за период`);

  // 8. Углы наклона (Escort DU-BLE → пользовательский параметр user_2u_1; as1..as4 — штатные поля)
  const tl = document.getElementById("card-tilt");
  renderTiltSensor(d.tilt_sensor);
  const keys = Object.keys(d.tilt);
  if (keys.length) {
    setEmpty("card-tilt", null);
    const colors = [cssVar("--s1"), cssVar("--s2"), cssVar("--s3"), cssVar("--s4"), cssVar("--s1")];
    const name = (k) => (k === "du" ? "Угол наклона, °" : `Датчик ${k.slice(2)}, °`);
    drawChart("tilt", $("canvas", tl),
      keys.map((k, i) => ds(name(k), d.tilt[k], colors[i], { pointRadius: 3, tension: 0 })), p, {
        y: { min: 0, max: 180, ticks: { stepSize: 30 } },
        label: (c) => `${c.dataset.label.replace(", °", "")}: ${fmt(c.parsed.y, 0)}°` + (p.kind === "day" ? "" : " (макс. за интервал)"),
      });
  } else {
    setEmpty("card-tilt", "За период нет данных об угле наклона от датчика.");
  }
}

function renderTiltSensor(s) {
  const bat = $("#tilt-bat"), bt = $("#tilt-bt"), time = $("#tilt-state-time");
  bat.textContent = s && s.battery_v !== null ? `${fmt(s.battery_v, 1)} В` : "нет данных";
  bt.classList.remove("on", "off");
  if (s && s.bt_online !== null) {
    bt.textContent = s.bt_online ? "на связи" : "нет связи";
    bt.classList.add(s.bt_online ? "on" : "off");
  } else bt.textContent = "нет данных";
  const t = Math.max((s && s.battery_t) || 0, (s && s.bt_t) || 0);
  time.textContent = t ? `по данным на ${tooltipDate.format(new Date(t))}` : "";
}

// ---------------------------------------------------------------- 3. ковш: время работы
// Время работы — пока статус датчика (user_4u_1) показывает сработку.
// Объём = время работы, ч × производительность, м³/ч (пересчитывается сразу при вводе).
let bucketData = null;
const hourFmt = new Intl.DateTimeFormat("ru-RU", { hour: "2-digit", minute: "2-digit" });
const dayFmt = new Intl.DateTimeFormat("ru-RU", { day: "2-digit", month: "2-digit" });

function num(v) { const x = parseFloat(String(v).replace(",", ".")); return Number.isFinite(x) && x > 0 ? x : null; }
function bucketRate() { return num($("#bucket-rate").value); }
function fmtDuration(sec) {
  const m = Math.round(sec / 60), h = Math.floor(m / 60);
  return h ? `${h} ч ${String(m % 60).padStart(2, "0")} мин` : `${m} мин`;
}
function workVolume(sec) {
  const r = bucketRate();
  return r && sec !== null && sec !== undefined ? (sec / 3600) * r : null;
}
function binRange(i) {
  const [s, e] = bucketData.ranges[i];
  if (bucketData.bin === "hour") return `${dayFmt.format(new Date(s))}, ${hourFmt.format(new Date(s))}–${hourFmt.format(new Date(e))}`;
  if (bucketData.bin === "day") return dayFmt.format(new Date(s));
  return `${dayFmt.format(new Date(s))}–${dayFmt.format(new Date(e - 1))}`;
}

function renderBucket(b, p) {
  bucketData = b;
  const card = document.getElementById("card-bucket");
  $("#bucket-rate").value = b.productivity_m3h ?? "";
  $("#bucket-msg").textContent = "";
  $("#bucket-msg").className = "form-msg";
  updateBucketKpi();
  if (b.has_data) {
    setEmpty("card-bucket", null);
    const inHours = b.bin !== "hour";      // день — минуты в часе, месяц/квартал — часы
    drawChart("bucket", $("canvas", card), [ds(`Работа ковша, ${inHours ? "ч" : "мин"}`,
      b.bins.map(([x, sec]) => [x, inHours ? sec / 3600 : sec / 60]), cssVar("--s1"), {
        type: "bar", borderWidth: 0, barPercentage: 0.9, categoryPercentage: 1,
      })], p, {
      y: inHours ? { min: 0 } : { min: 0, max: 60, ticks: { stepSize: 10 } },
      title: (items) => (items.length ? binRange(items[0].dataIndex) : ""),
      label: (c) => {
        const sec = b.bins[c.dataIndex][1];
        const vol = workVolume(sec);
        return `Работа: ${fmtDuration(sec)}` + (vol !== null ? ` · ≈ ${fmt(vol, 1)} м³` : "");
      },
    });
  } else {
    setEmpty("card-bucket", "За период нет данных о статусе датчика (параметр user_4u_1).");
  }
}

function updateBucketKpi() {
  const b = bucketData;
  if (!b) return;
  const r = bucketRate();
  $("#bucket-time").textContent = b.has_data ? fmtDuration(b.work_sec) : "—";
  const vol = b.has_data ? workVolume(b.work_sec) : null;
  $("#bucket-vol").textContent = vol === null ? "—" : `${fmt(vol, 1)} м³`;
  $("#bucket-formula").textContent = r
    ? `${b.has_data ? fmt(b.work_sec / 3600, 2) : "время"} ч × ${fmt(r, 1)} м³/ч`
    : "Укажите производительность для расчёта";
  const st = b.status, el = $("#bucket-status");
  el.classList.remove("on", "off");
  if (st && st.on !== null) {
    el.textContent = st.on ? "сработка" : "нет сработки";
    el.classList.add(st.on ? "on" : "off");
  } else el.textContent = "нет данных";
  $("#bucket-status-t").textContent = st && st.t ? `на ${tooltipDate.format(new Date(st.t))}` : "";
}

$("#bucket-rate").addEventListener("input", () => {
  const msg = $("#bucket-msg");
  msg.textContent = state.me && state.me.is_superuser ? "Не сохранено" : "";
  msg.className = "form-msg";
  updateBucketKpi();
});

$("#bucket-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const msg = $("#bucket-msg");
  const r = bucketRate();
  msg.className = "form-msg";
  if (!r || r > 10000) {
    msg.textContent = "Производительность — от 0 до 10 000 м³/ч";
    msg.classList.add("error");
    return;
  }
  try {
    await api(`/api/devices/${state.device}/bucket`, { method: "PUT", body: JSON.stringify({ productivity_m3h: r }) });
    if (bucketData) bucketData.productivity_m3h = r;
    msg.textContent = "Сохранено";
    msg.classList.add("ok");
  } catch (err) {
    msg.textContent = err.message;
    msg.classList.add("error");
  }
});

/* ОТКЛЮЧЕНО: расчёт по счётчику циклов user_2u_2 (циклы × объём ковша × коэф. наполнения)
let bucketData = null;
const hourFmt = new Intl.DateTimeFormat("ru-RU", { hour: "2-digit", minute: "2-digit" });
const dayFmt = new Intl.DateTimeFormat("ru-RU", { day: "2-digit", month: "2-digit" });

function num(v) { const x = parseFloat(String(v).replace(",", ".")); return Number.isFinite(x) && x > 0 ? x : null; }
function bucketParams() { return { v: num($("#bucket-volume").value), f: num($("#bucket-fill").value) }; }
function bucketVolume(n) {
  const { v, f } = bucketParams();
  return v && f && n !== null && n !== undefined ? n * v * f : null;
}
function binRange(i) {
  const [s, e] = bucketData.ranges[i];
  if (bucketData.bin === "hour") return `${dayFmt.format(new Date(s))}, ${hourFmt.format(new Date(s))}–${hourFmt.format(new Date(e))}`;
  if (bucketData.bin === "day") return dayFmt.format(new Date(s));
  return `${dayFmt.format(new Date(s))}–${dayFmt.format(new Date(e - 1))}`;
}

function renderBucket(b, p) {
  bucketData = b;
  const card = document.getElementById("card-bucket");
  $("#bucket-volume").value = b.volume_m3 ?? "";
  $("#bucket-fill").value = b.fill_factor ?? 1;
  $("#bucket-msg").textContent = "";
  updateBucketKpi();
  if (b.has_data) {
    setEmpty("card-bucket", null);
    drawChart("bucket", $("canvas", card), [ds("Циклов", b.bins, cssVar("--s1"), {
      type: "bar", borderWidth: 0, barPercentage: 0.9, categoryPercentage: 1,
    })], p, {
      y: { min: 0, ticks: { precision: 0 } },
      title: (items) => (items.length ? binRange(items[0].dataIndex) : ""),
      label: (c) => {
        const vol = bucketVolume(c.parsed.y);
        return `Циклов: ${c.parsed.y}` + (vol !== null ? ` · ≈ ${fmt(vol, 2)} м³` : "");
      },
    });
  } else {
    setEmpty("card-bucket", "За период нет данных счётчика циклов ковша (параметр user_2u_2).");
  }
}

function updateBucketKpi() {
  const b = bucketData;
  if (!b) return;
  const { v, f } = bucketParams();
  $("#bucket-cycles").textContent = b.has_data ? b.total.toLocaleString("ru-RU") : "—";
  const vol = b.has_data ? bucketVolume(b.total) : null;
  $("#bucket-vol").textContent = vol === null ? "—" : `${fmt(vol, 2)} м³`;
  $("#bucket-formula").textContent = v && f
    ? `${b.has_data ? b.total.toLocaleString("ru-RU") : "циклы"} × ${fmt(v, 2)} м³ × ${fmt(f, 2)}`
    : "Укажите объём ковша для расчёта";
  $("#bucket-counter").textContent = b.counter === null ? "—" : b.counter.toLocaleString("ru-RU");
  $("#bucket-counter-t").textContent = b.counter_t ? `на ${tooltipDate.format(new Date(b.counter_t))}` : "";
}

["#bucket-volume", "#bucket-fill"].forEach((sel) => $(sel).addEventListener("input", () => {
  const msg = $("#bucket-msg");
  msg.textContent = state.me && state.me.is_superuser ? "Не сохранено" : "";
  msg.className = "form-msg";
  updateBucketKpi();
}));

$("#bucket-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const msg = $("#bucket-msg");
  const { v, f } = bucketParams();
  msg.className = "form-msg";
  if (!v || v > 50 || !f || f > 2) {
    msg.textContent = "Объём — от 0 до 50 м³, коэффициент — от 0 до 2";
    msg.classList.add("error");
    return;
  }
  try {
    await api(`/api/devices/${state.device}/bucket`, { method: "PUT", body: JSON.stringify({ volume_m3: v, fill_factor: f }) });
    if (bucketData) { bucketData.volume_m3 = v; bucketData.fill_factor = f; }
    msg.textContent = "Сохранено";
    msg.classList.add("ok");
  } catch (err) {
    msg.textContent = err.message;
    msg.classList.add("error");
  }
});
*/

// ---------------------------------------------------------------- 4. карта
const SPEED_BINS = [
  { max: 5, color: "#7a8699" }, { max: 20, color: "#2e9d5b" }, { max: 40, color: "#d4a106" },
  { max: 60, color: "#e8710a" }, { max: Infinity, color: "#d93025" },
];
const GAP_MS = 10 * 60 * 1000;   // разрыв данных > 10 мин — пунктир
const mapState = { map: null, track: null, stops: null, events: null, last: null };
const dtFmt = new Intl.DateTimeFormat("ru-RU", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" });
const tFmt = new Intl.DateTimeFormat("ru-RU", { hour: "2-digit", minute: "2-digit" });

function speedColor(v) { return SPEED_BINS.find((b) => v < b.max).color; }
function esc(t) { const d = document.createElement("div"); d.textContent = t == null ? "" : String(t); return d.innerHTML; }

function ensureMap() {
  if (mapState.map || typeof L === "undefined") return mapState.map;
  const map = L.map("map", { zoomControl: true, attributionControl: true, preferCanvas: true });
  L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
    maxZoom: 19,
    attribution: '&copy; <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">участники OpenStreetMap</a>',
  }).addTo(map);
  map.attributionControl.setPrefix(false);
  mapState.track = L.layerGroup().addTo(map);
  mapState.stops = L.layerGroup().addTo(map);
  mapState.events = L.layerGroup().addTo(map);
  mapState.last = L.layerGroup().addTo(map);
  map.setView([55.19, 61.36], 11);
  mapState.map = map;
  $("#show-stops").addEventListener("change", (e) => toggleLayer(mapState.stops, e.target.checked));
  $("#show-events").addEventListener("change", (e) => toggleLayer(mapState.events, e.target.checked));
  return map;
}
function toggleLayer(layer, on) { if (on) layer.addTo(mapState.map); else layer.remove(); }

function drawTrack(points) {
  // Отрезки одного цвета объединяем в одну линию; разрывы по времени — пунктиром
  let cur = null;
  const flush = () => { if (cur && cur.pts.length > 1) L.polyline(cur.pts, cur.style).addTo(mapState.track); };
  for (let i = 1; i < points.length; i++) {
    const [t0, la0, lo0] = points[i - 1];
    const [t1, la1, lo1, sp] = points[i];
    const gap = t1 - t0 > GAP_MS;
    const key = gap ? "gap" : speedColor(sp);
    if (!cur || cur.key !== key) {
      flush();
      cur = {
        key, pts: [[la0, lo0]],
        style: gap ? { color: "#7a8699", weight: 3, opacity: 0.8, dashArray: "4 8" }
                   : { color: key, weight: 4, opacity: 0.9 },
      };
    }
    cur.pts.push([la1, lo1]);
  }
  flush();
}

function renderTrack(d) {
  const card = document.getElementById("card-position");
  const sub = $("[data-sub]", card);
  const note = $("#map-note");
  const st = d.stats;
  const map = ensureMap();
  if (!map) { setEmpty("card-position", "Не удалось загрузить библиотеку карты"); return; }
  [mapState.track, mapState.stops, mapState.events, mapState.last].forEach((l) => l.clearLayers());

  if (!d.points.length && !d.last) {
    sub.textContent = "Нет ни одной точки с валидными координатами";
    setEmpty("card-position", "Терминал ещё не передавал координаты: навигация невалидна (нет спутников).");
    return;
  }
  setEmpty("card-position", null);
  const dist = st.mileage_km != null ? `${fmt(st.mileage_km, 1)} км (по одометру)` : `${fmt(st.distance_km, 1)} км`;
  sub.textContent = d.points.length
    ? `Пробег ${dist} · макс. ${fmt(st.max_speed_kmh, 0)} км/ч · стоянок ${st.stops} · событий ${st.events} · точек ${st.shown_points} (отброшено выбросов GPS: ${st.filtered_out})`
    : "За период нет точек с валидными координатами";

  drawTrack(d.points);
  const bounds = d.points.map((p) => [p[1], p[2]]);

  d.stops.forEach((s) => {
    L.circleMarker([s.lat, s.lon], { radius: 7, color: "#fff", weight: 2, fillColor: "#1a73e8", fillOpacity: 1 })
      .bindPopup(`<b>Стоянка</b><br>${dtFmt.format(new Date(s.start))} — ${s.ongoing ? "продолжается" : tFmt.format(new Date(s.end))}<br>${fmt(s.duration_min, 0)} мин`)
      .addTo(mapState.stops);
    bounds.push([s.lat, s.lon]);
  });
  d.events.forEach((e) => {
    L.circleMarker([e.lat, e.lon], { radius: 5, color: "#fff", weight: 1.5, fillColor: "#d93025", fillOpacity: 1 })
      .bindPopup(`<b>${esc(e.alias || e.code)}</b><br>${esc(e.text || "")}<br>${dtFmt.format(new Date(e.t))}`)
      .addTo(mapState.events);
  });

  if (d.last) {
    const ago = d.last_seen ? Math.round((Date.now() - new Date(d.last_seen)) / 60000) : null;
    L.circleMarker([d.last.lat, d.last.lon], { radius: 8, color: "#fff", weight: 3, fillColor: "#111", fillOpacity: 1 })
      .bindPopup(`<b>Последняя позиция</b><br>${dtFmt.format(new Date(d.last.t))}<br>скорость ${fmt(d.last.speed_kmh, 0)} км/ч, спутников ${d.last.sats ?? "—"}` +
                 (ago !== null ? `<br>на связи ${ago < 1 ? "только что" : `${ago} мин назад`}` : ""))
      .addTo(mapState.last);
  }

  if (!d.points.length && d.last) {
    note.textContent = `За период нет точек с координатами. Показана последняя известная позиция: ${dtFmt.format(new Date(d.last.t))}.`;
    note.hidden = false;
    map.setView([d.last.lat, d.last.lon], 15);
  } else {
    note.hidden = true;
    if (bounds.length === 1) map.setView(bounds[0], 16);
    else map.fitBounds(bounds, { padding: [24, 24], maxZoom: 17 });
  }
  setTimeout(() => map.invalidateSize(), 0);
}

// ---------------------------------------------------------------- загрузка
async function refresh() {
  if (!state.device) return;
  $("#date").value = state.date;
  document.querySelectorAll(".segmented button").forEach((b) => b.classList.toggle("active", b.dataset.period === state.period));
  store("nt.device", state.device); store("nt.period", state.period);
  const q = new URLSearchParams({ device_id: state.device, period: state.period, date: state.date, tz: TZ });
  document.body.setAttribute("aria-busy", "true");
  try {
    const [series, trackData] = await Promise.all([api(`/api/series?${q}`), api(`/api/track?${q}`)]);
    render(series);
    renderTrack(trackData);
  } catch (e) {
    $("#period-title").textContent = `Ошибка загрузки: ${e.message}`;
  } finally {
    document.body.removeAttribute("aria-busy");
  }
}

async function init() {
  state.me = await api("/api/me");
  $("#whoami").textContent = state.me.username;
  $("#btn-users").hidden = !state.me.is_superuser;
  $("#bucket-save").hidden = !state.me.is_superuser;

  const devices = await api("/api/devices");
  const sel = $("#device");
  sel.replaceChildren(...devices.map((d) => {
    const o = document.createElement("option");
    o.value = d.id;
    o.textContent = d.name === d.imei ? d.imei : `${d.name} (${d.imei})`;
    return o;
  }));
  if (!devices.length) {
    $("#period-title").textContent = "Нет подключённых устройств";
    return;
  }
  const saved = load("nt.device");
  state.device = devices.some((d) => String(d.id) === saved) ? saved : String(devices[0].id);
  sel.value = state.device;
  const sp = load("nt.period");
  if (["day", "month", "quarter"].includes(sp)) state.period = sp;
  await refresh();
}

$("#device").addEventListener("change", (e) => { state.device = e.target.value; refresh(); });
document.querySelectorAll(".segmented button").forEach((b) =>
  b.addEventListener("click", () => { state.period = b.dataset.period; refresh(); }));
$("#date").addEventListener("change", (e) => { if (e.target.value) { state.date = e.target.value; refresh(); } });
$("#prev").addEventListener("click", () => { state.date = shiftDate(state.date, state.period, -1); refresh(); });
$("#next").addEventListener("click", () => { state.date = shiftDate(state.date, state.period, 1); refresh(); });
$("#btn-logout").addEventListener("click", async () => {
  await api("/api/logout", { method: "POST", body: "{}" }).catch(() => {});
  location.href = "/login";
});

// ---------------------------------------------------------------- пользователи
function cell(text, cls) {
  const td = document.createElement("td");
  if (cls) td.className = cls;
  if (text !== undefined) td.textContent = text;
  return td;
}
function button(label, onClick) {
  const b = document.createElement("button");
  b.type = "button"; b.textContent = label; b.addEventListener("click", onClick);
  return b;
}

async function loadUsers() {
  const users = await api("/api/users");
  const body = $("#users-body");
  body.replaceChildren(...users.map((u) => {
    const tr = document.createElement("tr");
    tr.append(cell(u.username), cell(u.is_superuser ? "Администратор" : "Пользователь"));
    const st = cell(); const badge = document.createElement("span");
    badge.className = "badge" + (u.is_active ? "" : " off");
    badge.textContent = u.is_active ? "активен" : "отключён";
    st.append(badge); tr.append(st);
    tr.append(cell(u.last_login_at ? new Date(u.last_login_at).toLocaleString("ru-RU") : "—"));
    const act = cell(undefined, "actions");
    const self = u.id === state.me.id;
    act.append(button("Сменить пароль", async () => {
      const pw = prompt(`Новый пароль для ${u.username} (от 8 символов):`);
      if (!pw) return;
      try { await api(`/api/users/${u.id}`, { method: "PATCH", body: JSON.stringify({ password: pw }) }); alertUser("Пароль изменён"); }
      catch (e) { alertUser(e.message, true); }
    }));
    if (!self) {
      act.append(button(u.is_active ? "Отключить" : "Включить", () => patchUser(u.id, { is_active: !u.is_active })));
      act.append(button(u.is_superuser ? "Снять админа" : "Сделать админом", () => patchUser(u.id, { is_superuser: !u.is_superuser })));
    }
    tr.append(act);
    return tr;
  }));
}
function alertUser(msg, isErr) {
  const e = $("#user-error");
  e.textContent = msg; e.className = isErr ? "error" : "ok"; e.hidden = false;
}
async function patchUser(id, body) {
  try { await api(`/api/users/${id}`, { method: "PATCH", body: JSON.stringify(body) }); await loadUsers(); }
  catch (e) { alertUser(e.message, true); }
}

$("#btn-users").addEventListener("click", async () => {
  $("#user-error").hidden = true;
  await loadUsers();
  $("#dlg-users").showModal();
});
$("#user-form").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const f = ev.target;
  try {
    await api("/api/users", { method: "POST", body: JSON.stringify({
      username: f.username.value.trim(), password: f.password.value, is_superuser: f.is_superuser.checked,
    }) });
    f.reset();
    alertUser("Пользователь добавлен");
    await loadUsers();
  } catch (e) { alertUser(e.message, true); }
});

// ---------------------------------------------------------------- свой пароль
$("#btn-password").addEventListener("click", () => {
  $("#password-form").reset(); $("#password-error").hidden = true; $("#password-ok").hidden = true;
  $("#dlg-password").showModal();
});
$("#password-form").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const f = ev.target, err = $("#password-error");
  err.hidden = true; $("#password-ok").hidden = true;
  if (f.new_password.value !== f.new_password2.value) { err.textContent = "Пароли не совпадают"; err.hidden = false; return; }
  try {
    await api("/api/me/password", { method: "POST", body: JSON.stringify({ old_password: f.old_password.value, new_password: f.new_password.value }) });
    f.reset(); $("#password-ok").hidden = false;
  } catch (e) { err.textContent = e.message; err.hidden = false; }
});

init().catch((e) => { $("#period-title").textContent = `Ошибка: ${e.message}`; });
