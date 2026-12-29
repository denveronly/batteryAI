"""Settings, stored in /data/settings.json."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

F = "sensor.fogo_genset_"
D = "sensor.deye30k_generator"

PROFILES = {
    # Data sheet of the FOGO FD 20 (Mitsubishi S4Q2): l/h by load in kW.
    "fogo_fd20": {"name": "FOGO FD20", "rated_kw": 16.0, "rated_a": 28.9, "tank_l": 140.0, "sheet": [[8, 3.5], [12, 4.7], [16, 6.3]],
                  "first_service_h": 50.0, "service_every_h": 250.0},
}
ENTITIES = {
    "engine_state": F + "engine_state", "mode": F + "controller_mode", "rpm": F + "rpm", "hours": F + "running_hours",
    "energy": F + "energy", "fuel": F + "fuel_level", "hz": F + "frequency", "battery": F + "battery_voltage",
    "v1": F + "voltage_l1", "v2": F + "voltage_l2", "v3": F + "voltage_l3",
    "a1": F + "current_l1", "a2": F + "current_l2", "a3": F + "current_l3",
    "p": F + "load_p", "p1": F + "load_p_l1", "p2": F + "load_p_l2", "p3": F + "load_p_l3",
    "coolant": F + "coolant_temperature", "oil": F + "oil_pressure", "charger": F + "charger",
    "dp": D + "_power", "dp1": D + "_l1_power", "dp2": D + "_l2_power", "dp3": D + "_l3_power",
    "dv1": D + "_l1_voltage", "dv2": D + "_l2_voltage", "dv3": D + "_l3_voltage", "denergy": D + "_energy",
}
DEFAULTS: dict[str, Any] = {
    "profile": "fogo_fd20",
    "tank_l": 140.0,
    "fuel_basis": "gauge",       # gauge: measured by the tank, sheet: data sheet only
    "price_mode": "klo",         # klo or manual
    "price_manual": 0.0,
    "price_discount": 0.0,       # UAH per litre off the KLO price
    "service_cost": 0.0,         # one service: oil, filters, work
    "service_every_h": 250.0,
    "last_service_h": None,      # engine hours at the last service; None: never
    "purchase_cost": 0.0,
    "resource_h": 10000.0,
    "imbalance_warn": 25.0,
    "entities": ENTITIES,
}
LIMITS = {"tank_l": (20, 2000), "price_manual": (0, 1000), "price_discount": (0, 100), "service_cost": (0, 1e6),
          "service_every_h": (10, 5000), "last_service_h": (0, 1e6), "purchase_cost": (0, 1e8), "resource_h": (100, 1e6),
          "imbalance_warn": (5, 100)}
CHOICES = {"profile": tuple(PROFILES), "fuel_basis": ("gauge", "sheet"), "price_mode": ("klo", "manual")}


class Invalid(Exception):
    pass


def checked(new: dict[str, Any], base: dict[str, Any]) -> dict[str, Any]:
    out = copy.deepcopy(base)
    for key, value in new.items():
        if key in CHOICES:
            if value not in CHOICES[key]:
                raise Invalid(f"{key}: недопустимое значение")
            out[key] = value
        elif key in LIMITS:
            if key == "last_service_h" and value in (None, ""):
                out[key] = None
                continue
            low, high = LIMITS[key]
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not low <= value <= high:
                raise Invalid(f"{key}: нужно число от {low:g} до {high:g}")
            out[key] = float(value)
        elif key == "entities":
            if not isinstance(value, dict):
                raise Invalid("entities: нужен список датчиков")
            for name, entity in value.items():
                if name not in ENTITIES or not isinstance(entity, str) or len(entity) > 200:
                    raise Invalid(f"Неизвестный датчик: {name}")
                out["entities"][name] = entity.strip()
        else:
            raise Invalid(f"Неизвестная настройка: {key}")
    if out["price_mode"] == "manual" and out["price_manual"] <= 0:
        raise Invalid("Укажите свою цену топлива")
    return out


class Store:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.data = copy.deepcopy(DEFAULTS)
        try:
            saved = json.loads(path.read_text(encoding="utf-8"))
        except OSError:
            return
        except ValueError as err:
            raise RuntimeError(f"{path} повреждён: {err}") from err
        self.data = checked({k: v for k, v in saved.items() if k in DEFAULTS}, self.data)

    @property
    def profile(self) -> dict[str, Any]:
        return PROFILES[self.data["profile"]]

    def save(self, new: dict[str, Any]) -> None:
        self.data = checked(new, self.data)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temp = self.path.with_suffix(".tmp")
        temp.write_text(json.dumps(self.data, ensure_ascii=False, indent=1), encoding="utf-8")
        temp.replace(self.path)
