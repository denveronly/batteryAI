"use strict";

// Relative URLs keep working behind the Home Assistant ingress path prefix.
const api = (path, options) =>
  fetch(path, options).then(async (r) => {
    const body = await r.json().catch(() => ({}));
    if (!r.ok && !body.error) throw new Error(`${path}: HTTP ${r.status}`);
    return body;
  });

const css = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();
const $ = (id) => document.getElementById(id);
const charts = {};
let status = null;
let latestPrediction = null;
let refreshTimer = null;

function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs)) {
    if (key === "class") node.className = value;
    else node.setAttribute(key, value);
  }
  for (const child of children.flat()) {
    if (child === null || child === undefined || child === false) continue;
    node.append(child instanceof Node ? child : document.createTextNode(String(child)));
  }
  return node;
}

const fmt = (value, digits = 1) =>
  value === null || value === undefined ? "—" : Number(value).toFixed(digits).replace(/\.0+$/, "");
const fmtTime = (ts) =>
  new Date(ts * 1000).toLocaleString([], { weekday: "short", hour: "2-digit", minute: "2-digit" });
const fmtDateTime = (ts) =>
  new Date(ts * 1000).toLocaleString([], { dateStyle: "medium", timeStyle: "short" });
const pct = (v) => (v === null || v === undefined ? "—" : `${fmt(v, 0)} %`);
const unit = (field, fallback) => status?.units?.[field] || fallback;
const shortDate = (iso) => new Date(iso + "T12:00:00").toLocaleDateString([], { weekday: "short", day: "numeric" });

// Deye program time ranges ----------------------------------------------------

const pad2 = (n) => String(n).padStart(2, "0");
const fmtMin = (m) => `${pad2(Math.floor(m / 60))}:${pad2(m % 60)}`;

function toMinutes(value) {
  const text = String(value ?? "").trim();
  if (!text || ["unknown", "unavailable", "none"].includes(text.toLowerCase())) return null;
  let h, m;
  if (text.includes(":")) [h, m] = text.split(":").map((x) => parseInt(x, 10));
  else {
    const n = parseInt(text, 10);
    if (Number.isNaN(n)) return null;
    [h, m] = [Math.floor(n / 100), n % 100];
  }
  return h >= 0 && h < 24 && m >= 0 && m < 60 ? h * 60 + m : null;
}

// slot -> [start, end] minutes. With "start" (default) a program runs from its own time
// until the next program's time, and the last one until P1: P1 00:00, P2 03:00 = 00:00–03:00.
// With "end" a program's time is the END of its range, which starts at the previous one.
function programSpans(programs) {
  const timeIsEnd = (status?.program_time_marks || "start") === "end";
  const timed = programs
    .map((p) => [toMinutes(p.time), p.slot])
    .filter(([m]) => m !== null)
    .sort((a, b) => a[0] - b[0] || a[1] - b[1]);
  const spans = {};
  timed.forEach(([minute, slot], i) => {
    spans[slot] = timeIsEnd
      ? [timed[(i - 1 + timed.length) % timed.length][0], minute]
      : [minute, timed[(i + 1) % timed.length][0]];
  });
  return spans;
}

function rangeText(span) {
  if (!span) return "—";
  return span[0] === span[1] ? `${fmtMin(span[0])} (unused)` : `${fmtMin(span[0])} – ${fmtMin(span[1])}`;
}

// Charts ----------------------------------------------------------------------

// Ticks on round local hours (3 h, 6 h, a day…) instead of wherever the data starts.
function alignedTicks(scale) {
  const span = (scale.max - scale.min) / 3_600_000;
  const step = [1, 2, 3, 6, 12, 24, 48, 72, 168].find((h) => span / h <= 9) || 336;
  const start = new Date(scale.min);
  start.setHours(0, 0, 0, 0);
  const ticks = [];
  for (let t = start.getTime(); t <= scale.max; ) {
    if (t >= scale.min) ticks.push({ value: t });
    const d = new Date(t);
    d.setHours(d.getHours() + step);
    t = d.getTime();
  }
  scale.ticks = ticks;
}

// Shaded band per Deye program range, labelled with its SOC, repeated for every day shown.
const programBands = {
  id: "programBands",
  beforeDatasetsDraw(chart, _args, opts) {
    const programs = opts.programs || [];
    if (!programs.length) return;
    const spans = programSpans(programs);
    const { ctx, chartArea, scales } = chart;
    const x = scales.x;
    const color = css("--series-target");
    const first = new Date(x.min);
    first.setHours(0, 0, 0, 0);
    first.setDate(first.getDate() - 1);
    ctx.save();
    ctx.font = "11px system-ui, sans-serif";
    ctx.textBaseline = "top";
    for (const day = new Date(first); day.getTime() <= x.max; day.setDate(day.getDate() + 1)) {
      for (const p of programs) {
        const span = spans[p.slot];
        if (!span || span[0] === span[1]) continue;
        const startDate = new Date(day);
        startDate.setMinutes(span[0]);
        const endDate = new Date(day);
        endDate.setMinutes(span[1] + (span[1] <= span[0] ? 1440 : 0));
        const left = Math.max(chartArea.left, x.getPixelForValue(startDate.getTime()));
        const right = Math.min(chartArea.right, x.getPixelForValue(endDate.getTime()));
        if (right <= left) continue;
        ctx.fillStyle = color + (p.slot % 2 ? "1f" : "0d");
        ctx.fillRect(left, chartArea.top, right - left, chartArea.bottom - chartArea.top);
        ctx.strokeStyle = color + "40";
        ctx.beginPath();
        ctx.moveTo(left, chartArea.top);
        ctx.lineTo(left, chartArea.bottom);
        ctx.stroke();
        const label = `P${p.slot}${p.soc !== null && p.soc !== undefined ? ` ${fmt(p.soc, 0)}%` : ""}`;
        if (right - left > ctx.measureText(label).width + 6) {
          ctx.fillStyle = css("--muted");
          ctx.fillText(label, left + 3, chartArea.top + 3);
        }
      }
    }
    ctx.restore();
  },
};

function timeOptions(yTitle, y = {}, y2 = null) {
  const grid = css("--grid");
  const text = css("--muted");
  const scales = {
    x: {
      type: "linear",
      grid: { color: grid },
      afterBuildTicks: alignedTicks,
      ticks: {
        color: text,
        autoSkip: false,
        callback: (v) => {
          const d = new Date(v);
          return d.getHours() === 0 && d.getMinutes() === 0
            ? d.toLocaleDateString([], { weekday: "short", day: "numeric" })
            : d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
        },
      },
    },
    y: { grid: { color: grid }, ticks: { color: text }, title: { display: true, text: yTitle, color: text }, ...y },
  };
  if (y2) scales.y2 = { position: "right", grid: { display: false }, ticks: { color: text }, title: { display: true, text: y2, color: text } };
  return {
    responsive: true,
    maintainAspectRatio: false,
    animation: false,
    interaction: { mode: "index", intersect: false },
    plugins: {
      legend: { labels: { color: text, boxWidth: 12 } },
      tooltip: { callbacks: { title: (items) => (items.length ? fmtTime(items[0].parsed.x / 1000) : "") } },
    },
    scales,
  };
}

function line(label, color, points, extra = {}) {
  return { label, data: points, borderColor: color, backgroundColor: color + "33", borderWidth: 2, pointRadius: 0, spanGaps: true, ...extra };
}

function hasPoints(datasets) {
  return datasets.some((d) => d.data.some((p) => (typeof p === "object" && p !== null ? p.y : p) !== null && (typeof p === "object" && p !== null ? p.y : p) !== undefined));
}

function upsertChart(id, config, emptyText) {
  const empty = $(id).parentElement.querySelector(".chart-empty");
  const show = hasPoints(config.data.datasets);
  if (empty) {
    empty.hidden = show;
    empty.textContent = emptyText || "No data yet.";
  }
  if (typeof Chart === "undefined") {
    if (empty) { empty.hidden = false; empty.textContent = "Chart library failed to load."; }
    return;
  }
  if (charts[id]) {
    charts[id].data = config.data;
    charts[id].options = config.options;
    charts[id].update();
  } else {
    charts[id] = new Chart($(id), config);
  }
}

const NO_READINGS =
  "No readings yet. History is imported from Home Assistant on first start (Settings → History), and new values are recorded every few minutes.";

function renderBattery(rows) {
  const pts = (key) => rows.map((r) => ({ x: r.ts * 1000, y: r[key] }));
  upsertChart("batteryChart", {
    type: "line",
    data: {
      datasets: [
        line("Battery SOC", css("--series-soc"), pts("battery_soc"), { fill: "origin" }),
        line("Program SOC (recorded)", css("--series-target"), pts("target_soc"), { stepped: true, borderDash: [6, 4], backgroundColor: "transparent" }),
      ],
    },
    options: (() => {
      const o = timeOptions("%", { min: 0, max: 100 });
      o.plugins.programBands = { programs: status?.latest?.deye_programs || [] };
      return o;
    })(),
    plugins: [programBands],
  }, NO_READINGS);
}

function renderPower(rows, predicted = []) {
  const pts = (key) => rows.map((r) => ({ x: r.ts * 1000, y: r[key] }));
  const datasets = [line("Load", css("--series-load"), pts("load_power"), { fill: "origin", backgroundColor: css("--series-load") + "22" })];
  if (predicted.length) {
    datasets.push(line("Predicted load", css("--series-target"), predicted.map((p) => ({ x: p.ts * 1000, y: p.load_w })), {
      stepped: "before", borderDash: [6, 4], borderWidth: 2, backgroundColor: "transparent",
    }));
  }
  const pv = pts("pv_power");
  if (pv.some((p) => p.y !== null)) datasets.push(line("PV", css("--series-pv"), pv, { fill: "origin", backgroundColor: css("--series-pv") + "22" }));
  appliancesList().forEach((a, i) =>
    datasets.push(line(applianceLabel(a), applianceColor(i), rows.map((r) => ({ x: r.ts * 1000, y: r.appliances?.[a.id] ?? null })))));
  const temps = pts("outdoor_temp");
  const hasTemp = temps.some((p) => p.y !== null);
  if (hasTemp) datasets.push(line("Outdoor temp", css("--series-temp"), temps, { yAxisID: "y2", borderDash: [4, 4], borderWidth: 1.5, backgroundColor: "transparent" }));
  upsertChart("loadChart", { type: "line", data: { datasets }, options: timeOptions("W", { beginAtZero: true }, hasTemp ? "°" : null) }, NO_READINGS);
}

const weekendShading = {
  id: "weekendShading",
  beforeDatasetsDraw(chart, _args, opts) {
    const { ctx, chartArea, scales } = chart;
    const days = opts.days || [];
    const width = scales.x.getPixelForValue(1) - scales.x.getPixelForValue(0) || 0;
    ctx.save();
    ctx.fillStyle = css("--weekend");
    days.forEach((day, i) => {
      if (!day.is_weekend) return;
      const x = scales.x.getPixelForValue(i);
      ctx.fillRect(x - width / 2, chartArea.top, width, chartArea.bottom - chartArea.top);
    });
    ctx.restore();
  },
};

function categoryOptions(days, yTitle, y2Title) {
  const text = css("--muted");
  const grid = css("--grid");
  const scales = {
    x: { grid: { display: false }, ticks: { color: text } },
    y: { beginAtZero: true, grid: { color: grid }, ticks: { color: text }, title: { display: true, text: yTitle, color: text } },
  };
  if (y2Title) scales.y2 = { position: "right", grid: { display: false }, ticks: { color: text }, title: { display: true, text: y2Title, color: text } };
  return {
    responsive: true,
    maintainAspectRatio: false,
    animation: false,
    interaction: { mode: "index", intersect: false },
    plugins: { legend: { labels: { color: text, boxWidth: 12 } }, weekendShading: { days } },
    scales,
  };
}

function bar(label, color, data, extra = {}) {
  return { type: "bar", label, data, backgroundColor: color, borderRadius: 4, maxBarThickness: 16, ...extra };
}

function renderDaily(days) {
  const col = (key) => days.map((d) => d[key]);
  const datasets = [bar("Consumption", css("--series-consumption"), col("consumption_kwh"))];
  appliancesList().forEach((a, i) =>
    datasets.push(bar(applianceLabel(a), applianceColor(i), days.map((d) => d.appliances?.[a.id]?.kwh ?? null))));
  if (col("pv_kwh").some((v) => v !== null)) datasets.push(bar("PV", css("--series-pv"), col("pv_kwh")));
  datasets.push({ type: "line", label: "Solar forecast", data: col("solar_forecast_kwh"), borderColor: css("--series-forecast"), backgroundColor: css("--series-forecast"), borderDash: [5, 4], pointRadius: 3, borderWidth: 1.5 });
  const hasTemp = col("temp_avg").some((v) => v !== null);
  if (hasTemp) datasets.push({ type: "line", label: "Avg temp", data: col("temp_avg"), yAxisID: "y2", borderColor: css("--series-temp"), backgroundColor: css("--series-temp"), pointRadius: 2, borderWidth: 1.5 });
  upsertChart("dailyChart", {
    data: { labels: days.map((d) => shortDate(d.date)), datasets },
    options: categoryOptions(days, "kWh", hasTemp ? "°" : null),
    plugins: [weekendShading],
  }, NO_READINGS);
}

function renderAccuracy(report) {
  const days = report.days;
  const col = (key) => days.map((d) => d[key]);
  const avg = report.average;
  $("accuracySummary").replaceChildren(
    el("span", { class: "chip" }, "Prediction accuracy ", el("b", {}, pct(avg.prediction_accuracy))),
    el("span", { class: "chip" }, "Solar forecast accuracy ", el("b", {}, pct(avg.solar_accuracy))),
    el("span", { class: "chip" }, "PV covered ", el("b", {}, pct(avg.pv_coverage)), " of consumption"),
    el("span", { class: "chip" }, "Grid share ", el("b", {}, pct(avg.grid_share))),
  );
  upsertChart("accuracyChart", {
    data: {
      labels: days.map((d) => shortDate(d.date)),
      datasets: [
        bar("Predicted", css("--series-target"), col("predicted_kwh")),
        bar("Actual", css("--series-consumption"), col("actual_kwh")),
        bar("PV", css("--series-pv"), col("pv_kwh")),
        { type: "line", label: "Prediction accuracy %", data: col("prediction_accuracy"), yAxisID: "y2", borderColor: css("--series-soc"), backgroundColor: css("--series-soc"), pointRadius: 3, borderWidth: 2 },
      ],
    },
    options: (() => {
      const o = categoryOptions(days, "kWh", "%");
      o.scales.y2.min = 0;
      o.scales.y2.max = 100;
      return o;
    })(),
    plugins: [weekendShading],
  }, "No completed days with a prediction yet. Accuracy appears the day after the first prediction.");

  const header = ["Day", "Predicted", "Actual", "Accuracy", "Solar fcst", "PV", "Solar acc.", "PV covered", "Grid", "Temp"];
  $("accuracyTable").replaceChildren(
    el("tr", {}, ...header.map((h) => el("th", {}, h))),
    ...days.slice().reverse().map((d) =>
      el("tr", {},
        el("td", {}, shortDate(d.date)),
        el("td", {}, d.predicted_kwh === null ? "—" : `${fmt(d.predicted_kwh)} kWh`),
        el("td", {}, d.actual_kwh === null ? "—" : `${fmt(d.actual_kwh)} kWh`),
        el("td", {}, pct(d.prediction_accuracy)),
        el("td", {}, d.solar_forecast_kwh === null ? "—" : `${fmt(d.solar_forecast_kwh)} kWh`),
        el("td", {}, d.pv_kwh === null ? "—" : `${fmt(d.pv_kwh)} kWh`),
        el("td", {}, pct(d.solar_accuracy)),
        el("td", {}, pct(d.pv_coverage)),
        el("td", {}, pct(d.grid_share)),
        el("td", {}, d.temp_avg === null ? "—" : `${fmt(d.temp_avg)}°`),
      )),
  );
}

// Grid availability -----------------------------------------------------------

function renderGrid(g, hours) {
  $("gridCard").hidden = !g.entity;
  if (!g.entity) return;
  const now = Date.now();
  const from = now - hours * 3600 * 1000;
  const at = (ts) => new Date(ts * 1000).toLocaleString([], { weekday: "short", hour: "2-digit", minute: "2-digit" });
  const dur = (m) => (m >= 60 ? `${Math.floor(m / 60)} h ${pad2(m % 60)} min` : `${m} min`);
  // Stepped availability: 1 = grid on, 0 = outage.
  const points = [{ x: from, y: 1 }];
  for (const o of g.outages) {
    const start = Math.max(o.start * 1000, from);
    const end = o.end ? o.end * 1000 : now;
    points.push({ x: start, y: 1 }, { x: start, y: 0 }, { x: end, y: 0 });
    if (o.end) points.push({ x: end, y: 1 });
  }
  if (g.up !== false) points.push({ x: now, y: 1 });
  const options = timeOptions("Grid", { min: -0.1, max: 1.1, ticks: { color: css("--muted"), stepSize: 1, callback: (v) => (v === 1 ? "On" : v === 0 ? "Off" : "") } });
  options.scales.x.min = from;
  options.scales.x.max = now;
  options.plugins.legend = { display: false };
  upsertChart("gridChart", {
    type: "line",
    data: { datasets: [line("Grid", css("--series-pv"), points, { stepped: true, fill: "origin", backgroundColor: css("--series-pv") + "22" })] },
    options,
  }, "No grid data yet.");
  const h = g.hours_without_grid || {};
  $("gridInfo").textContent = `${g.up === false ? "⚠ Outage now" : g.up ? "Grid on" : "Unknown"} · without grid: yesterday ${h.yesterday ?? 0} h, today ${h.today ?? 0} h${g.scheduled_hours_today !== null && g.scheduled_hours_today !== undefined ? ` (scheduled ${g.scheduled_hours_today} h)` : ""} · last 7 days: ${g.week.count} outages, ${dur(g.week.minutes)}`
    + (g.strict ? ` · 🔒 strict: ${g.strict}` : "") + (g.backfilling ? " · reading history…" : "");
  const recent = g.outages.slice().reverse().slice(0, 10);
  $("gridOutages").replaceChildren(
    el("tr", {}, el("th", {}, "Outage"), el("th", {}, "Until"), el("th", { class: "num" }, "Duration")),
    ...(recent.length ? recent.map((o) => el("tr", {}, el("td", {}, at(o.start)), el("td", {}, o.end ? at(o.end) : "now"), el("td", { class: "num" }, dur(o.minutes))))
      : [el("tr", {}, el("td", { class: "empty", colspan: 3 }, "No outages in this period."))]),
  );
  const expectedRows = [["Today", g.expected.today], ["Tomorrow", g.expected.tomorrow]].flatMap(([day, list]) =>
    list.map((w) => el("tr", {}, el("td", {}, day), el("td", {}, `${w.from}–${w.to}`, w.shift_hours ? el("span", { class: "hint" }, ` ±${w.shift_hours} h`) : ""), el("td", { class: "num" }, dur(w.minutes)))));
  $("gridExpected").replaceChildren(
    el("tr", {}, el("th", {}, "Expected"), el("th", {}, "Window"), el("th", { class: "num" }, "Length")),
    ...(expectedRows.length ? expectedRows : [el("tr", {}, el("td", { class: "empty", colspan: 3 }, "No outages expected (none yesterday)."))]),
  );
}

