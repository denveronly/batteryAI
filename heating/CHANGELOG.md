## 0.23.3
- An electric boiler switched on by hand within a minute of HeatAI's switching it off is now taken for a person's choice:
  it was missed, and HeatAI switched the boiler off again hours later

## 0.23.2
- Car charging goes by the lower of two voltages, the phase's and the charger's own (Settings, car charging): the second
  answers within seconds and is 2-3 V lower under load

## 0.23.1
- Car charging: from 182 V down the current is lowered by 2 A at a time, so that the drop to 20 A at 180 V is rarer. The
  drop comes at what the panel shows as 180 V, also at 180.4 V

## 0.23.0
- Electric floors no longer wait for a full battery: at night they start in the main rooms when it is above 70 %, in the
  others above 85 % (Settings, battery). When the battery would not be full before the next outage it still goes first

## 0.22.0
- Hot water: the recirculation pump by hours and by motion, and the tank's pump, which gives heat away when the tank is
  very hot. Off until switched on in Settings, What to control. A pump switched by hand stays so until the next change

## 0.21.1
- The panel shows the real version instead of "dev"

## 0.21.0
- The version is shown under the name and in Settings. An open page notices an update and reloads itself
- The main breaker's amps per phase (Settings, grid): the car charges with less when its phase carries more

## 0.20.1
- Car charging: at 180 V the current drops to 20 A at once, and to 16 A if that is not enough. Then it is checked every
  minute and rises by 2 A while the voltage keeps a reserve. All of it can be set in Settings

## 0.20.0
- Small heaters (up to 1 kW) are left alone: one that is on stays on until the room is warm, through the grid limit,
  an outage, the day tariff and without breaks, and one switched on by hand is not switched off at all. The only
  exception is an outage with the battery nearly empty
- An update or a restart no longer switches the rooms' heaters and air conditioners off: they keep heating and are
  taken over afterwards.
- Car charging: the current follows the voltage of its phase and the grid limit, between a lowest and a highest current.
  A step up is 1 A a minute, a step down is answered within 10 seconds. A current set by hand is not exceeded for 2 hours
- The voltage, current and power of the three phases on the main screen. A third phase the meter does not report is
  worked out from the total
- The add-on's log says at the start which settings are in effect for hot water and the car
- Hot water: an emergency cut-off of the element with its state on the Hot water tab. It works also while HeatAI is not
  in control

## 0.19.0
- Hot water: at night the tank is heated only when it has cooled to 45° (set on the Hot water tab), and the battery is
  charged first. At the goal the element goes off at any hour, whoever switched it on, and also when the tank's sensor
  is lost or has not moved for 2 hours of heating
- A heater set to run to the last is no longer switched off for the margin of the grid limit or for power reserved for
  others, only when the limit itself is passed for 3 minutes

## 0.18.1
- import_settings can add a new device to a room

## 0.18.0
- Each device says whether it runs behind the inverter (Settings, rooms)
- A device that HeatAI does not control is shown as it is, and its power is counted in the limit
- Air conditioners heat with the low fan speed; one may be kept for when the heat pump cannot cope

## 0.17.1
- An outage or the battery's charge never switches the electric boiler: it is wired to the grid and stops by itself
- Switched on by hand it runs until it is switched off by hand or the grid limit is passed for a minute, not for 2 hours

## 0.17.0
- A blink of the grid shorter than 3 minutes no longer stops the heat pump and the boiler, and what was switched by
  hand stays so. After a real outage the heat pump may start 5 minutes after its stop instead of 10
- An electric boiler switched on by hand keeps that through an outage
- The grid limit has its own buttons on the main screen

## 0.16.0
- With the heat pump off, the water floor runs on while the collector is warm and stops when it has been below 30°
  for 25 minutes. Needs the collector's sensor in Settings

## 0.15.0
- A heat pump switched off by hand during an outage is started again when the grid is back. Switched off with the grid
  present, it stays off as before

## 0.14.1
- A heater switched by hand is left alone for the set hours also when the plan agreed with it at that moment. Before, it
  was switched off as soon as the room reached its goal
- The start of an outage no longer undoes a manual change of a heater that runs to the last without the grid. An almost
  empty battery still does
