"use strict";
const $ = (id) => document.getElementById(id);
// All text goes through textContent, so names from Home Assistant cannot inject markup.
function el(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (key.startsWith("on")) node.addEventListener(key.slice(2), value); else node[key] = value;
  }
  node.append(...children.flat().filter((c) => c != null && c !== false));
  return node;
}
function svg(tag, attributes = {}, ...children) {
  const node = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [key, value] of Object.entries(attributes)) node.setAttribute(key, value);
  node.append(...children);
  return node;
}
const ICONS = {
  thermostat: "M12 3a2 2 0 0 0-2 2v8.5a4 4 0 1 0 4 0V5a2 2 0 0 0-2-2zM12 9v7",
  water_floor: "M3 18h18M6 14c1.5-1.5-1.5-3 0-4.5S4.5 6.5 6 5M12 14c1.5-1.5-1.5-3 0-4.5S10.5 6.5 12 5M18 14c1.5-1.5-1.5-3 0-4.5S16.5 6.5 18 5",
  floor: "M3 9h18v10H3zM6 12h12M6 16h12",
  ac: "M3 5h18v7H3zM6 9h12M8 15v3M12 15v5M16 15v3",
  heater: "M5 5h14v13H5zM9 8v7M12 8v7M15 8v7M7 18v2M17 18v2",
  pump: "M4 5h16v14H4zM12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8zM12 12l2.5-2.5M7 19v2M17 19v2",
  boiler: "M12 3c3 4 5 6 5 10a5 5 0 0 1-10 0c0-2 1-3 2-4 .5 1.5 1 2 2 2 1-2 .5-5 1-8z",
  out: "M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8zM12 2v3M12 19v3M2 12h3M19 12h3M5 5l2 2M17 17l2 2M19 5l-2 2M7 17l-2 2",
  tariff: "M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18zM12 7v5l3 2",
  battery: "M4 8h14v9H4zM18 11h2v3h-2M8 11v3M11 11v3",
};
const icon = (name) => svg("svg", { viewBox: "0 0 24 24", class: "icon", "aria-hidden": "true" }, svg("path", { d: ICONS[name] }));
const KINDS = { water_floor: "Водяной пол", ac: "Кондиционер", floor: "Электрический пол", heater: "Обогреватель" };
const SHORT = { water_floor: "Водяной пол", ac: "Кондиционер", floor: "Эл. пол", heater: "Обогреватель" };
const deg = (v) => v == null ? "—" : `${Number(v).toFixed(1).replace(/\.0$/, "").replace("-", "−")}°`;
const kw = (v) => v == null ? "нет данных" : `${Number(v).toFixed(1)} кВт`;
let data = null, form = null, entities = new Map(), openRoom = null;

