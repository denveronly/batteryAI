import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parents[1] / "app"))
import history  # noqa: E402
from config import Invalid, Store, patched, validate  # noqa: E402
from engine import Memory, in_window, is_on, plan, watch_values  # noqa: E402

TZ = timezone(timedelta(hours=2))
NIGHT, DAY = datetime(2026, 1, 15, 1, 0, tzinfo=TZ), datetime(2026, 1, 15, 14, 0, tzinfo=TZ)


def room(name, priority, **extra):
    key = name.lower()
    return {"name": name, "priority": priority, "target": 22, "minimum": 18, "sensors": [f"sensor.{key}"],
            "thermostat": f"climate.{key}",
            "devices": [{"entity": f"switch.{key}", "kind": "heater", "kw": 2}], **extra}


def settings(**extra):
    return validate({
        "tariff": {"night": "23:30-07:30"},
        "grid": {"power": "sensor.grid", "status": "binary_sensor.grid", "soc": "sensor.soc", "limit_kw": 30, "margin_kw": 1},
        "ramp_min": 0,
        "outdoor": ["sensor.out"],
        "heat_pump": {"switch": "switch.hp", "power": "sensor.hp", "max_kw": 8, "outlet": "sensor.outlet", "setpoint": "number.hp"},
        "boiler": {"switches": ["switch.boiler"], "stages_kw": [8, 13]},
        "rooms": [room("Kid", 1), room("Bed", 2), room("Office", 3)], **extra})


def world(now, grid=10000, out=0, soc=90, up="on", **temps):
    values = {"sensor.grid": grid, "binary_sensor.grid": up, "sensor.soc": soc, "sensor.out": out, "switch.hp": "on",
              "sensor.hp": 6000, "sensor.outlet": 50, "number.hp": 52, "switch.boiler": "off"}
    for name in ("kid", "bed", "office"):
        values[f"sensor.{name}"] = temps.get(name, 23)
        values[f"switch.{name}"] = "off"
    states = {k: {"state": str(v), "attributes": {}, "last_updated": now.isoformat()} for k, v in values.items()}
    for name in ("kid", "bed", "office"):
        states[f"climate.{name}"] = {"state": "heat", "attributes": {"temperature": 20}, "last_updated": now.isoformat()}
    return states


def run(now, s=None, memory=None, **kw):
    return plan(s or settings(), world(now, **kw), now, memory or Memory())


def by_name(result):
    return {r["name"]: r for r in result["rooms"]}


def test_window_over_midnight():
    assert in_window("23:30-07:30", NIGHT) and not in_window("23:30-07:30", DAY)
    assert not in_window("23:30-07:30", NIGHT.replace(hour=7, minute=30))


def test_mild_weather_all_rooms_heat_and_boiler_stays_off():
    result = run(DAY, kid=20, bed=20, office=20)
    assert [r["thermostat"]["want"] for r in result["rooms"]] == [22, 22, 22]
    assert result["boiler"]["kw"] == 0
    assert not any(r["devices"][0]["want"] for r in result["rooms"])  # expensive tariff


def test_frost_serves_rooms_by_priority():
    rooms = by_name(run(NIGHT, out=-12, kid=20, bed=20, office=20))
    assert (rooms["Kid"]["thermostat"]["want"], rooms["Bed"]["thermostat"]["want"]) == (22, 22)
    assert rooms["Office"]["thermostat"]["want"] == 18


def test_room_below_minimum_jumps_the_queue_in_frost():
    rooms = by_name(run(DAY, settings(rooms_at_once=1), out=-12, kid=20, bed=20, office=15))
    assert rooms["Office"]["thermostat"]["want"] == 22
    assert rooms["Kid"]["thermostat"]["want"] == 18


def test_next_room_gets_heat_when_the_first_is_warm():
    rooms = by_name(run(NIGHT, settings(rooms_at_once=1), out=-12, kid=22.5, bed=20, office=20))
    assert rooms["Bed"]["thermostat"]["want"] == 22 and rooms["Office"]["thermostat"]["want"] == 18


def test_boiler_by_day_only_below_minimum():
    assert run(DAY, out=-12, kid=20)["boiler"]["kw"] == 0
    assert run(DAY, out=-12, kid=16)["boiler"]["kw"] == 0  # night only, unless allowed
    s = settings()
    s["boiler"]["by_day"] = True
    assert run(DAY, s, out=-12, kid=20)["boiler"]["kw"] == 0
    assert run(DAY, s, out=-12, kid=16)["boiler"]["kw"] == 13  # 29 - (10-6) - 8 = 17 kW free


def test_grid_limit_cuts_less_important_rooms_first():
    # 29 - (23.5-6) house - 8 pump = 3.5 kW free: one 2 kW heater and the spare for restarting
    rooms = by_name(run(NIGHT, grid=23500, kid=20, bed=20, office=20))
    assert [rooms[n]["devices"][0]["want"] for n in ("Kid", "Bed", "Office")] == [True, False, False]
    assert "лимит" in rooms["Bed"]["devices"][0]["reason"]


