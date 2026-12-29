"use strict";
const $ = (id) => document.getElementById(id);
// All text goes through textContent, so names from Home Assistant cannot inject markup.
const SHOWN = new Set(["textContent", "title", "ariaLabel"]);
function el(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (key.startsWith("on")) node.addEventListener(key.slice(2), value); else node[key] = SHOWN.has(key) ? tr(value) : value;
  }
  node.append(...children.flat().filter((c) => c != null && c !== false).map(tr));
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
  shield: "M12 3l8 3v6c0 5-3.5 8-8 9-4.5-1-8-4-8-9V6zM12 8v5M12 16v.5",
  phase: "M13 2 5 14h6l-1 8 8-12h-6z",
  car: "M4 16v-4l2-5h12l2 5v4zM4 12h16M7 16v2M17 16v2M7.5 14h.5M16 14h.5",
  water_floor: "M3 18h18M6 14c1.5-1.5-1.5-3 0-4.5S4.5 6.5 6 5M12 14c1.5-1.5-1.5-3 0-4.5S10.5 6.5 12 5M18 14c1.5-1.5-1.5-3 0-4.5S16.5 6.5 18 5",
  floor: "M3 9h18v10H3zM6 12h12M6 16h12",
  ac: "M3 5h18v7H3zM6 9h12M8 15v3M12 15v5M16 15v3",
  heater: "M5 5h14v13H5zM9 8v7M12 8v7M15 8v7M7 18v2M17 18v2",
  pump: "M4 5h16v14H4zM12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8zM12 12l2.5-2.5M7 19v2M17 19v2",
  boiler: "M12 3c3 4 5 6 5 10a5 5 0 0 1-10 0c0-2 1-3 2-4 .5 1.5 1 2 2 2 1-2 .5-5 1-8z",
  out: "M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8zM12 2v3M12 19v3M2 12h3M19 12h3M5 5l2 2M17 17l2 2M19 5l-2 2M7 17l-2 2",
  tariff: "M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18zM12 7v5l3 2",
  person: "M12 4a3 3 0 1 0 0 6 3 3 0 0 0 0-6zM5 20c0-4 3-7 7-7s7 3 7 7",
  power: "M13 3 6 13h5l-1 8 7-10h-5z",
  battery: "M4 8h14v9H4zM18 11h2v3h-2M8 11v3M11 11v3",
  // Of rooms and buildings, chosen in the settings
  bed: "M3 5v14M3 16h18M21 19v-5a3 3 0 0 0-3-3h-7.5v5M7 10a1.7 1.7 0 1 0 0 3.4A1.7 1.7 0 0 0 7 10z",
  sofa: "M5.5 10V8a3 3 0 0 1 3-3h7a3 3 0 0 1 3 3v2M3 12a2 2 0 0 1 4 0v2h10v-2a2 2 0 0 1 4 0v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2zM6 18v2M18 18v2",
  lamp: "M8.5 3h7l3.5 8H5zM12 11v9M8 20h8",
  lion: "M12 3.7A3.1 3.1 0 0 1 17.3 5.6A3.1 3.1 0 0 1 20.2 10.6A3.1 3.1 0 0 1 19.2 16.1A3.1 3.1 0 0 1 14.8 19.8A3.1 3.1 0 0 1 9.2 19.8A3.1 3.1 0 0 1 4.8 16.2A3.1 3.1 0 0 1 3.8 10.6A3.1 3.1 0 0 1 6.7 5.6A3.1 3.1 0 0 1 12 3.7zM12 7.2a4.8 4.8 0 1 0 0 9.6 4.8 4.8 0 0 0 0-9.6zM10.2 11v.4M13.8 11v.4M11.3 13.3h1.4L12 14z",
  double: "M5 11V7a2 2 0 0 1 2-2h10a2 2 0 0 1 2 2v4M3 19v-5a3 3 0 0 1 3-3h12a3 3 0 0 1 3 3v5M3 16.5h18M8 11V9h3v2M13 11V9h3v2",
  steam: "M5 12h14l-1.5 8h-11zM8.5 9c1.3-1.3-1.3-2.6 0-3.9s1.3-1.5 0-2.6M15.5 9c1.3-1.3-1.3-2.6 0-3.9s1.3-1.5 0-2.6",
};
const ROOM_ICONS = { "": T`нет`, bed: T`Кровать`, sofa: T`Диван`, lamp: T`Лампа`, lion: T`Лев`, double: T`Двуспальная кровать`, steam: T`Пар` };
const icon = (name) => svg("svg", { viewBox: "0 0 24 24", class: "icon", "aria-hidden": "true" }, svg("path", { d: ICONS[name] }));
const KINDS = { water_floor: T`Водяной пол`, ac: T`Кондиционер`, floor: T`Электрический пол`, heater: T`Обогреватель` };
const SHORT = { water_floor: T`Водяной пол`, ac: T`Кондиционер`, floor: T`Эл. пол`, heater: T`Обогреватель` };
const deg = (v) => v == null ? "—" : `${Number(v).toFixed(1).replace(/\.0$/, "").replace("-", "−")}°`;
const kw = (v) => v == null ? T`нет данных` : T`${Number(v).toFixed(1)} кВт`;
// A room's or a building's own icon before its name.
const iconOf = (name) => data && data.plan && ([...data.plan.rooms, ...data.views.map((v) => ({ name: v.title, icon: v.icon }))].find((r) => r.name === name) || {}).icon || "";
const named = (name, shown = name) => iconOf(name) ? [icon(iconOf(name)), shown] : [shown];
let data = null, form = null, entities = new Map(), openRoom = null;