// --- Home
function fact(name, title, value, note, hot) {
  return el("div", { className: `fact${hot ? " hot" : ""}` }, icon(name),
    el("div", {}, el("span", { className: "muted small", textContent: title }), el("b", { textContent: value }),
      note && el("span", { className: "muted small", textContent: note })));
}
function system(p) {
  const limit = p.limit_kw, top = limit || Math.max(p.grid_kw || 0, p.planned_kw || 0, 10);
  const share = (v) => `${Math.min(100, Math.max(0, v / top * 100))}%`;
  const bar = el("div", { className: "bar" });
  if (p.grid_kw != null) { const fill = el("i"); fill.style.width = share(p.grid_kw); bar.append(fill); }
  if (p.planned_kw != null) { const mark = el("u", { title: "По плану" }); mark.style.left = `min(${share(p.planned_kw)}, calc(100% - 3px))`; bar.append(mark); }
  const pump = p.heat_pump, boiler = p.boiler;
  const now = (running) => running == null ? "нет связи" : running ? "сейчас работает" : "сейчас выключен";
  return el("div", { className: "panel system" },
    el("div", { className: "power" }, el("span", { className: "muted small", textContent: "Берём из сети" }), el("br"),
      el("b", { textContent: p.grid === "off" ? "Света нет" : kw(p.grid_kw) }), bar,
      el("span", { className: "muted small", textContent: (limit ? `Лимит ${limit} кВт. ` : "Лимит не задан. ")
        + (p.planned_kw == null ? "План по мощности появится, когда заработает счётчик." : `По плану было бы до ${kw(p.planned_kw)} (оранжевая метка).`) })),
    el("div", { className: "facts" },
      fact("out", "На улице", deg(p.outdoor)),
      fact("tariff", "Тариф", p.night ? "Ночной" : "Дневной"),
      fact("battery", "Батарея", p.soc == null ? "нет данных" : `${Math.round(p.soc)}%`),
      pump && fact("pump", "Тепловой насос", { on: "Работать", eco: "Экономить", off: "Выключить" }[pump.want],
        `${capital(now(pump.running))}${pump.kw == null ? "" : `, ${kw(pump.kw)}`}. ${p.short ? `Не хватает: ${p.short_reason}` : pump.reason}`, pump.want !== "off"),
      boiler && fact("boiler", "Электрокотёл", boiler.stages ? `Ступеней: ${boiler.stages} из ${boiler.of}` : "Не нужен",
        `${capital(now(boiler.running))}. ${capital(boiler.reason)}`, boiler.stages > 0)));
}
function spark(points) {
  if (!points || points.length < 3) return null;
  const values = points.map((p) => p[1]), low = Math.min(...values) - 0.3, high = Math.max(...values) + 0.3;
  const from = points[0][0], span = points.at(-1)[0] - from || 1;
  const d = points.map(([t, v], i) => `${i ? "L" : "M"}${((t - from) / span * 100).toFixed(1)} ${(30 - (v - low) / (high - low) * 28).toFixed(1)}`).join("");
  return svg("svg", { viewBox: "0 0 100 32", preserveAspectRatio: "none", class: "spark", "aria-hidden": "true" }, svg("path", { d }));
}
const queued = (r) => r.thermostat && r.thermostat.reason.startsWith("ждёт");
const thermostatHeats = (r) => r.demand && r.thermostat && r.thermostat.want != null && !queued(r);
const heats = (r) => thermostatHeats(r) || r.devices.some((d) => d.want);
const capital = (text) => text.charAt(0).toUpperCase() + text.slice(1);
function status(room) {
  if (room.temperature == null) return "Нет температуры, комнату не трогаем";
  if (!heats(room) && room.demand && !queued(room)) return `Прохладнее цели, не греем: ${room.devices.length ? room.devices[0].reason : "нечем"}`;
  if (room.critical) return "Холоднее минимума, греем без очереди";
  if (!room.demand) return "Тепло, цель достигнута";
  if (queued(room)) return "Ждёт очереди, держим минимум";
  return "Греем до цели";
}
function tile(r) {
  const low = Math.min(r.minimum, r.temperature ?? r.minimum) - 1, high = Math.max(r.goal, r.temperature ?? r.goal) + 1;
  const at = (v) => `${(v - low) / (high - low) * 100}%`;
  const scale = el("div", { className: "scale" });
  if (r.temperature != null) { const fill = el("i", { className: r.demand ? "" : "warm" }); fill.style.width = at(r.temperature); scale.append(fill); }
  for (const value of [r.minimum, r.goal]) { const mark = el("u"); mark.style.left = at(value); scale.append(mark); }
  return el("button", { type: "button", className: `room${heats(r) ? " heating" : ""}${r.critical ? " critical" : ""}`, onclick: () => showRoom(r.name) },
    el("span", { className: "top" }, el("h3", { textContent: r.name }), el("span", { className: "muted small", textContent: `очередь ${r.priority}` })),
    el("span", { className: "top" }, el("span", { className: "big", textContent: deg(r.temperature) }), el("span", { className: "muted", textContent: `цель ${deg(r.goal)}` })),
    el("span", {}, scale, el("span", { className: "muted small", textContent: `${status(r)}${r.note ? ` (${r.note})` : ""}` })),
    el("span", { className: "devices" },
      r.thermostat && el("span", { className: `device${thermostatHeats(r) ? " on" : ""}` }, icon("thermostat"), r.thermostat.want == null ? "не трогаем" : deg(r.thermostat.want)),
      r.devices.map((d) => el("span", { className: `device${d.want ? " on" : ""}`, title: d.reason }, icon(d.kind), SHORT[d.kind]))),
    spark(data.history[r.name]));
}
function renderHome() {
  const p = data.plan;
  if (!p) { $("home").replaceChildren(el("p", { className: "muted", textContent: "Первый расчёт ещё идёт." })); return; }
  const floors = new Map();
  for (const r of p.rooms) floors.set(r.floor, [...(floors.get(r.floor) || []), r]);
  const order = [...floors.keys()].sort((a, b) => b.localeCompare(a, "ru", { numeric: true }));  // upper floors on top
  $("home").replaceChildren(
    ...p.warnings.map((w) => el("div", { className: "warning", textContent: w })), system(p),
    ...order.flatMap((floor) => [el("h2", { textContent: floor || "Комнаты" }), el("div", { className: "rooms" }, floors.get(floor).map(tile))]),
    p.rooms.length ? el("p", { className: "muted small", textContent: "Оранжевым отмечено то, что аддон включил бы сейчас. Нажмите на комнату, чтобы увидеть причины и поменять настройки." })
      : el("div", { className: "panel" }, el("p", { textContent: "Комнат пока нет." }), el("button", { type: "button", className: "primary", textContent: "Добавить комнату", onclick: () => showRoom(null) })));
}

