"use strict";

// Settings tab: edit settings, test the Home Assistant / Claude connections and every entity.

const SENSOR_GROUPS = [
  {
    title: "Battery & solar",
    rows: [
      { key: "battery_soc_sensor", label: "Battery SOC", hint: "%", kind: "numeric" },
      { key: "today_forecast_sensor", label: "Today solar forecast", hint: "kWh, e.g. Solcast forecast today", kind: "numeric" },
      { key: "tomorrow_forecast_sensor", label: "Tomorrow solar forecast", hint: "kWh", kind: "numeric" },
      { key: "pv_power_sensor", label: "PV power", hint: "W, current production (shows if the battery charges)", kind: "numeric" },
      { key: "pv_energy_sensor", label: "PV production today", hint: "kWh counter (optional, for accuracy %)", kind: "numeric" },
    ],
  },
  {
    title: "Consumption",
    rows: [
      { key: "load_power_sensor", label: "Load power", hint: "W (kW is converted)", kind: "numeric" },
      { key: "today_consumption_sensor", label: "Today consumption", hint: "kWh counter, resets at midnight", kind: "numeric" },
      { key: "grid_import_sensor", label: "Grid import today", hint: "kWh counter (needed for the Economy tab)", kind: "numeric" },
      { key: "battery_discharge_sensor", label: "Battery discharge today", hint: "kWh counter, e.g. Deye daily battery discharge (optional, for the Economy tab)", kind: "numeric" },
      { key: "bill_energy_sensor", label: "Grid energy meter", hint: "kWh, e.g. Shelly EM total energy – for the Monthly bill (empty = Grid import today)", kind: "numeric" },
    ],
  },
  {
    title: "Weather & outages",
    rows: [
      { key: "weather_entity", label: "Weather", hint: "weather.* entity (forecast) or a temperature sensor", kind: "weather" },
      { key: "outage_minutes_sensor", label: "Minutes to outage", hint: "optional, e.g. sensor.svitlo_kyiv_4_1_minutes_to_outage – probable outages are on while it shows a scheduled outage (off when unknown or 9999); charges the battery before it", kind: "numeric" },
      { key: "outage_duration_sensor", label: "Outage duration", hint: "optional, e.g. sensor.svitlo_..._longest_continuous_outage – how long the battery must last (tariff-aware charging)", kind: "text" },
      { key: "emergency_outage_sensor", label: "Emergency outages", hint: "optional, on while emergency outages are in effect – then tariffs are ignored and the battery is charged to the pre-outage SOC", kind: "text" },
      { key: "outage_hours_today_sensor", label: "Outage hours today", hint: "optional, e.g. sensor.dtek_..._outage_hours_today – scheduled hours without power today; with the hours recorded yesterday it decides strict mode", kind: "numeric" },
      { key: "grid_status_sensor", label: "Grid status", hint: "optional: is there grid power – binary_sensor (on = power), On-Grid / Off-Grid status, or grid voltage (V). Outages are recorded and planned for", kind: "text" },
    ],
  },
];
const SENSORS = SENSOR_GROUPS.flatMap((g) => g.rows);
const NUMBER_FIELDS = ["record_interval_minutes", "history_days", "detail_days", "local_llm_threads", "prediction_margin_percent", "min_soc_percent",
  "max_soc_percent", "apply_threshold_percent", "charge_all_soc_percent",
  "outage_precharge_minutes", "outage_precharge_soc_percent", "grid_charge_percent_per_hour", "solar_forecast_percent", "night_reserve_soc_percent",
  "outage_shift_hours", "strict_outage_hours", "strict_min_soc_percent", "balance_soc_above", "pv_room_percent", "prediction_strictness",
  "deye_hv_interval_seconds", "ext_charger_start_below", "ext_charger_stop_at", "hv_balance_start_soc", "hv_balance_restore_soc"];
const TEXT_FIELDS = ["battery_name", "notify_prefix", "claude_effort", "response_language", "extra_instructions", "tariff_currency", "program_time_marks", "prediction_engine", "claude_code_url", "openai_effort", "balance_time", "notify_quiet_from", "notify_quiet_to", "ext_charger_switch", "ext_charger_power_sensor", "ext_charger_grid_sensor", "ext_charger_soc_sensor", "ext_charger_battery_power_sensor", "ext_charger_charge_negative", "hv_balance_current_entity", "hv_balance_soc_sensor"];
const PRICE_FIELDS = ["battery_capacity_kwh", "ext_charger_grid_limit_kw", "ext_charger_grid_resume_kw", "ext_charger_grid_low_kw", "hv_balance_amps", "hv_balance_normal_amps"];

const ENGINE_HELP = {
  claude: "Claude reads all recorded history, weather, tariffs and outages and writes the plan. Needs internet and an API key; each prediction costs API tokens.",
  claude_code: "Claude gets the same data and instructions as with an API key, but runs through a Claude Code bridge on your own Claude subscription – no API key and no per-token bill. Takes a minute or two; if the bridge is down, that run falls back to the local fast engine.",
  openai: "ChatGPT gets the same data and instructions as Claude (history, weather, tariffs, outages) and writes the plan. Needs internet and an OpenAI API key; each prediction costs API tokens.",
  local_fast: "Runs inside the add-on with no internet and no AI: averages your most similar past days (weekday/weekend, temperature) and plans each program with fixed rules. Instant and light on the CPU.",
  local_llm: "Runs Qwen2.5 3B inside the add-on (no internet after the one-time model download): the local fast forecast is its input and the LLM writes the plan. Needs ~3 GB RAM and takes minutes per prediction on a small CPU.",
};

function updateEngineView() {
  const engine = field("prediction_engine").value;
  $("engineHelp").textContent = ENGINE_HELP[engine] || "";
  $("localLlmBox").hidden = engine !== "local_llm";
  $("claudeBox").hidden = engine !== "claude" && engine !== "claude_code";
  $("claudeKeyLabel").hidden = engine === "claude_code";
  $("claudeTestRow").hidden = engine === "claude_code";
  $("claudeCodeBox").hidden = engine !== "claude_code";
  $("openaiBox").hidden = engine !== "openai";
  if (engine === "local_llm") refreshLlmStatus();
}

