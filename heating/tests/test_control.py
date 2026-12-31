"""A small house that obeys the commands: the plan and the controller together."""
import json
import sys
from datetime import timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from test_engine import DAY, NIGHT, house, world  # noqa: E402
from config import validate  # noqa: E402
from control import Controller  # noqa: E402
from engine import Memory, plan, watch_values  # noqa: E402


class House:
    def __init__(self, now=NIGHT, settings=None, big=False, **kw):
        s = settings or house()
        if big:  # not one of the small ceramic heaters that are left alone
            s["rooms"][0]["devices"][0]["kw"] = 1.2
        s["control"].update(enabled=True, boiler=True)
        s["heat_pump"]["mode"] = "select.hp"
        s["boiler"]["stage_switches"] = ["switch.stage1", "switch.stage2"]
        for r in s["rooms"]:
            for d in r["devices"]:
                d["control"] = True
        self.settings, self.now, self.memory, self.controller = s, now, Memory(), Controller()
        self.states = world(now, **kw)
        for entity, state in (("select.hp", "Boost"), ("switch.stage1", "off"), ("switch.stage2", "off"), ("sensor.bat", "0"),
                              ("sensor.load", "8000"), ("calendar.out", "on"), ("binary_sensor.emergency", "off"),
                              ("sensor.returns", (now + timedelta(hours=12)).isoformat())):
            self.states[entity] = {"state": state, "attributes": {}}
        self.sent, self.events, self.deaf = [], [], set()

    def set(self, entity, state):
        self.states[entity]["state"] = str(state)

    def minute(self, count=1):
        for _ in range(count):
            for item in self.states.values():
                item["last_updated"] = self.now.isoformat()
            result = plan(self.settings, self.states, self.now, self.memory)
            orders, events = self.controller.step(self.settings, result, self.states, self.now.timestamp())
            self.events += events
            for target in orders:
                for domain, service, data in target.calls:
                    self.sent.append((data["entity_id"], target.wish))
                    if data["entity_id"] in self.deaf:
                        continue
                    item = self.states[data["entity_id"]]
                    if domain == "switch":
                        item["state"] = "on" if service == "turn_on" else "off"
                    elif service == "select_option":
                        item["state"] = data["option"]
                    elif service == "set_temperature":
                        item["attributes"]["temperature"] = data["temperature"]
            self.now += timedelta(minutes=1)
        return result

    def state(self, entity):
        return self.states[entity]["state"]


def test_each_command_is_sent_once():
    h = House(kid=20, bed=23, office=19, out=8)
    h.minute(10)
    assert h.state("switch.kid") == "on" and h.sent.count(("switch.kid", "включить")) == 1
    assert ("climate.kid", "22°") in h.sent
    assert len(h.sent) == len(set(h.sent))
    assert any(e["result"] == "выполнено" for e in h.events)


def test_outage_stops_the_pump_and_the_return_restores_it():
    h = House(kid=20, out=2, soc=95)
    h.minute(3)
    h.set("binary_sensor.grid", "off")
    h.set("sensor.grid", "unavailable")
    h.minute(5)
    assert h.state("switch.hp") == "on" and h.state("select.hp") == "ECO"  # not stopped at once
    h.minute(11)
    assert h.state("switch.hp") == "off" and h.state("switch.kid") == "on"  # 12 h: the pump cannot last
    h.set("sensor.soc", 10)
    h.minute(2)
    assert h.state("switch.kid") == "off"  # the reserve
    h.set("binary_sensor.grid", "on")
    h.set("sensor.grid", 3000)
    h.set("sensor.soc", 97)
    h.minute(12)
    assert h.state("switch.hp") == "on" and h.state("select.hp") == "Boost" and h.state("switch.kid") == "on"
    assert h.sent.count(("switch.hp", "включить")) == 1


def test_a_kettle_or_a_slow_meter_does_not_switch_the_pump():
    h = House(kid=20, out=2, soc=71)
    h.minute(40)
    h.set("binary_sensor.grid", "off")
    h.set("sensor.returns", (h.now + timedelta(hours=5)).isoformat())
    for i in range(180):  # the house takes 1.5 kW and for 8 minutes of 20 a stove; the pump's meter is 3 minutes late
        pump = 3000 if h.state("switch.hp") == "on" else 0
        seen = [*(seen if i else []), pump][-4:]
        h.set("sensor.hp", seen[0])
        h.set("sensor.load", 1500 + pump + 400 * (h.state("switch.kid") == "on") + (5000 if i % 20 < 8 else 0))
        h.set("sensor.soc", 71 - i / 6)
        h.minute()
    turns = [wish for entity, wish in h.sent if entity == "switch.hp"]
    assert turns in ([], ["выключить"]), turns


