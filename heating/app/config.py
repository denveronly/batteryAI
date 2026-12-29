"""Settings: defaults, validation, storage in /data/settings.json."""

from __future__ import annotations

import copy
import hashlib
import json
import os
import re
from pathlib import Path
from typing import Any

ENTITY = re.compile(r"^[a-z_]+\.[a-z0-9_]+$")
WINDOW = re.compile(r"^([01]\d|2[0-3]):[0-5]\d-([01]\d|2[0-3]):[0-5]\d$")
ICONS = ("", "bed", "sofa", "lamp", "lion", "double", "steam")  # drawn by the panel before a name
DEVICE_KINDS = ("water_floor", "ac", "floor", "heater")  # cheapest heat first

DEFAULTS: dict[str, Any] = {
    "tariff": {"night": "23:00-07:00", "night_price": 0.0, "day_price": 0.0, "currency": "UAH"},
    "grid": {
        "power": "", "phase_a": "", "phase_b": "", "phase_c": "",
        "volts_a": "", "volts_b": "", "volts_c": "", "amps_a": "", "amps_b": "", "amps_c": "",  # shown; the voltage also rules the car
        "status": "", "soc": "",
        "limit_kw": None,        # total import that must not be exceeded
        "phase_limit_kw": None,  # the same for each phase
        "phase_limit_a": None,   # the main breaker: the car gives way when its phase carries more
        "margin_kw": 1.5,        # kept free below the limit
    },
    "outdoor": [],               # entity ids; the median is used
    "frost_below": -5.0,         # the heat pump alone is not enough below this
    "heat_pump": {"switch": "", "power": "", "max_kw": 8.0, "outlet": "", "setpoint": "", "lag": 7.0, "lag_min": 60,
                  "run_kw": 5.0, "eco_kw": 3.0, "mode": "", "eco_option": "ECO", "run_option": "Normal",
                  "levels_kw": [5.0, 7.5],  # the history shows less as economy, more as boost
                  # With the pump switched off a water floor runs on until its water is this cold for so long.
                  "collector": "", "collector_below": 30.0, "collector_min": 25},
    "wood": {"temp": "", "above": 40.0},  # a wood boiler that nobody switches: it works while it is this hot
    # stages_kw: the power of each stage; any combination may be on.
    "boiler": {"switches": [], "stage_switches": [], "power": "", "stages_kw": [8.0, 13.0], "night_below": -2.0, "by_day": False,
               "need_both": False},  # true: only when it is cold and the battery is late as well,
    "battery": {
        "power": "", "load": "",     # battery power (+ = charging) and the house load behind the inverter
        "capacity_kwh": None, "reserve": 15.0,
        "charged": 95.0,             # full enough: the hot water may heat
        "floors_first": 70.0, "floors_rest": 85.0,  # electric floors start above this: in the primary rooms, in the others
    },
    "outage": {
        "schedule": "",              # on = the schedule has an outage now
        "returns": "", "next": "",   # when the grid returns, when the next outage starts
        "emergency": "",             # on = the schedule does not hold
        "late_hours": 0.5,           # the grid often returns later than the schedule says
        "unknown_hours": 8.0,        # to last this long when the return time is unknown
    },
    # A bathhouse heated by a pump that takes heat from the heating circuit in short pulses.
    "banya": {"pump": "", "below": -3.0, "on_min": 5, "off_min": 15, "occupied": False},
    # Hot water tank with an electric element. Overheat and leak protection stays outside the add-on.
    "water": {
        "ten": "", "temp": "", "power": "", "kw": 2.0,
        "max": 65.0,                 # heat up to this
        "night": "23:30-07:30",      # heat to the full
        "night_below": 45.0,         # but only when the tank is this cold: warmer is enough for a shower
        "evening": "18:00-20:30", "evening_below": 38.0, "evening_to": 45.0,  # a top-up when the tank is nearly cold
        "sun": "09:00-15:00", "pv": "", "sun_kw": 4.0, "sun_soc": 90.0,       # from the sun's surplus
        "alarm_on": True, "alarm": 75.0,  # the emergency cut-off: works also while HeatAI is not in control
        "inverter": "", "inverter_kw": 3.8,  # load of the inverter the element hangs on: start only below this
    },
    # The hot water pumps. Motion lets the water circulate only within its hours.
    "pumps": {"circulation": "", "circulation_times": "07:30-08:30, 20:00-21:30",
              "motion": "", "motion_weekdays": "07:00-09:30", "motion_weekend": "07:00-10:30", "motion_min": 7.0,
              "tank": "", "tank_off": 67.0,        # one that is filling the tank stops when the tank has reached this
              "tank_hot": 78.0, "tank_min": 40.0,  # a tank this hot gives its heat away for so many minutes
              "tank_evening": "18:00", "tank_evening_from": 75.0},
    # A car charger with an adjustable current. The current follows the voltage of its phase and the grid limit.
    "charger": {"current": "", "power": "", "volts": "", "phase": "b", "min_a": 16.0, "max_a": 32.0, "mid_a": 20.0, "rise_a": 2.0,
                "low_v": 175.0, "spare_v": 5.0, "back_v": 3.0},
    # Nothing is ever switched while enabled is false, except for the emergency cut-off of the hot water.
    "control": {"enabled": False, "thermostats": True, "heat_pump": True, "boiler": False, "banya": False, "water": False, "charger": False, "pumps": False, "manual_hours": 2.0},
    # Measured power replaces the typed one; tests switch an unknown device on for a few minutes.
    "learn": {"apply": True, "tests": True},
    "ramp_min": 5,               # electric heaters are switched on one at a time, this far apart
    "rooms_at_once": 2,          # rooms heated together while the heat pump is short of capacity
    "hysteresis": 0.4,
    "sensor_max_age_min": 180,
    "min_switch_min": 10,        # a device keeps its decision at least this long (limits excepted)
    "outage_soc_eco": 70,
    "outage_soc_off": 40,
    "rooms": [],
    "english": None,  # {"Кухня": "Kitchen"}: the home's own names and notes for the English panel
    # Ventilation, run by hand from the screen with "panel": "fans". kind "exchanger": buttons emulated by a relay
    # ("start" switches it on and off, "speed" goes to the next speed), its state is read from the power meter "meter".
    # "recuperator": "switch", "mode" (select), "turbo" (button), "turbo_active", "turbo_time", "result". "fan": "switch".
    "fans": [],
    "air": [],  # curves above the ventilation history: [{"entity", "name"}], one unit
    # Screens that only show: [{"title", "place": "tab" | "home" | "building", "note", "groups": [{"title", "items": [{"entity", "name"}]}],
    # "rules": [{"when", "what"}]}]
    "views": [],
}