// --- Forms. Edited objects are changed in place and sent whole.
const E = "entity";
const known = (id) => entities.get(id);
function hint(value) {
  const ids = String(value || "").split(/[\s,]+/).filter(Boolean);
  const missing = ids.filter((id) => !known(id));
  const note = el("small", { className: missing.length ? "bad" : "" });
  note.textContent = missing.length ? `Нет в Home Assistant: ${missing.join(", ")}`
    : ids.map((id) => `${known(id).name || id}: ${known(id).state}`).join("; ");
  return note;
}
function field(target, key, title, kind) {
  const value = target[key], text = Array.isArray(value) ? value.join(", ") : value ?? "";
  let note = kind === E ? hint(text) : null;
  const input = el("input", { value: text, oninput: (e) => {
    target[key] = e.target.value;
    if (note) { const next = hint(e.target.value); note.replaceWith(next); note = next; }
  } });
  if (kind === E) input.setAttribute("list", "entities"); else if (kind !== "text") input.inputMode = "decimal";
  return el("label", { className: Array.isArray(value) ? "wide" : "" }, title, input, note);
}
function choice(target, key, title, options) {
  const select = el("select", { onchange: (e) => { target[key] = e.target.value; } },
    Object.entries(options).map(([value, textContent]) => el("option", { value, textContent })));
  select.value = target[key];
  return el("label", {}, title, select);
}
async function loadSettings() {
  const response = await fetch("api/settings");
  if (!response.ok) throw new Error();
  const body = await response.json();
  form = body.settings;
  entities = new Map(body.entities.map((e) => [e.id, e]));
  $("entities").replaceChildren(...body.entities.map((e) => el("option", { value: e.id, label: `${e.name} (${e.state})` })));
}
async function save(settings, note) {
  note.textContent = "Сохраняю…";
  try {
    const response = await fetch("api/settings", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(settings) });
    const body = await response.json();
    if (!response.ok) { note.textContent = body.error; return false; }
    form = body.settings;
    await refresh();
    return true;
  } catch { note.textContent = "Не удалось сохранить, попробуйте ещё раз."; return false; }
}

// --- One room
const EXTRA = [["on_below", "Включать при, °"], ["off_above", "Выключать при, °"], ["outdoor_max", "Только если на улице не теплее, °"],
  ["set_day", "Уставка днём, °"], ["set_night", "Уставка ночью, °"], ["set_cold", "Уставка в холодную ночь, °"], ["cold_below", "Холодная ночь: не теплее, °"]];
