"""The heating decisions. Pure: a snapshot of Home Assistant states in, a plan out.

Order of importance: outage protection, the grid limit, room minimums, room priority, price.
"""

from __future__ import annotations

import copy
from dataclasses import dataclass, field
from datetime import datetime
from itertools import combinations
from statistics import median
from typing import Any

States = dict[str, dict[str, Any]]
KIND_ORDER = {"water_floor": 0, "ac": 1, "floor": 2, "heater": 3}
QUIET_H, FROZEN_H = 4, 24  # h a room sensor may show the same value: then a note, then it is not used
# An unattended heater: a sensor that does not move while it runs is not believed, and it never runs without a break.
HEATER_PROOF_H, HEATER_MAX_H, HEATER_REST = 1.5, 4, 30 * 60
PEAK_S = 5 * 60
OVER_LAST = 3 * 60  # s above the limit before a heater that runs to the last goes too: the others go first
LIMIT_REST = 15 * 60  # s what the limit has switched off stays off, so that it does not click
WATER_LOST = 5 * 60  # s without the tank's sensor before the emergency cut-off
WATER_PROOF_H = 2.0  # h the element may run while the tank's sensor does not move
WATER_LAST = 150  # min of the night tariff left when the tank no longer waits for the battery
WATER_BACK = 5.0  # the tank is heated again when it is this much below the goal
SOC_BACK = 3.0  # % the battery may lose again before the floors stop: no clicking at the threshold
FLOOR_OVER = 1.0  # floors store heat at night until the room is this much above its goal
WARM_TOP = 28.0  # a floor warmed before the day tariff does not heat a room beyond this
LIFT_MAX = 2.0  # how far above the goal a thermostat standing in another room may be raised
BOILER_SPARE = 1.5  # extra room needed for a larger boiler stage
BOILER_PAUSE = 15 * 60
GRID_HOLD = 5 * 60
RESUME = 15 * 60  # s a restart may take
BLINK = 3 * 60  # s without the grid before it is an outage: after a return it often blinks a few times
PUMP_HOLD = 5 * 60  # s the last reading of the heat pump counts while it is out of the network
RESTART_KW = 0.5  # extra room needed to switch something on that is off now


@dataclass
class Memory:
    """What the previous plan decided; gives hysteresis and minimum on/off times."""
    demand: dict[str, bool] = field(default_factory=dict)
    on: dict[str, bool] = field(default_factory=dict)
    changed: dict[str, float] = field(default_factory=dict)
    wished: dict[str, bool] = field(default_factory=dict)  # what own thresholds of a device last said
    short: bool = False
    cold: bool = False  # cold enough for the boiler
    late: bool = False  # the battery will not be full before the next outage
    lag_since: float | None = None
    soc_ready: dict[bool, bool] = field(default_factory=dict)  # is the battery full enough for the electric floors, by primary
    chill_since: float | None = None  # the heat pump is off and the floor's water is cold, since when
    chilled: bool = False  # for long enough: circulating it is of no use
    boiler_kw: float = 0.0
    grid: str = "unknown"
    grid_ts: float = 0.0
    over_since: float | None = None  # since when the grid power is above the limit
    dark_since: float | None = None  # when the grid went away
    boiler_ts: float = 0.0
    totals: list[tuple[float, float, bool]] = field(default_factory=list)  # the grid power of the last minutes
    blocked: dict[str, float] = field(default_factory=dict)  # by the limit, until when
    pump_off: float | None = None  # since when the heat pump is switched off
    rest: dict[str, float] = field(default_factory=dict)  # heaters that take a break, until when
    deaf: dict[str, float] = field(default_factory=dict)  # heaters stopped as the sensor did not react, since when
    values: dict[str, list[float]] = field(default_factory=dict)  # room sensors: [value, since]
    water_lost: float | None = None  # since when the tank's sensor is gone
    water_deaf: float | None = None  # the tank's temperature that did not move while the element ran
    water: str = ""  # why the hot water is being heated now
    returns: float | None = None  # the planned end of this outage, kept when the schedule moves on
    level: int = 0  # how far heating is cut in this outage
    turn: float | None = None  # since when the heat pump ought to be stopped, or started again
    base: list[tuple[float, float]] = field(default_factory=list)  # the house load without heating
    last_on: float = 0.0  # when the last electric device was allowed on
    charge_ts: float = 0.0  # when the battery was last seen charging
    full: bool = False  # charged, and not much used since
    late_ts: float = 0.0  # when it was last too late to charge in time
    hp_seen: tuple[float, bool, float | None] | None = None  # the heat pump: when, on, kW
    outage: bool = False
    shed: set[str] = field(default_factory=set)  # what the outage switched off and is not back yet


SMALL_KW = 1.0


def small(device: dict[str, Any]) -> bool:
    """A ceramic heater of some hundred watts: once on, it is left alone until the room is warm."""
    return device["kind"] == "heater" and device["kw"] <= SMALL_KW


