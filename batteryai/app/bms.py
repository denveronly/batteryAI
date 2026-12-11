"""Battery health: live BMS values found in Home Assistant by each battery's entity prefix.

For a prefix such as "bms0" it reads, from one /api/states call:
  sensor.bms0_battery_power / _battery_current / _battery_voltage
  sensor.bms0_battery_capacity_state_of_charge        (SOC)
  sensor.bms0_cell_delta_voltage, sensor.bms0_errors_bitmask, sensor.bms0_charging_cycles,
  sensor.bms0_cell_count_real (a change from the first value seen is an alarm),
  sensor.bms0_battery_total_alarms_active
  sensor.bms0_cell_voltage_NN, sensor.bms0_cell_resistance_NN   (any number of cells)
  sensor.bms0_*temperature*                            (temperature sensors, if any)
  binary_sensor.bms0_alarm_*                           (alarms: on = active)
  binary_sensor.bms0_status_*                          (status, e.g. status_online)
"""

from __future__ import annotations

import re
from typing import Any

from collector import UNAVAILABLE, to_float
from config import Options

MAIN = {
    "power": "battery_power",
    "current": "battery_current",
    "voltage": "battery_voltage",
    "soc": "battery_capacity_state_of_charge",
    "delta": "cell_delta_voltage",
    "errors": "errors_bitmask",
    "cycles": "charging_cycles",
    "cell_count": "cell_count_real",
    "alarms_total": "battery_total_alarms_active",
    # Deye HV packs (deye_hv.py) report only the highest and lowest cell, SOH and capacity.
    "max_cell": "max_cell_voltage",
    "min_cell": "min_cell_voltage",
    "soh": "state_of_health",
    "capacity": "capacity",
    "modules": "module_count",
    "charge_energy": "total_charge_energy",
    "discharge_energy": "total_discharge_energy",
    "charge_v": "bms_charge_voltage",
    "discharge_v": "bms_discharge_voltage",
    "charge_limit": "charge_current_limit",
    "discharge_limit": "discharge_current_limit",
}
# Readable names for the JK BMS alarm codes (binary_sensor.<prefix>_alarm_<code>).
ALARM_NAMES = {
    "batovp": "Battery over-voltage", "batuvp": "Battery under-voltage",
    "cellovp": "Cell over-voltage", "celluvp": "Cell under-voltage",
    "cellquantity": "Cell count mismatch", "wireres": "Balance wire resistance too high",
    "chocp": "Charge over-current", "dchocp": "Discharge over-current",
    "chscp": "Charge short circuit", "dchscp": "Discharge short circuit",
    "chotp": "Charge over-temperature", "chutp": "Charge under-temperature",
    "batteryovertemp": "Battery over-temperature", "mosotp": "MOS over-temperature",
    "chargemos": "Charge MOS fault", "dischargemos": "Discharge MOS fault",
    "dischargeonfailed": "Discharge switch-on failed",
    "mostempsensorabsent": "MOS temperature sensor missing",
    "temperaturesensoranomaly": "Temperature sensor anomaly",
    "cursensorerr": "Current sensor error", "cpuauxcommuerr": "CPU / aux communication error",
    "plcmoduleanomaly": "PLC module anomaly", "gpsdisconneted": "GPS disconnected",
    "modifypwdintime": "Change the password",
    "bms_alarm": "Battery alarm (BMS → inverter)", "bms_fault": "Battery fault (BMS → inverter)",
}
TEMP_ABSENT_RE = re.compile(r"^battempsensor(\d+)absent$")


def alarm_name(key: str, friendly: str | None) -> str:
    if key in ALARM_NAMES:
        return ALARM_NAMES[key]
    match = TEMP_ABSENT_RE.match(key)
    if match:
        return f"Battery temperature sensor {match[1]} missing"
    return friendly or _title(key)


