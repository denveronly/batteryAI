from datetime import timezone

import pytest

import fixture
import model
import price
from config import DEFAULTS, PROFILES, Invalid, checked

FD20 = PROFILES["fogo_fd20"]
LINE = model.sheet_line(FD20["sheet"])


@pytest.fixture
def hours():
    return model.hourly(fixture.stats())


def test_the_line_goes_through_the_data_sheet():
    for kw, l_h in FD20["sheet"]:
        assert model.litres(1, kw, LINE) == pytest.approx(l_h, abs=0.15)


def test_a_counter_that_goes_back_does_not_add_its_whole_value(hours):
    # 2.8 h -> 1.6 h and 16 -> 6 kWh; Home Assistant's own sum adds 1.6 h and 6 kWh there
    row = next(r for r in hours if r["run"] and r["kwh"] == 0 and r["fuel"][1] == 55.7)
    assert row["run"] == pytest.approx(1086 / 1515, abs=0.01)
    assert all(0 <= r["run"] <= 1.25 and r["kwh"] >= 0 for r in hours)


def test_steps_of_the_gauge_are_found_and_slosh_is_not(hours):
    edges = model.fuel_edges(hours)
    assert [(e["from"], e["to"]) for e in edges if e["kind"] == "refuel"] == [(19, 100), (83, 92), (65, 74), (46, 55), (56, 100)]
    drops = [e for e in edges if e["kind"] == "drop"]
    assert len(drops) == 13 and all(8 <= e["from"] - e["to"] <= 10 for e in drops)
    # the recorder's detailed history has this drop at that second
    assert min(abs(e["ts"] - 1711627693) for e in drops) < 300


def test_consumption_is_measured_only_between_drops_without_a_refuel(hours):
    found = model.calibrate(model.fuel_edges(hours), 140, LINE)
    assert [s["percent"] for s in found["stretches"]] == [37, 9, 18, 19]
    assert found["ratio"] == pytest.approx(1.31, abs=0.02)
    assert model.calibrate([], 140, LINE)["ratio"] is None


def test_the_tank_scales_the_result(hours):
    edges = model.fuel_edges(hours)
    assert model.calibrate(edges, 115, LINE)["ratio"] == pytest.approx(1.31 * 115 / 140, abs=0.02)


def test_fuel_between_steps_never_falls_below_the_next_step(hours):
    edges = model.fuel_edges(hours)
    now = model.fuel_now(100, edges, hours, 140, LINE, 1.31)
    assert 90 <= now["percent"] < 100
    more = hours + [{**hours[-1], "ts": hours[-1]["ts"] + 3600 * i, "run": 1.0, "kwh": 9.0} for i in range(1, 30)]
    assert model.fuel_now(100, edges, more, 140, LINE, 1.31)["percent"] == 90
    assert model.fuel_now(None, edges, hours, 140, LINE, 1) is None


def test_imbalance():
    found = model.imbalance([13, 12, 18])
    assert (found["phase"], found["higher"], found["percent"]) == (3, True, pytest.approx(25.6, abs=0.1))
    assert model.imbalance([1, 0, 2]) is None and model.imbalance([10, None, 9]) is None


def test_runs_with_a_load_drop_and_a_gap():
    rows = [(0, "Ready"), (100, "Prestart"), (110, "Loaded"), (700, "Cooling"), (720, "Loaded"), (800, "unavailable"), (801, "Loaded"),
            (900, "unavailable"), (1300, "Loaded"), (2000, "Cooling"), (2120, "Stop"), (2130, "Ready"), (3000, "Prestart"), (3010, "Loaded")]
    first, second = model.runs(rows, 3100)
    assert (first["start"], first["end"], first["ended"]) == (100, 2000, 2120)
    assert [(e["kind"], e["seconds"]) for e in first["events"]] == [("load_drop", 20), ("no_data", 400)]
    assert second["end"] is None