// Status, tiles, programs, control ---------------------------------------------

// Colour block of a grid tariff: the most expensive red (eco-peak), cheaper ones purple.
function tariffBlock(name) {
  const order = (status?.tariff?.tariffs || []).slice().sort((a, b) => b.price_per_kwh - a.price_per_kwh).map((t) => t.name);
  const index = order.indexOf(name);
  return index === 0 ? "eco-peak" : index > 0 ? "eco-cheap" : "";
}

// A tile with one of the Economy colour blocks (eco-peak red, eco-cheap purple, eco-sun yellow).
function tinted(node, cls) {
  node.classList.add(cls);
  return node;
}

function tile(label, value, suffix) {
  return el("div", { class: "tile" }, el("div", { class: "label" }, label), el("div", { class: "value" }, value, suffix ? el("small", {}, " ", suffix) : null));
}

// "kWh · forecast 80.8 × 110%" when the solar forecast correction is not 100%.
function solarSuffix(key) {
  const kwh = unit(key, "kWh");
  const pct = status?.solar_forecast_percent ?? 100;
  const raw = status?.forecast_raw?.[key];
  if (pct === 100) return kwh;
  return raw === null || raw === undefined ? `${kwh} · ${pct}% of forecast` : `${kwh} · forecast ${fmt(raw)} × ${pct}%`;
}

function pvTiles(latest) {
  if (latest.pv_power === null || latest.pv_power === undefined) return [];
  const tiles = [tile("PV now", fmt(latest.pv_power, 0), "W")];
  if (latest.load_power !== null && latest.load_power !== undefined) {
    const surplus = latest.pv_power - latest.load_power;
    // No negative surplus: when PV doesn't cover the load the rest comes from the battery or grid.
    const covered = latest.load_power > 0 ? Math.min(100, (latest.pv_power / latest.load_power) * 100) : 100;
    tiles.push(
      surplus > 50
        ? tile("PV surplus", `+${fmt(surplus, 0)}`, "W · battery charging")
        : tile("PV surplus", "0", latest.pv_power < 20 ? "W · no PV now" : `W · PV covers ${fmt(covered, 0)} % of the load`),
    );
  }
  return tiles;
}

function weatherText(w) {
  if (!w || !w.tomorrow) return null;
  const t = w.tomorrow;
  return `${fmt(t.templow)}…${fmt(t.temperature)}${w.unit || "°"}`;
}

function renderStatus() {
  const latest = status.latest || {};
  $("version").textContent = status.version ? `v${status.version}` : "";
  renderBankName();
  const next = status.next_analysis ? new Date(status.next_analysis) : null;
  $("schedule").textContent =
    `Predictions daily at ${status.analysis_times.join(", ")} (${status.time_zone}) · model ${status.model}` +
    (next ? ` · next ${next.toLocaleString([], { weekday: "short", hour: "2-digit", minute: "2-digit" })}` : "");

  const warnings = [...status.warnings];
  const imp = status.history_import;
  if (imp?.running) warnings.unshift(`Importing history from Home Assistant… (${imp.done ?? 0}/${imp.total ?? "?"} entities)`);
  $("warnings").replaceChildren(...warnings.map((w) => el("div", { class: "banner" }, w)));

  const weekday = latest.weekday ? latest.weekday[0].toUpperCase() + latest.weekday.slice(1) : "—";
  const tiles = [
    tile("Battery SOC", fmt(latest.battery_soc, 0), "%"),
    tile("Load", fmt(latest.load_power, 0), "W"),
    ...pvTiles(latest),
    tile("Consumption today", fmt(latest.today_consumption), unit("today_consumption", "kWh")),
    tile("Solar today", fmt(latest.today_forecast), solarSuffix("today_forecast")),
    tile("Solar tomorrow", fmt(latest.tomorrow_forecast), solarSuffix("tomorrow_forecast")),
  ];
  if (latest.pv_today !== null && latest.pv_today !== undefined) tiles.push(tile("PV today", fmt(latest.pv_today), "kWh"));
  for (const a of appliancesList()) tiles.push(tile(applianceLabel(a), fmt(latest.appliances?.[a.id], 0), "W"));
  if (latest.outdoor_temp !== null && latest.outdoor_temp !== undefined) tiles.push(tile("Outside", fmt(latest.outdoor_temp), status.weather?.unit || "°"));
  const tomorrowWeather = weatherText(status.weather);
  if (tomorrowWeather) tiles.push(tile("Tomorrow", tomorrowWeather, status.weather.tomorrow.condition || ""));
  if (status.tariff) {
    const t = status.tariff;
    tiles.push(tile("Tariff now", t.now || "—", `${t.now_price} ${t.currency}/kWh`));
  }
  tiles.push(
    ...outageTiles(latest, status.outage_minutes || {}),
    ...(status.grid?.entity ? [tile("Grid", status.grid.up === false ? "⚠ Off" : status.grid.up ? "On" : "—", status.grid.up === false ? "outage now" : "")] : []),
    tile("Day", weekday, latest.is_weekend ? "weekend" : latest.weekday ? "weekday" : ""),
    tile("Last reading", latest.ts ? fmtTime(latest.ts) : "—"),
  );
  $("tiles").replaceChildren(...tiles);

  renderPrograms(latest.deye_programs || []);

  $("analyze").disabled = status.analysis_running;
  $("analyze").textContent = status.analysis_running ? "Predicting…" : "Predict now";
  renderControl();
}

// "Probable outages" when that sensor is set; "Emergency outages" (on/off) when only the
// emergency sensor is; the next scheduled outage under either.
function outageTiles(latest, o) {
  const tiles = [];
  // Probable outages: on while Minutes to outage shows a scheduled outage (below 9999).
  if (o.entity) tiles.push(tile("Probable outages", o.minutes !== null && o.minutes !== undefined ? "On" : "Off", outageInText(o)));
  if (o.emergency_entity) tiles.push(tile("Emergency outages", o.emergency ? "🚨 On" : "Off"));
  if (!tiles.length) tiles.push(tile("Probable outages", "—", "set the outage sensors in Settings"));
  return tiles;
}

function fmtDuration(minutes) {
  const m = Math.round(minutes);
  return m >= 60 ? `${Math.floor(m / 60)} h ${pad2(m % 60)} min` : `${m} min`;
}

// "next in 1 h 25 min (14:30)" from the minutes-to-outage sensor.
function outageInText(o) {
  if (!o?.entity) return "";
  if (o.minutes === null || o.minutes === undefined) return "none scheduled";
  if (o.minutes <= 0) return "outage now";
  const at = new Date((o.ts + o.minutes * 60) * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  return `next in ${fmtDuration(o.minutes)} (${at})`;
}

// Battery bank name in the header: click, type, Enter (Esc cancels).
function renderBankName() {
  if (!$("bankNameInput").hidden) return; // being edited
  const name = status?.battery_name || "";
  $("bankNameText").textContent = name || "Name your battery";
  $("bankNameText").classList.toggle("placeholder", !name);
  document.title = name ? `BatteryAI · ${name}` : "BatteryAI";
}
function editBankName() {
  if (!$("bankNameInput").hidden) return;
  $("bankNameInput").value = status?.battery_name || "";
  $("bankNameText").hidden = true;
  $("bankNameInput").hidden = false;
  $("bankNameInput").focus();
  $("bankNameInput").select();
}
async function saveBankName(save) {
  const input = $("bankNameInput");
  if (input.hidden) return;
  input.hidden = true;
  $("bankNameText").hidden = false;
  if (save && status && input.value.trim() !== (status.battery_name || "")) {
    const res = await api("api/battery_name", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name: input.value }) })
      .catch((err) => ({ error: err.message }));
    if (res.error) alert(res.error);
    else {
      status.battery_name = res.name;
      // Keep an open Settings form in step, so saving it does not bring the old name back.
      const field = document.querySelector('#settingsForm [name="battery_name"]');
      if (field) field.value = res.name;
    }
  }
  renderBankName();
}
$("bankName").addEventListener("click", editBankName);
$("bankNameInput").addEventListener("keydown", (e) => {
  if (e.key === "Enter") saveBankName(true);
  if (e.key === "Escape") saveBankName(false);
});
$("bankNameInput").addEventListener("blur", () => saveBankName(true));

const MODE_TEXT = {
  off: "Advice only",
  auto: "AI auto-control",
  charge_all: "Charging all",
};

function renderControl() {
  const c = status.control;
  // A pre-outage / emergency charge uses the charge-all mode for a while and then hands back
  // to the previous mode: show it as that, not as a manual "Charge all".
  const pre = c.mode === "charge_all" && c.precharge ? c.precharge : null;
  $("modeBadge").textContent = pre ? (pre.emergency ? "Emergency charge" : "Pre-outage charge") : MODE_TEXT[c.mode];
  $("modeBadge").className = `badge ${c.mode}`;
  $("autoToggle").checked = pre ? pre.previous_mode === "auto" : c.mode === "auto";
  $("autoToggle").disabled = !c.can_write;
  $("chargeAll").textContent = c.mode === "charge_all" && !pre ? `Charging all to ${c.charge_all_soc}% — set again` : `Charge all to ${c.charge_all_soc}%`;
  $("chargeAll").disabled = !c.can_write;
  const o = status.outage_minutes || {};
  $("prechargeToggle").checked = c.precharge_enabled;
  $("prechargeToggle").disabled = !c.can_write || !o.entity;
  $("prechargeLabel").replaceChildren(
    "Charge before scheduled outages ",
    el("span", { class: "hint" }, c.precharge_smart && c.precharge_smart_applies
      ? `— ${fmtDuration(c.precharge_minutes)} before an outage, raise the programs until it starts to what it needs (up to ${c.precharge_soc}%) with grid charge on`
      : `— set every program to ${c.precharge_soc}% with grid charge on ${fmtDuration(c.precharge_minutes)} before an outage`),
  );
  $("keepGridCharge").checked = c.keep_grid_charge;
  $("keepGridCharge").disabled = !c.can_write;
  $("emergencyToggle").checked = c.emergency_enabled;
  $("emergencyToggle").disabled = !c.can_write || !o.emergency_entity;
  $("emergencyLabel").replaceChildren(
    "Charge on emergency outages ",
    el("span", { class: "hint" }, o.emergency_entity
      ? `— while ${o.emergency_entity} is on, every program is held at ${c.precharge_soc}% with grid charge on; the outage schedule and AI predictions are ignored until it turns off`
      : "— set the “Emergency outages” sensor in Settings"),
  );
  $("prechargeSmart").checked = c.precharge_smart;
  $("prechargeSmart").disabled = !c.precharge_enabled || !c.can_write || !o.entity;
  $("prechargeSmart").closest("label").hidden = !c.precharge_smart_applies;
  const at = (ts) => new Date(ts * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  $("prechargeInfo").textContent = c.precharge?.emergency
    ? `🚨 Emergency outages: charging to ${c.precharge.soc}%; the outage schedule and AI predictions are ignored until they end, then back to ${MODE_TEXT[c.precharge.previous_mode] || c.precharge.previous_mode}.`
    : o.emergency && c.emergency_enabled && c.mode === "charge_all"
      ? "🚨 Emergency outages are on (Charge all is already active)."
      : o.emergency && c.emergency_enabled
        ? "🚨 Emergency outages are on: the emergency charge starts within a minute."
      : !o.entity
    ? "Set the “Minutes to outage” sensor in Settings to charge before outages."
    : c.precharge
      ? `⚡ Charging to ${c.precharge.soc}% for the outage at ${at(c.precharge.outage_at)}; afterwards back to ${MODE_TEXT[c.precharge.previous_mode] || c.precharge.previous_mode}.`
      : o.minutes === null || o.minutes === undefined
        ? "No outage scheduled."
        : o.minutes <= 0 ? "Outage now." : `Next outage ${outageInText(o).replace(/^next /, "")}${o.duration ? ` for ${fmtDuration(o.duration)}` : ""}.`
          + (o.emergency && c.emergency_enabled && c.precharge_smart
            ? ` 🚨 Emergency outages: tariffs ignored, charging to ${c.precharge_soc}% before the outage.`
            : c.precharge_smart && c.outage_plan ? ` ${c.outage_plan.charge ? "⚡ Will charge: " : "✓ "}${c.outage_plan.reason}` : "");
  const b = c.balance || {};
  $("balanceRow").hidden = b.feature === false;
  $("balanceInfo").hidden = b.feature === false;
  $("balanceToggle").checked = !!b.enabled;
  $("balanceToggle").disabled = !c.can_write || !b.available;
  $("balanceLabel").replaceChildren(
    "Cell Balance to 100% in morning ",
    el("span", { class: "hint" }, `— no AI: at ${b.time || "06:30"}, if program 1 is running and the battery is above ${b.soc_above ?? 95}%, program 1 is set to 100% (grid charge on) so the cells can balance; when program 1 ends its previous SOC and grid charge come back (time and % in Settings → Cell balance)`),
  );
  $("balanceInfo").textContent = !b.available
    ? "Needs program 1's SOC entity and the battery SOC sensor in Settings."
    : b.active
      ? `🔋 Balancing: program 1 held at ${b.active.set}% until it ends, then back to ${b.active.soc}%.`
      : b.last
        ? `Last check ${b.last.date}: ${b.last.done ? "✓ " : "skipped – "}${b.last.reason}.`
        : b.enabled ? `Waiting for ${b.time || "06:30"}.` : "";
  renderExtCharger(c.ext_charger || {});
  renderHvBalance(c.hv_balance || {});
  const since = c.since ? ` since ${fmtTime(c.since)}` : "";
  $("controlInfo").textContent = !c.can_write
    ? "Configure the Deye program SOC entities in Settings to control the inverter."
    : c.mode === "auto"
      ? `Every prediction's SOC and grid charge are written to the inverter${since}.`
      : pre
        ? `${pre.emergency ? "Emergency charge" : `Pre-outage charge for the outage at ${new Date(pre.outage_at * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}`}${since}: all programs at ${pre.soc}% with grid charge on. ${pre.previous_mode === "auto" ? "AI auto-control resumes by itself afterwards" : `Back to ${MODE_TEXT[pre.previous_mode] || pre.previous_mode} afterwards`}; untick “Charge before scheduled outages” to stop it now.`
      : c.mode === "charge_all"
        ? `All programs are held at ${c.charge_all_soc}%${since}. Turn on AI auto-control to hand control back to the predictions.`
        : "Predictions only advise; nothing is written to the inverter. Use Apply on a prediction to write it once.";
}

// External charger: on in the night tariff below start_below %, off at stop_at %, paused above
// the grid limit (ext_charger.py).
// HV cell balance: low charge current from start_soc % so the BMS balances the cells.
function renderHvBalance(x) {
  const off = x.feature === false;
  $("hvBalanceRow").hidden = off;
  $("hvBalanceInfo").hidden = off;
  if (off) return;
  $("hvBalanceToggle").checked = !!x.enabled;
  $("hvBalanceToggle").disabled = !x.available;
  $("hvBalanceLabel").replaceChildren("HV cell balance ", el("span", { class: "hint" },
    `— no AI: from ${x.start_soc ?? 96}% the charge current goes down to ${x.amps ?? 1} A so the cells balance at the top; the previous current comes back below ${x.restore_soc ?? 94}% (Settings → HV cell balance)`));
  const live = x.live || {};
  const parts = [];
  if (x.available) {
    parts.push(x.active ? `⚖️ Balancing: ${fmt(live.current, 1)} A${x.previous ? ` (was ${x.previous} A)` : ""}${x.since ? ` since ${fmtTime(x.since)}` : ""}`
      : `charge current ${live.current === null || live.current === undefined ? "—" : `${fmt(live.current, 1)} A`}`);
    if (live.soc !== null && live.soc !== undefined) parts.push(`battery ${fmt(live.soc, 0)}%`);
    if (live.delta_mv !== null && live.delta_mv !== undefined) parts.push(`cell delta ${fmt(live.delta_mv, 0)} mV`);
  }
  const status = !x.available ? "Set the charge current entity (and the battery SOC) in Settings → HV cell balance." : "";
  const last = x.last ? `Last: ${x.last.text} (${fmtTime(x.last.ts)}).` : "";
  $("hvBalanceInfo").textContent = [parts.join(" · "), status, last].filter(Boolean).join("  ");
}

function renderExtCharger(x) {
  const off = x.feature === false;
  $("extChargerRow").hidden = off;
  $("extChargerInfo").hidden = off;
  if (off) return;
  $("extChargerToggle").checked = !!x.enabled;
  $("extChargerToggle").disabled = !x.available;
  $("extChargerLabel").replaceChildren("External charger ", el("span", { class: "hint" },
    `— no AI: on below ${x.start_below ?? 60}% when the night tariff starts${x.night ? ` (${x.night})` : ""}${x.has_battery ? " or when the inverters start charging the battery" : ""}; off at ${x.stop_at ?? 90}% (also if switched on by hand), when the night ends, `
    + `paused above ${x.grid_limit_kw ?? 35} kW grid${x.grid_low_kw ? `, off below ${x.grid_low_kw} kW grid while the inverters are not charging` : ""} (Settings → External charger)`));
  const live = x.live || {};
  const kw = (v) => (v === null || v === undefined ? "—" : `${fmt(v, 1)} kW`);
  const parts = [];
  if (x.available) {
    parts.push(live.on ? "🔌 Charger ON" : "Charger off");
    if (x.has_power) parts.push(`charger ${kw(live.charger_kw)}`);
    if (x.has_grid) parts.push(`grid ${kw(live.grid_kw)}${live.grid_kw > x.grid_limit_kw ? " ⚠ above the limit" : ""}`);
    if (live.soc !== null && live.soc !== undefined) parts.push(`battery ${fmt(live.soc, 0)}%`);
    if (x.has_battery && live.inverters_charging !== null && live.inverters_charging !== undefined) parts.push(live.inverters_charging ? "inverters charging" : "inverters not charging");
  }
  const status = !x.available ? "Set the charger switch (and the battery SOC) in Settings → External charger."
    : !x.enabled ? ""
    : x.paused ? `⏸ Paused: grid above ${x.grid_limit_kw} kW – back on below ${x.grid_resume_kw} kW.`
    : x.session === "night" ? `⚡ Night charging until ${x.stop_at}%.`
    : x.session === "follow" ? `⚡ Charging with the inverters until ${x.stop_at}%.`
    : live.in_window ? "" : live.next_window ? `Waiting for the night tariff at ${new Date(live.next_window * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}.` : "";
  const last = x.last ? `Last: ${x.last.text} (${fmtTime(x.last.ts)}).` : "";
  $("extChargerInfo").textContent = [parts.join(" · "), status, last].filter(Boolean).join("  ");
}

// Deye programs in the Battery control card: SOC and grid charge can be changed here.
function renderPrograms(programs) {
  const table = $("programs");
  // Don't throw away a value the user is typing.
  if (table.querySelector("input.dirty, input:focus")) return;
  const spans = programSpans(programs);
  const configured = status.programs_configured || {};
  const hasCharge = Object.values(configured).some((p) => p.charge) || programs.some((p) => p.grid_charge !== undefined);
  // A charge-source select (Disabled / Grid / Generator / Both) gets a Gen toggle too; a plain
  // switch is grid charge only.
  const hasGen = Object.values(configured).some((p) => p.gen);
  if (!programs.length) {
    table.replaceChildren(el("tr", {}, el("td", { class: "empty" }, "No Deye program data yet. Configure the programs in Settings.")));
    return;
  }
  table.replaceChildren(
    el("tr", {}, el("th", {}, "Program"), el("th", {}, "Time range"), el("th", {}, "SOC"), hasCharge ? el("th", {}, "Grid charge") : null,
      hasGen ? el("th", {}, "Gen charge") : null),
    ...programs.map((p) => {
      const conf = configured[p.slot] || {};
      const input = el("input", { type: "number", min: "0", max: "100", step: "1", "aria-label": `Program ${p.slot} SOC` });
      input.value = p.soc === null || p.soc === undefined ? "" : String(Math.round(p.soc));
      const setButton = el("button", { type: "button", class: "secondary" }, "Set");
      setButton.disabled = true;
      input.disabled = !conf.soc;
      input.addEventListener("input", () => {
        const changed = input.value !== "" && Number(input.value) !== Math.round(p.soc ?? -1);
        input.classList.toggle("dirty", changed);
        setButton.disabled = !changed;
      });
      const save = () => {
        if (setButton.disabled) return;
        input.classList.remove("dirty");
        setProgram(p.slot, { soc: Number(input.value) }, [input, setButton]);
      };
      setButton.addEventListener("click", save);
      input.addEventListener("keydown", (e) => { if (e.key === "Enter") save(); });

      let chargeCell = null;
      if (hasCharge) {
        if (conf.charge) {
          const box = el("input", { type: "checkbox", "aria-label": `Program ${p.slot} grid charge` });
          box.checked = p.grid_charge === "on";
          box.addEventListener("change", () => setProgram(p.slot, { grid_charge: box.checked }, [box]));
          chargeCell = el("td", {}, el("label", { class: "toggle", title: "Grid charge" }, box, el("span")));
        } else {
          chargeCell = el("td", { class: "muted" }, "—");
        }
      }
      let genCell = null;
      if (hasGen) {
        if (conf.gen && p.gen_charge !== undefined && p.gen_charge !== null) {
          const box = el("input", { type: "checkbox", "aria-label": `Program ${p.slot} generator charge` });
          box.checked = p.gen_charge === "on";
          box.addEventListener("change", () => setProgram(p.slot, { gen_charge: box.checked }, [box]));
          genCell = el("td", {}, el("label", { class: "toggle", title: `Charge from the generator (now: ${p.grid_charge_state})` }, box, el("span")));
        } else {
          genCell = el("td", { class: "muted" }, "—");
        }
      }
      return el("tr", { class: p.slot === status.active_program_slot ? "active" : "" },
        el("td", {}, `#${p.slot}`),
        el("td", { class: "nowrap" }, rangeText(spans[p.slot])),
        el("td", {}, el("span", { class: "soc-cell" }, input, "%", setButton)),
        chargeCell, genCell);
    }),
  );
}

async function setProgram(slot, body, controls) {
  controls.forEach((c) => (c.disabled = true));
  await controlAction(`api/programs/${slot}`, body);
}

function actionsList(actions) {
  if (!actions?.length) return null;
  return el("ul", { class: "actions-list" }, ...actions.map((a) =>
    el("li", { class: a.status === "error" || a.warning ? "error" : "" },
      a.slot ? `Program ${a.slot}: ` : "",
      a.kind === "grid_charge" ? "grid charge " : a.kind === "gen_charge" ? "generator charge " : "",
      a.status === "set" ? `${a.entity_id} ${a.from ?? ""} → ${a.to}` :
        a.status === "unchanged" ? (a.kind === "grid_charge" ? `${a.entity_id} already ${a.value}` : `${a.entity_id} kept at ${fmt(a.value, 0)} (suggested ${fmt(a.suggested, 0)}, below threshold)`) :
          `${a.entity_id}: ${a.error}`,
      a.warning ? ` ⚠ ${a.warning}` : "")));
}

async function controlAction(path, body) {
  const result = $("controlResult");
  result.className = "result";
  result.textContent = path.startsWith("api/programs/") ? "Writing to the inverter, waiting for it to confirm (up to 20 s)…" : "Working…";
  const res = await api(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body || {}) })
    .catch((err) => ({ error: err.message }));
  if (res.error) {
    result.className = "result error";
    result.textContent = `✕ ${res.error}`;
  } else {
    const failed = (res.actions || []).filter((a) => a.status === "error").length;
    result.className = `result ${failed ? "warn" : "ok"}`;
    result.replaceChildren(failed ? `⚠ ${failed} change(s) failed` : "✓ Done", actionsList(res.actions) || "");
  }
  refresh();
}

