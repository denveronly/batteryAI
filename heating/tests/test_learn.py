"""The learner on a small simulated house."""
import random
import sys
from datetime import timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from test_control import House  # noqa: E402
from test_engine import DAY, NIGHT  # noqa: E402
from config import validate  # noqa: E402
from engine import plan  # noqa: E402
from learn import Learner, estimate  # noqa: E402

REAL = {"climate.floor": 0.92, "switch.office": 1.4, "switch.kid": 0.4}


class Lab(House):
    """The load follows the devices; the floor is a thermostat that does not say whether it heats."""

    def __init__(self, **kw):
        super().__init__(DAY, kid=23, bed=23, office=23, out=8, soc=97, **kw)
        floor = {"entity": "climate.floor", "kind": "floor", "kw": 3, "set_night": 15, "set_day": 15}
        self.settings["rooms"][1]["devices"].append(floor)
        self.settings["control"].update(boiler=False, enabled=True)
        self.settings["rooms"][2]["occupied"] = True
        self.settings = validate(self.settings)
        self.states["climate.floor"] = {"state": "heat", "attributes": {"temperature": 15, "current_temperature": 22}}
        self.states["switch.office"]["state"] = "off"
        self.learner, self.noise, self.random, self.tests = Learner(), 0.05, random.Random(1), []
        self.states["sensor.returns"]["state"] = "unknown"

    def on(self, entity):
        a = self.states[entity]["attributes"]
        return a["temperature"] > a["current_temperature"] if entity == "climate.floor" else self.state(entity) == "on"

    def minute(self, count=1):
        for _ in range(count):
            load = 1.5 + sum(kw for e, kw in REAL.items() if self.on(e)) + self.random.uniform(-self.noise, self.noise)
            pump = float(self.states["sensor.hp"]["state"]) / 1000 if "sensor.hp" in self.states else 0
            self.set("sensor.load", (load + pump) * 1000)
            for item in self.states.values():
                item["last_updated"] = self.now.isoformat()
            result = plan(self.learner.applied(self.settings), self.states, self.now, self.memory)
            self.learner.observe(self.settings, self.states, self.now.timestamp(), result["grid"])
            test = self.learner.next_test(self.settings, result, self.states, self.now, self.controller.data["manual"])
            if test and (not self.tests or self.tests[-1] is not test):
                self.tests.append(test)
            orders, events = self.controller.step(self.settings, result, self.states, self.now.timestamp(), test)
            self.events += events
            for target in orders:
                for domain, service, data in target.calls:
                    item = self.states[data["entity_id"]]
                    if domain == "switch":
                        item["state"] = "on" if service == "turn_on" else "off"
                    elif service == "set_temperature":
                        item["attributes"]["temperature"] = data["temperature"]
                    elif service == "select_option":
                        item["state"] = data["option"]
            self.now += timedelta(minutes=1)
        return result


def test_unknown_devices_are_tested_and_measured():
    lab = Lab()
    lab.minute(180)
    found = {e: estimate(lab.learner.data["samples"].get(e, [])) for e in ("climate.floor", "switch.office")}
    for entity, value in found.items():
        assert value["sure"] and abs(value["kw"] - REAL[entity]) < 0.12, (entity, value)
    assert lab.states["climate.floor"]["attributes"]["temperature"] == 15 and lab.state("switch.office") == "off"
    assert not [e for e in lab.events if e["result"] == "изменено не HeatAI"]
    used = {d["entity"]: d["kw"] for r in lab.learner.applied(lab.settings)["rooms"] for d in r["devices"]}
    assert abs(used["climate.floor"] - 0.92) < 0.12
    before = len(lab.tests)
    lab.minute(120)
    assert len(lab.tests) == before  # known devices are left in peace


def test_one_device_at_a_time_and_a_daily_limit():
    lab = Lab()
    lab.noise = 30  # too restless to learn anything
    lab.minute(300)
    assert not lab.tests and not lab.learner.data["samples"].get("climate.floor")
    lab = Lab()
    lab.set("switch.office", "unavailable")
    REAL["climate.floor"], kept = 0.0, REAL["climate.floor"]  # a floor that never draws anything
    try:
        lab.minute(240)
    finally:
        REAL["climate.floor"] = kept
    assert len([t for t in lab.tests if t["entity"] == "climate.floor"]) == 4 and not lab.learner.data["samples"].get("climate.floor")


def test_no_tests_without_grid_or_spare_power_or_before_an_outage():
    for change in ({"binary_sensor.grid": "off"}, {"sensor.grid": 33000}, {"binary_sensor.emergency": "on"}):
        lab = Lab()
        for entity, state in change.items():
            lab.set(entity, state)
        lab.minute(60)
        assert not lab.tests, change
    lab = Lab()
    lab.states["sensor.next"] = {"state": (lab.now + timedelta(minutes=50)).isoformat(), "attributes": {}}
    lab.minute(40)
    assert not lab.tests


def test_no_tests_at_night():
    lab = Lab()
    lab.now = NIGHT
    lab.minute(60)
    assert not lab.tests


def test_a_test_ends_when_the_grid_is_lost():
    lab = Lab()
    while not lab.tests:
        lab.minute()
    entity = lab.tests[0]["entity"]
    assert lab.on(entity) or lab.minute() and lab.on(entity)
    lab.set("binary_sensor.grid", "off")
    lab.minute(5)  # not for a blink
    assert not lab.on(entity)


def test_a_stopped_addon_does_not_leave_a_tested_floor_on():
    lab = Lab()
    lab.set("switch.office", "unavailable")
    while not lab.tests or lab.tests[-1]["entity"] != "climate.floor":
        lab.minute()
    out = lab.controller.release(lab.settings, lab.states, lab.now.timestamp())
    assert ("climate.floor", "15°") in [(t.entity, t.wish) for t in out]


def test_control_off_means_no_tests_but_metered_devices_are_read():
    lab = Lab()
    lab.settings["control"]["enabled"] = False
    lab.settings["rooms"][0]["devices"][0]["power"] = "sensor.kidkw"
    lab.states["sensor.kidkw"] = {"state": "410", "attributes": {}}
    lab.set("switch.kid", "on")
    for _ in range(40):
        lab.learner.observe(lab.settings, lab.states, lab.now.timestamp(), "on")
        lab.now += timedelta(minutes=1)
    found = estimate(lab.learner.data["samples"]["switch.kid"])
    assert found["sure"] and found["kw"] == 0.41 and not lab.tests
