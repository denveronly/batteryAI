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
let past = null, hours = 24, picked = null, pastError = "", data = null, form = null, entities = new Map(), openRoom = null;

// --- Home
function fact(name, title, value, note, hot) {
  return el("div", { className: `fact${hot ? " hot" : ""}` }, icon(name),
    el("div", {}, el("span", { className: "muted small", textContent: title }), el("b", { textContent: value }),
      note && el("span", { className: "muted small", textContent: note })));
}
const hoursText = (h) => h == null ? "неизвестно сколько" : h > 48 ? "больше двух суток" : lasting(h * 3600);
const at = (iso) => { const d = new Date(iso); return d.toLocaleString("ru", d.toDateString() === new Date().toDateString() ? { hour: "2-digit", minute: "2-digit" } : { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }); };
function batteryNote(p) {
  const w = p.power;
  if (p.grid === "off") return `Отдаёт ${kw(w.power_kw == null ? null : Math.abs(w.power_kw))}`;
  return [w.charging && `Заряжается, ${kw(w.power_kw)}${w.full_in_h ? `, полная через ${hoursText(w.full_in_h)}` : ""}`,
    w.late && "Не успевает до отключения", w.hours != null && `Без света протянем ${hoursText(w.hours)}`, w.next && `Отключение ${at(w.next)}`].filter(Boolean).join(". ");
}
// Who is at home: the add-on's own switches.
function presence(p) {
  const items = [...p.rooms.filter((r) => r.presence).map((r) => [r.name, r.name, r.occupied]), p.banya && ["", "Баня", p.banya.occupied]].filter(Boolean);
  if (!items.length) return null;
  return el("div", { className: "panel presence" }, el("span", { className: "muted", textContent: "Есть люди:" }), items.map(([name, title, on]) =>
    el("button", { type: "button", className: `toggle${on ? " on" : ""}`, role: "switch", ariaChecked: String(on), onclick: async (event) => {
      event.currentTarget.disabled = true;
      try {
        const response = await fetch("api/presence", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name, occupied: !on }) });
        if (!response.ok) throw new Error();
        await refresh();
      } catch { await refresh(); showError("Переключатель не сработал, попробуйте ещё раз."); }
    } }, el("i"), title)));
}
const STEPS = ["Всё греем", "Насос экономит", "Только главные комнаты", "Насос остановлен"];
function outage(p) {
  if (p.grid !== "off") return null;
  const w = p.power;
  return el("div", { className: "panel outage-card" }, el("div", { className: "top" }, el("h3", { textContent: "Света нет" }),
    el("b", { textContent: w.returns ? `${w.why ? "Свет задерживается, ждём" : "Ждём"} ${w.why ? "до" : "в"} ${at(w.returns)}` : "Когда вернётся, неизвестно" })),
    el("p", { textContent: w.hours == null ? "Чтобы считать, сколько протянем, укажите ёмкость батареи в настройках."
      : `В этом режиме батареи хватит на ${hoursText(w.hours)}, а нужно ${hoursText(w.need_h)}${w.why ? ` (${w.why})` : ""}.` }),
    el("ol", { className: "steps" }, STEPS.map((text, i) => el("li", { className: i === w.level ? "on" : "" }, text,
      w.hours_by_level[i] != null && el("span", { className: "muted small", textContent: hoursText(w.hours_by_level[i]) })))));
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
      fact("battery", "Батарея", p.soc == null ? "нет данных" : `${Math.round(p.soc)}%`, batteryNote(p)),
      pump && fact("pump", "Тепловой насос", { on: "Работать", eco: "Экономить", off: "Выключить" }[pump.want],
        `${capital(now(pump.running))}${pump.kw == null ? "" : `, ${kw(pump.kw)}`}. ${p.short ? `Не хватает: ${p.short_reason}` : capital(pump.reason)}`, pump.want !== "off"),
      boiler && fact("boiler", "Электрокотёл", boiler.kw ? `Ступень ${boiler.stages.join(" и ")}, ${boiler.kw} кВт` : "Не нужен",
        `${p.grid === "off" ? "Без сети не работает" : boiler.running ? "Реле включено, греет по своему термостату" : "Реле выключено"}. ${capital(boiler.reason)}`, boiler.kw > 0),
      p.banya && fact("water_floor", "Насос бани", p.banya.active ? "Импульсами" : "Выключен",
        `${capital(now(p.banya.running))}. ${capital(p.banya.reason)}`, p.banya.active)));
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
  if (!room.occupied && !heats(room)) return "Никто не живёт, держим минимум";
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
    spark(pointsOf(r.name)));
}
// --- History: temperatures of all rooms and, on the same time axis, when each source ran.
// The layout follows temp-range-card by Martin Weber (github.com/mawmawmawm/temp-range-card).
const LANES = { thermostat: "Отопление", pump: "Тепловой насос", boiler: "Реле котла", ...SHORT };
const historyBox = el("div", { className: "panel history" });
const pointsOf = (name) => ((past && past.rooms.find((r) => r.name === name) || {}).points || []).filter((p) => p[1] != null);
function colorOf(name) {  // by name, so that changing the priority does not repaint the rooms
  const index = past.rooms.map((r) => r.name).sort().indexOf(name);
  return index < 8 ? `var(--s${index + 1})` : "var(--muted)";
}
const clock = (t, day) => new Date(t * 1000).toLocaleString("ru", day ? { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" } : { hour: "2-digit", minute: "2-digit" });
function lasting(seconds) {
  const minutes = Math.max(1, Math.round(seconds / 60)), h = Math.floor(minutes / 60);
  return h ? `${h} ч${minutes % 60 ? ` ${minutes % 60} мин` : ""}` : `${minutes} мин`;
}
async function loadHistory() {
  try {
    const wanted = hours, response = await fetch(`api/history?hours=${wanted}`), body = await response.json();
    if (wanted !== hours) return;
    if (response.ok) { past = body; pastError = ""; } else pastError = body.error;
  } catch { pastError = "История не загрузилась."; }
  renderHome();
}
function pick(name) { picked = picked === name ? null : name; renderHistory(); }
function renderHistory() {
  const range = el("div", { className: "switch", role: "group", ariaLabel: "За какое время" }, [[12, "12 ч"], [24, "Сутки"], [72, "3 дня"]].map(([value, text]) =>
    el("button", { type: "button", className: hours === value ? "on" : "", ariaPressed: String(hours === value), textContent: text,
      onclick: () => { hours = value; renderHistory(); loadHistory(); } })));
  const head = el("div", { className: "top" }, el("h3", { textContent: "Как грелось и что включалось" }), range);
  if (!past || !past.rooms.length) {
    historyBox.replaceChildren(head, el("p", { className: "muted", textContent: pastError || (past ? "Истории пока нет: добавьте комнаты." : "Загружаю историю…") }));
    return;
  }
  const width = Math.max(300, historyBox.clientWidth - 34), narrow = width < 640, left = narrow ? 92 : 150, right = 6;
  const x = (t) => left + (t - past.from) / (past.to - past.from) * (width - left - right);
  const values = past.rooms.flatMap((r) => r.points.map((p) => p[1])).filter((v) => v != null);
  const low = values.length ? Math.floor(Math.min(...values)) : 18, high = Math.max(low + 2, values.length ? Math.ceil(Math.max(...values)) : 24);
  const plot = 210, y = (v) => 10 + (high - v) / (high - low) * (plot - 10);
  const parts = [], text = (string, tx, ty, attributes = {}) => { const node = svg("text", { x: tx, y: ty, ...attributes }); node.textContent = string; return node; };

  // Lanes under the plot; sources that never ran are only named.
  let at = plot + 18;
  const lanes = [], heading = (name, color, idle) => {
    const group = svg("g", { class: `pick${picked && picked !== name ? " dim" : ""}` });
    if (color) group.append(svg("line", { x1: 0, x2: 10, y1: at - 4, y2: at - 4, stroke: color, "stroke-width": 3 }));
    group.append(text(name, color ? 16 : 0, at, { class: "name" }));
    const list = (items) => items.map((l) => LANES[l.kind].toLowerCase()).join(", "), off = idle.filter((l) => l.known), blank = idle.filter((l) => !l.known);
    const line = [off.length && `не включались: ${list(off)}`, blank.length && `нет истории: ${list(blank)}`].filter(Boolean).join("; ");
    if (line) group.append(text(line, narrow ? 16 : left, narrow ? at + 14 : at));
    if (color) { group.addEventListener("click", () => pick(name)); }
    lanes.push(group);
    at += idle.length && narrow ? 30 : 16;
  };
  const draw = (lane, color, name) => {
    const group = svg("g", { class: name && picked && picked !== name ? "dim" : "" });
    group.append(text(LANES[lane.kind], color ? 16 : 0, at + 1), svg("line", { class: "grid", x1: left, x2: width - right, y1: at - 3, y2: at - 3 }));
    for (const [a, b] of lane.runs) {
      const bar = svg("rect", { x: x(a), y: at - 8, width: Math.max(3, x(b) - x(a)), height: 10, rx: 3, fill: color || "var(--muted)" });
      const title = svg("title"); title.textContent = `${LANES[lane.kind]}: ${clock(a, hours > 24)}–${clock(b)}, ${lasting(b - a)}`;
      bar.append(title); group.append(bar);
    }
    lanes.push(group); at += 17;
  };
  const block = (name, color, all) => {
    const active = all.filter((l) => l.runs.length);
    heading(name, color, all.filter((l) => !l.runs.length));
    active.forEach((l) => draw(l, color, color && name));
    at += 8;
  };
  if (past.sources.length) block("Источники", null, past.sources);
  past.rooms.forEach((r) => block(r.name, colorOf(r.name), r.lanes));
  const height = at + 16;

  for (const [a, b] of past.outages) parts.push(svg("rect", { class: "outage", x: x(a), y: 10, width: Math.max(1, x(b) - x(a)), height: height - 28 }));
  const step = high - low > 8 ? 2 : 1;
  for (let v = low; v <= high; v += step) parts.push(svg("line", { class: "grid", x1: left, x2: width - right, y1: y(v), y2: y(v) }), text(`${v}°`, left - 8, y(v) + 4, { "text-anchor": "end" }));
  const every = (hours > 24 ? 12 : hours > 12 ? 4 : 2) * (narrow && hours <= 24 ? 2 : 1), tick = new Date(past.from * 1000);
  tick.setMinutes(0, 0, 0);
  for (tick.setHours(Math.ceil((tick.getHours() + 1) / every) * every); tick / 1000 < past.to; tick.setHours(tick.getHours() + every)) {
    const tx = x(tick / 1000), day = tick.getHours() === 0;
    parts.push(svg("line", { class: "grid", x1: tx, x2: tx, y1: 10, y2: height - 18 }));
    if (tx > left + 14 && tx < width - 18) parts.push(text(day ? tick.toLocaleDateString("ru", { day: "numeric", month: "short" }) : clock(tick / 1000), tx, height - 3, { "text-anchor": "middle", class: day ? "name" : "" }));
  }
  // The picked room is drawn last, on top.
  for (const r of [...past.rooms].sort((a, b) => (a.name === picked) - (b.name === picked))) {
    let d = "", pen = false;
    for (const [t, v] of r.points) { if (v == null) pen = false; else { d += `${pen ? "L" : "M"}${x(t).toFixed(1)} ${y(v).toFixed(1)}`; pen = true; } }
    if (d) parts.push(svg("path", { d, class: `curve${picked && picked !== r.name ? " dim" : ""}`, stroke: colorOf(r.name) }));
  }
  const cross = svg("line", { class: "cross", y1: 10, y2: height - 18, visibility: "hidden" });
  const picture = svg("svg", { width, height, viewBox: `0 0 ${width} ${height}`, role: "img", "aria-label": "Температуры комнат и время работы источников тепла" }, ...parts, ...lanes, cross);
  const tip = el("div", { className: "tip", hidden: true }), frame = el("div", { className: "frame" }, picture, tip);
  picture.addEventListener("pointermove", (event) => {
    const px = event.clientX - picture.getBoundingClientRect().left;
    if (px < left || px > width - right) { tip.hidden = true; cross.setAttribute("visibility", "hidden"); return; }
    const t = past.from + (px - left) / (width - left - right) * (past.to - past.from);
    for (const [key, value] of [["x1", px], ["x2", px], ["visibility", "visible"]]) cross.setAttribute(key, value);
    const running = (all) => all.filter((l) => l.runs.some(([a, b]) => t >= a && t <= b)).map((l) => LANES[l.kind].toLowerCase()).join(", ");
    const sources = running(past.sources);
    tip.replaceChildren(el("b", { textContent: clock(t, true) }), past.outages.some(([a, b]) => t >= a && t <= b) ? el("div", { textContent: "Света нет" }) : "",
      sources && el("div", { className: "small", textContent: capital(sources) }),
      ...past.rooms.filter((r) => !picked || r.name === picked).map((r) => {
        const index = Math.min(r.points.length - 1, Math.floor((t - past.from) / (past.to - past.from) * r.points.length));
        const key = el("i"); key.style.background = colorOf(r.name);
        return el("div", {}, key, el("b", { textContent: deg(r.points[index] && r.points[index][1]) }), ` ${r.name}`, running(r.lanes) && el("span", { className: "muted small", textContent: `: ${running(r.lanes)}` }));
      }));
    tip.hidden = false;
    tip.style.left = `${Math.max(0, px > width / 2 ? px - tip.offsetWidth - 12 : px + 12)}px`;
  });
  picture.addEventListener("pointerleave", () => { tip.hidden = true; cross.setAttribute("visibility", "hidden"); });

  // One scale for all rooms: the range over this time and the reading now.
  const share = (v) => `${(v - low) / (high - low) * 100}%`;
  const rows = past.rooms.map((r) => {
    const list = r.points.map((p) => p[1]).filter((v) => v != null), live = data.plan.rooms.find((l) => l.name === r.name), now = live && live.temperature;
    const min = Math.min(...list), max = Math.max(...list), track = el("span", { className: "track" }), key = el("i", { className: "key" });
    key.style.background = colorOf(r.name);
    if (list.length) { const bar = el("i"); bar.style.left = share(min); bar.style.width = `max(4px, ${(max - min) / (high - low) * 100}%)`; bar.style.background = colorOf(r.name); track.append(bar); }
    if (now != null) { const dot = el("u"); dot.style.left = `clamp(0%, ${share(now)}, 100%)`; track.append(dot); }
    return el("button", { type: "button", className: `span${picked === r.name ? " on" : ""}`, ariaPressed: String(picked === r.name), onclick: () => pick(r.name) },
      key, el("span", { textContent: r.name }), el("span", { className: "muted", textContent: list.length ? deg(min) : "—" }), track, el("span", { className: "muted", textContent: list.length ? deg(max) : "—" }), el("b", { textContent: deg(now) }));
  });
  const chosen = past.rooms.find((r) => r.name === picked), times = chosen && el("div", { className: "times" }, el("b", { textContent: `${chosen.name}: когда грелось` }),
    chosen.lanes.map((l) => el("div", {}, el("span", { textContent: `${LANES[l.kind]}: ` }), el("span", { className: "muted", textContent: l.runs.length
      ? `${lasting(l.runs.reduce((sum, [a, b]) => sum + b - a, 0))} всего. ${l.runs.slice(-12).map(([a, b]) => `${clock(a, hours > 24)}–${past.to - b < 60 ? "сейчас" : clock(b)}`).join(", ")}${l.runs.length > 12 ? ` (последние 12 из ${l.runs.length})` : ""}` : l.known ? "не включалось" : "истории ещё нет" }))));
  historyBox.replaceChildren(head, frame, el("div", { className: "muted small" }, past.outages.length ? "Серый фон: не было света. " : "", "Полосы показывают реальную работу, а не план. Нажмите на комнату, чтобы выделить её."),
    ...rows, times || "", pastError ? el("p", { className: "muted", textContent: pastError }) : "");
}
function renderHome() {
  const p = data.plan;
  if (!p) { $("home").replaceChildren(el("p", { className: "muted", textContent: "Первый расчёт ещё идёт." })); return; }
  const floors = new Map();
  for (const r of p.rooms) floors.set(r.floor, [...(floors.get(r.floor) || []), r]);
  const order = [...floors.keys()].sort((a, b) => b.localeCompare(a, "ru", { numeric: true }));  // upper floors on top
  $("home").replaceChildren(
    ...p.warnings.map((w) => el("div", { className: "warning", textContent: w })), ...[presence(p), outage(p)].filter(Boolean), system(p), ...[recent(), learned()].filter(Boolean), historyBox,
    ...order.flatMap((floor) => [el("h2", { textContent: floor || "Комнаты" }), el("div", { className: "rooms" }, floors.get(floor).map(tile))]), ...homeViews(),
    p.rooms.length ? el("p", { className: "muted small", textContent: "Оранжевым отмечено то, что должно греть по плану. Нажмите на комнату, чтобы увидеть причины и поменять настройки." })
      : el("div", { className: "panel" }, el("p", { textContent: "Комнат пока нет." }), el("button", { type: "button", className: "primary", textContent: "Добавить комнату", onclick: () => showRoom(null) })));
  renderHistory();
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
  if (kind === YES) return flag(target, key, title);
  const value = target[key], text = Array.isArray(value) ? value.join(", ") : value ?? "";
  let note = kind === E ? hint(text) : null;
  const input = el("input", { value: text, oninput: (e) => {
    target[key] = e.target.value;
    if (note) { const next = hint(e.target.value); note.replaceWith(next); note = next; }
  } });
  if (kind === E) input.setAttribute("list", "entities"); else if (kind !== "text") input.inputMode = "decimal";
  return el("label", { className: Array.isArray(value) ? "wide" : "" }, title, input, note);
}
function flag(target, key, title) {
  return choice({ get value() { return String(target[key]); }, set value(v) { target[key] = v === "true"; } }, "value", title, { false: "Нет", true: "Да" });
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
    loadHistory();
    return true;
  } catch { note.textContent = "Не удалось сохранить, попробуйте ещё раз."; return false; }
}

// --- One room
const EXTRA = [["on_below", "Включать при, °"], ["off_above", "Выключать при, °"], ["outdoor_max", "Только если на улице не теплее, °"],
  ["set_day", "Уставка днём, °"], ["set_night", "Уставка ночью, °"], ["set_cold", "Уставка в холодную ночь, °"], ["cold_below", "Холодная ночь: не теплее, °"]];
const newDevice = () => ({ entity: "", kind: "heater", kw: 1, power: "", phase: "", control: true, learn: true, keep: false, window: "", ...Object.fromEntries(EXTRA.map(([key]) => [key, null])) });
const newRoom = () => ({ name: "", floor: "", priority: form.rooms.length + 1, target: 21, minimum: 18, night_boost: 0, primary: false, presence: false, occupied: true, sensors: [], thermostat: "", devices: [] });

function stepper(room, key, title, step, low, high, show) {
  const output = el("output", { textContent: show(room[key]) });
  const move = (by) => () => { room[key] = Math.min(high, Math.max(low, Number(room[key]) + by)); output.textContent = show(room[key]); };
  return el("div", {}, el("span", { className: "muted small", textContent: title }), el("div", { className: "stepper" },
    el("button", { type: "button", textContent: "−", ariaLabel: `${title}: меньше`, onclick: move(-step) }), output,
    el("button", { type: "button", textContent: "+", ariaLabel: `${title}: больше`, onclick: move(step) })));
}
function chart(points, room) {
  if (!points || points.length < 3) return el("p", { className: "muted small", textContent: "Истории температуры за это время нет." });
  const values = [...points.map((p) => p[1]), room.goal, room.minimum];
  const low = Math.floor(Math.min(...values)) - 0.5, high = Math.ceil(Math.max(...values)) + 0.5;
  const W = 700, H = 150, from = points[0][0], span = points.at(-1)[0] - from || 1;
  const x = (t) => 34 + (t - from) / span * (W - 40), y = (v) => 8 + (high - v) / (high - low) * (H - 32);
  const time = (t) => new Date(t * 1000).toLocaleTimeString("ru", { hour: "2-digit", minute: "2-digit" });
  const label = (text, tx, ty, anchor = "start") => { const node = svg("text", { x: tx, y: ty, "text-anchor": anchor }); node.textContent = text; return node; };
  return svg("svg", { viewBox: `0 0 ${W} ${H}`, class: "chart", role: "img", "aria-label": "Температура комнаты за выбранное время" },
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
      flag(device, "control", "Управлять"), flag(device, "learn", "Брать измеренную мощность"), flag(device, "keep", "Без света греть до последнего"), field(device, "power", "Счётчик мощности", E), choice(device, "phase", "Фаза", { "": "не знаю", a: "A", b: "B", c: "C" }))),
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
    live && chart(pointsOf(name), live), live && decisions(live),
    el("div", { className: "steppers" }, stepper(room, "target", "Цель", 0.5, 5, 35, deg), stepper(room, "minimum", "Минимум", 0.5, 5, 35, deg),
      stepper(room, "priority", "Очередь, 1 = первая", 1, 1, 99, String)),
    el("details", { open: !name }, el("summary", { textContent: "Датчики, термостат и устройства" }),
      el("div", { className: "fields" }, field(room, "name", "Название", "text"), field(room, "floor", "Этаж", "text"), field(room, "night_boost", "Ночью теплее на, °"),
        flag(room, "primary", "Главная комната: греть первой"), flag(room, "presence", "Показывать переключатель «есть люди»"),
        field(room, "thermostat", "Термостат отопления", E), field(room, "sensors", "Датчики температуры, через запятую", E)),
      el("h2", { textContent: "Устройства" }), devices),
    el("div", { className: "actions save" }, el("button", { type: "button", className: "primary", textContent: "Сохранить", onclick: async () => { if (await save(draft, note)) dialog.close(); } }),
      name && remove, note));
  dialog.replaceChildren(sheet);
  dialog.showModal();
}