def resume(settings: dict[str, Any], memory: Memory, left: dict[str, float], ts: float) -> None:
    """After a restart: what was heating is taken over as it is, up to the upper threshold it was heating to."""
    for room in settings["rooms"]:
        for device in room["devices"]:
            if 0 <= ts - left.get(device["entity"], float("-inf")) < RESUME:
                memory.on[device["entity"]] = memory.wished[device["entity"]] = memory.demand[room["name"]] = True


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


FLOOR_LIKE = ("floor",)


def running(states: States, device: dict[str, Any]) -> bool | None:
    """Like is_on. A floor thermostat that does not tell whether it heats is judged by its temperatures."""
    entity = device["entity"]
    on = is_on(states, entity)
    if on and device["kind"] in FLOOR_LIKE and entity.startswith("climate."):
        attributes = states[entity].get("attributes") or {}
        here, goal = attributes.get("current_temperature"), attributes.get("temperature")
        if not attributes.get("hvac_action") and isinstance(here, (int, float)) and isinstance(goal, (int, float)):
            return goal > here
    return on


def in_window(window: str, now: datetime) -> bool:
    start, end = ((int(p[:2]) * 60 + int(p[3:])) for p in window.split("-"))
    minute = now.hour * 60 + now.minute
    return start <= minute < end if start < end else minute >= start or minute < end


def _before_day(settings: dict[str, Any], now: datetime) -> float:
    """Minutes left of the night tariff; without end by day."""
    window = settings["tariff"]["night"]
    if not in_window(window, now):
        return float("inf")
    end = window.split("-")[1]
    return (int(end[:2]) * 60 + int(end[3:]) - now.hour * 60 - now.minute) % 1440


def _age_minutes(item: dict[str, Any], now: datetime) -> float:
    stamp = item.get("last_reported") or item.get("last_updated")
    if not stamp:
        return 0.0
    return (now - datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))).total_seconds() / 60


def watch_values(settings: dict[str, Any], states: States, now: datetime, known: dict[str, list[float]]) -> bool:
    """Remembers since when each room sensor shows the same value. Home Assistant's own times also move when
    a silent sensor only comes back with its old value."""
    changed = False
    for entity in {e for r in settings["rooms"] for e in r["sensors"]}:
        value = number(states, entity)
        if value is not None and (entity not in known or known[entity][0] != value):
            known[entity] = [value, now.timestamp() if entity in known else now.timestamp() - _age_minutes({"last_updated": states[entity].get("last_changed")}, now) * 60]
            changed = True
    return changed


def room_temperature(room: dict[str, Any], states: States, now: datetime, max_age: float,
                     known: dict[str, list[float]] | None = None) -> tuple[float | None, str]:
    """Median of the fresh sensors; the thermostat's own reading when there are none."""
    def same(entity: str) -> float:  # h with the same value
        return (now.timestamp() - known[entity][1]) / 3600 if known and entity in known else 0.0

    good = {e: v for e in room["sensors"] if (v := number(states, e)) is not None and -30 < v < 60
            and _age_minutes(states[e], now) <= max_age and same(e) < FROZEN_H}
    value = ((states.get(room["thermostat"]) or {}).get("attributes") or {}).get("current_temperature")
    if good:
        quiet, reading = min(same(e) for e in good), round(median(good.values()), 1)
        if quiet < QUIET_H:
            return reading, ""
        note = f"показание не меняется {quiet:.0f} ч, проверьте датчик"
        if isinstance(value, (int, float)) and any(d["kind"] == "heater" for d in room["devices"]):
            reading = max(reading, round(float(value), 1))  # with a heater in the room the warmer reading is the safe one
        return reading, note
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

    def __init__(self, settings: dict[str, Any], states: States, managed: list[tuple[str, float]],
                 charging_kw: float = 0.0) -> None:
        grid = settings["grid"]
        self.limit, self.phase_limit, self.margin = grid["limit_kw"], grid["phase_limit_kw"], grid["margin_kw"]
        self.total = kilowatts(states, grid["power"])
        # The inverter limits its own import: what is switched on behind it takes from the charging first.
        # Counted on only while the total is within the limit, so a wrong guess corrects itself.
        self.flex = charging_kw if self.total is not None and (self.limit is None or self.total <= self.limit - self.margin) else 0.0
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

    def take(self, kw: float, phase: str, running: bool, three_phase: bool = False, force: bool = False,
             spare: float = RESTART_KW, inside: bool = False, now_kw: float = 0.0) -> str:
        """Reserves the power; returns why it does not fit, or an empty string.
        A one-phase device with no phase set is counted on every phase: the safe side."""
        spare = 0 if running else spare
        flex = min(max(0.0, kw - now_kw), self.flex) if inside else 0.0  # what already runs is not displacing anything new
        reason = ""
        if self.blind and not running:
            reason = "нет данных о потреблении от сети"
        if not reason and self.limit is not None and self.used is not None:
            free = self.limit - self.margin - self.used
            if kw - flex + (spare if kw > flex else 0) > free:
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
        self.flex -= flex
        if self.used is not None:
            self.used += kw - flex
        for name, value in self.phase_used.items():
            if value is not None and (three_phase or phase in ("", name)):
                self.phase_used[name] = value + (kw / 3 if three_phase else kw)
        return reason


