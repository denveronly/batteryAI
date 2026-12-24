"""The heating decisions. Pure: a snapshot of Home Assistant states in, a plan out.

Order of importance: outage protection, the grid limit, room minimums, room priority, price.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from statistics import median
from typing import Any

States = dict[str, dict[str, Any]]
KIND_ORDER = {"water_floor": 0, "ac": 1, "floor": 2, "heater": 3}
FLOOR_OVER = 1.0  # floors store heat at night until the room is this much above its goal
LIFT_MAX = 2.0  # how far above the goal a thermostat standing in another room may be raised
RESTART_KW = 0.5  # extra room needed to switch something on that is off now


@dataclass
class Memory:
    """What the previous plan decided; gives hysteresis and minimum on/off times."""
    demand: dict[str, bool] = field(default_factory=dict)
    on: dict[str, bool] = field(default_factory=dict)
    changed: dict[str, float] = field(default_factory=dict)
    short: bool = False
    lag_since: float | None = None


def number(states: States, entity: str) -> float | None:
    try:
        value = float((states.get(entity) or {}).get("state"))
    except (TypeError, ValueError):
        return None
    return value if value == value and abs(value) != float("inf") else None


def kilowatts(states: States, entity: str) -> float | None:
    value = number(states, entity)
    if value is None:
        return None
    unit = ((states[entity].get("attributes") or {}).get("unit_of_measurement") or "W").lower()
    return value if unit == "kw" else value / 1000


def is_on(states: States, entity: str) -> bool | None:
    """Is a switch on or a climate entity heating; None when unknown."""
    item = states.get(entity) or {}
    state = item.get("state")
    if state in (None, "unknown", "unavailable"):
        return None
    if entity.startswith("climate."):
        action = (item.get("attributes") or {}).get("hvac_action")
        return action in ("heating", "preheating") if action else state not in ("off", "fan_only", "cool", "dry")
    return state == "on"


def in_window(window: str, now: datetime) -> bool:
    start, end = ((int(p[:2]) * 60 + int(p[3:])) for p in window.split("-"))
    minute = now.hour * 60 + now.minute
    return start <= minute < end if start < end else minute >= start or minute < end


def _age_minutes(item: dict[str, Any], now: datetime) -> float:
    stamp = item.get("last_reported") or item.get("last_updated")
    if not stamp:
        return 0.0
    return (now - datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))).total_seconds() / 60


def room_temperature(room: dict[str, Any], states: States, now: datetime, max_age: float) -> tuple[float | None, str]:
    """Median of the fresh sensors; the thermostat's own reading when there are none."""
    values = [v for e in room["sensors"]
              if (v := number(states, e)) is not None and -30 < v < 60 and _age_minutes(states[e], now) <= max_age]
    if values:
        return round(median(values), 1), ""
    value = ((states.get(room["thermostat"]) or {}).get("attributes") or {}).get("current_temperature")
    if isinstance(value, (int, float)):
        return round(float(value), 1), "по термостату" if room["sensors"] else ""
    return None, "нет свежих данных о температуре"


def grid_state(settings: dict[str, Any], states: States) -> str:
    """on | off | unknown. An unavailable power meter alone never counts as an outage or as 0 kW."""
    entity = settings["grid"]["status"]
    if not entity:
        return "on" if number(states, settings["grid"]["power"]) is not None else "unknown"
    state = (states.get(entity) or {}).get("state")
    return state if state in ("on", "off") else "unknown"