def test_plan_never_exceeds_the_limit_with_optional_loads():
    for grid in range(6000, 30000, 1500):
        result = run(NIGHT, grid=grid, out=-15, kid=15, bed=15, office=15)
        base = grid / 1000 - 6 + 8
        assert result["planned_kw"] <= max(29, base) + 1e-6


def test_missing_meter_is_not_zero():
    states = world(NIGHT, kid=15, out=-12)
    states["sensor.grid"]["state"] = "unavailable"
    result = plan(settings(), states, NIGHT, Memory())
    assert result["boiler"]["kw"] == 0 and not by_name(result)["Kid"]["devices"][0]["want"]


def test_phase_limit_blocks_only_the_loaded_phase():
    s = settings(rooms=[room("Kid", 1, devices=[{"entity": "switch.kid", "kw": 2, "phase": "a"}]),
                        room("Bed", 2, devices=[{"entity": "switch.bed", "kw": 2, "phase": "b"}])])
    s["grid"].update(phase_a="sensor.a", phase_b="sensor.b", phase_limit_kw=12)
    states = world(NIGHT, grid=18000, kid=20, bed=20)
    states["sensor.a"] = {"state": "11000", "attributes": {}}
    states["sensor.b"] = {"state": "4000", "attributes": {}}
    result = plan(s, states, NIGHT, Memory())
    assert result["phases"]["c"] == 3
    rooms = by_name(result)
    assert not rooms["Kid"]["devices"][0]["want"] and rooms["Bed"]["devices"][0]["want"]


@pytest.mark.parametrize("soc,want", [(90, "on"), (60, "eco"), (30, "off")])
def test_outage(soc, want):
    result = run(NIGHT, up="off", soc=soc, out=-12, kid=15)
    assert result["heat_pump"]["want"] == want
    assert result["boiler"]["kw"] == 0 and not any(d["want"] for r in result["rooms"] for d in r["devices"])


def test_room_without_fresh_temperature_is_left_alone():
    states = world(NIGHT)
    states["sensor.kid"]["last_updated"] = (NIGHT - timedelta(hours=12)).isoformat()
    kid = by_name(plan(settings(), states, NIGHT, Memory()))["Kid"]
    assert kid["temperature"] is None and kid["thermostat"]["want"] is None and not kid["devices"][0]["want"]


def test_hysteresis_and_minimum_time():
    memory, s = Memory(), settings()
    assert by_name(run(NIGHT, s, memory, kid=21.8))["Kid"]["demand"] is False
    assert by_name(run(NIGHT, s, memory, kid=21.5))["Kid"]["demand"] is True
    later = NIGHT + timedelta(minutes=1)
    kid = by_name(run(later, s, memory, kid=21.8))["Kid"]
    assert kid["demand"] and not kid["devices"][0]["want"]  # still needs heat, too soon to switch on
    assert by_name(run(NIGHT + timedelta(minutes=11), s, memory, kid=21.8))["Kid"]["devices"][0]["want"]


def test_unreachable_heat_pump_counts_as_shortage():
    states = world(NIGHT, kid=20)
    states["switch.hp"]["state"] = "unavailable"
    assert plan(settings(), states, NIGHT, Memory())["short"]


@pytest.mark.parametrize("bad", [
    {"tariff": {"night": "ночью"}}, {"rooms": [{"name": ""}]}, {"rooms": [{"name": "A"}, {"name": "A"}]},
    {"rooms": [{"name": "A", "target": 18, "minimum": 20}]}, {"grid": {"limit_kw": "много"}},
    {"rooms": [{"name": "A", "devices": [{"entity": "switch.x"}, {"entity": "switch.x"}]}]},
])
def test_bad_settings_are_refused(bad):
    with pytest.raises(Invalid):
        validate(bad)


def shared():
    """Two rooms on one thermostat that stands in Bed."""
    return settings(rooms=[room("Kid", 1, thermostat="climate.bed"), room("Bed", 2), room("Office", 3)])


def test_shared_thermostat_heats_for_the_cold_room():
    states = world(DAY, kid=20, bed=22.5)
    states["climate.bed"]["attributes"]["current_temperature"] = 22.5
    rooms = by_name(plan(shared(), states, DAY, Memory()))
    assert rooms["Kid"]["thermostat"]["want"] == rooms["Bed"]["thermostat"]["want"] == 23.5
    assert rooms["Kid"]["thermostat"]["shared"] == ["Bed"]


def test_shared_thermostat_counts_once_in_the_queue():
    rooms = by_name(run(NIGHT, settings(rooms=shared()["rooms"], rooms_at_once=2), out=-12, kid=20, bed=20, office=20))
    assert rooms["Office"]["thermostat"]["want"] == 22


def one(**device):
    return settings(rooms=[room("Kid", 1, devices=[{"entity": "switch.kid", "kw": 0.4, **device}])])


