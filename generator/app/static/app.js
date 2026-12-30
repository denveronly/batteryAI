"use strict";
const $ = (s, r = document) => r.querySelector(s);
const esc = v => String(v ?? "").replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
const num = (v, d = 0) => v == null || !isFinite(v) ? "—" : Number(v).toLocaleString("ru-RU", {maximumFractionDigits: d, minimumFractionDigits: 0});
const css = n => getComputedStyle(document.documentElement).getPropertyValue(n).trim();
const at = (ts, o = {day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit"}) => new Date(ts * 1000).toLocaleString("ru-RU", o);
const clock = ts => at(ts, {hour: "2-digit", minute: "2-digit"});
const dayName = d => new Date(d + "T12:00").toLocaleDateString("ru-RU", {day: "numeric", month: "short", weekday: "short"});
const span = s => { const m = Math.round(s / 60); return m < 60 ? `${m} мин` : `${Math.floor(m / 60)} ч ${m % 60} мин`; };
const STATE = {Ready: "Готов", "Not Ready": "Не готов", Stop: "Остановка", Prestart: "Запуск", Running: "Работает без нагрузки", Loaded: "Под нагрузкой", Cooling: "Охлаждение"};
let state = null, charts = [];

async function api(path, body) {
  const r = await fetch(path, body === undefined ? {} : {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)});
  if (!r.ok) throw new Error(await r.text() || `HTTP ${r.status}`);
  return r.json();
}
function fail(err) { const e = $("#error"); e.hidden = !err; e.textContent = err ? `Не получилось: ${err.message || err}` : ""; }
function drop() { charts.forEach(c => c.destroy()); charts = []; }
const tile = (k, v, unit = "", s = "") => `<div class="tile"><div class="k">${k}</div><div class="v">${v}${unit ? ` <small>${unit}</small>` : ""}</div><div class="s">${s}</div></div>`;
const keys = names => `<div class="keys">${names.map(([n, c]) => `<span><i style="background:var(${c})"></i>${n}</span>`).join("")}</div>`;

function options(unit, extra = {}) {
  Chart.defaults.color = css("--muted"); Chart.defaults.font.family = "system-ui, sans-serif";
  return {responsive: true, maintainAspectRatio: false, animation: false, interaction: {mode: "index", intersect: false},
    plugins: {legend: {display: false}, tooltip: {callbacks: {label: c => ` ${c.dataset.label}: ${num(c.parsed.y, 1)} ${unit}`}, ...extra.tooltip}},
    scales: {x: {grid: {display: false}, ticks: {maxTicksLimit: 8, maxRotation: 0}, ...extra.x}, y: {beginAtZero: true, grid: {color: css("--grid")}, border: {display: false}, title: {display: true, text: unit}, ...extra.y}}};
}

/* Now ------------------------------------------------------------------- */
function phases(l, rated) {
  return [1, 2, 3].map(i => `<div class="phase"><b>L${i}</b><div class="bar"><i style="width:${Math.min(100, (l[`a${i}`] || 0) / rated * 100)}%;background:var(--l${i})"></i></div>
    <span>${num(l[`a${i}`], 1)} А · ${num(l[`p${i}`], 1)} кВт · ${num(l[`v${i}`])} В</span></div>`).join("");
}
function viewNow() {
  const s = state, l = s.live, c = s.cost, today = s.days.find(d => d.day === s.today), f = s.fuel;
  const title = !s.known ? "Нет данных" : STATE[l.engine_state] || esc(l.engine_state);
  const deye = l.dp == null ? "" : `<h3>Что видит инвертор Deye (Solarman)</h3><div class="scroll"><table><tr><th></th><th>L1</th><th>L2</th><th>L3</th><th>Всего</th></tr>
    <tr><td>Мощность, кВт</td>${[l.dp1, l.dp2, l.dp3, l.dp].map(v => `<td>${num(v == null ? null : v / 1000, 2)}</td>`).join("")}</tr>
    <tr><td>Напряжение, В</td>${[l.dv1, l.dv2, l.dv3].map(v => `<td>${num(v, 1)}</td>`).join("")}<td></td></tr></table></div>`;
  return `<div class="notes">${s.notes.map(n => `<div class="note ${n.level}">${esc(n.text)}</div>`).join("")}</div>
  <section class="tiles">
    ${tile(`<span class="dot ${!s.known ? "bad" : s.running ? "on" : ""}"></span>${esc(s.profile.name)}`, `<span class="word">${title}</span>`, "", `Режим ${esc(l.mode)} · ${num(l.rpm)} об/мин`)}
    ${tile("Нагрузка", num(l.p, 1), "кВт", `${num((l.p || 0) / s.profile.rated_kw * 100)}% от ${s.profile.rated_kw} кВт`)}
    ${tile("Частота", num(l.hz, 1), "Гц", `АКБ стартера ${num(l.battery, 1)} В`)}
    ${tile("Топливо", f ? `≈ ${num(f.litres)}` : "—", "л", f ? `датчик ${num(f.gauge)}%, хватит на ${num(s.left_h, 1)} ч при ${num(s.left_kw, 1)} кВт` : "")}
    ${tile("Расход", num(s.now_l_h ?? c?.l_h, 1), "л/ч", s.now_l_h ? "при этой нагрузке" : c ? `в среднем при ${num(c.kw, 1)} кВт` : "")}
    ${tile("Моточас", num(c?.total), "грн", c?.per_kwh ? `${num(c.per_kwh, 1)} грн за кВт·ч` : "")}
    ${tile("Наработка", num(l.hours, 1), "ч", s.service ? `${s.service.first ? "первое " : ""}ТО на ${num(s.service.at)} ч, осталось ${num(s.service.left, 1)}` : "")}
    ${tile("Сегодня", num(today?.run ?? 0, 1), "ч", `${num(today?.kwh ?? 0)} кВт·ч · ${num(today?.cost ?? 0)} грн`)}
  </section>
  <div class="two"><section class="card"><h2>Фазы генератора</h2>${phases(l, s.profile.rated_a)}
    <p class="small ${s.imbalance && s.imbalance.percent >= s.imbalance_warn ? "" : "muted"}">${s.imbalance ? `Перекос по току <b>${num(s.imbalance.percent, 1)}%</b>, ${s.imbalance.higher ? "больше" : "меньше"} всего нагружена L${s.imbalance.phase}.` : "Перекос считается под нагрузкой, от 5 А в среднем на фазу."} Полная шкала ${num(s.profile.rated_a, 1)} А.</p>${deye}</section>
  <section class="card"><h2>Из чего складывается моточас</h2>${costTable(s)}</section></div>
  <section class="card"><h2 id="runTitle">Последний запуск: ток по фазам</h2>${keys([["L1", "--l1"], ["L2", "--l2"], ["L3", "--l3"]])}<div class="chart"><canvas id="amps"></canvas></div></section>`;
}
function costTable(s) {
  const c = s.cost, p = s.price;
  if (!c) return `<p class="muted">Пока нет наработки.</p>`;
  const unset = `<a href="#settings">укажите цену</a>`;
  const src = p.mode === "manual" ? "своя цена" : p.page_day ? `КЛО на ${p.page_day.split("-").reverse().join(".")}${p.discount ? `, скидка ${num(p.discount, 2)}` : ""}` : "цена КЛО ещё не получена";
  return `<div class="scroll"><table><tr><th></th><th>грн за час</th></tr>
    <tr><td>Топливо: ${num(c.l_h, 1)} л × ${num(p.value, 2)} грн</td><td>${num(c.fuel)}</td></tr>
    <tr><td>Обслуживание</td><td>${c.service == null ? unset : num(c.service, 1)}</td></tr>
    <tr><td>Износ</td><td>${c.wear == null ? unset : num(c.wear, 1)}</td></tr>
    <tr class="sum"><td>Итого при ${num(c.kw, 1)} кВт</td><td>${num(c.total)}</td></tr></table></div>
    <p class="muted small">Дизель: ${esc(src)}${p.mode === "klo" ? `, <a href="${esc(p.url)}" target="_blank" rel="noopener">Минфин</a>` : ""}. Расход ${s.basis === "sheet" ? "по паспорту" : s.basis === "full" ? "измерен по заправкам" : "измерен по баку"}.</p>`;
}
async function drawNow() {
  const run = state.runs[0];
  if (!run) { $("#runTitle").textContent = "Запусков пока нет"; return; }
  const data = await api(`api/chart?from=${run.start}&to=${run.ended || Math.ceil(Date.now() / 1000)}`);
  if (!$("#amps")) return;
  $("#runTitle").textContent = `Ток по фазам: ${run.end ? "последний запуск" : "работает"} с ${at(run.start)}`;
  drop();
  charts.push(new Chart($("#amps"), {type: "line", data: {labels: data.rows.map(r => clock(r.ts)), datasets: [1, 2, 3].map(i => ({label: `L${i}`, data: data.rows.map(r => r[`a${i}`]), borderColor: css(`--l${i}`), backgroundColor: css(`--l${i}`), borderWidth: 2, pointRadius: 0, stepped: true}))}, options: options("А")}));
}

/* Hours ----------------------------------------------------------------- */
function viewHours() {
  const d = state.days, sum = k => d.reduce((a, x) => a + (x[k] || 0), 0);
  const months = {}; d.forEach(x => { const m = months[x.day.slice(0, 7)] ??= {run: 0, kwh: 0, litres: 0, cost: 0, days: 0}; ["run", "kwh", "litres", "cost"].forEach(k => m[k] += x[k] || 0); m.days++; });
  const line = (name, x) => `<td>${name}</td><td>${num(x.run, 1)}</td><td>${num(x.kwh)}</td><td>${num(x.litres)}</td><td>${num(x.cost)}</td>`;
  return `<section class="tiles">${tile("Всего часов", num(sum("run"), 1), "ч", `за ${d.length} дн. с записями`)}${tile("Выработано", num(sum("kwh")), "кВт·ч", `в среднем ${num(sum("kwh") / (sum("run") || 1), 1)} кВт`)}${tile("Сожжено", `≈ ${num(sum("litres"))}`, "л", state.basis === "sheet" ? "по паспорту" : state.basis === "full" ? "измерено по заправкам" : "измерено по баку")}${tile("Топливо", `≈ ${num(sum("cost"))}`, "грн", "по цене, известной на тот день")}</section>
  <section class="card"><h2>Часы работы по дням</h2><div class="chart"><canvas id="days"></canvas></div></section>
  <section class="card"><h2>По месяцам</h2><div class="scroll"><table><tr><th>Месяц</th><th>Часы</th><th>кВт·ч</th><th>Литры</th><th>Топливо, грн</th></tr>${Object.entries(months).map(([m, x]) => `<tr>${line(new Date(m + "-15").toLocaleDateString("ru-RU", {month: "long", year: "numeric"}), x)}</tr>`).join("")}</table></div></section>
  <section class="card"><h2>По дням</h2><div class="scroll"><table><tr><th>День</th><th>Часы</th><th>кВт·ч</th><th>Литры</th><th>Топливо, грн</th><th>Пик, кВт</th><th>Пик L1/L2/L3, А</th></tr>${d.map(x => `<tr>${line(dayName(x.day), x)}<td>${num(x.p)}</td><td>${x.a.map(v => num(v)).join(" / ")}</td></tr>`).join("")}</table></div></section>`;
}
function drawHours() {
  const d = [...state.days].reverse().slice(-60);
  charts.push(new Chart($("#days"), {type: "bar", data: {labels: d.map(x => dayName(x.day)), datasets: [{label: "Работа", data: d.map(x => x.run), backgroundColor: css("--l1"), borderRadius: {topLeft: 4, topRight: 4}, maxBarThickness: 28}]}, options: options("ч")}));
}

/* Fuel ------------------------------------------------------------------ */
let fuel = null;
function viewFuel() {
  const f = fuel, c = f.calibration;
  const head = c.ratio ? `<p>Между ступенями датчика сожжено <b>${num(c.percent)}%</b> бака на ${c.stretches.length} участках. При баке ${num(f.tank)} л это <b>${num((c.ratio - 1) * 100)}%</b> ${c.ratio >= 1 ? "выше" : "ниже"} паспорта, по участкам от ${num((c.spread[0] - 1) * 100)} до ${num((c.spread[1] - 1) * 100)}%.</p>
    <p class="muted">Если расход на самом деле паспортный, полезный бак около ${num(f.sheet_tank)} л. Точнее всего расход виден от полного бака до полного: впишите ниже литры каждой заправки.</p>` : `<p class="muted">Нужны хотя бы две ступени датчика подряд без долива.</p>`;
  const full = f.full ? `<div class="note" style="margin-bottom:12px">От полного бака до полного: залито <b>${num(f.full.litres)} л</b> за ${num(f.full.h, 1)} ч, по паспорту было бы ${num(f.full.sheet_litres)} л. Это самый точный способ, по нему и считается расход.</div>` : "";
  return `<section class="card"><h2>Расход, измеренный по баку</h2>${full}${head}<div class="scroll"><table><tr><th>Нагрузка</th><th>Паспорт, л/ч</th><th>По баку, л/ч</th></tr>${f.table.map(x => `<tr><td>${x.kw ? x.kw + " кВт" : "без нагрузки"}</td><td>${num(x.sheet, 1)}</td><td>${num(x.gauge, 1)}</td></tr>`).join("")}</table></div>
    <h3>Участки измерения</h3><div class="scroll"><table><tr><th>Когда</th><th>Бак</th><th>Литры</th><th>Часы</th><th>кВт·ч</th><th>л/ч</th><th>К паспорту</th></tr>${c.stretches.map(x => `<tr><td>${at(x.from)} – ${at(x.to)}</td><td>${num(x.percent)}%</td><td>${num(x.litres, 1)}</td><td>${num(x.h, 1)}</td><td>${num(x.kwh)}</td><td>${num(x.l_h, 1)}</td><td>× ${num(x.ratio, 2)}</td></tr>`).join("")}</table></div></section>
  <section class="card"><h2>Уровень в баке</h2><div class="chart"><canvas id="level"></canvas></div><p class="muted small">Датчик меняется ступенями примерно по 9%, поэтому между ними литры считаются по расходу.</p></section>
  <section class="card"><h2>Заправки</h2><div class="scroll"><table><tr><th>Когда</th><th>Датчик</th><th>По датчику, л</th><th>Залили, л</th><th>Полный бак</th></tr>${f.refuels.map(x => `<tr><td>${at(x.ts)}</td><td>${x.from}% → ${x.to}%</td><td>${num(x.gauge_litres)}</td><td><input type="number" min="1" max="2000" step="0.1" data-refuel="${x.ts}" value="${x.litres ?? ""}" aria-label="Залито литров, ${at(x.ts)}"></td><td>${x.tank ? `${x.tank[0]}–${x.tank[1]} л` : "—"}</td></tr>`).join("")}</table></div><p class="muted small">Ёмкость показана диапазоном, потому что датчик не видит, сколько прошло после последней ступени. Заправки меньше 30% бака для неё не годятся.</p></section>`;
}
function drawFuel() {
  charts.push(new Chart($("#level"), {type: "line", data: {datasets: [{label: "Датчик", data: fuel.level.map(([t, v]) => ({x: t * 1000, y: v})), borderColor: css("--l1"), backgroundColor: css("--l1"), borderWidth: 2, pointRadius: 0}]},
    options: options("%", {x: {type: "linear", min: fuel.level[0]?.[0] * 1000, max: fuel.level.at(-1)?.[0] * 1000, ticks: {maxTicksLimit: 8, maxRotation: 0, callback: v => at(v / 1000, {day: "numeric", month: "short"})}}, y: {max: 100}, tooltip: {callbacks: {title: i => at(i[0].parsed.x / 1000), label: c => ` ${num(c.parsed.y)}%`}}})}));
}

/* Events ---------------------------------------------------------------- */
function viewEvents() {
  const s = state, text = e => e.kind === "load_drop" ? `${clock(e.ts)} нагрузка пропала на ${e.seconds} с` : `${clock(e.ts)} не было связи ${span(e.seconds)}`;
  const l = s.live, sensors = [["Состояние", STATE[l.engine_state] || l.engine_state], ["Режим", l.mode], ["Давление масла", l.oil], ["Охлаждающая жидкость", l.coolant], ["Зарядный генератор", l.charger], ["Аккумулятор стартера", `${num(l.battery, 1)} В`], ["Наработка по контроллеру", `${num(l.hours, 1)} ч`], ["Выработка по контроллеру", `${num(l.energy)} кВт·ч`], ["Выработка по Deye", `${num(l.denergy, 1)} кВт·ч`]];
  return `<section class="card"><h2>Запуски</h2><div class="scroll"><table><tr><th>Начало</th><th>Длительность</th><th>кВт·ч</th><th>Пик, кВт</th><th>Пик L1/L2/L3, А</th><th>Перекос, средний</th><th style="text-align:left">Что было</th></tr>${s.runs.map(r => {
    const i = r.imbalance; return `<tr><td>${at(r.start)}</td><td>${r.end ? span(r.end - r.start) : "работает"}</td><td>${num(r.kwh)}</td><td>${num(r.p)}</td><td>${r.a.map(v => num(v)).join(" / ")}</td><td>${i ? `<b class="${i.mean >= s.imbalance_warn ? "over" : ""}">${num(i.mean)}%</b>` : "—"}</td><td class="wrap">${[...r.events.map(text), ...(r.loaded ? [] : ["без нагрузки"]), ...(i && i.above ? [`перекос выше ${num(s.imbalance_warn)}% ${i.above} мин`] : [])].map(esc).join("; ") || "без замечаний"}</td></tr>`; }).join("") || `<tr><td>Пока нет</td></tr>`}</table></div>
    <p class="muted small">Подробности есть за последние 10 дней до установки и дальше без ограничения. Более ранняя работа видна во вкладке «Часы».</p></section>
  <section class="card"><h2>Датчики контроллера</h2><div class="scroll"><table>${sensors.map(([k, v]) => `<tr><td>${k}</td><td>${esc(v)}</td></tr>`).join("")}</table></div><p class="muted small">Список аварий контроллера не показан: его адреса не подтверждены, и он ни разу не дал значения.</p></section>`;
}

/* Settings -------------------------------------------------------------- */
const FIELDS = [["tank_l", "Полный бак, л"], ["price_manual", "Своя цена дизеля, грн/л"], ["price_discount", "Скидка от цены КЛО, грн/л"], ["service_cost", "Одно ТО: масло, фильтры, работа, грн"], ["service_every_h", "ТО каждые, ч"], ["last_service_h", "Последнее ТО было на, ч (пусто: не было)"], ["purchase_cost", "Цена генератора, грн"], ["resource_h", "Ресурс до капремонта, ч"], ["imbalance_warn", "Предупреждать о перекосе от, %"]];
const NAMES = {engine_state: "Состояние двигателя", mode: "Режим", rpm: "Обороты", hours: "Моточасы", energy: "Выработка", fuel: "Уровень топлива", hz: "Частота", battery: "АКБ стартера", v1: "Напряжение L1", v2: "Напряжение L2", v3: "Напряжение L3", a1: "Ток L1", a2: "Ток L2", a3: "Ток L3", p: "Мощность", p1: "Мощность L1", p2: "Мощность L2", p3: "Мощность L3", coolant: "Охлаждающая жидкость", oil: "Давление масла", charger: "Зарядный генератор", dp: "Deye: мощность", dp1: "Deye: L1", dp2: "Deye: L2", dp3: "Deye: L3", dv1: "Deye: напряжение L1", dv2: "Deye: напряжение L2", dv3: "Deye: напряжение L3", denergy: "Deye: выработка"};
function viewSettings(d) {
  const s = d.settings, pick = (k, o) => `<select name="${k}">${o.map(([v, n]) => `<option value="${v}" ${s[k] === v ? "selected" : ""}>${esc(n)}</option>`).join("")}</select>`;
  return `<form id="form"><section class="card"><h2>Генератор и деньги</h2><div class="fields">
    <label>Модель${pick("profile", Object.entries(d.profiles))}</label><label>Расход считать${pick("fuel_basis", [["gauge", "по баку, измеренный"], ["sheet", "по паспорту"]])}</label><label>Цена дизеля${pick("price_mode", [["klo", "КЛО, автоматически"], ["manual", "своя"]])}</label>
    ${FIELDS.map(([k, n]) => `<label>${n}<input type="number" step="any" min="0" name="${k}" value="${s[k] ?? ""}"></label>`).join("")}</div>
    <p class="muted small">Обслуживание и износ входят в стоимость моточаса только после того, как указаны их цены. Ресурс ${num(s.resource_h)} ч взят для примера, это не паспортное значение.</p>
    <details><summary>Датчики Home Assistant</summary><div class="fields" style="margin-top:12px">${Object.entries(s.entities).map(([k, v]) => `<label>${NAMES[k] || k}: ${esc(d.values[k] ?? "—")}<input name="e:${k}" value="${esc(v)}"></label>`).join("")}</div></details>
    <div class="row end"><button class="primary">Сохранить</button><span id="saved" class="muted" role="status"></span></div></section></form>`;
}
async function save(ev) {
  ev.preventDefault();
  const out = {entities: {}};
  for (const el of ev.target.elements) { if (!el.name) continue;
    if (el.name.startsWith("e:")) out.entities[el.name.slice(2)] = el.value; else out[el.name] = el.type === "number" ? (el.value === "" ? (el.name === "last_service_h" ? null : 0) : Number(el.value)) : el.value; }
  try { await api("api/settings", out); fail(); $("#saved").textContent = "Сохранено"; } catch (e) { fail(e); }
}

/* Shell ----------------------------------------------------------------- */
const TABS = {now: [viewNow, drawNow], hours: [viewHours, drawHours], events: [viewEvents]};
const tab = () => TABS[location.hash.slice(1)] || ["fuel", "settings"].includes(location.hash.slice(1)) ? location.hash.slice(1) : "now";
async function render(refresh = false) {
  const name = tab();
  document.querySelectorAll("nav a").forEach(a => { const on = a.hash === "#" + name; a.classList.toggle("on", on); on ? a.setAttribute("aria-current", "page") : a.removeAttribute("aria-current"); });
  if (refresh && ["fuel", "settings"].includes(name)) return;  // forms are not redrawn under the hands
  try {
    if (!state) { state = await api("api/state"); $("#version").textContent = state.version; }
    if (name === "settings") { const d = await api("api/settings"); if (tab() !== name) return; drop(); $("#view").innerHTML = viewSettings(d); $("#form").onsubmit = save; }
    else if (name === "fuel") { const d = await api("api/fuel"); if (tab() !== name) return; fuel = d; drop(); $("#view").innerHTML = viewFuel(); drawFuel(); }
    else {
      state = await api("api/state");
      if (tab() !== name) return;
      drop();
      const y = scrollY; $("#view").innerHTML = TABS[name][0](); await TABS[name][1]?.(); scrollTo(0, y);
    }
    const bad = Object.values(state?.errors || {}); fail(bad.length ? bad.join(". ") : null);
  } catch (e) { fail(e); }
}
document.addEventListener("change", async ev => {
  const ts = ev.target.dataset?.refuel; if (!ts) return;
  try { fuel = await api("api/refuel", {ts: Number(ts), litres: ev.target.value === "" ? null : Number(ev.target.value)}); fail(); drop(); $("#view").innerHTML = viewFuel(); drawFuel(); } catch (e) { fail(e); }
});
const THEMES = {"": "Авто", light: "Светлая", dark: "Тёмная"};
function theme(next) { let t = document.documentElement.dataset.theme || ""; if (next) { t = {"": "light", light: "dark", dark: ""}[t]; if (t) document.documentElement.dataset.theme = t; else delete document.documentElement.dataset.theme; try { localStorage.setItem("generatorai-theme", t); } catch (e) {} render(); } $("#theme").textContent = THEMES[t]; }
$("#theme").onclick = () => theme(true); theme();
addEventListener("hashchange", () => render()); render();
setInterval(() => { if (!document.hidden) render(true); }, 15000);
