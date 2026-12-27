"""Settings, edited in the panel's Settings tab and stored in /data/settings.json."""

from __future__ import annotations

import json
import os
import re
from dataclasses import asdict, dataclass, field, fields
from datetime import datetime, timedelta, tzinfo
from typing import Any

OPTIONS_PATH = os.environ.get("BATTERYAI_OPTIONS", "/data/options.json")
DATA_DIR = os.environ.get("BATTERYAI_DATA", "/data")
SETTINGS_PATH = os.path.join(DATA_DIR, "settings.json")

WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
ENGINES = ("claude", "claude_code", "openai", "local_fast", "local_llm")
EFFORTS = ["low", "medium", "high", "xhigh", "max"]
OPENAI_EFFORTS = ["low", "medium", "high"]
DEYE_PROGRAM_COUNT = 6
SENSOR_KEYS = (
    "today_forecast_sensor",
    "tomorrow_forecast_sensor",
    "battery_soc_sensor",
    "load_power_sensor",
    "today_consumption_sensor",
    "weather_entity",
    "pv_energy_sensor",
    "pv_power_sensor",
    "grid_import_sensor",
    "bill_energy_sensor",
    "outage_minutes_sensor",
    "outage_duration_sensor",
    "emergency_outage_sensor",
    "grid_status_sensor",
    "battery_discharge_sensor",
    "outage_hours_today_sensor",
)
# Settings saved by 0.1/0.2 used "today_load_sensor" for what is a load power sensor.
LEGACY_KEYS = {"load_power_sensor": "today_load_sensor"}
ENTITY_RE = re.compile(r"^[a-z_]+\.[a-z0-9_]+$")
TIME_RE = re.compile(r"^([01][0-9]|2[0-3]):[0-5][0-9]$")
@dataclass
class DeyeProgram:
    slot: int
    time_entity: str = ""
    soc_entity: str = ""
    charge_entity: str = ""  # optional grid-charge switch of the program


@dataclass
class Appliance:
    """A device with its own power sensor (W), e.g. a heat pump, boiler or EV charger."""

    id: str  # stable key used in the database; kept when the appliance is renamed
    name: str
    entity: str = ""
    temperature_dependent: bool = False  # heats or cools: energy follows outdoor temperature
    energy_entity: str = ""  # optional kWh counter for the monthly bill (total, daily or monthly)
    icon: str = ""  # optional emoji shown before the name, e.g. 🚗


BATTERY_KINDS = ("diy", "lv", "hv")
# Entities of a low-voltage battery (picked one by one, e.g. the Solarman "Battery BMS …" sensors).
LV_ENTITIES = ("soc", "voltage", "current", "power", "temperature", "soh", "cycles")


@dataclass
class BatteryBms:
    """A battery on the Battery health tab, by kind:
    diy – a DIY pack with its own BMS (JK BMS …): entities found by their prefix
          (sensor.<prefix>_battery_voltage, sensor.<prefix>_cell_voltage_01, binary_sensor.<prefix>_alarm_*, …)
    lv  – a low-voltage battery: its entities picked one by one (entities: soc, voltage, …)
    hv  – a Deye HV battery (BOS-G …): packs read from the inverter registers through the
          Solarman integration (entity = any entity of the inverter device); published as
          sensor.<prefix>1_…, <prefix>2_… (deye_hv.py)."""

    name: str
    prefix: str = ""
    kind: str = "diy"
    entities: dict[str, str] = field(default_factory=dict)  # lv
    entity: str = ""  # hv: an entity of the Solarman inverter device
    packs: int = 0    # hv: 0 = the number the inverter reports


@dataclass
class Tariff:
    """A grid price that applies in its time windows; the default one applies at all other times."""

    name: str
    price: float
    windows: list[str] = field(default_factory=list)  # "HH:MM-HH:MM", may cross midnight
    default: bool = False


MAX_TARIFFS = 8
# 2: program ranges default to "start" (0.4.8). Up to 0.4.7 "end" was the default and was
# saved into every settings.json, so it is switched to "start" once on load.
SETTINGS_VERSION = 2


def _window_minutes(window: str) -> tuple[int, int]:
    start, end = window.split("-")
    return int(start[:2]) * 60 + int(start[3:5]), int(end[:2]) * 60 + int(end[3:5])


def _in_window(minute: int, start: int, end: int) -> bool:
    return start <= minute < end if start < end else minute >= start or minute < end


MAX_APPLIANCES = 12
MAX_BATTERIES = 20
BMS_PREFIX_RE = re.compile(r"^[a-z0-9_]{1,40}$")
# Up to 0.4.0 there were three fixed appliance settings; they become the first entries.
LEGACY_APPLIANCES = (
    ("heat_pump", "Heat pump", "heat_pump_power_sensor", True),
    ("boiler", "Boiler", "boiler_power_sensor", False),
    ("ev", "EV charger", "ev_power_sensor", False),
)


def appliance_id(name: str, taken: set[str]) -> str:
    base = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")[:24] or "appliance"
    if base[0].isdigit():
        base = "a_" + base
    candidate, n = base, 2
    while candidate in taken:
        candidate, n = f"{base}_{n}", n + 1
    return candidate


