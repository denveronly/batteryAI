"""The charge before a scheduled outage: which programs it raises, and what comes back.

Run: python3 batteryai/tests/test_precharge.py (needs the packages in requirements.txt)."""
import asyncio
import os
import sys
import tempfile
import time
import types
from datetime import datetime, timezone
from pathlib import Path

os.environ["BATTERYAI_DATA"] = tempfile.mkdtemp()
sys.path.insert(0, str(Path(__file__).parent.parent / "app"))
import control  # noqa: E402
import main  # noqa: E402
import outage_plan  # noqa: E402
from config import DeyeProgram, Options, Tariff  # noqa: E402

TIMES = ["05:00", "07:30", "11:00", "15:00", "19:00", "23:25"]
TARIFFS = [Tariff("Peak", 4.5, default=True), Tariff("Night", 2.45, ["23:30-07:30"])]
PLAN = [98, 47, 89, 50, 47, 98]  # what AI auto-control had written


class FakeHA:
    def __init__(self, socs):
        self.values = {f"number.p{i}": str(v) for i, v in enumerate(socs, 1)}
        self.values.update({f"switch.c{i}": "on" for i in range(1, 7)})

    async def state(self, entity):
        return await self.fetch_state(entity) if entity in self.values else None

    async def fetch_state(self, entity):
        return {"state": self.values[entity], "attributes": {"min": 0, "max": 100, "step": 1}}

    async def call_service(self, domain, service, data):
        self.values[data["entity_id"]] = str(data["value"]) if "value" in data else service.removeprefix("turn_")

    @property
    def socs(self):
        return [int(float(self.values[f"number.p{i}"])) for i in range(1, 7)]


class Clock:
    """time.time() for main.py."""

    def __init__(self, hhmm):
        self.at(hhmm)

    def at(self, hhmm, day=27):
        h, m = map(int, hhmm.split(":"))
        self.now = datetime(2026, 12, day, h, m, tzinfo=timezone.utc).timestamp()

    def time(self):
        return self.now

    def __getattr__(self, name):
        return getattr(time, name)


def house(hhmm, soc, load_w=4400, smart=True, mode="auto", socs=PLAN):
    opts = Options()
    opts.deye_programs = [DeyeProgram(slot=i, time_entity="", soc_entity=f"number.p{i}", charge_entity=f"switch.c{i}")
                          for i in range(1, 7)]
    opts.tariffs = TARIFFS
    opts.min_soc_percent, opts.max_soc_percent = 35, 100
    opts.battery_capacity_kwh, opts.prediction_margin_percent, opts.prediction_strictness = 70, 0, 0
    opts.outage_minutes_sensor, opts.outage_duration_sensor = "sensor.minutes", "sensor.duration"
    opts.notify_services = []
    app = main.BatteryAI.__new__(main.BatteryAI)
    app.opts, app.tz, app.ha = opts, timezone.utc, FakeHA(socs)
    Path(control.STATE_PATH).unlink(missing_ok=True)
    app.control = control.load_state()
    app.control.update(mode=mode, precharge_smart=smart)
    app.last_snapshot = {"battery_soc": soc, "deye_programs": [{"slot": i, "time": t} for i, t in enumerate(TIMES, 1)]}
    app.outage_plan, app.emergency = None, False
    app._outage_lock = asyncio.Lock()
    clock = main.time = Clock(hhmm)
    app._profile = (clock.now + 86400, {(w, h): load_w for w in (0, 1) for h in range(24)})
    plan = {"deye_programs": [{"slot": i, "soc_percent": s, "grid_charge": True} for i, s in enumerate(PLAN, 1)]}
    app.db = types.SimpleNamespace(analyses=lambda n: [{"id": 1, "status": "ok", "result": plan}], add_actions=lambda *a: None)
    return app, clock


def check(app, minutes, hours):
    app.ha.values.update({"sensor.minutes": str(minutes), "sensor.duration": str(hours)})
    asyncio.run(app.check_outage())
    return app.ha.socs


def test_only_programs_before_the_outage():
    app, clock = house("10:30", soc=70)
    socs = check(app, 90, 7)  # 12:00-19:00
    target = app.control["precharge"]["soc"]
    assert 75 <= target <= 82, target
    assert socs == [98, target, 89, 50, 47, 98], socs  # P3 already holds more; P4-P6 keep the plan
    clock.at("15:00")
    check(app, 0, 7)
    assert app.control["mode"] == "charge_all"
    clock.at("19:01")  # over, although the sensor does not show the next outage yet
    assert check(app, 0, 7) == PLAN
    assert app.control["mode"] == "auto" and app.control["precharge"] is None


def test_short_night_outage_does_not_lower_the_night_program():
    app, _ = house("22:00", soc=36)
    socs = check(app, 90, 0.5)  # 23:30-00:00
    assert app.control["precharge"]["slots"] == [5, 6]
    assert socs == PLAN, socs


def test_late_grid_loss_covers_the_next_program():
    app, _ = house("13:20", soc=60)
    assert check(app, 90, 3)[3] >= app.control["precharge"]["soc"]  # 14:50, P4 from 15:00


def test_without_tariff_aware_every_program():
    app, _ = house("10:30", soc=84, smart=False)
    assert check(app, 90, 7) == [100] * 6


def test_advice_only_restores_the_values():
    app, clock = house("10:30", soc=60, mode="off", socs=[90, 40, 40, 40, 40, 90])
    assert check(app, 90, 5)[3:] == [40, 40, 90]
    clock.at("17:01")
    assert check(app, 0, 5) == [90, 40, 40, 40, 40, 90]
    assert app.control["mode"] == "off"


if __name__ == "__main__":
    for name, test in list(globals().items()):
        if name.startswith("test_"):
            test()
            print("ok", name)
