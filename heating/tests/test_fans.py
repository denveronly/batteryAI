"""Ventilation: the speed from the power, what a button may send, and the history."""
from datetime import datetime, timezone

import pytest
from test_engine import settings

import fans
from config import Invalid, validate

GREE = {"name": "Gree", "kind": "exchanger", "start": "switch.right", "speed": "switch.left", "meter": "sensor.w"}
LEO = {"name": "Leo", "kind": "recuperator", "switch": "switch.leo", "mode": "select.leo", "turbo": "button.leo", "turbo_active": "binary_sensor.leo"}
BATH = {"name": "Bath", "kind": "fan", "switch": "switch.bath"}


def house():
    s = settings()
    s["fans"], s["air"] = [GREE, LEO, BATH], [{"entity": "sensor.co2", "name": "CO2"}]
    return validate(s)


def world(watts="0", **states):
    return {"sensor.w": {"state": watts}, **{e: {"state": "off"} for e in ("switch.right", "switch.left", "switch.leo", "switch.bath")},
            "select.leo": {"state": "Standard"}, "button.leo": {"state": "unknown"}, **{k.replace("__", "."): {"state": v} for k, v in states.items()}}


def test_speed_from_power_does_not_jump_at_the_border():
    now, seen = 0, []
    for watts in (0, 180, 199, 201, 196, 194, 192, 210, 235, 224, 222, 0):
        now = fans.stage(watts, now)
        seen.append(now)
    assert seen == [0, 1, 1, 2, 2, 2, 1, 2, 3, 3, 2, 0]
    assert fans.stage(None, 2) is None


def test_the_start_button_is_pressed_only_when_it_does_what_is_asked():
    gree = house()["fans"][0]
    assert fans.command(gree, "on", world("0")) == ("switch", "turn_on", {"entity_id": "switch.right"})
    assert fans.command(gree, "off", world("180")) == ("switch", "turn_on", {"entity_id": "switch.right"})
    assert fans.command(gree, "speed", world("180"))[2] == {"entity_id": "switch.left"}
    for action, watts in (("on", "180"), ("off", "0"), ("speed", "0"), ("on", "unavailable"), ("reboot", "180")):
        with pytest.raises(ValueError):
            fans.command(gree, action, world(watts))
    with pytest.raises(ValueError):
        fans.command(gree, "on", world("0", switch__right="unavailable"))


def test_recuperator_and_fan_buttons():
    _, leo, bath = house()["fans"]
    assert fans.command(leo, "Pause", world()) == ("select", "select_option", {"entity_id": "select.leo", "option": "Pause"})
    assert fans.command(leo, "Turbo", world()) == ("button", "press", {"entity_id": "button.leo"})
    assert fans.command(bath, "on", world()) == ("switch", "turn_on", {"entity_id": "switch.bath"})
    with pytest.raises(ValueError):
        fans.command(bath, "Turbo", world())
    with pytest.raises(ValueError):
        fans.command(bath, "on", world(switch__bath="unavailable"))


def test_only_fitting_entities_are_accepted():
    with pytest.raises(Invalid):
        validate({"fans": [{**BATH, "switch": "lock.door"}]})
    with pytest.raises(Invalid):
        validate({"fans": [BATH, BATH]})


def test_history_by_speed_without_the_surge():
    at = lambda s: datetime.fromtimestamp(s, timezone.utc).isoformat()  # noqa: E731
    row = lambda s, state: {"state": state, "last_updated": at(s)}  # noqa: E731
    rows = {"sensor.w": [row(0, "0"), row(1000, "524"), row(1010, "180"), row(3000, "265"), row(3003, "210"), row(5000, "0")],
            "switch.bath": [row(0, "off"), row(2000, "on"), row(2600, "off")], "switch.leo": [row(0, "unavailable")]}
    out = fans.build(house(), rows, 0, 7200)
    gree, leo, bath = out["rooms"]
    assert [lane["runs"] for lane in gree["lanes"]] == [[[1000, 3000]], [[3000, 5000]], []]
    assert bath["lanes"][0]["runs"] == [[2000, 2600]]
    assert leo["lanes"][0]["gone"] and not leo["lanes"][1]["known"]