class Budget:
    """Free grid power, in total and by phase, without the devices this plan decides about."""

    def __init__(self, settings: dict[str, Any], states: States, managed: list[tuple[str, float]]) -> None:
        grid = settings["grid"]
        self.limit, self.phase_limit, self.margin = grid["limit_kw"], grid["phase_limit_kw"], grid["margin_kw"]
        self.total = kilowatts(states, grid["power"])
        self.phases = {p: kilowatts(states, grid[f"phase_{p}"]) for p in "abc"}
        if self.total is not None and [p for p, v in self.phases.items() if v is None] == ["c"]:
            self.phases["c"] = self.total - self.phases["a"] - self.phases["b"]
        self.used = None if self.total is None else self.total - sum(kw for _, kw in managed)
        self.phase_used = dict(self.phases)
        for phase, kw in managed:
            self._add_phase(phase, -kw)
        self.blind = (self.limit is not None and self.used is None) or (
            self.phase_limit is not None and any(v is None for v in self.phases.values()))

    def _add_phase(self, phase: str, kw: float) -> None:
        for name, value in self.phase_used.items():
            if value is not None and phase in ("", name):
                # "" = three-phase, spread evenly.
                self.phase_used[name] = value + (kw if phase else kw / 3)

    def take(self, kw: float, phase: str, running: bool, three_phase: bool = False, force: bool = False) -> str:
        """Reserves the power; returns why it does not fit, or an empty string.
        A one-phase device with no phase set is counted on every phase: the safe side."""
        spare = 0 if running else RESTART_KW
        reason = ""
        if self.blind and not running:
            reason = "нет данных о потреблении от сети"
        if not reason and self.limit is not None and self.used is not None:
            free = self.limit - self.margin - self.used
            if kw + spare > free:
                reason = f"не помещается в лимит сети: нужно {kw + spare:.1f}, свободно {max(free, 0):.1f} кВт"
        if not reason and self.phase_limit is not None:
            share = kw / 3 if three_phase else kw
            for name, value in self.phase_used.items():
                if value is not None and (three_phase or phase in ("", name)) \
                        and share + spare > self.phase_limit - self.margin / 3 - value:
                    reason = f"перегрузит фазу {name.upper()}"
                    break
        if reason and not force:
            return reason
        if self.used is not None:
            self.used += kw
        for name, value in self.phase_used.items():
            if value is not None and (three_phase or phase in ("", name)):
                self.phase_used[name] = value + (kw / 3 if three_phase else kw)
        return reason