WIRE_RE = re.compile(r"^(?:cell_)?(?:balanc\w*_)?wire_resistance_(\d{1,3})$")
CELL_RE = re.compile(r"^cell_(voltage|resistance)_(\d{1,3})$")


def _value(state: dict[str, Any]) -> dict[str, Any]:
    raw = state.get("state")
    attrs = state.get("attributes") or {}
    return {
        "entity_id": state.get("entity_id"),
        "value": to_float(raw),
        "unit": attrs.get("unit_of_measurement") or "",
        "available": str(raw).strip().lower() not in UNAVAILABLE,
        **({"position": attrs["position"]} if isinstance(attrs.get("position"), int) else {}),
        **({"module": attrs["module"]} if isinstance(attrs.get("module"), int) else {}),
    }


def _title(rest: str) -> str:
    return rest.replace("_", " ").strip().capitalize()


def pack(prefix: str, states: list[dict[str, Any]]) -> dict[str, Any]:
    """Everything the BMS with this prefix reports."""
    main: dict[str, Any] = {}
    cells: dict[int, dict[str, Any]] = {}
    temps: list[dict[str, Any]] = []
    alarms: list[dict[str, Any]] = []
    statuses: list[dict[str, Any]] = []
    online = None
    sensor_start, alarm_start = f"sensor.{prefix}_", f"binary_sensor.{prefix}_alarm_"
    status_start = f"binary_sensor.{prefix}_status_"
    for state in states:
        entity = str(state.get("entity_id") or "")
        if entity.startswith(status_start):
            raw = str(state.get("state") or "").strip().lower()
            key = entity[len(status_start):]
            if key == "online":
                online = None if raw in UNAVAILABLE else raw == "on"
            else:
                statuses.append({
                    "entity_id": entity, "key": key, "on": raw == "on", "available": raw not in UNAVAILABLE,
                    "name": _title(key),
                })
            continue
        if entity.startswith(alarm_start):
            raw = str(state.get("state") or "").strip().lower()
            alarms.append({
                "entity_id": entity,
                "name": alarm_name(entity[len(alarm_start):], (state.get("attributes") or {}).get("friendly_name")),
                "key": entity[len(alarm_start):],
                "active": raw == "on",
                "available": raw not in UNAVAILABLE,
            })
            continue
        if not entity.startswith(sensor_start):
            continue
        rest = entity[len(sensor_start):]
        key = next((k for k, suffix in MAIN.items() if rest == suffix), None)
        if key:
            main[key] = _value(state)
            continue
        match = CELL_RE.match(rest)
        if match:
            cells.setdefault(int(match[2]), {"n": int(match[2])})[match[1]] = _value(state)
            continue
        match = WIRE_RE.match(rest)
        if match:  # a separate balance-wire resistance per cell, when the BMS reports one
            cells.setdefault(int(match[1]), {"n": int(match[1])})["wire"] = _value(state)
            continue
        if ("temperature" in rest or rest.startswith("temp")) and "protection" not in rest and "recovery" not in rest:
            # Names from the entity id (friendly names carry the bridge's long device name).
            nice = {"temperature_powertube": "Power tube (MOS)", "mos_temperature": "MOS", "bms_temperature": "BMS",
                    "temperature": "Cells", "max_cell_temperature": "Warmest cell", "min_cell_temperature": "Coolest cell"}.get(rest)
            if nice is None and rest.startswith("temperature_sensor_"):
                nice = f"Sensor {rest.rsplit('_', 1)[-1]}"
            temps.append({**_value(state), "name": nice or _title(rest)})
    cell_list = [cells[n] for n in sorted(cells)]
    volts = [c["voltage"]["value"] for c in cell_list if c.get("voltage") and c["voltage"]["value"] is not None]
    summary = {
        "cells": len(cell_list),
        "min_v": min(volts) if volts else None,
        "max_v": max(volts) if volts else None,
        "avg_v": round(sum(volts) / len(volts), 4) if volts else None,
    }
    if volts:
        summary["min_cell"] = next(c["n"] for c in cell_list if c.get("voltage", {}).get("value") == summary["min_v"])
        summary["max_cell"] = next(c["n"] for c in cell_list if c.get("voltage", {}).get("value") == summary["max_v"])
    alarms.sort(key=lambda a: (not a["active"], a["name"]))
    return {
        "main": main, "cells": cell_list, "temperatures": sorted(temps, key=lambda t: t["entity_id"]),
        "alarms": alarms, "summary": summary, "online": online,
        "statuses": sorted(statuses, key=lambda x: x["name"]),
        "active_alarms": sum(1 for a in alarms if a["active"]),
        "found": bool(main or cell_list or alarms or online is not None),
    }