- A device with "Control it: No" is not switched off when the add-on stops

## 0.14.0
- A water floor may be warmed for the last minutes of the night tariff whatever the room temperature, when it is colder
  outside than set. Not in an outage; off until it is set in the room's window
- The grid limit never stops a water floor, whatever power is typed for it: its switch is only a circulation pump

## 0.13.4
- Waves of battery charging no longer switch floors and the heat pump's mode every few minutes: charging counts for
  15 more minutes, "not charged in time" for 30
- When the heat pump drops out of Wi-Fi for up to 5 minutes, its last reading counts, so heaters and floors stay on
- A water floor that takes no power itself is no longer stopped by the grid limit. A device with its own thresholds that
  was stopped for another reason goes on afterwards up to its upper threshold

## 0.13.3
- Every measured power is written to the log of the add-on

## 0.13.2
- A heat pump mode chosen by a person right before or during an update is left alone, as at any other time

## 0.13.1
- The "People in" switches are on the cards of their rooms, in place of the small temperature lines

## 0.13.0
- Icons of rooms and buildings before their names: beds, sofa, lamp, lion, steam. Chosen in Settings, Rooms

## 0.12.1
- Shorter names of the floor temperatures: Night, Cold Night, Day, Cold night Δ; what each means is in its tooltip

## 0.12.0
- A click on a room shows only temperatures, all of them at once and only those that matter for each device
- Names, entities, powers and hours of rooms and devices are on the Settings tab, a room at a time

## 0.11.2
- The panel uses the whole width of a large screen: a wider and taller history with twice as many time marks, small
  floors side by side, the latest decisions in two columns

## 0.11.1
- A heater that HeatAI itself switched off for an update is no longer taken for one switched off by a person, when
  the socket reports it late. Before, such a heater was left alone for two hours

## 0.11.0
- A new look, Glass: translucent cards over a soft background, a floating bar (at the bottom on a phone), light and dark
- Settings, Look: Glass or Classic. The browser remembers the choice; Classic is the panel as it was

## 0.10.1
- In the history the heat pump is coloured by its power: green up to 5 kW, yellow up to 7.5, red above, grey while its
  compressor rests. The borders are in the settings
- A wood boiler that nobody switches is shown as working while it is hot enough (`wood`)

## 0.10.0
- Ventilation by hand: a card with buttons for the heat exchanger, every recuperator and every fan. The speed of the
  heat exchanger is read from the power of its socket. HeatAI switches nothing here by itself
- A history of the ventilation like the one of the heating, with CO2 above it
- Every device has its own lane in the history, also when it did not run

## 0.9.2
- The "people in" switches are inside the history card, one card tells everything about the outage, and the measured
  powers are a collapsed block under the charts
- Economy never counts as taking more than the normal mode when the battery time is estimated

## 0.9.1
- During an outage the heat pump no longer switches off and on every few minutes. The house load is now the median of
  half an hour, so a kettle or a slow meter does not count; the pump is stopped only when that has been needed for
  10 minutes and started again only after 30 minutes. At the battery's reserve it still stops at once

## 0.9.0
- The panel is in English, with a switch to Russian (EN | RU at the top, kept per browser). Reasons, log entries and
  errors are translated as well; `english` in the settings holds the home's own room names and notes
- Ongrid with a green tower, Offgrid with a red crossed-out one
- Buildings: a screen can be shown as a card like a room (`"place": "building"`), a click opens the details
- What was heating comes first: the history is on top of the page, and on a card the sources that heat now go first

## 0.8.7
- The electric boiler joins only for two reasons: at night when it is colder than -2, and in any tariff when the
  battery will not be full before the next outage. A setting asks for both at once

## 0.8.6
- The boiler is never shown as working without the grid, and its relay is called a relay: whether it heats is up to
  its own thermostat

## 0.8.5
- A running boiler without a power reading is no longer counted twice in the grid limit
- What the limit has switched off rests for 15 minutes, so floors are not switched to and fro
- Test runs only between 9:00 and 21:00
- No power is kept free for a heat pump that has been switched off for half an hour