const newDevice = () => ({ entity: "", kind: "heater", kw: 1, power: "", phase: "", window: "", ...Object.fromEntries(EXTRA.map(([key]) => [key, null])) });
const newRoom = () => ({ name: "", floor: "", priority: form.rooms.length + 1, target: 21, minimum: 18, night_boost: 0, sensors: [], thermostat: "", devices: [] });

function stepper(room, key, title, step, low, high, show) {
  const output = el("output", { textContent: show(room[key]) });
  const move = (by) => () => { room[key] = Math.min(high, Math.max(low, Number(room[key]) + by)); output.textContent = show(room[key]); };
  return el("div", {}, el("span", { className: "muted small", textContent: title }), el("div", { className: "stepper" },
    el("button", { type: "button", textContent: "−", ariaLabel: `${title}: меньше`, onclick: move(-step) }), output,
    el("button", { type: "button", textContent: "+", ariaLabel: `${title}: больше`, onclick: move(step) })));
}
function chart(points, room) {
  if (!points || points.length < 3) return el("p", { className: "muted small", textContent: "График температуры появится примерно через 15 минут работы." });
  const values = [...points.map((p) => p[1]), room.goal, room.minimum];
  const low = Math.floor(Math.min(...values)) - 0.5, high = Math.ceil(Math.max(...values)) + 0.5;
  const W = 700, H = 150, from = points[0][0], span = points.at(-1)[0] - from || 1;
  const x = (t) => 34 + (t - from) / span * (W - 40), y = (v) => 8 + (high - v) / (high - low) * (H - 32);
  const time = (t) => new Date(t * 1000).toLocaleTimeString("ru", { hour: "2-digit", minute: "2-digit" });
  const label = (text, tx, ty, anchor = "start") => { const node = svg("text", { x: tx, y: ty, "text-anchor": anchor }); node.textContent = text; return node; };
  return svg("svg", { viewBox: `0 0 ${W} ${H}`, class: "chart", role: "img", "aria-label": "Температура за сутки" },
    svg("line", { class: "goal", x1: 34, x2: W, y1: y(room.goal), y2: y(room.goal) }), svg("line", { class: "min", x1: 34, x2: W, y1: y(room.minimum), y2: y(room.minimum) }),
    label(deg(room.goal), 0, y(room.goal) + 4), label(deg(room.minimum), 0, y(room.minimum) + 4),
    svg("path", { class: "line", d: points.map(([t, v], i) => `${i ? "L" : "M"}${x(t).toFixed(1)} ${y(v).toFixed(1)}`).join("") }),
    label(time(from), 34, H - 4), label(time(points.at(-1)[0]), W, H - 4, "end"));
}
function decisions(r) {
  const row = (name, on, title, text) => el("div", { className: on ? "on" : "" }, icon(name), el("div", {}, el("b", { textContent: title }), el("br"), el("span", { className: "muted small", textContent: text })));
  const now = (d) => d.running == null ? "нет связи" : d.running ? "сейчас работает" : "сейчас выключен";
  return el("div", { className: "rows" },
    r.thermostat && row("thermostat", thermostatHeats(r), `Термостат${r.thermostat.shared.length ? `, общий: ${r.thermostat.shared.join(", ")}` : ""}: ${r.thermostat.want == null ? "не трогаем" : deg(r.thermostat.want)}`,
      `${capital(r.thermostat.reason)}. Сейчас стоит ${deg(r.thermostat.setpoint)}`),
    r.devices.map((d) => row(d.kind, d.want, `${KINDS[d.kind]}: ${d.want ? "включить" : "выключить"}${d.setpoint == null ? "" : `, ${deg(d.setpoint)}`}`, `${capital(d.reason)}, ${now(d)}`)));
}
async function showRoom(name) {
  const dialog = $("room");
  try { await loadSettings(); } catch { showError("Настройки не загрузились."); return; }
  const draft = structuredClone(form);
  let room = draft.rooms.find((r) => r.name === name);
  if (!room) { room = newRoom(); draft.rooms.push(room); }
  openRoom = room;
  const live = data.plan && data.plan.rooms.find((r) => r.name === name);
  const note = el("span", { className: "muted", role: "status" });
  const devices = el("div");
  const drawDevices = () => devices.replaceChildren(...room.devices.map((device, i) => el("fieldset", {}, el("legend", { textContent: KINDS[device.kind] }),
    el("div", { className: "fields" }, choice(device, "kind", "Что это", KINDS), field(device, "entity", "Чем включается", E), field(device, "kw", "Мощность, кВт")),
    el("details", {}, el("summary", { textContent: "Часы, пороги и уставки" }), el("div", { className: "fields" },
      field(device, "window", "Часы работы, пусто = ночной тариф", "text"), EXTRA.map(([key, title]) => field(device, key, title)),
      field(device, "power", "Счётчик мощности", E), choice(device, "phase", "Фаза", { "": "не знаю", a: "A", b: "B", c: "C" }))),
    el("button", { type: "button", textContent: "Убрать устройство", onclick: () => { room.devices.splice(i, 1); drawDevices(); } }))),
    el("button", { type: "button", textContent: "Добавить устройство", onclick: () => { room.devices.push(newDevice()); drawDevices(); } }));
  drawDevices();
  const remove = el("button", { type: "button", textContent: "Удалить комнату", onclick: async () => {
    if (remove.textContent !== "Точно удалить?") { remove.textContent = "Точно удалить?"; return; }
    draft.rooms.splice(draft.rooms.indexOf(room), 1);
    if (await save(draft, note)) dialog.close();
  } });
  const sheet = el("div", { className: "sheet" },
    el("div", { className: "top" }, el("h3", { textContent: name || "Новая комната" }), el("button", { type: "button", textContent: "Закрыть", onclick: () => dialog.close() })),
    live && el("div", {}, el("span", { className: "big", textContent: deg(live.temperature) }), " ", el("span", { className: "muted", textContent: status(live) })),
    live && chart(data.history[name], live), live && decisions(live),
    el("div", { className: "steppers" }, stepper(room, "target", "Цель", 0.5, 5, 35, deg), stepper(room, "minimum", "Минимум", 0.5, 5, 35, deg),
      stepper(room, "priority", "Очередь, 1 = первая", 1, 1, 99, String)),
    el("details", { open: !name }, el("summary", { textContent: "Датчики, термостат и устройства" }),
      el("div", { className: "fields" }, field(room, "name", "Название", "text"), field(room, "floor", "Этаж", "text"), field(room, "night_boost", "Ночью теплее на, °"),
        field(room, "thermostat", "Термостат отопления", E), field(room, "sensors", "Датчики температуры, через запятую", E)),
      el("h2", { textContent: "Устройства" }), devices),
    el("div", { className: "actions save" }, el("button", { type: "button", className: "primary", textContent: "Сохранить", onclick: async () => { if (await save(draft, note)) dialog.close(); } }),
      name && remove, note));
  dialog.replaceChildren(sheet);
  dialog.showModal();
}