def pack_entities(entities: dict[str, str], states: list[dict[str, Any]]) -> dict[str, Any]:
    """A low-voltage battery from its entities picked one by one (soc, voltage, current, …)."""
    by_id = {s.get("entity_id"): s for s in states}
    main: dict[str, Any] = {}
    temps: list[dict[str, Any]] = []
    for key, entity_id in entities.items():
        state = by_id.get(entity_id)
        if state is None:
            continue
        if key == "temperature":
            temps.append({**_value(state), "name": "Battery"})
        else:
            main[key] = _value(state)
    return {
        "main": main, "cells": [], "temperatures": temps, "alarms": [], "statuses": [], "online": None,
        "summary": {"cells": 0, "min_v": None, "max_v": None, "avg_v": None}, "active_alarms": 0,
        "found": bool(main or temps), "missing": [e for e in entities.values() if e not in by_id],
    }


def report(opts: Options, states: list[dict[str, Any]], extra: list[Any] | None = None) -> list[dict[str, Any]]:
    """Every configured battery: DIY packs (group "bms"), low-voltage batteries ("lv") and, for
    an HV battery, its packs read from the inverter (extra, group "hv:<prefix>")."""
    out = []
    for b in opts.batteries:
        if b.kind == "lv":
            out.append({"name": b.name, "prefix": b.prefix, "kind": "lv", "group": "lv", **pack_entities(b.entities, states)})
        elif b.kind == "diy":
            out.append({"name": b.name, "prefix": b.prefix, "kind": "diy", "group": "bms", **pack(b.prefix, states)})
    for x in extra or []:
        found = pack(x["prefix"], states)
        # Only the battery alarm / fault the BMS reports to the inverter; the binary sensors of
        # 0.4.63/0.4.64 (wrong registers) are ignored.
        alarms = [a for a in found["alarms"] if a["key"] in ("bms_alarm", "bms_fault")]
        found.update(alarms=alarms, active_alarms=sum(1 for a in alarms if a["active"]))
        out.append({"name": x["name"], "prefix": x["prefix"], "kind": "hv", "group": f"hv:{x['battery']}", **found})
    return out


# Abnormal data (LiFePO4 limits): logged when it starts and when it ends.
CELL_LOW_V = 2.90
CELL_HIGH_V = 3.62
DELTA_HIGH_V = 0.050
RESISTANCE_FACTOR = 2.0  # a cell above 2× the pack's median resistance
TEMP_HIGH = 50.0       # cells / battery
TEMP_HIGH_MOS = 70.0   # power tube (MOS) runs hotter
TEMP_LOW = 0.0
CELL_RANGE_V = 0.200   # highest − lowest cell of a pack above this: serious (notified)
TEMP_SPREAD = 8.0      # battery temperature sensors of one pack further apart than this
SOC_DRIFT = 15.0       # a pack's SOC this far from the other packs' median
VOLT_DRIFT = 0.5       # a pack's voltage this far from the other packs' median
NOTIFY_ISSUES = ("cell_range",)  # abnormal data that also goes to the phone (and every *_critical)
# Yellow / red thresholds from the settings (configure()); red issues end in "_critical".
LIMITS = {"delta": (DELTA_HIGH_V, 0.100), "soc": (SOC_DRIFT, 30.0), "volt": (VOLT_DRIFT, 1.0)}