def test_samples_only_while_the_engine_turns():
    history = {"r": [(0, "0"), (120, "1515"), (300, "unavailable"), (420, "1510"), (600, "0")], "a": [(0, "0"), (130, "12")]}
    rows = model.resample(history, {"rpm": "r", "a1": "a"}, 0, 720)
    assert [r["ts"] for r in rows] == [120, 180, 240, 420, 480, 540]
    assert [r["a1"] for r in rows][:2] == [0, 12]


def test_days_and_their_cost(hours):
    days = model.by_day(hours, timezone.utc, LINE, 1.0, lambda day: 80.0)
    assert days[0]["day"] == "2024-04-03" and days[0]["run"] == pytest.approx(4.4, abs=0.05)
    assert sum(d["run"] for d in days) == pytest.approx(sum(r["run"] for r in hours), abs=0.3)
    assert days[0]["cost"] == pytest.approx(days[0]["litres"] * 80, abs=5)


def test_hour_cost_counts_only_what_is_known():
    cost = model.hour_cost(4.0, 8.0, 86.7, DEFAULTS)
    assert cost["total"] == cost["fuel"] == pytest.approx(346.8) and cost["service"] is None
    cost = model.hour_cost(4.0, 8.0, 86.7, {**DEFAULTS, "service_cost": 5000, "purchase_cost": 500000})
    assert cost["service"] == 20 and cost["wear"] == 50 and cost["per_kwh"] == pytest.approx(416.8 / 8)


def test_the_first_service_is_at_fifty_hours():
    assert model.service_due(46.4, DEFAULTS, FD20) == {"at": 50.0, "left": 3.6, "first": True}
    assert model.service_due(60, {**DEFAULTS, "last_service_h": 48.0}, FD20)["at"] == 298


def test_the_klo_price():
    page = ('<caption>Середні ціни на пальне на&nbsp;29.12.2026<br></caption><tr><td align="left">Бензин А-95</td><td><br></td><td align="right"><big>72,20</big></td></tr>'
            '<tr><td align="left">Дизельне паливо</td><td><br></td><td align="right"><big>86,70</big></td><td><small>0.00</small></td></tr>')
    assert price.parse(page) == (86.7, "2026-12-29")
    with pytest.raises(ValueError):
        price.parse(page.replace("Дизельне", "Інше"))


@pytest.mark.parametrize("bad", [{"tank_l": 1}, {"tank_l": "140"}, {"x": 1}, {"price_mode": "manual"}, {"entities": {"nope": "a"}}, {"tank_l": True}])
def test_bad_settings_are_refused(bad):
    with pytest.raises(Invalid):
        checked(bad, DEFAULTS)


def test_the_running_hour_is_added_from_the_live_counters():
    stats = fixture.stats()
    last = max(stats["hours"])
    live = {"hours": 47.0, "energy": 409.0, "fuel": 100.0, "rpm": 1515.0, "p": 9.0}
    rows = model.hourly(model.with_live(stats, live, last + 3600 + 1200))
    assert rows[-1]["ts"] == last + 3600 and rows[-1]["run"] == pytest.approx(0.7) and rows[-1]["kwh"] == 6
    assert model.with_live(stats, live, last + 60) is stats
    assert model.with_live(stats, {**live, "hours": None}, last + 3700) is stats


def test_from_full_to_full_the_poured_litres_are_the_consumption(hours):
    refuels = [e for e in model.fuel_edges(hours) if e["kind"] == "refuel"]
    poured = {e["ts"]: 20.0 for e in refuels[1:4]} | {refuels[4]["ts"]: 60.0}
    found = model.full_to_full(refuels, poured, LINE)
    assert (found["litres"], found["h"]) == (120, pytest.approx(30.3, abs=0.1)) and found["ratio"] == pytest.approx(1.06, abs=0.01)
    assert model.full_to_full(refuels, {refuels[4]["ts"]: 60.0}, LINE) is None
    assert model.tank_range(refuels[4], 60) == [113, 136] and model.tank_range(refuels[1], 12) is None
