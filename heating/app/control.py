"""Turns the plan into Home Assistant service calls. Pure: states and a plan in, commands out.

Principles:
- a command is sent only when the device is not already as wanted, and is checked a minute later;
- a change made by anyone else (a person, another automation, overheat protection) wins for a while;
- what is off on purpose stays alone: a thermostat in "off", an air conditioner used for cooling.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from engine import States, small

ROOM_MAX = 27.0    # no thermostat is ever set higher, whatever the settings say
FLOOR_MAX = 35.0
FLOOR_OFF = 15.0
TRIES = 3
RETRY_AFTER = 15 * 60
SETTLE = 90        # s a device may take to report the new state
RELEASED = 5 * 60  # after a stop: how long our own switching off may still be reported
RESTART = 10 * 60  # a stop no longer than this is an update: the pump mode ordered before it still counts
OVER_S = 50  # s above the limit before a boiler switched on by hand goes: electric heaters go first
FOREVER = 10 * 365 * 86400  # s until a person switches it off
BOILER_REST = 30 * 60  # and so long it is not started again
PUMP_PAUSE = 5 * 60  # the compressor is not switched on or off more often


@dataclass
class Target:
    """What one entity should be like."""
    name: str
    entity: str
    wish: str                    # shown to the person and compared between plans
    done: bool | None            # already so; None when the entity cannot be reached
    calls: list[tuple[str, str, dict[str, Any]]]
    reason: str


def _switch(name: str, entity: str, on: bool, states: States, reason: str) -> Target:
    state = (states.get(entity) or {}).get("state")
    done = None if state not in ("on", "off") else state == ("on" if on else "off")
    service = "turn_on" if on else "turn_off"
    return Target(name, entity, "включить" if on else "выключить", done,
                  [("switch", service, {"entity_id": entity})], reason)


def _temperature(name: str, entity: str, value: float, top: float, states: States, reason: str) -> Target | None:
    item = states.get(entity) or {}
    attributes = item.get("attributes") or {}
    if item.get("state") == "off" or attributes.get("preset_mode") in ("eco", "away"):
        return None  # switched off by a person: not ours to change
    value = min(value, top, float(attributes.get("max_temp") or top))
    value = max(value, float(attributes.get("min_temp") or 5))
    step = float(attributes.get("target_temp_step") or 0.5)
    value = round(round(value / step) * step, 1)
    now = attributes.get("temperature")
    done = None if item.get("state") in (None, "unknown", "unavailable") or now is None else abs(float(now) - value) < 0.3
    return Target(name, entity, f"{value:g}°", done, [("climate", "set_temperature", {"entity_id": entity, "temperature": value})], reason)


def targets(settings: dict[str, Any], plan: dict[str, Any], states: States, kept: dict[str, Any]) -> list[Target]:
    """`kept` survives restarts: the heat pump's own mode, and what this add-on has started."""
    rules, out = settings["control"], []

    pump, hp = plan["heat_pump"], settings["heat_pump"]
    if rules["heat_pump"] and pump:
        running = (states.get(hp["switch"]) or {}).get("state")
        mode = (states.get(hp["mode"]) or {}).get("state") if hp["mode"] else None
        # Ours to start again: stopped here and not seen running since, or lost its supply while running.
        if running == "on" and pump["want"] != "off":
            kept["pump_off"] = False
        if running not in ("on", "off"):
            kept["pump_gone"] = True
        else:
            if running == "off" and kept.get("pump_gone") and kept.get("pump_ran"):
                kept["pump_off"] = True
            kept.update(pump_gone=False, pump_ran=running == "on")
        # Switched off by a person to save the battery: theirs until the grid is back, then ours to start.
        if running in ("on", "off"):
            if plan["grid"] == "off":
                kept["pump_was"] = running == "on" or kept.get("pump_was", True)
                kept["pump_back"] = running == "off" and not kept.get("pump_off") and kept["pump_was"]
            elif plan["grid"] == "on":
                if kept.pop("pump_back", False) and running == "off":
                    kept["pump_off"] = True
                kept["pump_was"] = running == "on"
        if pump["want"] == "off":
            if running == "on" or kept.get("pump_off"):
                out.append(_switch("Тепловой насос", hp["switch"], False, states, pump["reason"]))
        elif running == "off":
            pump["left_off"] = not kept.get("pump_off")  # by a person: shown, not switched on
            if kept.get("pump_off"):
                out.append(_switch("Тепловой насос", hp["switch"], True, states, pump["reason"]))
        elif mode not in (None, "unknown", "unavailable"):
            wanted = hp["eco_option"] if pump["want"] == "eco" else (kept.get("pump_mode") or hp["run_option"])
            if wanted:
                out.append(Target("Режим насоса", hp["mode"], wanted, mode == wanted,
                                  [("select", "select_option", {"entity_id": hp["mode"], "option": wanted})], pump["reason"]))

    boiler, wish = settings["boiler"], plan["boiler"]
    # Without the grid it is dead anyway and takes nothing from the battery: its relay stays as it is.
    if rules["boiler"] and wish and plan["grid"] == "on":
        running = any((states.get(e) or {}).get("state") == "on" for e in boiler["switches"])
        choosing = bool(wish["kw"]) and (not running or kept.get("boiler_stages") != wish["stages"])
        ready = True
        # Stages are chosen first and the relay follows. While it heats, the boiler may click its
        # stages itself, so they are left alone until the plan asks for another set.
        for number, entity in enumerate(boiler["stage_switches"], 1):
            if choosing:
                out.append(_switch(f"Котёл, ступень {number}", entity, number in wish["stages"], states, wish["reason"]))
                ready = ready and bool(out[-1].done)
        if choosing and ready:
            kept["boiler_stages"] = wish["stages"]
        ready = ready or running
        for entity in boiler["switches"]:
            if ready:
                out.append(_switch("Котёл", entity, bool(wish["kw"]), states, wish["reason"]))

    seen: set[str] = set()
    for room in plan["rooms"]:
        thermostat = room["thermostat"]
        if rules["thermostats"] and thermostat and thermostat["want"] is not None and thermostat["entity"] not in seen:
            seen.add(thermostat["entity"])
            names = ", ".join([room["name"], *thermostat["shared"]])
            target = _temperature(f"Термостат: {names}", thermostat["entity"], thermostat["want"], ROOM_MAX, states, thermostat["reason"])
            if target:
                out.append(target)
        for device in room["devices"]:
            # Without a temperature only what was started here is switched, that is, off.
            if not device["control"] or room["temperature"] is None and device["entity"] not in kept.get("started", []):
                continue
            entity, title = device["entity"], f"{room['name']}, {TITLES[device['kind']]}"
            if device["kind"] == "floor" and entity.startswith("climate."):
                level = FLOOR_OFF if device["stop"] or device["setpoint"] is None and not device["want"] else device["setpoint"]
                target = None if level is None else _temperature(title, entity, level, FLOOR_MAX, states, device["reason"])
                if target:
                    out.append(target)
            elif entity.startswith("climate."):
                item = states.get(entity) or {}
                if device["want"]:
                    # Cooling or drying was somebody's choice.
                    if item.get("state") in ("off", "heat", "unavailable", None):
                        data = {"entity_id": entity, "hvac_mode": "heat"}
                        if device["setpoint"] is not None:
                            data["temperature"] = min(device["setpoint"], ROOM_MAX)
                        out.append(Target(title, entity, "обогрев", None if item.get("state") in ("unavailable", None) else item["state"] == "heat",
                                          [("climate", "set_temperature", data)] if "temperature" in data else [("climate", "set_hvac_mode", data)], device["reason"]))
                    # Its own target, so that a speed chosen by a person holds like any other choice.
                    attributes = item.get("attributes") or {}
                    quiet = next((m for m in attributes.get("fan_modes") or [] if str(m).lower() == device["fan"].lower()), None)
                    if item.get("state") == "heat" and quiet is not None:
                        out.append(Target(f"{title}, вентилятор", entity + "#fan", str(quiet), attributes.get("fan_mode") == quiet,
                                          [("climate", "set_fan_mode", {"entity_id": entity, "fan_mode": quiet})], "чтобы не шумел"))
                elif entity in kept.get("started", []) and item.get("state") in ("heat", "off"):
                    out.append(Target(title, entity, "выключить", item["state"] == "off",
                                      [("climate", "turn_off", {"entity_id": entity})], device["reason"]))
            else:
                out.append(_switch(title, entity, device["want"], states, device["reason"]))

    if rules["banya"] and plan["banya"]:
        bath = plan["banya"]
        if bath["active"] or "banya" in kept.get("started", []):
            out.append(_switch("Насос бани", settings["banya"]["pump"], bath["want"], states, bath["reason"]))
    if rules["water"] and plan["water"]:
        out.append(_switch("Горячая вода, ТЭН", settings["water"]["ten"], plan["water"]["want"], states, plan["water"]["reason"]))
    return out