let llmTimer = null;
async function refreshLlmStatus() {
  clearTimeout(llmTimer);
  let st;
  try {
    st = await api("api/local_llm");
  } catch (err) {
    showResult($("llmStatus"), "error", `✕ ${err.message}`);
    return;
  }
  const d = st.download;
  $("llmThreadsHint").textContent = `This machine has ${st.cpu_count} CPU cores.`;
  $("llmDownload").hidden = st.model || d.running;
  $("llmCancel").hidden = !d.running;
  $("llmDelete").hidden = !st.model;
  if (!st.runtime) {
    showResult($("llmStatus"), "error", "✕ llama.cpp is not built into this add-on image (check the add-on build log, then rebuild).");
  } else if (d.running) {
    const pct = d.total ? (d.done / d.total) * 100 : 0;
    showResult($("llmStatus"), "", `Downloading ${st.model_name}: ${fmtBytes(d.done)} of ${fmtBytes(d.total)}`,
      el("div", { class: "progress" }, el("div", { style: `width:${pct.toFixed(1)}%` })));
    llmTimer = setTimeout(refreshLlmStatus, 2000);
  } else if (st.model) {
    showResult($("llmStatus"), "ok", `✓ ${st.model_name} ready (${fmtBytes(st.model_bytes)}). It loads only while a prediction runs.`);
  } else {
    showResult($("llmStatus"), d.error ? "error" : "warn", d.error ? `✕ Download failed: ${d.error}` : `⚠ Model not downloaded yet (about 2 GB, stored in the add-on's /data, excluded from backups).`);
  }
}
const CHECKBOXES = ["notify_predictions", "notify_soc_changes", "notify_errors", "notify_bms_alarms", "notify_bms_critical",
  "ext_charger_feature", "hv_balance_feature", "balance_feature"];
const DAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"];
const PROGRAMS = 6;

const form = $("settingsForm");
const field = (name) => form.elements.namedItem(name);
let settingsLoaded = false;

// Appliances: a list the user builds with + / −. Each row keeps its id (database key)
// in data-id; new rows get an id from the server when saved.
const MAX_APPLIANCES = 12;

function applianceRow(appliance = {}) {
  const row = el("div", { class: "appliance-row" });
  row.dataset.id = appliance.id || "";
  const name = el("input", { type: "text", placeholder: "Name, e.g. Heat pump", maxlength: "40", "data-role": "name" });
  name.value = appliance.name || "";
  // Emoji before the name everywhere on the dashboard: pick one from the list or type/paste any.
  const icon = el("input", { type: "text", list: "applianceIcons", maxlength: "8", placeholder: "🔌", class: "icon-input", "data-role": "icon", title: "Emoji shown before the name – pick from the list or paste any" });
  icon.value = appliance.icon || "";
  const entityInput = el("input", { type: "text", list: "entityList", placeholder: "sensor.example_power", autocomplete: "off", spellcheck: "false", "data-role": "entity" });
  entityInput.value = appliance.entity || "";
  const energyInput = el("input", { type: "text", list: "entityList", placeholder: "optional: sensor.example_energy", autocomplete: "off", spellcheck: "false", "data-role": "energy" });
  energyInput.value = appliance.energy_entity || "";
  const energyResult = el("div", { class: "result" });
  const energyTestRow = { querySelector: (sel) => (sel === "input" ? energyInput : energyResult), dataset: { kind: "numeric" } };
  energyInput.addEventListener("change", () => energyInput.value.trim() ? testEntity(energyTestRow) : energyResult.replaceChildren());
  const temp = el("input", { type: "checkbox", "data-role": "temp" });
  temp.checked = !!appliance.temperature_dependent;
  const result = el("div", { class: "result" });
  const test = el("button", { type: "button", class: "secondary" }, "Test");
  const remove = el("button", { type: "button", class: "secondary remove", title: "Remove this appliance", "aria-label": "Remove appliance" }, "−");
  const testRow = { querySelector: (sel) => (sel === "input" ? entityInput : result), dataset: { kind: "numeric" } };
  test.addEventListener("click", () => testEntity(testRow));
  entityInput.addEventListener("change", () => testEntity(testRow));
  remove.addEventListener("click", () => {
    row.remove();
    renumberAppliances();
  });
  row.append(
    el("div", { class: "appliance-fields" },
      el("label", {}, "Emoji", icon),
      el("label", {}, "Name", name),
      el("label", {}, "Power sensor", entityInput),
      el("label", { title: "kWh counter for the monthly bill (total, daily or monthly – resets are handled). Without it the bill integrates the power sensor." }, "Energy sensor (kWh)", energyInput),
      el("label", { class: "inline-row temp-toggle", title: "Heats or cools the house, so its use follows the outdoor temperature" }, temp, "Depends on outdoor temperature"),
      el("span", { class: "appliance-buttons" }, test, remove)),
    result,
    energyResult,
  );
  if (appliance.entity) testEntity(testRow);
  if (appliance.energy_entity) testEntity(energyTestRow);
  return row;
}

// Field names carry the row index so validation errors ("appliances.2.entity") find their input.
function renumberAppliances() {
  const rows = [...$("applianceRows").children];
  rows.forEach((row, i) => {
    row.querySelector('[data-role="name"]').name = `appliances.${i}.name`;
    row.querySelector('[data-role="entity"]').name = `appliances.${i}.entity`;
    row.querySelector('[data-role="energy"]').name = `appliances.${i}.energy_entity`;
  });
  $("addAppliance").disabled = rows.length >= MAX_APPLIANCES;
  if (!rows.length) $("applianceRows").replaceChildren();
}

// Batteries for the Battery health tab, each of a kind:
//   DIY battery – its own BMS (JK BMS …), entities found by their prefix (bms0, bms1, …)
//   HV battery  – Deye HV (BOS-G …), packs read from the inverter registers via Solarman
//   Low voltage battery – entities picked one by one (SOC, voltage, …)
const MAX_BATTERIES = 20;
const BATTERY_KINDS = [["diy", "DIY battery"], ["hv", "HV battery"], ["lv", "Low voltage battery"]];
const LV_FIELDS = [["soc", "SOC", "%"], ["voltage", "Voltage", "V"], ["current", "Current", "A"], ["power", "Power", "W"],
  ["temperature", "Temperature", "°C"], ["soh", "SOH", "%"], ["cycles", "Cycles", ""]];