def configure(opts: Options) -> None:
    LIMITS["delta"] = (opts.bms_delta_warn_mv / 1000, opts.bms_delta_alarm_mv / 1000)
    LIMITS["soc"] = (float(opts.bms_soc_drift_warn), float(opts.bms_soc_drift_alarm))
    LIMITS["volt"] = (float(opts.bms_volt_drift_warn), float(opts.bms_volt_drift_alarm))


def severity(code: str) -> str:
    """'alarm' (red, sent to the phone) or 'warning' (yellow) for an issue code."""
    return "alarm" if code.endswith("_critical") or code in NOTIFY_ISSUES else "warning"


def _level(value: float, kind: str) -> tuple[str | None, float]:
    """('', limit) yellow, ('_critical', limit) red, (None, 0) normal."""
    warn, alarm = LIMITS[kind]
    if value > alarm:
        return "_critical", alarm
    if value > warn:
        return "", warn
    return None, 0.0


def _volts(v: dict[str, Any] | None) -> float | None:
    if not v or v.get("value") is None:
        return None
    return v["value"] / 1000 if str(v.get("unit")).lower() == "mv" else v["value"]


def _median(values: list[float]) -> float | None:
    values = sorted(values)
    if not values:
        return None
    mid = len(values) // 2
    return values[mid] if len(values) % 2 else (values[mid - 1] + values[mid]) / 2


def _mv(volts: float) -> str:
    return f"{volts * 1000:.0f} mV"


def _extremes(b: dict[str, Any]) -> str:
    """' – highest #07 3452 mV (+48 mV from average), lowest #12 3350 mV (−54 mV), average
    3404 mV': which cells make the delta, in millivolts."""
    cells = [(c["n"], v) for c in b.get("cells") or [] if (v := _volts(c.get("voltage"))) is not None]
    if len(cells) >= 2:
        hi = max(cells, key=lambda x: x[1])
        lo = min(cells, key=lambda x: x[1])
        avg = sum(v for _, v in cells) / len(cells)
        up, down = (hi[1] - avg) * 1000, (avg - lo[1]) * 1000
        return (f" – highest #{hi[0]:02d} {_mv(hi[1])} (+{up:.0f} mV from average), "
                f"lowest #{lo[0]:02d} {_mv(lo[1])} (−{down:.0f} mV), average {_mv(avg)}")
    main = b.get("main") or {}
    hi, lo = main.get("max_cell"), main.get("min_cell")
    hv, lv = _volts(hi), _volts(lo)
    if hv is None or lv is None:
        return ""

    def where(v: dict[str, Any]) -> str:
        parts = [f"module {v['module']}" if v.get("module") else "", f"cell {v['position']}" if v.get("position") else ""]
        return f" ({', '.join(p for p in parts if p)})" if any(parts) else ""

    return f" – highest {_mv(hv)}{where(hi)}, lowest {_mv(lv)}{where(lo)}"