ROOM: dict[str, Any] = {
    "name": "", "floor": "", "icon": "", "priority": 1, "target": 21.0, "minimum": 18.0, "night_boost": 0.0,
    "primary": False,    # warmed first; other rooms get electric heat after these are warm
    "presence": False, "occupied": True,  # shown as a switch; an empty room is held at its minimum
    "sensors": [], "thermostat": "", "devices": [],
}
DEVICE: dict[str, Any] = {
    "entity": "", "kind": "heater", "kw": 1.0, "power": "", "phase": "",
    "control": True,                         # false: only shown, never switched
    "learn": True,                           # false: the typed power is used, not the measured one
    "inverter": None,                        # behind the inverter; not said: all but air conditioners
    "fan": "low",                            # an air conditioner heats with this fan speed; empty = as it is
    "backup": False,                         # only while the heat pump is off or short of capacity
    "keep": False,                           # runs on battery to the last during an outage
    "window": "",                            # allowed hours; empty = the night tariff
    "on_below": None, "off_above": None,     # own room temperature thresholds instead of the room's goal
    "outdoor_max": None,                     # only when it is this cold outside or colder
    "set_day": None, "set_night": None,      # setpoints of a floor or air conditioner
    "set_cold": None, "cold_below": None,    # the night setpoint when it is this cold outside
    "warm_min": None, "warm_below": None,    # a water floor: min of heating before the day tariff, whatever the room; only when colder outside
}