def _blink(settings: dict[str, Any], states: States, now: datetime, memory: Memory) -> bool:
    """The grid has only just gone. Not with a nearly empty battery."""
    grid, ts = grid_state(settings, states), now.timestamp()
    if grid == "on":
        memory.dark_since = None
    elif grid == "off" and memory.dark_since is None:
        stamp = (states.get(settings["grid"]["status"]) or {}).get("last_changed")
        if stamp:
            memory.dark_since = min(ts, datetime.fromisoformat(str(stamp).replace("Z", "+00:00")).timestamp())
        else:
            memory.dark_since = ts if memory.grid == "on" else 0.0  # after a start: nobody knows since when
    soc = number(states, settings["grid"]["soc"])
    return grid == "off" and ts - memory.dark_since < BLINK and (soc is None or soc > settings["battery"]["reserve"])


def plan(settings: dict[str, Any], states: States, now: datetime, memory: Memory) -> dict[str, Any]:
    """`now` is in the house's time zone. Updates `memory`, but not for a blink of the grid: what is decided
    then is shown and not carried out ("blink"), and afterwards everything goes on as before it."""
    blink = _blink(settings, states, now, memory)
    result = _plan(settings, states, now, copy.deepcopy(memory) if blink else memory)
    result["blink"] = blink
    if blink:
        result["warnings"].append("Сеть только что пропала. Ждём 3 минуты, пока ничего не выключаем")
    return result