def test_own_thresholds_and_hours_replace_the_night_tariff():
    s, memory = one(on_below=21.2, off_above=23, window="18:00-08:00"), Memory()
    evening = DAY.replace(hour=19)
    want = lambda at, t: by_name(run(at, s, memory, kid=t))["Kid"]["devices"][0]["want"]  # noqa: E731
    assert want(evening, 21.2) and want(evening + timedelta(minutes=20), 22.5)
    assert not want(evening + timedelta(minutes=40), 23)
    assert want(evening + timedelta(minutes=60), 21)
    assert not want(DAY.replace(day=16, hour=8), 21)  # switched off when its hours end


def test_floor_setpoints_follow_the_weather():
    s = one(kind="floor", set_day=23, set_night=28, set_cold=34, cold_below=6)
    floor = lambda at, out, t=22: by_name(run(at, s, out=out, kid=t))["Kid"]["devices"][0]  # noqa: E731
    assert (floor(NIGHT, 8)["want"], floor(NIGHT, 8)["setpoint"], floor(NIGHT, 2)["setpoint"]) == (True, 28, 34)
    assert (floor(DAY, 2)["want"], floor(DAY, 2)["setpoint"]) == (False, 23)
    assert not floor(NIGHT, 2, 23.5)["want"]


def test_water_floor_runs_by_day_and_waits_in_frost():
    s = settings(rooms_at_once=1, rooms=[room("Kid", 1), room("Bed", 2, devices=[
        {"entity": "switch.bed", "kind": "water_floor", "kw": 0, "on_below": 21, "off_above": 23}])])
    assert by_name(run(DAY, s, kid=20, bed=20))["Bed"]["devices"][0]["want"]
    assert not by_name(run(DAY, s, out=-12, kid=20, bed=20))["Bed"]["devices"][0]["want"]


def test_heater_only_below_outdoor_temperature():
    s = one(outdoor_max=12)
    assert by_name(run(NIGHT, s, out=10, kid=20))["Kid"]["devices"][0]["want"]
    assert not by_name(run(NIGHT, s, out=14, kid=20))["Kid"]["devices"][0]["want"]


def test_boiler_helps_on_cold_nights():
    assert run(NIGHT, out=-2.1, kid=20)["boiler"]["kw"] == 8
    assert run(NIGHT, out=-2, kid=20)["boiler"]["kw"] == 0
    assert run(DAY, out=-4, kid=20)["boiler"]["kw"] == 0
    assert run(NIGHT, out=-4, kid=20, grid=26000)["boiler"]["kw"] == 0  # 29 - 20 - 8 pump = 1 kW free
    memory = Memory()
    assert run(NIGHT, None, memory, out=-2.1, kid=20)["boiler"]["kw"] == 8
    assert run(NIGHT, None, memory, out=-1.8, kid=20)["boiler"]["kw"] == 8  # no clicking around -2
    assert run(NIGHT, None, memory, out=-1.4, kid=20)["boiler"]["kw"] == 0


def test_unreachable_device_reserves_no_power():
    states = world(NIGHT, kid=15)
    states["switch.kid"]["state"] = "unavailable"
    device = by_name(plan(settings(), states, NIGHT, Memory()))["Kid"]["devices"][0]
    assert not device["want"] and "связи" in device["reason"]


def test_seed_file_is_imported_once(tmp_path):
    options, path = tmp_path / "options.json", tmp_path / "data" / "settings.json"
    path.parent.mkdir()
    path.write_text("{}")  # saved once by an earlier version, no rooms yet
    fill = lambda name: options.write_text(json.dumps({"import_settings": json.dumps({"rooms": [{"name": name}]})}))  # noqa: E731
    fill("Kid")
    assert Store(path, options).settings["rooms"][0]["name"] == "Kid"
    fill("Other")
    assert [r["name"] for r in Store(path, options).settings["rooms"]] == ["Kid"]


def test_only_a_lasting_lag_means_shortage():
    s, memory = settings(), Memory()
    def short(minutes, outlet):
        now = DAY + timedelta(minutes=minutes)
        states = world(now, kid=20)
        states["sensor.outlet"]["state"] = str(outlet)
        return plan(s, states, now, memory)["short"]
    assert not short(0, 38) and not short(59, 38) and short(61, 38)
    assert not short(70, 51) and not short(75, 38)


def test_running_water_floor_stays_on_between_its_thresholds():
    s = one(kind="water_floor", kw=0, on_below=24, off_above=26)
    states = world(DAY, kid=24.8)
    assert not by_name(plan(s, states, DAY, Memory()))["Kid"]["devices"][0]["want"]
    states["switch.kid"]["state"] = "on"
    assert by_name(plan(s, states, DAY, Memory()))["Kid"]["devices"][0]["want"]