TITLES = {"water_floor": "водяной пол", "ac": "кондиционер", "floor": "электрический пол", "heater": "обогреватель"}


def _changed_after(states: States, entity: str, ts: float) -> bool:
    """The device took our order and somebody turned it back before we looked: its state is younger than the order.
    Only for what shows its wish as the state; a thermostat's setpoint is an attribute."""
    try:
        changed = datetime.fromisoformat(str((states.get(entity) or {}).get("last_changed")).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return False
    return not entity.startswith("climate.") and changed > ts + 1


class Controller:
    """Remembers what was ordered. `data` is stored between restarts."""

    def __init__(self, data: dict[str, Any] | None = None) -> None:
        # Orders do not survive a restart: what happened to the devices meanwhile is nobody's choice.
        self.data = {"kept": {}, "manual": {}, "outage": False, "on": False, **(data or {}), "orders": {}, "seen": {}}

    def pause(self) -> bool:
        """Control is off. The next step() starts anew. True if it was on until now."""
        was, self.data["on"] = self.data["on"], False
        return was

    def _adopt(self, settings: dict[str, Any], states: States) -> None:
        """Control has just been switched on: heat left on by whatever ruled before is ours to switch off."""
        started = self.data["kept"].setdefault("started", [])
        rules = settings["control"]
        heat = {*(d["entity"] for r in settings["rooms"] for d in r["devices"] if d["control"] and d["kind"] in ("ac", "heater"))}
        if rules["water"]:
            heat.add(settings["water"]["ten"])
        for entity in sorted(heat):
            if (states.get(entity) or {}).get("state") in ("on", "heat") and entity not in started:
                started.append(entity)
        if rules["banya"] and (states.get(settings["banya"]["pump"]) or {}).get("state") == "on" and "banya" not in started:
            started.append("banya")

    def _by_hand(self, settings: dict[str, Any], states: States, ts: float) -> list[dict[str, str]]:
        """Finds switches of the rooms that somebody else has just turned, also when the plan happens to agree:
        otherwise the plan would undo it as soon as it changes its mind."""
        orders, manual, seen = self.data["orders"], self.data["manual"], self.data["seen"]
        hours, events = settings["control"]["manual_hours"], []
        for room in settings["rooms"]:
            for device in room["devices"]:
                entity = device["entity"]
                if not device["control"] or not entity.startswith("switch."):
                    continue
                state, before = (states.get(entity) or {}).get("state"), seen.pop(entity, None)
                if state not in ("on", "off"):
                    continue
                seen[entity] = state
                order = orders.get(entity)
                if before in (None, state) or order and order["wish"] == ("включить" if state == "on" else "выключить") \
                        or ts - self.data["kept"].get("released", {}).get(entity, 0) < RELEASED:
                    continue
                stays = state == "on" and small(device)
                if stays or manual.get(entity, 0) <= ts:
                    events.append({"what": f"{room['name']}, {TITLES[device['kind']]}", "action": "не трогаем", "result": "изменено не HeatAI",
                                   "reason": "включён вручную, выключать не будем" if stays else f"кто-то изменил сам, уступаем на {hours:g} ч"})
                orders.pop(entity, None)
                manual[entity] = ts + (FOREVER if stays else hours * 3600)
        return events

    def _boiler_by_hand(self, settings: dict[str, Any], plan: dict[str, Any], states: States, ts: float,
                        wanted: list[Target]) -> tuple[list[Target], list[dict[str, str]]]:
        """An electric boiler that a person has switched on runs until they switch it off or the limit is passed."""
        rules, orders, manual, kept = settings["boiler"], self.data["orders"], self.data["manual"], self.data["kept"]
        if not settings["control"]["boiler"]:
            return wanted, []
        known, events = kept.setdefault("boiler", {}), []
        for entity in rules["switches"]:
            state, past = (states.get(entity) or {}).get("state"), known.get(entity)
            if state not in ("on", "off"):
                if past:
                    past["gone"] = True  # back on after an absence is nobody's choice
                continue
            if past is None:
                past = known[entity] = {"state": state, "hand": state == "on" and entity not in kept.get("started", [])}
            elif state == "on" and past["state"] == "off":
                past["hand"] = not past.get("gone") and (orders.get(entity) or {}).get("wish") != "включить"
            elif state == "on" and not past["hand"] and (sent := orders.get(entity) or {}).get("wish") == "выключить" \
                    and _changed_after(states, entity, sent["ts"] + 3):
                past["hand"] = True  # off by our order and on again before the next look: only a person does that
            elif state == "off" and past["hand"]:
                past["hand"] = False
                if (orders.get(entity) or {}).get("wish") != "выключить":
                    manual[entity] = ts + settings["control"]["manual_hours"] * 3600
            past.update(state=state, gone=False)
            if past["hand"]:
                if not past.get("told"):
                    events.append({"what": "Котёл", "action": "не трогаем", "result": "изменено не HeatAI",
                                   "reason": "включён вручную, выключим только при превышении лимита сети"})
                past["told"] = True
                manual.pop(entity, None)
                wanted = [t for t in wanted if t.entity != entity and t.entity not in rules["stage_switches"]]
                orders.pop(entity, None)
                total, limit = plan["grid_kw"], plan["limit_kw"]
                if total is None or limit is None or total <= limit:
                    past["over"] = None
                    continue
                past["over"] = past.get("over") or ts
                if ts - past["over"] >= OVER_S:
                    past.update(over=None, hand=False, rest=ts + BOILER_REST)
                    wanted.append(_switch("Котёл", entity, False, states, f"превышен лимит сети: {total:.1f} из {limit:g} кВт"))
            else:
                past.update(told=False, over=None)
                if ts < past.get("rest", 0):
                    wanted = [t for t in wanted if not (t.entity == entity and t.wish == "включить")]
        return wanted, events

    def _with_test(self, wanted: list[Target], test: dict[str, Any], states: States) -> list[Target]:
        """The tested device is held on; everything else follows the plan."""
        entity, why = test["entity"], "проверка: измеряем мощность"
        title = f"{test['room']}, {TITLES[test['kind']]}"
        target = _switch(title, entity, True, states, why) if test["level"] is None else \
            _temperature(title, entity, test["level"], FLOOR_MAX, states, why)
        started = self.data["kept"].setdefault("started", [])
        if entity not in started:
            started.append(entity)  # so it is brought back even if the room's sensor is lost meanwhile
        return [t for t in wanted if t.entity != entity] + ([target] if target else [])

    def step(self, settings: dict[str, Any], plan: dict[str, Any], states: States, ts: float,
             test: dict[str, Any] | None = None) -> tuple[list[Target], list[dict[str, str]]]:
        """Returns what to send now and events for the log."""
        if plan.get("blink"):
            return [], []  # nothing is switched, and what a person has chosen is not forgotten
        if not self.data["on"]:
            self.data.update(orders={}, manual={}, on=True)
            self._adopt(settings, states)
        kept, orders, manual = self.data["kept"], self.data["orders"], self.data["manual"]
        events: list[dict[str, str]] = []
        send: list[Target] = []
        outage = plan["grid"] == "off"
        if outage and not self.data["outage"]:
            # Saving the battery comes first, but not before a person's word on what runs to the last anyway.
            last = {d["entity"] for r in settings["rooms"] for d in r["devices"] if d["keep"] or small(d)}
            last.update(settings["boiler"]["switches"])  # it takes nothing from the battery
            for entity in [e for e in manual if e not in last]:
                del manual[entity]
        if outage and plan["power"]["out"]:
            for entity in [e for e in manual if e not in settings["boiler"]["switches"]]:
                del manual[entity]
        self.data["outage"] = outage
        events += self._by_hand(settings, states, ts)
        hp = settings["heat_pump"]
        mode = (states.get(hp["mode"]) or {}).get("state") if hp["mode"] else None
        if mode not in (None, "unknown", "unavailable", hp["eco_option"]) and hp["mode"] not in manual:
            kept["pump_mode"] = mode  # the person's own mode, to return to after economy

        # Nothing here changes the pump's mode on a stop, so another mode after a short one is a person's.
        ours = kept.pop("mode_ours", None)
        if ours and hp["mode"] not in orders and ts - ours["ts"] < RESTART and mode not in (None, "unknown", "unavailable", ours["wish"]):
            orders[hp["mode"]] = {"wish": ours["wish"], "ts": ours["ts"], "tries": 1, "ok": True}

        wanted, told = self._boiler_by_hand(settings, plan, states, ts, targets(settings, plan, states, kept))
        events += told
        if test:
            wanted = self._with_test(wanted, test, states)
        kept["testing"] = test["entity"] if test and test["level"] is not None else None
        left_off = bool((plan["heat_pump"] or {}).get("left_off"))
        back = bool(kept.get("pump_back"))
        if left_off and back:
            plan["warnings"].append("Тепловой насос выключен вручную. HeatAI включит его, когда вернётся сеть")
        elif left_off:
            plan["warnings"].append("Тепловой насос выключен не HeatAI. Дом греть нечем: включите насос, если это не специально")
        if left_off and not kept.get("told_off"):
            events.append({"what": "Тепловой насос", "action": "не трогаем", "reason": "его выключили без света, включим, когда вернётся сеть" if back
                           else "его выключил не HeatAI, хотя сейчас он нужен", "result": "выключен вручную"})
        kept["told_off"] = left_off
        started = kept.setdefault("started", [])
        pulses = settings["banya"]["pump"]
        if settings["control"]["water"] and plan["water"] and plan["water"]["hard"]:
            manual.pop(settings["water"]["ten"], None)  # the tank is never overheated, not by hand either
        for target in wanted:
            entity, order = target.entity, orders.get(target.entity)
            if manual.get(entity, 0) > ts:
                continue
            manual.pop(entity, None)
            if target.done is None:
                orders.pop(entity, None)  # after an absence the state is nobody's choice
                continue
            key, turns_on = "banya" if entity == pulses else entity, target.wish in ("включить", "обогрев")
            if turns_on and key not in started:
                started.append(key)
            if target.done and target.wish == "выключить" and key in started and key != "banya":
                started.remove(key)
            if entity in settings["boiler"]["stage_switches"] and order and order["ok"] and not target.done:
                order = orders.pop(entity, None) and None  # the boiler's own click, not a person
            if order and order["wish"] == target.wish:
                if target.done:
                    if not order["ok"]:
                        order["ok"] = True
                        events.append({"what": target.name, "action": target.wish, "reason": target.reason, "result": "выполнено"})
                    continue
                changed = order["ok"] or _changed_after(states, entity, order["ts"])
                if changed and turns_on and ts - kept.get("released", {}).pop(entity, 0) < RELEASED:
                    # Not a person: our own switching off before the restart has only now come through.
                    orders[entity] = {"wish": target.wish, "ts": ts, "tries": 1, "ok": False}
                    send.append(target)
                    continue
                if changed:
                    hours = settings["control"]["manual_hours"]
                    manual[entity] = ts + hours * 3600
                    orders.pop(entity)
                    events.append({"what": target.name, "action": "не трогаем", "result": "изменено не HeatAI",
                                   "reason": f"кто-то изменил сам, уступаем на {hours:g} ч"})
                    continue
                if ts - order["ts"] < SETTLE:
                    continue
                if order["tries"] >= TRIES:
                    if not order.get("failed"):
                        order["failed"] = True
                        events.append({"what": target.name, "action": target.wish, "reason": target.reason, "result": "не отвечает"})
                    if ts - order["ts"] < RETRY_AFTER:
                        continue
                    order["tries"] = 0
                order["tries"] += 1
                order["ts"] = ts
                send.append(target)
                continue
            if target.done:
                orders[entity] = {"wish": target.wish, "ts": ts, "tries": 0, "ok": True}
                continue
            if entity == hp["switch"]:
                # The battery is nearly empty or not: a stop may always go through, a start waits.
                if target.wish == "включить" and ts - kept.get("pump_ts", 0) < PUMP_PAUSE:
                    continue
                if target.wish == "выключить":
                    kept.update(pump_ts=ts, pump_off=True)
            orders[entity] = {"wish": target.wish, "ts": ts, "tries": 1, "ok": False}
            send.append(target)
        order = orders.get(hp["mode"])
        if order and order["ok"]:
            kept["mode_ours"] = {"wish": order["wish"], "ts": ts}
        return send, events

    def release(self, settings: dict[str, Any], states: States, ts: float, stopping: bool = False) -> list[Target]:
        """Control ends: electric heat started here must not stay on without supervision. `stopping`: the add-on itself
        stops, nearly always for an update of a minute. The rooms' heaters then stay on and are taken over afterwards.
        What is switched off here is remembered, so that a late report of it is not taken for a person."""
        out = []
        electric = {*settings["boiler"]["switches"], *([settings["water"]["ten"]] if settings["water"]["ten"] else []),
                    *(d["entity"] for r in settings["rooms"] for d in r["devices"] if d["control"] and d["kind"] in ("ac", "heater"))}
        devices = [d for r in settings["rooms"] for d in r["devices"]]
        rooms, ceramic, left = {d["entity"] for d in devices}, {d["entity"] for d in devices if small(d)}, {}
        names = {e: "Котёл" for e in settings["boiler"]["switches"]}
        names[settings["water"]["ten"]] = "Горячая вода, ТЭН"
        names.update({d["entity"]: f"{r['name']}, {TITLES[d['kind']]}" for r in settings["rooms"] for d in r["devices"]})
        for entity in electric.intersection(self.data["kept"].get("started", [])) - set(self.data["manual"]) \
                - {e for e, past in self.data["kept"].get("boiler", {}).items() if past["hand"]}:
            state = (states.get(entity) or {}).get("state")
            if (entity in ceramic or stopping and entity in rooms) and entity != self.data["kept"].get("testing"):
                if state in ("on", "heat"):
                    left[entity] = ts
                continue
            if entity.startswith("switch.") and state == "on":
                out.append(_switch(names[entity], entity, False, states, "HeatAI остановлен"))
            elif entity.startswith("climate.") and state == "heat":
                out.append(Target(names[entity], entity, "выключить", False, [("climate", "turn_off", {"entity_id": entity})], "HeatAI остановлен"))
        self.data["kept"]["released"] = {t.entity: ts for t in out}
        self.data["kept"]["left"] = left
        if self.data["kept"].get("testing"):
            target = _temperature(names.get(self.data["kept"]["testing"], "Пол"), self.data["kept"]["testing"], FLOOR_OFF, FLOOR_MAX, states, "HeatAI остановлен")
            out += [target] if target else []
        return out