class Invalid(ValueError):
    pass


def _merge(base: dict[str, Any], raw: Any) -> dict[str, Any]:
    out = copy.deepcopy(base)
    for key, value in (raw if isinstance(raw, dict) else {}).items():
        if key in out:
            out[key] = _merge(out[key], value) if isinstance(out[key], dict) else value
    return out


def _number(value: Any, label: str, low: float, high: float, optional: bool = False) -> float | None:
    if value in (None, "") and optional:
        return None
    try:
        number = float(str(value).replace(",", "."))
    except ValueError:
        raise Invalid(f"{label}: нужно число") from None
    if not low <= number <= high:
        raise Invalid(f"{label}: допустимо от {low:g} до {high:g}")
    return number


def _entity(value: Any, label: str) -> str:
    text = str(value or "").strip()
    if text and not ENTITY.match(text):
        raise Invalid(f"{label}: «{text}» не похоже на entity_id")
    return text


def _flag(value: Any) -> bool:
    return value is True or str(value).lower() in ("true", "1", "on")


def _entities(value: Any, label: str) -> list[str]:
    items = value if isinstance(value, list) else str(value or "").replace(",", " ").split()
    return [entity for entity in (_entity(item, label) for item in items) if entity]


def validate(raw: Any) -> dict[str, Any]:
    """Returns complete, clean settings or raises Invalid with a readable message."""
    s = _merge(DEFAULTS, raw)
    tariff, grid, hp, boiler = s["tariff"], s["grid"], s["heat_pump"], s["boiler"]
    tariff["night"] = str(tariff["night"]).replace(" ", "")
    if not WINDOW.match(tariff["night"]):
        raise Invalid("Ночной тариф: нужен вид 23:00-07:00")
    for key in ("night_price", "day_price"):
        tariff[key] = _number(tariff[key], "Цена", 0, 1000)
    tariff["currency"] = str(tariff["currency"])[:8]

    for key in ("power", "phase_a", "phase_b", "phase_c", "status", "soc", *(f"{k}_{p}" for k in ("volts", "amps") for p in "abc")):
        grid[key] = _entity(grid[key], "Сеть")
    grid["limit_kw"] = _number(grid["limit_kw"], "Лимит сети", 1, 200, optional=True)
    grid["phase_limit_kw"] = _number(grid["phase_limit_kw"], "Лимит фазы", 1, 100, optional=True)
    grid["phase_limit_a"] = _number(grid["phase_limit_a"], "Предел тока фазы", 6, 400, optional=True)
    grid["margin_kw"] = _number(grid["margin_kw"], "Запас", 0, 20)

    s["outdoor"] = _entities(s["outdoor"], "Наружная температура")
    s["frost_below"] = _number(s["frost_below"], "Мороз ниже", -40, 20)
    for key in ("switch", "power", "outlet", "setpoint", "collector"):
        hp[key] = _entity(hp[key], "Тепловой насос")
    hp["max_kw"] = _number(hp["max_kw"], "Мощность насоса", 0, 100)
    hp["lag"] = _number(hp["lag"], "Отставание подачи", 1, 40)
    hp["run_kw"] = _number(hp["run_kw"], "Обычная мощность насоса", 0.1, 100)
    hp["eco_kw"] = _number(hp["eco_kw"], "Мощность насоса в экономии", 0.1, 100)
    hp["lag_min"] = _number(hp["lag_min"], "Время отставания подачи", 0, 1440)
    hp["collector_below"] = _number(hp["collector_below"], "Температура коллектора", 5, 60)
    hp["collector_min"] = _number(hp["collector_min"], "Время холодного коллектора", 0, 1440)
    levels = hp["levels_kw"] if isinstance(hp["levels_kw"], list) else str(hp["levels_kw"] or "").replace(",", " ").split()
    hp["levels_kw"] = [_number(v, "Границы режимов насоса", 0.1, 100) for v in levels]
    if len(hp["levels_kw"]) != 2 or hp["levels_kw"][0] >= hp["levels_kw"][1]:
        raise Invalid("Границы режимов насоса: нужны два числа по возрастанию")
    s["wood"]["temp"] = _entity(s["wood"]["temp"], "Дровяной котёл")
    s["wood"]["above"] = _number(s["wood"]["above"], "Дровяной котёл", 20, 90)
    boiler["switches"] = _entities(boiler["switches"], "Котёл")
    hp["mode"] = _entity(hp["mode"], "Режим насоса")
    for key in ("eco_option", "run_option"):
        hp[key] = str(hp[key]).strip()[:40]
    control = s["control"]
    for key in ("enabled", "thermostats", "heat_pump", "boiler", "banya", "water", "charger", "pumps"):
        control[key] = _flag(control[key])
    control["manual_hours"] = _number(control["manual_hours"], "Уступать ручным изменениям", 0, 48)
    water = s["water"]
    for key in ("ten", "temp", "power", "pv", "inverter"):
        water[key] = _entity(water[key], "Горячая вода")
    for key in ("night", "evening", "sun"):
        water[key] = str(water[key] or "").replace(" ", "")
        if water[key] and not WINDOW.match(water[key]):
            raise Invalid("Горячая вода: часы нужны в виде 23:30-07:30")
    for key, low, high in (("kw", 0.1, 30), ("max", 30, 75), ("alarm", 40, 90), ("night_below", 10, 75), ("evening_below", 10, 70), ("evening_to", 10, 75),
                           ("sun_kw", 0, 100), ("sun_soc", 0, 100), ("inverter_kw", 0, 100)):
        water[key] = _number(water[key], "Горячая вода", low, high)
    water["alarm_on"] = _flag(water["alarm_on"])
    water["alarm"] = max(water["alarm"], water["max"] + 2)  # not below what normal heating reaches
    if water["evening_below"] >= water["evening_to"]:
        raise Invalid("Горячая вода: вечером греть нужно выше, чем порог включения")
    pumps = s["pumps"]
    for key in ("circulation", "motion", "tank"):
        pumps[key] = _entity(pumps[key], "Насосы горячей воды")
    pumps["circulation_times"] = ", ".join(str(pumps["circulation_times"] or "").replace(";", ",").replace(" ", "").strip(",").split(","))
    for key in ("motion_weekdays", "motion_weekend"):
        pumps[key] = str(pumps[key] or "").replace(" ", "")
    for window in (*filter(None, pumps["circulation_times"].split(", ")), pumps["motion_weekdays"], pumps["motion_weekend"]):
        if window and not WINDOW.match(window):
            raise Invalid("Насосы горячей воды: часы нужны в виде 07:30-08:30")
    pumps["tank_evening"] = str(pumps["tank_evening"] or "").strip()
    if pumps["tank_evening"] and not WINDOW.match(f"{pumps['tank_evening']}-00:00"):
        raise Invalid("Насосы горячей воды: время нужно в виде 18:00")
    for key, low, high in (("motion_min", 1, 120), ("tank_min", 1, 240), ("tank_off", 30, 90), ("tank_hot", 40, 95), ("tank_evening_from", 30, 95)):
        pumps[key] = _number(pumps[key], "Насосы горячей воды", low, high)
    car = s["charger"]
    for key in ("current", "power", "volts"):
        car[key] = _entity(car[key], "Зарядка машины")
    if car["phase"] not in ("a", "b", "c"):
        raise Invalid("Зарядка машины: фаза a, b или c")
    for key, low, high in (("min_a", 6, 32), ("max_a", 6, 32), ("mid_a", 6, 32), ("rise_a", 1, 10),
                           ("low_v", 150, 230), ("spare_v", 0, 30), ("back_v", 0, 30)):
        car[key] = _number(car[key], "Зарядка машины", low, high)
    if car["min_a"] > car["max_a"]:
        raise Invalid("Зарядка машины: наименьший ток больше наибольшего")
    s["learn"] = {key: _flag(value) for key, value in s["learn"].items()}
    boiler["stage_switches"] = _entities(boiler["stage_switches"], "Ступени котла")
    boiler["power"] = _entity(boiler["power"], "Котёл")
    stages = boiler["stages_kw"]
    if not isinstance(stages, list):
        stages = str(stages or "").replace(";", " ").replace(", ", " ").split()
    boiler["stages_kw"] = [_number(v, "Ступени котла", 0.1, 50) for v in stages][:5]
    boiler["by_day"], boiler["need_both"] = _flag(boiler["by_day"]), _flag(boiler["need_both"])
    battery, outage, banya = s["battery"], s["outage"], s["banya"]
    for key in ("power", "load"):
        battery[key] = _entity(battery[key], "Батарея")
    battery["capacity_kwh"] = _number(battery["capacity_kwh"], "Ёмкость батареи", 0.5, 1000, optional=True)
    battery["reserve"] = _number(battery["reserve"], "Неприкосновенный остаток", 0, 90)
    battery["charged"] = _number(battery["charged"], "Батарея заряжена от", 1, 100)
    for key in ("floors_first", "floors_rest"):
        battery[key] = _number(battery[key], "Электрополы: батарея", 0, 99)
    for key in ("schedule", "returns", "next", "emergency"):
        outage[key] = _entity(outage[key], "Отключения")
    outage["unknown_hours"] = _number(outage["unknown_hours"], "Часов без графика", 0.5, 72)
    outage["late_hours"] = _number(outage["late_hours"], "Запас на опоздание", 0, 12)
    banya["pump"] = _entity(banya["pump"], "Насос бани")
    banya["below"] = _number(banya["below"], "Мороз для бани", -40, 20)
    banya["on_min"] = int(_number(banya["on_min"], "Импульс бани", 1, 60))
    banya["off_min"] = int(_number(banya["off_min"], "Пауза бани", 0, 240))
    banya["occupied"] = _flag(banya["occupied"])
    s["ramp_min"] = _number(s["ramp_min"], "Пауза между включениями", 0, 120)
    boiler["night_below"] = _number(boiler["night_below"], "Котёл ночью", -40, 30)
    s["rooms_at_once"] = int(_number(s["rooms_at_once"], "Комнат сразу", 1, 50))
    s["hysteresis"] = _number(s["hysteresis"], "Гистерезис", 0.1, 3)
    s["sensor_max_age_min"] = _number(s["sensor_max_age_min"], "Возраст датчика", 5, 2880)
    s["min_switch_min"] = _number(s["min_switch_min"], "Минимум между переключениями", 0, 240)
    s["outage_soc_eco"] = _number(s["outage_soc_eco"], "SOC", 0, 100)
    s["outage_soc_off"] = _number(s["outage_soc_off"], "SOC", 0, 100)
    if s["outage_soc_off"] > s["outage_soc_eco"]:
        raise Invalid("Без сети: порог выключения должен быть не выше порога экономии")

    rooms, names, used = [], set(), {}
    for item in s["rooms"] if isinstance(s["rooms"], list) else []:
        room = _merge(ROOM, item)
        name = room["name"] = str(room["name"]).strip()[:60]
        if not name:
            raise Invalid("У комнаты нет названия")
        if name in names:
            raise Invalid(f"Комната «{name}» указана дважды")
        names.add(name)
        room["icon"] = room["icon"] if room["icon"] in ICONS else ""
        room["floor"] = str(room["floor"] or "").strip()[:40]
        room["priority"] = int(_number(room["priority"], f"{name}: приоритет", 1, 99))
        room["target"] = _number(room["target"], f"{name}: цель", 5, 35)
        room["minimum"] = _number(room["minimum"], f"{name}: минимум", 5, 35)
        room["night_boost"] = _number(room["night_boost"], f"{name}: ночью плюс", 0, 5)
        if room["minimum"] > room["target"]:
            raise Invalid(f"{name}: минимум выше цели")
        for key in ("primary", "presence", "occupied"):
            room[key] = _flag(room[key])
        room["sensors"] = _entities(room["sensors"], f"{name}: датчики")
        room["thermostat"] = _entity(room["thermostat"], f"{name}: термостат")
        devices = []
        for raw_device in room["devices"] if isinstance(room["devices"], list) else []:
            device = _merge(DEVICE, raw_device)
            device["entity"] = _entity(device["entity"], f"{name}: устройство")
            if not device["entity"]:
                continue
            if device["entity"] in used:
                raise Invalid(f"{device['entity']} указан и в «{used[device['entity']]}», и в «{name}»")
            used[device["entity"]] = name
            if device["kind"] not in DEVICE_KINDS:
                raise Invalid(f"{name}: неизвестный тип устройства")
            device["kw"] = _number(device["kw"], f"{name}: мощность", 0, 30)
            device["power"] = _entity(device["power"], f"{name}: счётчик")
            if device["phase"] not in ("", "a", "b", "c"):
                raise Invalid(f"{name}: фаза a, b, c или пусто")
            device["learn"] = _flag(device["learn"])
            device["fan"], device["backup"] = str(device["fan"] or "").strip()[:30], _flag(device["backup"])
            device["keep"], device["control"] = _flag(device["keep"]), _flag(device["control"])
            device["inverter"] = device["kind"] != "ac" if device["inverter"] in (None, "") else _flag(device["inverter"])
            device["window"] = str(device["window"] or "").replace(" ", "")
            if device["window"] and not WINDOW.match(device["window"]):
                raise Invalid(f"{name}: часы работы нужны в виде 20:00-08:00")
            for key in ("on_below", "off_above", "outdoor_max", "set_day", "set_night", "set_cold", "cold_below", "warm_below"):
                device[key] = _number(device[key], f"{name}: температура", -40, 45, optional=True)
            device["warm_min"] = _number(device["warm_min"], f"{name}: минуты прогрева", 0, 480, optional=True)
            if (device["on_below"] is None) != (device["off_above"] is None):
                raise Invalid(f"{name}: нужны оба порога, включения и выключения")
            if device["on_below"] is not None and device["on_below"] >= device["off_above"]:
                raise Invalid(f"{name}: порог включения должен быть ниже порога выключения")
            devices.append(device)
        room["devices"] = devices
        rooms.append(room)
    s["rooms"] = sorted(rooms, key=lambda r: r["priority"])
    s["views"] = [_view(v) for v in s["views"] if isinstance(v, dict)] if isinstance(s["views"], list) else []
    if len({v["title"] for v in s["views"]}) != len(s["views"]):
        raise Invalid("Вкладки: названия не должны повторяться")
    s["fans"] = [_fan(f) for f in s["fans"] if isinstance(f, dict)] if isinstance(s["fans"], list) else []
    if len({f["name"] for f in s["fans"]}) != len(s["fans"]):
        raise Invalid("Вентиляция: названия не должны повторяться")
    s["air"] = [{"entity": _entity(a.get("entity"), "Вентиляция"), "name": str(a.get("name") or a.get("entity"))[:80]}
                for a in s["air"] if isinstance(a, dict) and a.get("entity")] if isinstance(s["air"], list) else []
    names = s["english"] if isinstance(s["english"], dict) else {}
    s["english"] = {str(k).strip()[:600]: v.strip()[:600] for k, v in names.items() if isinstance(v, str) and v.strip()}
    return s