@dataclass
class Options:
    claude_api_key: str = ""
    claude_model: str = "claude-opus-5-5"
    claude_effort: str = "high"
    # Claude through a Claude Code bridge (owner's Claude Code login instead of an API key);
    # uses claude_model and claude_effort above.
    claude_code_url: str = ""
    claude_code_token: str = ""
    openai_api_key: str = ""
    # Standalone container only (Docker, Umbrel): how to reach Home Assistant.
    ha_url: str = ""
    ha_token: str = ""
    openai_model: str = "gpt-5"
    openai_effort: str = "medium"  # reasoning_effort for reasoning models (o-series, GPT-5)
    response_language: str = "English"
    # Prediction runs (HH:MM, Home Assistant time zone); with auto-control on, each run
    # pushes new SOC values to the inverter.
    analysis_times_list: list[str] = field(default_factory=lambda: ["12:00", "23:00"])
    record_interval_minutes: int = 5
    history_days: int = 14
    # Readings older than this are compressed to hourly rows to keep the database small.
    detail_days: int = 30
    today_forecast_sensor: str = ""
    tomorrow_forecast_sensor: str = ""
    battery_soc_sensor: str = ""
    load_power_sensor: str = ""
    today_consumption_sensor: str = ""
    weather_entity: str = ""
    appliances: list[Appliance] = field(default_factory=list)
    batteries: list[BatteryBms] = field(default_factory=list)  # Battery health tab
    # How often HV batteries (kind "hv") are read from the inverter registers.
    deye_hv_interval_seconds: int = 120
    pv_energy_sensor: str = ""
    # Battery energy discharged today (kWh counter, e.g. Deye "Daily battery discharge"),
    # for the Economy tab.
    battery_discharge_sensor: str = ""
    pv_power_sensor: str = ""
    grid_import_sensor: str = ""
    # Energy meter for the monthly bill (e.g. a Shelly EM total energy, kWh); empty = grid_import_sensor.
    bill_energy_sensor: str = ""
    tariff_currency: str = "UAH"
    tariffs: list[Tariff] = field(default_factory=lambda: [
        Tariff(name="Off-peak", price=2.16, windows=["23:00-07:00"]),
        Tariff(name="Peak", price=4.32, default=True),
    ])
    prediction_margin_percent: int = 10
    min_soc_percent: int = 20
    max_soc_percent: int = 100
    apply_threshold_percent: int = 5
    charge_all_soc_percent: int = 98
    # Solar forecasts (today and tomorrow) are multiplied by this: 110 = PV comes out 10%
    # above the forecast in this home, 90 = 10% below.
    solar_forecast_percent: int = 100
    # SOC of the evening/night programs (no PV) in strict mode or while the emergency charge
    # is on; raised only in programs that charge from the grid (the cheapest tariff). 0 = off.
    night_reserve_soc_percent: int = 100
    # Recorded outages repeat, give or take this many hours: charge this much earlier and
    # keep grid charge on this much longer around each expected window.
    outage_shift_hours: int = 2
    # Strict when the grid was out more than this many hours yesterday or today (the recorded
    # grid status, or today's scheduled outage hours, whichever is more):
    # charge to the maximum before expected outages, hold every program at least at
    # strict_min_soc and keep the night reserve. Otherwise the battery is used in the day and
    # recharged at night.
    strict_outage_hours: int = 8
    strict_min_soc_percent: int = 60
    # Cell Balance to 100% in morning (toggle in Battery control): at balance_time, if
    # program 1 runs and the battery is above balance_soc_above %, program 1 goes to 100%.
    # Leave room for PV: programs before sunny hours are capped below the maximum SOC by the
    # PV surplus still expected, at most this many % of the battery. 0 = off.
    pv_room_percent: int = 20
    # Prediction strictness, -10 (relaxed: use the battery, smaller reserves) … +10 (strict:
    # bigger reserves, every program higher). 0 = the rules as they are.
    prediction_strictness: int = 0
    balance_time: str = "06:30"
    balance_soc_above: int = 95
    battery_name: str = ""  # shown in the panel header
    # Minutes until the next outage (e.g. sensor.svitlo_..._minutes_to_outage): this long
    # before it every program is set to the pre-outage SOC with grid charge on.
    outage_minutes_sensor: str = ""
    # Length of the coming outage (e.g. sensor.svitlo_..._longest_continuous_outage), for the
    # tariff-aware pre-outage charge.
    outage_duration_sensor: str = ""
    # On while emergency outages are in effect: tariffs are ignored, the battery is charged
    # to the pre-outage SOC.
    emergency_outage_sensor: str = ""
    # Scheduled hours without power today (e.g. sensor.dtek_..._outage_hours_today): with the
    # recorded hours yesterday it decides strict mode.
    outage_hours_today_sensor: str = ""
    # Grid power present or not (binary_sensor, On-Grid/Off-Grid status, or grid voltage):
    # outages are recorded and yesterday's are expected again today and tomorrow.
    grid_status_sensor: str = ""
    outage_precharge_minutes: int = 90
    outage_precharge_soc_percent: int = 100
    # How fast the grid charges the battery: a charge for an outage starts early enough, and a
    # program that starts just before an outage does not count as charging for it.
    grid_charge_percent_per_hour: int = 12
    battery_capacity_kwh: float = 10.0
    # "claude" | "local_fast" (statistics + rules) | "local_llm" (Qwen2.5 3B in the add-on)
    prediction_engine: str = "claude"
    local_llm_threads: int = 0  # 0 = all CPU cores
    weekend_days: list[str] = field(default_factory=lambda: ["saturday", "sunday"])
    deye_programs: list[DeyeProgram] = field(default_factory=list)
    # "start" (Deye default): a program runs from its own time until the next program's
    # time (P6 runs until P1). "end": a program's time is the END of its period, which
    # starts at the previous program's time.
    program_time_marks: str = "start"
    settings_version: int = SETTINGS_VERSION
    extra_instructions: str = ""
    notify_services: list[str] = field(default_factory=list)
    # Put at the start of every notification title, to tell several BatteryAI instances
    # apart; empty = the battery bank name.
    notify_prefix: str = ""
    notify_predictions: bool = True
    notify_soc_changes: bool = True
    notify_errors: bool = True
    notify_bms_alarms: bool = True  # Battery health: BMS alarms on/cleared and BMS offline
    # HV cell balance (hv_balance.py): at start_soc % the charge-current entity is set to a low
    # current so the BMS can balance the cells at the top; put back below restore_soc %.
    balance_feature: bool = True  # Settings tick: off = Cell balance (morning) is off and hidden
    hv_balance_feature: bool = True  # Settings tick: off = HV cell balance is off and hidden
    hv_balance_current_entity: str = ""  # e.g. number.deye_grid_charging_current (A)
    hv_balance_soc_sensor: str = ""      # empty = the Battery SOC sensor
    hv_balance_amps: float = 1.0
    hv_balance_start_soc: int = 96
    hv_balance_restore_soc: int = 94
    hv_balance_normal_amps: float = 0.0  # put back when the previous current is not known; 0 = only what it was
    # External charger (a fixed rule, ext_charger.py): a switch turned on when the night
    # (cheapest) tariff starts if the battery is below start_below %, off at stop_at %, paused
    # while the grid draw is above grid_limit kW (back on below grid_resume kW).
    ext_charger_feature: bool = True  # Settings tick: off = the whole external charger is off and hidden
    ext_charger_switch: str = ""
    ext_charger_power_sensor: str = ""  # its consumption (W or kW), shown on the dashboard
    ext_charger_grid_sensor: str = ""   # grid power now (W or kW)
    ext_charger_soc_sensor: str = ""    # empty = the Battery SOC sensor
    ext_charger_start_below: int = 60
    ext_charger_stop_at: int = 90
    ext_charger_grid_limit_kw: float = 35.0
    ext_charger_grid_resume_kw: float = 30.0
    ext_charger_grid_low_kw: float = 10.0  # grid draw (without the charger) below this → off; 0 = off
    ext_charger_battery_power_sensor: str = ""  # battery power: the inverters charging it turn the charger on
    ext_charger_charge_negative: bool = True    # charging shows as negative power (Deye / Solarman)
    # Battery health thresholds: yellow (warning, logged) and red (alarm, logged and sent to the
    # phone) for the cell delta of a pack and its SOC / voltage drift from the other packs.
    bms_delta_warn_mv: int = 50
    bms_delta_alarm_mv: int = 100
    bms_soc_drift_warn: int = 15
    bms_soc_drift_alarm: int = 30
    bms_volt_drift_warn: float = 0.5
    bms_volt_drift_alarm: float = 1.0
    notify_bms_critical: bool = True  # … sent as critical alerts (sound through Silent / Focus)
    # Quiet hours (HH:MM, Home Assistant time; both empty = off): no critical alerts from
    # notify_quiet_from until notify_quiet_to – they arrive as normal notifications, which
    # the phone's Silent mode / Focus keeps quiet.
    notify_quiet_from: str = "22:00"
    notify_quiet_to: str = "09:00"

    @property
    def notification_prefix(self) -> str:
        return self.notify_prefix or self.battery_name

    def in_quiet_hours(self, minute_of_day: int) -> bool:
        """True from notify_quiet_from until notify_quiet_to (may cross midnight)."""
        if not (TIME_RE.match(self.notify_quiet_from) and TIME_RE.match(self.notify_quiet_to)):
            return False
        start, end = _window_minutes(f"{self.notify_quiet_from}-{self.notify_quiet_to}")
        return _in_window(minute_of_day, start, end)

    def adjust_forecast(self, value: float | None) -> float | None:
        """A solar forecast (kWh) with the solar forecast correction applied."""
        return None if value is None else round(value * self.solar_forecast_percent / 100, 2)

    def sensor_map(self) -> dict[str, str]:
        """Snapshot field name -> configured entity id."""
        return {
            "today_forecast": self.today_forecast_sensor,
            "tomorrow_forecast": self.tomorrow_forecast_sensor,
            "battery_soc": self.battery_soc_sensor,
            "load_power": self.load_power_sensor,
            "today_consumption": self.today_consumption_sensor,
            "pv_today": self.pv_energy_sensor,
            "pv_power": self.pv_power_sensor,
            "grid_import_today": self.grid_import_sensor,
            "battery_discharge_today": self.battery_discharge_sensor,
        }

    @property
    def bill_sensor(self) -> str:
        """The meter the monthly bill is recorded from."""
        return self.bill_energy_sensor or self.grid_import_sensor

    def analysis_times(self) -> list[tuple[int, int]]:
        minutes = sorted({int(t[:2]) * 60 + int(t[3:5]) for t in self.analysis_times_list})
        return [(m // 60, m % 60) for m in minutes]

    def next_analysis(self, now: datetime, tz: tzinfo) -> datetime:
        local = now.astimezone(tz)
        candidates = []
        for day_offset in (0, 1):
            day = (local + timedelta(days=day_offset)).date()
            for hour, minute in self.analysis_times():
                candidate = datetime(day.year, day.month, day.day, hour, minute, tzinfo=tz)
                if candidate > local:
                    candidates.append(candidate)
        return min(candidates)

    def tariff_for(self, minute_of_day: int) -> Tariff | None:
        """The tariff in effect: the first one whose window contains the minute, else the default."""
        for tariff in self.tariffs:
            if not tariff.default and any(_in_window(minute_of_day, *_window_minutes(w)) for w in tariff.windows):
                return tariff
        return next((t for t in self.tariffs if t.default), None)

    def tariff_at(self, minute_of_day: int) -> tuple[float, str]:
        """(price per kWh, tariff name) at a minute of the day."""
        tariff = self.tariff_for(minute_of_day)
        return (tariff.price, tariff.name) if tariff else (0.0, "")

    @property
    def cheapest_price(self) -> float:
        return min((t.price for t in self.tariffs), default=0.0)

    @property
    def single_price(self) -> bool:
        """One price at all times (one tariff, or all at the same price): no point in shifting."""
        return len({t.price for t in self.tariffs}) <= 1

    @property
    def reserve_factor(self) -> float:
        """Outage reserves × this: 0.5 at strictness -10, 1 at 0, 1.5 at +10."""
        return 1 + 0.05 * self.prediction_strictness

    @property
    def room_factor(self) -> float:
        """Room for PV × this: 2 at strictness -10, 1 at 0, 0 at +10."""
        k = self.prediction_strictness
        return 1 - k / 10 if k > 0 else 1 + (-k) / 10

    @property
    def strictness_floor(self) -> int | None:
        """Positive strictness: every program at least the minimum SOC + 3 % per step."""
        k = self.prediction_strictness
        return min(self.max_soc_percent, self.min_soc_percent + 3 * k) if k > 0 else None

    def is_cheap(self, minute_of_day: int) -> bool:
        """True in the cheapest tariff's hours: the best time to charge from the grid."""
        return self.tariff_at(minute_of_day)[0] <= self.cheapest_price + 1e-9

    def tariff_dict(self) -> dict[str, Any]:
        return {
            "currency": self.tariff_currency,
            "tariffs": [
                {"name": t.name, "price_per_kwh": t.price, "windows": ("all day" if len(self.tariffs) == 1 else "all other times") if t.default else t.windows}
                for t in self.tariffs
            ],
            "cheapest": next((t.name for t in self.tariffs if t.price == self.cheapest_price), None),
            "single_price": self.single_price,
        }

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    def public_dict(self) -> dict[str, Any]:
        """Settings for the UI; the API key itself never leaves the add-on."""
        data = self.to_dict()
        data["claude_api_key_set"] = bool(data.pop("claude_api_key"))
        data["openai_api_key_set"] = bool(data.pop("openai_api_key"))
        data["claude_code_token_set"] = bool(data.pop("claude_code_token"))
        data["ha_token_set"] = bool(data.pop("ha_token"))
        return data


class SettingsError(ValueError):
    def __init__(self, errors: dict[str, str]) -> None:
        super().__init__("; ".join(f"{key}: {msg}" for key, msg in errors.items()))
        self.errors = errors


def parse_settings(raw: dict[str, Any], current: Options | None = None) -> Options:
    """Validates settings from the UI (or the legacy add-on options)."""
    errors: dict[str, str] = {}
    base = current or Options()

    def text(key: str) -> str:
        legacy = LEGACY_KEYS.get(key)
        if key not in raw and legacy in raw:
            value = raw[legacy]
        else:
            value = raw.get(key, getattr(base, key))
        return "" if value is None else str(value).strip()

    def integer(key: str, low: int, high: int) -> int:
        value = raw.get(key, getattr(base, key))
        try:
            number = int(value)
        except (TypeError, ValueError):
            errors[key] = "must be a whole number"
            return getattr(base, key)
        if not low <= number <= high:
            errors[key] = f"must be between {low} and {high}"
        return number

    def decimal(key: str, low: float, high: float) -> float:
        value = raw.get(key, getattr(base, key))
        try:
            number = round(float(str(value).replace(",", ".")), 3)
        except (TypeError, ValueError):
            errors[key] = "must be a number"
            return getattr(base, key)
        if not low <= number <= high:
            errors[key] = f"must be between {low:g} and {high:g}"
        return number

    def entity(key: str, value: str) -> str:
        if value and not ENTITY_RE.match(value):
            errors[key] = "must look like sensor.my_sensor (lowercase domain.object_id)"
        return value

    api_key = text("claude_api_key") if raw.get("claude_api_key") else base.claude_api_key
    openai_key = text("openai_api_key") if raw.get("openai_api_key") else base.openai_api_key
    bridge_token = text("claude_code_token") if raw.get("claude_code_token") else base.claude_code_token
    ha_token = text("ha_token") if raw.get("ha_token") else base.ha_token
    opts = Options(
        claude_api_key=api_key,
        claude_model=text("claude_model") or "claude-opus-5-5",
        claude_effort=text("claude_effort"),
        claude_code_url=text("claude_code_url").rstrip("/"),
        claude_code_token=bridge_token,
        openai_api_key=openai_key,
        ha_token=ha_token,
        ha_url=text("ha_url").rstrip("/"),
        openai_model=text("openai_model") or "gpt-5",
        openai_effort=text("openai_effort"),
        response_language=text("response_language") or "English",
        record_interval_minutes=integer("record_interval_minutes", 1, 60),
        history_days=integer("history_days", 1, 365),
        detail_days=integer("detail_days", 2, 365),
        extra_instructions=text("extra_instructions"),
        prediction_margin_percent=integer("prediction_margin_percent", 0, 100),
        min_soc_percent=integer("min_soc_percent", 0, 100),
        max_soc_percent=integer("max_soc_percent", 0, 100),
        apply_threshold_percent=integer("apply_threshold_percent", 0, 50),
        charge_all_soc_percent=integer("charge_all_soc_percent", 10, 100),
        solar_forecast_percent=integer("solar_forecast_percent", 1, 200),
        night_reserve_soc_percent=integer("night_reserve_soc_percent", 0, 100),
        outage_shift_hours=integer("outage_shift_hours", 0, 8),
        strict_outage_hours=integer("strict_outage_hours", 1, 24),
        strict_min_soc_percent=integer("strict_min_soc_percent", 0, 100),
        pv_room_percent=integer("pv_room_percent", 0, 50),
        prediction_strictness=integer("prediction_strictness", -10, 10),
        balance_time=text("balance_time") or "06:30",
        notify_quiet_from=text("notify_quiet_from")[:5],
        notify_quiet_to=text("notify_quiet_to")[:5],
        balance_soc_above=integer("balance_soc_above", 50, 99),
        battery_name=text("battery_name")[:40],
        notify_prefix=text("notify_prefix")[:40],
        outage_precharge_minutes=integer("outage_precharge_minutes", 5, 720),
        outage_precharge_soc_percent=integer("outage_precharge_soc_percent", 10, 100),
        grid_charge_percent_per_hour=integer("grid_charge_percent_per_hour", 1, 100),
        deye_hv_interval_seconds=integer("deye_hv_interval_seconds", 30, 3600),
        hv_balance_amps=decimal("hv_balance_amps", 0, 100),
        hv_balance_start_soc=integer("hv_balance_start_soc", 50, 100),
        hv_balance_restore_soc=integer("hv_balance_restore_soc", 10, 99),
        hv_balance_normal_amps=decimal("hv_balance_normal_amps", 0, 1000),
        ext_charger_start_below=integer("ext_charger_start_below", 1, 100),
        ext_charger_stop_at=integer("ext_charger_stop_at", 1, 100),
        ext_charger_grid_limit_kw=decimal("ext_charger_grid_limit_kw", 0.5, 1000),
        ext_charger_grid_resume_kw=decimal("ext_charger_grid_resume_kw", 0, 1000),
        ext_charger_grid_low_kw=decimal("ext_charger_grid_low_kw", 0, 1000),
        bms_delta_warn_mv=integer("bms_delta_warn_mv", 5, 500),
        bms_delta_alarm_mv=integer("bms_delta_alarm_mv", 5, 1000),
        bms_soc_drift_warn=integer("bms_soc_drift_warn", 1, 100),
        bms_soc_drift_alarm=integer("bms_soc_drift_alarm", 1, 100),
        bms_volt_drift_warn=decimal("bms_volt_drift_warn", 0.05, 50),
        bms_volt_drift_alarm=decimal("bms_volt_drift_alarm", 0.05, 100),
    )
    for key in ("hv_balance_current_entity", "hv_balance_soc_sensor"):
        setattr(opts, key, entity(key, text(key)))
    if opts.hv_balance_restore_soc >= opts.hv_balance_start_soc:
        errors["hv_balance_restore_soc"] = "must be below the start level"
    if opts.hv_balance_current_entity and opts.hv_balance_current_entity.split(".", 1)[0] not in (
            "number", "input_number", "select", "input_select"):
        errors["hv_balance_current_entity"] = "a number (or select) entity, e.g. the grid charge current"
    neg = raw.get("ext_charger_charge_negative", base.ext_charger_charge_negative)
    opts.ext_charger_charge_negative = neg if isinstance(neg, bool) else str(neg).lower() in ("1", "true", "on", "yes", "negative")
    if opts.ext_charger_grid_low_kw >= opts.ext_charger_grid_resume_kw:
        errors["ext_charger_grid_low_kw"] = "must be below the resume level"
    for key in ("ext_charger_switch", "ext_charger_power_sensor", "ext_charger_grid_sensor", "ext_charger_soc_sensor",
                "ext_charger_battery_power_sensor"):
        setattr(opts, key, entity(key, text(key)))
    if opts.ext_charger_stop_at <= opts.ext_charger_start_below:
        errors["ext_charger_stop_at"] = "must be above the start level"
    if opts.ext_charger_grid_resume_kw >= opts.ext_charger_grid_limit_kw:
        errors["ext_charger_grid_resume_kw"] = "must be below the grid limit"
    if opts.ext_charger_switch and opts.ext_charger_switch.split(".", 1)[0] not in ("switch", "input_boolean", "light", "fan"):
        errors["ext_charger_switch"] = "a switch (or input_boolean) entity"
    for warn, alarm in (("bms_delta_warn_mv", "bms_delta_alarm_mv"), ("bms_soc_drift_warn", "bms_soc_drift_alarm"),
                        ("bms_volt_drift_warn", "bms_volt_drift_alarm")):
        if getattr(opts, alarm) <= getattr(opts, warn):
            errors[alarm] = "red must be above yellow"
    if opts.ha_url and not re.match(r"^https?://[^\s/]+(:\d+)?(/.*)?$", opts.ha_url):
        errors["ha_url"] = "must look like http://homeassistant.local:8123"
    if opts.min_soc_percent > opts.max_soc_percent:
        errors["min_soc_percent"] = "must not be higher than the maximum SOC"
    for key in SENSOR_KEYS:
        setattr(opts, key, entity(key, text(key)))

    opts.program_time_marks = text("program_time_marks") or "start"
    if opts.program_time_marks not in ("end", "start"):
        errors["program_time_marks"] = "must be end or start"
    if not TIME_RE.match(opts.balance_time):
        errors["balance_time"] = "must be HH:MM (24-hour), e.g. 06:30"
    for key in ("notify_quiet_from", "notify_quiet_to"):
        if getattr(opts, key) and not TIME_RE.match(getattr(opts, key)):
            errors[key] = "must be HH:MM (24-hour), e.g. 22:00, or empty"
    if bool(opts.notify_quiet_from) != bool(opts.notify_quiet_to):
        errors["notify_quiet_to"] = "set both times, or leave both empty to turn quiet hours off"
    if opts.claude_effort not in EFFORTS:
        errors["claude_effort"] = "must be one of " + ", ".join(EFFORTS)
    if opts.claude_code_url and not re.match(r"^https?://[^\s/]+", opts.claude_code_url):
        errors["claude_code_url"] = "must start with http:// or https://, e.g. http://1016f397-claudecode:8800"
    if opts.openai_effort not in OPENAI_EFFORTS:
        errors["openai_effort"] = "must be one of " + ", ".join(OPENAI_EFFORTS)
    times = raw.get("analysis_times_list", base.analysis_times_list)
    if isinstance(times, str):
        times = times.replace(";", ",").split(",")
    times = [str(t).strip()[:5] for t in times or [] if str(t).strip()]
    times = [t if len(t) == 5 else t.zfill(5) for t in times]
    bad = [t for t in times if not TIME_RE.match(t)]
    if bad:
        errors["analysis_times_list"] = "times must be HH:MM (24-hour): " + ", ".join(bad)
    elif not 1 <= len(set(times)) <= 24:
        errors["analysis_times_list"] = "enter between 1 and 24 times"
    opts.analysis_times_list = sorted(set(times))

    def price(key: str) -> float:
        value = raw.get(key, getattr(base, key))
        try:
            number = float(str(value).replace(",", "."))
        except (TypeError, ValueError):
            errors[key] = "must be a number"
            return getattr(base, key)
        if number < 0:
            errors[key] = "must not be negative"
        return number

    opts.battery_capacity_kwh = price("battery_capacity_kwh")
    if opts.battery_capacity_kwh <= 0:
        errors["battery_capacity_kwh"] = "must be more than 0"
    opts.prediction_engine = text("prediction_engine") or "claude"
    if opts.prediction_engine not in ENGINES:
        errors["prediction_engine"] = "must be one of " + ", ".join(ENGINES)
    opts.local_llm_threads = integer("local_llm_threads", 0, 64)
    opts.tariff_currency = text("tariff_currency")[:8]
    items = raw.get("tariffs")
    if items is None and any(k in raw for k in ("tariff_peak_price", "tariff_offpeak_price", "tariff_offpeak_windows")):
        # Up to 0.4.5 there was one peak and one off-peak price.
        windows = raw.get("tariff_offpeak_windows") or ["23:00-07:00"]
        items = [
            {"name": "Off-peak", "price": raw.get("tariff_offpeak_price", 2.16), "windows": windows},
            {"name": "Peak", "price": raw.get("tariff_peak_price", 4.32), "windows": [], "default": True},
        ]
    if items is None:
        items = [asdict(t) for t in base.tariffs]
    opts.tariffs = []
    names: set[str] = set()

    def _windows_of(item: dict[str, Any]) -> list[Any]:
        raw_windows = item.get("windows") or []
        return raw_windows.replace(";", ",").split(",") if isinstance(raw_windows, str) else list(raw_windows)

    def _is_empty(item: dict[str, Any]) -> bool:  # a row added with + and never filled in
        return (
            not str(item.get("name") or "").strip()
            and not str(item.get("price") or "").strip()
            and not any(str(w).strip() for w in _windows_of(item))
        )

    rows = [item for item in (items[:MAX_TARIFFS] if isinstance(items, list) else []) if isinstance(item, dict)]
    # A single tariff is one price all day, whatever its windows say.
    single = sum(not _is_empty(item) for item in rows) == 1
    for index, item in enumerate(rows):
        if _is_empty(item):
            continue
        name = str(item.get("name") or "").strip()[:30]
        raw_windows = _windows_of(item)
        if not name:
            errors[f"tariffs.{index}.name"] = "give the tariff a name"
        elif name.lower() in names:
            errors[f"tariffs.{index}.name"] = "two tariffs have the same name"
        names.add(name.lower())
        try:
            tariff_price = float(str(item.get("price")).replace(",", "."))
            if tariff_price < 0:
                raise ValueError
        except (TypeError, ValueError):
            errors[f"tariffs.{index}.price"] = "enter a price per kWh"
            tariff_price = 0.0
        windows = []
        for window in (str(w).replace(" ", "").replace("–", "-") for w in raw_windows):
            if not window:
                continue
            parts = window.split("-")
            if len(parts) != 2 or not all(TIME_RE.match(p.zfill(5)) for p in parts):
                errors[f"tariffs.{index}.windows"] = f"'{window}' must look like 23:00-07:00"
                continue
            windows.append("-".join(p.zfill(5) for p in parts))
        is_default = bool(item.get("default")) or single
        if single:
            errors.pop(f"tariffs.{index}.windows", None)
        if not is_default and not windows and f"tariffs.{index}.windows" not in errors:
            errors[f"tariffs.{index}.windows"] = "add a time window, or mark it as “all other times”"
        opts.tariffs.append(Tariff(name=name, price=tariff_price, windows=[] if is_default else windows, default=is_default))
    defaults = [t for t in opts.tariffs if t.default]
    if not opts.tariffs:
        errors["tariffs"] = "add at least one tariff"
    elif len(opts.tariffs) == 1 and not defaults:
        opts.tariffs[0].default, opts.tariffs[0].windows = True, []
    elif len(defaults) != 1:
        errors["tariffs"] = "mark exactly one tariff as “all other times”"

    items = raw.get("appliances")
    if items is None:
        items = [asdict(a) for a in base.appliances]
    if not items and any(raw.get(key) for _, _, key, _ in LEGACY_APPLIANCES):
        items = [
            {"id": app_id, "name": name, "entity": raw[key], "temperature_dependent": temp}
            for app_id, name, key, temp in LEGACY_APPLIANCES
            if raw.get(key)
        ]
    opts.appliances = []
    taken: set[str] = set()
    for index, item in enumerate(items[:MAX_APPLIANCES] if isinstance(items, list) else []):
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "").strip()[:40]
        entity_id = entity(f"appliances.{index}.entity", str(item.get("entity") or "").strip())
        energy_id = entity(f"appliances.{index}.energy_entity", str(item.get("energy_entity") or "").strip())
        if not name and not entity_id and not energy_id:
            continue  # an empty row added with + and never filled in
        if not name:
            errors[f"appliances.{index}.name"] = "give the appliance a name"
        app_id = str(item.get("id") or "").strip()
        if not re.match(r"^[a-z][a-z0-9_]{0,40}$", app_id) or app_id in taken:
            app_id = appliance_id(name, taken)
        taken.add(app_id)
        opts.appliances.append(Appliance(
            id=app_id, name=name, entity=entity_id, temperature_dependent=bool(item.get("temperature_dependent")),
            energy_entity=energy_id, icon=str(item.get("icon") or "").strip()[:8],
        ))

    packs = raw.get("batteries")
    if packs is None:
        packs = [asdict(b) for b in base.batteries]
    packs = [p for p in packs if isinstance(p, dict)] if isinstance(packs, list) else []
    # 0.4.63 had one HV battery in its own settings (deye_hv_entity / deye_hv_packs).
    old_hv = str(raw.get("deye_hv_entity") or "").strip()
    if old_hv and not any(p.get("kind") == "hv" for p in packs):
        packs.append({"kind": "hv", "name": "HV battery", "prefix": "deye_hv", "entity": old_hv,
                      "packs": raw.get("deye_hv_packs") or 0})
    opts.batteries = []
    for index, item in enumerate(packs[:MAX_BATTERIES]):
        kind = str(item.get("kind") or "diy").strip().lower()
        if kind not in BATTERY_KINDS:
            kind = "diy"
        name = str(item.get("name") or "").strip()[:40]
        prefix = str(item.get("prefix") or "").strip().lower().removeprefix("sensor.").rstrip("_")
        if kind == "lv":
            given = item.get("entities") if isinstance(item.get("entities"), dict) else {}
            ents = {k: entity(f"batteries.{index}.entities.{k}", str(given.get(k) or "").strip()) for k in LV_ENTITIES}
            ents = {k: v for k, v in ents.items() if v}
            if not name and not ents:
                continue
            if not ents:
                errors[f"batteries.{index}.entities.soc"] = "pick at least one entity (SOC, voltage, …)"
            # An internal prefix keeps the battery's log and alarms apart from the others.
            prefix = prefix if BMS_PREFIX_RE.match(prefix) else f"lv{index + 1}"
            opts.batteries.append(BatteryBms(name=name or "Battery", prefix=prefix, kind="lv", entities=ents))
            continue
        if kind == "hv":
            hv_entity = entity(f"batteries.{index}.entity", str(item.get("entity") or "").strip())
            if not name and not hv_entity:
                continue
            if not hv_entity:
                errors[f"batteries.{index}.entity"] = "an entity of the Deye inverter's Solarman device"
            prefix = prefix or "deye_hv"
            if not BMS_PREFIX_RE.match(prefix):
                errors[f"batteries.{index}.prefix"] = "sensor prefix, e.g. deye_hv (letters, digits, _)"
            try:
                count = int(item.get("packs") or 0)
            except (TypeError, ValueError):
                count = -1
            count = count if 0 <= count <= 2 else 0  # stacks: one per BMS port (0 = as reported)
            opts.batteries.append(BatteryBms(name=name or "HV battery", prefix=prefix, kind="hv",
                                             entity=hv_entity, packs=count))
            continue
        if not name and not prefix:
            continue  # an empty row
        if not BMS_PREFIX_RE.match(prefix):
            errors[f"batteries.{index}.prefix"] = "the entity prefix, e.g. bms0 (letters, digits, _)"
        opts.batteries.append(BatteryBms(name=name or prefix, prefix=prefix))
    prefixes = [b.prefix for b in opts.batteries]
    for index, b in enumerate(opts.batteries):
        if prefixes.count(b.prefix) > 1:
            errors[f"batteries.{index}.prefix"] = f"{b.prefix} is used by another battery"
        elif b.kind != "hv" and any(h.kind == "hv" and re.fullmatch(re.escape(h.prefix) + r"\d+", b.prefix)
                                    for h in opts.batteries):
            errors[f"batteries.{index}.prefix"] = f"{b.prefix} is taken by the packs of an HV battery"

    services = raw.get("notify_services", base.notify_services) or []
    if isinstance(services, str):
        services = services.split(",")
    opts.notify_services = []
    for service in (str(x).strip() for x in services):
        if not service:
            continue
        service = service.removeprefix("notify.")
        if not re.match(r"^[a-z0-9_]+$", service):
            errors["notify_services"] = f"'{service}' is not a notify service name"
        opts.notify_services.append(service)
    for key in ("notify_predictions", "notify_soc_changes", "notify_errors", "notify_bms_alarms", "notify_bms_critical",
                "ext_charger_feature", "hv_balance_feature", "balance_feature"):
        value = raw.get(key, getattr(base, key))
        setattr(opts, key, value if isinstance(value, bool) else str(value).lower() in ("1", "true", "on", "yes"))

    weekend = raw.get("weekend_days", base.weekend_days) or []
    opts.weekend_days = [str(day).lower() for day in weekend if str(day).lower() in WEEKDAYS]

    programs = raw.get("deye_programs")
    if programs is None:
        programs = [asdict(p) for p in base.deye_programs]
    opts.deye_programs = []
    for index in range(DEYE_PROGRAM_COUNT):
        item = programs[index] if index < len(programs) and isinstance(programs[index], dict) else {}
        slot = index + 1
        time_entity = entity(f"deye_programs.{slot}.time_entity", str(item.get("time_entity") or "").strip())
        soc_entity = entity(f"deye_programs.{slot}.soc_entity", str(item.get("soc_entity") or "").strip())
        charge_entity = entity(
            f"deye_programs.{slot}.charge_entity", str(item.get("charge_entity") or "").strip()
        )
        opts.deye_programs.append(
            DeyeProgram(slot=slot, time_entity=time_entity, soc_entity=soc_entity, charge_entity=charge_entity)
        )

    if errors:
        raise SettingsError(errors)
    return opts


def load_settings() -> Options:
    """settings.json if saved from the UI; otherwise import the old add-on options once."""
    for path in (SETTINGS_PATH, OPTIONS_PATH):
        try:
            with open(path, encoding="utf-8") as fh:
                raw = json.load(fh)
        except (FileNotFoundError, json.JSONDecodeError):
            continue
        if not raw:
            continue
        for key, legacy in LEGACY_KEYS.items():
            if key not in raw and legacy in raw:
                raw[key] = raw[legacy]
        # 0.4.22: "Probable outages" is derived from the outage sensors; a sensor entered
        # there that is an emergency indicator moves to "Emergency outages".
        legacy_outages = str(raw.pop("outages_sensor", "") or "")
        if legacy_outages and not raw.get("emergency_outage_sensor") and "emergency" in legacy_outages:
            raw["emergency_outage_sensor"] = legacy_outages
        if int(raw.get("settings_version") or 1) < 2 and raw.get("program_time_marks") == "end":
            raw["program_time_marks"] = "start"
        try:
            return parse_settings(raw)
        except SettingsError:
            # Keep whatever is valid so the UI can show and fix the rest.
            return _lenient(raw)
    return parse_settings({})


def _lenient(raw: dict[str, Any]) -> Options:
    opts = Options()
    for item in fields(Options):
        if item.name in raw and item.name != "deye_programs":
            try:
                opts = parse_settings({item.name: raw[item.name]}, opts)
            except SettingsError:
                pass
    legacy = {key: raw[key] for _, _, key, _ in LEGACY_APPLIANCES if key in raw and "appliances" not in raw}
    legacy.update({
        key: raw[key]
        for key in ("tariff_peak_price", "tariff_offpeak_price", "tariff_offpeak_windows")
        if key in raw and "tariffs" not in raw
    })
    if legacy:
        try:
            opts = parse_settings(legacy, opts)
        except SettingsError:
            pass
    try:
        opts = parse_settings({"deye_programs": raw.get("deye_programs") or []}, opts)
    except SettingsError:
        opts = parse_settings({}, opts)
    return opts


def save_settings(opts: Options) -> None:
    os.makedirs(DATA_DIR, exist_ok=True)
    tmp = SETTINGS_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(opts.to_dict(), fh, indent=2, ensure_ascii=False)
    os.chmod(tmp, 0o600)
    os.replace(tmp, SETTINGS_PATH)