const entityInput = (placeholder, value, role) => {
  const input = el("input", { type: "text", list: "entityList", placeholder, autocomplete: "off", spellcheck: "false", "data-role": role });
  input.value = value || "";
  return input;
};

function batteryRow(battery = {}) {
  const row = el("div", { class: "appliance-row battery-row" });
  const kind = el("select", { "data-role": "kind" }, ...BATTERY_KINDS.map(([v, t]) => el("option", { value: v }, t)));
  kind.value = battery.kind || "diy";
  const name = el("input", { type: "text", placeholder: "Name, e.g. Battery 1", maxlength: "40", "data-role": "name" });
  name.value = battery.name || "";
  const prefix = el("input", { type: "text", placeholder: "bms0", maxlength: "40", autocomplete: "off", spellcheck: "false", "data-role": "prefix" });
  prefix.value = battery.prefix || "";
  // DIY: typing a name like "BMS3" fills in the prefix bms3 (while the prefix still follows the name).
  let followName = !battery.prefix || battery.prefix === (battery.name || "").toLowerCase().replace(/[^a-z0-9_]/g, "");
  name.addEventListener("input", () => {
    if (!followName || kind.value !== "diy") return;
    prefix.value = name.value.trim().toLowerCase().replace(/[^a-z0-9_]/g, "");
  });
  name.addEventListener("change", () => followName && kind.value === "diy" && prefix.dispatchEvent(new Event("change")));
  prefix.addEventListener("input", () => (followName = false));
  const prefixLabel = el("label", {}, "Entity prefix", prefix);

  // HV battery
  const hvEntity = entityInput("sensor.deye_battery_soc", battery.entity, "hv_entity");
  const hvPacks = el("select", { "data-role": "hv_packs" },
    el("option", { value: "0" }, "Auto (as the inverter reports)"), el("option", { value: "1" }, "1 – one battery port"),
    el("option", { value: "2" }, "2 – BAT1 and BAT2"));
  hvPacks.value = String(Math.min(2, battery.packs || 0));
  const hvBox = el("div", { class: "battery-kind-fields" },
    el("label", { title: "Any entity of the Deye inverter's Solarman device – it identifies the device" }, "Solarman inverter entity", hvEntity),
    el("label", { title: "Battery stacks (PDU with its modules); 0 = the number the inverter reports (register 0x2712)" }, "Battery stacks", hvPacks));

  // Low voltage battery
  const lvInputs = Object.fromEntries(LV_FIELDS.map(([k, label, u]) => [k, entityInput(`${label}${u ? ` (${u})` : ""} – optional`, battery.entities?.[k], `lv_${k}`)]));
  const lvBox = el("div", { class: "battery-kind-fields lv" }, ...LV_FIELDS.map(([k, label]) => el("label", {}, label, lvInputs[k])));

  const hint = el("div", { class: "hint" });
  const result = el("div", { class: "result" });
  const test = el("button", { type: "button", class: "secondary" }, "Test");
  const remove = el("button", { type: "button", class: "secondary remove", title: "Remove this battery", "aria-label": "Remove battery" }, "−");

  const show = (fresh = false) => {
    const k = kind.value;
    prefixLabel.firstChild.textContent = k === "hv" ? "Sensor prefix" : "Entity prefix";
    prefix.placeholder = k === "hv" ? "deye_hv" : "bms0";
    prefixLabel.hidden = k === "lv";
    prefixLabel.title = k === "hv" ? "BatteryAI publishes sensor.<prefix>1_…, <prefix>2_… for the packs" : "The part between sensor. and _battery_voltage, e.g. bms0";
    if (fresh && k === "hv" && (!prefix.value || /^bms\d*$/.test(prefix.value))) prefix.value = "deye_hv";
    hvBox.hidden = k !== "hv";
    lvBox.hidden = k !== "lv";
    test.textContent = k === "hv" ? "Read registers" : "Test";
    hint.textContent = {
      diy: "Your own BMS in Home Assistant (JK BMS …): its sensors are found by the prefix – sensor.bms0_battery_voltage, sensor.bms0_cell_voltage_01, binary_sensor.bms0_alarm_…",
      hv: "Deye HV battery (BOS-G …): BatteryAI reads every pack from the inverter registers through the Solarman integration, checks the values and publishes its own sensors sensor.<prefix>1_…, <prefix>2_… – shown per pack with the raw registers.",
      lv: "Low voltage battery: pick its entities one by one, e.g. the inverter's Battery BMS sensors (SOC, voltage, current, temperature).",
    }[k];
    result.replaceChildren();
    result.className = "result";
  };
  kind.addEventListener("change", () => show(true));

  const check = async () => {
    result.className = "result";
    const k = kind.value;
    if (k === "hv") {
      if (!hvEntity.value.trim()) return showResult(result, "warn", "⚠ Enter an entity of the Solarman inverter first.");
      result.textContent = "Reading the battery registers through the Solarman integration…";
      try {
        const r = await api("api/deye_hv/read", { method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ entity: hvEntity.value.trim(), packs: Number(hvPacks.value) || 0, prefix: prefix.value.trim() || "deye_hv", name: name.value.trim() }) });
        if (r.error || !Array.isArray(r.packs)) throw new Error(r.error || "no answer from the add-on");
        const lines = (r.packs || []).map((p) => {
          const v = p.values;
          const val = (key, d = 1) => (v[key]?.ok ? `${fmt(v[key].value, d)} ${v[key].unit}` : "?");
          const bad = Object.values(v).filter((x) => x.register !== null && !x.ok).length;
          return el("div", {}, `Stack ${p.n}${p.serial ? ` (${p.serial})` : ""}: ${val("battery_voltage", 2)} · SOC ${val("battery_capacity_state_of_charge", 0)} · `
            + `cells ${val("min_cell_voltage", 3)}–${val("max_cell_voltage", 3)} · ${val("temperature", 1)} · ${val("module_count", 0)} modules`
            + (bad ? ` · ${bad} implausible – see the raw registers on the Battery health tab` : " · all plausible"));
        });
        showResult(result, "ok", `✓ The inverter reports ${r.reported_packs} stack(s); read ${(r.packs || []).length}.`, ...lines);
      } catch (err) {
        showResult(result, "error", `✕ ${err.message}`);
      }
      return;
    }
    if (k === "lv") {
      const entities = Object.fromEntries(Object.entries(lvInputs).map(([key, i]) => [key, i.value.trim()]).filter(([, v]) => v));
      if (!Object.keys(entities).length) return showResult(result, "warn", "⚠ Pick at least one entity.");
      try {
        const r = await api("api/batteries/test_lv", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ entities }) });
        const parts = LV_FIELDS.filter(([key]) => r.values[key]).map(([key, label]) => `${label} ${r.values[key].available ? `${fmt(r.values[key].value, 2)} ${r.values[key].unit}` : "unavailable"}`);
        showResult(result, r.missing.length ? "warn" : "ok", `${r.missing.length ? "⚠" : "✓"} ${parts.join(" · ") || "no values"}`
          + (r.missing.length ? ` · not found: ${r.missing.join(", ")}` : ""));
      } catch (err) {
        showResult(result, "error", `✕ ${err.message}`);
      }
      return;
    }
    const value = prefix.value.trim();
    if (!value) return result.replaceChildren();
    result.textContent = "Looking for its entities…";
    const r = await api(`api/batteries?prefix=${encodeURIComponent(value)}`).catch((err) => ({ error: err.message }));
    if (r.error) {
      result.className = "result error";
      result.textContent = `✕ ${r.error}`;
    } else if (!r.found) {
      result.className = "result error";
      result.textContent = `✕ Nothing found for sensor.${r.prefix}_… / binary_sensor.${r.prefix}_…`;
    } else {
      result.className = "result ok";
      result.textContent = `✓ ${[r.main.join(", "), `${r.cells} cells`, `${r.alarms} alarms`, r.temperatures ? `${r.temperatures} temperatures` : ""].filter(Boolean).join(" · ")}`;
    }
  };
  test.addEventListener("click", check);
  prefix.addEventListener("change", () => kind.value === "diy" && check());
  remove.addEventListener("click", () => {
    row.remove();
    renumberBatteries();
  });
  row.append(
    el("div", { class: "appliance-fields battery-fields" },
      el("label", {}, "Type", kind),
      el("label", {}, "Name", name),
      prefixLabel,
      el("span", { class: "appliance-buttons" }, test, remove)),
    hvBox, lvBox, hint, result,
  );
  show();
  if (kind.value === "diy" && battery.prefix) check();
  return row;
}