FAN_FIELDS = {"exchanger": {"start": "switch", "speed": "switch", "meter": "sensor"},
              "recuperator": {"switch": "switch", "mode": "select", "turbo": "button", "turbo_active": "binary_sensor",
                              "turbo_time": "number", "result": "sensor"},
              "fan": {"switch": "switch"}}


def _fan(raw: dict[str, Any]) -> dict[str, Any]:
    name, kind = str(raw.get("name") or "").strip()[:60], raw.get("kind", "fan")
    if not name or kind not in FAN_FIELDS:
        raise Invalid("Вентиляция: нужны название и тип")
    out = {"name": name, "kind": kind}
    for field, domain in FAN_FIELDS[kind].items():
        out[field] = _entity(raw.get(field), name)
        if out[field] and not out[field].startswith(domain + "."):  # only what this button is meant for is ever switched
            raise Invalid(f"{name}: «{out[field]}» не подходит")
    return out


def _view(raw: dict[str, Any]) -> dict[str, Any]:
    def rows(value: Any) -> list[dict[str, Any]]:
        return [r for r in value if isinstance(r, dict)] if isinstance(value, list) else []

    def text(value: Any, size: int) -> str:
        return str(value or "").strip()[:size]

    title = text(raw.get("title"), 40)
    if not title:
        raise Invalid("Вкладка: нужно название")
    groups = [{"title": text(g.get("title"), 60), "items": [
        {"entity": entity, "name": text(i.get("name"), 80)} for i in rows(g.get("items")) if (entity := _entity(i.get("entity"), title))]}
        for g in rows(raw.get("groups"))]
    return {"title": title, "place": raw["place"] if raw.get("place") in ("home", "building") else "tab",
            "panel": raw["panel"] if raw.get("panel") in ("water", "banya", "fans") else "", "icon": raw["icon"] if raw.get("icon") in ICONS else "", "note": text(raw.get("note"), 600), "groups": groups,
            "rules": [{"when": text(r.get("when"), 80), "what": text(r.get("what"), 400)} for r in rows(raw.get("rules"))]}