// --- Settings of the whole house
const GENERAL = [
  ["Тариф", "tariff", [["night", "Ночной тариф", "text"], ["night_price", "Цена ночью"], ["day_price", "Цена днём"]]],
  ["Сеть и батарея", "grid", [["limit_kw", "Лимит, кВт"], ["margin_kw", "Запас до лимита, кВт"], ["phase_limit_kw", "Лимит на фазу, кВт"], ["power", "Потребление от сети", E],
    ["phase_a", "Фаза A", E], ["phase_b", "Фаза B", E], ["phase_c", "Фаза C (можно пусто)", E], ["status", "Есть ли сеть (on/off)", E], ["soc", "Заряд батареи", E]]],
  ["Тепловой насос", "heat_pump", [["switch", "Включение", E], ["power", "Мощность", E], ["max_kw", "Максимум, кВт"],
    ["outlet", "Температура подачи", E], ["setpoint", "Уставка подачи", E], ["lag", "Не хватает, если подача ниже уставки на, °"], ["lag_min", "и это длится дольше, мин"]]],
  ["Электрокотёл", "boiler", [["switches", "Выключатели, через запятую", E], ["power", "Мощность", E], ["stage_kw", "Одна ступень, кВт"], ["stages", "Ступеней"], ["night_below", "Ночью помогает ниже, °"]]],
  ["Правила", null, [["outdoor", "Датчики улицы, через запятую", E], ["frost_below", "Мороз: насоса не хватает ниже, °"],
    ["rooms_at_once", "Термостатов греть сразу в мороз"], ["hysteresis", "Гистерезис, °"], ["sensor_max_age_min", "Датчик устарел через, мин"],
    ["min_switch_min", "Не переключать чаще, мин"], ["outage_soc_eco", "Без света: экономия ниже, %"], ["outage_soc_off", "Без света: выключить ниже, %"]]],
];
function renderSettings(message = "") {
  const note = el("span", { className: "muted", role: "status", textContent: message });
  $("settings").replaceChildren(
    el("fieldset", {}, el("legend", { textContent: "Комнаты" }), el("div", { className: "actions" },
      form.rooms.map((r) => el("button", { type: "button", textContent: `${r.priority}. ${r.name}`, onclick: () => showRoom(r.name) })),
      el("button", { type: "button", className: "primary", textContent: "Добавить комнату", onclick: () => showRoom(null) }))),
    ...GENERAL.map(([title, group, fields]) => el("fieldset", {}, el("legend", { textContent: title }),
      el("div", { className: "fields" }, fields.map(([key, name, kind]) => field(group ? form[group] : form, key, name, kind))))),
    el("fieldset", {}, el("legend", { textContent: "Копия настроек" }), el("div", { className: "actions" },
      el("button", { type: "button", textContent: "Скачать файл", onclick: download }),
      el("label", {}, "Загрузить из файла", el("input", { type: "file", accept: ".json", onchange: (e) => upload(e, note) })))),
    el("div", { className: "actions save" }, el("button", { type: "button", className: "primary", textContent: "Сохранить",
      onclick: async () => { if (await save(form, note)) renderSettings("Сохранено"); } }), note));
}
function download() {
  const link = el("a", { href: URL.createObjectURL(new Blob([JSON.stringify(form, null, 1)], { type: "application/json" })), download: "heating-settings.json" });
  link.click(); URL.revokeObjectURL(link.href);
}
async function upload(event, note) {
  let loaded;
  try { loaded = JSON.parse(await event.target.files[0].text()); } catch { note.textContent = "Это не файл настроек."; return; }
  if (await save(loaded, note)) renderSettings("Загружено");
}

