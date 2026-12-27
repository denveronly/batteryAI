"""How long the battery lasts and when the grid returns. Pure, like the engine."""

from __future__ import annotations

from datetime import datetime
from statistics import median
from typing import Any

from engine import Memory, States, kilowatts, number

MARGIN = 1.1   # plan for a little longer than the schedule says
EASE = 1.4     # heating is raised again only when the battery would last this much longer than needed
LATE_MAX = 1.25  # h the grid may be late before the schedule is given up
BASE_S = 30 * 60  # the house load is the median of this time: a kettle or a lagging meter must not decide
STOP_S, START_S = 10 * 60, 30 * 60  # so long must it be needed before the heat pump is stopped, or started again
CHARGE_HOLD, LATE_HOLD = 15 * 60, 30 * 60  # charging comes in waves: heating does not follow each of them
BASE_KW = 1.0  # assumed house load without heating when it is not measured
# What each step of saving leaves of the heating.
LEVELS = ("обычный режим", "насос экономит", "насос экономит, греем только главные комнаты", "насос остановлен")


def moment(states: States, entity: str, now: datetime, key: str = "start_time") -> datetime | None:
    """A time from a timestamp sensor, or from a calendar's start_time / end_time."""
    item = states.get(entity) or {}
    raw = (item.get("attributes") or {}).get(key) if entity.startswith("calendar.") else item.get("state")
    try:
        value = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
    except ValueError:
        return None
    return value.astimezone(now.tzinfo) if value.tzinfo else value.replace(tzinfo=now.tzinfo)


def outlook(settings: dict[str, Any], states: States, now: datetime, memory: Memory, outage: bool,
            heating_kw: float, keep_kw: float) -> dict[str, Any]:
    """`heating_kw` is what heating takes from the inverter now, `keep_kw` what must run to the last."""
    battery, rules, hp = settings["battery"], settings["outage"], settings["heat_pump"]
    soc = number(states, settings["grid"]["soc"])
    power = kilowatts(states, battery["power"])
    load = kilowatts(states, battery["load"])
    ts = now.timestamp()
    memory.base = [row for row in memory.base if ts - row[0] < BASE_S]
    if load is not None:
        memory.base.append((ts, max(0.3, load - heating_kw)))
    base = median(kw for _, kw in memory.base) if memory.base else BASE_KW
    capacity = battery["capacity_kwh"]
    energy = None if soc is None or capacity is None else max(0.0, soc - battery["reserve"]) / 100 * capacity
    eco = min(hp["eco_kw"], hp["run_kw"])  # both are measured in different weather: economy never counts as more
    loads = [base + keep_kw + kw for kw in (hp["run_kw"], eco, eco * 0.7, 0.0)]
    hours = [None if energy is None else energy / kw for kw in loads]

    emergency = (states.get(rules["emergency"]) or {}).get("state") == "on"
    schedule = (states.get(rules["schedule"]) or {}).get("state")
    returns, why = None, ""
    if emergency:
        why = "аварийные отключения, графику не верим"
    elif outage and memory.returns and memory.returns <= ts < memory.returns + LATE_MAX * 3600:
        # The planned end has passed. The grid is often late, but seldom by more than this.
        returns, why = datetime.fromtimestamp(memory.returns + LATE_MAX * 3600, now.tzinfo), "свет задерживается"
    elif outage and rules["schedule"] and schedule != "on":
        why = "отключение не по графику"
    elif outage:
        returns = moment(states, rules["returns"], now, "end_time")
        if returns is None or returns <= now:
            returns, why = None, "время возврата неизвестно"
        else:
            memory.returns = returns.timestamp()
    if not outage:
        memory.returns = None
    following = moment(states, rules["next"], now) if not outage and not emergency else None
    if following and following <= now:
        following = None
    need = (returns - now).total_seconds() / 3600 + (0 if why else rules["late_hours"]) if returns else rules["unknown_hours"]

    level = 0
    if outage:
        def fits(step: int, factor: float) -> bool:
            return hours[step] is None or hours[step] >= need * factor

        level = next((i for i in range(3) if fits(i, MARGIN)), 3)
        if soc is None:
            level = max(level, 1)
        elif not returns or energy is None:  # nothing to calculate with: go by the charge
            low, high = (3, 3) if soc < settings["outage_soc_off"] else (1, 2) if soc < settings["outage_soc_eco"] else (0, 1)
            level = min(max(level, low), high)
        while level < memory.level and not fits(level, EASE):
            level += 1
        if soc is not None and not returns:
            level = min(level, high)  # an outage of unknown length is met step by step, not at once
        if soc is not None and soc <= battery["reserve"]:
            level = 3
        elif (level == 3) == (memory.level == 3):
            memory.turn = None
        elif not (level == 3 and soc is not None and not returns and soc < settings["outage_soc_off"]):
            # The compressor does not like short runs: a stop and a start both wait until they are sure.
            memory.turn = memory.turn or ts
            if ts - memory.turn < (STOP_S if level == 3 else START_S):
                level = 2 if level == 3 else 3
            else:
                memory.turn = None
        memory.level = level
    else:
        memory.level, memory.turn = 0, None
    memory.full = soc is not None and soc >= battery["charged"] - (3 if memory.full else 0)
    flowing = not outage and soc is not None and not memory.full and power is not None and power > 0.3
    if outage or memory.full:
        memory.charge_ts = 0.0
    elif flowing:
        memory.charge_ts = ts
    charging = flowing or ts - memory.charge_ts < CHARGE_HOLD
    full_in = None
    if flowing and capacity:
        full_in = (100 - soc) / 100 * capacity / power
    # Once late, it takes a clear reserve to be in time again: help itself speeds the charging up.
    left = (following - now).total_seconds() / 3600 if following else None
    if full_in and left is not None and full_in > left * (0.8 if memory.late else 1):
        memory.late_ts = ts
    late = memory.late = left is not None and charging and ts - memory.late_ts < LATE_HOLD
    return {
        "soc": soc, "power_kw": power, "base_kw": round(base, 2), "charging": charging, "late": late,
        "full_in_h": None if full_in is None else round(full_in, 1),
        "hours": None if hours[level] is None else round(hours[level], 1),
        "hours_by_level": [None if h is None else round(h, 1) for h in hours],
        "level": level, "level_text": LEVELS[level], "need_h": round(need, 1), "emergency": emergency, "why": why,
        "returns": returns.isoformat(timespec="minutes") if returns else None,
        "next": following.isoformat(timespec="minutes") if following else None,
        "out": soc is not None and soc <= battery["reserve"],
    }