$("autoToggle").addEventListener("change", (e) => controlAction("api/control", { mode: e.target.checked ? "auto" : "off" }));
$("keepGridCharge").addEventListener("change", (e) => controlAction("api/control/keep_grid_charge", { keep: e.target.checked }));
$("emergencyToggle").addEventListener("change", (e) => controlAction("api/control/precharge", { emergency: e.target.checked }));
$("prechargeSmart").addEventListener("change", (e) => controlAction("api/control/precharge", { smart: e.target.checked }));
$("balanceToggle").addEventListener("change", (e) => controlAction("api/control/balance", { enabled: e.target.checked }));
$("hvBalanceToggle").addEventListener("change", (e) => controlAction("api/control/hv_balance", { enabled: e.target.checked }));
$("extChargerToggle").addEventListener("change", (e) => controlAction("api/control/ext_charger", { enabled: e.target.checked }));
$("prechargeToggle").addEventListener("change", (e) => controlAction("api/control/precharge", { enabled: e.target.checked }));
$("chargeAll").addEventListener("click", () => {
  const soc = status?.control?.charge_all_soc ?? 98;
  if (confirm(`Set all Deye programs to ${soc}% and turn off AI auto-control?`)) controlAction("api/control/charge_all");
});

// Latest prediction -------------------------------------------------------------

// Appliances come from Settings (custom names); predictions refer to them by id.
const LEGACY_APPLIANCE_NAMES = { heat_pump: "Heat pump", boiler: "Boiler", ev: "EV charger" };
const APPLIANCE_COLORS = ["--series-heatpump", "--series-boiler", "--series-ev", "--series-app4", "--series-app5", "--series-app6"];
const appliancesList = () => (Array.isArray(status?.appliances) ? status.appliances : []);
const applianceColor = (i) => css(APPLIANCE_COLORS[i % APPLIANCE_COLORS.length]);
// "🚗 EV charger": the appliance's emoji (Settings → Appliances) before its name.
const applianceLabel = (a) => (a?.icon ? `${a.icon} ${a.name}` : a?.name || "");
const applianceName = (id, fallback) => {
  const a = appliancesList().find((x) => x.id === id);
  return a ? applianceLabel(a) : fallback || LEGACY_APPLIANCE_NAMES[id] || id;
};

function predictionChips(r) {
  return el(
    "div",
    { class: "chips" },
    el("span", { class: "chip" }, "Rest of today ", el("b", {}, `${fmt(r.predicted_consumption_rest_of_today_kwh)} kWh`)),
    el("span", { class: "chip" }, `${planDay(r, true)} `, el("b", {}, `${fmt(r.predicted_consumption_tomorrow_kwh)} kWh`)),
    r.predicted_pv_tomorrow_kwh !== undefined ? el("span", { class: "chip" }, `PV ${planDay(r)} `, el("b", {}, `${fmt(r.predicted_pv_tomorrow_kwh)} kWh`)) : null,
    el("span", { class: "chip" }, "Min SOC ", el("b", {}, `${fmt(r.predicted_min_soc_percent, 0)} %`)),
    r.estimated_grid_cost_tomorrow !== undefined
      ? el("span", { class: "chip" }, `Grid cost ${planDay(r)} `, el("b", {}, `${fmt(r.estimated_grid_cost_tomorrow, 2)} ${status?.tariff?.currency || ""}`))
      : null,
    el("span", { class: "chip" }, "Outage risk ", el("b", {}, r.outage_risk)),
    el("span", { class: "chip" }, "Confidence ", el("b", {}, r.confidence)),
  );
}

function renderPrediction(analysis) {
  latestPrediction = analysis;
  const box = $("prediction");
  if (!analysis) {
    $("predictionTime").textContent = "";
    box.replaceChildren(el("div", { class: "empty" }, "No prediction yet. Press “Predict now”."));
    return;
  }
  const r = analysis.result;
  $("predictionTime").textContent = fmtDateTime(analysis.ts);
  const applyButton = el("button", { type: "button", class: "secondary" }, "Apply to inverter");
  applyButton.disabled = !status?.control?.can_write;
  applyButton.addEventListener("click", () => {
    if (confirm("Write this prediction's SOC values to the Deye programs now?")) controlAction(`api/analyses/${analysis.id}/apply`);
  });
  box.replaceChildren(
    el("div", {}, r.summary),
    predictionChips(r),
    r.weather_impact ? el("p", { class: "muted prediction-meta" }, "Weather: ", r.weather_impact) : null,
    r.appliance_forecast?.length
      ? el("ul", { class: "appliances" }, ...r.appliance_forecast.map((a) =>
        el("li", {}, el("b", {}, applianceName(a.appliance)), ` ${fmt(a.expected_kwh_tomorrow)} kWh ${planDay(r)} · ${a.expected_usage_windows}`)))
      : null,
    r.hourly_forecast_tomorrow?.length ? el("div", { class: "chart small" }, el("canvas", { id: "forecastChart" })) : null,
    programTable(r) ? el("details", {}, el("summary", {}, "Suggested Deye programs"), programTable(r)) : null,
    el("div", { class: "control-buttons" }, applyButton),
  );
  if (r.hourly_forecast_tomorrow?.length) {
    delete charts.forecastChart;
    const hours = r.hourly_forecast_tomorrow.slice().sort((a, b) => a.hour - b.hour);
    const series = [["Load", "load_w", "--series-load"]];
    appliancesList().forEach((a, i) => {
      if (hours.some((h) => h[`${a.id}_w`] !== undefined)) series.push([applianceLabel(a), `${a.id}_w`, APPLIANCE_COLORS[i % APPLIANCE_COLORS.length]]);
    });
    const text = css("--muted");
    charts.forecastChart = typeof Chart === "undefined" ? undefined : new Chart($("forecastChart"), {
      type: "line",
      data: {
        labels: hours.map((h) => `${String(h.hour).padStart(2, "0")}:00`),
        datasets: series.map(([label, key, color], i) => ({
          label, data: hours.map((h) => h[key]), borderColor: css(color), backgroundColor: css(color) + "22",
          borderWidth: 2, pointRadius: 0, fill: i === 0 ? "origin" : false,
        })),
      },
      options: {
        responsive: true, maintainAspectRatio: false, animation: false, interaction: { mode: "index", intersect: false },
        plugins: { legend: { labels: { color: text, boxWidth: 10 } }, title: { display: true, text: `Predicted power ${planDay(r)} (W)`, color: text } },
        scales: { x: { ticks: { color: text, maxTicksLimit: 8 }, grid: { display: false } }, y: { beginAtZero: true, ticks: { color: text }, grid: { color: css("--grid") } } },
      },
    });
  }
}

// The day a prediction is for: "today" (morning run) or "tomorrow".
const planDay = (r, capital = false) => {
  const day = r?.plan_day || "tomorrow";
  return capital ? day[0].toUpperCase() + day.slice(1) : day;
};

function programTable(r) {
  if (!(r.deye_programs || []).length) return null;
  const charge = (v) => (v === true ? "⚡ on" : v === false ? "off" : "—");
  const spans = programSpans(r.deye_programs);
  return el(
    "div",
    { class: "table-scroll" },
    el(
      "table",
      { class: "programs" },
      el("tr", {}, el("th", {}, "Program"), el("th", {}, "Time range"), el("th", {}, "SOC"), el("th", {}, "Grid charge"), el("th", {}, "Why")),
      ...r.deye_programs.map((p) => el("tr", {}, el("td", { class: "nowrap" }, `#${p.slot}`), el("td", { class: "nowrap" }, rangeText(spans[p.slot])), el("td", { class: "nowrap" }, `${fmt(p.soc_percent, 0)} %`), el("td", { class: "nowrap" }, charge(p.grid_charge)), el("td", {}, p.reason))),
    ),
  );
}

// Economy tab -------------------------------------------------------------------

async function refreshEconomy() {
  const days = $("economyRange").value;
  let report;
  try {
    [report, status] = await Promise.all([api(`api/economy?days=${days}`), api("api/status")]);
  } catch (err) {
    $("economyNotes").replaceChildren(el("div", { class: "banner" }, `Could not load data: ${err.message}`));
    return;
  }
  const cur = report.currency;
  const money = (v) => (v === null || v === undefined ? "—" : `${fmt(v, 2)} ${cur}`);
  const t = report.totals;
  const notes = [];
  if (!report.has_grid_sensor) notes.push("Set a “Grid import today” sensor in Settings to calculate what was paid and the savings.");
  if (!report.has_pv_energy_sensor) notes.push("Set a “PV production today” sensor in Settings to value the PV.");
  $("economyInfo").textContent = status?.tariff
    ? status.tariff.tariffs.length === 1
      ? `${status.tariff.tariffs[0].name} ${status.tariff.tariffs[0].price_per_kwh} ${cur}/kWh (all day)`
      : status.tariff.tariffs.map((x) => `${x.name} ${x.price_per_kwh} ${cur}/kWh (${Array.isArray(x.windows) ? x.windows.join(", ") : x.windows})`).join(" · ")
    : "";
  // Grid tariffs from the most to the least expensive (Peak, then Off-peak).
  const tariffs = (status?.tariff?.tariffs || []).slice().sort((a, b) => b.price_per_kwh - a.price_per_kwh);
  const kwh = (v) => (v === null || v === undefined ? "—" : `${fmt(v)} kWh`);
  const rate = (v) => (v === null || v === undefined ? "—" : `${fmt(v, 2)} ${cur}`);
  // The price actually paid in a tariff (prices may change during the period), else today's.
  const paidRate = (row, tariff) => {
    const k = row.grid_by_tariff?.[tariff.name];
    const c = row.grid_cost_by_tariff?.[tariff.name];
    return k ? c / k : tariff.price_per_kwh;
  };
  if (!report.has_battery_sensor) notes.push("Set a “Battery discharge today” sensor in Settings to value what the battery gave.");
  $("economyNotes").replaceChildren(...notes.map((n) => el("div", { class: "banner" }, n)));
  $("economyTiles").replaceChildren(
    ...tariffs.map((x) => tile(`Grid ${x.name}`, money(t.grid_cost_by_tariff?.[x.name] ?? (t.grid_kwh === null ? null : 0)),
      `${fmt(t.grid_by_tariff?.[x.name] ?? 0)} kWh`)),
    tile("Grid total", money(t.paid), t.grid_kwh === null ? "" : `${fmt(t.grid_kwh)} kWh`),
    tile("PV", money(t.pv_money), t.pv_kwh === null ? "" : `${fmt(t.pv_kwh)} kWh × ${fmt(t.peak_price, 2)}`),
    tile("Battery discharged", money(t.battery_money), t.battery_kwh === null ? "" : `${fmt(t.battery_kwh)} kWh × ${fmt(t.cheap_price, 2)}`),
    tile("Inverter savings", money(t.inverter_saved)),
  );

  const rows = report.days;
  const col = (key) => rows.map((d) => d[key]);
  const options = categoryOptions(rows, cur, null);
  options.scales.x.stacked = true;
  options.scales.y.stacked = true;
  upsertChart("economyChart", {
    data: {
      labels: rows.map((d) => shortDate(d.date)),
      datasets: [
        bar("Grid paid", css("--eco-grid-fg"), col("paid"), { stack: "cost" }),
        bar("PV", css("--series-pv"), col("pv_money"), { stack: "cost" }),
        bar("Battery discharged", css("--series-soc"), col("battery_money"), { stack: "cost" }),
      ],
    },
    options,
    plugins: [weekendShading],
  }, NO_READINGS);

  // Column blocks: the most expensive tariff red, cheaper ones purple, PV and battery yellow.
  const block = (i) => (i === 0 ? "eco-peak" : "eco-cheap");
  const header = [
    ["Day", ""],
    ...tariffs.flatMap((x, i) => [[`${x.name} kWh`, block(i)], [`${x.name} price`, block(i)], [`${x.name} money`, block(i)]]),
    ["Grid total", "eco-grid"],
    ["PV kWh", "eco-sun"], ["PV price", "eco-sun"], ["PV money", "eco-sun"],
    ["Battery kWh", "eco-sun"], ["Battery price", "eco-sun"], ["Battery money", "eco-sun"],
    ["Inverter savings", ""],
  ];
  const line = (d, label, cls) => el("tr", { class: cls || "" },
    el("td", { class: "nowrap" }, label),
    ...tariffs.flatMap((x, i) => [
      el("td", { class: `num ${block(i)}` }, d.grid_kwh === null ? "—" : kwh(d.grid_by_tariff?.[x.name] ?? 0)),
      el("td", { class: `num muted ${block(i)}` }, rate(paidRate(d, x))),
      el("td", { class: `num ${block(i)}` }, d.grid_kwh === null ? "—" : money(d.grid_cost_by_tariff?.[x.name] ?? 0)),
    ]),
    el("td", { class: "num eco-grid" }, money(d.paid)),
    el("td", { class: "num eco-sun" }, kwh(d.pv_kwh)),
    el("td", { class: "num muted eco-sun" }, rate(t.peak_price)),
    el("td", { class: "num eco-sun" }, money(d.pv_money)),
    el("td", { class: "num eco-sun" }, kwh(d.battery_kwh)),
    el("td", { class: "num muted eco-sun" }, rate(t.cheap_price)),
    el("td", { class: "num eco-sun" }, money(d.battery_money)),
    el("td", { class: "num saved" }, money(d.inverter_saved)),
  );
  $("economyTable").replaceChildren(
    el("tr", {}, ...header.map(([h, cls], i) => el("th", { class: `${i ? "num" : ""} ${cls}` }, h))),
    ...rows.slice().reverse().map((d) => line(d, shortDate(d.date))),
    line({ ...t }, "Total", "total-row"),
  );
}
$("economyRange").addEventListener("change", refreshEconomy);