def test_history_holds_states_and_joins_runs():
    base = NIGHT.timestamp()
    at = lambda m: (NIGHT + timedelta(minutes=m)).isoformat()  # noqa: E731
    row = lambda m, state, **attributes: {"state": state, "attributes": attributes, "last_updated": at(m)}  # noqa: E731
    rows = {
        "sensor.kid": [row(-60, "20"), row(360, "unavailable"), row(720, "22")],
        "switch.kid": [row(-10, "on"), row(60, "off"), row(61, "on"), row(120, "unavailable")],
        "climate.kid": [row(0, "heat", hvac_action="idle"), row(30, "heat", hvac_action="heating"), row(90, "heat", hvac_action="idle")],
        "binary_sensor.grid": [row(0, "on"), row(300, "off"), row(400, "on")],
    }
    result = history.build(one(), rows, base, base + 86400)
    kid = result["rooms"][0]
    values = [v for _, v in kid["points"]]
    assert values[0] == 20 and values[90] is None and values[-1] == 22
    assert kid["lanes"][0]["runs"] == [[base + 1800, base + 5400]]
    assert kid["lanes"][1]["runs"] == [[base, base + 7200]]  # a one-minute gap is one run
    assert result["outages"] == [[base + 18000, base + 24000]]


def test_own_climate_history(tmp_path):
    pytest.importorskip("aiohttp")
    from main import Log
    entity, ts, log = "climate.kid", int(NIGHT.timestamp()), Log(tmp_path / "h.db")
    state = lambda action: {entity: {"state": "heat", "attributes": {"hvac_action": action, "current_temperature": 20.5}}}  # noqa: E731
    for minute in range(0, 60):
        log.record_climate(ts + minute * 60, [entity], state("heating" if 10 <= minute < 40 else "idle"))
    log.record_climate(ts + 59 * 60, [entity], state("heating"))
    log = Log(tmp_path / "h.db")  # restarted two hours later
    log.record_climate(ts + 180 * 60, [entity], state("idle"))
    rows = log.climate_rows(entity, ts + 1200)
    assert history.runs(entity, rows, ts + 1200, ts + 86400) == [[ts + 1200, ts + 2400]]
    points = history.series(rows, ts, ts + 86400, "current_temperature")
    assert points[4][1] == 20.5 and points[20][1] is None and points[-1][1] == 20.5


def test_cooling_is_not_heating():
    mode = lambda state: is_on({"climate.ac": {"state": state, "attributes": {}}}, "climate.ac")  # noqa: E731
    assert mode("heat") and not mode("cool") and not mode("dry") and mode("unavailable") is None


# --- Outage, battery, presence

def house(**extra):
    """Kid is a primary room with a heater kept to the last; Office may be empty."""
    s = settings(rooms=[
        room("Kid", 1, primary=True, devices=[{"entity": "switch.kid", "kw": 0.4, "keep": True}]), room("Bed", 2),
        room("Office", 3, presence=True, occupied=False, devices=[{"entity": "switch.office", "kind": "floor", "kw": 1}])], **extra)
    s["battery"].update(power="sensor.bat", load="sensor.load", capacity_kwh=50, reserve=10)
    s["outage"].update(schedule="calendar.out", returns="sensor.returns", next="sensor.next", emergency="binary_sensor.emergency", late_hours=0)
    return s


def cut(soc, hours, memory=None, now=NIGHT, scheduled="on", emergency="off", **temps):
    states = world(now, up="off", soc=soc, **temps)
    states["sensor.load"] = {"state": "8000", "attributes": {}}  # 6 of them the heat pump
    states["sensor.returns"] = {"state": (now + timedelta(hours=hours)).isoformat()}
    states["calendar.out"], states["binary_sensor.emergency"] = {"state": scheduled}, {"state": emergency}
    if memory is None:  # the outage has lasted for a while
        memory = Memory()
        plan(house(), states, now - timedelta(minutes=11), memory)
    return plan(house(), states, now, memory)


def test_heating_is_cut_step_by_step_as_the_battery_must_last_longer():
    # 40 kWh above the reserve, 2 kW base, 0.4 kW kept heater, pump 5 / 3 / 2.1 / 0 kW
    assert [cut(90, h)["power"]["level"] for h in (4, 6, 7.5, 12)] == [0, 1, 2, 3]
    assert [cut(90, h)["heat_pump"]["want"] for h in (4, 6, 7.5, 12)] == ["on", "eco", "eco", "off"]
    assert [cut(s, 4)["power"]["level"] for s in (90, 60, 55, 20)] == [0, 1, 2, 3]


def test_cut_eases_only_with_a_clear_reserve():
    memory = Memory()
    assert cut(90, 6, memory)["power"]["level"] == 1
    assert cut(90, 4.5, memory)["power"]["level"] == 1  # would fit, but barely
    assert cut(90, 3, memory)["power"]["level"] == 0


def test_kept_heater_runs_to_the_last_and_the_rest_is_off():
    rooms = by_name(cut(40, 12, kid=20, bed=20, office=15))
    assert rooms["Kid"]["devices"][0]["want"] and not rooms["Bed"]["devices"][0]["want"]
    assert not rooms["Office"]["devices"][0]["want"]
    assert not by_name(cut(10, 12, kid=20))["Kid"]["devices"][0]["want"]


