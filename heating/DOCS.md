# HeatAI

Plans and runs the heating of the whole house. Until the switch at the top of the panel is turned on, it
only shows its plan and switches nothing. What it may control is chosen in Settings and per device.

A command is sent only when a device is not as planned, logged, and checked a minute later. If anyone else
changes a device, HeatAI leaves it alone for two hours, so overheat protection in other automations wins.
Thermostats that are off or in eco, and air conditioners that cool, are not touched. When the add-on stops
or is updated, the heaters in the rooms stay on. Small heaters (up to 1 kW) are left alone: one that is on heats until
the room is warm, one switched on by hand is never switched off, and only an outage with a nearly empty battery stops them.

The panel is in English; EN | RU at the top switches the language in this browser. Room names and notes are shown in
English when the settings have them under `english`, for example `{"Кухня": "Kitchen"}`. Settings, Look changes between Glass and Classic, also in this browser only.

## Ventilation

`fans` in the settings lists the units shown on the screen with `"panel": "fans"`. Nothing runs by time or by CO2: only
the buttons switch. A heat exchanger is driven by two relays that emulate its own buttons, and the same button starts and
stops it, so its power is read right before every press and the press is refused when it would do the opposite.

## Rules, most important first

1. **Outage.** Electric floors, air conditioners and the boiler are off. Heating is cut in steps: normal, heat pump in
   economy, economy with only the primary rooms, heat pump off. The step is the mildest one with which the battery
   lasts 10% longer than the outage; it eases only with a clear reserve. In an emergency or unscheduled outage the
   return time is unknown: the battery then has to last `unknown_hours`, and the SOC thresholds apply too. Heaters
   marked "to the last" run until the reserve. Afterwards devices come back one by one.
2. **Grid limit.** Total import (and each phase, if set) stays below the limit minus the margin.
   Everything else in the house, battery charging and car charging included, is already in the meter
   reading. Rooms are served in order, so the least important ones lose power first. If the meter is
   unavailable, nothing new is switched on. The heat pump is never cut for the limit.
3. **Minimums.** A room below its minimum goes first and may use any source at any tariff.
4. **Priority.** When it is colder than the frost threshold, the flow lags behind its setpoint or the
   heat pump is unreachable, only a few thermostats heat at a time, in order of priority. The others
   are held at their minimum.
5. **Price.** Electric heat for comfort runs in the night tariff, or in a device's own hours.

The electric boiler joins at night when it is colder than -2, and in any tariff when the battery will not be full before the next outage. It bypasses the
inverter, so while the battery charges it replaces electric floors and the heat pump goes to economy.

Rooms that are not primary get electric comfort heat only when the primary rooms are warm and the battery is
charged. A room marked empty is held at its minimum and is warmed to its goal only on such a night.

The bathhouse pump runs in pulses in frost, or whenever people are there.

A thermostat may be shared by rooms: it heats while any of them needs it. If it stands in the warmer
room, its setpoint is raised, by at most 2 degrees.

## Setup

Open the panel, Settings. Add rooms, or load a settings file. A click on a room on Home shows its temperatures only;
names, entities, powers and hours are in Settings.
The add-on option `import_settings` may hold the same JSON; it is used only while there are no rooms. Settings are in `/data/settings.json`
and are part of Home Assistant backups. Decision changes are kept for 30 days in the log.

## More screens

`views` in the settings adds screens that only show and switch nothing, as a tab or below the rooms:

```json
{"views": [{"title": "Hot water", "place": "tab", "note": "", "rules": [{"when": "23:05", "what": "…"}],
  "groups": [{"title": "Tank", "items": [{"entity": "sensor.tank", "name": "Tank"}]}]}]}
```

`place` is `tab`, `home` or `building`, `icon` one of those a room may have. A patch changes the named keys of a screen with the same title and keeps the rest.

## Learning the power of devices

The power of each device is needed to stay below the grid limit and to estimate the battery. A device with a
meter is read. For the others HeatAI takes the step of the house load when only that device is switched. What
stays unknown is tested for 7 minutes, with the grid on, 3 kW to spare and no outage within an hour, at most
4 times a day. The heat pump and the boiler are never tested. The panel shows each value and how sure it is.
Turn the tests off in Settings, or untick "Брать измеренную мощность" for a device to use the typed value.

## Before turning control on

Disable other automations that heat the same rooms, or the two will undo each other. Keep the safety ones,
such as those that dump boiler overheating into a floor.

## Development

    pip install aiohttp tzdata pytest
    pytest heating/tests
    HEATING_DEV=1 HA_URL=http://... HA_TOKEN=... DATA_DIR=/tmp/heating python heating/app/main.py