// --- Log, refresh, tabs
function renderLog() {
  const when = (ts) => new Date(ts * 1000).toLocaleString("ru", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" });
  $("log").replaceChildren(data.log.length ? el("div", { className: "panel log" }, data.log.flatMap((r) => [
    el("span", { className: "muted", textContent: when(r.ts) }),
    el("span", {}, el("b", { textContent: `${r.what}: ${r.decision}` }), el("br"), el("span", { className: "muted small", textContent: r.reason }))]))
    : el("p", { className: "muted", textContent: "Решений пока не было." }));
}
function showError(text) { $("error").hidden = !text; $("error").textContent = text || ""; }
async function refresh() {
  try {
    data = await (await fetch("api/status")).json();
    showError(data.error); renderHome(); renderLog();
  } catch { showError("Панель не получает данные от аддона."); }
}
document.querySelectorAll("nav button").forEach((button) => button.addEventListener("click", async () => {
  document.querySelectorAll("nav button").forEach((b) => b.classList.toggle("on", b === button));
  for (const id of ["home", "log", "settings"]) $(id).hidden = id !== button.dataset.tab;
  if (button.dataset.tab === "settings") try { await loadSettings(); renderSettings(); } catch { showError("Настройки не загрузились."); }
}));
$("room").addEventListener("close", () => { openRoom = null; if (!$("settings").hidden) renderSettings(); });
refresh();
setInterval(() => { if (!openRoom) refresh(); }, 30000);