def test_schedule_is_not_trusted_in_emergency_or_off_schedule():
    assert cut(90, 1)["power"]["returns"]
    for result in (cut(90, 1, emergency="on"), cut(90, 1, scheduled="off"), cut(90, -1)):
        assert result["power"]["returns"] is None and result["power"]["need_h"] == 8


def charge(soc, battery, now=NIGHT, s=None, memory=None, off=(), next_h=None, **kw):
    states = world(now, soc=soc, **kw)
    if next_h is not None:
        states["sensor.next"] = {"state": (now + timedelta(hours=next_h)).isoformat(), "attributes": {}}
    states["sensor.bat"] = {"state": str(battery), "attributes": {}}
    for name in off:
        states[f"switch.{name}"]["state"] = "unavailable"
    return plan(s or house(), states, now, memory or Memory())


def test_boiler_helps_only_when_the_battery_will_not_be_full_in_time():
    # 25 kWh are missing at 6 kW: 4.2 h
    assert charge(50, 6000, out=8, kid=20)["boiler"]["kw"] == 0
    assert charge(50, 6000, out=8, kid=20, next_h=6)["boiler"]["kw"] == 0
    result = charge(50, 6000, out=8, kid=20, bed=20, office=20, next_h=3)
    assert result["boiler"]["kw"] == 13 and result["heat_pump"]["want"] == "eco"
    assert not by_name(result)["Bed"]["devices"][0]["want"]
    assert charge(50, 6000, out=8, kid=20, next_h=3, grid=20000)["boiler"]["kw"] == 0  # 29 - 14 - 8 = 7 kW free
    assert charge(50, 6000, now=DAY, out=8, kid=20, next_h=3)["boiler"]["kw"] == 13
    assert charge(50, 6000, out=8, kid=23, bed=23, office=23, next_h=3)["boiler"]["kw"] == 0  # nobody needs the heat
    memory = Memory()
    assert charge(50, 6000, out=8, kid=20, next_h=4, memory=memory)["power"]["late"]
    assert charge(50, 7000, out=8, kid=20, next_h=4, memory=memory)["power"]["late"]  # 3.6 h: faster thanks to the boiler
    assert charge(60, 8000, out=8, kid=20, next_h=4, memory=memory)["power"]["late"]  # 2.5 h, but this may be a wave
    later = NIGHT + timedelta(minutes=31)
    assert not charge(60, 8000, now=later, out=8, kid=20, next_h=4, memory=memory)["power"]["late"]


def test_waves_of_charging_do_not_switch_the_heating():
    memory, modes = Memory(), []
    for i in range(60):
        now = NIGHT + timedelta(minutes=i)
        result = charge(60, 9000 if i % 10 < 5 else 100, now=now, out=8, kid=20, next_h=2, memory=memory)
        modes.append((result["heat_pump"]["want"], result["power"]["charging"]))
    assert len(set(modes)) == 1
    assert not charge(97, 5000, now=now, out=8, kid=20, memory=memory)["power"]["charging"]  # full
    assert not charge(94, 5000, now=now, out=8, kid=20, memory=memory)["power"]["charging"]
    assert charge(90, 5000, now=now, out=8, kid=20, memory=memory)["power"]["charging"]


def test_a_blink_of_the_heat_pumps_network_switches_nothing_off():
    s, memory = settings(), Memory()
    def at(minutes, pump):
        now = NIGHT + timedelta(minutes=minutes)
        states = world(now, grid=27000, out=8, kid=20, bed=23, office=23)
        states["sensor.hp"]["state"], states["switch.hp"]["state"] = ("8000", "on") if pump else ("unavailable", "unavailable")
        states["switch.kid"]["state"] = "on"
        return plan(s, states, now, memory)
    before = by_name(at(0, True))["Kid"]["devices"][0]["want"]
    blink = at(1, False)
    assert before and by_name(blink)["Kid"]["devices"][0]["want"] and not blink["short"]
    assert at(7, False)["short"]  # really gone


def test_a_water_floor_is_not_stopped_by_the_grid_limit():
    s = settings()
    s["rooms"][0]["devices"][0].update(kind="water_floor", kw=0.06)  # only its pump
    floor = [d for d in by_name(run(NIGHT, s, grid=50000, kid=20))["Kid"]["devices"] if d["kind"] == "water_floor"][0]
    assert floor["want"], floor["reason"]


def test_boiler_may_need_both_reasons():
    s = house()
    s["boiler"]["need_both"] = True
    for out, hours, kw in ((-4, 3, 13), (-4, 6, 0), (8, 3, 0)):
        assert charge(50, 6000, s=s, out=out, kid=20, next_h=hours)["boiler"]["kw"] == kw, (out, hours)