async function refreshMonths() {
  let data;
  try {
    data = await api("api/monthly");
  } catch (err) {
    return;
  }
  const months = data.months;
  const cur = data.currency;
  const money = (v) => (v === null || v === undefined ? "—" : `${fmt(v, 0)} ${cur}`);
  const label = (m) => new Date(`${m}-15T12:00:00`).toLocaleDateString([], { month: "short", year: "numeric" });
  const text = css("--muted");
  const grid = css("--grid");
  upsertChart("monthChart", {
    data: {
      labels: months.map((m) => label(m.month)),
      datasets: [
        bar("Consumption / day", css("--series-consumption"), months.map((m) => m.avg_daily_kwh)),
        bar("PV / day", css("--series-pv"), months.map((m) => m.avg_daily_pv_kwh)),
        { type: "line", label: "Avg temp", data: months.map((m) => m.temp_avg), yAxisID: "y2", borderColor: css("--series-temp"), backgroundColor: css("--series-temp"), pointRadius: 3, borderWidth: 1.5 },
      ],
    },
    options: {
      responsive: true, maintainAspectRatio: false, animation: false, interaction: { mode: "index", intersect: false },
      plugins: { legend: { labels: { color: text, boxWidth: 12 } } },
      scales: {
        x: { grid: { display: false }, ticks: { color: text } },
        y: { beginAtZero: true, grid: { color: grid }, ticks: { color: text }, title: { display: true, text: "kWh per day", color: text } },
        y2: { position: "right", grid: { display: false }, ticks: { color: text }, title: { display: true, text: "°", color: text } },
      },
    },
  }, "No data yet.");
  const header = ["Month", "Days", "Use / day", "Weekday", "Weekend", "PV / day", "Grid", "Temp", "Paid", "Saved"];
  $("monthTable").replaceChildren(
    el("tr", {}, ...header.map((h, i) => el("th", { class: i ? "num" : "" }, h))),
    ...months.slice().reverse().map((m) =>
      el("tr", {},
        el("td", { class: "nowrap" }, label(m.month)),
        el("td", { class: "num" }, m.days),
        el("td", { class: "num" }, m.avg_daily_kwh === null ? "—" : `${fmt(m.avg_daily_kwh)} kWh`),
        el("td", { class: "num" }, m.avg_weekday_kwh === null ? "—" : `${fmt(m.avg_weekday_kwh)} kWh`),
        el("td", { class: "num" }, m.avg_weekend_kwh === null ? "—" : `${fmt(m.avg_weekend_kwh)} kWh`),
        el("td", { class: "num" }, m.avg_daily_pv_kwh === null ? "—" : `${fmt(m.avg_daily_pv_kwh)} kWh`),
        el("td", { class: "num" }, `${fmt(m.grid_import_kwh, 0)} kWh`),
        el("td", { class: "num" }, m.temp_avg === null ? "—" : `${fmt(m.temp_avg)}°`),
        el("td", { class: "num" }, money(m.paid)),
        el("td", { class: m.total_saved < 0 ? "num saved loss" : "num saved" }, m.total_saved === null ? "—" : `${money(m.total_saved)} (${fmt(m.saved_percent, 0)} %)`),
      )),
  );
}

// Monthly bill (Economy sub-tab) ------------------------------------------------

const openBillMonths = new Set();

async function refreshBill() {
  const year = $("billYear").value;
  let data;
  try {
    // The status holds the tariffs' prices, which decide the Peak/Off-peak colours.
    [data, status] = await Promise.all([api(`api/bill${year ? `?year=${year}` : ""}`), api("api/status")]);
  } catch (err) {
    $("billNotes").replaceChildren(el("div", { class: "banner" }, `Could not load data: ${err.message}`));
    return;
  }
  const cur = data.currency;
  const money = (v) => (v === null || v === undefined ? "—" : `${fmt(v, 2)} ${cur}`);
  const kwh = (v) => (v === null || v === undefined ? "—" : `${fmt(v, 1)} kWh`);
  const monthLabel = (m) => new Date(`${m}-15T12:00:00`).toLocaleDateString([], { month: "long", year: "numeric" });

  $("billYear").replaceChildren(...data.years.map((y) => el("option", y === data.year ? { value: y, selected: "" } : { value: y }, y)));
  const notes = [];
  if (!data.sensor) notes.push("Set a “Grid energy meter” (e.g. the Shelly EM total energy) or “Grid import today” sensor in Settings to record the monthly bill.");
  else if (data.backfilling) notes.push("Reading this month's history of the meter from Home Assistant…");
  else if (!data.meter) notes.push(`Waiting for the first value of ${data.sensor}.`);
  // Months recorded under tariffs that are no longer in Settings (e.g. the defaults before
  // the tariffs were set): point at "Use current prices".
  const currentTariffs = new Set(data.current_tariffs || []);
  const outdated = (m) => Object.keys(m.by_tariff).filter((n) => !currentTariffs.has(n));
  const stale = data.months.filter((m) => outdated(m).length);
  if (stale.length) {
    const names = [...new Set(stale.flatMap(outdated))].join(", ");
    notes.push(`${stale.map((m) => monthLabel(m.key)).join(", ")}: recorded with tariffs that are no longer in Settings (${names}). Press “Use current prices” on a month to switch it to ${[...currentTariffs].join(", ")}.`);
  }
  $("billNotes").replaceChildren(...notes.map((n) => el("div", { class: "banner" }, n)));
  $("billInfo").textContent = data.sensor ? `Meter: ${data.sensor}` : "";

  // Per-tariff tiles when energy was recorded under more than one tariff (peak / off-peak).
  const names = data.tariffs.length > 1 ? data.tariffs : [];
  const now = new Date();
  const current = data.months.find((m) => m.key === `${now.getFullYear()}-${pad2(now.getMonth() + 1)}`);
  // This month: each tariff, the whole power bill, and the PV (valued at the peak price).
  const monthName = now.toLocaleDateString([], { month: "long" });
  const pv = data.pv_month || {};
  $("billTiles").replaceChildren(
    ...names.map((n) => tile(`${n} · ${monthName}`, money(current?.by_tariff?.[n]?.cost ?? 0), `${fmt(current?.by_tariff?.[n]?.kwh ?? 0, 1)} kWh`)),
    tinted(tile(`PV · ${monthName}`, pv.money === null || pv.money === undefined ? "—" : money(pv.money),
      pv.kwh === null || pv.kwh === undefined ? "" : `${fmt(pv.kwh, 1)} kWh`), "eco-sun"),
    tinted(tile(`Power bill · ${monthName}`, money(current?.cost ?? 0), `${fmt(current?.kwh ?? 0, 1)} kWh`), "eco-peak"),
  );

  // The bill and the appliances share one column layout:
  // Month · Source · per tariff kWh + cost · kWh · Cost · Share of bill.
  // The month's prices (editable) and "Use current prices" sit under the month name.
  const priceInput = (m, n) => {
    const input = el("input", { type: "number", min: "0", step: "0.0001", class: "price-input", "aria-label": `${n} price ${m.key}`, title: `${n} price per kWh in ${monthLabel(m.key)}` });
    input.value = m.prices?.[n] ?? "";
    input.addEventListener("change", async () => {
      const res = await api("api/bill/price", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ month: m.key, tariff: n, price: input.value }) })
        .catch((err) => ({ error: err.message }));
      if (res.error) alert(res.error);
      refreshBill();
    });
    return input;
  };
  const monthCell = (m, open) => {
    const reprice = el("button", { type: "button", class: outdated(m).length ? "small" : "secondary small", title: "Set this month's prices to the current tariffs in Settings" }, "Use current prices");
    reprice.addEventListener("click", async () => {
      if (!confirm(`Set the prices of ${monthLabel(m.key)} to the current tariffs in Settings and recalculate its costs?`)) return;
      const res = await api("api/bill/reprice", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ month: m.key }) })
        .catch((err) => ({ error: err.message }));
      if (res.error) alert(res.error);
      refreshBill();
    });
    const prices = el("div", { class: "month-prices" },
      ...data.tariffs.map((n) => el("label", { class: tariffBlock(n), title: `${n} price, ${cur}/kWh` }, el("span", {}, n), priceInput(m, n))),
      reprice);
    prices.addEventListener("click", (e) => e.stopPropagation());  // editing a price doesn't fold the month
    return el("td", {}, el("div", { class: `month-name${open ? " open" : ""}` }, monthLabel(m.key)), prices);
  };
  const billTariffs = data.tariffs.length > 1 ? data.tariffs : [];
  const grid = "⚡ Grid";
  $("billTable").replaceChildren(
    billHeader(billTariffs),
    ...data.months.flatMap((m) => {
      const open = openBillMonths.has(m.key);
      const row = el("tr", { class: open ? "month open group-start" : "month group-start", title: "Show the days" },
        monthCell(m, open), el("td", {}, grid), ...billCells(billTariffs, m, null, kwh, money));
      row.addEventListener("click", () => {
        if (openBillMonths.has(m.key)) openBillMonths.delete(m.key);
        else openBillMonths.add(m.key);
        refreshBill();
      });
      const days = open ? m.days.map((d) => el("tr", { class: "day" }, el("td", { class: "nowrap" }, shortDate(d.key)), el("td"), ...billCells(billTariffs, d, null, kwh, money))) : [];
      return [row, ...days];
    }),
    ...(data.months.length ? [] : [el("tr", {}, el("td", { class: "empty", colspan: 5 + 2 * billTariffs.length }, "Nothing recorded for this year yet."))]),
    el("tr", { class: "total" }, el("td", {}, `Year ${data.year} total`), el("td", {}, grid), ...billCells(billTariffs, data.total, null, kwh, money)),
  );
  renderBillAppliances(data, money, kwh, monthLabel, billTariffs);
}

// Shared by the bill and the appliances: header and cells in the same order.
function billHeader(tariffs, source = "Source") {
  const cols = [["Month", ""], [source, ""], ...tariffs.flatMap((t) => [[`${t} kWh`, tariffBlock(t)], [`${t} cost`, tariffBlock(t)]]),
    ["kWh", ""], ["Cost", ""], ["Share of bill", ""]];
  return el("tr", {}, ...cols.map(([h, cls], i) => el("th", { class: `${i > 1 ? "num" : ""} ${cls}` }, h)));
}

function billCells(tariffs, item, total, kwh, money) {
  return [
    ...tariffs.flatMap((t) => {
      const part = item.by_tariff?.[t];
      const b = tariffBlock(t);
      return [el("td", { class: `num ${b}` }, part ? kwh(part.kwh) : "—"), el("td", { class: `num ${b}` }, part ? money(part.cost) : "—")];
    }),
    el("td", { class: "num" }, kwh(item.kwh)),
    el("td", { class: "num eco-grid" }, money(item.cost)),
    el("td", { class: "num" }, total ? `${fmt((item.cost / total) * 100, 0)} %` : ""),
  ];
}

// Appliances in the Monthly bill: one row per appliance and month, with the year's total.
function renderBillAppliances(data, money, kwh, monthLabel, tariffs) {
  const months = data.appliance_months || [];
  $("billAppliancesBox").hidden = !months.length;
  if (!months.length) return;
  const monthCost = Object.fromEntries(data.months.map((m) => [m.key, m.cost]));
  const row = (label, a, total, cls = "") =>
    el("tr", cls ? { class: cls } : {},
      el("td", { class: "nowrap" }, label),
      el("td", {}, applianceName(a.id, a.name), a.removed ? el("span", { class: "hint" }, " (removed)") : ""),
      ...billCells(tariffs, a, total, kwh, money));
  const rows = months.flatMap((m) => m.appliances.map((a, i) => row(i ? "" : monthLabel(m.key), a, monthCost[m.key], i ? "" : "group-start")));
  const totals = (data.appliance_total || []).map((a, i) => row(i ? "" : `Year ${data.year}`, a, data.total.cost, i ? "total-more" : "total"));
  $("billAppliances").replaceChildren(billHeader(tariffs, "Appliance"), ...rows, ...totals);
}
$("billYear").addEventListener("change", refreshBill);

// Battery health tab ------------------------------------------------------------

// Yellow (warning, logged) / red (alarm, logged and sent to the phone) limits.
let bmsLimits = { bms_delta_warn_mv: 50, bms_delta_alarm_mv: 100, bms_soc_drift_warn: 15, bms_soc_drift_alarm: 30,
  bms_volt_drift_warn: 0.5, bms_volt_drift_alarm: 1 };
const BMS_LIMIT_ROWS = [
  ["Cell delta", "mV", "bms_delta_warn_mv", "bms_delta_alarm_mv", "1", "highest − lowest cell of a battery"],
  ["SOC drift", "%", "bms_soc_drift_warn", "bms_soc_drift_alarm", "1", "a battery's SOC away from the other batteries of its kind"],
  ["Voltage drift", "V", "bms_volt_drift_warn", "bms_volt_drift_alarm", "0.05", "a battery's voltage away from the other batteries of its kind"],
];

// Rendered once (the 10-second refresh must not wipe what is being typed).
function renderBmsThresholds(show) {
  const box = $("bmsThresholds");
  box.hidden = !show;
  if (box.dataset.ready) return;
  box.dataset.ready = "1";
  const inputs = {};
  const input = (key, step) => {
    const i = el("input", { type: "number", min: "0", step, value: String(bmsLimits[key]) });
    inputs[key] = i;
    return i;
  };
  const result = el("div", { class: "result" });
  const save = el("button", { type: "button", class: "small" }, "Save");
  save.addEventListener("click", async () => {
    const body = Object.fromEntries(Object.entries(inputs).map(([k, i]) => [k, Number(i.value)]));
    result.className = "result";
    result.textContent = "Saving…";
    const r = await fetch("api/batteries/thresholds", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) })
      .then((x) => x.json()).catch((err) => ({ errors: { _: err.message } }));
    if (r.errors) {
      result.className = "result error";
      result.textContent = `✕ ${Object.entries(r.errors).map(([k, v]) => `${BMS_LIMIT_ROWS.find((x) => x.includes(k))?.[0] || k}: ${v}`).join("; ")}`;
    } else {
      Object.assign(bmsLimits, body);
      result.className = "result ok";
      result.textContent = "✓ Saved – used from the next check (every minute).";
    }
  });
  box.replaceChildren(bmsDetails("thresholds", ["Thresholds", el("span", { class: "muted" },
    ` · cell delta ${bmsLimits.bms_delta_warn_mv}/${bmsLimits.bms_delta_alarm_mv} mV · SOC drift ${bmsLimits.bms_soc_drift_warn}/${bmsLimits.bms_soc_drift_alarm} % · voltage drift ${bmsLimits.bms_volt_drift_warn}/${bmsLimits.bms_volt_drift_alarm} V`)],
    el("p", { class: "hint" }, "Above yellow: a warning in the Battery log. Above red: an alarm – logged and sent to the phone (as a critical alert when that is on). Drift compares batteries of the same kind (DIY with DIY, HV stacks with each other)."),
    el("table", { class: "bms-limits" },
      el("tr", {}, el("th", {}, ""), el("th", {}, el("span", { class: "dot-y" }), "Yellow above"), el("th", {}, el("span", { class: "dot-r" }), "Red above"), el("th", {}, "")),
      ...BMS_LIMIT_ROWS.map(([label, unit, warn, alarm, step, hint]) => el("tr", {},
        el("td", {}, el("b", {}, label), el("div", { class: "muted small" }, hint)),
        el("td", {}, input(warn, step), ` ${unit}`),
        el("td", {}, input(alarm, step), ` ${unit}`),
        el("td", {})))),
    el("div", { class: "test-row" }, save, result)));
}

let bmsTimer = null;

async function refreshBatteries() {
  clearTimeout(bmsTimer);
  if (location.hash !== "#batteries") return;
  let data;
  try {
    data = await api("api/batteries");
  } catch (err) {
    $("bmsNotes").replaceChildren(el("div", { class: "banner" }, `Could not load data: ${err.message}`));
    bmsTimer = setTimeout(refreshBatteries, 10000);
    return;
  }
  const packs = data.batteries || [];
  if (data.thresholds) {
    bmsLimits = data.thresholds;
    renderBmsThresholds(packs.length > 0);
  }
  $("bmsNotes").replaceChildren(...(packs.length || status?.batteries_count ? [] : [el("div", { class: "banner" }, "Add your batteries in Settings → Batteries (DIY battery, HV battery or Low voltage battery).")]));
  $("bmsPacks").replaceChildren(...packs.map(bmsCard), ...(packs.length ? [bmsLog(data.events || [])] : []));
  // Control (BMS switches and settings) exists only for DIY batteries.
  const controlTab = document.querySelector('[data-bsub="control"]');
  if (controlTab) controlTab.hidden = !packs.some((b) => b.kind === "diy");
  refreshCellHistory(packs);
  if (status?.deye_hv) refreshDeyeHv();
  else $("deyeHvBox").replaceChildren();
  bmsTimer = setTimeout(refreshBatteries, 10000);
}