def plan(settings: dict[str, Any], states: States, now: datetime, memory: Memory) -> dict[str, Any]:
    """`now` is in the house's time zone. Updates `memory`."""
    warnings: list[str] = []
    night = in_window(settings["tariff"]["night"], now)
    grid = grid_state(settings, states)
    hp, boiler = settings["heat_pump"], settings["boiler"]
    readings = [v for e in settings["outdoor"] if (v := number(states, e)) is not None]
    outdoor = round(median(readings), 1) if readings else None
    soc = number(states, settings["grid"]["soc"])
    ts = now.timestamp()

    # --- Rooms: temperature and demand
    rooms = []
    for item in settings["rooms"]:
        temperature, note = room_temperature(item, states, now, settings["sensor_max_age_min"])
        goal = item["target"] + (item["night_boost"] if night else 0)
        name, was = item["name"], memory.demand.get(item["name"], False)
        if temperature is None:
            demand = False
            warnings.append(f"{name}: {note}, комната не учитывается")
        else:
            demand = temperature < (goal if was else goal - settings["hysteresis"])
        memory.demand[name] = demand
        rooms.append({
            "name": name, "floor": item["floor"], "priority": item["priority"], "temperature": temperature, "note": note,
            "goal": goal, "minimum": item["minimum"], "demand": demand,
            "critical": temperature is not None and temperature < item["minimum"],
            "thermostat": None, "devices": [], "_item": item,
        })
    # Below the minimum first (coldest relative to its minimum), then by priority.
    ranked = sorted(rooms, key=lambda r: (
        not r["critical"], r["priority"], (r["temperature"] or 0) - r["minimum"]))

    # --- Is the heat pump short of capacity?
    outlet, setpoint = number(states, hp["outlet"]), number(states, hp["setpoint"])
    hp_on = is_on(states, hp["switch"]) if hp["switch"] else None
    edge = 1.0 if memory.short else 0.0
    frost = outdoor is not None and outdoor < settings["frost_below"] + edge
    behind = bool(hp_on and outlet is not None and setpoint is not None
                   and setpoint - outlet > hp["lag"] - 2 * edge)
    if not behind:
        memory.lag_since = None
    elif memory.lag_since is None:
        memory.lag_since = ts
    # The flow is always behind for a while after a start or a defrost: only a lasting lag counts.
    lagging = behind and ts - memory.lag_since >= hp["lag_min"] * 60
    hp_dead = bool(hp["switch"]) and hp_on is None
    short = memory.short = frost or lagging or hp_dead
    if frost:
        short_why = f"на улице {outdoor:g}°, ниже {settings['frost_below']:g}°"
    elif lagging:
        short_why = f"подача {outlet:g}° при уставке {setpoint:g}° дольше {hp['lag_min']:g} мин"
    else:
        short_why = "нет связи с тепловым насосом" if hp_dead else ""

    # --- Power that is already used by what we decide about
    hp_kw = kilowatts(states, hp["power"])
    boiler_on = any(is_on(states, e) for e in boiler["switches"])
    boiler_kw = kilowatts(states, boiler["power"])
    managed: list[tuple[str, float]] = [("", hp_kw or 0.0)]
    if boiler_on or boiler_kw:
        # Without a reading a running boiler is not credited: its power then stays counted as house load.
        managed.append(("", boiler_kw or 0.0))
    for room in rooms:
        for device in room["_item"]["devices"]:
            actual = kilowatts(states, device["power"]) if device["power"] else None
            running = is_on(states, device["entity"])
            device_kw = actual if actual is not None else (device["kw"] if running else 0.0)
            room["devices"].append({**device, "running": running, "_now_kw": device_kw})
            if device["phase"]:
                managed.append((device["phase"], device_kw))
            elif settings["grid"]["phase_limit_kw"] is None:
                managed.append(("", device_kw))
            # A device on an unknown phase with a phase limit stays in the house load: the safe side.
    budget = Budget(settings, states, managed)
    if budget.limit is None and budget.phase_limit is None:
        warnings.append("Лимит сети не задан: мощность не ограничивается")
    elif budget.blind and grid != "off":
        warnings.append("Нет показаний потребления от сети: ничего нового не включаем")

    # --- Heat pump: first in line, the cheapest heat
    outage = grid == "off"
    any_demand = any(r["demand"] or r["critical"] for r in rooms)
    pump = {"want": "on", "reason": "основной источник тепла", "running": hp_on, "kw": hp_kw}
    if not hp["switch"]:
        pump = None
    elif outage:
        if soc is None:
            pump.update(want="eco", reason="нет света, заряд батареи неизвестен")
        elif soc < settings["outage_soc_off"]:
            pump.update(want="off", reason=f"нет света, батарея {soc:g}%")
        elif soc < settings["outage_soc_eco"]:
            pump.update(want="eco", reason=f"нет света, батарея {soc:g}%")
        else:
            pump.update(reason=f"нет света, батареи хватает ({soc:g}%)")
    elif not any_demand and not short and rooms:
        pump.update(want="eco", reason="все комнаты прогреты")
    if pump and not outage and pump["want"] != "off":
        over = budget.take(max(hp_kw or 0.0, hp["max_kw"]), "", bool(hp_on), three_phase=True, force=True)
        if over:
            warnings.append(f"Тепловой насос: {over}. Насос оставляем, остальное отключаем")

    # --- Thermostats. One may serve several rooms; while capacity is short, only a few
    # thermostats heat at a time, in order of their most important waiting room.
    zones: dict[str, list[dict[str, Any]]] = {}
    for room in ranked:
        if room["_item"]["thermostat"]:
            zones.setdefault(room["_item"]["thermostat"], []).append(room)
    waiting = [z for z, members in zones.items() if any(r["critical"] or r["demand"] for r in members)]
    served = set(waiting[:settings["rooms_at_once"]] if short else waiting)
    for entity, members in zones.items():
        attributes = (states.get(entity) or {}).get("attributes") or {}
        here = attributes.get("current_temperature")
        cold = [r for r in members if r["critical"] or r["demand"]]
        if all(r["temperature"] is None for r in members):
            want, reason = None, "нет температуры, термостат не трогаем"  # never decide blind
        elif not cold:
            want, reason = min(r["goal"] for r in members), "температура достигнута"
        elif entity not in served:
            want = max(r["minimum"] for r in members)
            reason = "ждёт очереди: сначала комнаты важнее или холоднее минимума"
        else:
            want = max(r["goal"] for r in cold)
            reason = "холоднее минимума" if any(r["critical"] for r in cold) else "греем до цели"
            if len(members) > 1:
                reason += f" ({', '.join(r['name'] for r in cold)})"
            if isinstance(here, (int, float)) and here >= want:
                want = min(here + 1, want + LIFT_MAX)
                reason += "; у самого термостата теплее, поэтому уставка выше"
        for room in members:
            room["thermostat"] = {
                "entity": entity, "setpoint": attributes.get("temperature"), "want": want, "reason": reason,
                "shared": [r["name"] for r in members if r is not room],
            }

    # --- Boiler: only as a backup. Rooms below minimum any time, comfort only at night.
    backup = None
    if boiler["stages"]:
        backup = {"stages": 0, "of": boiler["stages"], "running": boiler_on, "reason": "тепловой насос справляется"}
        cold = [r["name"] for members in zones.values() for r in members if r["critical"]]
        cold_night = night and outdoor is not None and outdoor <= boiler["night_below"]
        want_stages = 0
        if outage or grid == "unknown":
            backup["reason"] = "нет света" if outage else "неизвестно, есть ли сеть"
        elif short and cold:
            want_stages, why = boiler["stages"], f"ниже минимума: {', '.join(cold)}"
        elif waiting and (cold_night or short and night):
            want_stages = 1
            why = "ночной тариф, " + ("насосу не хватает мощности" if short else f"на улице {outdoor:g}°")
        elif short and waiting:
            backup["reason"] = "дневной тариф, минимум во всех комнатах есть"
        elif short:
            backup["reason"] = "все комнаты прогреты"
        blocked = ""
        for _ in range(want_stages):
            blocked = budget.take(boiler["stage_kw"], "", False, three_phase=True)
            if blocked:
                break
            backup["stages"] += 1
        if want_stages:
            backup["reason"] = why + (f"; больше ступеней {blocked}" if blocked and backup["stages"] else f"; {blocked}" if blocked else "")

    # --- Local devices, room by room in rank order, the cheapest kind first
    for room in ranked:
        devices = sorted(room["devices"], key=lambda d: KIND_ORDER[d["kind"]])
        temperature = room["temperature"]
        heating = 0  # electric sources already chosen for this room
        for device in devices:
            kind, before = device["kind"], memory.on.get(device["entity"])
            demand, night_floor = room["demand"], False
            if temperature is not None:
                if device["on_below"] is not None:
                    demand = temperature < device["off_above"] if (before if before is not None else device["running"]) \
                        else temperature <= device["on_below"]
                elif kind == "floor":
                    demand = night_floor = temperature < room["goal"] + FLOOR_OVER
            allowed = in_window(device["window"], now) if device["window"] else night
            zone = room["_item"]["thermostat"]
            want, why = False, "температура достигнута"
            if temperature is None:
                why = "нет температуры"
            elif kind == "water_floor":
                # Heated by the heat pump: any tariff, but it takes its turn like the thermostats.
                if pump and pump["want"] == "off":
                    why = "тепловой насос выключен"
                elif not demand and not room["critical"]:
                    pass
                elif short and zone and zone not in served and waiting:
                    why = "ждёт очереди"
                else:
                    want, why = True, "греет тепловой насос"
            elif outage or grid == "unknown":
                why = "нет света" if outage else "неизвестно, есть ли сеть"
            elif room["critical"]:
                want, why = True, "холоднее минимума"
            elif not demand:
                pass
            elif not allowed and not (kind == "ac" and short):
                why = "не его часы" if device["window"] else "дневной тариф, минимум есть"
            elif device["outdoor_max"] is not None and (outdoor is None or outdoor > device["outdoor_max"]):
                why = f"на улице теплее {device['outdoor_max']:g}°"
            elif heating and kind == "heater" and device["on_below"] is None and room["goal"] - temperature < 1:
                why = "хватает других источников"
            else:
                want = True
                why = "насосу не хватает мощности" if not allowed else "запасает тепло ночью" if night_floor \
                    and not room["demand"] else "по своему порогу" if device["on_below"] is not None else "ночной тариф"
            entity = device["entity"]
            if want and device["running"] is None:
                want, why = False, "нет связи с устройством"
            held = before is not None and device["running"] is not None and before != want and not room["critical"] and not outage and grid == "on" \
                and room["temperature"] is not None \
                and ts - memory.changed.get(entity, 0) < settings["min_switch_min"] * 60
            if held:
                want, why = before, "не переключаем слишком часто"
            if want:
                blocked = budget.take(device["kw"], device["phase"], bool(device["running"]))
                if blocked:
                    want, why = False, blocked
            if before != want:
                memory.on[entity] = want
                memory.changed[entity] = ts
            heating += want and kind != "water_floor"
            freezing = outdoor is not None and device["cold_below"] is not None and outdoor <= device["cold_below"]
            level = device["set_day"] if not want else \
                device["set_cold"] if freezing and device["set_cold"] is not None else device["set_night"]
            device.update(want=want, reason=why, setpoint=level)
        room["devices"] = devices

    for room in rooms:
        del room["_item"]
        for device in room["devices"]:
            del device["_now_kw"]
    limit = budget.limit
    return {
        "time": now.isoformat(timespec="seconds"), "night": night, "grid": grid, "outdoor": outdoor, "soc": soc,
        "short": short, "short_reason": short_why,
        "grid_kw": None if budget.total is None else round(budget.total, 2),
        "planned_kw": None if budget.used is None or outage else round(budget.used, 2),
        "limit_kw": limit, "margin_kw": budget.margin,
        "phases": {p: None if v is None else round(v, 2) for p, v in budget.phases.items()},
        "phase_limit_kw": budget.phase_limit,
        "heat_pump": pump, "boiler": backup, "rooms": rooms, "warnings": warnings,
    }


def decisions(result: dict[str, Any]) -> dict[str, tuple[str, str]]:
    """Flat {what: (decision, reason)}, used to log only what changed."""
    out: dict[str, tuple[str, str]] = {}
    if result["heat_pump"]:
        words = {"on": "работает", "eco": "экономный режим", "off": "выключить"}
        out["Тепловой насос"] = (words[result["heat_pump"]["want"]], result["heat_pump"]["reason"])
    if result["boiler"]:
        stages = result["boiler"]["stages"]
        out["Котёл"] = (f"ступеней: {stages}" if stages else "выключен", result["boiler"]["reason"])
    for room in result["rooms"]:
        if room["thermostat"] and room["thermostat"]["want"] is not None:
            names = ", ".join(sorted([room["name"], *room["thermostat"]["shared"]]))
            out[f"Термостат: {names}"] = (f"{room['thermostat']['want']:g}°", room["thermostat"]["reason"])
        for device in room["devices"]:
            out[f"{room['name']}, {device['entity']}"] = (
                ("включить" if device["want"] else "выключить")
                + (f", {device['setpoint']:g}°" if device["setpoint"] is not None else ""), device["reason"])
    return out