def _plan(settings: dict[str, Any], states: States, now: datetime, memory: Memory) -> dict[str, Any]:
    from outlook import outlook  # it uses this module's readers

    warnings: list[str] = []
    night = in_window(settings["tariff"]["night"], now)
    ts = now.timestamp()
    grid = grid_state(settings, states)
    if grid != "unknown":
        memory.grid, memory.grid_ts = grid, ts
    elif ts - memory.grid_ts < GRID_HOLD:  # the sensor blinked
        grid = memory.grid
    outage, grid_on = grid == "off", grid == "on"
    hp, boiler, banya = settings["heat_pump"], settings["boiler"], settings["banya"]
    readings = [v for e in settings["outdoor"] if (v := number(states, e)) is not None]
    outdoor = round(median(readings), 1) if readings else None

    # --- Rooms and their devices as they are
    rooms: list[dict[str, Any]] = []
    for item in settings["rooms"]:
        temperature, note = room_temperature(item, states, now, settings["sensor_max_age_min"], memory.values)
        if temperature is None:
            warnings.append(f"{item['name']}: {note}, комната не учитывается")
        devices = []
        for device in item["devices"]:
            working = running(states, device)
            actual = kilowatts(states, device["power"]) if device["power"] else None
            devices.append({**device, "running": working,
                            "_now_kw": actual if actual is not None else (device["kw"] if working else 0.0)})
        rooms.append({
            "name": item["name"], "floor": item["floor"], "icon": item["icon"], "priority": item["priority"], "temperature": temperature,
            "note": note, "minimum": item["minimum"], "primary": item["primary"], "presence": item["presence"],
            "occupied": item["occupied"] or not item["presence"], "thermostat": None, "devices": devices, "_item": item,
        })

    # --- Battery and outage: how far to cut, is the inverter busy charging
    hp_on = is_on(states, hp["switch"]) if hp["switch"] else None
    hp_kw = kilowatts(states, hp["power"])
    if hp_on is not None:
        memory.hp_seen = (ts, hp_on, hp_kw)
    elif memory.hp_seen and 0 <= ts - memory.hp_seen[0] < PUMP_HOLD:
        # Its Wi-Fi blinked. Without this its power would count as house load and switch everything else off.
        hp_on, hp_kw = memory.hp_seen[1:]
    device_kw = sum(d["_now_kw"] for r in rooms for d in r["devices"] if d["inverter"])
    keep_kw = sum(d["kw"] for r in rooms for d in r["devices"] if d["keep"])
    if outage and not memory.outage and hp_on is False:
        memory.level = 3  # stopped before a restart, most likely by us
    power = outlook(settings, states, now, memory, outage,
                    (hp_kw if hp_kw is not None else hp["run_kw"] if hp_on else 0.0) + device_kw, keep_kw)
    level, charging = power["level"], power["charging"]
    from_soc = {True: settings["battery"]["floors_first"], False: settings["battery"]["floors_rest"]}  # the primary rooms and the others
    for first, edge_soc in from_soc.items():
        if power["soc"] is not None:
            memory.soc_ready[first] = power["soc"] > edge_soc - (SOC_BACK if memory.soc_ready.get(first) else 0)
    ready = {first: not power["late"] and (not charging if power["soc"] is None else memory.soc_ready[first]) for first in from_soc}
    if outage and not memory.outage:
        memory.shed = {d["entity"] for r in rooms for d in r["devices"]
                       if d["running"] and not d["keep"] and d["kind"] != "water_floor"}
    memory.outage = outage

    # --- Demand. Primary rooms decide first: the others get extra heat only when these are warm.
    def set_demand(room: dict[str, Any], comfort: bool) -> None:
        item, temperature = room["_item"], room["temperature"]
        goal = item["target"] + (item["night_boost"] if night and grid_on else 0) if comfort else item["minimum"]
        was = memory.demand.get(room["name"], False)
        demand = temperature is not None and temperature < (goal if was else goal - settings["hysteresis"])
        memory.demand[room["name"]] = demand
        room.update(goal=goal, demand=demand, critical=temperature is not None and temperature < item["minimum"])

    primary = [r for r in rooms if r["primary"] and r["occupied"]]
    for room in primary:
        set_demand(room, True)
    outlet, setpoint = number(states, hp["outlet"]), number(states, hp["setpoint"])
    edge = 1.0 if memory.short else 0.0
    frost = outdoor is not None and outdoor < settings["frost_below"] + edge
    behind = bool(hp_on and outlet is not None and setpoint is not None and setpoint - outlet > hp["lag"] - 2 * edge)
    if not behind:
        memory.lag_since = None
    elif memory.lag_since is None:
        memory.lag_since = ts
    # The flow is always behind for a while after a start or a defrost: only a lasting lag counts.
    lagging = behind and ts - memory.lag_since >= hp["lag_min"] * 60
    if hp["collector"] and hp_on is False:
        collector = number(states, hp["collector"])
        if collector is None or collector < hp["collector_below"] + (5 if memory.chilled else 0):
            memory.chill_since = memory.chill_since or ts
            memory.chilled = memory.chilled or ts - memory.chill_since >= hp["collector_min"] * 60
        else:
            memory.chill_since, memory.chilled = None, False
    elif hp_on is not False:
        memory.chill_since, memory.chilled = None, False
    hp_dead = bool(hp["switch"]) and hp_on is None
    short = memory.short = frost or lagging or hp_dead
    if frost:
        short_why = f"на улице {outdoor:g}°, ниже {settings['frost_below']:g}°"
    elif lagging:
        short_why = f"подача {outlet:g}° при уставке {setpoint:g}° дольше {hp['lag_min']:g} мин"
    else:
        short_why = "нет связи с тепловым насосом" if hp_dead else ""
    primary_warm = not any(r["demand"] for r in primary)
    good_night = night and grid_on and primary_warm and ready[False] and not short
    for room in rooms:
        if room not in primary:
            # An empty room is held at its minimum and warmed up only on a good night.
            set_demand(room, room["occupied"] or good_night)
            if level >= 2 and not room["primary"]:
                set_demand(room, False)
    # Below the minimum first (coldest relative to its minimum), then by priority.
    ranked = sorted(rooms, key=lambda r: (
        not r["critical"], r["priority"], (r["temperature"] or 0) - r["minimum"]))

    # --- Grid budget, without the power that is already used by what we decide about
    boiler_on = not outage and any(is_on(states, e) for e in boiler["switches"])  # it is not behind the inverter
    boiler_kw = kilowatts(states, boiler["power"])
    managed: list[tuple[str, float]] = [("", hp_kw or 0.0)]
    memory.totals = [row for row in memory.totals if ts - row[0] < PEAK_S]
    if (total := kilowatts(states, settings["grid"]["power"])) is not None:
        memory.totals.append((ts, total, boiler_on))
    if boiler_on and boiler_kw is None and memory.boiler_kw and total is not None:
        # No reading, and its own thermostat clicks: the highest total of the last minutes contains its power,
        # and to what was measured before it started its power is added.
        peak = max(v if on else v + memory.boiler_kw for _, v, on in memory.totals)
        managed.append(("", memory.boiler_kw - (peak - total)))
    elif boiler_on or boiler_kw:
        # Without a reading a running boiler is not credited: its power then stays counted as house load.
        managed.append(("", boiler_kw or 0.0))
    for room in rooms:
        for device in room["devices"]:
            if device["phase"]:
                managed.append((device["phase"], device["_now_kw"]))
            elif settings["grid"]["phase_limit_kw"] is None:
                managed.append(("", device["_now_kw"]))
            # A device on an unknown phase with a phase limit stays in the house load: the safe side.
    budget = Budget(settings, states, managed, max(0.0, power["power_kw"] or 0.0) if charging else 0.0)
    above = budget.total is not None and budget.limit is not None and budget.total > budget.limit
    memory.over_since = (memory.over_since or ts) if above else None
    if budget.limit is None and budget.phase_limit is None:
        warnings.append("Лимит сети не задан: мощность не ограничивается")
    elif budget.blind and not outage:
        warnings.append("Нет показаний потребления от сети: ничего нового не включаем")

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
            # The warmest wish that is already met: an empty room next to a lived-in one does not lower it.
            want, reason = max(r["goal"] for r in members if r["temperature"] is not None), "температура достигнута"
            if not any(r["occupied"] for r in members):
                reason = "никто не живёт, держим минимум"
            elif level >= 2 and not any(r["primary"] for r in members):
                reason = "бережём батарею, держим минимум"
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
        setpoint_now = attributes.get("temperature")
        if (outage and want is not None and isinstance(setpoint_now, (int, float)) and want > setpoint_now
                and not any(r["primary"] or r["critical"] for r in members)):
            want, reason = setpoint_now, "нет света: не догреваем, держим как было"
        for room in members:
            room["thermostat"] = {
                "entity": entity, "setpoint": attributes.get("temperature"), "want": want, "reason": reason,
                "shared": [r["name"] for r in members if r is not room],
            }

    # --- Heat pump: first in line, the cheapest heat
    any_demand = any(r["demand"] or r["critical"] for r in rooms)
    pump = {"want": "on", "reason": "основной источник тепла", "running": hp_on, "kw": hp_kw} if hp["switch"] else None
    if pump and outage:
        pump["want"] = ("on", "eco", "eco", "off")[level]
        lasts = "" if power["hours"] is None else f", протянем {power['hours']:g} ч при нужных {power['need_h']:g}"
        charge = "заряд батареи неизвестен" if power["soc"] is None else f"батарея {power['soc']:g}%"
        pump["reason"] = f"нет света, {charge}{lasts}"
    elif pump and not any_demand and not short and rooms:
        pump.update(want="eco", reason="все комнаты прогреты")
    if pump and not outage:
        memory.pump_off = None if hp_on is not False else memory.pump_off or ts
        idle = memory.pump_off is not None and ts - memory.pump_off > 1800  # somebody has switched it off: nothing to keep free
        over = budget.take(0.0 if idle else max(hp_kw or 0.0, hp["max_kw"]), "", bool(hp_on), three_phase=True, force=True,
                           inside=True, now_kw=hp_kw or 0.0)
        if over:
            warnings.append(f"Тепловой насос: {over}. Насос оставляем, остальное отключаем")

    # --- Boiler: a backup that bypasses the inverter, so it also helps while the battery charges
    backup = None
    if boiler["stages_kw"]:
        backup = {"kw": 0, "stages": [], "running": boiler_on, "reason": "тепловой насос справляется"}
        very_cold = [r["name"] for members in zones.values() for r in members if r["critical"]]
        numbered = list(enumerate(boiler["stages_kw"], 1))
        options = sorted((sum(kw for _, kw in picked), [i for i, _ in picked])
                         for n in range(1, len(numbered) + 1) for picked in combinations(numbered, n))
        why, choices = "", []
        cold = memory.cold = outdoor is not None and outdoor < boiler["night_below"] + (0.5 if memory.cold else 0)
        late = power["late"]
        if outage or not grid_on:
            backup["reason"] = "нет света" if outage else "неизвестно, есть ли сеть"
        elif settings["control"]["enabled"] and not settings["control"]["boiler"]:
            backup["reason"] = "управление котлом выключено в настройках"  # so nothing may count on its heat
        elif not waiting:
            backup["reason"] = "все комнаты прогреты"
        elif short and very_cold and (night or boiler["by_day"]):
            why, choices = f"ниже минимума: {', '.join(very_cold)}", options[::-1]
        elif cold and late if boiler["need_both"] else late:
            # In any tariff: the heat pump then leaves the inverter's power to the battery.
            # Everything but the largest combination: the battery needs its share of the limit.
            why, choices = "не успеваем зарядить батарею до отключения, котёл греет вместо насоса", (options[:-1] or options)[::-1]
        elif cold and night and not boiler["need_both"]:
            why, choices = f"ночной тариф, на улице {outdoor:g}°", options[:1]
        elif cold and not boiler["need_both"]:
            backup["reason"] = "только ночной тариф"
        else:
            backup["reason"] = f"на улице не холоднее {boiler['night_below']:g}°, батарея заряжается вовремя"
        blocked = ""
        if boiler_on and not memory.boiler_ts:  # after a restart: what is running already
            on = [is_on(states, e) for e in boiler["stage_switches"]]
            memory.boiler_kw = sum(kw for kw, state in zip(boiler["stages_kw"], on) if state) or boiler["stages_kw"][0]
        current = memory.boiler_kw
        for kw, stages in choices:
            if kw > current and ts - memory.boiler_ts < BOILER_PAUSE:
                continue  # a larger stage only after a pause, a smaller one at once
            blocked = budget.take(kw, "", kw <= current, three_phase=True, spare=BOILER_SPARE)
            if not blocked:
                backup.update(kw=kw, stages=stages)
                break
        if grid_on and backup["kw"] != current:  # an outage does not switch it
            memory.boiler_kw, memory.boiler_ts = backup["kw"], ts
        if why:
            backup["reason"] = why + (f"; {blocked}" if blocked else "")
    if pump and not outage and charging and (power["late"] or backup and backup["kw"]):
        pump.update(want="eco", reason="не успеваем зарядить батарею до отключения" if power["late"]
                    else "батарея заряжается, помогает котёл")

    # --- Local devices, room by room in rank order, the cheapest kind first
    for room in ranked:
        temperature = room["temperature"]
        room["devices"].sort(key=lambda d: KIND_ORDER[d["kind"]])
        extra = not room["primary"] and any(r["primary"] for r in rooms)
        heating = 0  # electric sources already chosen for this room
        for device in room["devices"]:
            kind, entity, before = device["kind"], device["entity"], memory.on.get(device["entity"])
            if not device["control"]:  # shown as it is, and its power is counted
                on = bool(device["running"])
                if on and grid_on and kind != "water_floor":
                    budget.take(device["_now_kw"], device["phase"], True, force=True, inside=device["inverter"], now_kw=device["_now_kw"])
                heating += on and kind != "water_floor"
                device.update(want=on, reason="включаете вы, HeatAI только учитывает", setpoint=None, stop=False)
                continue
            demand, night_floor = room["demand"], False
            comfort = room["goal"] > room["minimum"] or room["occupied"]
            if temperature is not None and comfort:
                if device["on_below"] is not None:
                    # By what the thresholds said last, not by whether it ran: stopped in between for another
                    # reason, it goes on up to its upper threshold instead of waiting for the lower one.
                    was = memory.wished.get(entity, device["running"])
                    demand = temperature < device["off_above"] if was else temperature <= device["on_below"]
                    memory.wished[entity] = demand
                elif kind == "floor":
                    demand = night_floor = temperature < room["goal"] + FLOOR_OVER
            allowed = in_window(device["window"], now) if device["window"] else night
            zone = room["_item"]["thermostat"]
            want, why, protected, queued = False, "температура достигнута", False, False
            if temperature is None:
                why = "нет температуры"
            elif kind == "water_floor":
                # Heated by the heat pump: any tariff, but it takes its turn like the thermostats.
                protected = True
                collected = bool(hp["collector"]) and hp_on is False  # the water still in the circuit decides
                if collected and memory.chilled:
                    why = "тепловой насос выключен, вода в коллекторе остыла"
                elif pump and pump["want"] == "off" and not (collected and device["running"] and not power["out"]):
                    why = "тепловой насос выключен"
                elif level >= 2 and not room["primary"]:
                    why = "бережём батарею"
                elif device["warm_min"] and grid_on and _before_day(settings, now) <= device["warm_min"] and temperature < WARM_TOP \
                        and (device["warm_below"] is None or outdoor is not None and outdoor < device["warm_below"]):
                    want, why = True, "прогреваем пол перед дневным тарифом"
                elif not demand and not room["critical"]:
                    pass
                elif short and zone and zone not in served and waiting:
                    why = "ждёт очереди"
                else:
                    want, why = True, "отдаёт тепло, оставшееся в коллекторе" if collected else "греет тепловой насос"
            elif small(device) and device["running"] and not (outage and power["out"]) and (demand or temperature < room["goal"]):
                want, why, protected = True, "греет, пока в комнате не станет тепло", True
            elif outage and device["keep"]:
                protected = True
                if power["out"]:
                    why = "батарея почти пуста"
                elif demand or room["critical"] or device["running"] and temperature < room["goal"]:
                    want, why = True, "нет света, эту комнату греем до последнего"
            elif not grid_on:
                why = "нет света" if outage else "неизвестно, есть ли сеть"
            elif room["critical"]:
                want, why, protected = True, "холоднее минимума", True
            elif not demand:
                why = "никто не живёт, минимум есть" if not room["occupied"] else why
            elif device["backup"] and not short and hp_on is not False:
                why = "тепловой насос справляется"
            elif not allowed and not (kind == "ac" and (short or device["backup"])):
                why = "не его часы" if device["window"] else "дневной тариф, минимум есть"
            elif device["outdoor_max"] is not None and (outdoor is None or outdoor > device["outdoor_max"]):
                why = f"на улице теплее {device['outdoor_max']:g}°"
            elif not ready[not extra] and not device["keep"] and device["inverter"]:
                why = "сначала заряжаем батарею, до отключения мало времени" if power["late"] else f"ждём, пока батарея зарядится до {from_soc[not extra]:g}%"
            elif extra and not primary_warm:
                why = "сначала " + ", ".join(r["name"] for r in primary if r["demand"])
            elif heating and kind == "heater" and device["on_below"] is None and room["goal"] - temperature < 1:
                why = "хватает других источников"
            else:
                want = True
                why = "насосу не хватает мощности" if not allowed else "запасает тепло ночью" if night_floor \
                    and not room["demand"] else "по своему порогу" if device["on_below"] is not None else "ночной тариф"
            if want and device["running"] is None:
                want, why = False, "нет связи с устройством"
            held = before is not None and device["running"] is not None and before != want and not room["critical"] \
                and not protected and grid_on and temperature is not None \
                and ts - memory.changed.get(entity, 0) < settings["min_switch_min"] * 60
            if held:
                want, why = before, "не переключаем слишком часто"
            if kind == "heater":
                unsafe = _heater_unsafe(room["_item"], entity, states, now, memory, bool(device["running"]), not small(device))
                if want and unsafe:
                    want, why = False, unsafe
            starting = want and not protected and not before and not device["running"]
            if starting and ts - memory.last_on < settings["ramp_min"] * 60:
                want, why = False, "включаем по одному" + (", возвращаем после отключения" if entity in memory.shed else "")
                queued = True
            blocked_now = False
            if want and grid_on and ts < memory.blocked.get(entity, 0) and not (small(device) and device["running"]):
                blocked_now = True
                want, why = False, "недавно не хватило места в лимите сети, ждём"
            if want and grid_on and kind != "water_floor":  # its switch is only a small circulation pump
                on = bool(device["running"])
                blocked = budget.take(device["kw"], device["phase"], on, inside=device["inverter"], now_kw=device["_now_kw"])
                if blocked and on and (small(device) or device["keep"] and budget.total is not None and budget.phase_limit is None
                                       and not (above and ts - memory.over_since >= OVER_LAST)):
                    # Runs to the last: what is only reserved for others, or the margin, does not stop it.
                    budget.take(device["kw"], device["phase"], True, force=True, inside=device["inverter"], now_kw=device["_now_kw"])
                    blocked = ""
                if blocked:
                    blocked_now = True
                    want, why = False, blocked
                    if device["running"]:
                        memory.blocked[entity] = ts + LIMIT_REST
            if want and starting:
                memory.last_on = ts
            if want and entity in memory.shed and grid_on:
                memory.shed.discard(entity)
                why += ", вернули после отключения"
            if before != want and not queued:
                memory.on[entity] = want
                memory.changed[entity] = ts
            heating += want and kind != "water_floor"
            freezing = outdoor is not None and device["cold_below"] is not None and outdoor <= device["cold_below"]
            setting = device["set_day"] if not want else \
                device["set_cold"] if freezing and device["set_cold"] is not None else device["set_night"]
            # A floor that is only "not wanted" keeps its day setpoint; one that must not draw power is stopped.
            stop = not want and (not grid_on or charging or not ready[not extra] or blocked_now)
            device.update(want=want, reason=why, setpoint=setting, stop=stop)

    # --- Bathhouse pump: pulses, so that it does not cool the whole circuit
    bath = None
    if banya["pump"]:
        cycle = banya["on_min"] + banya["off_min"]
        pulse = int(ts // 60) % cycle < banya["on_min"]
        freezing = outdoor is not None and outdoor < banya["below"]
        rhythm = f"{banya['on_min']} мин через {banya['off_min']}"
        bath = {"occupied": banya["occupied"], "running": is_on(states, banya["pump"]), "active": False, "want": False,
                "reason": f"никого нет, на улице не холоднее {banya['below']:g}°"}
        if outage and power["out"]:
            bath["reason"] = "батарея почти пуста"
        elif outage and not freezing:
            bath["reason"] = "нет света"
        elif freezing or banya["occupied"]:
            bath.update(active=True, want=pulse, reason=f"{'мороз' if freezing else 'есть люди'}, импульсы: {rhythm}")

    water = _water(settings, states, now, memory, power, budget, grid_on) if settings["water"]["ten"] else None

    for room in rooms:
        del room["_item"]
        for device in room["devices"]:
            del device["_now_kw"]
    return {
        "time": now.isoformat(timespec="seconds"), "night": night, "grid": grid, "outdoor": outdoor, "soc": power["soc"],
        "short": short, "short_reason": short_why, "power": power, "good_night": good_night,
        "grid_kw": None if budget.total is None else round(budget.total, 2),
        "planned_kw": None if budget.used is None or outage else round(budget.used, 2),
        "limit_kw": budget.limit, "margin_kw": budget.margin,
        "phases": {p: None if v is None else round(v, 2) for p, v in budget.phases.items()},
        "phase_limit_kw": budget.phase_limit,
        "heat_pump": pump, "boiler": backup, "banya": bath, "water": water, "rooms": rooms, "warnings": warnings,
    }


def _heater_unsafe(room: dict[str, Any], entity: str, states: States, now: datetime, memory: Memory, on: bool, breaks: bool = True) -> str:
    """Why a heater must not run now, or an empty string."""
    ts, since = now.timestamp(), [memory.values[e][1] for e in room["sensors"] if e in memory.values]
    if on:
        ran = _age_minutes({"last_updated": states[entity].get("last_changed")}, now) / 60
        if breaks and ran >= HEATER_MAX_H:
            memory.rest[entity] = ts + HEATER_REST
        if ran >= HEATER_PROOF_H and since and max(since) < ts - ran * 3600:
            memory.deaf[entity] = ts
    if entity in memory.deaf:
        if since and max(since) <= memory.deaf[entity]:
            return "датчик комнаты не реагирует на обогрев, проверьте его"
        del memory.deaf[entity]
    return f"перерыв после {HEATER_MAX_H} ч работы" if ts < memory.rest.get(entity, 0) else ""


def _since_change(states: States, entity: str, now: datetime) -> float:
    """Hours since the state of an entity changed; 0 when it is not known."""
    stamp = (states.get(entity) or {}).get("last_changed")
    return (now - datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))).total_seconds() / 3600 if stamp else 0.0