function renumberBatteries() {
  const rows = [...$("batteryRows").children];
  rows.forEach((row, i) => {
    row.querySelector('[data-role="name"]').name = `batteries.${i}.name`;
    row.querySelector('[data-role="prefix"]').name = `batteries.${i}.prefix`;
    row.querySelector('[data-role="hv_entity"]').name = `batteries.${i}.entity`;
    row.querySelector('[data-role="hv_packs"]').name = `batteries.${i}.packs`;
    for (const [k] of LV_FIELDS) row.querySelector(`[data-role="lv_${k}"]`).name = `batteries.${i}.entities.${k}`;
  });
  $("addBattery").disabled = rows.length >= MAX_BATTERIES;
}

function fillBatteries(list) {
  $("batteryRows").replaceChildren(...list.map((b) => batteryRow(b)));
  renumberBatteries();
  // No batteries yet: pre-add BMS0 when Home Assistant has bms0 entities (JK BMS naming).
  if (!list.length) {
    api("api/batteries?prefix=bms0").then((r) => {
      if (r?.found && !$("batteryRows").children.length) {
        $("batteryRows").append(batteryRow({ name: "BMS0", prefix: "bms0" }));
        renumberBatteries();
      }
    }).catch(() => {});
  }
}

function readBatteries() {
  return [...$("batteryRows").children].map((row) => {
    const get = (role) => row.querySelector(`[data-role="${role}"]`).value.trim();
    const kind = get("kind");
    const out = { kind, name: get("name"), prefix: get("prefix") };
    if (kind === "hv") Object.assign(out, { entity: get("hv_entity"), packs: Number(get("hv_packs")) || 0 });
    if (kind === "lv") out.entities = Object.fromEntries(LV_FIELDS.map(([k]) => [k, get(`lv_${k}`)]).filter(([, v]) => v));
    return out;
  });
}

// "+ Add battery" continues from the previous battery: bms0 → bms1 → bms2 (every sensor of the
// new battery is the previous one's with the number + 1), "Battery 1" → "Battery 2".
const nextNumbered = (text, fallback) => {
  const match = /^(.*?)(\d+)(\D*)$/.exec(text || "");
  return match ? `${match[1]}${String(Number(match[2]) + 1).padStart(match[2].length, "0")}${match[3]}` : fallback;
};

$("addBattery").addEventListener("click", () => {
  // Continues from the last DIY battery (a new row is a DIY battery; change its Type for others).
  const last = readBatteries().filter((b) => b.kind === "diy").pop() || null;
  const prefix = last ? nextNumbered(last.prefix, "") : "bms0";
  const name = last ? nextNumbered(last.name, prefix.toUpperCase()) : "BMS0";
  $("batteryRows").append(batteryRow({ name, prefix }));
  renumberBatteries();
});

// Suggestions for the appliance emoji field.
const APPLIANCE_ICONS = ["🚗", "🔌", "♨️", "🔥", "🌡️", "❄️", "💧", "🚿", "🛁", "🧺", "🍳", "💡", "🖥️", "⚡", "🏠", "🏭", "🌀", "🐟", "🏊", "🚜"];
if (!document.getElementById("applianceIcons")) {
  document.body.append(el("datalist", { id: "applianceIcons" }, ...APPLIANCE_ICONS.map((i) => el("option", { value: i }))));
}