def patched(settings: dict[str, Any], patch: dict[str, Any]) -> dict[str, Any]:
    """Changes only what the patch names: groups by key, rooms by name, devices by entity. A device with a kind may be new."""
    out = _merge(settings, {k: v for k, v in patch.items() if k not in ("rooms", "views", "english")})
    if isinstance(patch.get("english"), dict):
        out["english"] = {**out["english"], **patch["english"]}
    if isinstance(patch.get("views"), list):  # screens by title
        named = {v.get("title"): v for v in patch["views"] if isinstance(v, dict)}
        out["views"] = [{**v, **named.pop(v["title"], {})} for v in out["views"]] + list(named.values())
    for change in patch.get("rooms") or []:
        room = next((r for r in out["rooms"] if r["name"] == change.get("name")), None)
        if room is None:
            continue  # renamed or removed in the panel: that choice stays
        room.update({k: v for k, v in change.items() if k != "devices"})
        for device in change.get("devices") or []:
            known = next((d for d in room["devices"] if d["entity"] == device.get("entity")), None)
            if known is not None:
                known.update(device)
            elif device.get("kind") and device.get("entity") not in {d["entity"] for r in out["rooms"] for d in r["devices"]}:
                room["devices"].append(dict(device))  # a new one says what it is
    return out


