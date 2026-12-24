## 0.2.0
- New panel: the house by floors, room tiles with temperature, goal and what heats, 24 h temperature charts,
  grid use against the limit
- A room opens in a window: goal, minimum, priority, sensors and devices are edited there
- The add-on option import_settings fills in the rooms while there are none

## 0.1.1
- The heat pump counts as short of capacity only when its flow lags for an hour, not right after a start
- A floor or heater that is already running keeps running between its on and off thresholds

## 0.1.0
- First version, watch-only: reads Home Assistant every minute and shows what it would switch and why
- Room priorities and minimums, thermostats shared by several rooms, a queue while the heat pump is short of capacity
- Total and per-phase grid limit, night tariff, electric boiler as a backup, outage rules by battery SOC
- Local heaters, electric and water floors, air conditioners with their own hours, thresholds and setpoints