def test_empty_room_is_warmed_only_on_a_good_night():
    good = charge(98, 0, out=8, office=19)
    assert good["good_night"] and by_name(good)["Office"]["goal"] == 22 and by_name(good)["Office"]["devices"][0]["want"]
    for other in (charge(98, 0, out=8, kid=20, office=19), charge(50, 6000, out=8, office=19), charge(98, 0, now=DAY, out=8, office=19)):
        office = by_name(other)["Office"]
        assert office["goal"] == 18 and not office["devices"][0]["want"]


def test_devices_come_on_one_at_a_time():
    s = settings(ramp_min=5)
    memory, on = Memory(), []
    for minute in range(0, 16, 5):
        rooms = run(NIGHT + timedelta(minutes=minute), s, memory, kid=20, bed=20, office=20)["rooms"]
        on.append(sum(r["devices"][0]["want"] for r in rooms))
    assert on == [1, 2, 3, 3]


def test_return_of_the_grid_brings_back_what_was_shed():
    s, memory = settings(ramp_min=5), Memory()
    for minute, up in ((0, "on"), (1, "off"), (4, "off")):
        states = world(NIGHT + timedelta(minutes=minute), up=up, bed=20)
        states["switch.bed"]["state"] = "on"
        plan(s, states, NIGHT + timedelta(minutes=minute), memory)
    assert memory.shed == {"switch.bed"}
    back = by_name(run(NIGHT + timedelta(minutes=60), s, memory, bed=20))["Bed"]["devices"][0]
    assert back["want"] and "вернули" in back["reason"] and not memory.shed


def test_banya_pulses():
    s = settings(banya={"pump": "switch.banya"})
    wants = lambda **kw: [run(NIGHT + timedelta(minutes=m), s, **kw)["banya"]["want"] for m in range(20)]  # noqa: E731
    assert sum(wants(out=-5)) == 5 and sum(wants(out=0)) == 0
    s["banya"]["occupied"] = True
    assert sum(wants(out=0)) == 5


def test_patch_changes_only_what_it_names(tmp_path):
    path, options = tmp_path / "settings.json", tmp_path / "options.json"
    store = Store(path)
    store.save({"grid": {"limit_kw": 36}, "rooms": [{"name": "Kid", "target": 23, "devices": [{"entity": "switch.a", "kw": 0.4}]}]})
    patch = {"patch": True, "battery": {"capacity_kwh": 40},
             "rooms": [{"name": "Kid", "primary": True, "devices": [{"entity": "switch.a", "keep": True}]}, {"name": "Gone"}]}
    options.write_text(json.dumps({"import_settings": json.dumps(patch)}))
    s = Store(path, options).settings
    kid = s["rooms"][0]
    assert (s["grid"]["limit_kw"], s["battery"]["capacity_kwh"], kid["target"], kid["primary"]) == (36, 40, 23, True)
    assert kid["devices"][0]["keep"] and kid["devices"][0]["kw"] == 0.4 and len(s["rooms"]) == 1
    s["battery"]["capacity_kwh"] = 41
    store.save(s)
    assert Store(path, options).settings["battery"]["capacity_kwh"] == 41  # applied once


def test_empty_settings_work():
    assert plan(validate({}), {}, NIGHT, Memory())["rooms"] == []


def test_views_are_checked_and_patched_by_title():
    from config import patched
    one = {"title": "Вода", "groups": [{"title": "Бак", "items": [{"entity": "sensor.tank"}, {"entity": ""}]}], "rules": [{"when": "23:05", "what": "греть"}]}
    s = validate({"views": [one, {"title": "Воздух", "place": "home"}]})
    assert [i["entity"] for i in s["views"][0]["groups"][0]["items"]] == ["sensor.tank"] and s["views"][1]["place"] == "home"
    s = validate(patched(s, {"views": [{"title": "Воздух", "note": "новое"}, {"title": "Баня"}]}))
    assert [(v["title"], v["note"]) for v in s["views"]] == [("Вода", ""), ("Воздух", "новое"), ("Баня", "")]
    with pytest.raises(Invalid):
        validate({"views": [{"title": "Вода", "groups": [{"items": [{"entity": "bad id"}]}]}]})


def test_view_history_tells_runs_from_curves():
    def row(ts, state):
        return {"state": state, "last_updated": datetime.fromtimestamp(ts, timezone.utc).isoformat()}
    rows = {"switch.ten": [row(0, "off"), row(3600, "on"), row(7200, "off")], "sensor.tank": [row(0, "50"), row(3600, "55")]}
    assert history.view({"entity": "switch.ten"}, rows, 0, 86400) == {"runs": [[3600, 7200]]}
    assert history.view({"entity": "sensor.tank"}, rows, 0, 86400)["points"][0][1] == 50