// --- Home
function fact(name, title, value, note, hot) {
  return el("div", { className: `fact${hot ? " hot" : ""}` }, icon(name),
    el("div", {}, el("span", { className: "muted small", textContent: title }), el("b", { textContent: value }),
      note && el("span", { className: "muted small", textContent: note })));
}
const hoursText = (h) => h == null ? T`неизвестно сколько` : h > 48 ? T`больше двух суток` : lasting(h * 3600);
const at = (iso) => { const d = new Date(iso); return d.toLocaleString(LOCALE, d.toDateString() === new Date().toDateString() ? { hour: "2-digit", minute: "2-digit" } : { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }); };
function batteryNote(p) {
  const w = p.power;
  if (p.grid === "off") return T`Отдаёт ${kw(w.power_kw == null ? null : Math.abs(w.power_kw))}`;
  return [w.charging && T`Заряжается, ${kw(w.power_kw)}${w.full_in_h ? T`, полная через ${hoursText(w.full_in_h)}` : ""}`,
    w.late && T`Не успевает до отключения`, w.hours != null && T`Без света протянем ${hoursText(w.hours)}`, w.next && T`Отключение ${at(w.next)}`].filter(Boolean).join(". ");
}
// "Somebody is here": the add-on's own switch, on the card of its room; "" is the banya.
function presence(name, on, title = T`Есть люди`) {
  return el("span", { className: "presence" }, el("button", { type: "button", className: `toggle${on ? " on" : ""}`, role: "switch", ariaChecked: String(on), onclick: async (event) => {
    event.stopPropagation();  // the card under it opens the room
    event.currentTarget.disabled = true;
    try {
      const response = await fetch("api/presence", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name, occupied: !on }) });
      if (!response.ok) throw new Error();
      await refresh();
    } catch { await refresh(); showError(T`Переключатель не сработал, попробуйте ещё раз.`); }
  } }, el("i"), title));
}
// A card that opens on a click or Enter and may hold a switch of its own, which a button may not.
function card(className, open, ...children) {
  return el("div", { className: `room opens ${className}`, tabIndex: 0, role: "group", onclick: open, onkeydown: (event) => { if (event.key === "Enter" && event.target === event.currentTarget) open(); } }, ...children);
}
const STEPS = [T`Всё греем`, T`Насос экономит`, T`Только главные комнаты`, T`Насос остановлен`];
const back = (w) => !w.returns ? T`Когда вернётся сеть, неизвестно` : w.why ? T`Свет задерживается, ждём до ${at(w.returns)}` : T`Ждём сеть в ${at(w.returns)}`;
// How long the battery lasts with each step of saving.
function steps(w) {
  return [el("p", { textContent: w.hours == null ? T`Чтобы считать, сколько протянем, укажите ёмкость батареи в настройках.`
      : T`В этом режиме батареи хватит на ${hoursText(w.hours)}, а нужно ${hoursText(w.need_h)}${w.why ? ` (${tr(w.why)})` : ""}.` }),
    el("ol", { className: "steps" }, STEPS.map((text, i) => el("li", { className: i === w.level ? "on" : "" }, text,
      w.hours_by_level[i] != null && el("span", { className: "muted small", textContent: hoursText(w.hours_by_level[i]) }))))];
}
// A transmission tower: green with the grid, red and crossed out without it.
function gridState(grid) {
  const tower = "M8 21 11 3h2l3 18M5 8h14M4 13h16M5 8v2M19 8v2M4 13v2M20 13v2M10.3 8l4.3 5M13.7 8l-4.3 5M9.4 13l5.9 6M14.6 13l-5.9 6";
  return el("div", { className: `grid-state ${grid}` }, svg("svg", { viewBox: "0 0 24 24", class: "icon", "aria-hidden": "true" }, svg("path", { d: tower }), ...(grid === "off" ? [svg("path", { d: "M3 3l18 18", class: "crossed" })] : [])),
    el("b", { textContent: { on: "Ongrid", off: "Offgrid" }[grid] || T`Нет данных о сети` }));
}
// The grid limit with its own buttons; several quick presses are sent as one.
let limitWish = null, limitTimer = 0;
function limitControl(limit) {
  if (!limit) return null;
  const value = el("b", { textContent: kw(limitWish ?? limit) });
  const step = (by, name, text) => el("button", { type: "button", ariaLabel: name, title: name, textContent: text, onclick: () => {
    limitWish = Math.min(200, Math.max(1, (limitWish ?? limit) + by));
    value.textContent = kw(limitWish);
    clearTimeout(limitTimer);
    limitTimer = setTimeout(async () => {
      const wish = limitWish;
      let message = "";
      try {
        const response = await fetch("api/limit", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ limit_kw: wish }) });
        if (!response.ok) message = tr((await response.json()).error);
      } catch { message = T`Лимит не сохранился, попробуйте ещё раз.`; }
      if (limitWish === wish) limitWish = null;
      await refresh();
      if (message) showError(message);
    }, 900);
  } });
  return el("div", { className: "limit" }, el("span", { className: "muted small", textContent: T`Лимит сети` }),
    step(-1, T`Уменьшить лимит на 1 кВт`, "−"), value, step(1, T`Увеличить лимит на 1 кВт`, "+"));
}
// The three phases and the car's charger.
function electric() {
  const car = data.car;
  return [...(data.phases || []).map((r) => fact("phase", T`Фаза ${r.name}`, r.volts == null ? T`нет данных` : T`${Math.round(r.volts)} В`,
    [r.amps != null && T`${r.amps.toFixed(1)} А`, r.kw != null && kw(r.kw)].filter(Boolean).join(", "), Boolean(car && car.phase === r.name && r.volts != null && r.volts < car.low_v))),
    car && fact("car", T`Зарядка машины`, car.amps == null ? T`нет связи` : T`${car.amps} А`,
      `${[car.kw != null && kw(car.kw), car.volts > 100 && T`${Math.round(car.volts)} В на зарядке`].filter(Boolean).map((x) => `${x}. `).join("")}${car.ruled ? T`От ${car.min_a} до ${car.max_a} А, фаза ${car.phase} не ниже ${car.low_v} В. ${capital(car.reason)}` : T`HeatAI током не управляет`}`, car.kw > 0.3)];
}
function system(p) {
  const limit = p.limit_kw, top = limit || Math.max(p.grid_kw || 0, p.planned_kw || 0, 10);
  const share = (v) => `${Math.min(100, Math.max(0, v / top * 100))}%`;
  const bar = el("div", { className: "bar" });
  if (p.grid_kw != null) { const fill = el("i"); fill.style.width = share(p.grid_kw); bar.append(fill); }
  if (p.planned_kw != null) { const mark = el("u", { title: T`По плану` }); mark.style.left = `min(${share(p.planned_kw)}, calc(100% - 3px))`; bar.append(mark); }
  const pump = p.heat_pump, boiler = p.boiler, off = p.grid === "off";
  const why = (reason) => off && /^нет света/.test(reason) ? "" : ` ${capital(reason)}`;  // said once, at the top
  const now = (running) => running == null ? T`нет связи` : running ? T`сейчас работает` : T`сейчас выключен`;
  return el("div", { className: `panel system${off ? " off" : ""}` },
    off ? el("div", {}, el("div", { className: "top" }, gridState(p.grid), limitControl(limit)), el("p", {}, el("b", { textContent: back(p.power) })), steps(p.power))
      : el("div", { className: "power" }, el("div", { className: "top" }, gridState(p.grid), limitControl(limit)), el("span", { textContent: T`Берём из сети ${kw(p.grid_kw)}` }), bar,
        el("span", { className: "muted small", textContent: (limit ? "" : T`Лимит не задан. `)
          + (p.planned_kw == null ? T`План по мощности появится, когда заработает счётчик.` : T`По плану было бы до ${kw(p.planned_kw)} (оранжевая метка).`) })),
    el("div", { className: "facts" },
      fact("out", T`На улице`, deg(p.outdoor)),
      fact("tariff", T`Тариф`, p.night ? T`Ночной` : T`Дневной`),
      fact("battery", T`Батарея`, p.soc == null ? T`нет данных` : `${Math.round(p.soc)}%`, batteryNote(p)),
      pump && fact("pump", T`Тепловой насос`, { on: T`Работать`, eco: T`Экономить`, off: T`Выключить` }[pump.want],
        `${capital(now(pump.running))}${pump.kw == null ? "" : `, ${kw(pump.kw)}`}.${p.short ? T` Не хватает: ${p.short_reason}` : why(pump.reason)}`, pump.want !== "off"),
      boiler && fact("boiler", T`Электрокотёл`, boiler.kw ? T`Ступень ${boiler.stages.join(T` и `)}, ${boiler.kw} кВт` : T`Не нужен`,
        `${p.grid === "off" ? T`Без сети не работает` : boiler.running ? T`Реле включено, греет по своему термостату` : T`Реле выключено`}.${why(boiler.reason)}`, boiler.kw > 0),
      p.banya && fact("water_floor", T`Насос бани`, p.banya.active ? T`Импульсами` : T`Выключен`,
        `${capital(now(p.banya.running))}.${why(p.banya.reason)}`, p.banya.active), ...electric()));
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
const capital = (text) => capitalized(tr(text));
function status(room) {
  if (room.temperature == null) return T`Нет температуры, комнату не трогаем`;
  if (!room.occupied && !heats(room)) return T`Никто не живёт, держим минимум`;
  if (!heats(room) && room.demand && !queued(room)) return T`Прохладнее цели, не греем: ${room.devices.length ? room.devices[0].reason : T`нечем`}`;
  if (room.critical) return T`Холоднее минимума, греем без очереди`;
  if (!room.demand) return T`Тепло, цель достигнута`;
  if (queued(room)) return T`Ждёт очереди, держим минимум`;
  return T`Греем до цели`;
}
const chip = ([on, name, text, title]) => el("span", { className: `device${on ? " on" : ""}`, title: title || "" }, icon(name), text);
function tile(r) {
  const low = Math.min(r.minimum, r.temperature ?? r.minimum) - 1, high = Math.max(r.goal, r.temperature ?? r.goal) + 1;
  const at = (v) => `${(v - low) / (high - low) * 100}%`;
  const scale = el("div", { className: "scale" });
  if (r.temperature != null) { const fill = el("i", { className: r.demand ? "" : "warm" }); fill.style.width = at(r.temperature); scale.append(fill); }
  for (const value of [r.minimum, r.goal]) { const mark = el("u"); mark.style.left = at(value); scale.append(mark); }
  return card(`${heats(r) ? "heating" : ""}${r.critical ? " critical" : ""}`, () => showRoom(r.name),
    el("span", { className: "top" }, el("h3", {}, named(r.name)), el("span", { className: "muted small", textContent: T`очередь ${r.priority}` })),
    el("span", { className: "top" }, el("span", { className: "big", textContent: deg(r.temperature) }), el("span", { className: "muted", textContent: T`цель ${deg(r.goal)}` })),
    el("span", {}, scale, el("span", { className: "muted small", textContent: `${status(r)}${r.note ? ` (${tr(r.note)})` : ""}` })),
    el("span", { className: "devices" }, [  // what heats now comes first
      r.thermostat && [thermostatHeats(r), "thermostat", r.thermostat.want == null ? T`не трогаем` : deg(r.thermostat.want), r.thermostat.reason],
      ...r.devices.map((d) => [d.want, d.kind, SHORT[d.kind], d.reason])].filter(Boolean).sort((a, b) => Boolean(b[0]) - Boolean(a[0])).map(chip)),
    r.presence && presence(r.name, r.occupied));
}
// --- History: temperatures of all rooms and, on the same time axis, when each source ran.
// The layout follows temp-range-card by Martin Weber (github.com/mawmawmawm/temp-range-card).
const LANES = { speed1: T`Скорость 1`, speed2: T`Скорость 2`, speed3: T`Скорость 3`, run: T`Работа`, turbo: "Turbo", thermostat: T`Отопление`, pump: T`Тепловой насос`, boiler: T`Электрокотёл Tenko`, wood: T`Дровяной котёл`, ...SHORT };
const LEVELS = [[T`ждёт`, "var(--idle)"], ["ECO", "var(--ok)"], ["Normal", "var(--yellow)"], ["Boost", "var(--error)"]];
const whole = (v) => v == null ? "—" : String(Math.round(v));
const makeHistory = (own) => ({ box: el("div", { className: "panel history" }), past: null, hours: 24, picked: null, error: "", ...own });
const heating = makeHistory({
  path: "api/history", title: T`Как грелось и что включалось`, show: deg, unit: "°", empty: T`Истории пока нет: добавьте комнаты.`,
  now: (name) => { const room = data.plan.rooms.find((r) => r.name === name); return room && room.temperature; },
  // By name, so that changing the priority does not repaint the rooms.
  order: (rooms) => rooms.map((r) => r.name).sort(), // The banya has its switch here only while no building card shows it.
  extra: () => data.plan.banya && !data.views.some((v) => v.place === "building" && v.panel === "banya") ? presence("", data.plan.banya.occupied, T`Есть люди в бане`) : null, redraw: () => renderHome(),
});
const air = makeHistory({
  path: "api/fans", title: T`Когда что работало`, show: whole, unit: "", empty: T`Истории пока нет.`, now: () => null,
  order: (rooms) => rooms.map((r) => r.name), extra: () => null, redraw: () => renderViews(),
});
const pointsOf = (name) => ((heating.past && heating.past.rooms.find((r) => r.name === name) || {}).points || []).filter((p) => p[1] != null);
function colorOf(h, name) {
  const index = h.order(h.past.rooms).indexOf(name);
  return index < 8 ? `var(--s${index + 1})` : "var(--muted)";
}
const clock = (t, day) => new Date(t * 1000).toLocaleString(LOCALE, day ? { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" } : { hour: "2-digit", minute: "2-digit" });
function lasting(seconds) {
  const minutes = Math.max(1, Math.round(seconds / 60)), h = Math.floor(minutes / 60);
  return h ? T`${h} ч${minutes % 60 ? T` ${minutes % 60} мин` : ""}` : T`${minutes} мин`;
}
async function loadHistory(h = heating) {
  try {
    const wanted = h.hours, response = await fetch(`${h.path}?hours=${wanted}`), body = await response.json();
    if (wanted !== h.hours) return;
    if (response.ok) { h.past = body; h.error = ""; } else h.error = body.error;
  } catch { h.error = T`История не загрузилась.`; }
  h.redraw();
}
function renderHistory(h = heating) {
  const { past, hours, picked, box, show } = h;
  const pick = (name) => { h.picked = h.picked === name ? null : name; renderHistory(h); };
  const range = el("div", { className: "switch", role: "group", ariaLabel: T`За какое время` }, [[12, T`12 ч`], [24, T`Сутки`], [72, T`3 дня`]].map(([value, text]) =>
    el("button", { type: "button", className: hours === value ? "on" : "", ariaPressed: String(hours === value), textContent: text,
      onclick: () => { h.hours = value; renderHistory(h); loadHistory(h); } })));
  const head = el("div", { className: "top" }, el("h3", { textContent: h.title }), range);
  if (!past || !past.rooms.length) {
    box.replaceChildren(head, el("p", { className: "muted", textContent: h.error || (past ? h.empty : T`Загружаю историю…`) }), h.extra() || "");
    return;
  }
  const inner = getComputedStyle(box), width = Math.max(300, Math.floor(box.clientWidth - parseFloat(inner.paddingLeft) - parseFloat(inner.paddingRight))), narrow = width < 640, wide = width > 1250, left = narrow ? 92 : 150, right = 6;
  const x = (t) => left + (t - past.from) / (past.to - past.from) * (width - left - right);
  const values = past.rooms.flatMap((r) => r.points.map((p) => p[1])).filter((v) => v != null);
  const spread = values.length ? Math.max(...values) - Math.min(...values) : 0, step = [1, 2, 5, 10, 20, 50, 100, 200, 500].find((v) => spread / v <= 8) || 1000;
  const low = values.length ? Math.floor(Math.min(...values) / step) * step : 18, high = Math.max(low + 2 * step, values.length ? Math.ceil(Math.max(...values) / step) * step : 24);
  const plot = values.length ? (wide ? 270 : 210) : 10, y = (v) => 10 + (high - v) / (high - low) * (plot - 10);
  const parts = [], text = (string, tx, ty, attributes = {}) => { const node = svg("text", { x: tx, y: ty, ...attributes }); node.textContent = tr(string); return node; };

  // Lanes under the plot; what never ran keeps its own empty lane.
  let at = plot + 18;
  const lanes = [], heading = (name, color) => {
    const group = svg("g", { class: `pick${picked && picked !== name ? " dim" : ""}` });
    const own = color && iconOf(name);
    if (own) group.append(svg("svg", { x: 0, y: at - 12, width: 15, height: 15, viewBox: "0 0 24 24", class: "mark", stroke: color }, svg("path", { d: ICONS[own] })));
    else if (color) group.append(svg("line", { x1: 0, x2: 10, y1: at - 4, y2: at - 4, stroke: color, "stroke-width": 3 }));
    group.append(text(name, own ? 19 : color ? 16 : 0, at, { class: "name" }));
    if (color) { group.addEventListener("click", () => pick(name)); }
    lanes.push(group);
    at += 16;
  };
  const draw = (lane, color, name) => {
    const group = svg("g", { class: name && picked && picked !== name ? "dim" : "" });
    group.append(text(LANES[lane.kind], color ? 16 : 0, at + 1), svg("line", { class: "grid", x1: left, x2: width - right, y1: at - 3, y2: at - 3 }));
    // The heat pump is coloured by its power; where that is unknown the plain bar shows.
    const pieces = [...lane.runs.map(([a, b]) => [a, b, color || "var(--muted)", LANES[lane.kind]]), ...(lane.levels || []).map(([a, b, level]) => [a, b, LEVELS[level][1], `${LANES[lane.kind]}, ${LEVELS[level][0]}`])];
    for (const [i, [a, b, fill, what]] of pieces.entries()) {
      const bar = svg("rect", { x: x(a), y: at - 8, width: Math.max(i < lane.runs.length ? 3 : 1, x(b) - x(a)), height: 10, rx: lane.levels ? 0 : 3, fill });
      const title = svg("title"); title.textContent = `${what}: ${clock(a, hours > 24)}–${clock(b)}, ${lasting(b - a)}`;
      bar.append(title); group.append(bar);
    }
    if (!lane.known || lane.gone) group.append(text(lane.known ? T`нет связи` : T`истории ещё нет`, left + 6, at + 1, { class: "idle" }));
    lanes.push(group); at += 17;
  };
  const block = (name, color, all) => {
    heading(name, color);
    [...all].sort((a, b) => Boolean(b.runs.length) - Boolean(a.runs.length)).forEach((l) => draw(l, color, color && name));
    at += 8;
  };
  if (past.sources.length) block(T`Источники`, null, past.sources);
  past.rooms.filter((r) => r.lanes.length).forEach((r) => block(r.name, colorOf(h, r.name), r.lanes));
  const height = at + 16;

  for (const [a, b] of past.outages) parts.push(svg("rect", { class: "outage", x: x(a), y: 10, width: Math.max(1, x(b) - x(a)), height: height - 28 }));
  if (values.length) for (let v = low; v <= high; v += step) parts.push(svg("line", { class: "grid", x1: left, x2: width - right, y1: y(v), y2: y(v) }), text(`${v}${h.unit}`, left - 8, y(v) + 4, { "text-anchor": "end" }));
  const every = (hours > 24 ? 12 : hours > 12 ? 4 : 2) * (narrow && hours <= 24 ? 2 : 1) / (wide ? 2 : 1), tick = new Date(past.from * 1000);
  tick.setMinutes(0, 0, 0);
  for (tick.setHours(Math.ceil((tick.getHours() + 1) / every) * every); tick / 1000 < past.to; tick.setHours(tick.getHours() + every)) {
    const tx = x(tick / 1000), day = tick.getHours() === 0;
    parts.push(svg("line", { class: "grid", x1: tx, x2: tx, y1: 10, y2: height - 18 }));
    if (tx > left + 14 && tx < width - 18) parts.push(text(day ? tick.toLocaleDateString(LOCALE, { day: "numeric", month: "short" }) : clock(tick / 1000), tx, height - 3, { "text-anchor": "middle", class: day ? "name" : "" }));
  }
  // The picked room is drawn last, on top.
  for (const r of [...past.rooms].sort((a, b) => (a.name === picked) - (b.name === picked))) {
    let d = "", pen = false;
    for (const [t, v] of r.points) { if (v == null) pen = false; else { d += `${pen ? "L" : "M"}${x(t).toFixed(1)} ${y(v).toFixed(1)}`; pen = true; } }
    if (d) parts.push(svg("path", { d, class: `curve${picked && picked !== r.name ? " dim" : ""}`, stroke: colorOf(h, r.name) }));
  }
  const cross = svg("line", { class: "cross", y1: 10, y2: height - 18, visibility: "hidden" });
  const picture = svg("svg", { width, height, viewBox: `0 0 ${width} ${height}`, role: "img", "aria-label": h.title }, ...parts, ...lanes, cross);
  const tip = el("div", { className: "tip", hidden: true }), frame = el("div", { className: "frame" }, picture, tip);
  picture.addEventListener("pointermove", (event) => {
    const px = event.clientX - picture.getBoundingClientRect().left;
    if (px < left || px > width - right) { tip.hidden = true; cross.setAttribute("visibility", "hidden"); return; }
    const t = past.from + (px - left) / (width - left - right) * (past.to - past.from);
    for (const [key, value] of [["x1", px], ["x2", px], ["visibility", "visible"]]) cross.setAttribute(key, value);
    const running = (all) => all.filter((l) => l.runs.some(([a, b]) => t >= a && t <= b)).map((l) => LANES[l.kind].toLowerCase()).join(", ");
    const sources = running(past.sources);
    tip.replaceChildren(el("b", { textContent: clock(t, true) }), past.outages.some(([a, b]) => t >= a && t <= b) ? el("div", { textContent: T`Света нет` }) : "",
      sources && el("div", { className: "small", textContent: capital(sources) }),
      ...past.rooms.filter((r) => !picked || r.name === picked).map((r) => {
        const index = Math.min(r.points.length - 1, Math.floor((t - past.from) / (past.to - past.from) * r.points.length));
        const key = el("i"); key.style.background = colorOf(h, r.name);
        return el("div", {}, key, r.points.length ? el("b", { textContent: show(r.points[index] && r.points[index][1]) }) : "", ` ${r.name}`, running(r.lanes) && el("span", { className: "muted small", textContent: `: ${running(r.lanes)}` }));
      }));
    tip.hidden = false;
    tip.style.left = `${Math.max(0, px > width / 2 ? px - tip.offsetWidth - 12 : px + 12)}px`;
  });
  picture.addEventListener("pointerleave", () => { tip.hidden = true; cross.setAttribute("visibility", "hidden"); });

  // One scale for all rooms: the range over this time and the reading now.
  const share = (v) => `${(v - low) / (high - low) * 100}%`;
  const rows = past.rooms.filter((r) => r.points.length || h === heating).map((r) => {
    const list = r.points.map((p) => p[1]).filter((v) => v != null), now = h.now(r.name);
    const min = Math.min(...list), max = Math.max(...list), track = el("span", { className: "track" }), own = iconOf(r.name), key = own ? icon(own) : el("i", { className: "key" });
    key.style[own ? "color" : "background"] = colorOf(h, r.name);
    if (list.length) { const bar = el("i"); bar.style.left = share(min); bar.style.width = `max(4px, ${(max - min) / (high - low) * 100}%)`; bar.style.background = colorOf(h, r.name); track.append(bar); }
    if (now != null) { const dot = el("u"); dot.style.left = `clamp(0%, ${share(now)}, 100%)`; track.append(dot); }
    return el("button", { type: "button", className: `span${picked === r.name ? " on" : ""}`, ariaPressed: String(picked === r.name), onclick: () => pick(r.name) },
      key, el("span", { textContent: r.name }), el("span", { className: "muted", textContent: list.length ? show(min) : "—" }), track, el("span", { className: "muted", textContent: list.length ? show(max) : "—" }), el("b", { textContent: now == null && h !== heating ? "" : show(now) }));
  });
  const chosen = past.rooms.find((r) => r.name === picked), times = chosen && el("div", { className: "times" }, el("b", { textContent: h === heating ? T`${chosen.name}: когда грелось` : T`${chosen.name}: когда работало` }),
    chosen.lanes.map((l) => el("div", {}, el("span", { textContent: `${LANES[l.kind]}: ` }), el("span", { className: "muted", textContent: l.runs.length
      ? T`${lasting(l.runs.reduce((sum, [a, b]) => sum + b - a, 0))} всего. ${l.runs.slice(-12).map(([a, b]) => `${clock(a, hours > 24)}–${past.to - b < 60 ? T`сейчас` : clock(b)}`).join(", ")}${l.runs.length > 12 ? T` (последние 12 из ${l.runs.length})` : ""}` : !l.known ? T`истории ещё нет` : l.gone ? T`нет связи` : T`не включалось` }))));
  const pumps = past.sources.some((l) => l.levels && l.levels.length) && el("div", { className: "muted small legend" }, T`Тепловой насос:`, LEVELS.map(([name, color]) => { const key = el("i"); key.style.background = color; return el("span", {}, key, name); }));
  box.replaceChildren(head, frame, pumps || "", el("div", { className: "muted small" }, past.outages.length ? T`Серый фон: не было света. ` : "", h === heating ? T`Полосы показывают реальную работу, а не план. Нажмите на комнату, чтобы выделить её.` : T`Нажмите на название, чтобы выделить его.`),
    ...rows, h.extra() || "", times || "", h.error ? el("p", { className: "muted", textContent: h.error }) : "");
}
// On a wide screen small floors stand side by side, each as wide as its number of cards asks.
function group(title, rooms) {
  const box = el("section", {}, title, rooms);
  box.style.setProperty("--cards", rooms.children.length);
  return box;
}
function renderHome() {
  const p = data.plan;
  if (!p) { $("home").replaceChildren(el("p", { className: "muted", textContent: T`Первый расчёт ещё идёт.` })); return; }
  const floors = new Map();
  for (const r of p.rooms) floors.set(r.floor, [...(floors.get(r.floor) || []), r]);
  const order = [...floors.keys()].sort((a, b) => b.localeCompare(a, "ru", { numeric: true }));  // upper floors on top
  $("home").replaceChildren(
    ...p.warnings.map((w) => el("div", { className: "warning", textContent: w })), heating.box, learned() || "", system(p), recent() || "",
    el("div", { className: "floors" }, order.map((floor) => group(el("h2", { textContent: floor || T`Комнаты` }), el("div", { className: "rooms" }, floors.get(floor).map(tile)))), buildings(p).length ? group(...buildings(p)) : ""), ...homeViews(),
    p.rooms.length ? el("p", { className: "muted small", textContent: T`Оранжевым отмечено то, что должно греть по плану. Нажмите на комнату, чтобы увидеть причины и поменять настройки.` })
      : el("div", { className: "panel" }, el("p", { textContent: T`Комнат пока нет.` }), el("button", { type: "button", className: "primary", textContent: T`Добавить комнату`, onclick: async () => { await showTab("settings"); addRoom(); renderSettings(); } })));
  renderHistory();
}

// --- Forms. Edited objects are changed in place and sent whole.
const E = "entity";
const known = (id) => entities.get(id);
function hint(value) {
  const ids = String(value || "").split(/[\s,]+/).filter(Boolean);
  const missing = ids.filter((id) => !known(id));
  const note = el("small", { className: missing.length ? "bad" : "" });
  note.textContent = missing.length ? T`Нет в Home Assistant: ${missing.join(", ")}`
    : ids.map((id) => `${known(id).name || id}: ${known(id).state}`).join("; ");
  return note;
}
function field(target, key, title, kind, empty = "") {
  if (kind === YES) return flag(target, key, title);
  const value = target[key], text = Array.isArray(value) ? value.join(", ") : value ?? "";
  let note = kind === E ? hint(text) : null;
  const input = el("input", { value: text, placeholder: empty, oninput: (e) => {
    target[key] = e.target.value;
    if (note) { const next = hint(e.target.value); note.replaceWith(next); note = next; }
  } });
  if (kind === E) input.setAttribute("list", "entities"); else if (kind !== "text") input.inputMode = "decimal";
  return el("label", { className: Array.isArray(value) ? "wide" : "" }, title, input, note);
}
function flag(target, key, title) {
  return choice({ get value() { return String(target[key]); }, set value(v) { target[key] = v === "true"; } }, "value", title, { false: T`Нет`, true: T`Да` });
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
  note.textContent = T`Сохраняю…`;
  try {
    const response = await fetch("api/settings", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(settings) });
    const body = await response.json();
    if (!response.ok) { note.textContent = tr(body.error); return false; }
    form = body.settings;
    await refresh();
    loadHistory();
    return true;
  } catch { note.textContent = T`Не удалось сохранить, попробуйте ещё раз.`; return false; }
}

// --- One room
const EXTRA = {
  set_night: [T`Ночь, °`, "", T`Сколько держит пол ночью, когда комнате нужно тепло`],
  set_cold: [T`Холодная ночь, °`, T`как обычной ночью`, T`То же в холодную ночь`],
  set_day: [T`День, °`, "", T`Сколько держит днём и когда греть не нужно`],
  cold_below: [T`Холодная ночь Δ, °`, T`не задано`, T`Ночь считается холодной, если на улице столько градусов или меньше`],
  on_below: [T`Включать при, °`, T`по цели комнаты`], off_above: [T`Выключать при, °`, T`по цели комнаты`], outdoor_max: [T`Только если на улице не теплее, °`, T`при любой`],
  warm_min: [T`Прогрев перед дневным тарифом, мин`, T`нет`, T`Последние минуты ночного тарифа пол греется при любой температуре комнаты`],
  warm_below: [T`Прогрев, если на улице ниже, °`, T`при любой`],
};
// The temperatures that matter for this device. Another one is shown too once it is set; the rest wait in Settings.
function temperatures(device) {
  const main = device.kind === "water_floor" ? ["on_below", "off_above", "warm_min", "warm_below"] : !device.entity.startsWith("climate.") ? ["on_below", "off_above", "outdoor_max"]
    : device.kind === "ac" ? ["set_night", "outdoor_max"] : ["set_night", "set_cold", "set_day", "cold_below"];
  return Object.keys(EXTRA).filter((key) => main.includes(key) || device[key] != null && device[key] !== "");
}
const degrees = (device, keys) => keys.map((key) => {
  const [title, empty, about = ""] = EXTRA[key], air = device.kind === "ac" && key === "set_night";
  const label = field(device, key, air ? T`Уставка, °` : title, "", empty);
  if (!air) label.title = about;
  return label;
});
const newDevice = () => ({ entity: "", kind: "heater", kw: 1, power: "", phase: "", control: true, learn: true, inverter: true, backup: false, fan: "low", keep: false, window: "", ...Object.fromEntries(Object.keys(EXTRA).map((key) => [key, null])) });
const newRoom = () => ({ name: "", floor: "", icon: "", priority: form.rooms.length + 1, target: 21, minimum: 18, night_boost: 0, primary: false, presence: false, occupied: true, sensors: [], thermostat: "", devices: [] });

function stepper(room, key, title, step, low, high, show) {
  const output = el("output", { textContent: show(room[key]) });
  const move = (by) => () => { room[key] = Math.min(high, Math.max(low, Number(room[key]) + by)); output.textContent = show(room[key]); };
  return el("div", {}, el("span", { className: "muted small", textContent: title }), el("div", { className: "stepper" },
    el("button", { type: "button", textContent: "−", ariaLabel: T`${title}: меньше`, onclick: move(-step) }), output,
    el("button", { type: "button", textContent: "+", ariaLabel: T`${title}: больше`, onclick: move(step) })));
}
function chart(points, room) {
  if (!points || points.length < 3) return el("p", { className: "muted small", textContent: T`Истории температуры за это время нет.` });
  const values = [...points.map((p) => p[1]), room.goal, room.minimum];
  const low = Math.floor(Math.min(...values)) - 0.5, high = Math.ceil(Math.max(...values)) + 0.5;
  const W = 700, H = 150, from = points[0][0], span = points.at(-1)[0] - from || 1;
  const x = (t) => 34 + (t - from) / span * (W - 40), y = (v) => 8 + (high - v) / (high - low) * (H - 32);
  const time = (t) => new Date(t * 1000).toLocaleTimeString(LOCALE, { hour: "2-digit", minute: "2-digit" });
  const label = (text, tx, ty, anchor = "start") => { const node = svg("text", { x: tx, y: ty, "text-anchor": anchor }); node.textContent = text; return node; };
  return svg("svg", { viewBox: `0 0 ${W} ${H}`, class: "chart", role: "img", "aria-label": T`Температура комнаты за выбранное время` },
    svg("line", { class: "goal", x1: 34, x2: W, y1: y(room.goal), y2: y(room.goal) }), svg("line", { class: "min", x1: 34, x2: W, y1: y(room.minimum), y2: y(room.minimum) }),
    label(deg(room.goal), 0, y(room.goal) + 4), label(deg(room.minimum), 0, y(room.minimum) + 4),
    svg("path", { class: "line", d: points.map(([t, v], i) => `${i ? "L" : "M"}${x(t).toFixed(1)} ${y(v).toFixed(1)}`).join("") }),
    label(time(from), 34, H - 4), label(time(points.at(-1)[0]), W, H - 4, "end"));
}
function decisions(r) {
  const row = (name, on, title, text) => el("div", { className: on ? "on" : "" }, icon(name), el("div", {}, el("b", { textContent: title }), el("br"), el("span", { className: "muted small", textContent: text })));
  const now = (d) => d.running == null ? T`нет связи` : d.running ? T`сейчас работает` : T`сейчас выключен`;
  const rows = r.devices.map((d) => [d.want, d.kind, `${KINDS[d.kind]}: ${d.want ? T`включить` : T`выключить`}${d.setpoint == null ? "" : `, ${deg(d.setpoint)}`}`, `${capital(d.reason)}, ${now(d)}`]);
  if (r.thermostat) rows.unshift([thermostatHeats(r), "thermostat", T`Термостат${r.thermostat.shared.length ? T`, общий: ${r.thermostat.shared.join(", ")}` : ""}: ${r.thermostat.want == null ? T`не трогаем` : deg(r.thermostat.want)}`,
    T`${capital(r.thermostat.reason)}. Сейчас стоит ${deg(r.thermostat.setpoint)}`]);
  return el("div", { className: "rows" }, rows.sort((a, b) => Boolean(b[0]) - Boolean(a[0])).map(([on, name, title, text]) => row(name, on, title, text)));
}
// Only temperatures here; names, entities and powers are in Settings.
async function showRoom(name) {
  const dialog = $("room");
  try { await loadSettings(); } catch { showError(T`Настройки не загрузились.`); return; }
  const draft = structuredClone(form), room = draft.rooms.find((r) => r.name === name);
  if (!room) { showError(T`Этой комнаты уже нет в настройках.`); return; }
  openRoom = room;
  const live = data.plan && data.plan.rooms.find((r) => r.name === name);
  const note = el("span", { className: "muted", role: "status" });
  dialog.replaceChildren(el("div", { className: "sheet" },
    el("div", { className: "top" }, el("h3", {}, named(name)), el("button", { type: "button", textContent: T`Закрыть`, onclick: () => dialog.close() })),
    live && el("div", {}, el("span", { className: "big", textContent: deg(live.temperature) }), " ", el("span", { className: "muted", textContent: status(live) })),
    live && chart(pointsOf(name), live), live && decisions(live),
    el("div", { className: "steppers" }, stepper(room, "target", T`Цель`, 0.5, 5, 35, deg), stepper(room, "minimum", T`Минимум`, 0.5, 5, 35, deg),
      stepper(room, "night_boost", T`Ночью теплее на`, 0.5, 0, 5, deg), stepper(room, "priority", T`Очередь, 1 = первая`, 1, 1, 99, String)),
    room.devices.map((device) => el("fieldset", {}, el("legend", { textContent: KINDS[device.kind] }), el("div", { className: "fields" }, degrees(device, temperatures(device))))),
    el("div", { className: "actions save" }, el("button", { type: "button", className: "primary", textContent: T`Сохранить`, onclick: async () => { if (await save(draft, note)) dialog.close(); } }),
      el("button", { type: "button", textContent: T`Названия и сущности`, onclick: () => { dialog.close(); configure(name); } }), note)));
  dialog.showModal();
}
// What a room consists of, on the Settings tab. Saved with the rest of the tab.
const unfolded = new Set();
// The English name is kept under the room's own name, so on saving it follows a renaming.
const englishNames = new WeakMap();
function nameInEnglish() {
  const rooms = form.rooms.filter((r) => englishNames.has(r));
  for (const r of rooms) delete form.english[englishNames.get(r).before];
  for (const r of rooms) { const names = englishNames.get(r); form.english[r.name.trim()] = names.english; names.before = r.name.trim(); }
}
async function configure(name) {
  unfolded.add(name);
  await showTab("settings");
  const box = [...document.querySelectorAll("#settings details.config")].find((d) => d.dataset.room === name);
  if (box) box.scrollIntoView({ block: "start" });
}
function addRoom() {
  form.rooms.push(newRoom());
  unfolded.add("");
}
function roomConfig(room, redraw) {
  const devices = el("div");
  const draw = () => devices.replaceChildren(...room.devices.map((device, i) => {
    const shown = temperatures(device), rest = Object.keys(EXTRA).filter((key) => !shown.includes(key) && !key.startsWith("warm_"));
    return el("fieldset", {}, el("legend", { textContent: KINDS[device.kind] }), el("div", { className: "fields" },
      choice(device, "kind", T`Что это`, KINDS), field(device, "entity", T`Чем включается`, E), field(device, "kw", T`Мощность, кВт`), field(device, "power", T`Счётчик мощности`, E),
      field(device, "window", T`Часы работы`, "text", T`ночной тариф`), flag(device, "control", T`Управлять`), flag(device, "learn", T`Брать измеренную мощность`), flag(device, "inverter", T`Работает от инвертора`), flag(device, "backup", T`Только когда насос не справляется`),
      device.kind === "ac" && field(device, "fan", T`Скорость вентилятора`, "text", T`не менять`),
      flag(device, "keep", T`Без света греть до последнего`), choice(device, "phase", T`Фаза`, { "": T`не знаю`, a: "A", b: "B", c: "C" })),
      el("details", {}, el("summary", { textContent: T`Редкие температурные условия` }), el("div", { className: "fields" }, degrees(device, rest))),
      el("button", { type: "button", textContent: T`Убрать устройство`, onclick: () => { room.devices.splice(i, 1); draw(); } }));
  }), el("button", { type: "button", textContent: T`Добавить устройство`, onclick: () => { room.devices.push(newDevice()); draw(); } }));
  draw();
  if (!englishNames.has(room)) englishNames.set(room, { before: room.name, english: form.english[room.name] || "" });
  const remove = el("button", { type: "button", textContent: T`Удалить комнату`, onclick: () => {
    if (remove.textContent !== T`Точно удалить?`) { remove.textContent = T`Точно удалить?`; return; }
    form.rooms.splice(form.rooms.indexOf(room), 1); redraw(T`Комната удалится после «Сохранить».`);
  } });
  const key = room.name, box = el("details", { className: "config", open: unfolded.has(key), ontoggle: (e) => { if (e.target === box) unfolded[box.open ? "add" : "delete"](key); } },
    el("summary", {}, key && room.icon ? icon(room.icon) : "", key ? `${room.priority}. ${tr(key)}` : T`Новая комната`),
    el("div", { className: "fields" }, field(room, "name", T`Название`, "text"), field(englishNames.get(room), "english", T`Название по-английски`, "text"), field(room, "floor", T`Этаж`, "text"), choice(room, "icon", T`Иконка`, ROOM_ICONS),
      flag(room, "primary", T`Главная комната: греть первой`), flag(room, "presence", T`Показывать переключатель «есть люди»`),
      field(room, "thermostat", T`Термостат отопления`, E), field(room, "sensors", T`Датчики температуры, через запятую`, E)),
    devices, remove);
  box.dataset.room = key;
  return box;
}

// --- Settings of the whole house
const YES = "yes";
const GENERAL = [
  [T`Тариф`, "tariff", [["night", T`Ночной тариф`, "text"], ["night_price", T`Цена ночью`], ["day_price", T`Цена днём`]]],
  [T`Сеть`, "grid", [["limit_kw", T`Лимит, кВт`], ["margin_kw", T`Запас до лимита, кВт`], ["phase_limit_kw", T`Лимит на фазу, кВт`], ["phase_limit_a", T`Вводной автомат, А на фазу`], ["power", T`Потребление от сети`, E],
    ["phase_a", T`Фаза A`, E], ["phase_b", T`Фаза B`, E], ["phase_c", T`Фаза C (можно пусто)`, E], ...["a", "b", "c"].flatMap((p) => [[`volts_${p}`, T`Напряжение фазы ${p.toUpperCase()}`, E], [`amps_${p}`, T`Ток фазы ${p.toUpperCase()}`, E]]), ["status", T`Есть ли сеть (on/off)`, E], ["soc", T`Заряд батареи`, E]]],
  [T`Тепловой насос`, "heat_pump", [["switch", T`Включение`, E], ["power", T`Мощность`, E], ["max_kw", T`Максимум, кВт`], ["run_kw", T`Обычно берёт, кВт`], ["eco_kw", T`В экономии берёт, кВт`], ["mode", T`Режим насоса`, E], ["eco_option", T`Название экономного режима`, "text"], ["run_option", T`Обычный режим, если свой неизвестен`, "text"], ["levels_kw", T`На графике: ECO до, Normal до, кВт`],
    ["outlet", T`Температура подачи`, E], ["setpoint", T`Уставка подачи`, E], ["lag", T`Не хватает, если подача ниже уставки на, °`], ["lag_min", T`и это длится дольше, мин`],
    ["collector", T`Температура коллектора`, E], ["collector_below", T`Насос стоит: водяной пол выключать, если в коллекторе ниже, °`], ["collector_min", T`и там холодно дольше, мин`]]],
  [T`Электрокотёл`, "boiler", [["switches", T`Выключатели, через запятую`, E], ["stage_switches", T`Выключатели ступеней по порядку`, E], ["power", T`Мощность`, E], ["stages_kw", T`Мощность ступеней, кВт, через запятую`], ["night_below", T`Подключать ночью, если на улице холоднее, °`], ["need_both", T`Нужно и то и другое: холодно и батарея не успевает`, YES], ["by_day", T`Днём, если комната холоднее минимума`, YES]]],
  [T`Насосы горячей воды`, "pumps", [["circulation", T`Насос рециркуляции`, E], ["circulation_times", T`Рециркуляция, часы через запятую`, "text"], ["motion", T`Датчик движения в ванной`, E], ["motion_weekdays", T`По движению в будни, часы`, "text"], ["motion_weekend", T`По движению в выходные, часы`, "text"], ["motion_min", T`После движения работать, мин`],
    ["tank", T`Насос бака`, E], ["tank_off", T`Насос бака выключать, когда бак нагрет до, °`], ["tank_hot", T`Насос бака включать, если бак горячее, °`], ["tank_min", T`и работать, мин`], ["tank_evening", T`Вечером проверять бак в`, "text"], ["tank_evening_from", T`и включать насос, если бак горячее, °`]]],
  [T`Зарядка машины`, "charger", [["current", T`Ток зарядки`, E], ["power", T`Мощность`, E], ["volts", T`Напряжение на зарядке`, E], ["phase", T`Фаза a, b или c`, "text"], ["min_a", T`Ток от, А`], ["max_a", T`Ток до, А`], ["low_v", T`Фаза не ниже, В`], ["spare_v", T`Начинать снижать раньше на, В`], ["mid_a", T`Сначала снижать до, А`], ["rise_a", T`Прибавлять в минуту, А`], ["back_v", T`Запас, чтобы прибавлять, В`]]],
  [T`Дровяной котёл`, "wood", [["temp", T`Температура котла`, E], ["above", T`Работает, если теплее, °`]]],
  [T`Чем управлять`, "control", [["thermostats", T`Термостаты`, YES], ["heat_pump", T`Тепловой насос`, YES], ["boiler", T`Электрокотёл`, YES], ["banya", T`Насос бани`, YES], ["water", T`ТЭН горячей воды`, YES], ["charger", T`Ток зарядки машины`, YES], ["pumps", T`Насосы горячей воды`, YES],
    ["manual_hours", T`Ручные изменения не трогать, ч`]]],
  [T`Измерение мощности`, "learn", [["apply", T`Брать измеренное вместо введённого`, YES], ["tests", T`Ненадолго включать, чтобы измерить`, YES]]],
  [T`Батарея`, "battery", [["power", T`Мощность батареи (плюс = заряд)`, E], ["load", T`Нагрузка дома через инвертор`, E], ["capacity_kwh", T`Ёмкость, кВт·ч`],
    ["reserve", T`Не разряжать ниже, %`], ["charged", T`Считать заряженной от, %`], ["floors_first", T`Электрополы в главных комнатах, если заряд выше, %`], ["floors_rest", T`Электрополы в остальных комнатах, если заряд выше, %`]]],
  [T`Отключения`, "outage", [["schedule", T`Отключение по графику сейчас (on/off)`, E], ["returns", T`Когда вернётся свет`, E], ["next", T`Следующее отключение`, E],
    ["emergency", T`Аварийные отключения (on/off)`, E], ["late_hours", T`Запас, если свет дадут позже, ч`], ["unknown_hours", T`Если время неизвестно, тянуть, ч`]]],
  [T`Горячая вода`, "water", [["ten", T`ТЭН`, E], ["temp", T`Температура бака`, E], ["power", T`Мощность ТЭН`, E], ["kw", T`Берёт, кВт`], ["pv", T`Мощность солнечных панелей`, E],
    ["inverter", T`Нагрузка инвертора, где стоит ТЭН`, E], ["inverter_kw", T`Включать, если инвертор загружен не больше, кВт`]]],
  [T`Баня`, "banya", [["pump", T`Насос`, E], ["below", T`Импульсы на морозе ниже, °`], ["on_min", T`Включать на, мин`], ["off_min", T`Пауза, мин`]]],
  [T`Правила`, null, [["outdoor", T`Датчики улицы, через запятую`, E], ["frost_below", T`Мороз: насоса не хватает ниже, °`],
    ["rooms_at_once", T`Термостатов греть сразу в мороз`], ["hysteresis", T`Гистерезис, °`], ["sensor_max_age_min", T`Датчик устарел через, мин`],
    ["min_switch_min", T`Не переключать чаще, мин`], ["ramp_min", T`Обогрев включать по одному, через, мин`], ["outage_soc_eco", T`Без света: экономия ниже, %`], ["outage_soc_off", T`Без света: выключить ниже, %`]]],
];
function renderSettings(message = "") {
  const note = el("span", { className: "muted", role: "status", textContent: message });
  $("settings").replaceChildren(
    el("fieldset", {}, el("legend", { textContent: T`Вид панели` }), el("div", { className: "actions" },
      el("div", { className: "switch", role: "group", ariaLabel: T`Вид панели` }, [["glass", "Glass"], ["classic", "Classic"]].map(([value, name]) =>
        el("button", { type: "button", className: LOOK === value ? "on" : "", ariaPressed: String(LOOK === value), textContent: name,
          onclick: () => { try { localStorage.setItem("look", value); } catch { /* stays as it is */ } location.reload(); } }))), el("span", { className: "muted small", textContent: T`Запоминается в этом браузере.` })),
      el("p", { className: "muted small", textContent: `HeatAI, ${T`Версия ${version || "?"}`}` })),
    el("fieldset", {}, el("legend", { textContent: T`Комнаты: названия и сущности` }), el("p", { className: "muted small", textContent: T`Температуры меняются на вкладке «Дом»: нажмите на комнату.` }),
      form.rooms.map((r) => roomConfig(r, renderSettings)),
      el("button", { type: "button", className: "primary", textContent: T`Добавить комнату`, onclick: () => { addRoom(); renderSettings(T`Заполните новую комнату и нажмите «Сохранить».`); } })),
    ...GENERAL.map(([title, group, fields]) => el("fieldset", {}, el("legend", { textContent: title }),
      el("div", { className: "fields" }, fields.map(([key, name, kind]) => field(group ? form[group] : form, key, name, kind))))),
    el("fieldset", {}, el("legend", { textContent: T`Копия настроек` }), el("div", { className: "actions" },
      el("button", { type: "button", textContent: T`Скачать файл`, onclick: download }),
      el("label", {}, T`Загрузить из файла`, el("input", { type: "file", accept: ".json", onchange: (e) => upload(e, note) })))),
    el("div", { className: "actions save" }, el("button", { type: "button", className: "primary", textContent: T`Сохранить`,
      onclick: async () => { nameInEnglish(); if (await save(form, note)) renderSettings(T`Сохранено`); } }), note));
}
function download() {
  const link = el("a", { href: URL.createObjectURL(new Blob([JSON.stringify(form, null, 1)], { type: "application/json" })), download: "heating-settings.json" });
  link.click(); URL.revokeObjectURL(link.href);
}
async function upload(event, note) {
  let loaded;
  try { loaded = JSON.parse(await event.target.files[0].text()); } catch { note.textContent = T`Это не файл настроек.`; return; }
  if (await save(loaded, note)) renderSettings(T`Загружено`);
}

// --- Log, refresh, tabs
function renderLog() {
  $("log").replaceChildren(el("h2", { textContent: T`Действия` }), data.actions.length ? el("div", { className: "panel log" }, actionRows(data.actions)) : el("p", { className: "muted", textContent: T`HeatAI ещё ничего не менял.` }),
    el("h2", { textContent: T`Решения` }), data.log.length ? el("div", { className: "panel log" }, data.log.flatMap((r) => [
    el("span", { className: "muted", textContent: when(r.ts) }),
    el("span", {}, el("b", { textContent: `${tr(r.what)}: ${tr(r.decision)}` }), el("br"), el("span", { className: "muted small", textContent: r.reason }))]))
    : el("p", { className: "muted", textContent: T`Решений пока не было.` }));
}
// Display-only screens: live states, a day of history, and the rules in words.
let viewPast = null, openView = null;
const STATES = { on: T`включено`, off: T`выключено`, unavailable: T`нет связи`, unknown: T`нет данных`, open: T`открыто`, closed: T`закрыто`, heat: T`обогрев`, cool: T`охлаждение`, auto: T`авто`, fan_only: T`вентиляция` };
const OPENING = new Set(["door", "window", "garage_door", "opening"]);
function viewValue(i) {
  if (i.state == null) return T`нет в HA`;
  if (OPENING.has(i.class) && ["on", "off"].includes(i.state)) return i.state === "on" ? T`открыто` : T`закрыто`;
  if (i.entity.startsWith("climate.") && i.temperature != null) return `${deg(i.temperature)}${i.target == null ? "" : T`, цель ${deg(i.target)}`}, ${STATES[i.state] || i.state}`;
  if (STATES[i.state]) return STATES[i.state];
  const n = Number(i.state);
  if (i.state.trim() !== "" && Number.isFinite(n)) return `${n.toLocaleString(LOCALE, { maximumFractionDigits: 1 })}${i.unit ? ` ${i.unit}` : ""}`;
  const time = /^\d{4}-\d\d-\d\dT/.test(i.state) && new Date(i.state);
  return time ? when(time / 1000) : i.state;
}
function dayBar(runs) {
  const { from, to } = viewPast, bar = el("div", { className: "day" });
  for (const [a, b] of runs) {
    const run = el("i", { title: `${clock(a)}–${to - b < 60 ? T`сейчас` : clock(b)}, ${lasting(b - a)}` });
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
    line, past && past.runs && past.runs.length ? el("div", {}, dayBar(past.runs), el("span", { className: "muted small", textContent: T`За сутки ${lasting(total)}, включений: ${past.runs.length}` }))
      : past && past.runs && !gone ? el("span", { className: "muted small", textContent: T`За сутки не включалось` }) : null);
}
function viewBody(v) {
  return [v.note && el("p", { className: "muted", textContent: v.note }),
    ...v.groups.flatMap((g) => [g.title && el("h3", { textContent: g.title }), el("div", { className: "items" }, g.items.map(viewItem))]),
    v.rules.length ? el("h3", { textContent: T`По времени и условиям` }) : null,
    v.rules.length ? el("div", { className: "log" }, v.rules.flatMap((r) => [el("b", { textContent: r.when }), el("span", { textContent: r.what })])) : null].filter(Boolean);
}
// A building without rooms of its own, shown like a room: its first temperature, then what works, then the rest.
function building(v, p) {
  const items = v.groups.flatMap((g) => g.items), gone = items.filter((i) => i.state == null || ["unavailable", "unknown"].includes(i.state));
  const live = items.filter((i) => !gone.includes(i)), warmth = live.find((i) => /^°[CF]$/.test(i.unit)), bath = v.panel === "banya" && p.banya;
  const chips = live.filter((i) => i !== warmth).map((i) => {
    const kind = i.entity.startsWith("switch.") ? "pump" : ["motion", "occupancy", "presence"].includes(i.class) ? "person" : "power";
    return [i.state === "on", kind, ["on", "off"].includes(i.state) ? tr(i.name) : viewValue(i), i.name];
  }).sort((a, b) => b[0] - a[0]);
  return card(bath && bath.running ? "heating" : "", () => showBuilding(v.title),
    el("span", { className: "top" }, el("h3", {}, named(v.title)), warmth && el("span", { className: "muted small", textContent: warmth.name })),
    el("span", { className: "top" }, el("span", { className: "big", textContent: deg(warmth ? Number(warmth.state) : null) }), bath && el("span", { className: "muted", textContent: bath.active ? T`Импульсами` : T`Выключен` })),
    bath && el("span", { className: "muted small", textContent: capital(bath.reason) }),
    el("span", { className: "devices" }, chips.map(chip), gone.length ? el("span", { className: "device", title: gone.map((i) => tr(i.name)).join(", ") }, T`нет связи: ${gone.length}`) : null),
    bath && presence("", bath.occupied));
}
function buildings(p) {
  const all = data.views.filter((v) => v.place === "building");
  return all.length ? [el("h2", { textContent: T`Здания` }), el("div", { className: "rooms" }, all.map((v) => building(v, p)))] : [];
}
function showBuilding(title) {
  const view = data.views.find((v) => v.title === title), dialog = $("room");
  openRoom = view;
  dialog.replaceChildren(el("div", { className: "sheet view" }, el("div", { className: "top" }, el("h3", {}, named(title)), el("button", { type: "button", textContent: T`Закрыть`, onclick: () => dialog.close() })), viewBody(view)));
  dialog.showModal();
}
// Hot water: what is decided now, and its settings. The form is kept while the page refreshes.
const waterForm = el("div");
async function openWater() {
  try { await loadSettings(); } catch { showError(T`Настройки не загрузились.`); return; }
  const draft = structuredClone(form), w = draft.water, note = el("span", { className: "muted", role: "status" });
  waterForm.replaceChildren(el("div", { className: "steppers" }, stepper(w, "max", T`Греть бак до`, 1, 30, 75, deg), stepper(w, "night_below", T`Ночью включать при`, 1, 10, 75, deg), stepper(w, "evening_below", T`Вечером включать при`, 1, 10, 70, deg), stepper(w, "evening_to", T`Вечером греть до`, 1, 10, 75, deg), stepper(w, "alarm", T`Аварийно отключать при`, 1, 40, 90, deg)),
    el("div", { className: "fields times" }, field(w, "night", T`Ночной нагрев, часы`, "text"), field(w, "evening", T`Вечерний догрев, часы (пусто = не греть)`, "text"), field(w, "sun", T`От солнца, часы (пусто = не греть)`, "text"), field(w, "sun_kw", T`От солнца, если панели дают от, кВт`), field(w, "sun_soc", T`и батарея заряжена от, %`),
      flag(draft.control, "water", T`ТЭНом управляет HeatAI`), flag(w, "alarm_on", T`Аварийное отключение ТЭН`)),
    el("div", { className: "actions" }, el("button", { type: "button", className: "primary", textContent: T`Сохранить`, onclick: async () => { if (await save(draft, note)) { await openWater(); } } }), note));
}
function waterPanel() {
  const w = data.plan && data.plan.water;
  if (!w) return [];
  const trip = data.water_trip || {}, last = trip.ts ? T`Последний раз сработало ${at(trip.ts * 1000)}: ${trip.why}` : T`Ещё ни разу не срабатывало`;
  return [el("div", { className: "facts" }, fact("shield", T`Аварийное отключение`, !w.guarded ? T`Выключено` : w.alarm ? T`Сработало` : T`Норма`,
      `${w.guarded ? w.alarm ? `${capital(w.alarm)}. ` : T`Отключит ТЭН при ${deg(w.alarm_at)}, при потере или зависании датчика, даже если управление HeatAI выключено. ` : ""}${last}`, Boolean(w.alarm)),
    fact("water_floor", T`Бак`, deg(w.temperature), w.want ? T`Греем до ${deg(w.goal)}` : ""),
    fact("boiler", T`ТЭН`, w.want ? T`Греть` : T`Не греть`, `${w.running == null ? T`Нет связи` : w.running ? T`Сейчас работает` : T`Сейчас выключен`}. ${capital(w.reason)}`, w.want),
    ...data.pumps.items.map((p) => fact("pump", tr(p.name), p.running == null ? T`Нет связи` : p.running ? T`Работает` : T`Стоит`, `${data.pumps.ruled ? "" : T`HeatAI не управляет. `}${capital(p.reason)}`, p.running))), waterForm];
}
// Ventilation run by hand. The heat exchanger has no speed sensor: its speed is read from the power of its socket.
let pressing = "";  // one unit at a time; it takes some seconds to answer
async function press(name, action) {
  pressing = name; renderViews();
  try {
    const response = await fetch("api/fans", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name, action }) });
    const body = await response.json();
    pressing = "";
    await refresh();
    if (!response.ok) showError(body.error); else if (!body.ok) showError(`${tr(name)}: ${tr(body.result)}`);
    loadHistory(air);
  } catch { pressing = ""; renderViews(); showError(T`Кнопка не сработала, попробуйте ещё раз.`); }
}
function fanIcon(on) {
  const blade = "M12 10c-3-1-4-7 0-7s3 5 0 7z";
  return svg("svg", { viewBox: "0 0 24 24", class: `icon fan${on ? " on" : ""}`, "aria-hidden": "true" }, svg("g", {}, ...[0, 90, 180, 270].map((turn) => svg("path", { d: blade, transform: `rotate(${turn} 12 12)` })), svg("circle", { cx: 12, cy: 12, r: 1.6 })),
    ...(on === false ? [svg("path", { d: "M4 4l16 16" })] : []));
}
function fanTile(f) {
  const busy = pressing === f.name, button = (action, text, on = false) => el("button", { type: "button", className: on ? "on" : "", ariaPressed: String(on), disabled: Boolean(pressing), onclick: () => press(f.name, action) }, text);
  const state = f.on == null ? T`Нет связи` : !f.on ? T`Стоит` : f.kind !== "exchanger" ? (f.turbo ? "Turbo" : f.mode || T`Работает`) : f.stage > 3 ? T`Большая нагрузка` : T`Скорость ${f.stage}`;
  const past = air.past && air.past.rooms.find((r) => r.name === f.name), ran = past && past.lanes.filter((l) => l.kind !== "turbo").flatMap((l) => l.runs).reduce((sum, [a, b]) => sum + b - a, 0);
  const span = { 12: T`12 ч`, 24: T`24 ч`, 72: T`3 дня` }[air.past ? Math.round((air.past.to - air.past.from) / 3600) : 24];
  const buttons = f.on == null ? [] : f.kind === "recuperator" && f.on
    ? [button("Standard", "Standard", !f.turbo && f.mode === "Standard"), button("Pause", "Pause", !f.turbo && f.mode === "Pause"), button("Turbo", f.turbo_min ? T`Turbo ${f.turbo_min} мин` : "Turbo", f.turbo), button("off", T`Остановить`)]
    : [button(f.on ? "off" : "on", f.on ? T`Остановить` : T`Включить`), f.kind === "exchanger" && f.on && button("speed", T`Скорость`)];
  return el("div", { className: `room fan-card${f.on ? " running" : ""}${f.on == null ? " lost" : ""}` },
    el("span", { className: "top" }, el("h3", { textContent: f.name }), fanIcon(f.on)),
    el("span", { className: "top" }, el("span", { className: "big", textContent: busy ? T`Жду ответа…` : state }), f.watts != null && el("span", { className: "muted", textContent: T`${Math.round(f.watts)} Вт` })),
    past && !past.lanes.every((l) => l.gone || !l.known) && el("span", { className: "muted small", textContent: ran ? T`За ${span}: ${lasting(ran)}` : T`За ${span} не работал` }),
    f.result && el("span", { className: "muted small", textContent: T`Последнее Turbo: ${f.result}` }), el("span", { className: "buttons" }, buttons));
}
const fansPanel = () => [air.box, el("div", { className: "rooms" }, data.fans.map(fanTile))];
function renderViews() {
  const tabs = data.views.filter((v) => v.place === "tab");
  $("tabs").replaceChildren(...tabs.map((v) => el("button", { type: "button", className: openView === v.title ? "on" : "", textContent: v.title, onclick: () => showTab("view", v.title) })));
  const view = tabs.find((v) => v.title === openView);
  $("view").replaceChildren(...(view ? [el("h2", { textContent: view.title }), ...(view.panel === "fans" ? fansPanel() : []), el("div", { className: "panel view" }, view.panel === "water" ? waterPanel() : [], viewBody(view))] : []));
  if (view && view.panel === "fans") renderHistory(air);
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
  button.querySelector("span").textContent = asking ? T`Точно включить управление?` : on ? T`HeatAI управляет` : T`Только наблюдение`;
}
$("control").addEventListener("click", async () => {
  if (!data) return;
  if (!data.control && Date.now() >= sure) { sure = Date.now() + 5000; renderControl(); setTimeout(renderControl, 5100); return; }
  sure = 0;
  try {
    const response = await fetch("api/control", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ enabled: !data.control }) });
    if (!response.ok) throw new Error();
    await refresh();
  } catch { showError(T`Переключатель не сработал, попробуйте ещё раз.`); }
});
const when = (ts) => new Date(ts * 1000).toLocaleString(LOCALE, { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" });
const actionRows = (rows) => rows.flatMap((r) => [el("span", { className: "muted", textContent: when(r.ts) }),
  el("span", {}, el("b", { textContent: `${tr(r.what)}: ${tr(r.action)}` }), " ", el("span", { className: `result${/^(отправлено|выполнено|готово)/.test(r.result) ? "" : " bad"}`, textContent: r.result }),
    el("br"), el("span", { className: "muted small", textContent: capital(r.reason) }))]);
function recent() {
  if (!data.control && !data.actions.length) return null;
  return el("div", { className: "panel recent" }, el("div", { className: "top" }, el("h3", { textContent: T`Что сделал HeatAI` }),
    el("button", { type: "button", textContent: T`Весь журнал`, onclick: () => document.querySelector("[data-tab=log]").click() })),
    data.actions.length ? el("div", { className: "log" }, actionRows(data.actions.slice(0, 8))) : el("p", { className: "muted", textContent: T`Пока ничего не менял.` }));
}
let learnedOpen = false;  // kept while the page refreshes
function learned() {
  if (!data.learned || !data.learned.length) return null;
  const power = (v) => T`${v.toLocaleString(LOCALE, { maximumFractionDigits: 2 })} кВт`;
  const state = (d) => d.testing ? T`измеряем сейчас` : d.kw == null ? T`ещё не измерено` : d.sure ? T`измерено, замеров: ${d.count}` : T`пока неточно (${power(d.kw)}), замеров: ${d.count}`;
  return el("details", { className: "panel powers-box", open: learnedOpen, ontoggle: (event) => { learnedOpen = event.target.open; } }, el("summary", { textContent: T`Сколько что берёт` }),
    el("div", { className: "powers" }, data.learned.map((d) => el("div", {}, el("b", { textContent: power(d.used) }), " ",
      `${tr(d.room)}, ${(KINDS[d.kind] || d.kind)}`, el("br"), el("span", { className: "muted small", textContent: state(d) })))));
}
function showError(text) { $("error").hidden = !text; $("error").textContent = tr(text || ""); }
let version = null;  // the one this page was opened with
function renderVersion() {
  version ??= data.version;
  $("version").textContent = `v${version}`;
  if (data.version === version) return;
  if ($("settings").hidden && !openRoom) return location.reload();  // nothing is being typed
  $("stale").replaceChildren(T`Установлена новая версия ${data.version}.`, " ", el("button", { type: "button", textContent: T`Обновить страницу`, onclick: () => location.reload() }));
  $("stale").hidden = false;
}
async function refresh() {
  try {
    data = await (await fetch("api/status")).json();
    NAMES = data.english || {};
    showError(data.error); renderVersion(); renderControl(); renderHome(); renderLog(); renderViews();
  } catch { showError(T`Панель не получает данные от аддона.`); }
}
async function showTab(tab, title = null) {
  openView = title;
  document.querySelectorAll("nav > button").forEach((b) => b.classList.toggle("on", b.dataset.tab === tab));
  for (const id of ["home", "view", "log", "settings"]) $(id).hidden = id !== tab;
  if (data) renderViews();
  if (tab === "view" && data.views.some((v) => v.title === title && v.panel === "water")) openWater();
  if (tab === "settings") try { await loadSettings(); renderSettings(); } catch { showError(T`Настройки не загрузились.`); }
}
document.querySelectorAll("nav > button").forEach((button) => button.addEventListener("click", () => showTab(button.dataset.tab)));
$("room").addEventListener("close", () => { openRoom = null; });
const TABS = { home: T`Дом`, log: T`Журнал`, settings: T`Настройки` };
document.documentElement.lang = RUSSIAN ? "ru" : "en";
document.querySelectorAll("nav > button").forEach((button) => { button.textContent = TABS[button.dataset.tab]; });
document.querySelectorAll("#language button").forEach((button) => {
  const on = (button.value === "ru") === RUSSIAN;
  button.className = on ? "on" : ""; button.ariaPressed = String(on);
  button.addEventListener("click", () => { try { localStorage.setItem("language", button.value); } catch { /* the choice lasts only where storage works */ } location.reload(); });
});
refresh().then(() => { loadHistory(); loadViews(); if (data && data.fans.length) loadHistory(air); });
setInterval(() => { if (!openRoom && ![heating, air].some((h) => h.box.matches(":hover"))) refresh(); }, 30000);
setInterval(() => { if (!openRoom) { loadHistory(); loadViews(); if (data && data.fans.length) loadHistory(air); } }, 300000);
let resizing;
addEventListener("resize", () => { clearTimeout(resizing); resizing = setTimeout(() => { if (data && data.plan) { renderHistory(); if (openView) renderViews(); } }, 150); });