def test_economy_returns_to_the_persons_own_mode():
    h = House(kid=22.5, bed=22.5, office=23, out=8)
    h.minute(2)
    assert h.state("select.hp") == "ECO"
    h.set("sensor.kid", 20)
    h.minute(2)
    assert h.state("select.hp") == "Boost"


def test_a_change_by_somebody_else_wins_for_a_while():
    h = House(kid=20, out=8)
    h.minute(3)
    h.set("switch.kid", "off")
    h.minute(100)
    assert h.state("switch.kid") == "off" and any(e["result"] == "изменено не HeatAI" for e in h.events)
    h.minute(30)
    assert h.state("switch.kid") == "on"


def test_no_command_to_a_missing_device_and_absence_is_not_a_manual_change():
    h = House(kid=20, out=8)
    h.minute(3)
    h.set("switch.kid", "unavailable")
    before = len(h.sent)
    h.minute(5)
    assert not [s for s in h.sent[before:] if s[0] == "switch.kid"]
    h.set("switch.kid", "off")
    h.minute(20)
    assert h.state("switch.kid") == "on"


def test_deaf_device_is_reported_and_not_flooded():
    h = House(kid=20, out=8)
    h.deaf.add("switch.kid")
    h.minute(30)
    assert 3 <= h.sent.count(("switch.kid", "включить")) <= 6
    assert any(e["result"] == "не отвечает" for e in h.events)


def test_boiler_stage_is_set_before_the_relay_and_everything_fits_the_limit():
    h = House(kid=20, bed=20, office=20, out=-10, grid=9000)
    h.minute(6)
    order = [e for e, w in h.sent if w == "включить" and e in ("switch.stage1", "switch.stage2", "switch.boiler")]
    assert order[-1] == "switch.boiler" and len(order) >= 2
    h.now = DAY
    h.minute(3)
    assert h.state("switch.boiler") == "off"


def test_boiler_does_not_flap_when_the_house_load_changes():
    h = House(kid=20, bed=20, out=2, grid=9000)
    h.settings["boiler"]["power"] = "sensor.boiler"
    h.states["sensor.boiler"] = {"state": "0", "attributes": {}}
    base = [3000, 9000, 15000, 5000]
    for i in range(60):
        kw = 8000 * (h.state("switch.boiler") == "on") * (h.state("switch.stage1") == "on") + 13000 * (h.state("switch.boiler") == "on") * (h.state("switch.stage2") == "on")
        h.set("sensor.boiler", kw)
        h.set("sensor.grid", 6000 + base[i % 4] + kw)
        h.minute()
        assert float(h.states["sensor.grid"]["state"]) <= 30000
    # The load jumps over the limit every four minutes: it goes off at once, but on at most every 15 minutes.
    assert h.sent.count(("switch.boiler", "включить")) <= 4


def test_off_thermostat_and_uncontrolled_things_stay_alone():
    s = house()
    h = House(settings=s, kid=20, bed=20, out=8)
    h.states["climate.kid"]["state"] = "off"
    s["rooms"][0]["devices"][0]["control"] = False
    s["control"]["heat_pump"] = False
    h.minute(5)
    assert not {e for e, _ in h.sent} & {"climate.kid", "switch.kid", "switch.hp", "select.hp"}


def test_nothing_is_set_above_the_ceiling():
    s = house()
    s["rooms"][0]["target"] = 35
    h = House(settings=s, kid=25, out=8)
    h.minute(3)
    assert h.states["climate.kid"]["attributes"]["temperature"] <= 27


def test_stopping_the_addon_switches_its_electric_heat_off():
    h = House(big=True, kid=20, out=8)
    h.minute(3)
    assert [t.entity for t in h.controller.release(h.settings, h.states, h.now.timestamp())] == ["switch.kid"]


def test_heat_pump_does_not_count_on_a_boiler_that_is_not_controlled():
    h = House(kid=20, out=8, soc=50)
    h.settings["control"]["boiler"] = False
    h.set("sensor.bat", 6)
    h.states["sensor.bat"]["attributes"] = {"unit_of_measurement": "kW"}
    result = h.minute(5)
    assert result["power"]["charging"] and result["boiler"]["kw"] == 0
    assert h.state("select.hp") == "Boost" and h.state("switch.boiler") == "off"


def test_boiler_may_click_its_stages_itself():
    h = House(kid=20, bed=20, out=-4, grid=9000)
    h.minute(4)
    assert h.state("switch.boiler") == "on" and h.state("switch.stage1") == "on"
    before = len(h.sent)
    for i in range(10):
        h.set("switch.stage1", "off" if i % 2 else "on")
        h.minute()
    assert not [s for s in h.sent[before:] if "stage" in s[0]]
    assert not [e for e in h.events if "Котёл" in e["what"] and e["result"] == "изменено не HeatAI"]