def test_a_silent_sensor_is_marked_and_later_not_used():
    memory, states = Memory(), world(NIGHT, kid=23.4)
    states["climate.kid"]["attributes"]["current_temperature"] = 20
    def look(hours):
        now = NIGHT + timedelta(hours=hours)
        for item in states.values():  # it reconnects with the old value: Home Assistant calls that an update
            item["last_updated"] = item["last_changed"] = now.isoformat()
        watch_values(settings(), states, now, memory.values)
        kid = next(r for r in plan(settings(), states, now, memory)["rooms"] if r["name"] == "Kid")
        return kid["temperature"], kid["note"]
    assert look(0) == (23.4, "") and look(3) == (23.4, "")
    assert look(8)[0] == 23.4 and "не меняется 8 ч" in look(8)[1]
    assert look(25) == (20.0, "по термостату")
    states["sensor.kid"]["state"] = "23.1"
    assert look(26) == (23.1, "")


def test_boiler_without_the_grid_is_not_shown_as_working():
    def row(ts, state):
        return {"state": state, "last_updated": datetime.fromtimestamp(ts, timezone.utc).isoformat()}
    rows = {"switch.boiler": [row(0, "on")], "binary_sensor.grid": [row(0, "on"), row(3600, "off"), row(7200, "on")]}
    s = settings()
    s["grid"]["status"] = "binary_sensor.grid"
    lane = next(x for x in history.build(s, rows, 0, 14400)["sources"] if x["kind"] == "boiler")
    assert lane["runs"] == [[0, 3600], [7200, 14400]]
    states = world(NIGHT, up="off")
    states["switch.boiler"]["state"] = "on"
    assert plan(settings(), states, NIGHT, Memory())["boiler"]["running"] is False


def test_english_names_and_buildings_survive_a_patch():
    from config import patched, validate
    s = validate({"english": {"Кухня": "Kitchen", "x": 5}, "views": [{"title": "Баня", "place": "building", "panel": "banya"}]})
    assert s["english"] == {"Кухня": "Kitchen"} and s["views"][0]["place"] == "building" and s["views"][0]["panel"] == "banya"
    s = validate(patched(s, {"english": {"Баня": "Banya"}}))
    assert s["english"] == {"Кухня": "Kitchen", "Баня": "Banya"}


def test_economy_is_never_counted_as_taking_more():
    s = house()
    s["heat_pump"].update(run_kw=3.7, eco_kw=4.3)  # measured on a mild and on a cold day
    states = world(NIGHT, up="off", soc=80)
    hours = plan(s, states, NIGHT, Memory())["power"]["hours_by_level"]
    assert hours == sorted(hours)


def test_only_known_icons_are_kept():
    s = house()
    s["rooms"][0]["icon"], s["rooms"][1]["icon"] = "lion", "<svg>"
    s = validate(s)
    assert [r["icon"] for r in s["rooms"][:2]] == ["lion", ""]


def test_a_floor_stopped_for_another_reason_goes_on_to_its_upper_threshold():
    s, memory = settings(min_switch_min=0), Memory()
    s["rooms"][0]["devices"][0].update(kind="water_floor", kw=0, on_below=20, off_above=24)
    def want(minutes, kid):
        return by_name(run(NIGHT + timedelta(minutes=minutes), s, memory, grid=5000, out=8, kid=kid))["Kid"]["devices"][0]["want"]
    assert want(0, 19.5) and want(1, 22)
    memory.on["switch.kid"] = False  # something else stopped it for a while
    assert want(2, 22)
    assert not want(3, 24.5) and not want(4, 22)


def test_a_water_floor_is_warmed_before_the_day_tariff():
    s = settings(min_switch_min=0)
    s["rooms"][0]["devices"][0].update(kind="water_floor", kw=0, on_below=20, off_above=24, warm_min=60, warm_below=10)
    def floor(hour, minute, **kw):
        return by_name(run(NIGHT.replace(hour=hour, minute=minute), s, **{"grid": 5000, "kid": 25, "bed": 23, "office": 23, "out": 2, **kw}))["Kid"]["devices"][0]
    assert floor(6, 30)["want"] and floor(7, 29)["want"] and "перед дневным" in floor(7, 0)["reason"]
    assert not floor(6, 29)["want"] and not floor(7, 30)["want"] and not floor(14, 0)["want"]
    assert not floor(7, 0, out=11)["want"] and not floor(7, 0, up="off")["want"] and not floor(7, 0, kid=28.5)["want"]
    s["rooms"][0]["devices"][0]["warm_min"] = None
    assert not floor(7, 0)["want"]