function fillAppliances(list) {
  $("applianceRows").replaceChildren(...list.map((a) => applianceRow(a)));
  renumberAppliances();
}

function readAppliances() {
  return [...$("applianceRows").children].map((row) => ({
    id: row.dataset.id,
    name: row.querySelector('[data-role="name"]').value.trim(),
    entity: row.querySelector('[data-role="entity"]').value.trim(),
    energy_entity: row.querySelector('[data-role="energy"]').value.trim(),
    temperature_dependent: row.querySelector('[data-role="temp"]').checked,
    icon: row.querySelector('[data-role="icon"]').value.trim(),
  }));
}

$("addAppliance").addEventListener("click", () => {
  const row = applianceRow();
  $("applianceRows").append(row);
  renumberAppliances();
  row.querySelector('[data-role="name"]').focus();
});

// Tariffs: a list with + / −. Each has a name, a price and time windows; exactly one is
// "all other times" (radio button).
const MAX_TARIFFS = 8;

function tariffRow(tariff = {}) {
  const row = el("div", { class: "tariff-row" });
  const name = el("input", { type: "text", placeholder: "Name, e.g. Night", maxlength: "30", "data-role": "name" });
  name.value = tariff.name || "";
  const price = el("input", { type: "number", min: "0", step: "0.0001", placeholder: "0.00", "data-role": "price" });
  price.value = tariff.price ?? "";
  const windows = el("input", { type: "text", placeholder: "23:00-07:00", "data-role": "windows" });
  windows.value = (tariff.windows || []).join(", ");
  const isDefault = el("input", { type: "radio", name: "tariff_default", "data-role": "default" });
  isDefault.checked = !!tariff.default;
  const sync = () => {
    windows.disabled = isDefault.checked;
    if (isDefault.checked) windows.value = "";
    windows.placeholder = isDefault.checked ? "all other times" : "23:00-07:00";
  };
  isDefault.addEventListener("change", () => $("tariffRows").querySelectorAll('[data-role="default"]').forEach((r) => r.dispatchEvent(new Event("sync"))));
  isDefault.addEventListener("sync", sync);
  const remove = el("button", { type: "button", class: "secondary remove", title: "Remove this tariff", "aria-label": "Remove tariff" }, "−");
  remove.addEventListener("click", () => {
    row.remove();
    renumberTariffs();
  });
  row.append(
    el("label", {}, "Name", name),
    el("label", {}, "Price per kWh", price),
    el("label", { class: "tariff-windows" }, "Time windows", windows),
    el("label", { class: "inline-row temp-toggle" }, isDefault, el("span", { "data-role": "default-label" }, "All other times")),
    el("span", { class: "appliance-buttons" }, remove),
  );
  sync();
  return row;
}

function renumberTariffs() {
  const rows = [...$("tariffRows").children];
  rows.forEach((row, i) => {
    row.querySelector('[data-role="name"]').name = `tariffs.${i}.name`;
    row.querySelector('[data-role="price"]').name = `tariffs.${i}.price`;
    row.querySelector('[data-role="windows"]').name = `tariffs.${i}.windows`;
  });
  $("addTariff").disabled = rows.length >= MAX_TARIFFS;
  // A single tariff is one price at all times: it is the "all other times" tariff and
  // cannot be removed.
  const single = rows.length === 1;
  rows.forEach((row) => {
    const radio = row.querySelector('[data-role="default"]');
    if (single && !radio.checked) {
      radio.checked = true;
      radio.dispatchEvent(new Event("change"));
    }
    radio.disabled = single;
    row.querySelector('[data-role="windows"]').placeholder = radio.checked ? (single ? "all day" : "all other times") : "23:00-07:00";
    row.querySelector(".remove").disabled = single;
    row.querySelector('[data-role="default-label"]').textContent = single ? "All day" : "All other times";
  });
}

function fillTariffs(list) {
  $("tariffRows").replaceChildren(...list.map((t) => tariffRow(t)));
  renumberTariffs();
}

function readTariffs() {
  return [...$("tariffRows").children].map((row) => ({
    name: row.querySelector('[data-role="name"]').value.trim(),
    price: row.querySelector('[data-role="price"]').value.trim(),
    windows: row.querySelector('[data-role="windows"]').value.trim(),
    default: row.querySelector('[data-role="default"]').checked,
  }));
}

$("addTariff").addEventListener("click", () => {
  const row = tariffRow();
  $("tariffRows").append(row);
  renumberTariffs();
  row.querySelector('[data-role="name"]').focus();
});

// Rendering ----------------------------------------------------------------------

function entityRow({ name, label, hint, kind }) {
  const input = el("input", {
    type: "text",
    name,
    list: "entityList",
    placeholder: kind === "weather" ? "weather.home" : kind === "switch" ? "switch.example" : "sensor.example",
    autocomplete: "off",
    spellcheck: "false",
  });
  const result = el("div", { class: "result" });
  const button = el("button", { type: "button", class: "secondary" }, "Test");
  const row = el(
    "div",
    { class: "entity-row" },
    el("div", { class: "name" }, label, hint ? el("span", { class: "hint" }, hint) : null),
    input,
    button,
    result,
  );
  row.dataset.kind = kind;
  button.addEventListener("click", () => testEntity(row));
  input.addEventListener("change", () => testEntity(row));
  return row;
}

function buildForm() {
  $("sensorRows").replaceChildren(
    ...SENSOR_GROUPS.flatMap((group) => [
      el("h3", { class: "group-title" }, group.title),
      ...group.rows.map((s) => entityRow({ name: s.key, ...s })),
    ]),
  );
  const blocks = [];
  for (let slot = 1; slot <= PROGRAMS; slot++) {
    blocks.push(
      el(
        "div",
        { class: "program-block" },
        el("h3", {}, `Program ${slot}`),
        entityRow({ name: `deye_programs.${slot}.time_entity`, label: "Start time", hint: "time / select / sensor", kind: "time" }),
        entityRow({ name: `deye_programs.${slot}.soc_entity`, label: "SOC capacity", hint: "% (number or select)", kind: "numeric" }),
        entityRow({ name: `deye_programs.${slot}.charge_entity`, label: "Grid charge", hint: "optional. A switch = grid charge only. A charge-source select (Disabled / Grid / Generator / Both) = Grid and Gen toggles on the dashboard; predictions only change its grid part", kind: "switch" }),
      ),
    );
  }
  $("programRows").replaceChildren(...blocks);
  $("weekendDays").replaceChildren(
    ...DAYS.map((day) =>
      el("label", {}, el("input", { type: "checkbox", name: "weekend_days", value: day }), day[0].toUpperCase() + day.slice(1)),
    ),
  );
  field("analysis_times_list").addEventListener("input", schedulePreview);
}