def test_switching_on_takes_over_what_already_runs():
    h = House(now=DAY, kid=23, bed=23, office=23, out=8)
    office = h.settings["rooms"][-1]
    office["devices"].append({"entity": "climate.ac", "kind": "ac", "kw": 1.5})
    h.settings = validate(h.settings)
    h.states["climate.ac"] = {"state": "heat", "attributes": {}}
    acs = ["climate.ac"]
    for entity in ("switch.kid", "switch.boiler", "switch.banya"):
        h.states.setdefault(entity, {"attributes": {}})["state"] = "on"
    h.settings["banya"]["pump"] = "switch.banya"
    h.settings["control"]["banya"] = True
    for entity in acs:
        h.set(entity, "heat")
    h.minute()
    for entity in ("switch.kid", "switch.banya", *acs):
        assert (entity, "выключить") in h.sent, entity
    assert h.state("switch.boiler") == "on"  # but the boiler goes only above the limit
    assert not h.controller.data["manual"]


def test_battery_shedding_without_schedule_goes_step_by_step():
    h = House(kid=20, bed=20, office=17, out=2, soc=95)
    h.settings["battery"].update(capacity_kwh=72, reserve=20)
    h.set("binary_sensor.grid", "off")
    h.set("sensor.grid", "unavailable")
    h.set("binary_sensor.emergency", "on")
    levels = []
    for soc in range(95, 15, -1):
        h.set("sensor.soc", soc)
        levels.append(h.minute(3)["power"]["level"])
        if soc == 25:
            assert h.state("switch.kid") == "on"  # a primary room's heater runs to the last
    assert levels == sorted(levels) and levels[-1] == 3
    assert h.state("switch.hp") == "off" and h.state("switch.kid") == "off"


def test_outage_does_not_raise_a_room_that_is_not_main():
    h = House(kid=20, bed=20, office=19, out=8, soc=95)
    next(r for r in h.settings["rooms"] if r["name"] == "Office")["occupied"] = True
    h.set("sensor.returns", (h.now + timedelta(hours=1)).isoformat())
    h.set("binary_sensor.grid", "off")
    h.set("sensor.grid", "unavailable")
    result = h.minute(3)
    assert result["power"]["level"] == 0
    rooms = {r["name"]: r for r in result["rooms"]}
    kid, office = rooms["Kid"]["thermostat"], rooms["Office"]["thermostat"]
    assert kid["want"] == rooms["Kid"]["goal"] and "не догреваем" in office["reason"]
    assert not [s for s in h.sent if s[0] == office["entity"]]


def test_restart_is_not_a_manual_change():
    h = House(big=True, kid=20, out=8)
    h.minute(3)
    for target in h.controller.release(h.settings, h.states, h.now.timestamp()):
        h.set(target.entity, "off")
    assert h.state("switch.kid") == "off"
    h.controller = Controller(h.controller.data)
    h.minute(2)
    assert h.state("switch.kid") == "on" and not h.controller.data["manual"]


def test_a_late_report_of_our_own_release_is_not_a_person():
    for seen_on in (True, False):  # the new start still sees "on", or its own order is answered by the old "off"
        h = House(big=True, kid=20, out=8)
        h.minute(3)
        assert [t.entity for t in h.controller.release(h.settings, h.states, h.now.timestamp())] == ["switch.kid"]
        h.controller = Controller(json.loads(json.dumps(h.controller.data)))
        if not seen_on:
            h.set("switch.kid", "off")
        h.minute()
        h.states["switch.kid"].update(state="off", last_changed=(h.now - timedelta(seconds=30)).isoformat())
        h.minute(2)
        assert h.state("switch.kid") == "on" and not h.controller.data["manual"], seen_on
        h.states["switch.kid"].update(state="off", last_changed=h.now.isoformat())  # and this is a person
        h.minute(2)
        assert h.state("switch.kid") == "off" and "switch.kid" in h.controller.data["manual"]


def test_pump_mode_chosen_by_a_person_during_an_update_stays():
    for minutes, stays in ((2, True), (30, False)):  # after a long stop it is nobody's choice
        h = House(kid=23, bed=25, office=23, out=8)  # everything is warm: economy
        h.minute(5)
        assert h.state("select.hp") == "ECO"
        h.controller = Controller(json.loads(json.dumps(h.controller.data)))
        h.set("select.hp", "Boost")
        h.now += timedelta(minutes=minutes)
        h.minute(1)
        assert ("select.hp" in h.controller.data["manual"]) == stays, minutes


def test_a_person_may_answer_within_the_first_minute():
    h = House(now=DAY, kid=23, bed=23, office=23, out=8)
    h.set("switch.kid", "on")
    h.minute()
    assert h.sent.count(("switch.kid", "выключить")) == 1
    h.states["switch.kid"].update(state="on", last_changed=(h.now - timedelta(seconds=30)).isoformat())
    h.minute(60)
    assert h.state("switch.kid") == "on" and h.sent.count(("switch.kid", "выключить")) == 1


