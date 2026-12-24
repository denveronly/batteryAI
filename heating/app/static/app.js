"use strict";
const $ = (id) => document.getElementById(id);
// All text goes through textContent, so names from Home Assistant cannot inject markup.
function el(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else if (key === "list") node.setAttribute("list", value);
    else node[key] = value;
  }
  node.append(...children.filter((c) => c != null));
  return node;
}
const num = (v, unit, digits = 1) => v == null ? "нет данных" : `${Number(v).toFixed(digits).replace(/\.0$/, "")}${unit}`;
const KINDS = { water_floor: "Водяной пол", ac: "Кондиционер", floor: "Электрический пол", heater: "Обогреватель" };
const chip = (text, tone = "") => el("span", { className: `chip ${tone}`, textContent: text });

function line(title, want, now, reason) {
  return el("div", { className: "line" }, el("span", { textContent: title }),
    chip(want.text, want.on ? "on" : ""),
    now == null ? null : el("span", { className: "muted", textContent: `сейчас ${now}` }),
    el("span", { className: "muted", textContent: reason }));
}
const real = (value) => value == null ? "неизвестно" : value ? "работает" : "не работает";

function renderPlan(p) {
  const box = $("plan");
  if (!p) { box.replaceChildren(el("p", { className: "muted", textContent: "Первый расчёт ещё идёт." })); return; }
  const tile = (name, value, note) => el("div", { className: "card" }, el("span", { className: "muted", textContent: name }),
    el("b", { textContent: value }), el("span", { className: "muted", textContent: note || "" }));
  const grid = { on: num(p.grid_kw, " кВт"), off: "Света нет", unknown: "Неизвестно" }[p.grid];
  const phases = Object.entries(p.phases).filter(([, v]) => v != null).map(([k, v]) => `${k.toUpperCase()} ${v.toFixed(1)}`).join(", ");
  const out = [
    ...p.warnings.map((w) => el("div", { className: "warning", textContent: w })),
    el("div", { className: "tiles" },
      tile("Из сети", grid, p.limit_kw ? `лимит ${p.limit_kw} кВт, запас ${p.margin_kw}` : phases || "лимит не задан"),
      tile("Было бы по плану", p.planned_kw == null ? "—" : num(p.planned_kw, " кВт"), "насос считается по максимуму"),
      tile("Тариф", p.night ? "Ночной" : "Дневной"),
      tile("На улице", num(p.outdoor, "°")),
      tile("Тепловой насос", p.short ? "Не хватает" : "Справляется", p.short_reason),
      tile("Батарея", num(p.soc, "%", 0))),
  ];
  const sources = el("div", { className: "card" }, el("h2", { textContent: "Источники тепла" }));
  if (p.heat_pump) sources.append(line("Тепловой насос",
    { text: { on: "работает", eco: "экономный режим", off: "выключить" }[p.heat_pump.want], on: p.heat_pump.want !== "off" },
    real(p.heat_pump.running) + (p.heat_pump.kw == null ? "" : `, ${num(p.heat_pump.kw, " кВт")}`), p.heat_pump.reason));
  if (p.boiler) sources.append(line("Котёл",
    { text: p.boiler.stages ? `ступеней ${p.boiler.stages} из ${p.boiler.of}` : "выключен", on: p.boiler.stages > 0 },
    real(p.boiler.running), p.boiler.reason));
  if (p.heat_pump || p.boiler) out.push(sources);
  for (const r of p.rooms) {
    const right = el("div");
    if (r.thermostat) right.append(line(r.thermostat.shared.length ? `Термостат, общий: ${r.thermostat.shared.join(", ")}` : "Термостат",
      { text: r.thermostat.want == null ? "не трогаем" : `${r.thermostat.want}°`, on: r.demand },
      r.thermostat.setpoint == null ? null : `${r.thermostat.setpoint}°`, r.thermostat.reason));
    for (const d of r.devices) right.append(line(KINDS[d.kind], { text: (d.want ? "включить" : "выключить") + (d.setpoint == null ? "" : `, ${d.setpoint}°`), on: d.want },
      real(d.running), `${d.reason} · ${d.entity}`));
    out.push(el("div", { className: `card room${r.critical ? " critical" : ""}` },
      el("div", {}, el("h2", { textContent: `${r.priority}. ${r.name}` }),
        el("div", { className: "temp", textContent: num(r.temperature, "°") }),
        el("div", { className: "muted", textContent: `цель ${r.goal}°, минимум ${r.minimum}°${r.note ? `, ${r.note}` : ""}` })), right));
  }
  if (!p.rooms.length) out.push(el("div", { className: "card" }, el("p", { textContent: "Комнат пока нет. Добавьте их в настройках." })));
  box.replaceChildren(...out);
}