function fillForm(s) {
  for (const key of [...TEXT_FIELDS, ...NUMBER_FIELDS, ...PRICE_FIELDS, ...SENSORS.map((x) => x.key)]) field(key).value = s[key] ?? "";
  fillTariffs(s.tariffs || []);
  fillAppliances(s.appliances || []);
  fillBatteries(s.batteries || []);
  strictnessText();
  field("analysis_times_list").value = (s.analysis_times_list || []).join(", ");
  field("notify_services").value = (s.notify_services || []).join(", ");
  for (const key of CHECKBOXES) {
    field(key).checked = !!s[key];
    field(key).dispatchEvent(new Event("change")); // "Enabled" ticks dim their card
  }
  updateEngineView();
  field("claude_api_key").value = "";
  field("ha_token").value = "";
  field("ha_url").value = s.ha_url || "";
  $("haTokenHint").textContent = s.ha_token_set ? "A token is saved. Leave empty to keep it." : "Home Assistant → your profile → Security → Long-lived access tokens.";
  loadModels().then((data) => {
    fillModelSelect(field("claude_model"), data.models, s.claude_model);
    $("modelHint").textContent = data.live ? "Models available to your API key." : data.error ? `Could not list models: ${data.error}` : "Save an API key to list the models it can use.";
    fillModelSelect(field("openai_model"), data.openai_models || [], s.openai_model);
    $("openaiModelHint").textContent = data.openai_live ? "Models available to your API key." : data.openai_error ? `Could not list models: ${data.openai_error}` : "Save an API key to list the models it can use.";
  });
  field("claude_code_token").value = "";
  $("claudeCodeTokenHint").textContent = s.claude_code_token_set ? "A token is saved. Leave empty to keep it." : "No token saved yet.";
  field("openai_api_key").value = "";
  $("openaiKeyHint").textContent = s.openai_api_key_set ? "A key is saved. Leave empty to keep it." : "No key saved yet.";
  $("apiKeyHint").textContent = s.claude_api_key_set ? "A key is saved. Leave empty to keep it." : "No key saved yet.";
  form.querySelectorAll('input[name="weekend_days"]').forEach((box) => {
    box.checked = s.weekend_days.includes(box.value);
  });
  for (let slot = 1; slot <= PROGRAMS; slot++) {
    const program = s.deye_programs[slot - 1] || {};
    for (const key of ["time_entity", "soc_entity", "charge_entity"]) field(`deye_programs.${slot}.${key}`).value = program[key] || "";
  }
  $("importDays").value = Math.min(s.history_days, 10);
  schedulePreview();
}

function readForm() {
  const value = (n) => field(n).value.trim();
  const data = {
    weekend_days: [...form.querySelectorAll('input[name="weekend_days"]:checked')].map((b) => b.value),
    analysis_times_list: value("analysis_times_list"),
    notify_services: value("notify_services"),
    tariffs: readTariffs(),
    appliances: readAppliances(),
    batteries: readBatteries(),
    deye_programs: [],
  };
  for (const key of TEXT_FIELDS) data[key] = value(key);
  if (field("claude_model").value) data.claude_model = field("claude_model").value;
  if (field("openai_model").value) data.openai_model = field("openai_model").value;
  for (const key of NUMBER_FIELDS) data[key] = Number(value(key));
  for (const key of PRICE_FIELDS) data[key] = value(key);
  for (const key of CHECKBOXES) data[key] = field(key).checked;
  if (value("claude_api_key")) data.claude_api_key = value("claude_api_key");
  if (value("ha_token")) data.ha_token = value("ha_token");
  data.ha_url = value("ha_url");
  if (value("openai_api_key")) data.openai_api_key = value("openai_api_key");
  if (value("claude_code_token")) data.claude_code_token = value("claude_code_token");
  for (const s of SENSORS) data[s.key] = value(s.key);
  for (let slot = 1; slot <= PROGRAMS; slot++) {
    data.deye_programs.push({
      time_entity: value(`deye_programs.${slot}.time_entity`),
      soc_entity: value(`deye_programs.${slot}.soc_entity`),
      charge_entity: value(`deye_programs.${slot}.charge_entity`),
    });
  }
  return data;
}

function schedulePreview() {
  const times = field("analysis_times_list").value.split(/[,;]/).map((t) => t.trim()).filter(Boolean);
  $("schedulePreview").textContent = times.length ? `${times.length} run(s) a day: ${times.join(", ")}` : "No runs scheduled";
}

$("spreadApply").addEventListener("click", () => {
  const count = Math.max(1, Math.min(24, Number($("spreadCount").value) || 1));
  const [h, m] = ($("spreadStart").value || "12:00").split(":").map(Number);
  const start = h * 60 + m;
  field("analysis_times_list").value = [...new Set(Array.from({ length: count }, (_, i) => (start + Math.round((i * 1440) / count)) % 1440))]
    .sort((a, b) => a - b)
    .map((t) => `${String(Math.floor(t / 60)).padStart(2, "0")}:${String(t % 60).padStart(2, "0")}`)
    .join(", ");
  schedulePreview();
});

// Results ------------------------------------------------------------------------

function showResult(target, cls, ...parts) {
  target.className = `result ${cls}`;
  target.replaceChildren(...parts);
}

function ago(iso) {
  if (!iso) return "";
  const minutes = Math.round((Date.now() - new Date(iso).getTime()) / 60000);
  if (minutes < 1) return "updated just now";
  if (minutes < 120) return `updated ${minutes} min ago`;
  return `updated ${Math.round(minutes / 60)} h ago`;
}