def test_a_lost_command_is_still_repeated():
    h = House(now=DAY, kid=23, bed=23, office=23, out=8)
    h.states["switch.kid"].update(state="on", last_changed=(h.now - timedelta(hours=1)).isoformat())
    h.deaf.add("switch.kid")
    h.minute(5)
    assert h.sent.count(("switch.kid", "выключить")) >= 2


def test_kept_heater_runs_up_to_the_goal_without_the_grid():
    h = House(kid=21.8, bed=22, office=20, out=8, soc=90)  # the goal is 22
    h.set("switch.kid", "on")
    h.set("binary_sensor.grid", "off")
    h.set("sensor.grid", "unavailable")
    h.minute(5)
    assert h.state("switch.kid") == "on"
    h.set("sensor.kid", 22.1)
    h.minute(2)
    assert h.state("switch.kid") == "off"


def test_release_leaves_what_a_person_has_switched():
    h = House(big=True, kid=20, out=8)
    h.minute(3)
    assert "switch.kid" in [t.entity for t in h.controller.release(h.settings, h.states, h.now.timestamp())]
    h.controller.data["manual"]["switch.kid"] = h.now.timestamp() + 3600
    assert "switch.kid" not in [t.entity for t in h.controller.release(h.settings, h.states, h.now.timestamp())]


def test_a_late_grid_does_not_stop_the_pump_at_once():
    h = House(kid=20, out=2, soc=60)
    end = h.now + timedelta(minutes=10)
    h.set("sensor.returns", end.isoformat())
    h.set("binary_sensor.grid", "off")
    h.set("sensor.grid", "unavailable")
    h.minute(10)
    h.set("calendar.out", "off")  # the schedule is over and already shows the next outage
    h.set("sensor.returns", (end + timedelta(hours=11)).isoformat())
    result = h.minute(60)
    assert h.state("switch.hp") == "on" and result["power"]["why"] == "свет задерживается"
    result = h.minute(30)
    assert result["power"]["why"] == "отключение не по графику" and h.state("switch.hp") == "on"  # 60%: only economy
    h.set("sensor.soc", 39)
    h.minute(2)
    assert h.state("switch.hp") == "off"


def test_charging_gives_way_to_what_is_behind_the_inverter():
    def night(charge, total):
        h = House(kid=20, bed=23, office=23, out=8, soc=60, grid=total)
        h.states["sensor.hp"]["state"] = "50"
        h.settings["control"]["boiler"] = False
        h.settings["grid"].update(limit_kw=36, margin_kw=1.5)
        h.set("sensor.bat", charge)
        h.minute(30)
        return h
    h = night(15000, 28600)
    assert h.state("switch.kid") == "on" and h.sent.count(("switch.kid", "включить")) == 1
    assert night(500, 28600).state("switch.kid") == "off"   # hardly any charging to displace
    assert night(15000, 35500).state("switch.kid") == "off"  # already over the limit


def tank(now, temp, **kw):
    h = House(now=now, kid=23, bed=23, office=23, out=8, soc=kw.pop("soc", 97), **kw)
    h.settings["water"].update(ten="switch.ten", temp="sensor.tank", kw=1.8, max=65, night_below=60, pv="sensor.pv", inverter="sensor.inv")
    h.settings["control"]["water"] = True
    h.states["switch.ten"] = {"state": "off", "attributes": {}}
    for entity, value in (("sensor.tank", temp), ("sensor.pv", 0), ("sensor.inv", 1000)):
        h.states[entity] = {"state": str(value), "attributes": {}}
    return h


def test_hot_water_is_heated_at_night_to_the_goal():
    h = tank(NIGHT, 50)
    h.minute(3)
    assert h.state("switch.ten") == "on"
    h.set("sensor.tank", 64)
    h.minute(3)
    assert h.state("switch.ten") == "on"
    h.set("sensor.tank", 65)
    h.minute(3)
    assert h.state("switch.ten") == "off"
    h.set("sensor.tank", 61)
    h.minute(3)
    assert h.state("switch.ten") == "off" and h.sent.count(("switch.ten", "включить")) == 1


def test_hot_water_waits_for_grid_sensor_inverter_and_limit():
    for change in ({"binary_sensor.grid": "off"}, {"sensor.tank": "unavailable"}, {"sensor.inv": 5000}, {"sensor.grid": 35500}):
        h = tank(NIGHT, 40)
        for entity, state in change.items():
            h.set(entity, state)
        h.minute(5)
        assert h.state("switch.ten") == "off", change
    h = tank(NIGHT, 40)
    h.minute(3)
    h.set("binary_sensor.grid", "off")
    h.minute(5)  # not for a blink
    assert h.state("switch.ten") == "off"


