"""What really happened, from the Home Assistant recorder: room temperatures and when each source ran."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from engine import is_on

HOURS = (12, 24, 72)
IDLE_KW = 0.5  # the heat pump is on, but its compressor rests
POINTS = 288  # per line; longer series are averaged
MERGE = 120  # s; a source that drops out for less than this is drawn as one run

Rows = dict[str, list[dict[str, Any]]]


def _time(row: dict[str, Any]) -> float:
    return datetime.fromisoformat(str(row.get("last_updated") or row["last_changed"]).replace("Z", "+00:00")).timestamp()


def series(rows: list[dict[str, Any]], start: float, end: float, attribute: str = "",
           low: float = -40, high: float = 60) -> list[list[float | None]]:
    """[[ts, mean], …] on an even grid. States hold until the next one; None where there is no data."""
    step = (end - start) / POINTS
    total, weight = [0.0] * POINTS, [0.0] * POINTS
    for i, row in enumerate(rows):
        raw = (row.get("attributes") or {}).get(attribute) if attribute else row.get("state")
        try:
            value = float(raw)
        except (TypeError, ValueError):
            continue
        if not low < value < high:
            continue
        a, b = max(_time(row), start), min(_time(rows[i + 1]) if i + 1 < len(rows) else end, end)
        index = int((a - start) / step)
        while a < b and index < POINTS:
            edge = min(b, start + (index + 1) * step)
            total[index] += value * (edge - a)
            weight[index] += edge - a
            a, index = edge, index + 1
    out = [[round(start + (i + 0.5) * step), round(total[i] / weight[i], 2) if weight[i] else None] for i in range(POINTS)]
    return out if any(v is not None for _, v in out) else []


def runs(entity: str, rows: list[dict[str, Any]], start: float, end: float, active=None) -> list[list[int]]:
    """[[from, to], …] while the entity was on / heating."""
    active = active or (lambda row: is_on({entity: row}, entity))
    out: list[list[int]] = []
    for i, row in enumerate(rows):
        if not active(row):
            continue
        a, b = max(_time(row), start), min(_time(rows[i + 1]) if i + 1 < len(rows) else end, end)
        if b <= a:
            continue
        if out and a - out[-1][1] <= MERGE:
            out[-1][1] = round(b)
        else:
            out.append([round(a), round(b)])
    return out


def levels(rows: list[dict[str, Any]], ran: list[list[int]], start: float, end: float, borders: list[float]) -> list[list[int]]:
    """[[from, to, level], …] inside the runs: 0 idle, 1 economy, 2 normal, 3 boost, from the mean power of each step."""
    unit = next((u for row in rows if (u := (row.get("attributes") or {}).get("unit_of_measurement"))), "W")
    scale = 1.0 if unit == "kW" else 0.001
    step, out = (end - start) / POINTS, []
    for t, value in series(rows, start, end, low=-1, high=1e6):
        level = None if value is None else 0 if value * scale < IDLE_KW else 1 + sum(value * scale >= b for b in borders)
        for x, y in ran if level is not None else ():
            a, b = max(x, t - step / 2), min(y, t + step / 2)
            if a >= b:
                continue
            if out and out[-1][2] == level and a - out[-1][1] <= 1:
                out[-1][1] = round(b)
            else:
                out.append([round(a), round(b), level])
    return out


def entities(settings: dict[str, Any]) -> list[str]:
    ids = [settings["heat_pump"]["switch"], settings["heat_pump"]["power"], settings["wood"]["temp"], settings["grid"]["status"], *settings["boiler"]["switches"]]
    for room in settings["rooms"]:
        ids += [*room["sensors"], room["thermostat"], *(d["entity"] for d in room["devices"])]
    return sorted({e for e in ids if e})


def build(settings: dict[str, Any], rows: Rows, start: float, end: float) -> dict[str, Any]:
    def lane(kind: str, entity: str) -> dict[str, Any]:
        found = rows.get(entity, [])
        return {"kind": kind, "entity": entity, "runs": runs(entity, found, start, end), "known": bool(found),
                "gone": all(row.get("state") in ("unavailable", "unknown") for row in found)}

    rooms = []
    for room in settings["rooms"]:
        points = next((p for e in room["sensors"] if (p := series(rows.get(e, []), start, end))), [])
        thermostat = room["thermostat"]
        if not points and thermostat:
            points = series(rows.get(thermostat, []), start, end, "current_temperature")
        lanes = [lane("thermostat", thermostat)] if thermostat else []
        rooms.append({"name": room["name"], "points": points,
                      "lanes": lanes + [lane(d["kind"], d["entity"]) for d in room["devices"]]})
    grid = settings["grid"]["status"]
    dark = runs(grid, rows.get(grid, []), start, end, lambda row: row.get("state") == "off") if grid else []

    def boiler_lane(entity: str) -> dict[str, Any]:
        """The boiler takes its power past the inverter: with the relay on but no grid it does not work."""
        found = lane("boiler", entity)
        for a, b in dark:
            found["runs"] = [part for x, y in found["runs"] for part in ([x, min(y, a)], [max(x, b), y]) if part[0] < part[1]]
        return found

    pump = settings["heat_pump"]["switch"]

    def pump_lane() -> dict[str, Any]:
        """With the power known, every run is split by how hard the pump works."""
        found, meter = lane("pump", pump), settings["heat_pump"]["power"]
        if rows.get(meter):
            found["levels"] = levels(rows[meter], found["runs"], start, end, settings["heat_pump"]["levels_kw"])
        return found

    def wood_lane(entity: str, above: float) -> dict[str, Any]:
        def hot(row: dict[str, Any]) -> bool:
            try:
                return float(row["state"]) > above
            except (KeyError, TypeError, ValueError):
                return False
        return {**lane("wood", entity), "runs": runs(entity, rows.get(entity, []), start, end, hot)}

    wood = settings["wood"]
    return {
        "from": round(start), "to": round(end), "rooms": rooms,
        "sources": ([pump_lane()] if pump else []) + [boiler_lane(e) for e in settings["boiler"]["switches"]]
                   + ([wood_lane(wood["temp"], wood["above"])] if wood["temp"] else []),
        "outages": dark,
    }


def view(item: dict[str, Any], rows: Rows, start: float, end: float) -> dict[str, Any]:
    """History of one entity on a display-only screen: when it was on, or its curve."""
    found = rows.get(item["entity"], [])
    states = {row.get("state") for row in found}
    if states & {"on", "off"} or item["entity"].startswith("climate."):
        return {"runs": runs(item["entity"], found, start, end)}
    return {"points": series(found, start, end, low=-1e9, high=1e9)}