async function testEntity(row) {
  const input = row.querySelector("input");
  const result = row.querySelector(".result");
  const entityId = input.value.trim();
  input.classList.remove("invalid");
  if (!entityId) {
    showResult(result, "", "Not configured");
    return;
  }
  showResult(result, "", "Testing…");
  try {
    const r = await api(`api/test/entity?entity_id=${encodeURIComponent(entityId)}&kind=${row.dataset.kind}`);
    const details = [r.detail, r.friendly_name, ago(r.last_updated)].filter(Boolean).join(" · ");
    if (r.error) {
      showResult(result, "error", `✕ ${r.error}`);
    } else {
      const value = el("span", { class: "value" }, `${r.state}${r.unit ? " " + r.unit : ""}`);
      showResult(result, r.ok ? "ok" : "warn", r.ok ? "✓ " : "⚠ ", value, details ? ` · ${details}` : "", r.warning ? ` — ${r.warning}` : "");
    }
  } catch (err) {
    showResult(result, "error", `✕ Could not run the test: ${err.message}`);
  }
}

function testAllEntities() {
  form.querySelectorAll(".entity-row").forEach((row) => testEntity(row));
}

async function testHa() {
  const result = $("haResult");
  showResult(result, "", "Testing…");
  try {
    const r = await api("api/test/ha");
    $("haStandalone").hidden = r.standalone === false;  // the add-on needs no URL or token
    if (r.ok) {
      showResult(result, "ok", `✓ Connected to Home Assistant ${r.version || ""}`.trim(),
        r.location_name ? ` (${r.location_name})` : "", r.time_zone ? ` · time zone ${r.time_zone}` : "",
        ` · token from ${r.token_source}`);
    } else {
      showResult(result, "error", `✕ ${r.error}`, ` (API ${r.url}, token from ${r.token_source})`);
    }
  } catch (err) {
    showResult(result, "error", `✕ Could not run the test: ${err.message}`);
  }
}

async function postJson(path, body) {
  return api(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body || {}) });
}

async function testClaude() {
  const result = $("claudeResult");
  showResult(result, "", "Testing…");
  try {
    const r = await postJson("api/test/claude", { api_key: field("claude_api_key").value.trim(), model: field("claude_model").value.trim() });
    if (r.ok) showResult(result, "ok", "✓ API key works · ", el("span", { class: "value" }, r.display_name || r.model), ` (${r.model})`);
    else showResult(result, "error", `✕ ${r.error}`);
  } catch (err) {
    showResult(result, "error", `✕ Could not run the test: ${err.message}`);
  }
}

async function testClaudeCode() {
  const result = $("claudeCodeResult");
  showResult(result, "", "Testing…");
  try {
    const r = await postJson("api/test/claude_code", { url: field("claude_code_url").value.trim(), token: field("claude_code_token").value.trim() });
    if (r.ok) showResult(result, "ok", "✓ Bridge answers and accepts the token");
    else showResult(result, "error", `✕ ${r.error}`);
  } catch (err) {
    showResult(result, "error", `✕ Could not run the test: ${err.message}`);
  }
}

async function testOpenai() {
  const result = $("openaiResult");
  showResult(result, "", "Testing…");
  try {
    const r = await postJson("api/test/openai", { api_key: field("openai_api_key").value.trim(), model: field("openai_model").value.trim() });
    if (r.ok) showResult(result, "ok", "✓ API key works · ", el("span", { class: "value" }, r.model));
    else showResult(result, "error", `✕ ${r.error}`);
  } catch (err) {
    showResult(result, "error", `✕ Could not run the test: ${err.message}`);
  }
}

async function testNotify(critical = false) {
  const result = $("notifyResult");
  const services = field("notify_services").value.split(",").map((s) => s.trim()).filter(Boolean);
  if (!services.length) {
    showResult(result, "error", "✕ Enter a notify service first.");
    return;
  }
  showResult(result, "", "Sending…");
  const outcomes = await Promise.all(services.map((service) => postJson("api/test/notify", { service, prefix: field("notify_prefix").value, critical }).catch((err) => ({ error: err.message }))));
  const failed = outcomes.map((r, i) => (r.ok ? null : `${services[i]}: ${r.error}`)).filter(Boolean);
  if (failed.length) showResult(result, "error", `✕ ${failed.join("; ")}`);
  else showResult(result, "ok", `✓ Sent to ${services.join(", ")}. Check your phone.`
    + (critical ? " A critical alert sounds even in Silent mode – if it did not, allow Critical Alerts: iPhone Settings → Notifications → Home Assistant → Critical Alerts." : ""));
}

async function importHistory() {
  const result = $("importResult");
  const days = Number($("importDays").value) || 10;
  if (!confirm(`Replace BatteryAI's readings of the last ${days} days with Home Assistant history?`)) return;
  const r = await postJson("api/history/import", { days }).catch((err) => ({ error: err.message }));
  if (r.error) {
    showResult(result, "error", `✕ ${r.error}`);
    return;
  }
  showResult(result, "", "Importing…");
  const poll = async () => {
    const s = await api("api/status").catch(() => null);
    const imp = s?.history_import;
    if (imp?.running) {
      showResult(result, "", `Importing… ${imp.done ?? 0}/${imp.total ?? "?"} entities (${imp.current || ""})`);
      setTimeout(poll, 2000);
    } else if (imp?.error) {
      showResult(result, "error", `✕ ${imp.error}`);
    } else if (imp?.result) {
      const failed = Object.entries(imp.result.failed || {});
      showResult(result, failed.length ? "warn" : "ok",
        `✓ Imported ${imp.result.readings} readings (${imp.result.entities} entities)`,
        failed.length ? ` — failed: ${failed.map(([e, m]) => `${e} (${m})`).join(", ")}` : "");
    }
  };
  setTimeout(poll, 1000);
}