def test_hot_water_by_day():
    h = tank(DAY, 50)
    h.minute(3)
    assert h.state("switch.ten") == "off"  # no sun
    h.set("sensor.pv", 6000)
    h.minute(3)
    assert h.state("switch.ten") == "on"
    evening = DAY.replace(hour=19)
    h = tank(evening, 42)
    h.minute(2)
    assert h.state("switch.ten") == "off"
    h.set("sensor.tank", 37)
    h.minute(2)
    h.set("sensor.tank", 44)
    h.minute(2)
    assert h.state("switch.ten") == "on"
    h.set("sensor.tank", 45)
    h.minute(2)
    assert h.state("switch.ten") == "off"


def test_hot_water_is_only_shown_until_it_is_handed_over():
    h = tank(NIGHT, 40)
    h.settings["control"]["water"] = False
    assert h.minute(5)["water"]["want"] and h.state("switch.ten") == "off"


def heated(minutes, outage, warms, big=False):
    """The kid's heater with a sensor that may be frozen; returns the minutes it was on in a row, at most."""
    h = House(big=big, kid=21, bed=23, office=23, out=8, soc=95)
    h.settings["battery"].update(capacity_kwh=500)
    h.states["climate.kid"]["attributes"]["current_temperature"] = 20
    if outage:
        h.set("binary_sensor.grid", "off")
        h.set("sensor.grid", "unavailable")
    longest = run = 0
    for i in range(minutes):
        if warms and i % 40 == 0:
            h.set("sensor.kid", 21 + (i // 40) % 2 / 10)
        watch_values(h.settings, h.states, h.now, h.memory.values)
        before = h.state("switch.kid")
        h.minute()
        if h.state("switch.kid") != before:
            h.states["switch.kid"]["last_changed"] = h.now.isoformat()
        run = run + 1 if h.state("switch.kid") == "on" else 0
        longest = max(longest, run)
    return h, longest


def test_heater_stops_when_the_sensor_is_frozen():
    for outage in (False, True):
        h, longest = heated(300, outage, warms=False)
        assert 60 <= longest <= 95 and h.state("switch.kid") == "off", (outage, longest)


def test_heater_takes_a_break_even_with_a_live_sensor():
    for outage in (False, True):
        h, longest = heated(330, outage, warms=True, big=True)
        assert 200 <= longest <= 245 and h.sent.count(("switch.kid", "включить")) == 2, (outage, longest)
        assert heated(330, outage, warms=True)[1] >= 325  # a small ceramic one needs no break


def test_pump_starts_again_although_the_first_command_is_lost():
    h = House(kid=20, out=2, soc=30)
    h.set("binary_sensor.grid", "off")
    h.set("calendar.out", "off")
    h.set("sensor.grid", "unavailable")
    h.minute(15)
    assert h.state("switch.hp") == "off"
    h.set("binary_sensor.grid", "on")
    h.set("sensor.grid", 3000)
    h.deaf.add("switch.hp")
    while ("switch.hp", "включить") not in h.sent:
        h.minute()
    h.set("switch.hp", "unavailable")  # its supply blinks just as the command arrives
    h.minute(2)
    h.set("switch.hp", "off")
    h.deaf.clear()
    h.minute(3)
    assert h.state("switch.hp") == "on" and not h.controller.data["manual"]


def test_pump_that_came_back_off_after_a_power_loss_is_started():
    h = House(kid=20, out=2)
    h.minute(5)
    h.set("switch.hp", "unavailable")
    h.minute(2)
    h.set("switch.hp", "off")
    h.minute(2)
    assert h.state("switch.hp") == "on"


def test_pump_switched_off_by_a_person_is_reported_not_started():
    h = House(kid=20, out=2)
    h.minute(5)
    h.set("switch.hp", "off")
    result = h.minute(200)
    assert h.state("switch.hp") == "off" and any("выключен не HeatAI" in w for w in result["warnings"])
    assert sum(e["result"] == "выключен вручную" for e in h.events) == 1


def test_unplanned_outage_does_not_stop_the_pump_with_a_full_battery():
    h = House(kid=20, out=2, soc=87)
    h.set("binary_sensor.grid", "off")
    h.set("calendar.out", "off")
    h.set("sensor.grid", "unavailable")
    for soc, running in ((87, "on"), (60, "on"), (39, "off")):
        h.set("sensor.soc", soc)
        h.minute(3)
        assert h.state("switch.hp") == running, soc


def test_a_running_boiler_is_not_counted_twice_and_floors_do_not_click():
    h = House(kid=20, bed=20, office=20, out=-4, soc=97)
    h.settings["grid"].update(limit_kw=36, margin_kw=1.5)
    h.states["sensor.hp"]["state"] = "0"
    for i in range(240):
        boiler = 6000 if h.state("switch.boiler") == "on" and i % 2 else 0  # its thermostat clicks
        h.set("sensor.grid", 12000 + boiler + 2000 * sum(h.state(e) == "on" for e in ("switch.kid", "switch.bed", "switch.office")) + (i % 3) * 900)
        h.minute()
    assert h.state("switch.boiler") == "on" and h.state("switch.kid") == "on"
    for entity in ("switch.kid", "switch.bed", "switch.office"):
        assert sum(e == entity for e, _ in h.sent) <= 2, entity


def test_what_the_limit_stopped_rests():
    h = House(kid=20, out=8, soc=97)
    h.settings["control"]["boiler"] = False
    h.settings["grid"].update(limit_kw=36, margin_kw=1.5)
    h.states["sensor.hp"]["state"] = "0"
    for i in range(120):
        h.set("sensor.grid", 24000 if i % 6 < 3 else 33000)
        h.minute()
    assert h.sent.count(("switch.kid", "включить")) <= 8


def test_control_is_off_by_default():
    assert validate({})["control"]["enabled"] is False


def test_a_heater_switched_on_by_hand_stays_on_although_the_plan_agreed_at_first():
    h = House(big=True, kid=21.9, bed=22, office=22, out=8, soc=90)  # the goal is 22: not cold enough to start by itself
    kid = h.settings["rooms"][0]["devices"][0]
    kid["keep"] = True
    h.set("binary_sensor.grid", "off")
    h.set("sensor.grid", "unavailable")
    h.minute(5)
    assert h.state("switch.kid") == "off"
    h.set("switch.kid", "on")
    h.minute(3)
    h.set("sensor.kid", 22.6)
    h.minute(60)
    assert h.state("switch.kid") == "on"
    h.minute(65)  # two hours are over
    assert h.state("switch.kid") == "off"


def test_an_outage_does_not_undo_what_a_person_did_with_a_heater_that_runs_to_the_last():
    for keep in (True, False):
        h = House(big=True, now=DAY, kid=23, bed=23, office=23, out=8, soc=90)
        h.settings["rooms"][0]["devices"][0]["keep"] = keep
        h.minute(3)
        h.set("switch.kid", "on")
        h.minute(3)
        h.set("binary_sensor.grid", "off")
        h.set("sensor.grid", "unavailable")
        h.minute(10)
        assert h.state("switch.kid") == ("on" if keep else "off")
    h = House(big=True, now=DAY, kid=23, bed=23, office=23, out=8, soc=90)
    h.settings["rooms"][0]["devices"][0]["keep"] = True
    h.minute(3)
    h.set("switch.kid", "on")
    h.set("binary_sensor.grid", "off")
    h.minute(3)
    h.set("sensor.soc", 5)  # nearly empty: off, whoever switched it on
    h.minute(3)
    assert h.state("switch.kid") == "off"


def test_our_own_switching_is_not_taken_for_a_person():
    h = House(kid=20, out=8)
    h.minute(30)
    h.set("sensor.kid", 23)
    h.minute(30)
    h.set("sensor.kid", 20)
    h.minute(30)
    assert not h.controller.data["manual"] and ("switch.kid", "выключить") in h.sent


def test_pump_switched_off_by_hand_in_an_outage_starts_when_the_grid_is_back():
    def grid(h, on):
        h.set("binary_sensor.grid", "on" if on else "off")
        h.set("sensor.grid", "10000" if on else "unavailable")

    for updated in (False, True):  # also when it was switched off before this version was installed
        h = House(kid=20, out=8, soc=90)
        h.minute(3)
        grid(h, False)
        h.minute(3)
        h.set("switch.hp", "off")
        h.minute(3)
        if updated:
            for key in ("pump_was", "pump_back"):
                h.controller.data["kept"].pop(key, None)
        h.controller = Controller(json.loads(json.dumps(h.controller.data)))
        h.minute(60)
        assert h.state("switch.hp") == "off"
        grid(h, True)
        h.minute(3)
        assert h.state("switch.hp") == "on"
        h.set("switch.hp", "off")  # with the grid: a person's choice, through an outage as well
        h.minute(5)
        grid(h, False)
        h.minute(5)
        grid(h, True)
        h.minute(20)
        assert h.state("switch.hp") == "off"


def test_a_blink_of_the_grid_switches_nothing_off():
    h = House(kid=20, out=8, soc=37)
    h.states["calendar.out"]["state"] = "off"

    def grid(on):
        h.set("binary_sensor.grid", "on" if on else "off")
        h.set("sensor.grid", "10000" if on else "0")

    h.set("switch.hp", "off")
    h.minute(5)
    h.set("switch.hp", "on")      # both by hand, the night the grid came back and blinked
    h.set("switch.boiler", "on")
    h.minute(3)
    for minutes in (2, 1, 3):
        before = {e: i["state"] for e, i in h.states.items() if e.startswith("switch.")}
        grid(False)
        h.minute(minutes)
        assert {e: i["state"] for e, i in h.states.items() if e.startswith("switch.")} == before
        grid(True)
        h.minute(2)
        assert h.state("switch.hp") == h.state("switch.boiler") == "on"
    grid(False)
    h.minute(5)
    assert h.state("switch.hp") == "off"        # a real outage with a low battery
    assert h.state("switch.boiler") == "on"     # not on the battery, and a person's choice
    grid(True)
    h.minute(6)
    assert h.state("switch.hp") == "on"


def test_an_outage_does_not_switch_the_boiler():
    h = House(kid=20, out=-6, soc=95)
    h.minute(15)
    assert h.state("switch.boiler") == "on"  # by HeatAI: night and cold
    h.sent.clear()
    h.set("binary_sensor.grid", "off")
    h.set("sensor.grid", "0")
    h.set("sensor.soc", 10)
    h.minute(40)
    assert h.state("switch.hp") == "off" and h.state("switch.boiler") == "on"
    h.set("binary_sensor.grid", "on")
    h.set("sensor.grid", "3000")
    h.minute(15)
    assert h.state("switch.boiler") == "on" and not [x for x in h.sent if x[0] in ("switch.boiler", "switch.stage1", "switch.stage2")]
    h.set("sensor.out", 5)
    h.minute(15)
    assert h.state("switch.boiler") == "off"  # with the grid its usual rules hold


def hand_boiler(**kw):
    h = House(**{"kid": 23, "bed": 23, "office": 23, "out": 5, "soc": 97, **kw})
    h.minute(5)
    h.set("switch.boiler", "on")
    h.minute(3)
    return h


def test_a_boiler_switched_on_by_hand_goes_off_only_above_the_limit():
    h = hand_boiler()
    h.minute(60 * 5)
    assert h.state("switch.boiler") == "on" and sum("вручную" in e["reason"] for e in h.events) == 1
    h.controller = Controller(json.loads(json.dumps(h.controller.data)))
    assert not [t for t in h.controller.release(h.settings, h.states, h.now.timestamp()) if t.entity == "switch.boiler"]
    h.minute(5)
    assert h.state("switch.boiler") == "on"
    h.set("sensor.grid", 31000)  # the limit is 30
    h.minute(1)
    h.set("sensor.grid", 29000)
    h.minute(5)
    assert h.state("switch.boiler") == "on"  # a peak
    h.set("sensor.grid", 31000)
    h.minute(3)
    assert h.state("switch.boiler") == "off"
    assert h.sent.count(("switch.boiler", "выключить")) == 1


def test_a_boiler_switched_off_by_hand_stays_off():
    h = hand_boiler(out=-6, kid=20)
    h.set("switch.boiler", "off")
    h.minute(30)
    assert h.state("switch.boiler") == "off"


def test_a_boiler_relay_that_comes_back_on_by_itself_is_not_a_persons():
    h = House(kid=23, bed=23, office=23, out=5, soc=97)
    h.minute(5)
    h.set("switch.boiler", "unavailable")
    h.minute(3)
    h.set("switch.boiler", "on")
    h.minute(5)
    assert h.state("switch.boiler") == "off"


def test_a_boiler_switched_on_while_control_was_off_is_a_persons():
    h = House(kid=23, bed=23, office=23, out=5, soc=97)
    h.set("switch.boiler", "on")
    h.minute(60 * 3)
    assert h.state("switch.boiler") == "on"
    h.set("switch.boiler", "off")
    h.minute(5)
    h.controller.pause()
    h.set("switch.boiler", "on")
    h.minute(60 * 3)
    assert h.state("switch.boiler") == "on"


def test_an_air_conditioner_heats_quietly_and_only_when_needed():
    s = house()
    s["rooms"][0]["devices"].append({"entity": "climate.ac", "kind": "ac", "kw": 1.5, "inverter": True, "backup": True, "window": "00:00-23:59"})
    h = House(settings=validate(s), kid=20, out=5, soc=97)
    h.states["climate.ac"] = {"state": "off", "attributes": {"fan_mode": "high", "fan_modes": ["auto", "low", "high"], "temperature": 22}}

    def minutes(count):
        for _ in range(count):
            h.minute()
            for entity, wish in h.sent:  # the world does not know these services
                if entity == "climate.ac":
                    h.states[entity]["state"] = {"обогрев": "heat", "выключить": "off"}.get(wish, h.states[entity]["state"])
                    if wish == "low":
                        h.states[entity]["attributes"]["fan_mode"] = "low"
            h.sent.clear()
    minutes(30)
    assert h.state("climate.ac") == "off"   # the heat pump copes
    h.set("sensor.out", -12)
    minutes(30)
    ac = h.states["climate.ac"]
    assert ac["state"] == "heat" and ac["attributes"]["fan_mode"] == "low"
    ac["attributes"]["fan_mode"] = "high"   # a person's choice holds
    minutes(10)
    assert ac["attributes"]["fan_mode"] == "high"
    h.set("binary_sensor.grid", "off")
    minutes(6)
    assert ac["state"] == "off"


def test_the_tank_waits_until_it_is_cool_and_the_battery_is_charged():
    h = tank(NIGHT, 57)
    h.settings["water"]["night_below"] = 45
    h.minute(5)
    assert h.state("switch.ten") == "off"      # enough for a shower
    h.set("sensor.tank", 45)
    h.set("sensor.soc", 40)
    h.settings["battery"]["power"] = "sensor.bat"
    h.set("sensor.bat", 6000)
    h.minute(5)
    assert h.state("switch.ten") == "off"      # the battery first
    h.now = NIGHT.replace(hour=5, minute=5)    # the last hours of the night tariff
    h.minute(5)
    assert h.state("switch.ten") == "on"
    h.set("sensor.tank", 57)
    h.minute(5)
    assert h.state("switch.ten") == "on"       # once started, up to the goal


def test_the_tank_is_never_overheated():
    h = tank(DAY, 60)
    h.minute(3)
    h.set("switch.ten", "on")                  # by hand
    h.minute(5)
    assert h.state("switch.ten") == "on"
    h.set("sensor.tank", 65)
    h.minute(2)
    assert h.state("switch.ten") == "off"
    for lost in (True, False):                 # no reading, or one that stands still
        h = tank(NIGHT, 40)
        h.minute(3)
        assert h.state("switch.ten") == "on"
        if lost:
            h.set("sensor.tank", "unavailable")
        else:
            for entity in ("switch.ten", "sensor.tank"):
                h.states[entity]["last_changed"] = (h.now - timedelta(hours=2, minutes=1)).isoformat()
        h.minute(2)
        assert h.state("switch.ten") == "off"
        h.states["switch.ten"]["last_changed"] = h.now.isoformat()
        h.minute(60)
        assert h.state("switch.ten") == "off"


def test_an_update_does_not_switch_the_heaters_off():
    from engine import resume
    h = House(kid=20, bed=23, office=23, out=8, soc=97)
    h.minute(30)
    assert h.state("switch.kid") == "on"
    h.set("sensor.kid", 21.9)  # within its hysteresis: a new start would switch it off
    assert not h.controller.release(h.settings, h.states, h.now.timestamp(), stopping=True)
    h.controller, h.memory, h.sent = Controller(json.loads(json.dumps(h.controller.data))), Memory(), []
    h.now += timedelta(minutes=2)
    resume(h.settings, h.memory, h.controller.data["kept"]["left"], h.now.timestamp())
    h.minute(20)
    assert h.state("switch.kid") == "on" and not [x for x in h.sent if x[0] == "switch.kid"]
    assert not h.controller.release(h.settings, h.states, h.now.timestamp())  # nor when control is switched off


def test_a_small_heater_is_left_alone_until_the_room_is_warm():
    h = House(kid=20, bed=23, office=23, out=8, soc=75)
    h.settings["rooms"][0]["devices"][0]["keep"] = False
    h.minute(3)
    assert h.state("switch.kid") == "on"
    h.set("sensor.grid", 31000)                 # above the limit
    h.minute(20)
    h.set("sensor.grid", 10000)
    h.now = DAY                                 # the day tariff
    h.minute(5)
    h.set("binary_sensor.grid", "off")
    h.set("sensor.grid", "unavailable")
    h.minute(20)
    assert h.state("switch.kid") == "on" and h.sent.count(("switch.kid", "выключить")) == 0
    h.set("sensor.soc", 9)                      # nearly empty
    h.minute(2)
    assert h.state("switch.kid") == "off"
    h = House(kid=20, bed=23, office=23, out=8, soc=97)
    h.minute(3)
    h.set("sensor.kid", 24.5)
    h.minute(15)
    assert h.state("switch.kid") == "off"       # warm
    h.set("switch.kid", "on")                   # by hand: also in a warm room, for as long as it takes
    h.minute(60 * 9)
    assert h.state("switch.kid") == "on"


def test_a_boiler_switched_on_again_within_a_minute_is_a_persons_too():
    h = hand_boiler()
    h.set("sensor.grid", 31000)
    while h.state("switch.boiler") == "on":
        h.minute()
    h.states["switch.boiler"] = {"state": "on", "last_changed": (h.now - timedelta(seconds=30)).isoformat(), "attributes": {}}  # the "off" was never seen
    h.set("sensor.grid", 27000)
    h.minute(60 * 6)
    assert h.state("switch.boiler") == "on"
