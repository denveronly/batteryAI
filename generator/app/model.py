"""All the arithmetic: no I/O here, so every number can be tested."""

from __future__ import annotations

from datetime import datetime, tzinfo
from typing import Any

STEP = 6       # %; the tank sender moves in steps of 8-10 %, less than this is slosh
MIN_AMPS = 5   # mean current below which whole amps make the imbalance meaningless
RUN_RPM = 300
DROP_S = 120   # the load came back within this: a load drop, not the end of the run
IDLE_STATES = {"Ready", "Not Ready", "Stop", "Init"}
NO_DATA = {"unavailable", "unknown", "none", ""}


def number(value: Any) -> float | None:
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return out if out == out and abs(out) < 1e9 else None


def sheet_line(points: list[list[float]]) -> tuple[float, float]:
    """Data sheet points -> (l/h with no load, l per kWh)."""
    n = len(points)
    mx, my = sum(p[0] for p in points) / n, sum(p[1] for p in points) / n
    slope = sum((x - mx) * (y - my) for x, y in points) / sum((x - mx) ** 2 for x, _ in points)
    return my - slope * mx, slope


def hourly(stats: dict[str, dict[float, dict[str, Any]]], rated_rpm: float = 1515) -> list[dict[str, Any]]:
    """Statistics rows by name and hour -> hours with what was run and made in each.

    A counter that goes back (the controller forgot) is replaced by the mean speed / power of that hour."""
    out, last_h, last_e = [], None, None
    for ts in sorted(set(stats.get("hours", {})) | set(stats.get("fuel", {}))):
        def of(name: str, field: str) -> float | None:
            return number((stats.get(name, {}).get(ts) or {}).get(field))
        h, e = of("hours", "state"), of("energy", "state")
        run = 0.0 if h is None or last_h is None else h - last_h
        kwh = 0.0 if e is None or last_e is None else e - last_e
        if run < 0:
            run = min(1.0, (of("rpm", "mean") or 0) / rated_rpm)
        if kwh < 0:
            kwh = max(0.0, of("p", "mean") or 0)
        last_h, last_e = h if h is not None else last_h, e if e is not None else last_e
        out.append({"ts": ts, "run": round(run, 3), "kwh": round(kwh, 3), "fuel": [of("fuel", f) for f in ("min", "mean", "max")],
                    "a": [of(f"a{i}", "max") for i in (1, 2, 3)], "p": of("p", "max")})
    return out


def with_live(stats: dict[str, dict[float, dict[str, Any]]], live: dict[str, float | None], now: float) -> dict[str, dict[float, dict[str, Any]]]:
    """The hour that is still running, from the live counters: statistics know an hour only after it has ended."""
    hour, hours = now // 3600 * 3600, stats.get("hours")
    if not hours or hour in hours or live.get("hours") is None:
        return stats
    row = {n: {"state": v} if n in ("hours", "energy") else {"min": v, "mean": v, "max": v} for n, v in live.items() if v is not None}
    return {name: {**stats.get(name, {}), **({hour: row[name]} if name in row else {})} for name in {*stats, *row}}