def issues(b: dict[str, Any], packs: list[dict[str, Any]] | None = None) -> dict[str, str]:
    """Abnormal readings now: {code: description}. With all packs, also a pack whose SOC or
    voltage drifts away from the others."""
    found: dict[str, str] = {}
    volts = [_volts(c.get("voltage")) for c in b.get("cells") or []]
    volts = [v for v in volts if v is not None]
    main_now = b.get("main") or {}
    if len(volts) < 2 and (hi := _volts(main_now.get("max_cell"))) and (lo := _volts(main_now.get("min_cell"))):
        volts = [lo, hi]  # a BMS that only reports its highest and lowest cell
    if len(volts) >= 2 and max(volts) - min(volts) > CELL_RANGE_V:
        found["cell_range"] = (f"Cells {(max(volts) - min(volts)) * 1000:.0f} mV apart (above {CELL_RANGE_V * 1000:.0f} mV)"
                               + (_extremes(b) or f" – {_mv(min(volts))} to {_mv(max(volts))}"))
    battery_temps = [t for t in b.get("temperatures") or [] if t.get("value") is not None
                     and "powertube" not in str(t["entity_id"]) and "mos" not in str(t["entity_id"])
                     and "bms_temperature" not in str(t["entity_id"])]
    if len(battery_temps) >= 2:
        hot = max(battery_temps, key=lambda t: t["value"])
        cold = min(battery_temps, key=lambda t: t["value"])
        if hot["value"] - cold["value"] > TEMP_SPREAD:
            found["temp_spread"] = (f"Temperatures {hot['value'] - cold['value']:.1f} °C apart ({cold['name']} {cold['value']:g}, "
                                    f"{hot['name']} {hot['value']:g}; above {TEMP_SPREAD:g} °C)")
    # Drift only against packs of the same kind (JK BMS packs vs Deye HV packs).
    others = [o for o in packs or [] if o is not b and o.get("found") and o.get("group") == b.get("group")]
    if others:
        soc = ((b.get("main") or {}).get("soc") or {}).get("value")
        median = _median([v for o in others if (v := ((o.get("main") or {}).get("soc") or {}).get("value")) is not None])
        if soc is not None and median is not None:
            lvl, limit = _level(abs(soc - median), "soc")
            if lvl is not None:
                found["soc_drift" + lvl] = f"SOC {soc:g} % while the other batteries are at {median:g} % (more than {limit:g} % apart)"
        volt = ((b.get("main") or {}).get("voltage") or {}).get("value")
        median_v = _median([v for o in others if (v := ((o.get("main") or {}).get("voltage") or {}).get("value")) is not None])
        if volt is not None and median_v is not None:
            lvl, limit = _level(abs(volt - median_v), "volt")
            if lvl is not None:
                found["voltage_drift" + lvl] = f"Voltage {volt:.2f} V while the other batteries are at {median_v:.2f} V (more than {limit:g} V apart)"
    main = b.get("main") or {}
    if b.get("found") and main and all(not v.get("available") for v in main.values()):
        found["unavailable"] = "BMS values unavailable in Home Assistant"
    delta = _volts(main.get("delta"))
    if delta is not None:
        lvl, limit = _level(delta, "delta")
        if lvl is not None:
            found["delta_high" + lvl] = f"Cell delta {delta * 1000:.0f} mV (above {limit * 1000:.0f} mV){_extremes(b)}"
    resistances = sorted(c["resistance"]["value"] for c in b.get("cells") or [] if c.get("resistance") and c["resistance"]["value"])
    median = resistances[len(resistances) // 2] if resistances else None
    if not b.get("cells"):
        for key, label in (("min_cell", "Lowest"), ("max_cell", "Highest")):
            v = _volts(main.get(key))
            if v is not None and v < CELL_LOW_V:
                found[f"cell_low_{key}"] = f"{label} cell at {_mv(v)} (below {_mv(CELL_LOW_V)})"
            elif v is not None and v > CELL_HIGH_V:
                found[f"cell_high_{key}"] = f"{label} cell at {_mv(v)} (above {_mv(CELL_HIGH_V)})"
    for cell in b.get("cells") or []:
        v = _volts(cell.get("voltage"))
        if v is not None and v < CELL_LOW_V:
            found[f"cell_low_{cell['n']:02d}"] = f"Cell #{cell['n']:02d} at {_mv(v)} (below {_mv(CELL_LOW_V)})"
        elif v is not None and v > CELL_HIGH_V:
            found[f"cell_high_{cell['n']:02d}"] = f"Cell #{cell['n']:02d} at {_mv(v)} (above {_mv(CELL_HIGH_V)})"
        r = (cell.get("resistance") or {}).get("value")
        if r and median and len(resistances) >= 4 and r > median * RESISTANCE_FACTOR:
            unit = cell["resistance"].get("unit") or ""
            found[f"res_high_{cell['n']:02d}"] = f"Cell #{cell['n']:02d} resistance {r:g} {unit} ({r / median:.1f}× the pack's median)"
    for t in b.get("temperatures") or []:
        value = t.get("value")
        if value is None:
            continue
        key = str(t["entity_id"]).split(".", 1)[-1]
        limit = TEMP_HIGH_MOS if ("powertube" in key or "mos" in key) else TEMP_HIGH
        if value > limit:
            found[f"temp_high_{key}"] = f"{t['name']} {value:g} {t.get('unit') or '°C'} (above {limit:g})"
        elif value < TEMP_LOW:
            found[f"temp_low_{key}"] = f"{t['name']} {value:g} {t.get('unit') or '°C'} (below {TEMP_LOW:g})"
    return found


def changes(
    previous: dict[str, Any], packs: list[dict[str, Any]], now: float,
) -> tuple[dict[str, Any], list[str], list[dict[str, Any]]]:
    """Compares alarms, online state and abnormal data with the last check. Returns the new
    state (to keep), notification lines (alarms and online changes) and log events (all
    changes). A battery seen for the first time only reports what is already wrong."""
    state: dict[str, Any] = {}
    lines: list[str] = []
    events: list[dict[str, Any]] = []
    for b in packs:
        if not b.get("found"):
            continue
        before = previous.get(b["prefix"])
        active = {a["key"]: a["name"] for a in b["alarms"] if a["active"]}
        problems = issues(b, packs)
        state[b["prefix"]] = {"alarms": sorted(active), "online": b.get("online"), "issues": problems}
        label = f"{b['name']} ({b['prefix']})"

        def event(level: str, code: str | None, message: str, notify_line: bool) -> None:
            events.append({"ts": now, "prefix": b["prefix"], "battery": b["name"], "level": level, "code": code, "message": message})
            if notify_line:
                lines.append(f"{'⚠' if level != 'ok' else '✓'} {label}: {message}" + (f" – code {code}" if code else ""))

        was = set((before or {}).get("alarms") or [])
        for key in sorted(set(active) - was):
            event("alarm", key, f"Alarm: {active[key]}", True)
        for key in sorted(was - set(active)):
            event("ok", key, f"Alarm cleared: {alarm_name(key, None)}", True)
        if before is not None:
            if before.get("online") is True and b.get("online") is False:
                event("alarm", "offline", "BMS offline", True)
            elif before.get("online") is False and b.get("online") is True:
                event("ok", "online", "BMS back online", True)
        errors = ((b.get("main") or {}).get("errors") or {}).get("value")
        old_errors = (before or {}).get("errors")
        state[b["prefix"]]["errors"] = errors
        if errors is not None and errors != old_errors and (before is not None or errors):
            if errors:
                event("alarm", f"0x{int(errors):04X}", f"BMS error bitmask {int(errors)} (0x{int(errors):04X}, bits {', '.join(str(i) for i in range(32) if int(errors) >> i & 1)})", True)
            elif old_errors:
                event("ok", "0x0000", "BMS error bitmask back to 0", True)
        # Cell count: the first value seen is the expected one; any other value is an alarm.
        count = ((b.get("main") or {}).get("cell_count") or {}).get("value")
        expected = (before or {}).get("cell_count_expected") or count
        state[b["prefix"]]["cell_count_expected"] = expected
        state[b["prefix"]]["cell_count"] = count
        old_count = (before or {}).get("cell_count")
        if count is not None and expected is not None:
            wrong, was_wrong = count != expected, old_count is not None and old_count != expected
            if wrong and (not was_wrong or count != old_count):
                event("alarm", "cell_count", f"Cell count {count:g} (expected {expected:g})", True)
            elif was_wrong and not wrong:
                event("ok", "cell_count", f"Cell count back to {expected:g}", True)
        # The BMS's own count of active alarms: notify when it rises without an alarm sensor
        # explaining it (no binary alarm turned on in this check).
        total = ((b.get("main") or {}).get("alarms_total") or {}).get("value")
        old_total = (before or {}).get("alarms_total")
        state[b["prefix"]]["alarms_total"] = total
        if total is not None and old_total is not None and total != old_total:
            new_binary = bool(set(active) - was)
            if total > old_total:
                event("alarm", "alarms_total", f"BMS reports {total:g} active alarm{'s' if total != 1 else ''} (was {old_total:g})", not new_binary)
            elif total == 0:
                event("ok", "alarms_total", "BMS reports no active alarms", False)
        old_issues = (before or {}).get("issues") or {}
        if isinstance(old_issues, list):  # older state kept only the codes
            old_issues = {k: k.replace("_", " ") for k in old_issues}
        for key in sorted(set(problems) - set(old_issues)):
            event(severity(key), key, problems[key], severity(key) == "alarm")
        for key in sorted(set(old_issues) - set(problems)):
            event("ok", key, f"Back to normal (was: {old_issues[key]})", severity(key) == "alarm")
    return state, lines, events


# Control: the BMS's own switches and settings (switch.<prefix>_*, number.<prefix>_*).
GROUPS = (
    ("Balancing", ("balanc",)),
    ("Cell voltages", ("cell_",)),
    ("Current", ("current",)),
    ("Temperature", ("temperature",)),
    ("Delays & times", ("delay", "_time")),
)


def group_of(key: str) -> str:
    return next((name for name, words in GROUPS if any(w in key for w in words)), "Other")


def controls(prefix: str, states: list[dict[str, Any]]) -> dict[str, Any]:
    switches, numbers = [], []
    for state in states:
        entity = str(state.get("entity_id") or "")
        attrs = state.get("attributes") or {}
        for domain, target in (("switch", switches), ("number", numbers)):
            start = f"{domain}.{prefix}_"
            if not entity.startswith(start):
                continue
            key = entity[len(start):]
            raw = state.get("state")
            item = {
                "entity_id": entity, "key": key, "group": group_of(key),
                "name": _title(key),
                "available": str(raw).strip().lower() not in UNAVAILABLE,
            }
            if domain == "switch":
                item["on"] = str(raw).strip().lower() == "on"
            else:
                item.update(value=to_float(raw), unit=attrs.get("unit_of_measurement") or "",
                            min=to_float(attrs.get("min")), max=to_float(attrs.get("max")), step=to_float(attrs.get("step")))
            target.append(item)
    order = [g for g, _ in GROUPS] + ["Other"]
    numbers.sort(key=lambda n: (order.index(n["group"]), n["key"]))
    switches.sort(key=lambda x: x["key"])
    return {"prefix": prefix, "switches": switches, "numbers": numbers}


# Cell history --------------------------------------------------------------

TOP_SOC = 90  # "at the top of the charge": where cells that run ahead show


def cell_sample(b: dict[str, Any], ts: float) -> dict[str, Any] | None:
    """The highest and lowest cell of a battery now (and every cell of a DIY battery), in mV."""
    main = b.get("main") or {}
    soc = (main.get("soc") or {}).get("value") if (main.get("soc") or {}).get("available", True) else None
    cur = (main.get("current") or {}).get("value")
    row: dict[str, Any] = {"ts": ts, "prefix": b["prefix"], "soc": soc, "current": cur}
    cells = [(c["n"], v) for c in b.get("cells") or [] if (v := _volts(c.get("voltage"))) is not None]
    if len(cells) >= 2:
        hi = max(cells, key=lambda x: x[1])
        lo = min(cells, key=lambda x: x[1])
        by_n = {n: round(v * 1000) for n, v in cells}
        row.update(max_mv=round(hi[1] * 1000), max_cell=hi[0], min_mv=round(lo[1] * 1000), min_cell=lo[0],
                   cells=[by_n.get(n) for n in range(1, max(by_n) + 1)])
        return row
    hi, lo = main.get("max_cell"), main.get("min_cell")
    hv, lv = _volts(hi), _volts(lo)
    if hv is None or lv is None:
        return None
    row.update(max_mv=round(hv * 1000), max_module=hi.get("module"), max_cell=hi.get("position"),
               min_mv=round(lv * 1000), min_module=lo.get("module"), min_cell=lo.get("position"))
    return row


def _label(module: Any, cell: Any) -> str:
    if module:
        return f"module {module} · cell {cell}" if cell else f"module {module}"
    return f"cell #{int(cell):02d}" if cell else "?"


def cell_history(rows: list[dict[str, Any]], top_soc: float = TOP_SOC, points: int = 1500) -> dict[str, Any]:
    """Which cells run ahead (most often the highest) and which lag behind (most often the
    lowest) – over all samples and at the top of the charge – plus the chart series."""
    def rank(side: str) -> list[dict[str, Any]]:
        stats: dict[str, dict[str, Any]] = {}
        total = top_total = 0
        for r in rows:
            mv = r.get(f"{side}_mv")
            if mv is None:
                continue
            total += 1
            top = r.get("soc") is not None and r["soc"] >= top_soc
            top_total += top
            key = _label(r.get(f"{side}_module"), r.get(f"{side}_cell"))
            s = stats.setdefault(key, {"cell": key, "module": r.get(f"{side}_module"), "n": r.get(f"{side}_cell"),
                                       "count": 0, "top": 0, "extreme_mv": mv})
            s["count"] += 1
            s["top"] += top
            s["extreme_mv"] = max(s["extreme_mv"], mv) if side == "max" else min(s["extreme_mv"], mv)
        out = sorted(stats.values(), key=lambda s: (s["top"], s["count"]), reverse=True)
        for s in out:
            s["share"] = round(100 * s["count"] / total) if total else 0
            s["top_share"] = round(100 * s["top"] / top_total) if top_total else None
        return out[:8]

    # Every cell of a DIY battery: how far it sits from the average, overall and at the top.
    per_cell = None
    with_cells = [r for r in rows if r.get("cells")]
    if with_cells:
        n = max(len(r["cells"]) for r in with_cells)
        acc = [[0.0, 0, 0.0, 0, None] for _ in range(n)]  # sum dev, count, sum dev top, count top, max mv
        for r in with_cells:
            vals = [v for v in r["cells"] if v is not None]
            if len(vals) < 2:
                continue
            avg = sum(vals) / len(vals)
            top = r.get("soc") is not None and r["soc"] >= top_soc
            for i, v in enumerate(r["cells"]):
                if v is None:
                    continue
                a = acc[i]
                a[0] += v - avg
                a[1] += 1
                if top:
                    a[2] += v - avg
                    a[3] += 1
                a[4] = v if a[4] is None else max(a[4], v)
        per_cell = [{"n": i + 1, "dev_mv": round(a[0] / a[1], 1) if a[1] else None,
                     "dev_top_mv": round(a[2] / a[3], 1) if a[3] else None, "max_mv": a[4]} for i, a in enumerate(acc)]

    step = max(1, len(rows) // points)
    series = [{"ts": r["ts"], "soc": r.get("soc"), "max_mv": r.get("max_mv"), "min_mv": r.get("min_mv"),
               "delta_mv": (r["max_mv"] - r["min_mv"]) if r.get("max_mv") is not None and r.get("min_mv") is not None else None,
               "max": _label(r.get("max_module"), r.get("max_cell")), "min": _label(r.get("min_module"), r.get("min_cell"))}
              for r in rows[::step]]
    return {"samples": series, "count": len(rows), "top_count": sum(1 for r in rows if r.get("soc") is not None and r["soc"] >= top_soc),
            "top_soc": top_soc, "ahead": rank("max"), "behind": rank("min"), "cells": per_cell}