def _water(settings: dict[str, Any], states: States, now: datetime, memory: Memory, power: dict[str, Any],
           budget: Budget, grid_on: bool) -> dict[str, Any]:
    """The element of the hot water tank: last in line for the power, after all the rooms."""
    rules = settings["water"]
    temperature, running = number(states, rules["temp"]), is_on(states, rules["ten"])
    pv, load, soc = kilowatts(states, rules["pv"]), kilowatts(states, rules["inverter"]), power["soc"]
    out = {"temperature": temperature, "running": running, "want": False, "goal": rules["max"], "reason": "", "hard": False, "alarm": "",
           "guarded": rules["alarm_on"], "alarm_at": rules["alarm"]}
    ts = now.timestamp()
    was, memory.water = memory.water, ""
    going = bool(was and running)

    def inside(key: str) -> bool:
        return bool(rules[key]) and in_window(rules[key], now)

    mode, goal, start = "", rules["max"], rules["max"] - WATER_BACK
    if inside("night"):
        mode, start = "ночной нагрев", min(start, rules["night_below"])
    elif inside("sun") and pv is not None and pv >= rules["sun_kw"] * (0.7 if was == "греем от солнца" else 1) and soc is not None and soc >= rules["sun_soc"]:
        mode = "греем от солнца"
    elif inside("evening"):
        mode, goal, start = "вечерний догрев", min(rules["evening_to"], rules["max"]), rules["evening_below"]
    out["goal"] = goal
    still = min(_since_change(states, rules["ten"], now), _since_change(states, rules["temp"], now)) if running else 0.0
    # "hard": off at once, whoever has switched it on.
    if temperature is None:
        out.update(reason="нет температуры бака, не греем", hard=True)
    elif temperature >= rules["max"]:
        out.update(reason=f"бак нагрет до {rules['max']:g}°", hard=True)
    elif still >= WATER_PROOF_H:
        memory.water_deaf = temperature
        out.update(reason="ТЭН греет, а датчик бака не меняется, проверьте их", hard=True)
    elif memory.water_deaf == temperature:
        out.update(reason="ТЭН греет, а датчик бака не меняется, проверьте их", hard=True)
    elif not grid_on:
        out["reason"] = "нет света"
    elif not mode:
        out["reason"] = "не время"
    elif not (temperature < goal if going else temperature <= start):
        out["reason"] = f"{mode}: воды хватает, включим при {start:g}°"
    elif power["late"]:
        out["reason"] = "сначала заряжаем батарею, до отключения мало времени"
    elif power["charging"] and mode == "ночной нагрев" and _before_day(settings, now) > WATER_LAST:
        out["reason"] = "сначала заряжаем батарею"
    elif load is not None and load > rules["inverter_kw"] + (rules["kw"] if running else 0):
        out["reason"] = f"инвертор загружен: {load:.1f} кВт"
    else:
        own = kilowatts(states, rules["power"])
        # Until it is told apart, a running element is part of the house load already.
        blocked = "" if running else budget.take(rules["kw"], "", False, inside=True, now_kw=own or 0.0)
        out["reason"] = blocked or f"{mode} до {goal:g}°"
        out["want"] = not blocked
        if running and budget.limit is not None and budget.total is not None and budget.total > budget.limit - budget.margin:
            out.update(want=False, reason="превышен лимит сети")
    if out["want"]:
        memory.water = mode
    memory.water_lost = (memory.water_lost or ts) if temperature is None else None
    if rules["alarm_on"]:
        if temperature is None and ts - memory.water_lost >= WATER_LOST:
            out["alarm"] = "датчик бака пропал"
        elif temperature is not None and temperature >= rules["alarm"]:
            out["alarm"] = f"бак {temperature:g}°, аварийный порог {rules['alarm']:g}°"
        elif temperature is not None and memory.water_deaf == temperature:
            out["alarm"] = "датчик бака не меняется, хотя ТЭН греет"
    return out