## 0.8.4
- The heat pump is started again after an outage even when the first command is lost: the order is repeated until
  the pump runs. Also when it lost its supply and came back switched off
- A pump that somebody else has switched off is shown as a warning and logged
- An outage of unknown length is met by the charge, step by step: above 70% only the economy mode, the pump is
  stopped only below 40%

## 0.8.3
- The heaters' breaks and the mark of a frozen sensor survive a restart

## 0.8.2
- Heaters: stopped when the room sensor has not moved in 1.5 hours of heating, and after 4 hours without a break,
  also during an outage. With a sensor silent for 4 hours, the warmer of the sensor and the thermostat counts

## 0.8.1
- A room sensor that has shown the same value for 6 hours is marked, after 24 hours it is not used

## 0.8.0
- Hot water: the tank's electric element by time (night, evening top-up, sun), with its own screen and settings.
  Only shown until "ТЭНом управляет HeatAI" is turned on. Overheat and leak protection stays in other automations

## 0.7.1
- When the grid is late, the plan waits another 75 minutes instead of at once expecting an outage of unknown length
- Battery charging gives way to loads behind the inverter, so it no longer counts against them in the grid limit

## 0.7.0
- Display-only screens described in the settings (`views`): live states, a day of history and rules in words, as a
  tab or as a section below the rooms

## 0.6.0
- Learns how much power each device takes: from its own meter, or from the step of the house load when it alone is
  switched. Reliable values replace the typed ones; both can be turned off
- What stays unknown is tested: one device on for 7 minutes, only with the grid on, 3 kW to spare and no outage within
  an hour, at most 4 times a day. The heat pump and the boiler are never tested
- Learns the heat pump's usual power in its normal and economy modes
- A floor thermostat without hvac_action is no longer counted as heating when it is warm enough
- A person's change is respected even within the first minute after a command
- Heaters that run to the last during an outage go off at the room's goal, not just below it

## 0.5.2
- When control is switched on, electric heat that is already running is taken over and switched off if the plan does not need it
- Without the grid, thermostats of rooms that are not main are never raised
- Switching control off also switches off the electric heat HeatAI looks after; a restart is not taken for a manual change

## 0.5.1
- A margin for a late return of the grid; boiler stages that click by themselves are not taken for a manual change

## 0.5.0
- HeatAI can control the heating. Off by default; the switch is at the top of the panel
- Every command is logged with its reason, checked a minute later, and repeated at most three times
- A change made by a person or another automation is left alone for two hours; an outage ends that
- Off at once, on slowly: the boiler takes a larger stage at most every 15 minutes, the heat pump is not started
  within 10 minutes of a stop
- When the add-on stops, the heaters, air conditioners and boiler it has started are switched off

## 0.4.0
- Outage: works out how long the battery lasts and when the grid returns, and cuts heating in four steps, down to
  stopping the heat pump. Emergency or unscheduled outages do not trust the schedule. Chosen heaters run to the last
- After an outage, what was switched off comes back one device at a time, within the grid limit
- Night: while the battery charges through the inverter, the boiler (8, 13 or 21 kW) replaces electric floors; on a
  good night, once the primary rooms are warm and the battery is full, the other rooms are warmed one by one
- Switches for who is at home; an empty room is held at its minimum
- Bathhouse pump in pulses
- import_settings accepts a patch that changes only what it names

## 0.3.2
- The add-on is now called HeatAI (the slug stays `heating`, so settings and history are kept)
- An air conditioner that cools or dries is not counted as heating

## 0.3.1
- Thermostats, floors and air conditioners get a history even when the recorder leaves out climate entities:
  the add-on keeps it itself from now on (30 days)
- The chart tells "never ran" from "no history"

## 0.3.0
- Home page: temperatures of all rooms on one chart and, on the same time axis, when the heat pump, boiler,
  thermostats, floors, heaters and air conditioners really ran; 12 h, 24 h or 3 days; outages are shaded
- Minimum, maximum and current temperature of every room on one scale
- History comes from the Home Assistant recorder, so it is there right after the installation.
  Layout after [temp-range-card](https://github.com/mawmawmawm/temp-range-card) by Martin Weber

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