async function loadEntities() {
  try {
    const list = await api("api/entities");
    $("entityList").replaceChildren(
      ...list.map((e) => el("option", { value: e.entity_id }, `${e.name || e.entity_id} — ${e.state}${e.unit ? " " + e.unit : ""}`)),
    );
  } catch (err) {
    // The HA connection test above shows the reason.
  }
  try {
    const services = await api("api/notify_services");
    $("notifyList").replaceChildren(...services.map((s) => el("option", { value: s.service }, s.phone ? "📱 phone" : s.name || "")));
    const phones = services.filter((s) => s.phone).map((s) => s.service);
    $("notifyHint").textContent = phones.length
      ? `Phones found: ${phones.join(", ")}`
      : "No phones found. Install the Home Assistant Companion app on your phone; it then appears as mobile_app_…";
  } catch (err) {
    // ignore; the field still accepts typed names
  }
}

// Save ---------------------------------------------------------------------------

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  const result = $("saveResult");
  form.querySelectorAll(".invalid").forEach((i) => i.classList.remove("invalid"));
  $("saveSettings").disabled = true;
  showResult(result, "", "Saving…");
  try {
    const resp = await fetch("api/settings", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(readForm()),
    });
    const body = await resp.json();
    if (resp.status === 400) {
      const messages = Object.entries(body.errors).map(([key, msg]) => {
        field(key)?.classList.add("invalid");
        return `${key.replace(/_/g, " ")}: ${msg}`;
      });
      showResult(result, "error", `✕ ${messages.join("; ")}`);
      form.querySelectorAll(".invalid").forEach((i) => i.closest("section.card")?.classList.remove("folded"));  // show errors in folded cards
      form.querySelector(".invalid")?.scrollIntoView({ behavior: "smooth", block: "center" });
    } else if (!resp.ok) {
      showResult(result, "error", `✕ HTTP ${resp.status}`);
    } else {
      await loadModels(true);
      fillForm(body);
      initModelSelect(true);
      if (status) status.battery_name = body.battery_name;
      renderBankName();
      showResult(result, "ok", "✓ Saved and applied");
    }
  } catch (err) {
    showResult(result, "error", `✕ ${err.message}`);
  } finally {
    $("saveSettings").disabled = false;
  }
});

field("prediction_engine").addEventListener("change", updateEngineView);
$("llmDownload").addEventListener("click", async () => {
  await api("api/local_llm/download", { method: "POST" }).catch(() => null);
  refreshLlmStatus();
});
$("llmCancel").addEventListener("click", async () => {
  await api("api/local_llm/cancel", { method: "POST" }).catch(() => null);
  setTimeout(refreshLlmStatus, 500);
});
$("llmDelete").addEventListener("click", async () => {
  if (!confirm("Delete the downloaded model file?")) return;
  const r = await api("api/local_llm/model", { method: "DELETE" }).catch((err) => ({ error: err.message }));
  if (r.error) alert(r.error);
  refreshLlmStatus();
});
$("testHa").addEventListener("click", testHa);
$("testClaude").addEventListener("click", testClaude);
$("testOpenai").addEventListener("click", testOpenai);
$("testClaudeCode").addEventListener("click", testClaudeCode);
$("testAll").addEventListener("click", testAllEntities);
$("testNotify").addEventListener("click", () => testNotify(false));
$("testCritical").addEventListener("click", () => testNotify(true));
$("importHistory").addEventListener("click", importHistory);

async function openSettings() {
  if (settingsLoaded) return;
  settingsLoaded = true;
  buildForm();
  try {
    fillForm(await api("api/settings"));
  } catch (err) {
    showResult($("saveResult"), "error", `✕ Could not load settings: ${err.message}`);
    settingsLoaded = false;
    return;
  }
  testHa();
  loadEntities();
  testAllEntities();
}

window.addEventListener("batteryai:tab", (event) => {
  if (event.detail === "settings") openSettings();
});
if (location.hash === "#settings") openSettings();

// Prediction strictness: what the slider position does, next to it.
function strictnessText() {
  const k = Number(field("prediction_strictness").value || 0);
  $("strictnessValue").textContent = k > 0 ? `+${k}` : String(k);
  const reserve = Math.round((1 + 0.05 * k) * 100);
  const room = Math.round((k > 0 ? 1 - k / 10 : 1 + -k / 10) * 100);
  $("strictnessHint").textContent = k === 0
    ? "0 = the rules as they are. Lower: smaller reserves, the battery is used more and leaves more room for PV. Higher: bigger reserves, higher SOCs, less room for PV. The AI predictions are told the same."
    : k < 0
      ? `Relaxed ${k}: outage reserves ${reserve} %, room for PV ${room} % of the setting – the battery is used more and charged less.`
      : `Strict +${k}: outage reserves ${reserve} %, room for PV ${room} % of the setting, every program at least the minimum SOC + ${3 * k} %.`;
}
field("prediction_strictness").addEventListener("input", strictnessText);

// "Enabled" tick in a card's title: unticked dims the card's fields (the feature is off and
// hidden on the dashboard; its settings are kept).
for (const tick of document.querySelectorAll("#view-settings .card-head-tick input")) {
  const card = tick.closest("section.card");
  const sync = () => card.classList.toggle("feature-off", !tick.checked);
  tick.addEventListener("change", sync);
}

// Foldable cards ---------------------------------------------------------------
// Every card in Settings folds by clicking its title row (not its buttons); folded cards
// are remembered in this browser (localStorage), keyed by the card's title.
(function foldableCards() {
  const KEY = "batteryai-folded";
  let folded = [];
  try { folded = JSON.parse(localStorage.getItem(KEY) || "[]"); } catch (e) { folded = []; }
  const save = () => { try { localStorage.setItem(KEY, JSON.stringify(folded)); } catch (e) {} };
  for (const card of document.querySelectorAll("#view-settings section.card")) {
    const head = card.querySelector(":scope > .card-head");
    const title = head?.querySelector("h2")?.textContent.trim();
    if (!title) continue;
    head.title = "Click to fold or unfold";
    card.classList.toggle("folded", folded.includes(title));
    head.addEventListener("click", (event) => {
      if (event.target.closest("button, a, input, select, label")) return;
      const now = !card.classList.contains("folded");
      card.classList.toggle("folded", now);
      folded = now ? [...new Set([...folded, title])] : folded.filter((t) => t !== title);
      save();
    });
  }
})();