def decisions(result: dict[str, Any]) -> dict[str, tuple[str, str]]:
    """Flat {what: (decision, reason)}, used to log only what changed."""
    out: dict[str, tuple[str, str]] = {}
    if result["heat_pump"]:
        words = {"on": "работает", "eco": "экономный режим", "off": "выключить"}
        out["Тепловой насос"] = (words[result["heat_pump"]["want"]], result["heat_pump"]["reason"])
    if result["boiler"]:
        stages = " и ".join(map(str, result["boiler"]["stages"]))
        out["Котёл"] = (f"ступень {stages}, {result['boiler']['kw']:g} кВт" if stages else "выключен", result["boiler"]["reason"])
    if result["banya"]:  # not every pulse
        out["Баня"] = ("импульсы" if result["banya"]["active"] else "выключена", result["banya"]["reason"])
    if result["water"]:
        out["Горячая вода"] = ("греем" if result["water"]["want"] else "не греем", result["water"]["reason"])
    if result["grid"] == "off":
        power = result["power"]
        until = f"{power['why'] + ', ждём до' if power['why'] else 'свет ждём в'} {power['returns'][11:16]}" if power["returns"] else power["why"]
        out["Без света"] = (power["level_text"], until)
    for room in result["rooms"]:
        if room["thermostat"] and room["thermostat"]["want"] is not None:
            names = ", ".join(sorted([room["name"], *room["thermostat"]["shared"]]))
            out[f"Термостат: {names}"] = (f"{room['thermostat']['want']:g}°", room["thermostat"]["reason"])
        for device in room["devices"]:
            out[f"{room['name']}, {device['entity']}"] = (
                ("включить" if device["want"] else "выключить")
                + (f", {device['setpoint']:g}°" if device["setpoint"] is not None else ""), device["reason"])
    return out
