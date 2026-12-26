"""Learns how much power each device takes.

A device with its own meter is simply read. For the others the step of the measured house load is taken when
exactly one device is switched while the load is steady before and after. What ordinary switching does not
answer may be tested: one device on for a few minutes, only with the grid on and enough spare power.
"""

from __future__ import annotations

import logging
from datetime import datetime
from statistics import median
from typing import Any

from engine import FLOOR_LIKE, States, is_on, kilowatts, running

_LOGGER = logging.getLogger(__name__)

BEFORE, SKIP, AFTER = 3, 2, 3      # readings used, left out while meters catch up, and used after a switch
STEADY = 0.25                      # kW the load may wander within the readings used
SMALLEST, LARGEST = 0.05, 6.0      # kW of a believable step
KEEP, ENOUGH = 20, 3
GAP = 100                          # s between readings; a longer hole starts anew
METER_EVERY = 600
TEST_S = 7 * 60
TEST_PAUSE = 10 * 60               # the way back is measured too
TEST_KW = 3.0                      # spare power needed for an unknown device
TESTS_A_DAY = 4
TEST_HOURS = (9, 21)               # nobody is woken by a relay
PUMP_SETTLE, PUMP_KEEP, PUMP_ENOUGH = 10 * 60, 300, 60


def estimate(samples: list[float]) -> dict[str, Any]:
    if not samples:
        return {"kw": None, "count": 0, "sure": False}
    kw = median(samples)
    wander = median(abs(v - kw) for v in samples)
    return {"kw": round(kw, 2), "count": len(samples), "sure": len(samples) >= ENOUGH and wander <= 0.15 * kw + 0.03}