def test_a_water_floor_stops_when_the_collector_is_cold():
    s = settings(min_switch_min=0)
    s["rooms"][0]["devices"][0].update(kind="water_floor", kw=0, on_below=25, off_above=26)
    s["rooms"][0]["primary"] = True
    s["heat_pump"]["collector"] = "sensor.collector"
    memory = Memory()

    def floor(minute, collector, hp="off", up="off", on="on", soc=60):
        now = NIGHT + timedelta(minutes=minute)
        states = world(now, up=up, soc=soc, kid=22)
        for entity, value in {"switch.hp": hp, "switch.kid": on, "sensor.collector": collector}.items():
            states[entity] = {**states["switch.hp"], "state": str(value)}
        return by_name(plan(s, states, now, memory))["Kid"]["devices"][0]
    assert floor(0, 40)["want"] and floor(60, 31)["want"]     # still warm
    assert floor(61, 29)["want"] and floor(85, 28)["want"]    # cold, not for long
    assert floor(86, 28)["stop"] and "остыла" in floor(86, 28)["reason"]
    assert not floor(90, 31, on="off")["want"]                # a degree more does not start it again
    assert floor(100, 25, hp="on", up="on", on="off")["want"]  # with the heat pump it runs at once
    assert floor(101, 28)["want"] and floor(110, 33)["want"]
    assert floor(111, 28)["want"] and floor(130, 28)["want"]  # counted anew
    assert not floor(136, "unavailable")["want"]
    s["heat_pump"]["collector"] = ""
    assert floor(200, 20)["want"]                             # without the sensor as before


def test_an_air_conditioner_behind_the_inverter():
    def ac(control=True, **device):
        s = settings(rooms=[room("Kid", 1, primary=True, devices=[{"entity": "climate.ac", "kind": "ac", "kw": 1.5, "control": control, **device}])])
        s["battery"]["power"] = "sensor.flow"
        states = world(NIGHT, soc=50, kid=20)
        states["sensor.flow"] = {**states["sensor.hp"], "state": "5000"}
        states["climate.ac"] = {**states["switch.kid"], "state": "heat"}
        return plan(s, states, NIGHT, Memory())
    device = lambda result: result["rooms"][0]["devices"][0]  # noqa: E731
    assert device(ac())["want"] and not device(ac())["inverter"]
    assert not device(ac(inverter=True))["want"]  # the battery charges first
    ours, theirs = ac(), ac(control=False, inverter=True)
    assert device(theirs)["want"] and "только учитывает" in device(theirs)["reason"]
    assert theirs["planned_kw"] == ours["planned_kw"]


def test_a_patch_adds_a_device_that_says_what_it_is():
    s = settings()
    new = {"entity": "climate.ac", "kind": "ac", "kw": 1.2, "inverter": True, "backup": True}
    out = validate(patched(s, {"rooms": [{"name": "Kid", "devices": [new, {"entity": "switch.gone", "kw": 3}, {"entity": "switch.bed", "kind": "heater"}]}]}))
    assert [d["entity"] for d in out["rooms"][0]["devices"]] == ["switch.kid", "climate.ac"]
    assert out["rooms"][0]["devices"][1]["fan"] == "low" and out["rooms"][0]["devices"][1]["inverter"]


def test_a_heater_that_runs_to_the_last_goes_last_at_the_limit():
    def wants(keep, seconds, grid, on="on", memory=None):
        s = one(keep=keep, kw=1.2)  # the limit is 30, the margin 1
        memory = memory or Memory()
        for at in seconds:
            now = NIGHT + timedelta(seconds=at)
            states = world(now, grid=grid, kid=20)
            states["switch.kid"]["state"] = on
            device = plan(s, states, now, memory)["rooms"][0]["devices"][0]
        return device["want"]
    minutes = lambda n: range(0, n * 60 + 1, 60)  # noqa: E731
    assert not wants(False, minutes(1), 29500) and wants(True, minutes(20), 29500)  # within the margin
    assert wants(True, minutes(2), 31000) and not wants(True, minutes(4), 31000)    # really above it
    assert not wants(True, [0], 28500, on="off")  # it is not started into the margin


def test_electric_floors_wait_for_the_battery_the_main_rooms_less_than_the_others():
    s = house()
    s["rooms"][0]["devices"][0].update(kind="floor", kw=1, keep=False)
    s["ramp_min"], s["min_switch_min"] = 0, 0
    rest = [r["name"] for r in s["rooms"] if not r["primary"]]

    def on(soc, kid=20, memory=None, now=NIGHT, **kw):
        rooms = by_name(charge(soc, 6000, now=now, s=s, memory=memory, out=8, **{"kid": kid, "bed": 23 if s["rooms"][1]["primary"] else 20, "office": 20, **kw}))
        return rooms["Kid"]["devices"][0]["want"], rooms["Office"]["devices"][0]["want"]

    assert "Office" in rest
    for soc, kid, expected in ((69, 20, (False, False)), (70, 20, (False, False)), (71, 20, (True, False)), (84, 23, (False, False)), (86, 23, (False, True))):
        assert on(soc, kid) == expected, (soc, kid)
    memory = Memory()                      # no clicking at the threshold
    seen = [on(soc, memory=memory, now=NIGHT + timedelta(minutes=i))[0] for i, soc in enumerate((71, 70, 69, 68, 66, 69, 70, 71))]
    assert seen == [True, True, True, True, False, False, False, True]
    assert on(75, next_h=1) == (False, False)  # an outage is close: the battery first
    assert on(20, kid=15)[0]                   # below the minimum the battery does not matter