def fuel_edges(hours: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Steps of the tank gauge with the engine hours and energy counted up to that moment."""
    level, cum_h, cum_e, out = None, 0.0, 0.0, []
    for row in hours:
        low, mean, high = row["fuel"]
        if None not in (low, mean, high):
            kind = None
            if level is None:
                level = mean
            elif high >= level + STEP:
                kind, new, share = "refuel", high, (high - mean) / (high - low) if high > low else 0.0
            elif low <= level - STEP:
                kind, new, share = "drop", low, (mean - low) / (high - low) if high > low else 0.0
            if kind:
                edge = {"ts": round(row["ts"] + share * 3600), "kind": kind, "from": round(level), "to": round(new),
                        "h": cum_h + share * row["run"], "kwh": cum_e + share * row["kwh"]}
                if kind == "refuel" and out and out[-1]["kind"] == "refuel" and row["ts"] - out[-1]["ts"] < 3 * 3600:
                    out[-1].update(to=edge["to"], h=edge["h"], kwh=edge["kwh"])
                else:
                    out.append(edge)
                level = new
            elif abs(mean - level) < STEP:
                level = mean
        cum_h, cum_e = cum_h + row["run"], cum_e + row["kwh"]
    return out


def calibrate(edges: list[dict[str, Any]], tank: float, line: tuple[float, float]) -> dict[str, Any]:
    """Consumption between the first and last drop of every stretch without a refuel."""
    stretches, chain = [], []
    for edge in [*edges, {"kind": "refuel"}]:
        if edge["kind"] == "drop":
            chain.append(edge)
            continue
        if len(chain) > 1:
            a, b = chain[0], chain[-1]
            h, kwh, litres = b["h"] - a["h"], b["kwh"] - a["kwh"], (a["to"] - b["to"]) * tank / 100
            sheet = line[0] * h + line[1] * kwh
            if h > 0.5 and sheet > 0:
                stretches.append({"from": a["ts"], "to": b["ts"], "percent": a["to"] - b["to"], "litres": round(litres, 1), "h": round(h, 1),
                                  "kwh": round(kwh), "sheet_litres": round(sheet, 1), "l_h": round(litres / h, 2), "ratio": litres / sheet})
        chain = []
    total = sum(s["litres"] for s in stretches)
    ratio = total / sum(s["sheet_litres"] for s in stretches) if stretches else None
    return {"stretches": stretches, "ratio": ratio, "percent": sum(s["percent"] for s in stretches),
            "spread": [min(s["ratio"] for s in stretches), max(s["ratio"] for s in stretches)] if stretches else None}


def full_to_full(edges: list[dict[str, Any]], poured: dict[int, float], line: tuple[float, float]) -> dict[str, Any] | None:
    """From one full tank to the next everything poured in was burnt: the sender's steps do not matter. Every refuel needs its litres."""
    refuels = [e for e in edges if e["kind"] == "refuel"]
    full = [i for i, e in enumerate(refuels) if e["to"] >= 98]
    total = sheet = hours = 0.0
    for a, b in zip(full, full[1:]):
        between = refuels[a + 1:b + 1]
        if all(e["ts"] in poured for e in between):
            h, kwh = refuels[b]["h"] - refuels[a]["h"], refuels[b]["kwh"] - refuels[a]["kwh"]
            total, sheet, hours = total + sum(poured[e["ts"]] for e in between), sheet + line[0] * h + line[1] * kwh, hours + h
    return {"litres": round(total, 1), "sheet_litres": round(sheet, 1), "h": round(hours, 1), "ratio": total / sheet} if sheet > 5 else None


def tank_range(edge: dict[str, Any], poured: float) -> list[int] | None:
    """The gauge stays on a step until the next one, so before the refuel the level was up to one step lower than shown."""
    percent = edge["to"] - edge["from"]
    return [round(poured / (percent + 9) * 100), round(poured / percent * 100)] if percent >= 30 else None


def litres(h: float, kwh: float, line: tuple[float, float], ratio: float = 1.0) -> float:
    return ratio * (line[0] * h + line[1] * kwh)


def fuel_now(gauge: float | None, edges: list[dict[str, Any]], hours: list[dict[str, Any]], tank: float,
             line: tuple[float, float], ratio: float) -> dict[str, float] | None:
    """The gauge stands still between steps, so what was burnt since the last one is taken off it."""
    if gauge is None:
        return None
    base, used = gauge, 0.0
    if edges and abs(edges[-1]["to"] - gauge) < STEP:
        base = edges[-1]["to"]
        used = litres(sum(r["run"] for r in hours) - edges[-1]["h"], sum(r["kwh"] for r in hours) - edges[-1]["kwh"], line, ratio)
    percent = max(base - used / tank * 100, base - 10, 0)
    return {"percent": round(percent, 1), "litres": round(percent * tank / 100, 1), "gauge": gauge}


def imbalance(amps: list[float | None]) -> dict[str, Any] | None:
    if any(a is None for a in amps):
        return None
    mean = sum(amps) / 3
    if mean < MIN_AMPS:
        return None
    off = [a - mean for a in amps]
    worst = max(range(3), key=lambda i: abs(off[i]))
    return {"percent": round(abs(off[worst]) / mean * 100, 1), "phase": worst + 1, "higher": off[worst] > 0}


def runs(rows: list[tuple[float, str]], now: float) -> list[dict[str, Any]]:
    """Runs of the engine with load drops and gaps, from the controller's state."""
    out: list[dict[str, Any]] = []
    run, lost, cooling = None, None, None
    for ts, state in rows:
        if state.lower() in NO_DATA:
            lost = lost or ts
            continue
        if run and lost and ts - lost >= 60:
            run["events"].append({"ts": round(lost), "kind": "no_data", "seconds": round(ts - lost)})
        lost = None
        if state in IDLE_STATES:
            if run:
                run["end"], run["ended"] = round(cooling or ts), round(ts)
                out.append(run)
            run = cooling = None
            continue
        if not run:
            run = {"start": round(ts), "end": None, "events": [], "loaded": False}
        if state == "Loaded":
            if cooling and ts - cooling <= DROP_S:
                run["events"].append({"ts": round(cooling), "kind": "load_drop", "seconds": round(ts - cooling)})
            run["loaded"], cooling = True, None
        elif state == "Cooling":
            cooling = cooling or ts
        else:
            cooling = None
    if run:
        run["now"] = round(now)
        out.append(run)
    return out


def resample(history: dict[str, list[tuple[float, str]]], names: dict[str, str], start: float, end: float, step: int = 60) -> list[dict[str, Any]]:
    """One row per minute while the engine turns. A state holds until the next one; no data leaves a gap."""
    points = {name: [(t, number(s)) for t, s in history.get(entity, [])] for name, entity in names.items() if entity}
    index, out = dict.fromkeys(points, -1), []
    ts = int(start // step + 1) * step
    while ts <= end:
        row: dict[str, Any] = {"ts": ts}
        for name, rows in points.items():
            i = index[name]
            while i + 1 < len(rows) and rows[i + 1][0] <= ts:
                i += 1
            index[name] = i
            row[name] = rows[i][1] if i >= 0 else None
        if (row.get("rpm") or 0) > RUN_RPM:
            out.append(row)
        ts += step
    return out


def by_day(hours: list[dict[str, Any]], zone: tzinfo, line: tuple[float, float], ratio: float, price_on) -> list[dict[str, Any]]:
    days: dict[str, dict[str, Any]] = {}
    for row in hours:
        if row["run"] <= 0 and row["kwh"] <= 0:
            continue
        name = datetime.fromtimestamp(row["ts"], zone).strftime("%Y-%m-%d")
        day = days.setdefault(name, {"day": name, "run": 0.0, "kwh": 0.0, "a": [0.0] * 3, "p": 0.0})
        day["run"] += row["run"]
        day["kwh"] += row["kwh"]
        day["a"] = [max(x, y or 0) for x, y in zip(day["a"], row["a"])]
        day["p"] = max(day["p"], row["p"] or 0)
    for name, day in days.items():
        burnt, price = litres(day["run"], day["kwh"], line, ratio), price_on(name)
        day.update(run=round(day["run"], 1), kwh=round(day["kwh"], 1), litres=round(burnt, 1), price=price,
                   cost=round(burnt * price) if price else None)
    return [days[name] for name in sorted(days, reverse=True)]


def hour_cost(l_h: float, kw: float, price: float | None, settings: dict[str, Any]) -> dict[str, Any]:
    fuel = l_h * price if price else None
    service = settings["service_cost"] / settings["service_every_h"] if settings["service_cost"] else None
    wear = settings["purchase_cost"] / settings["resource_h"] if settings["purchase_cost"] else None
    total = sum(x for x in (fuel, service, wear) if x)
    return {"fuel": fuel, "service": service, "wear": wear, "total": total or None, "l_h": round(l_h, 2), "kw": round(kw, 1),
            "per_kwh": total / kw if kw and total else None}


def service_due(engine_hours: float | None, settings: dict[str, Any], profile: dict[str, Any]) -> dict[str, Any] | None:
    if engine_hours is None:
        return None
    last = settings["last_service_h"]
    at = profile["first_service_h"] if last is None else last + settings["service_every_h"]
    return {"at": at, "left": round(at - engine_hours, 1), "first": last is None}