class Learner:
    def __init__(self, data: dict[str, Any] | None = None) -> None:
        self.data = {"samples": {}, "pump": {}, "tests": {}, "metered": {}, **(data or {})}
        self.rows: list[dict[str, Any]] = []
        self.test: dict[str, Any] | None = None
        self.test_end = 0.0
        self.pump_mode: tuple[str, float] = ("", 0.0)

    def observe(self, settings: dict[str, Any], states: States, ts: float, grid: str) -> bool:
        """Takes one reading. True if something was learned."""
        devices = [d for r in settings["rooms"] for d in r["devices"] if d["kind"] != "water_floor"]
        battery, hp = settings["battery"], settings["heat_pump"]
        learned = self._pump(settings, states, ts)
        metered = 0.0
        on: dict[str, bool | None] = {e: is_on(states, e) for e in
                                      (*settings["boiler"]["switches"], *settings["boiler"]["stage_switches"], settings["banya"]["pump"]) if e}
        for device in devices:
            entity = device["entity"]
            on[entity] = running(states, device)
            kw = kilowatts(states, device["power"]) if device["power"] else None
            if kw is None:
                continue
            metered += kw
            if on[entity] and kw >= SMALLEST and ts - self.data["metered"].get(entity, 0) >= METER_EVERY:
                self.data["metered"][entity] = ts
                learned = self._add(entity, kw) or learned
        load, total = kilowatts(states, battery["load"]), kilowatts(states, settings["grid"]["power"])
        flow = kilowatts(states, battery["power"])
        pump = kilowatts(states, hp["power"]) or 0.0
        if load is None:
            inside = None if total is None or battery["power"] else total - pump - metered
            outside = inside
        else:
            inside = load - pump - metered
            # What the grid feeds past the inverter: air conditioners, the boiler.
            outside = None if total is None or flow is None else total - load - flow
        if self.rows and not 0 < ts - self.rows[-1]["ts"] <= GAP or self.rows and self.rows[-1]["grid"] != grid:
            self.rows.clear()
        self.rows.append({"ts": ts, "grid": grid, "inside": inside, "outside": outside, "on": on})
        del self.rows[:-(BEFORE + SKIP + AFTER)]
        return self._step(devices) or learned

    def _step(self, devices: list[dict[str, Any]]) -> bool:
        rows = self.rows
        if len(rows) < BEFORE + SKIP + AFTER:
            return False
        first, last = rows[0]["on"], rows[-1]["on"]
        changed = [e for e in last if first.get(e) != last[e]]
        if len(changed) != 1:
            return False
        entity = changed[0]
        device = next((d for d in devices if d["entity"] == entity), None)
        if device is None or device["power"] or None in (first.get(entity), last[entity]):
            return False
        if any(r["on"] != first for r in rows[:BEFORE]) or any(r["on"] != last for r in rows[BEFORE:]):
            return False  # not at the expected moment, or something else was switched in between
        channel = "outside" if device["kind"] == "ac" else "inside"
        before, after = [r[channel] for r in rows[:BEFORE]], [r[channel] for r in rows[-AFTER:]]
        if None in before or None in after or max(before) - min(before) > STEADY or max(after) - min(after) > STEADY:
            return False
        step = (median(after) - median(before)) * (1 if last[entity] else -1)
        if not SMALLEST <= step <= LARGEST:
            return False
        self._add(entity, step)
        found = estimate(self.data["samples"][entity])
        _LOGGER.info("Measured %s: %.2f kW, readings %d, estimate %.2f kW%s", entity, step, found["count"], found["kw"], "" if found["sure"] else ", not sure yet")
        return True

    def _add(self, entity: str, kw: float) -> bool:
        samples = self.data["samples"].setdefault(entity, [])
        samples.append(round(kw, 3))
        del samples[:-KEEP]
        return True

    def _pump(self, settings: dict[str, Any], states: States, ts: float) -> bool:
        """The heat pump's usual power in economy and in normal work."""
        hp = settings["heat_pump"]
        mode = (states.get(hp["mode"]) or {}).get("state") if hp["mode"] else None
        kw = kilowatts(states, hp["power"])
        if mode in (None, "unknown", "unavailable"):
            return False
        if mode != self.pump_mode[0]:
            self.pump_mode = (mode, ts)
        if kw is None or kw < 0.5 or ts - self.pump_mode[1] < PUMP_SETTLE:
            return False
        samples = self.data["pump"].setdefault(mode, [])
        samples.append(round(kw, 2))
        del samples[:-PUMP_KEEP]
        return len(samples) % 10 == 0

    def pump(self, mode: str) -> dict[str, Any]:
        samples = self.data["pump"].get(mode, [])
        return {"kw": round(median(samples), 2) if samples else None, "count": len(samples), "sure": len(samples) >= PUMP_ENOUGH}

    def applied(self, settings: dict[str, Any]) -> dict[str, Any]:
        """The settings with reliable measurements in place of the typed power."""
        if not settings["learn"]["apply"]:
            return settings
        hp = dict(settings["heat_pump"])
        for key, option in (("run_kw", hp["run_option"]), ("eco_kw", hp["eco_option"])):
            found = self.pump(option)
            if found["sure"]:
                hp[key] = found["kw"]
        rooms = []
        for room in settings["rooms"]:
            devices = []
            for device in room["devices"]:
                found = estimate(self.data["samples"].get(device["entity"], []))
                devices.append({**device, "kw": found["kw"]} if device["learn"] and found["sure"] else device)
            rooms.append({**room, "devices": devices})
        return {**settings, "heat_pump": hp, "rooms": rooms}

    def report(self, settings: dict[str, Any]) -> list[dict[str, Any]]:
        out = []
        for room in settings["rooms"]:
            for d in room["devices"]:
                if d["kind"] != "water_floor":
                    found = estimate(self.data["samples"].get(d["entity"], []))
                    out.append({"room": room["name"], "kind": d["kind"], "entity": d["entity"], "typed": d["kw"], "meter": bool(d["power"]),
                                "used": found["kw"] if d["learn"] and found["sure"] and settings["learn"]["apply"] else d["kw"],
                                "testing": bool(self.test and self.test["entity"] == d["entity"]), **found})
        hp = settings["heat_pump"]
        for key, option in (("run_kw", hp["run_option"]), ("eco_kw", hp["eco_option"])):
            found = self.pump(option)
            if hp["mode"] and option:
                out.append({"room": "Тепловой насос", "kind": option, "entity": hp["mode"], "typed": hp[key], "meter": True, "testing": False,
                            "used": found["kw"] if found["sure"] and settings["learn"]["apply"] else hp[key], **found})
        return out

    def next_test(self, settings: dict[str, Any], plan: dict[str, Any], states: States, now: datetime, manual: dict[str, float]) -> dict[str, Any] | None:
        """The device to hold on for a measurement, if any. Called every minute; a running test ends itself."""
        ts = now.timestamp()
        safe = self._safe(settings, plan, states, now)
        if self.test:
            if safe and ts < self.test["until"] and manual.get(self.test["entity"], 0) <= ts:
                return self.test
            self.test, self.test_end = None, ts
            return None
        if not safe or ts - self.test_end < TEST_PAUSE or len(self.rows) < BEFORE + SKIP + AFTER:
            return None
        recent = self.rows[-(BEFORE + 1):]
        loads = [r["inside"] for r in recent]
        if None in loads or max(loads) - min(loads) > STEADY or any(r["on"] != recent[0]["on"] for r in recent):
            return None  # the house is not quiet enough to see one device
        day = now.date().isoformat()
        for room in plan["rooms"]:
            if room["temperature"] is None or room["temperature"] > room["goal"] + 3:
                continue
            for d in room["devices"]:
                entity = d["entity"]
                if (d["kind"] not in ("floor", "heater") or d["power"] or not d["control"] or not d["learn"] or d["want"] or d["running"] is not False
                        or manual.get(entity, 0) > ts or estimate(self.data["samples"].get(entity, []))["sure"]):
                    continue
                if d["kind"] in FLOOR_LIKE and entity.startswith("climate."):
                    item = states.get(entity) or {}
                    here = (item.get("attributes") or {}).get("current_temperature")
                    if item.get("state") != "heat" or not isinstance(here, (int, float)) or here > 28:
                        continue
                    level = here + 3
                else:
                    level = None
                if self.data["tests"].get(entity, ["", 0])[0] != day:
                    self.data["tests"][entity] = [day, 0]
                if self.data["tests"][entity][1] >= TESTS_A_DAY:
                    continue
                self.data["tests"][entity][1] += 1
                self.test = {"entity": entity, "room": room["name"], "kind": d["kind"], "level": level, "until": ts + TEST_S}
                return self.test
        return None

    @staticmethod
    def _safe(settings: dict[str, Any], plan: dict[str, Any], states: States, now: datetime) -> bool:
        grid = settings["grid"]
        total, following = kilowatts(states, grid["power"]), plan["power"]["next"]
        return (settings["learn"]["tests"] and TEST_HOURS[0] <= now.hour < TEST_HOURS[1] and settings["control"]["enabled"] and plan["grid"] == "on"
                and not plan["power"]["emergency"] and total is not None and grid["limit_kw"] is not None
                and total + TEST_KW <= grid["limit_kw"] - grid["margin_kw"]
                and (not following or (datetime.fromisoformat(following) - now).total_seconds() > 3600))