// Cell history: highest / lowest cell over time and which cells run ahead or lag behind.
let cellHistLoaded = { key: "", at: 0 };
try { const r = localStorage.getItem("batteryai-cellhist-range"); if (r) $("cellHistRange").value = r; } catch (e) {}
function refreshCellHistory(packs, force = false) {
  const box = $("cellHistory");
  const list = (packs || []).filter((b) => b.found);
  box.hidden = !list.length;
  if (!list.length) return;
  const sel = $("cellHistBattery");
  const current = sel.value || (() => { try { return localStorage.getItem("batteryai-cellhist-battery"); } catch (e) { return null; } })();
  const names = list.map((b) => `${b.prefix}:${b.name}`).join("|");
  if (sel.dataset.names !== names) {
    sel.dataset.names = names;
    sel.replaceChildren(...list.map((b) => el("option", { value: b.prefix }, b.name)));
    // An HV stack first: that is where the BMS only tells the highest and lowest cell.
    sel.value = list.some((b) => b.prefix === current) ? current : (list.find((b) => b.kind === "hv") || list[0]).prefix;
  }
  const key = `${sel.value}:${$("cellHistRange").value}`;
  if (!force && cellHistLoaded.key === key && Date.now() - cellHistLoaded.at < 120000) return;
  cellHistLoaded = { key, at: Date.now() };
  loadCellHistory(sel.value, Number($("cellHistRange").value));
}

async function loadCellHistory(prefix, hours) {
  let d;
  try {
    d = await api(`api/batteries/${encodeURIComponent(prefix)}/cells?hours=${hours}`);
  } catch (err) {
    $("cellHistNote").textContent = `✕ ${err.message}`;
    return;
  }
  const s = d.samples || [];
  const pts = (k) => s.map((r) => ({ x: r.ts * 1000, y: r[k] }));
  const opts = timeOptions("mV", {}, "Δ mV / SOC %");
  opts.plugins.tooltip.callbacks.afterBody = (items) => {
    const r = s[items[0]?.dataIndex];
    return r ? [`Highest: ${r.max}`, `Lowest: ${r.min}`] : [];
  };
  upsertChart("cellHistChart", {
    type: "line",
    data: { datasets: [
      line("Highest cell (mV)", "#e0524f", pts("max_mv")),
      line("Lowest cell (mV)", "#3b82f6", pts("min_mv")),
      line("Delta (mV)", "#f5a524", pts("delta_mv"), { yAxisID: "y2", borderWidth: 1.5 }),
      line("SOC (%)", "#9aa4b0", pts("soc"), { yAxisID: "y2", borderDash: [4, 4], borderWidth: 1 }),
    ] },
    options: opts,
  }, "No cell history yet – it is recorded every 3 minutes from now on.");

  // Ranking: who is most often the highest (runs ahead) and the lowest (lags behind).
  const rankTable = (title, rows, cls, hint) => el("div", { class: `cell-rank-col ${cls}` },
    el("h3", {}, title), el("p", { class: "hint" }, hint),
    rows.length ? el("table", { class: "cell-rank-table" },
      el("tr", {}, el("th", {}, "Cell"), el("th", {}, "of the time"), el("th", {}, `at ≥ ${d.top_soc}% SOC`), el("th", {}, cls === "ahead" ? "highest" : "lowest")),
      ...rows.map((r, i) => el("tr", { class: i === 0 ? "first" : "" },
        el("td", {}, el("b", {}, r.cell)),
        el("td", { class: "num" }, `${r.share}%`),
        el("td", { class: "num" }, r.top_share === null ? "—" : `${r.top_share}%`),
        el("td", { class: "num" }, `${r.extreme_mv} mV`))))
      : el("p", { class: "muted" }, "No data yet."));
  $("cellHistRank").replaceChildren(
    rankTable("⬆ Run ahead", d.ahead || [], "ahead", "Most often the highest cell – it reaches the top first and stops the charge."),
    rankTable("⬇ Lag behind", d.behind || [], "behind", "Most often the lowest cell – it is the last to fill."));

  // DIY: every cell's distance from the average (at the top of the charge when there is data).
  const cells = d.cells;
  $("cellDevBox").hidden = !cells;
  if (cells) {
    const useTop = cells.some((c) => c.dev_top_mv !== null);
    const vals = cells.map((c) => (useTop ? c.dev_top_mv : c.dev_mv));
    upsertChart("cellDevChart", {
      type: "bar",
      data: { labels: cells.map((c) => `#${pad2(c.n)}`), datasets: [{
        label: `Away from the average (mV)${useTop ? ` at ≥ ${d.top_soc}% SOC` : ""}`,
        data: vals, backgroundColor: vals.map((v) => (v === null ? "#9aa4b0" : v >= 0 ? "#e0524fcc" : "#3b82f6cc")),
      }] },
      options: { responsive: true, maintainAspectRatio: false, animation: false,
        plugins: { legend: { labels: { color: getComputedStyle(document.body).getPropertyValue("--muted") || "#888" } } },
        scales: { y: { title: { display: true, text: "mV" } } } },
    });
  }
  const span = s.length ? `${fmtTime(s[0].ts)} – ${fmtTime(s[s.length - 1].ts)}` : "";
  $("cellHistNote").textContent = `${d.count} samples${span ? ` (${span})` : ""}, ${d.top_count} of them at ≥ ${d.top_soc}% SOC. `
    + "A cell that is the highest at the top of the charge again and again is the one that runs ahead; "
    + (cells ? "red bars sit above the average, blue below." : "an HV stack's BMS only tells its highest and lowest cell, so these are the cells it named.");
}
$("cellHistBattery").addEventListener("change", () => {
  try { localStorage.setItem("batteryai-cellhist-battery", $("cellHistBattery").value); } catch (e) {}
  cellHistLoaded.key = "";
  loadCellHistory($("cellHistBattery").value, Number($("cellHistRange").value));
});
$("cellHistRange").addEventListener("change", () => {
  try { localStorage.setItem("batteryai-cellhist-range", $("cellHistRange").value); } catch (e) {}
  cellHistLoaded.key = "";
  loadCellHistory($("cellHistBattery").value, Number($("cellHistRange").value));
});

// Deye HV packs: the raw registers read from the inverter and how each was decoded, to check
// them against the Solarman app (and to work out the right layout when a value is off).
let deyeHvShown = "";
async function refreshDeyeHv(force = null) {
  let list;
  try {
    if (force) await api("api/deye_hv/read", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ prefix: force }) }).catch(() => {});
    list = (await api("api/deye_hv")).batteries || [];
  } catch (err) {
    return;
  }
  const stamp = list.map((d) => `${d.prefix}:${d.time}:${d.error_time}`).join("|");
  if (!force && stamp === deyeHvShown && $("deyeHvBox").children.length) return;
  deyeHvShown = stamp;
  $("deyeHvBox").replaceChildren(...list.map(deyeHvCard));
}

function deyeHvText(d) {
  const lines = [`${d.name} (${d.prefix}) registers ${d.time ? new Date(d.time * 1000).toISOString() : ""} · reported packs ${d.reported_packs}`];
  lines.push("header " + (d.header || []).map((h) => `${h.register.toString(16).toUpperCase()}=${h.raw ?? "-"}`).join(" "));
  for (const p of d.packs || []) {
    lines.push(`pack ${p.n} ${p.serial || ""}`);
    lines.push((p.registers || []).map((r) => `${r.offset}:${r.raw ?? "-"}`).join(" "));
  }
  if (d.inverter_bms?.length) lines.push("bms->inverter 0x00D2 " + d.inverter_bms.map((r) => `${r.offset}:${r.raw ?? "-"}`).join(" "));
  return lines.join("\n");
}

function deyeHvCard(d) {
  const read = el("button", { type: "button", class: "secondary small" }, "Read now");
  read.addEventListener("click", () => { read.disabled = true; refreshDeyeHv(d.prefix); });
  const copy = el("button", { type: "button", class: "secondary small" }, "Copy raw registers");
  copy.addEventListener("click", async () => {
    try { await navigator.clipboard.writeText(deyeHvText(d)); copy.textContent = "Copied ✓"; }
    catch (e) { copy.textContent = "Copy failed – select the text below"; }
  });
  const head = el("div", { class: "card-head" }, el("h2", {}, `${d.name} – registers`),
    el("span", { class: "muted" }, d.time ? `read ${fmtDateTime(d.time)} · inverter reports ${d.reported_packs} stack(s) · every ${d.interval} s` : "not read yet"),
    read, copy);
  const regTable = (rows) => el("div", { class: "table-wrap" }, el("table", { class: "bms-regs" },
    el("thead", {}, el("tr", {}, ...["Register", "#", "Raw", "Signed", "Hex", "Field", "Value"].map((h) => el("th", {}, h)))),
    el("tbody", {}, ...rows.map((r) => el("tr", { class: r.ok === false ? "bad" : r.ok ? "good" : "" },
      el("td", {}, `0x${r.register.toString(16).toUpperCase().padStart(4, "0")}`), el("td", { class: "num" }, r.offset),
      el("td", { class: "num" }, r.raw ?? "—"), el("td", { class: "num" }, r.signed ?? "—"),
      el("td", { class: "num" }, r.raw === null ? "—" : r.raw.toString(16).toUpperCase().padStart(4, "0")),
      el("td", {}, r.field || ""),
      el("td", { class: "num" }, r.value === null || r.value === undefined ? "" : `${r.ok ? "✓" : "?"} ${fmt(r.value, 3)}`))))));
  const invRows = d.inverter_bms || [];
  const inverterBlock = invRows.length ? bmsDetails(`deyehv:${d.prefix}:inv`, ["BMS → inverter",
    el("span", { class: "muted" }, " · 0x00D2–0x00DF: limits, battery alarm and fault")], regTable(invRows)) : null;
  const packs = (d.packs || []).map((p) => {
    const bad = (p.registers || []).filter((r) => r.ok === false).length;
    return bmsDetails(`deyehv:${d.prefix}:${p.n}`, [`Stack ${p.n}${p.serial ? ` · ${p.serial}` : ""}`,
      el("span", { class: bad ? "bms-bad-text" : "muted" }, bad ? ` · ${bad} implausible value(s), not published` : " · all values plausible")],
      el("div", { class: "table-wrap" }, el("table", { class: "bms-regs" },
        el("thead", {}, el("tr", {}, ...["Register", "#", "Raw", "Signed", "Hex", "Field", "Value"].map((h) => el("th", {}, h)))),
        el("tbody", {}, ...(p.registers || []).map((r) => el("tr", { class: r.ok === false ? "bad" : r.ok ? "good" : "" },
          el("td", {}, `0x${r.register.toString(16).toUpperCase()}`), el("td", { class: "num" }, r.offset),
          el("td", { class: "num" }, r.raw ?? "—"), el("td", { class: "num" }, r.signed ?? "—"),
          el("td", { class: "num" }, r.raw === null ? "—" : r.raw.toString(16).toUpperCase().padStart(4, "0")),
          el("td", {}, r.field || ""),
          el("td", { class: "num" }, r.value === null || r.value === undefined ? "" : `${r.ok ? "✓" : "?"} ${fmt(r.value, 3)}`)))))));
  });
  return el("section", { class: "card" }, head,
    d.error ? el("div", { class: "banner" }, `Last read failed: ${d.error}`) : null,
    inverterBlock,
    el("p", { class: "hint" }, "Values marked ? are outside what a LiFePO4 pack can show with the expected scale, so their sensors stay unknown. "
      + "Compare with the Solarman app and send the raw registers (Copy) if a value is wrong – the layout can then be corrected."),
    ...packs);
}

// Control: the chosen battery's BMS switches and number settings, locked until "Allow changes".
let bmsPick = null;
try { bmsPick = localStorage.getItem("batteryai-bms-pick"); } catch (e) {}

async function refreshBmsControl() {
  let list;
  try {
    list = ((await api("api/batteries")).batteries || []).filter((b) => b.kind === "diy");
  } catch (err) {
    $("bmsControlResult").className = "result error";
    $("bmsControlResult").textContent = `✕ ${err.message}`;
    return;
  }
  const pick = $("bmsControlPick");
  if (!list.length) {
    pick.replaceChildren();
    $("bmsControlBody").replaceChildren(el("div", { class: "banner" }, "BMS settings are for DIY batteries (their own BMS in Home Assistant) – add one in Settings → Batteries."));
    return;
  }
  if (!list.some((b) => b.prefix === bmsPick)) bmsPick = list[0].prefix;
  pick.replaceChildren(...list.map((b) => el("option", b.prefix === bmsPick ? { value: b.prefix, selected: "" } : { value: b.prefix }, `${b.name} (${b.prefix})`)));
  let data;
  try {
    data = await api(`api/batteries/${encodeURIComponent(bmsPick)}/controls`);
  } catch (err) {
    $("bmsControlBody").replaceChildren(el("div", { class: "banner" }, `Could not load the settings: ${err.message}`));
    return;
  }
  renderBmsControl(data);
}

function renderBmsControl(data) {
  const locked = !$("bmsUnlock").checked;
  const prefix = data.prefix;
  const send = async (body, label) => {
    const result = $("bmsControlResult");
    result.className = "result";
    result.textContent = `Writing ${label} to the BMS, waiting for it to confirm…`;
    const res = await api(`api/batteries/${encodeURIComponent(prefix)}/control`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) })
      .catch((err) => ({ error: err.message }));
    if (res.error) {
      result.className = "result error";
      result.textContent = `✕ ${res.error}`;
    } else {
      result.className = `result ${res.confirmed ? "ok" : "warn"}`;
      result.textContent = `${res.confirmed ? "✓" : "⚠"} ${label}: ${res.from} → ${res.to}${res.confirmed ? "" : " – not confirmed by the BMS yet"}`;
    }
    refreshBmsControl();
  };
  const switches = data.switches.map((sw) => {
    const box = el("input", { type: "checkbox", "aria-label": sw.name });
    box.checked = sw.on;
    box.disabled = locked || !sw.available;
    box.addEventListener("change", () => {
      if (!confirm(`${sw.name}: turn ${box.checked ? "ON" : "OFF"} on ${prefix}?`)) {
        box.checked = !box.checked;
        return;
      }
      box.disabled = true;
      send({ entity_id: sw.entity_id, on: box.checked }, sw.name);
    });
    return el("label", { class: "bms-switch", title: sw.entity_id }, el("span", {}, sw.name), el("span", { class: "toggle" }, box, el("span")));
  });
  const groups = {};
  for (const n of data.numbers) (groups[n.group] = groups[n.group] || []).push(n);
  const numberRow = (n) => {
    const input = el("input", { type: "number", class: "price-input", step: n.step ?? "any", "aria-label": n.name });
    if (n.min !== null) input.min = n.min;
    if (n.max !== null) input.max = n.max;
    input.value = n.value ?? "";
    input.disabled = locked || !n.available;
    const set = el("button", { type: "button", class: "secondary small" }, "Set");
    set.disabled = true;
    input.addEventListener("input", () => (set.disabled = locked || input.value === "" || Number(input.value) === n.value));
    set.addEventListener("click", () => {
      const value = Number(input.value);
      if (!confirm(`${n.name} on ${prefix}: ${n.value} → ${value} ${n.unit}?`)) return;
      set.disabled = input.disabled = true;
      send({ entity_id: n.entity_id, value }, n.name);
    });
    const range = n.min !== null && n.max !== null ? `${n.min}–${n.max} ${n.unit}` : "";
    return el("tr", { title: n.entity_id },
      el("td", {}, n.name),
      el("td", { class: "num" }, n.value === null ? "—" : `${n.value} ${n.unit}`),
      el("td", { class: "num" }, el("span", { class: "soc-cell" }, input, n.unit, set)),
      el("td", { class: "num muted" }, range));
  };
  $("bmsControlBody").replaceChildren(
    data.switches.length ? el("h3", { class: "group-title" }, "Switches") : null,
    data.switches.length ? el("div", { class: "bms-switches" }, ...switches) : null,
    ...Object.entries(groups).flatMap(([group, items]) => [
      el("h3", { class: "group-title" }, group),
      el("div", { class: "table-scroll" }, el("table", { class: "programs bms-settings" },
        el("tr", {}, el("th", {}, "Setting"), el("th", { class: "num" }, "Now"), el("th", { class: "num" }, "New value"), el("th", { class: "num" }, "Allowed")),
        ...items.map(numberRow))),
    ]),
    !data.switches.length && !data.numbers.length ? el("div", { class: "banner" }, `No switch.${prefix}_… or number.${prefix}_… entities found in Home Assistant.`) : null,
  );
}

$("bmsControlPick").addEventListener("change", (e) => {
  bmsPick = e.target.value;
  try { localStorage.setItem("batteryai-bms-pick", bmsPick); } catch (err) {}
  $("bmsControlResult").textContent = "";
  refreshBmsControl();
});
$("bmsUnlock").addEventListener("change", () => refreshBmsControl());