function renderLog(rows) {
  const list = el("div", { className: "card log" });
  for (const r of rows) list.append(
    el("span", { className: "muted", textContent: new Date(r.ts * 1000).toLocaleString("ru", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" }) }),
    el("span", {}, el("b", { textContent: `${r.what}: ${r.decision}` }), el("span", { className: "muted", textContent: `, ${r.reason}` })));
  $("log").replaceChildren(rows.length ? list : el("p", { className: "muted", textContent: "Решений пока не было." }));
}

function showError(text) { $("error").hidden = !text; $("error").textContent = text || ""; }
async function refresh() {
  try {
    const data = await (await fetch("api/status")).json();
    showError(data.error); renderPlan(data.plan); renderLog(data.log);
  } catch { showError("Панель не получает данные от аддона."); }
}

// --- Settings: `form` is edited in place and sent whole.
let form = null;
const E = "entity";
const GENERAL = [
  ["Тариф", "tariff", [["night", "Ночной тариф"], ["night_price", "Цена ночью"], ["day_price", "Цена днём"]]],
  ["Сеть и батарея", "grid", [["power", "Потребление от сети", E], ["limit_kw", "Лимит, кВт"], ["margin_kw", "Запас до лимита, кВт"],
    ["phase_a", "Фаза A", E], ["phase_b", "Фаза B", E], ["phase_c", "Фаза C (можно пусто)", E], ["phase_limit_kw", "Лимит на фазу, кВт"],
    ["status", "Есть ли сеть (on/off)", E], ["soc", "Заряд батареи", E]]],
  ["Тепловой насос", "heat_pump", [["switch", "Включение", E], ["power", "Мощность", E], ["max_kw", "Максимум, кВт"],
    ["outlet", "Температура подачи", E], ["setpoint", "Уставка подачи", E], ["lag", "Не хватает, если подача ниже уставки на, °"], ["lag_min", "и это длится дольше, мин"]]],
  ["Электрокотёл", "boiler", [["switches", "Выключатели, через запятую", E], ["power", "Мощность", E], ["stage_kw", "Одна ступень, кВт"], ["stages", "Ступеней"], ["night_below", "Ночью помогает ниже, °"]]],
  ["Правила", null, [["outdoor", "Датчики улицы, через запятую", E], ["frost_below", "Мороз: насоса не хватает ниже, °"],
    ["rooms_at_once", "Термостатов греть сразу в мороз"], ["hysteresis", "Гистерезис, °"], ["sensor_max_age_min", "Датчик устарел через, мин"],
    ["min_switch_min", "Не переключать чаще, мин"], ["outage_soc_eco", "Без света: экономия ниже, %"], ["outage_soc_off", "Без света: выключить ниже, %"]]],
];
const EXTRA = [["on_below", "Включать при, °"], ["off_above", "Выключать при, °"], ["outdoor_max", "Только если на улице не теплее, °"],
  ["set_day", "Уставка днём, °"], ["set_night", "Уставка ночью, °"], ["set_cold", "Уставка в холодную ночь, °"], ["cold_below", "Холодная ночь: не теплее, °"]];
function field(target, key, title, kind) {
  const value = target[key];
  const input = el("input", { value: Array.isArray(value) ? value.join(", ") : value ?? "",
    oninput: (e) => { target[key] = e.target.value; } });
  if (kind === E) input.setAttribute("list", "entities");
  return el("label", { className: Array.isArray(value) ? "wide" : "" }, title, input);
}
function choice(target, key, title, options) {
  const select = el("select", { onchange: (e) => { target[key] = e.target.value; } },
    ...Object.entries(options).map(([value, textContent]) => el("option", { value, textContent })));
  select.value = target[key];
  return el("label", {}, title, select);
}
function renderSettings() {
  const parts = GENERAL.map(([title, group, fields]) => el("fieldset", {}, el("legend", { textContent: title }),
    el("div", { className: "fields" }, ...fields.map(([key, name, kind]) => field(group ? form[group] : form, key, name, kind)))));
  form.rooms.forEach((room, index) => {
    const box = el("fieldset", {}, el("legend", { textContent: room.name || "Новая комната" }), el("div", { className: "fields" },
      field(room, "name", "Название"), field(room, "priority", "Приоритет, 1 = первая"), field(room, "target", "Цель, °"),
      field(room, "minimum", "Минимум, °"), field(room, "night_boost", "Ночью теплее на, °"), field(room, "thermostat", "Термостат отопления", E),
      field(room, "sensors", "Датчики температуры, через запятую", E)));
    room.devices.forEach((device, i) => box.append(el("div", { className: "device fields" },
      choice(device, "kind", "Устройство", KINDS), field(device, "entity", "Чем включается", E), field(device, "kw", "Мощность, кВт"),
      field(device, "power", "Счётчик мощности", E), choice(device, "phase", "Фаза", { "": "не знаю", a: "A", b: "B", c: "C" }),
      field(device, "window", "Часы работы, пусто = ночной тариф"), ...EXTRA.map(([key, title]) => field(device, key, title)),
      el("div", { className: "actions" }, el("button", { type: "button", textContent: "Убрать устройство", onclick: () => { room.devices.splice(i, 1); renderSettings(); } })))));
    box.append(el("div", { className: "actions" },
      el("button", { type: "button", textContent: "Добавить устройство", onclick: () => { room.devices.push({ entity: "", kind: "heater", kw: 1, power: "", phase: "", window: "", ...Object.fromEntries(EXTRA.map(([key]) => [key, null])) }); renderSettings(); } }),
      el("button", { type: "button", textContent: "Убрать комнату", onclick: () => { form.rooms.splice(index, 1); renderSettings(); } })));
    parts.push(box);
  });
  const note = el("span", { className: "muted" });
  parts.push(el("div", { className: "actions" },
    el("button", { type: "button", textContent: "Добавить комнату", onclick: () => {
      form.rooms.push({ name: "", priority: form.rooms.length + 1, target: 21, minimum: 18, night_boost: 0, sensors: [], thermostat: "", devices: [] }); renderSettings(); } }),
    el("button", { type: "button", textContent: "Скачать файл настроек", onclick: download }),
    el("label", {}, "Загрузить из файла", el("input", { type: "file", accept: ".json", onchange: upload }))));
  parts.push(el("div", { className: "actions save" }, el("button", { type: "button", className: "primary", textContent: "Сохранить", onclick: () => save(note) }), note));
  $("settings").replaceChildren(...parts);
}
async function save(note) {
  note.textContent = "Сохраняю…";
  try {
    const response = await fetch("api/settings", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(form) });
    const data = await response.json();
    if (!response.ok) { note.textContent = data.error; return; }
    form = data.settings; renderSettings();
    $("settings").querySelector(".save span").textContent = "Сохранено";
    refresh();
  } catch { note.textContent = "Не удалось сохранить, попробуйте ещё раз."; }
}
function download() {
  const link = el("a", { href: URL.createObjectURL(new Blob([JSON.stringify(form, null, 1)], { type: "application/json" })), download: "heating-settings.json" });
  link.click(); URL.revokeObjectURL(link.href);
}
async function upload(event) {
  // Checked and completed by the add-on, so the form is always built from valid settings.
  const status = () => $("settings").querySelector(".save span");
  const previous = form;
  try { form = JSON.parse(await event.target.files[0].text()); } catch { status().textContent = "Это не файл настроек."; return; }
  await save(status());
  if (status().textContent !== "Сохранено") form = previous;
}
async function openSettings() {
  const data = await (await fetch("api/settings")).json();
  form = data.settings;
  $("entities").replaceChildren(...data.entities.map((e) => el("option", { value: e.id, label: `${e.name} (${e.state})` })));
  renderSettings();
}
document.querySelectorAll("nav button").forEach((button) => button.addEventListener("click", () => {
  document.querySelectorAll("nav button").forEach((b) => b.classList.toggle("on", b === button));
  for (const id of ["plan", "log", "settings"]) $(id).hidden = id !== button.dataset.tab;
  if (button.dataset.tab === "settings") openSettings().catch(() => showError("Настройки не загрузились."));
}));
refresh();
setInterval(refresh, 30000);
