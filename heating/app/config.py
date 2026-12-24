"""Settings: defaults, validation, storage in /data/settings.json."""

from __future__ import annotations

import copy
import json
import os
import re
from pathlib import Path
from typing import Any

ENTITY = re.compile(r"^[a-z_]+\.[a-z0-9_]+$")
WINDOW = re.compile(r"^([01]\d|2[0-3]):[0-5]\d-([01]\d|2[0-3]):[0-5]\d$")
DEVICE_KINDS = ("water_floor", "ac", "floor", "heater")  # cheapest heat first

DEFAULTS: dict[str, Any] = {
    "tariff": {"night": "23:00-07:00", "night_price": 0.0, "day_price": 0.0, "currency": "UAH"},
    "grid": {
        "power": "", "phase_a": "", "phase_b": "", "phase_c": "",
        "status": "", "soc": "",
        "limit_kw": None,        # total import that must not be exceeded
        "phase_limit_kw": None,  # the same for each phase
        "margin_kw": 1.5,        # kept free below the limit
    },
    "outdoor": [],               # entity ids; the median is used
    "frost_below": -5.0,         # the heat pump alone is not enough below this
    "heat_pump": {"switch": "", "power": "", "max_kw": 8.0, "outlet": "", "setpoint": "", "lag": 7.0, "lag_min": 60},
    "boiler": {"switches": [], "power": "", "stage_kw": 7.0, "stages": 3, "night_below": 5.0},
    "rooms_at_once": 2,          # rooms heated together while the heat pump is short of capacity
    "hysteresis": 0.4,
    "sensor_max_age_min": 180,
    "min_switch_min": 10,        # a device keeps its decision at least this long (limits excepted)
    "outage_soc_eco": 70,
    "outage_soc_off": 40,
    "rooms": [],
}

ROOM: dict[str, Any] = {
    "name": "", "floor": "", "priority": 1, "target": 21.0, "minimum": 18.0, "night_boost": 0.0,
    "sensors": [], "thermostat": "", "devices": [],
}
DEVICE: dict[str, Any] = {
    "entity": "", "kind": "heater", "kw": 1.0, "power": "", "phase": "",
    "window": "",                            # allowed hours; empty = the night tariff
    "on_below": None, "off_above": None,     # own room temperature thresholds instead of the room's goal
    "outdoor_max": None,                     # only when it is this cold outside or colder
    "set_day": None, "set_night": None,      # setpoints of a floor or air conditioner
    "set_cold": None, "cold_below": None,    # the night setpoint when it is this cold outside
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

    for key in ("power", "phase_a", "phase_b", "phase_c", "status", "soc"):
        grid[key] = _entity(grid[key], "Сеть")
    grid["limit_kw"] = _number(grid["limit_kw"], "Лимит сети", 1, 200, optional=True)
    grid["phase_limit_kw"] = _number(grid["phase_limit_kw"], "Лимит фазы", 1, 100, optional=True)
    grid["margin_kw"] = _number(grid["margin_kw"], "Запас", 0, 20)

    s["outdoor"] = _entities(s["outdoor"], "Наружная температура")
    s["frost_below"] = _number(s["frost_below"], "Мороз ниже", -40, 20)
    for key in ("switch", "power", "outlet", "setpoint"):
        hp[key] = _entity(hp[key], "Тепловой насос")
    hp["max_kw"] = _number(hp["max_kw"], "Мощность насоса", 0, 100)
    hp["lag"] = _number(hp["lag"], "Отставание подачи", 1, 40)
    hp["lag_min"] = _number(hp["lag_min"], "Время отставания подачи", 0, 1440)
    boiler["switches"] = _entities(boiler["switches"], "Котёл")
    boiler["power"] = _entity(boiler["power"], "Котёл")
    boiler["stage_kw"] = _number(boiler["stage_kw"], "Ступень котла", 0.1, 50)
    boiler["stages"] = int(_number(boiler["stages"], "Число ступеней", 0, 10))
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
        room["floor"] = str(room["floor"] or "").strip()[:40]
        room["priority"] = int(_number(room["priority"], f"{name}: приоритет", 1, 99))
        room["target"] = _number(room["target"], f"{name}: цель", 5, 35)
        room["minimum"] = _number(room["minimum"], f"{name}: минимум", 5, 35)
        room["night_boost"] = _number(room["night_boost"], f"{name}: ночью плюс", 0, 5)
        if room["minimum"] > room["target"]:
            raise Invalid(f"{name}: минимум выше цели")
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
            device["window"] = str(device["window"] or "").replace(" ", "")
            if device["window"] and not WINDOW.match(device["window"]):
                raise Invalid(f"{name}: часы работы нужны в виде 20:00-08:00")
            for key in ("on_below", "off_above", "outdoor_max", "set_day", "set_night", "set_cold", "cold_below"):
                device[key] = _number(device[key], f"{name}: температура", -40, 45, optional=True)
            if (device["on_below"] is None) != (device["off_above"] is None):
                raise Invalid(f"{name}: нужны оба порога, включения и выключения")
            if device["on_below"] is not None and device["on_below"] >= device["off_above"]:
                raise Invalid(f"{name}: порог включения должен быть ниже порога выключения")
            devices.append(device)
        room["devices"] = devices
        rooms.append(room)
    s["rooms"] = sorted(rooms, key=lambda r: r["priority"])
    return s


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
        if not self.error and not self.settings["rooms"] and options and options.exists():
            try:
                text = str(json.loads(options.read_text(encoding="utf-8")).get("import_settings") or "").strip()
                if text:
                    self.save(json.loads(text))
            except (OSError, ValueError) as err:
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
