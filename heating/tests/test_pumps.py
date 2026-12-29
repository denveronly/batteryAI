import sys
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).parents[1] / "app"))
import pumps  # noqa: E402
from config import validate  # noqa: E402

RULES = validate({"pumps": {"circulation": "switch.circ", "motion": "binary_sensor.bath", "tank": "switch.tank"}})["pumps"]


class Tank:
    def __init__(self, start, temp=60.0):
        self.now = datetime.fromisoformat(start).replace(tzinfo=ZoneInfo("Europe/Kyiv"))
        self.temp, self.states, self.data, self.sent = temp, {}, {}, []
        self.set("switch.circ", "off"), self.set("switch.tank", "off"), self.set("binary_sensor.bath", "off")

    def set(self, entity, state):
        self.states[entity] = {"entity_id": entity, "state": state, "attributes": {}}

    def run(self, minutes):
        for _ in range(minutes):
            orders, self.report = pumps.step(RULES, self.temp, self.states, self.now, self.data)
            for o in orders:
                self.sent.append((self.now.strftime("%H:%M"), o["entity"], o["on"]))
                self.set(o["entity"], "on" if o["on"] else "off")
            self.now += timedelta(minutes=1)


def test_recirculation_by_the_clock():
    t = Tank("2026-12-30T06:00")
    t.run(24 * 60)
    assert t.sent == [("07:30", "switch.circ", True), ("08:30", "switch.circ", False), ("20:00", "switch.circ", True), ("21:30", "switch.circ", False)]


def test_motion_only_within_its_hours_and_longer_at_the_weekend():
    for day, clock, on in (("2026-12-30", "07:05", True), ("2026-12-30", "10:00", False), ("2027-01-02", "10:00", True), ("2027-01-02", "02:00", False)):
        t = Tank(f"{day}T{clock}")
        t.set("binary_sensor.bath", "on")
        t.run(1)
        t.set("binary_sensor.bath", "off")
        t.run(15)
        assert [s[2] for s in t.sent] == ([True, False] if on else []), (day, clock)


def test_a_person_wins_until_the_next_change():
    t = Tank("2026-12-30T07:25")
    t.run(10)
    t.set("switch.circ", "off")
    t.run(30)
    assert t.states["switch.circ"]["state"] == "off"
    t = Tank("2026-12-30T12:00")
    t.set("switch.circ", "on"), t.set("switch.tank", "on")
    t.run(60)
    assert not t.sent


def test_the_tank_pump():
    t = Tank("2026-12-30T12:00", temp=79)
    t.run(5)
    t.temp = 72
    t.run(60)
    assert t.sent == [("12:00", "switch.tank", True), ("12:40", "switch.tank", False)]
    t = Tank("2026-12-30T17:50", temp=76)
    t.run(120)
    assert [s for s in t.sent if "tank" in s[1]] == [("18:00", "switch.tank", True), ("18:40", "switch.tank", False)]
    t = Tank("2026-12-30T12:00", temp=60)  # filling the tank
    t.set("switch.tank", "on")
    t.run(5)
    t.temp = 67
    t.run(5)
    assert t.sent == [("12:05", "switch.tank", False)]


def test_a_restart_in_the_middle_still_ends_the_run_and_a_lost_pump_is_not_spammed():
    import json
    t = Tank("2026-12-30T07:25")
    t.run(10)
    t.data, t.now = json.loads(json.dumps(t.data)), t.now + timedelta(minutes=90)
    t.run(2)
    assert t.sent[-1][1:] == ("switch.circ", False)
    t = Tank("2026-12-30T07:25")
    t.set("switch.circ", "unavailable")
    t.run(20)
    assert not t.sent
    t.set("switch.circ", "off")
    t.run(2)
    assert len(t.sent) == 1
