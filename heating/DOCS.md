# Heating

Plans heating for the whole house. **This version only watches:** it contains no code that calls a
Home Assistant service, so it cannot switch anything. Compare its plan with what the house does,
then decide which devices to hand over in a later version.

## Rules, most important first

1. **Outage.** Electric heating is off. The heat pump goes to economy, then off, by battery SOC.
2. **Grid limit.** Total import (and each phase, if set) stays below the limit minus the margin.
   Everything else in the house, battery charging and car charging included, is already in the meter
   reading. Rooms are served in order, so the least important ones lose power first. If the meter is
   unavailable, nothing new is switched on. The heat pump is never cut for the limit.
3. **Minimums.** A room below its minimum goes first and may use any source at any tariff.
4. **Priority.** When it is colder than the frost threshold, the flow lags behind its setpoint or the
   heat pump is unreachable, only a few thermostats heat at a time, in order of priority. The others
   are held at their minimum.
5. **Price.** Electric heat for comfort runs in the night tariff, or in a device's own hours.

The electric boiler helps when a room is below its minimum and the heat pump is short of capacity,
and one stage at night when it is cold outside.

A thermostat may be shared by rooms: it heats while any of them needs it. If it stands in the warmer
room, its setpoint is raised, by at most 2 degrees.

## Setup

Open the panel, Settings. Add rooms, or load a settings file.
The add-on option `import_settings` may hold the same JSON; it is used only while there are no rooms. Settings are in `/data/settings.json`
and are part of Home Assistant backups. Decision changes are kept for 30 days in the log.

## Before control is added

Existing automations that dump boiler overheating into a floor, and those that shed load on battery,
are safety functions. The add-on must yield to them.

## Development

    pip install aiohttp tzdata pytest
    pytest heating/tests
    HEATING_DEV=1 HA_URL=http://... HA_TOKEN=... DATA_DIR=/tmp/heating python heating/app/main.py