// --- Settings of the whole house
const YES = "yes";
const GENERAL = [
  ["Тариф", "tariff", [["night", "Ночной тариф", "text"], ["night_price", "Цена ночью"], ["day_price", "Цена днём"]]],
  ["Сеть", "grid", [["limit_kw", "Лимит, кВт"], ["margin_kw", "Запас до лимита, кВт"], ["phase_limit_kw", "Лимит на фазу, кВт"], ["power", "Потребление от сети", E],
    ["phase_a", "Фаза A", E], ["phase_b", "Фаза B", E], ["phase_c", "Фаза C (можно пусто)", E], ["status", "Есть ли сеть (on/off)", E], ["soc", "Заряд батареи", E]]],
  ["Тепловой насос", "heat_pump", [["switch", "Включение", E], ["power", "Мощность", E], ["max_kw", "Максимум, кВт"], ["run_kw", "Обычно берёт, кВт"], ["eco_kw", "В экономии берёт, кВт"], ["mode", "Режим насоса", E], ["eco_option", "Название экономного режима", "text"], ["run_option", "Обычный режим, если свой неизвестен", "text"],
    ["outlet", "Температура подачи", E], ["setpoint", "Уставка подачи", E], ["lag", "Не хватает, если подача ниже уставки на, °"], ["lag_min", "и это длится дольше, мин"]]],
  ["Электрокотёл", "boiler", [["switches", "Выключатели, через запятую", E], ["stage_switches", "Выключатели ступеней по порядку", E], ["power", "Мощность", E], ["stages_kw", "Мощность ступеней, кВт, через запятую"], ["night_below", "Подключать ночью, если на улице холоднее, °"], ["need_both", "Нужно и то и другое: холодно и батарея не успевает", YES], ["by_day", "Днём, если комната холоднее минимума", YES]]],
  ["Чем управлять", "control", [["thermostats", "Термостаты", YES], ["heat_pump", "Тепловой насос", YES], ["boiler", "Электрокотёл", YES], ["banya", "Насос бани", YES], ["water", "ТЭН горячей воды", YES],
    ["manual_hours", "Ручные изменения не трогать, ч"]]],
  ["Измерение мощности", "learn", [["apply", "Брать измеренное вместо введённого", YES], ["tests", "Ненадолго включать, чтобы измерить", YES]]],
  ["Батарея", "battery", [["power", "Мощность батареи (плюс = заряд)", E], ["load", "Нагрузка дома через инвертор", E], ["capacity_kwh", "Ёмкость, кВт·ч"],
    ["reserve", "Не разряжать ниже, %"], ["charged", "Считать заряженной от, %"]]],
  ["Отключения", "outage", [["schedule", "Отключение по графику сейчас (on/off)", E], ["returns", "Когда вернётся свет", E], ["next", "Следующее отключение", E],
    ["emergency", "Аварийные отключения (on/off)", E], ["late_hours", "Запас, если свет дадут позже, ч"], ["unknown_hours", "Если время неизвестно, тянуть, ч"]]],
  ["Горячая вода", "water", [["ten", "ТЭН", E], ["temp", "Температура бака", E], ["power", "Мощность ТЭН", E], ["kw", "Берёт, кВт"], ["pv", "Мощность солнечных панелей", E],
    ["inverter", "Нагрузка инвертора, где стоит ТЭН", E], ["inverter_kw", "Включать, если инвертор загружен не больше, кВт"]]],
  ["Баня", "banya", [["pump", "Насос", E], ["below", "Импульсы на морозе ниже, °"], ["on_min", "Включать на, мин"], ["off_min", "Пауза, мин"]]],
  ["Правила", null, [["outdoor", "Датчики улицы, через запятую", E], ["frost_below", "Мороз: насоса не хватает ниже, °"],
    ["rooms_at_once", "Термостатов греть сразу в мороз"], ["hysteresis", "Гистерезис, °"], ["sensor_max_age_min", "Датчик устарел через, мин"],
    ["min_switch_min", "Не переключать чаще, мин"], ["ramp_min", "Обогрев включать по одному, через, мин"], ["outage_soc_eco", "Без света: экономия ниже, %"], ["outage_soc_off", "Без света: выключить ниже, %"]]],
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
  $("log").replaceChildren(el("h2", { textContent: "Действия" }), data.actions.length ? el("div", { className: "panel log" }, actionRows(data.actions)) : el("p", { className: "muted", textContent: "HeatAI ещё ничего не менял." }),
    el("h2", { textContent: "Решения" }), data.log.length ? el("div", { className: "panel log" }, data.log.flatMap((r) => [
    el("span", { className: "muted", textContent: when(r.ts) }),
    el("span", {}, el("b", { textContent: `${r.what}: ${r.decision}` }), el("br"), el("span", { className: "muted small", textContent: r.reason }))]))
    : el("p", { className: "muted", textContent: "Решений пока не было." }));
}
// Display-only screens: live states, a day of history, and the rules in words.
let viewPast = null, openView = null;
const STATES = { on: "включено", off: "выключено", unavailable: "нет связи", unknown: "нет данных", open: "открыто", closed: "закрыто", heat: "обогрев", cool: "охлаждение", auto: "авто", fan_only: "вентиляция" };
const OPENING = new Set(["door", "window", "garage_door", "opening"]);
function viewValue(i) {
  if (i.state == null) return "нет в HA";
  if (OPENING.has(i.class) && ["on", "off"].includes(i.state)) return i.state === "on" ? "открыто" : "закрыто";
  if (i.entity.startsWith("climate.") && i.temperature != null) return `${deg(i.temperature)}${i.target == null ? "" : `, цель ${deg(i.target)}`}, ${STATES[i.state] || i.state}`;
  if (STATES[i.state]) return STATES[i.state];
  const n = Number(i.state);
  if (i.state.trim() !== "" && Number.isFinite(n)) return `${n.toLocaleString("ru", { maximumFractionDigits: 1 })}${i.unit ? ` ${i.unit}` : ""}`;
  const time = /^\d{4}-\d\d-\d\dT/.test(i.state) && new Date(i.state);
  return time ? when(time / 1000) : i.state;
}
function dayBar(runs) {
  const { from, to } = viewPast, bar = el("div", { className: "day" });
  for (const [a, b] of runs) {
    const run = el("i", { title: `${clock(a)}–${to - b < 60 ? "сейчас" : clock(b)}, ${lasting(b - a)}` });
    run.style.left = `${(a - from) / (to - from) * 100}%`; run.style.width = `max(2px, ${(b - a) / (to - from) * 100}%)`;
    bar.append(run);
  }
  return bar;
}
function viewItem(i) {
  const past = viewPast && viewPast.items[i.entity], gone = i.state == null || i.state === "unavailable";
  const line = past && past.points && spark(past.points.filter((p) => p[1] != null));
  const total = past && past.runs && past.runs.reduce((sum, [a, b]) => sum + b - a, 0);
  return el("div", { className: `item${i.state === "on" ? " on" : ""}${gone ? " gone" : ""}` },
    el("div", { className: "top" }, el("span", { textContent: i.name }), el("b", { textContent: viewValue(i) })),
    line, past && past.runs && past.runs.length ? el("div", {}, dayBar(past.runs), el("span", { className: "muted small", textContent: `За сутки ${lasting(total)}, включений: ${past.runs.length}` }))
      : past && past.runs && !gone ? el("span", { className: "muted small", textContent: "За сутки не включалось" }) : null);
}
function viewBody(v) {
  return [v.note && el("p", { className: "muted", textContent: v.note }),
    ...v.groups.flatMap((g) => [g.title && el("h3", { textContent: g.title }), el("div", { className: "items" }, g.items.map(viewItem))]),
    v.rules.length ? el("h3", { textContent: "По времени и условиям" }) : null,
    v.rules.length ? el("div", { className: "log" }, v.rules.flatMap((r) => [el("b", { textContent: r.when }), el("span", { textContent: r.what })])) : null].filter(Boolean);
}
// Hot water: what is decided now, and its settings. The form is kept while the page refreshes.
const waterForm = el("div");
async function openWater() {
  try { await loadSettings(); } catch { showError("Настройки не загрузились."); return; }
  const draft = structuredClone(form), w = draft.water, note = el("span", { className: "muted", role: "status" });
  waterForm.replaceChildren(el("div", { className: "steppers" }, stepper(w, "max", "Греть бак до", 1, 30, 75, deg), stepper(w, "evening_below", "Вечером включать при", 1, 10, 70, deg), stepper(w, "evening_to", "Вечером греть до", 1, 10, 75, deg)),
    el("div", { className: "fields times" }, field(w, "night", "Ночной нагрев, часы", "text"), field(w, "evening", "Вечерний догрев, часы (пусто = не греть)", "text"), field(w, "sun", "От солнца, часы (пусто = не греть)", "text"), field(w, "sun_kw", "От солнца, если панели дают от, кВт"), field(w, "sun_soc", "и батарея заряжена от, %"),
      flag(draft.control, "water", "ТЭНом управляет HeatAI")),
    el("div", { className: "actions" }, el("button", { type: "button", className: "primary", textContent: "Сохранить", onclick: async () => { if (await save(draft, note)) { await openWater(); } } }), note));
}
function waterPanel() {
  const w = data.plan && data.plan.water;
  if (!w) return [];
  return [el("div", { className: "facts" }, fact("water_floor", "Бак", deg(w.temperature), w.want ? `Греем до ${deg(w.goal)}` : ""),
    fact("boiler", "ТЭН", w.want ? "Греть" : "Не греть", `${w.running == null ? "Нет связи" : w.running ? "Сейчас работает" : "Сейчас выключен"}. ${capital(w.reason)}`, w.want)), waterForm];
}
function renderViews() {
  const tabs = data.views.filter((v) => v.place === "tab");
  $("tabs").replaceChildren(...tabs.map((v) => el("button", { type: "button", className: openView === v.title ? "on" : "", textContent: v.title, onclick: () => showTab("view", v.title) })));
  const view = tabs.find((v) => v.title === openView);
  $("view").replaceChildren(...(view ? [el("h2", { textContent: view.title }), el("div", { className: "panel view" }, view.panel === "water" ? waterPanel() : [], viewBody(view))] : []));
}
const homeViews = () => data.views.filter((v) => v.place === "home").flatMap((v) => [el("h2", { textContent: v.title }), el("div", { className: "panel view" }, viewBody(v))]);
async function loadViews() {
  if (!data || !data.views.length) return;
  try { const response = await fetch("api/views"); if (response.ok) { viewPast = await response.json(); renderViews(); renderHome(); } } catch { /* the live states stay */ }
}
// The main switch asks once more before it is turned on.
let sure = 0;
function renderControl() {
  const button = $("control"), on = data.control, asking = !on && Date.now() < sure;
  button.className = `toggle${on ? " on" : ""}`;
  button.ariaChecked = String(on);
  button.querySelector("span").textContent = asking ? "Точно включить управление?" : on ? "HeatAI управляет" : "Только наблюдение";
}
$("control").addEventListener("click", async () => {
  if (!data) return;
  if (!data.control && Date.now() >= sure) { sure = Date.now() + 5000; renderControl(); setTimeout(renderControl, 5100); return; }
  sure = 0;
  try {
    const response = await fetch("api/control", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ enabled: !data.control }) });
    if (!response.ok) throw new Error();
    await refresh();
  } catch { showError("Переключатель не сработал, попробуйте ещё раз."); }
});
const when = (ts) => new Date(ts * 1000).toLocaleString("ru", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" });
const actionRows = (rows) => rows.flatMap((r) => [el("span", { className: "muted", textContent: when(r.ts) }),
  el("span", {}, el("b", { textContent: `${r.what}: ${r.action}` }), " ", el("span", { className: `result${/^(отправлено|выполнено|готово)/.test(r.result) ? "" : " bad"}`, textContent: r.result }),
    el("br"), el("span", { className: "muted small", textContent: capital(r.reason) }))]);
function recent() {
  if (!data.control && !data.actions.length) return null;
  return el("div", { className: "panel recent" }, el("div", { className: "top" }, el("h3", { textContent: "Что сделал HeatAI" }),
    el("button", { type: "button", textContent: "Весь журнал", onclick: () => document.querySelector("[data-tab=log]").click() })),
    data.actions.length ? el("div", { className: "log" }, actionRows(data.actions.slice(0, 8))) : el("p", { className: "muted", textContent: "Пока ничего не менял." }));
}
function learned() {
  if (!data.learned || !data.learned.length) return null;
  const power = (v) => `${v.toLocaleString("ru", { maximumFractionDigits: 2 })} кВт`;
  const state = (d) => d.testing ? "измеряем сейчас" : d.kw == null ? "ещё не измерено" : d.sure ? `измерено, замеров: ${d.count}` : `пока неточно (${power(d.kw)}), замеров: ${d.count}`;
  return el("div", { className: "panel recent" }, el("h3", { textContent: "Сколько что берёт" }),
    el("div", { className: "powers" }, data.learned.map((d) => el("div", {}, el("b", { textContent: power(d.used) }), " ",
      `${d.room}, ${(KINDS[d.kind] || d.kind)}`, el("br"), el("span", { className: "muted small", textContent: state(d) })))));
}
function showError(text) { $("error").hidden = !text; $("error").textContent = text || ""; }
async function refresh() {
  try {
    data = await (await fetch("api/status")).json();
    showError(data.error); renderControl(); renderHome(); renderLog(); renderViews();
  } catch { showError("Панель не получает данные от аддона."); }
}
async function showTab(tab, title = null) {
  openView = title;
  document.querySelectorAll("nav > button").forEach((b) => b.classList.toggle("on", b.dataset.tab === tab));
  for (const id of ["home", "view", "log", "settings"]) $(id).hidden = id !== tab;
  if (data) renderViews();
  if (tab === "view" && data.views.some((v) => v.title === title && v.panel === "water")) openWater();
  if (tab === "settings") try { await loadSettings(); renderSettings(); } catch { showError("Настройки не загрузились."); }
}
document.querySelectorAll("nav > button").forEach((button) => button.addEventListener("click", () => showTab(button.dataset.tab)));
$("room").addEventListener("close", () => { openRoom = null; if (!$("settings").hidden) renderSettings(); });
refresh().then(() => { loadHistory(); loadViews(); });
setInterval(() => { if (!openRoom && !historyBox.matches(":hover")) refresh(); }, 30000);
setInterval(() => { if (!openRoom) { loadHistory(); loadViews(); } }, 300000);
let resizing;
addEventListener("resize", () => { clearTimeout(resizing); resizing = setTimeout(() => { if (data && data.plan) renderHistory(); }, 150); });
