"""The hot water pumps: recirculation by time and by motion, and the tank's own pump. Pure, like the engine.

A pump gets an order only when what is wanted changes, so one switched by hand in between stays as the person left it."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from engine import States, in_window, is_on, number

RETRY_S = 300     # s an order is repeated while the pump does not show it
EVENING_MIN = 15  # min after the evening time in which the run may still begin


def windows(text: str) -> list[str]:
    return [part for part in text.replace(";", ",").replace(" ", "").split(",") if part]


def _circulation(rules: dict[str, Any], states: States, now: datetime, data: dict[str, Any]) -> tuple[bool, str]:
    if any(in_window(w, now) for w in windows(rules["circulation_times"])):
        return True, "по расписанию"
    hours = rules["motion_weekend" if now.weekday() >= 5 else "motion_weekdays"]
    ts = now.timestamp()
    if hours and in_window(hours, now) and is_on(states, rules["motion"]):
        data["motion_until"] = ts + rules["motion_min"] * 60
    if ts < data.get("motion_until", 0):
        return True, f"движение в ванной, ещё {rules['motion_min']:g} мин после него"
    return False, "не время"


def _tank(rules: dict[str, Any], temp: float | None, now: datetime, data: dict[str, Any]) -> tuple[bool, str]:
    ts, day = now.timestamp(), now.date().isoformat()
    if ts < data.get("tank_until", 0):
        return True, data.get("tank_why", "")
    why = ""
    if temp is not None and temp >= rules["tank_hot"]:
        why = f"бак горячее {rules['tank_hot']:g}°"
    elif rules["tank_evening"] and temp is not None and temp >= rules["tank_evening_from"] and data.get("evening") != day:
        start = int(rules["tank_evening"][:2]) * 60 + int(rules["tank_evening"][3:])
        if 0 <= now.hour * 60 + now.minute - start < EVENING_MIN:
            why, data["evening"] = f"вечером бак горячее {rules['tank_evening_from']:g}°", day
    if not why:
        return False, "не нужен"
    data["tank_until"], data["tank_why"] = ts + rules["tank_min"] * 60, why
    return True, why


def step(rules: dict[str, Any], temp: float | None, states: States, now: datetime, data: dict[str, Any]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Returns the orders and a report for the panel; `data` is kept between calls and restarts."""
    ts, orders, report = now.timestamp(), [], []
    for key, name in (("circulation", "Рециркуляция"), ("tank", "Насос бака")):
        entity = rules[key]
        if not entity:
            continue
        want, why = _circulation(rules, states, now, data) if key == "circulation" else _tank(rules, temp, now, data)
        running, kept = is_on(states, entity), data.setdefault("pumps", {}).setdefault(key, {"want": False})
        if want != kept["want"]:
            kept.update(want=want, until=ts + RETRY_S)
        if key == "tank" and not want:
            warm = temp is not None and temp >= rules["tank_off"]
            if warm and not kept.get("warm") and running:  # it was filling the tank with heat, and the tank has it now
                kept.update(until=ts + RETRY_S, full=True)
            if temp is not None:
                kept["warm"] = warm
            if kept.get("full") and ts < kept.get("until", 0):
                why = f"бак нагрет до {rules['tank_off']:g}°"
            else:
                kept.pop("full", None)
        if running is None and ts < kept.get("until", 0):
            kept["until"] = ts + RETRY_S  # no link: the order waits for it
        elif ts < kept.get("until", 0):
            if running == want:
                kept["until"] = 0
            else:
                orders.append({"name": name, "entity": entity, "on": want, "reason": why})
        report.append({"key": key, "name": name, "running": running, "want": want, "reason": why})
    return orders, report