// The log: alarms, BMS offline and abnormal data (cell voltages, delta, resistance,
// temperatures), each logged when it starts and when it ends.
function bmsLog(events) {
  const icon = { alarm: "⚠", warning: "△", ok: "✓", info: "⚙" };
  return el("section", { class: "card bms-log-card" },
    el("div", { class: "card-head" }, el("h2", {}, "Battery log"), el("span", { class: "muted" }, "Alarms, BMS offline and abnormal data – when they start and end")),
    events.length
      ? el("div", { class: "table-scroll" }, el("table", { class: "programs bms-log" },
        el("tr", {}, el("th", {}, "Time"), el("th", {}, "Battery"), el("th", {}, "Event"), el("th", {}, "Code")),
        ...events.map((e) => el("tr", { class: `bms-${e.level}` },
          el("td", { class: "nowrap" }, new Date(e.ts * 1000).toLocaleString([], { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" })),
          el("td", { class: "nowrap" }, `${e.battery || e.prefix}`),
          el("td", {}, `${icon[e.level] || ""} ${e.message}`),
          el("td", { class: "muted" }, e.code || "")))))
      : el("p", { class: "muted" }, "Nothing logged yet – all batteries normal since monitoring started."));
}

// "3.312 V" for cells, mV for the delta when the sensor reports volts.
const bmsNum = (v, digits) => (v?.value === null || v?.value === undefined ? "—" : fmt(v.value, digits));
function bmsDelta(v) {
  if (!v || v.value === null) return ["—", ""];
  return v.unit === "V" && Math.abs(v.value) < 1 ? [fmt(v.value * 1000, 0), "mV"] : [fmt(v.value, 3), v.unit];
}

// Status chips: CHG / DCHG green when on, red when off; balancing a heart and heating /
// precharging just their icon, green when on, grey when off.
const BMS_STATUS = {
  charging: { text: "CHG", title: "Charging", offRed: true },
  discharging: { text: "DCHG", title: "Discharging", offRed: true },
  balancing: { text: "♥", title: "Balancing" },
  precharging: { text: "⏳", title: "Precharging", icon: true },
};
const BMS_STATUS_ORDER = ["charging", "discharging", "balancing", "precharging"];

// Which dropdowns of which battery are open survives the 10-second refresh and reloads.
let bmsOpen = new Set();
try { bmsOpen = new Set(JSON.parse(localStorage.getItem("batteryai-bms-open") || "[]")); } catch (e) {}
function bmsDetails(key, summary, ...content) {
  const d = el("details", bmsOpen.has(key) ? { class: "bms-drop", open: "" } : { class: "bms-drop" }, el("summary", {}, ...summary), ...content);
  d.addEventListener("toggle", () => {
    if (d.open) bmsOpen.add(key);
    else bmsOpen.delete(key);
    try { localStorage.setItem("batteryai-bms-open", JSON.stringify([...bmsOpen])); } catch (e) {}
  });
  return d;
}

// Power bar: 0 in the middle (thick line, small "0"), discharging to the left, charging to the
// right. Colour by power in both directions: ≤1 kW green, ≤2 kW yellow, ≤3 kW brown, more red.
const powerLevel = (w) => (w <= 1000 ? "p1" : w <= 2000 ? "p2" : w <= 3000 ? "p3" : "p4");
// Signed battery power: + charging, − discharging (by the current's sign when there is one).
function bmsWatts(b) {
  const m = b.main || {};
  const p = m.power?.value;
  if (p === null || p === undefined) return null;
  return Math.abs(p) * ((m.current?.value ?? p) < 0 ? -1 : 1);
}

function bmsPowerBar(b, withLabel = true) {
  const m = b.main || {};
  const watts = bmsWatts(b);
  if (watts === null) return null;
  const scale = Math.max(5000, Math.ceil(Math.abs(watts) / 1000) * 1000);
  const share = Math.min(50, (Math.abs(watts) / scale) * 50);
  const idle = Math.abs(watts) < 20;
  const level = idle ? "idle" : powerLevel(Math.abs(watts));
  const fill = el("span", { class: `bms-pbar-fill ${level}`, style: watts >= 0 ? `left:50%;width:${share}%` : `right:50%;width:${share}%` });
  return el("div", { class: "bms-power", title: `${fmt(watts, 0)} ${m.power.unit || "W"} (bar scale ±${scale / 1000} kW)` },
    el("div", { class: "bms-pbar" }, fill, el("span", { class: "bms-pbar-zero" })),
    withLabel ? el("div", { class: `bms-pval ${level}` }, idle ? "0 W · idle" : `${watts > 0 ? "+" : "−"}${fmt(Math.abs(watts), 0)} ${m.power.unit || "W"} ${watts > 0 ? "charging" : "discharging"}`) : null);
}

// Column chart for the cells (voltages, resistances): one column per cell, its number at the
// bottom, the lowest outlined blue and the highest red; the value on hover.
function bmsColumns(items, { low, high, height, colour, label }) {
  const values = items.map((i) => i.value).filter((v) => v !== null && v !== undefined);
  const min = Math.min(...values), max = Math.max(...values);
  return el("div", { class: "bms-cols" }, ...items.map((i) => {
    const v = i.value;
    const mark = v === null || v === undefined || max === min ? "" : v === min ? " low" : v === max ? " high" : "";
    const h = v === null || v === undefined ? 0 : Math.max(3, Math.min(100, height(v)));
    return el("div", { class: `bms-col${mark}`, title: `${label(i)}: ${v === null || v === undefined ? "—" : i.text}` },
      el("div", { class: "bms-col-track" }, el("span", { class: "bms-col-fill", style: `height:${h}%;background:${colour(v, min, max)}` })),
      el("span", { class: "bms-col-n" }, i.n));
  }));
}

// green → yellow → brown → red along t (0 … 1)
function heatColour(t) {
  const stops = [[76, 175, 80], [205, 180, 60], [170, 110, 60], [205, 70, 60]];
  const x = Math.max(0, Math.min(1, t)) * (stops.length - 1);
  const i = Math.min(stops.length - 2, Math.floor(x)), f = x - i;
  const c = stops[i].map((a, k) => Math.round(a + (stops[i + 1][k] - a) * f));
  return `rgb(${c.join(",")})`;
}

// One line per battery: name, online, alarms, statuses, SOC, voltage and the power bar.
function bmsLine(b, compact = false) {
  const m = b.main || {};
  const dot = el("span", { class: `bms-dot ${b.online === true ? "on" : b.online === false ? "off" : ""}`,
    title: b.online === true ? "BMS online" : b.online === false ? "BMS offline" : "Online state unknown" }, "●");
  const activeNames = (b.alarms || []).filter((a) => a.active).map((a) => a.name);
  const activeCount = Math.max(activeNames.length, Math.round(m.alarms_total?.value || 0));
  const alarmText = activeNames.length
    ? activeNames.slice(0, 2).join(", ") + (activeNames.length > 2 ? ` +${activeNames.length - 2}` : "")
    : `${activeCount} alarm${activeCount > 1 ? "s" : ""}`;
  const alarmChip = activeCount
    ? el("span", { class: "chip bms-siren on", title: activeNames.join("\n") || "BMS active alarms" }, el("span", { class: "siren" }, "🚨"), ` ${alarmText}`)
    : b.alarms.length || m.alarms_total ? el("span", { class: "chip bms-siren", title: "No alarms" }, el("span", { class: "siren" }, "🚨")) : null;
  const statuses = (b.statuses || []).filter((st) => st.key !== "heating").slice()
    .sort((x, y) => (BMS_STATUS_ORDER.indexOf(x.key) + 1 || 99) - (BMS_STATUS_ORDER.indexOf(y.key) + 1 || 99))
    .map((st) => {
      const look = BMS_STATUS[st.key] || { text: st.name, title: st.name };
      const state = st.on ? "on" : look.offRed ? "off-red" : "off";
      return el("span", { class: `chip bms-status ${state}${look.icon ? " icon" : ""}`, title: `${look.title}: ${st.on ? "on" : "off"}` }, look.text);
    });
  if (compact) {
    // Dashboard: one line – SOC · power with CHG/DCHG · voltage – and the bar under it.
    const watts = bmsWatts(b);
    const idle = watts === null || Math.abs(watts) < 20;
    const level = watts === null ? "" : idle ? "idle" : powerLevel(Math.abs(watts));
    return el("div", { class: "bms-line compact" },
      el("div", { class: "bms-line-head" }, el("b", { class: "bms-name", title: b.prefix }, dot, b.name), alarmChip, ...statuses),
      el("div", { class: "bms-row" },
        el("span", { class: "bms-row-soc", title: "SOC" }, m.soc ? bmsNum(m.soc, 0) : "—", el("small", {}, m.soc?.unit || "%")),
        el("span", { class: `bms-row-power ${level}`, title: "Battery power" }, watts === null ? "" : idle ? "0 W" : `${watts > 0 ? "+" : "−"}${fmt(Math.abs(watts), 0)} W`,
          watts === null || idle ? "" : el("small", {}, watts > 0 ? "CHG" : "DCHG")),
        el("span", { class: "bms-row-volt", title: "Voltage" }, m.voltage ? bmsNum(m.voltage, 2) : "—", el("small", {}, m.voltage?.unit || "V"))),
      bmsPowerBar(b, false));
  }
  return el("div", { class: "bms-line" },
    el("div", { class: "bms-line-head" },
      el("h2", { class: "bms-name", title: b.prefix }, dot, b.name), alarmChip, ...statuses),
    el("div", { class: "bms-line-values" },
      m.soc ? el("div", { class: "bms-big" }, el("span", { class: "label" }, "SOC"), el("b", {}, bmsNum(m.soc, 0)), el("small", {}, m.soc.unit || "%")) : null,
      m.voltage ? el("div", { class: "bms-big" }, el("span", { class: "label" }, "Voltage"), el("b", {}, bmsNum(m.voltage, 2)), el("small", {}, m.voltage.unit || "V")) : null,
      bmsPowerBar(b)));
}

// "T2" for temperature sensor 2, "MOS" for the power tube.
const tempIndex = (t) => {
  const n = /(\d+)\s*$/.exec(t.name || "");
  return n ? `T${n[1]}` : /mos|power tube/i.test(t.name) ? "MOS" : t.name;
};

// HV battery (Deye BOS-G …): one stack = the PDU on top and its modules (16 cells each).
const HV_CELLS_PER_MODULE = 16;
const HV_MAX_MODULES = 12;
const HV_MODULE_V = 16 * 3.33; // a module at rest

function hvModules(m) {
  const reg = m.modules?.value;
  const v = m.voltage?.value;
  const fromVolt = v ? Math.max(1, Math.min(HV_MAX_MODULES, Math.round(v / HV_MODULE_V))) : null;
  if (reg >= 1 && reg <= HV_MAX_MODULES) return { n: Math.round(reg), source: "BMS", fromVolt };
  return { n: fromVolt || 1, source: fromVolt ? "voltage" : "unknown", fromVolt };
}

// Stack picture: PDU with its display, then the modules; the module holding the highest cell
// is marked red, the lowest blue; the side gauge is the SOC.
function hvStackSvg(n, soc, hiModule, loModule, alarm) {
  const w = 190, pduH = 46, gap = 4, modH = n <= 6 ? 30 : n <= 9 ? 24 : 19, top = 6;
  const height = top + pduH + gap + n * (modH + gap) + 4;
  const bodyW = 150, gx = bodyW + 14, gw = 14;
  const parts = [];
  parts.push(`<rect x="2" y="${top}" width="${bodyW}" height="${pduH}" rx="6" class="hv-pdu"/>`);
  parts.push(`<rect x="12" y="${top + 9}" width="54" height="28" rx="3" class="hv-screen"/>`);
  parts.push(`<text x="39" y="${top + 28}" text-anchor="middle" class="hv-screen-text">${soc === null ? "--" : Math.round(soc) + "%"}</text>`);
  parts.push(`<text x="${bodyW - 10}" y="${top + 19}" text-anchor="end" class="hv-label">PDU</text>`);
  parts.push(`<circle cx="${bodyW - 34}" cy="${top + 32}" r="3.5" class="${alarm ? "hv-led-bad" : "hv-led-ok"}"/>`);
  parts.push(`<circle cx="${bodyW - 22}" cy="${top + 32}" r="3.5" class="hv-led-ok"/>`);
  parts.push(`<circle cx="${bodyW - 10}" cy="${top + 32}" r="3.5" class="hv-led-off"/>`);
  for (let i = 0; i < n; i++) {
    const y = top + pduH + gap + i * (modH + gap);
    const k = i + 1;
    const mark = k === hiModule && k === loModule ? "hv-mod both" : k === hiModule ? "hv-mod hi" : k === loModule ? "hv-mod lo" : "hv-mod";
    parts.push(`<rect x="2" y="${y}" width="${bodyW}" height="${modH}" rx="4" class="${mark}"><title>Module ${k}${k === hiModule ? " · highest cell" : ""}${k === loModule ? " · lowest cell" : ""}</title></rect>`);
    parts.push(`<rect x="10" y="${y + modH / 2 - 1.5}" width="22" height="3" rx="1.5" class="hv-handle"/>`);
    parts.push(`<rect x="${bodyW - 32}" y="${y + modH / 2 - 1.5}" width="22" height="3" rx="1.5" class="hv-handle"/>`);
    parts.push(`<text x="${bodyW / 2 + 2}" y="${y + modH / 2 + 4}" text-anchor="middle" class="hv-num">${k}</text>`);
    parts.push(`<circle cx="${bodyW / 2 + 24}" cy="${y + modH / 2}" r="2.5" class="hv-led-ok"/>`);
  }
  const gTop = top + pduH + gap, gH = n * (modH + gap) - gap;
  const fill = soc === null ? 0 : Math.max(0, Math.min(100, soc)) / 100 * gH;
  parts.push(`<rect x="${gx}" y="${gTop}" width="${gw}" height="${gH}" rx="4" class="hv-gauge"/>`);
  parts.push(`<rect x="${gx}" y="${gTop + gH - fill}" width="${gw}" height="${fill}" rx="4" class="hv-gauge-fill${soc !== null && soc < 20 ? " low" : ""}"/>`);
  const box = el("div", { class: "hv-stack" });
  box.innerHTML = `<svg viewBox="0 0 ${w} ${height}" width="${w}" height="${height}" role="img" aria-label="Battery stack with ${n} modules">${parts.join("")}</svg>`;
  return box;
}

const bmsIsRed = (code) => code.endsWith("_critical") || code === "cell_range";

// Status of a cell delta against the thresholds: [class, word].
function hvDeltaState(mv) {
  if (mv === null) return ["", "—"];
  const warn = bmsLimits.bms_delta_warn_mv, alarm = bmsLimits.bms_delta_alarm_mv;
  if (mv <= warn * 0.3) return ["good", "excellent"];
  if (mv <= warn) return ["good", "good"];
  if (mv <= alarm) return ["warn", `above ${warn} mV`];
  return ["bad", `above ${alarm} mV`];
}

// What the BMS tells the inverter: how far and how fast it may charge and discharge.
function hvLimits(m) {
  if (!m.charge_v && !m.charge_limit && !m.discharge_v && !m.discharge_limit) return null;
  const part = (v, d, u) => (v?.value === null || v?.value === undefined ? "—" : `${fmt(v.value, d)} ${u}`);
  return el("div", { class: "hv-limits" },
    el("div", {}, el("span", { class: "label" }, "Charge – BMS allows"), el("b", {}, `up to ${part(m.charge_v, 1, "V")}`), el("span", {}, ` · max ${part(m.charge_limit, 0, "A")}`)),
    el("div", {}, el("span", { class: "label" }, "Discharge – BMS allows"), el("b", {}, `down to ${part(m.discharge_v, 1, "V")}`), el("span", {}, ` · max ${part(m.discharge_limit, 0, "A")}`)));
}

function hvCard(b) {
  const m = b.main || {};
  const mod = hvModules(m);
  const cells = mod.n * HV_CELLS_PER_MODULE;
  const v = m.voltage?.value ?? null;
  const hi = m.max_cell?.value ?? null;
  const lo = m.min_cell?.value ?? null;
  const avg = v !== null ? v / cells : null;
  const moduleOf = (pos) => (Number.isInteger(pos) && pos >= 1 && pos <= cells ? Math.ceil(pos / HV_CELLS_PER_MODULE) : null);
  const hiPos = m.max_cell?.position, loPos = m.min_cell?.position;
  // The BMS gives module and cell; without a module the position is counted over the stack.
  const hiModule = m.max_cell?.module ?? moduleOf(hiPos), loModule = m.min_cell?.module ?? moduleOf(loPos);
  const deltaMv = hi !== null && lo !== null ? Math.round((hi - lo) * 1000) : null;
  const [deltaCls, deltaWord] = hvDeltaState(deltaMv);
  const temps = (b.temperatures || []).filter((t) => t.available && t.value !== null);
  const tempOf = (suffix) => temps.find((t) => t.entity_id === `sensor.${b.prefix}_${suffix}`) || null;
  const cellT = tempOf("temperature"), hiT = tempOf("max_cell_temperature"), loT = tempOf("min_cell_temperature"), bmsT = tempOf("bms_temperature");
  const cellTemps = temps.filter((t) => t !== bmsT);
  const temp = cellTemps.length ? Math.max(...cellTemps.map((t) => t.value)) : null;
  const soh = m.soh?.value ?? null;
  const soc = m.soc?.value ?? null;
  const issues = b.issues || {};

  // Cell scale 2.90–3.65 V with the lowest, average and highest cell.
  const lowV = 2.9, highV = 3.65;
  const at = (x) => `${Math.max(0, Math.min(100, ((x - lowV) / (highV - lowV)) * 100))}%`;
  const scale = el("div", { class: "hv-scale" },
    el("span", { class: "hv-scale-zone low", style: `width:${at(3.0)}` }),
    el("span", { class: "hv-scale-zone high", style: `left:${at(3.6)};right:0` }),
    lo !== null && hi !== null ? el("span", { class: "hv-scale-span", style: `left:${at(lo)};width:calc(${at(hi)} - ${at(lo)} + 3px)` }) : null,
    lo !== null ? el("span", { class: "hv-scale-mark lo", style: `left:${at(lo)}`, title: `Lowest ${fmt(lo, 3)} V` }) : null,
    hi !== null ? el("span", { class: "hv-scale-mark hi", style: `left:${at(hi)}`, title: `Highest ${fmt(hi, 3)} V` }) : null,
    avg !== null ? el("span", { class: "hv-scale-mark avg", style: `left:${at(avg)}`, title: `Average ${fmt(avg, 3)} V` }) : null);

  const where = (pos, module) => (module ? ` · module ${module}${Number.isInteger(pos) ? `, cell ${pos}` : ""}` : Number.isInteger(pos) ? ` · cell ${pos}` : "");
  const cellsBox = el("div", { class: "hv-cells" },
    el("div", { class: "hv-cells-head" },
      el("span", { class: "label" }, "Cell balance"),
      el("span", { class: `hv-delta ${deltaCls}` }, deltaMv === null ? "—" : `Δ ${deltaMv} mV`, el("small", {}, ` ${deltaWord}`))),
    scale,
    el("div", { class: "hv-scale-axis" }, el("span", {}, "2.90 V"), el("span", {}, "3.30"), el("span", {}, "3.65 V")),
    el("div", { class: "hv-cells-rows" },
      el("div", {}, el("span", { class: "dot lo" }), "Lowest ", el("b", {}, lo === null ? "—" : `${fmt(lo, 3)} V`), el("span", { class: "muted" }, where(loPos, loModule))),
      el("div", {}, el("span", { class: "dot avg" }), "Average ", el("b", {}, avg === null ? "—" : `${fmt(avg, 3)} V`), el("span", { class: "muted" }, ` · ${fmt(v, 1)} V ÷ ${cells} cells`)),
      el("div", {}, el("span", { class: "dot hi" }), "Highest ", el("b", {}, hi === null ? "—" : `${fmt(hi, 3)} V`), el("span", { class: "muted" }, where(hiPos, hiModule)))));

  const kwh = (x) => (x?.value === null || x?.value === undefined ? "—" : fmt(x.value, 0));
  const tiles = el("section", { class: "tiles" },
    tile("SOH", bmsNum(m.soh, 0), "%"),
    tile("Cycles", bmsNum(m.cycles, 0), ""),
    tile("Cells", cellT ? fmt(cellT.value, 0) : temp === null ? "—" : fmt(temp, 0),
      hiT && loT ? `°C · ${fmt(loT.value, 0)}–${fmt(hiT.value, 0)}` : "°C"),
    bmsT ? tile("BMS", fmt(bmsT.value, 0), "°C") : null,
    tile("Modules", String(mod.n), `· ${cells} cells`),
    tile("Per module", v === null ? "—" : fmt(v / mod.n, 1), "V"),
    tile("Current", bmsNum(m.current, 1), "A"),
    m.charge_energy || m.discharge_energy ? tile("Energy in / out", `${kwh(m.charge_energy)} / ${kwh(m.discharge_energy)}`, "kWh") : null);

  // Checks: every reading against LiFePO4 limits, plus what the server found (issues).
  const check = (ok, text, warn = false) => el("li", { class: ok ? "ok" : warn ? "warn" : "bad" }, ok ? "✓ " : warn ? "△ " : "⚠ ", text);
  const checks = [];
  if (deltaMv !== null) {
    const warn = bmsLimits.bms_delta_warn_mv, alarm = bmsLimits.bms_delta_alarm_mv;
    checks.push(check(deltaMv <= warn, `Cell delta ${deltaMv} mV ${deltaMv <= warn ? "– cells well balanced"
      : deltaMv <= alarm ? `– above ${warn} mV, a full charge lets the BMS balance` : `– above ${alarm} mV, check balancing`}`, deltaMv <= alarm));
  }
  if (lo !== null && hi !== null) checks.push(check(lo >= 2.9 && hi <= 3.62, `Cells within 2.90–3.62 V (${fmt(lo, 3)}–${fmt(hi, 3)} V)`));
  if (avg !== null && lo !== null && hi !== null) {
    const fits = avg >= lo - 0.02 && avg <= hi + 0.02;
    checks.push(check(fits, fits ? `Stack voltage fits ${cells} cells (${fmt(avg, 3)} V average)` : `Stack voltage gives ${fmt(avg, 3)} V per cell – not between the lowest and highest cell (module count?)`, true));
  }
  if (temp !== null) checks.push(check(temp >= 5 && temp <= 45, `Cell temperature up to ${fmt(temp, 0)} °C ${temp < 5 ? "– cold: charging is limited" : temp > 45 ? "– hot" : "– normal"}`, temp >= 0 && temp <= 50));
  if (bmsT) checks.push(check(bmsT.value <= 60, `BMS temperature ${fmt(bmsT.value, 0)} °C`, bmsT.value <= 70));
  if (hiT && loT && hiT.value - loT.value > 8) checks.push(check(false, `Cell temperatures ${fmt(hiT.value - loT.value, 0)} °C apart (module ${hiT.module ?? "?"} warmest, module ${loT.module ?? "?"} coolest)`, true));
  if (soh !== null) checks.push(check(soh >= 80, `SOH ${fmt(soh, 0)} %${soh < 80 ? " – capacity noticeably reduced" : ""}`, soh >= 70));
  if (mod.source === "BMS" && mod.fromVolt && mod.fromVolt !== mod.n) checks.push(check(false, `The BMS reports ${mod.n} modules, the voltage suggests ${mod.fromVolt}`, true));
  if (mod.source === "voltage") checks.push(check(false, `Module count estimated from the voltage (${mod.n})`, true));
  const alarmOf = (key) => (b.alarms || []).find((a) => a.key === key);
  for (const [key, label] of [["bms_alarm", "Battery alarm"], ["bms_fault", "Battery fault"]]) {
    const a = alarmOf(key);
    if (a) checks.push(check(!a.active, a.active ? `${label} reported by the BMS to the inverter` : `${label}: none reported by the BMS`));
  }
  const cl = m.charge_limit?.value, dl = m.discharge_limit?.value;
  if (cl === 0) checks.push(check(false, `BMS allows no charging now (charge limit 0 A)${soc !== null && soc >= 98 ? " – normal when full" : ""}`, soc !== null && soc >= 98));
  if (dl === 0) checks.push(check(false, `BMS allows no discharging now (discharge limit 0 A)${soc !== null && soc <= 5 ? " – battery empty" : ""}`));
  // Server checks not already shown above (drift, unavailable, temperatures …).
  for (const [code, text] of Object.entries(issues)) {
    if (!/^(cell_range|delta_high|cell_low_|cell_high_)/.test(code)) checks.push(check(false, text, !bmsIsRed(code)));
  }

  return el("section", { class: "card hv-card" },
    bmsLine(b),
    b.found ? null : el("div", { class: "banner" }, "No values yet – the registers are read every few minutes (see the registers card below)."),
    el("div", { class: "hv-body" },
      hvStackSvg(mod.n, soc, hiModule, loModule, Object.keys(issues).length > 0),
      el("div", { class: "hv-info" }, tiles, cellsBox, hvLimits(m), el("ul", { class: "hv-checks" }, ...checks))));
}

function bmsCard(b) {
  if (b.kind === "hv") return hvCard(b);
  const m = b.main || {};
  const sum = b.summary || {};
  const [delta, deltaUnit] = bmsDelta(m.delta);
  const more = [
    m.current && tile("Current", bmsNum(m.current, 1), m.current.unit),
    m.power && tile("Power", bmsNum(m.power, 0), m.power.unit),
    m.delta && tile("Cell delta", delta, deltaUnit),
    m.errors && tinted(tile("Error bitmask", m.errors.value ? `0x${Math.round(m.errors.value).toString(16).toUpperCase().padStart(4, "0")}` : "0", m.errors.value ? "⚠" : "✓"), m.errors.value ? "eco-peak" : "eco-none"),
    m.cycles && tile("Charging cycles", bmsNum(m.cycles, 0), ""),
    m.alarms_total && tinted(tile("BMS active alarms", bmsNum(m.alarms_total, 0), ""), m.alarms_total.value ? "eco-peak" : "eco-none"),
    m.cell_count && tile("Cells (BMS)", bmsNum(m.cell_count, 0), ""),
    m.min_cell && tile("Lowest cell", bmsNum(m.min_cell, 3), m.min_cell.unit),
    m.max_cell && tile("Highest cell", bmsNum(m.max_cell, 3), m.max_cell.unit),
    m.soh && tile("SOH", bmsNum(m.soh, 0), m.soh.unit),
    m.capacity && tile("Capacity", bmsNum(m.capacity, 1), m.capacity.unit),
    m.modules && tile("Modules", bmsNum(m.modules, 0), ""),
  ].filter(Boolean);

  // Cell voltages: columns on a LiFePO4 scale (2.8 – 3.65 V); green in the normal range,
  // amber towards the ends, red outside.
  const cellItems = (b.cells || []).filter((c) => c.voltage).map((c) => ({ n: c.n, value: c.voltage.value, text: `${fmt(c.voltage.value, 3)} ${c.voltage.unit || "V"}` }));
  const cellChart = cellItems.length ? bmsColumns(cellItems, {
    height: (v) => ((v - 2.8) / (3.65 - 2.8)) * 100,
    colour: (v) => (v === null || v === undefined ? "transparent" : v < 2.9 || v > 3.62 ? "rgb(205,70,60)" : v < 3.05 || v > 3.5 ? "rgb(205,160,60)" : "rgb(76,175,80)"),
    label: (i) => `Cell ${i.n}`,
  }) : null;
  const vAvg = cellItems.length ? cellItems.reduce((a, i) => a + (i.value || 0), 0) / cellItems.length : null;

  // Wire resistances: the BMS's cell resistance (JK: the balance wire to that cell), or a
  // separate wire resistance when it reports one; coloured from the lowest (green) to the
  // highest (red) of the pack.
  const resOf = (c) => c.wire?.value ?? c.resistance?.value;
  const resUnitOf = (c) => (c.wire || c.resistance)?.unit || "";
  const withRes = (b.cells || []).filter((c) => resOf(c) !== null && resOf(c) !== undefined);
  const resItems = withRes.map((c) => ({ n: c.n, value: resOf(c), text: `${fmt(resOf(c), 3)} ${resUnitOf(c)}` }));
  const resMax = resItems.length ? Math.max(...resItems.map((i) => i.value)) : null;
  const resMin = resItems.length ? Math.min(...resItems.map((i) => i.value)) : null;
  const resUnit = withRes.length ? resUnitOf(withRes[0]) : "";
  const resAvg = resItems.length ? resItems.reduce((a, i) => a + i.value, 0) / resItems.length : null;
  const resChart = resItems.length ? bmsColumns(resItems, {
    height: (v) => (v / (resMax * 1.6)) * 100,
    colour: (v, min, max) => heatColour(max > min ? (v - min) / (max - min) : 0),
    label: (i) => `R${pad2(i.n)}`,
  }) : null;
  const maxResItem = resItems.find((i) => i.value === resMax);
  const stat = (label, value) => el("div", { class: "bms-stat" }, el("span", {}, label), el("b", {}, value));
  const temps = (b.temperatures || []).filter((t) => t.available);
  const hottest = temps.reduce((a, t) => (t.value !== null && (a === null || t.value > a.value) ? t : a), null);

  const active = b.alarms.filter((a) => a.active);
  const quiet = b.alarms.filter((a) => !a.active);
  const key = (part) => `${b.prefix}:${part}`;

  return el("section", { class: "card" },
    bmsLine(b),
    b.found ? null : el("div", { class: "banner" }, b.kind === "lv"
      ? `None of its entities found in Home Assistant${b.missing?.length ? ` (${b.missing.join(", ")})` : ""} – check them in Settings → Batteries.`
      : `Nothing found for sensor.${b.prefix}_… in Home Assistant – check the prefix in Settings → Batteries.`),
    ...Object.entries(b.issues || {}).map(([code, text]) => (bmsIsRed(code)
      ? el("div", { class: "bms-alarm on", title: code }, `⚠ ${text}`)
      : el("div", { class: "bms-alarm warn", title: code }, `△ ${text}`))),
    cellChart ? bmsDetails(key("cells"), [`Cells (${cellItems.length})`, el("span", { class: "muted" },
      ` · Δ ${delta} ${deltaUnit} · V${pad2(sum.min_cell)} min ${fmt(sum.min_v, 3)} V · V${pad2(sum.max_cell)} max ${fmt(sum.max_v, 3)} V`)],
      el("div", { class: "bms-stats" }, stat("Delta", `${delta} ${deltaUnit}`), stat("Average", `${fmt(vAvg, 3)} V`),
        stat(`Min V${pad2(sum.min_cell)}`, `${fmt(sum.min_v, 3)} V`), stat(`Max V${pad2(sum.max_cell)}`, `${fmt(sum.max_v, 3)} V`)),
      cellChart) : null,
    resChart ? bmsDetails(key("res"), [`Wire resistances (${resItems.length})`, el("span", { class: "muted" }, ` · R${pad2(maxResItem.n)} max ${fmt(resMax, 3)} ${resUnit}`)],
      el("div", { class: "bms-stats" }, stat("Spread", `${fmt(resMax - resMin, 3)} ${resUnit}`), stat("Average", `${fmt(resAvg, 3)} ${resUnit}`),
        stat(`Max R${pad2(maxResItem.n)}`, `${fmt(resMax, 3)} ${resUnit}`)),
      resChart) : null,
    temps.length ? bmsDetails(key("temps"), [`Temperatures (${temps.length})`, hottest ? el("span", { class: "muted" }, ` · ${tempIndex(hottest)} max ${fmt(hottest.value, 1)} ${hottest.unit}`) : ""],
      el("section", { class: "tiles" }, ...temps.map((t) => tile(t.name, bmsNum(t, 1), t.unit)))) : null,
    more.length ? bmsDetails(key("more"), ["Other sensors", el("span", { class: "muted" }, " · current, power, delta, errors, cycles")],
      el("section", { class: "tiles" }, ...more)) : null,
    b.alarms.length ? bmsDetails(key("alarms"), [`Alarms (${b.alarms.length})`, el("span", { class: active.length ? "bms-bad-text" : "muted" }, active.length ? ` · ${active.length} active` : " · all clear")],
      el("div", { class: "bms-alarm-list" },
        ...active.map((a) => el("div", { class: "bms-alarm on", title: a.entity_id }, `🚨 ${a.name}`)),
        ...quiet.map((a) => el("div", { class: a.available ? "bms-alarm" : "bms-alarm na", title: a.entity_id }, `${a.available ? "✓" : "?"} ${a.name}`)))) : null);
}

// The Battery health tab only when batteries are set up in Settings → Batteries.
function batteryTabVisible() {
  const tab = document.querySelector('.tabs a[data-tab="batteries"]');
  if (tab && status) tab.hidden = !status.batteries_count;
}
api("api/status").then((s) => {
  if (!status) status = s;
  batteryTabVisible();
}).catch(() => {});

// The dashboard's Batteries card folds by its title (remembered in this browser).
try { if (localStorage.getItem("batteryai-dash-bms-folded") === "1") $("dashBatteries").classList.add("folded"); } catch (e) {}
$("dashBatteriesHead").addEventListener("click", (e) => {
  if (e.target.closest("a")) return;
  const folded = $("dashBatteries").classList.toggle("folded");
  try { localStorage.setItem("batteryai-dash-bms-folded", folded ? "1" : "0"); } catch (err) {}
});

// Main dashboard: one compact line per battery (SOC, voltage, power bar), every 15 s.
let dashBmsTimer = null;
async function refreshDashBatteries() {
  clearTimeout(dashBmsTimer);
  const box = $("dashBatteries");
  if (!status?.batteries_count) {
    box.hidden = true;
    return;
  }
  if (OTHER_TABS.includes(location.hash)) return;
  try {
    const data = await api("api/batteries");
    const packs = data.batteries || [];
    box.hidden = !packs.length;
    $("dashBatteryLines").replaceChildren(...packs.map((b) => bmsLine(b, true)));
    // Folded: one summary line (average SOC, total power, alarms).
    const socs = packs.map((b) => b.main?.soc?.value).filter((v) => v !== null && v !== undefined);
    const signed = (b) => {
      const p = b.main?.power?.value;
      if (p === null || p === undefined) return 0;
      return Math.abs(p) * ((b.main?.current?.value ?? p) < 0 ? -1 : 1);
    };
    const total = packs.reduce((a, b) => a + signed(b), 0);
    const alarms = packs.reduce((a, b) => a + (b.active_alarms || 0), 0);
    $("dashBatteriesSum").textContent = `${packs.length} batteries · SOC ${socs.length ? fmt(socs.reduce((a, v) => a + v, 0) / socs.length, 0) : "—"} % · ${total >= 0 ? "+" : "−"}${fmt(Math.abs(total), 0)} W${alarms ? ` · 🚨 ${alarms} alarm${alarms > 1 ? "s" : ""}` : ""}`;
  } catch (err) {
    /* the next refresh tries again */
  }
  dashBmsTimer = setTimeout(refreshDashBatteries, 15000);
}

// Logs tab ----------------------------------------------------------------------

let logTimer = null;
let logLines = [];
let lastLogId = 0;

const fmtBytes = (n) => {
  if (n === null || n === undefined) return "—";
  const units = ["B", "KB", "MB", "GB", "TB"];
  let i = 0;
  while (n >= 1024 && i < units.length - 1) { n /= 1024; i++; }
  return `${n.toFixed(i ? 1 : 0)} ${units[i]}`;
};

async function refreshStorage() {
  let s;
  try {
    s = await api("api/storage");
  } catch (err) {
    $("storageInfo").textContent = `Could not load storage info: ${err.message}`;
    return;
  }
  const db = s.database;
  $("storageInfo").textContent = s.data_dir;
  $("storageTiles").replaceChildren(
    tile("Database", fmtBytes(db.file_bytes), db.free_bytes ? `${fmtBytes(db.free_bytes)} reusable` : ""),
    tile("Readings", db.rows.readings.toLocaleString(), ""),
    tile("Predictions", db.rows.analyses.toLocaleString(), ""),
    tile("Data from", db.first_reading ? new Date(db.first_reading * 1000).toLocaleDateString([], { day: "numeric", month: "short" }) : "—",
      db.detail_since ? `detail since ${new Date(db.detail_since * 1000).toLocaleDateString([], { day: "numeric", month: "short" })}` : ""),
    tile("Add-on total", s.addon ? fmtBytes(s.addon.total) : "…", s.addon ? "data + program" : "measuring"),
    tile("Add-on data", fmtBytes(s.data_bytes), `${s.data_files} files`),
    tile("Add-on program", s.addon ? fmtBytes(s.addon.image) : "…", "code, Python, system"),
    tile("Disk free", fmtBytes(s.disk.free), `of ${fmtBytes(s.disk.total)}`),
  );
  $("dbTable").replaceChildren(
    el("tr", {}, el("th", {}, "Database"), el("th", { class: "num" }, "")),
    el("tr", {}, el("td", {}, "Readings (recorded live)"), el("td", { class: "num" }, (db.reading_sources.live || 0).toLocaleString())),
    el("tr", {}, el("td", {}, "Readings (imported from Home Assistant)"), el("td", { class: "num" }, (db.reading_sources.history || 0).toLocaleString())),
    el("tr", {}, el("td", {}, "Readings (compressed to hourly)"), el("td", { class: "num" }, (db.reading_sources.hourly || 0).toLocaleString())),
    el("tr", {}, el("td", {}, "Predictions"), el("td", { class: "num" }, db.rows.analyses.toLocaleString())),
    el("tr", {}, el("td", {}, "First / last reading"), el("td", { class: "num" }, db.first_reading ? `${fmtDateTime(db.first_reading)} – ${fmtDateTime(db.last_reading)}` : "—")),
    ...Object.entries(db.files).map(([suffix, bytes]) => el("tr", {}, el("td", {}, `batteryai.db${suffix}`), el("td", { class: "num" }, fmtBytes(bytes)))),
  );
  if (!s.addon) {
    $("usageTable").replaceChildren(el("tr", {}, el("td", { class: "empty" }, "Measuring the add-on's disk space… (refresh in a moment)")));
    setTimeout(() => { if (location.hash === "#logs") refreshStorage(); }, 5000);
  }
  const u = s.addon?.parts;
  const usageRow = (label, bytes, cls = "") => el("tr", cls ? { class: cls } : {}, el("td", {}, label), el("td", { class: "num" }, fmtBytes(bytes)));
  if (u) $("usageTable").replaceChildren(
    el("tr", {}, el("th", {}, "Space used by the add-on"), el("th", { class: "num" }, "Size")),
    usageRow("Database (readings, predictions, bill)", u.database),
    usageRow("Local LLM model", u.model),
    usageRow("Other data (settings, backups in progress, …)", u.other_data),
    usageRow("BatteryAI code", u.app),
    usageRow("Python packages (incl. the local LLM engine)", u.python),
    usageRow("System (base image)", u.system),
    usageRow("Total", s.addon.total, "total"),
  );
  $("filesTable").replaceChildren(
    el("tr", {}, el("th", {}, "File in /data"), el("th", { class: "num" }, "Size")),
    ...s.files.map((f) => el("tr", {}, el("td", {}, f.name), el("td", { class: "num" }, fmtBytes(f.bytes)))),
  );
}

function renderLogLines() {
  const query = $("logSearch").value.trim().toLowerCase();
  const view = $("logView");
  const atBottom = view.scrollHeight - view.scrollTop - view.clientHeight < 40;
  const shown = query ? logLines.filter((l) => `${l.logger} ${l.message}`.toLowerCase().includes(query)) : logLines;
  $("logCount").textContent = `${shown.length} lines`;
  view.replaceChildren(
    ...(shown.length
      ? shown.map((l) =>
        el("div", { class: "log-line" },
          el("span", { class: "time" }, new Date(l.ts * 1000).toLocaleString([], { month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", second: "2-digit" })),
          el("span", { class: `lvl-${l.level}` }, l.level),
          el("span", { class: "msg" }, el("span", { class: "src" }, `${l.logger}: `), l.message)))
      : [el("div", { class: "empty" }, "No log lines.")]),
  );
  if (atBottom) view.scrollTop = view.scrollHeight;
}

async function refreshLogs(reset = false) {
  clearTimeout(logTimer);
  if (reset) { logLines = []; lastLogId = 0; }
  try {
    const fresh = await api(`api/logs?level=${$("logLevel").value}&after=${lastLogId}`);
    if (fresh.length) {
      lastLogId = fresh[fresh.length - 1].id;
      logLines = logLines.concat(fresh).slice(-1000);
    }
    renderLogLines();
  } catch (err) {
    $("logCount").textContent = `Could not load logs: ${err.message}`;
  }
  if ($("logFollow").checked && location.hash === "#logs") logTimer = setTimeout(() => refreshLogs(), 5000);
}

$("logLevel").addEventListener("change", () => refreshLogs(true));
$("logSearch").addEventListener("input", renderLogLines);
$("logFollow").addEventListener("change", () => refreshLogs());
$("compressDb").addEventListener("click", async () => {
  $("compressDb").disabled = true;
  $("vacuumResult").className = "result";
  $("vacuumResult").textContent = "Compressing…";
  const r = await api("api/storage/compress", { method: "POST" }).catch((err) => ({ error: err.message }));
  $("compressDb").disabled = false;
  $("vacuumResult").className = `result ${r.error ? "error" : "ok"}`;
  $("vacuumResult").textContent = r.error ? `✕ ${r.error}` : r.removed ? `✓ ${r.removed.toLocaleString()} readings → ${r.added.toLocaleString()} hourly rows. Use “Compact database” to give the space back to the disk.` : "✓ Nothing older than the detail period.";
  refreshStorage();
});
$("downloadBackup").addEventListener("click", () => {
  $("backupResult").className = "result";
  $("backupResult").textContent = "Preparing the backup… the download starts when it is ready.";
});
$("restoreFile").addEventListener("change", async (e) => {
  const file = e.target.files[0];
  e.target.value = "";
  if (!file) return;
  if (!confirm(`Replace ALL data and settings with the backup “${file.name}”? This cannot be undone from the panel.`)) return;
  const result = $("backupResult");
  result.className = "result";
  result.textContent = `Uploading ${file.name} (${fmtBytes(file.size)})…`;
  const res = await api("api/backup/restore", { method: "POST", headers: { "Content-Type": "application/zip" }, body: file })
    .catch((err) => ({ error: err.message }));
  if (res.error) {
    result.className = "result error";
    result.textContent = `✕ ${res.error}`;
    return;
  }
  const m = res.manifest;
  result.className = "result ok";
  result.textContent = `✓ Restored the backup from ${m.created} (BatteryAI ${m.version}, ${Number(m.readings).toLocaleString()} readings). Reloading…`;
  setTimeout(() => location.reload(), 2000);
});
$("vacuumDb").addEventListener("click", async () => {
  $("vacuumDb").disabled = true;
  $("vacuumResult").className = "result";
  $("vacuumResult").textContent = "Compacting…";
  const r = await api("api/storage/vacuum", { method: "POST" }).catch((err) => ({ error: err.message }));
  $("vacuumDb").disabled = false;
  $("vacuumResult").className = `result ${r.error ? "error" : "ok"}`;
  $("vacuumResult").textContent = r.error ? `✕ ${r.error}` : `✓ ${fmtBytes(r.before)} → ${fmtBytes(r.after)}`;
  refreshStorage();
});

// Analysis log ----------------------------------------------------------------

function renderLog(analyses) {
  $("logInfo").textContent = analyses.length ? `${analyses.length} most recent runs` : "";
  if (!analyses.length) {
    $("log").replaceChildren(el("div", { class: "empty" }, "No predictions yet. They run on the schedule above, or press “Predict now”."));
    return;
  }
  $("log").replaceChildren(...analyses.map(renderEntry));
}

function renderEntry(a) {
  const r = a.result;
  const duration = a.finished_ts ? `${a.finished_ts - a.ts}s` : null;
  const tokens = a.input_tokens ? `${a.input_tokens.toLocaleString()} in / ${a.output_tokens.toLocaleString()} out tokens` : null;
  const head = el(
    "div",
    { class: "entry-head" },
    el("span", { class: "entry-time" }, fmtDateTime(a.ts)),
    el("span", { class: `badge ${a.status}` }, a.status),
    el("span", { class: "badge" }, a.trigger),
    a.actions?.some((x) => x.status === "set") ? el("span", { class: "badge auto" }, "applied") : null,
    el("span", { class: "muted" }, [a.model, duration, tokens].filter(Boolean).join(" · ")),
  );

  if (a.status === "running") return el("div", { class: "entry" }, head, el("div", { class: "muted" }, "Predicting…"));
  if (a.status === "error") return el("div", { class: "entry error" }, head, el("div", { class: "error-text" }, a.error));

  const programs = programTable(r);

  return el(
    "div",
    { class: "entry" },
    head,
    el("div", {}, r.summary),
    predictionChips(r),
    r.recommendations?.length ? el("ul", {}, ...r.recommendations.map((t) => el("li", {}, t))) : null,
    programs ? el("details", {}, el("summary", {}, "Suggested Deye programs"), programs) : null,
    a.actions?.length ? el("details", {}, el("summary", {}, "Changes written to the inverter"), actionsList(a.actions)) : null,
    el("details", {}, el("summary", {}, "Reasoning"), el("pre", {}, r.reasoning)),
    inputDetails(a.id),
  );
}

function inputDetails(id) {
  const pre = el("pre", {}, "Loading…");
  const details = el("details", {}, el("summary", {}, "Data sent to the AI"), pre);
  details.addEventListener("toggle", () => {
    if (!details.open || pre.dataset.loaded) return;
    api(`api/analyses/${id}/input`)
      .then((data) => { pre.textContent = JSON.stringify(data, null, 2); pre.dataset.loaded = "1"; })
      .catch((err) => { pre.textContent = String(err); });
  });
  return details;
}

// Refresh loop ----------------------------------------------------------------

async function refresh() {
  clearTimeout(refreshTimer);
  const hours = $("range").value;
  try {
    const [s, rows, days, analyses, accuracy, predicted] = await Promise.all([
      api("api/status"),
      api(`api/readings?hours=${hours}`),
      api("api/daily?days=14"),
      api("api/analyses?limit=30"),
      api("api/accuracy?days=14"),
      api(`api/predicted_load?hours=${hours}`),
    ]);
    api(`api/grid?hours=${hours}`).then((g) => renderGrid(g, Number(hours))).catch(() => {});
    status = s;
    batteryTabVisible();
    renderStatus();
    refreshDashBatteries();
    renderBattery(rows);
    refreshPower(Number(hours), rows, predicted);
    renderDaily(days);
    renderAccuracy(accuracy);
    const latestOk = analyses.find((a) => a.status === "ok" && a.result);
    if (latestOk?.id !== latestPrediction?.id || latestOk?.actions?.length !== latestPrediction?.actions?.length) renderPrediction(latestOk);
    renderLog(analyses);
  } catch (err) {
    $("warnings").replaceChildren(el("div", { class: "banner" }, `Could not load data: ${err.message}`));
  }
  // Poll quickly while a prediction or history import is running.
  const busy = status?.analysis_running || status?.history_import?.running;
  refreshTimer = setTimeout(refresh, busy ? 5000 : 60000);
}

$("range").addEventListener("change", refresh);

// Power chart: its own range (6 h … 7 days, remembered in this browser). The past part comes
// from the readings, the predicted load is shown as far ahead as the range looks back.
try { const saved = localStorage.getItem("batteryai-power-range"); if (saved) $("powerRange").value = saved; } catch (e) {}
async function refreshPower(pageHours = null, pageRows = null, pagePredicted = null) {
  const h = Number($("powerRange").value) || 48;
  try {
    const same = pageHours === h && pageRows;
    const [rows, predicted] = same ? [pageRows, pagePredicted]
      : await Promise.all([api(`api/readings?hours=${h}`), api(`api/predicted_load?hours=${h}`)]);
    const now = Date.now() / 1000;
    renderPower(rows.filter((r) => r.ts >= now - h * 3600), (predicted || []).filter((p) => p.ts >= now - h * 3600 && p.ts <= now + h * 3600));
  } catch (err) {
    /* the next refresh tries again */
  }
}
$("powerRange").addEventListener("change", () => {
  try { localStorage.setItem("batteryai-power-range", $("powerRange").value); } catch (e) {}
  refreshPower();
});
$("analyze").addEventListener("click", async () => {
  $("analyze").disabled = true;
  $("analyze").textContent = "Predicting…";
  const res = await api("api/analyze", { method: "POST" }).catch((err) => ({ error: err.message }));
  if (res.error) alert(res.error);
  setTimeout(refresh, 500);
});

// Charts read their colours from CSS variables, so rebuild them when the theme changes.
function rebuildCharts() {
  Object.values(charts).forEach((c) => c?.destroy());
  for (const key of Object.keys(charts)) delete charts[key];
  latestPrediction = null;
  refresh();
  if (location.hash === "#economy") refreshEconomy();
}
window.matchMedia("(prefers-color-scheme: dark)").addEventListener("change", rebuildCharts);

// Model selection (header and Settings) ------------------------------------------

let modelsPromise = null;
function loadModels(force = false) {
  if (!modelsPromise || force) modelsPromise = api("api/models").catch(() => ({ models: [], current: null }));
  return modelsPromise;
}

function fillModelSelect(select, models, current, short = false) {
  const label = (m) => (!m.display_name || m.display_name === m.id ? m.id : short ? m.display_name : `${m.display_name} (${m.id})`);
  select.replaceChildren(...models.map((m) => el("option", { value: m.id, title: m.id }, label(m))));
  if (current) select.value = current;
}

// Header: one dropdown for the engine and, for Claude and ChatGPT, the model.
function fillEngineSelect(data) {
  const select = $("modelSelect");
  const claude = el("optgroup", { label: "Claude (cloud)" }, ...data.models.map((m) => el("option", { value: `claude:${m.id}`, title: m.id }, m.display_name || m.id)));
  const local = el("optgroup", { label: "Local (inside the add-on)" },
    el("option", { value: "local_fast" }, "Local fast (light CPU)"),
    el("option", { value: "local_llm" }, "Local LLM (heavy CPU)"));
  const claudeCode = el("optgroup", { label: "Claude via Claude Code (subscription)" }, ...data.models.map((m) => el("option", { value: `claude_code:${m.id}`, title: m.id }, m.display_name || m.id)));
  const openai = el("optgroup", { label: "ChatGPT (OpenAI cloud)" }, ...(data.openai_models || []).map((m) => el("option", { value: `openai:${m.id}`, title: m.id }, m.id)));
  select.replaceChildren(claude, claudeCode, openai, local);
  select.value = data.engine === "claude" ? `claude:${data.current}`
    : data.engine === "claude_code" ? `claude_code:${data.current}`
      : data.engine === "openai" ? `openai:${data.openai_current}` : data.engine;
}

async function initModelSelect(force = false) {
  fillEngineSelect(await loadModels(force));
}

$("modelSelect").addEventListener("change", async (e) => {
  const select = e.target;
  select.disabled = true;
  const resp = await fetch("api/settings", {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(select.value.startsWith("claude:")
      ? { prediction_engine: "claude", claude_model: select.value.slice(7) }
      : select.value.startsWith("claude_code:")
        ? { prediction_engine: "claude_code", claude_model: select.value.slice(12) }
      : select.value.startsWith("openai:")
        ? { prediction_engine: "openai", openai_model: select.value.slice(7) }
        : { prediction_engine: select.value }),
  }).catch(() => null);
  select.disabled = false;
  if (!resp?.ok) alert("Could not change the prediction engine.");
  const saved = resp?.ok ? await resp.json() : null;
  if (saved) {
    const settingsEngine = document.querySelector('#settingsForm select[name="prediction_engine"]');
    const settingsModel = document.querySelector('#settingsForm select[name="claude_model"]');
    if (settingsEngine) { settingsEngine.value = saved.prediction_engine; settingsEngine.dispatchEvent(new Event("change")); }
    if (settingsModel) settingsModel.value = saved.claude_model;
    const settingsOpenai = document.querySelector('#settingsForm select[name="openai_model"]');
    if (settingsOpenai) settingsOpenai.value = saved.openai_model;
  }
  initModelSelect(true);
  refresh();
});
initModelSelect();

// Theme switch: auto (follow the system) -> light -> dark ------------------------

const THEMES = ["auto", "light", "dark"];
const THEME_LABELS = { auto: "◐ Auto", light: "☀ Light", dark: "☾ Dark" };

function currentTheme() {
  try {
    const saved = localStorage.getItem("batteryai-theme");
    return THEMES.includes(saved) ? saved : "auto";
  } catch (e) {
    return "auto";
  }
}

function applyTheme(theme) {
  if (theme === "auto") delete document.documentElement.dataset.theme;
  else document.documentElement.dataset.theme = theme;
  $("themeToggle").textContent = THEME_LABELS[theme];
  $("themeToggle").title = `Theme: ${theme}. Click to switch.`;
}

$("themeToggle").addEventListener("click", () => {
  const next = THEMES[(THEMES.indexOf(currentTheme()) + 1) % THEMES.length];
  try { localStorage.setItem("batteryai-theme", next); } catch (e) {}
  applyTheme(next);
  rebuildCharts();
});
applyTheme(currentTheme());

// Tabs ---------------------------------------------------------------------------

const OTHER_TABS = ["#settings", "#economy", "#economy-bill", "#batteries", "#batteries-control", "#logs"];

function showTab() {
  const tab = OTHER_TABS.includes(location.hash) ? location.hash.slice(1).split("-")[0] : "dashboard";
  const sub = location.hash === "#economy-bill" ? "bill" : "overview";
  $("view-dashboard").hidden = tab !== "dashboard";
  $("view-economy").hidden = tab !== "economy";
  $("view-settings").hidden = tab !== "settings";
  $("view-logs").hidden = tab !== "logs";
  $("view-batteries").hidden = tab !== "batteries";
  $("dashActions").hidden = tab !== "dashboard";
  document.querySelectorAll(".tabs a[data-tab]").forEach((a) => {
    a.classList.toggle("active", a.dataset.tab === tab);
    a.setAttribute("aria-selected", a.dataset.tab === tab);
  });
  // Charts created while the dashboard was hidden have no size yet.
  if (tab === "dashboard" || tab === "economy") requestAnimationFrame(() => Object.values(charts).forEach((c) => c?.resize()));
  $("economyOverview").hidden = sub !== "overview";
  $("economyBill").hidden = sub !== "bill";
  document.querySelectorAll(".subtabs a").forEach((a) => {
    a.classList.toggle("active", a.dataset.sub === sub);
    a.setAttribute("aria-selected", a.dataset.sub === sub);
  });
  if (tab === "economy" && sub === "bill") refreshBill();
  else if (tab === "economy") {
    refreshEconomy();
    refreshMonths();
  }
  if (tab === "logs") {
    refreshStorage();
    refreshLogs(true);
  }
  const bsub = location.hash === "#batteries-control" ? "control" : "overview";
  $("bmsOverview").hidden = bsub !== "overview";
  $("bmsControl").hidden = bsub !== "control";
  document.querySelectorAll("[data-bsub]").forEach((a) => {
    a.classList.toggle("active", a.dataset.bsub === bsub);
    a.setAttribute("aria-selected", a.dataset.bsub === bsub);
  });
  if (tab === "batteries" && bsub === "overview") refreshBatteries();
  if (tab === "batteries" && bsub === "control") refreshBmsControl();
  window.dispatchEvent(new CustomEvent("batteryai:tab", { detail: tab }));
}
window.addEventListener("hashchange", () => {
  showTab();
  if (!OTHER_TABS.includes(location.hash)) refresh();
});

showTab();
refresh();
