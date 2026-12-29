import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / "app"))
from charger import Charger  # noqa: E402

RULES = {"min_a": 16, "max_a": 32, "mid_a": 20, "rise_a": 2, "low_v": 175, "spare_v": 5, "back_v": 3}


class Line:
    """A phase whose voltage sags with the car's current; one tick is 10 s."""
    def __init__(self, open_v=200.0, ohm=0.5, amps=16.0, base=10.0):
        self.open, self.ohm, self.amps, self.base = open_v, ohm, amps, base
        self.car, self.ts, self.charging, self.lost, self.squeezed, self.limit = Charger(), 1e6, True, False, False, 38.0
        self.lows, self.steps, self.why = [], 0, ""

    @property
    def volts(self):
        return self.open - (self.ohm * self.amps if self.charging else 0)

    def run(self, ticks=1):
        for _ in range(ticks):
            kw = self.amps * self.volts / 1000 if self.charging else 0.0
            order, self.why = self.car.step(RULES, self.amps, None if self.lost else self.volts, kw, self.base + kw, self.limit, self.squeezed, self.ts)
            if order is not None:
                self.steps += 1
                self.amps = order
            assert self.amps <= 32
            self.lows.append(self.volts)
            self.ts += 10
        return self.amps


def test_rises_slowly_to_the_maximum_on_a_good_phase():
    line = Line(open_v=225)
    assert line.run(18) <= 22
    assert line.run(200) == 32


def test_the_phase_stays_above_the_threshold():
    line = Line(open_v=195, ohm=0.5)
    line.run(400)
    assert 16 <= line.amps <= 24 and min(line.lows) > 180
    line.steps = 0
    line.run(360)
    assert line.steps <= 2  # an hour without hunting


def test_a_sag_of_the_city_grid_is_answered_at_once():
    line = Line(open_v=215, ohm=0.5)
    line.run(300)
    assert line.amps == 32
    line.open = 195               # 179 V at 32 A
    assert line.run(1) == 20
    line.run(400)                 # up again, but not so far that it would drop once more
    assert 20 < line.amps < 28 and min(line.lows[-400:]) > 180
    line.open = 189               # 20 A are too many as well
    assert line.run(4) == 16
    line.open = 170               # low without the car as well: the minimum, no pause
    assert line.run(3) == 16


def test_limit_heating_and_lost_meter():
    line = Line(open_v=225, base=30)
    line.run(300)
    assert 28 < line.amps + 30 and line.base + line.amps * line.volts / 1000 <= 38
    line.base = 33
    line.run(3)
    assert line.base + line.amps * line.volts / 1000 <= 38
    line = Line(open_v=225, amps=30)
    line.squeezed = True
    assert line.run(80) == 16
    line = Line(open_v=225, amps=30)
    line.run(2)
    line.lost = True
    assert line.run(5) == 16


def test_a_persons_current_is_not_exceeded_for_two_hours():
    line = Line(open_v=225, amps=20)
    line.run(20)
    line.amps = 18.0
    assert line.run(600) == 18
    line.open = 183               # but it still goes down when the phase is low
    assert line.run(5) == 16
    line.open = 225
    assert line.run(400) > 25


def test_a_car_that_does_not_charge_starts_from_the_minimum():
    line = Line(open_v=225, amps=32)
    line.charging = False
    assert line.run(2) == 16


def test_the_car_gives_way_when_its_phase_carries_more_than_the_breaker():
    car, amps, others = Charger(), 30.0, 38.0
    for tick in range(200):
        order, _ = car.step(RULES, amps, 200.0, 6.0, 20.0, 38.0, False, 1e6 + tick * 10, 7200, amps + others, 63.0)
        amps = order or amps
        assert tick < 1 or amps + others <= 63
    assert amps > 21


def test_a_slow_sag_is_answered_little_by_little_and_180_as_shown_drops_to_20():
    line = Line(open_v=206, ohm=0.65)
    line.run(300)
    assert line.amps == 32
    steps = []
    for _ in range(120):                      # 0.05 V every 10 s
        line.open -= 0.05
        steps.append(line.amps - line.run(1))
    assert max(steps) == 2 and min(line.lows[-120:]) > 180.5 and line.amps < 30
    car = Charger()
    assert car.step(RULES, 32.0, 180.4, 6.0, 20.0, 38.0, False, 1e6)[0] == 20


def test_the_lower_of_the_two_fresh_voltages_rules(tmp_path, monkeypatch):
    from datetime import datetime, timedelta, timezone
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    from main import _lowest
    now = datetime.now(timezone.utc)

    def at(phase, own, own_age=2):
        states = {"sensor.b": {"state": str(phase), "last_reported": now.isoformat()},
                  "sensor.car": {"state": str(own), "last_reported": (now - timedelta(seconds=own_age)).isoformat()}}
        return _lowest(states, ("sensor.b", "sensor.car"), now)

    assert at(183, 180) == 180 and at(178, 181) == 178
    assert at(183, 0) == 183 and at(183, "unavailable") == 183 and at(183, 170, 900) == 183  # idle, lost, old
    assert at("unavailable", 181) == 181 and at("unavailable", "unavailable") is None