class Store:
    def __init__(self, path: Path, options: Path | None = None) -> None:
        self.path = path
        self.error: str | None = None
        self.settings = validate({})
        if path.exists():
            try:
                self.settings = validate(json.loads(path.read_text(encoding="utf-8")))
            except (OSError, ValueError) as err:
                self.error = f"Настройки не прочитаны, взяты пустые: {err}"
        if not self.error and options and options.exists():
            self._import(options)

    def _import(self, options: Path) -> None:
        """The add-on option import_settings: a full file while there are no rooms, or a patch
        ({"patch": true, …}), applied once."""
        done = self.path.with_name("imported.txt")
        try:
            text = str(json.loads(options.read_text(encoding="utf-8")).get("import_settings") or "").strip()
            if not text:
                return
            mark, raw = hashlib.sha256(text.encode()).hexdigest(), json.loads(text)
            if raw.pop("patch", False):
                if done.exists() and done.read_text() == mark:
                    return
                self.save(patched(self.settings, raw))
                done.write_text(mark)
            elif not self.settings["rooms"]:
                self.save(raw)
        except (OSError, ValueError, AttributeError) as err:
            self.error = f"import_settings из конфигурации аддона не загружены: {err}"

    def save(self, raw: Any) -> dict[str, Any]:
        settings = validate(raw)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if self.error and self.path.exists():
            os.replace(self.path, self.path.with_suffix(".broken.json"))
        temporary = self.path.with_suffix(".tmp")
        temporary.write_text(json.dumps(settings, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(temporary, self.path)
        self.settings, self.error = settings, None
        return settings
