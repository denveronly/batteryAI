"""Ventilation run by hand: what each unit does now, what a button sends, and its history."""

from __future__ import annotations

from typing import Any

import history
from engine import States, number

STAGES = (20.0, 200.0, 230.0, 400.0)  # W of the heat exchanger: speed 1, 2, 3, and more than it should take
SLACK = 7.0       # W below a threshold before the lower speed is believed: the speeds overlap
SURGE_S = 60      # s; a shorter stay at a speed is the start-up surge or a passing speed
MODES = ("Standard", "Pause")


def stage(watts: float | None, before: int | None) -> int | None:
    if watts is None:
        return None
    now = sum(watts >= limit for limit in STAGES)
    if before and now == before - 1 and now > 0 and watts >= STAGES[before - 1] - SLACK:
        return before
    return now


def _state(states: States, entity: str) -> str | None:
    value = (states.get(entity) or {}).get("state") if entity else None
    return None if value in (None, "unavailable", "unknown") else value


def report(settings: dict[str, Any], states: States, stages: dict[str, int | None]) -> list[dict[str, Any]]:
    """What the panel shows. `stages` keeps the last speed of each exchanger."""
    out = []
    for fan in settings["fans"]:
        item: dict[str, Any] = {"name": fan["name"], "kind": fan["kind"]}
        if fan["kind"] == "exchanger":
            watts = number(states, fan["meter"])
            stages[fan["name"]] = now = stage(watts, stages.get(fan["name"]))
            item.update(on=None if now is None else now > 0, stage=now, watts=watts)
        else:
            power = _state(states, fan["switch"])
            item["on"] = None if power is None else power == "on"
        if fan["kind"] == "recuperator":
            item.update(mode=_state(states, fan["mode"]), turbo=_state(states, fan["turbo_active"]) == "on",
                        turbo_min=number(states, fan["turbo_time"]), result=_state(states, fan["result"]))
        out.append(item)
    return out


def command(fan: dict[str, Any], action: str, states: States) -> tuple[str, str, dict[str, Any]]:
    """The service call of a button. Raises ValueError with the reason when it must not be sent."""
    if fan["kind"] == "exchanger":
        watts = number(states, fan["meter"])
        if watts is None:
            raise ValueError("нет данных о мощности, непонятно, работает ли она")
        on = watts >= STAGES[0]
        if action in ("on", "off") and on == (action == "on"):  # the same button starts and stops it
            raise ValueError("уже работает" if on else "уже выключено")
        if action == "speed" and not on:
            raise ValueError("сначала включите")
        entity = {"on": fan["start"], "off": fan["start"], "speed": fan["speed"]}.get(action)
        if not entity:
            raise ValueError("Неверный запрос")
        if _state(states, entity) is None:
            raise ValueError("нет связи с устройством")
        return "switch", "turn_on", {"entity_id": entity}  # the relay lets the button go by itself
    if _state(states, fan["switch"]) is None:
        raise ValueError("нет связи с устройством")
    if action in ("on", "off"):
        return "switch", f"turn_{action}", {"entity_id": fan["switch"]}
    if fan["kind"] == "recuperator" and fan["turbo"] and action == "Turbo":
        return "button", "press", {"entity_id": fan["turbo"]}
    if fan["kind"] == "recuperator" and fan["mode"] and action in MODES:
        return "select", "select_option", {"entity_id": fan["mode"], "option": action}
    raise ValueError("Неверный запрос")


def entities(settings: dict[str, Any]) -> list[str]:
    ids = [settings["grid"]["status"], *(a["entity"] for a in settings["air"])]
    for fan in settings["fans"]:
        ids += [fan.get(key, "") for key in ("meter", "switch", "turbo_active")]
    return sorted({e for e in ids if e})


def speeds(rows: list[dict[str, Any]], start: float, end: float) -> dict[int, list[list[int]]]:
    """When the exchanger ran at each speed, from its power."""
    parts: list[list[Any]] = []  # [stage, from, to]
    now: int | None = None
    for i, row in enumerate(rows):
        now = stage(number({"x": row}, "x"), now)
        a = max(history._time(row), start)
        b = min(history._time(rows[i + 1]) if i + 1 < len(rows) else end, end)
        if b <= a:
            continue
        if parts and parts[-1][0] == now:
            parts[-1][2] = b
        else:
            parts.append([now, a, b])
    out: dict[int, list[list[int]]] = {1: [], 2: [], 3: []}
    for i, (level, a, b) in enumerate(parts):
        if not level:
            continue
        # A short stay belongs to the speed it settles at.
        if b - a < SURGE_S and i + 1 < len(parts) and parts[i + 1][0]:
            parts[i + 1][1] = a
            continue
        found = out[min(level, 3)]
        if found and a - found[-1][1] <= 1:
            found[-1][1] = round(b)
        else:
            found.append([round(a), round(b)])
    return out


def build(settings: dict[str, Any], rows: history.Rows, start: float, end: float) -> dict[str, Any]:
    """The same shape as the heating history, so the panel draws both alike."""
    def lane(kind: str, entity: str, ran: list[list[int]]) -> dict[str, Any]:
        found = rows.get(entity, [])
        return {"kind": kind, "entity": entity, "runs": ran, "known": bool(found),
                "gone": all(row.get("state") in ("unavailable", "unknown") for row in found)}

    units = []
    for fan in settings["fans"]:
        if fan["kind"] == "exchanger":
            ran = speeds(rows.get(fan["meter"], []), start, end)
            lanes = [lane(f"speed{level}", fan["meter"], ran[level]) for level in ran]
        else:
            lanes = [lane("run", fan["switch"], history.runs(fan["switch"], rows.get(fan["switch"], []), start, end))]
            if fan["kind"] == "recuperator" and fan["turbo_active"]:
                entity = fan["turbo_active"]
                lanes.append(lane("turbo", entity, history.runs(entity, rows.get(entity, []), start, end)))
        units.append({"name": fan["name"], "points": [], "lanes": lanes})
    air = [{"name": a["name"], "points": history.series(rows.get(a["entity"], []), start, end, low=0, high=20000), "lanes": []}
           for a in settings["air"]]
    grid = settings["grid"]["status"]
    dark = history.runs(grid, rows.get(grid, []), start, end, lambda row: row.get("state") == "off") if grid else []
    return {"from": round(start), "to": round(end), "rooms": units + [a for a in air if a["points"]], "sources": [], "outages": dark}
