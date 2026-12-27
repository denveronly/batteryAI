# BatteryAI

BatteryAI records your battery, solar, load, appliance, weather and outage data, and
asks an AI (Claude, ChatGPT or a local engine) at fixed times each day (12:00 and 23:00 by default) to predict consumption
and plan the SOC and grid charge of the six Deye time-of-use programs. With AI
auto-control on, the plan is written to the inverter.

## Tabs

### Dashboard

- **Tiles** – battery SOC, load, PV power and PV surplus (positive = the battery is
  charging from the sun), consumption, solar forecasts, heat pump / boiler / EV power,
  outdoor temperature, tomorrow's weather, current tariff, outages.
- **Battery control** – also lists the six Deye programs with their time ranges; type a
  new SOC and press *Set*, or flip the *Grid charge* switch, to change the inverter
  directly.
  - *AI auto-control* – when on, every prediction writes Claude's SOC values and force
    charge settings to the Deye programs. When off, Claude only advises.
  - *Charge all to 98%* – sets every program to the “Charge all” SOC, turns on each
    program's grid-charge switch and turns AI auto-control off. Turning auto-control
    back on restores the grid-charge switches and applies the latest prediction.
- **Latest prediction** – consumption today/tomorrow, PV tomorrow, lowest SOC, outage
  risk, estimated grid cost, the effect of the weather, when the heat pump, boiler and
  EV will run, an hourly power forecast for tomorrow, the suggested programs, and
  *Apply to inverter* to write it once.
- **Predict now** – runs a prediction immediately.
- Charts: battery SOC with each Deye program's time range as a labelled band; power
  (load, PV, appliances, outdoor temperature and Claude's predicted hourly load); daily
  energy.
- **Prediction accuracy** – per day, predicted vs. actual consumption (accuracy %),
  solar forecast vs. actual PV, how much of the consumption PV covered and the grid
  share.
- **AI analysis log** – every run with its reasoning, the exact data sent to Claude and
  the changes written to the inverter.

### Economy

Per day and in total: grid energy per tariff and what was paid for it, what the same
consumption would have cost without PV and battery, and what was saved — split into
**saved by PV** (load covered directly by PV power) and **saved by battery & AI plan**
(battery energy and charging in the cheapest tariff replacing pricier grid energy). The
*AI control* column shows how much of the day auto-control was on.
Requires the *Grid import today* and *PV power* sensors and the tariff settings.

**Monthly bill** (sub-tab of Economy): grid energy and cost per month of a year, read
from the *Grid energy meter* sensor (for example a Shelly EM total energy, kWh; Wh is
converted) or, if that is empty, from *Grid import today*. With a peak / off-peak tariff
each tariff has its own kWh and cost columns (the most expensive first) plus the overall
kWh and grid cost; with a single tariff its name labels the kWh and cost columns. The last row is the year's total; click a month to see its days.
The meter is read every recording interval and the energy is stored per day and tariff.
Each month keeps its own **price per kWh** for every tariff: it is taken from the tariffs in
Settings when the month's first energy is recorded, so changing the tariffs later does not
change months already started. Edit a month's price right in the table and that month's
costs follow; **Use current prices** sets a month to the tariffs in Settings (with a single
price the month becomes one total under that tariff). When a meter is set for the first
time, this month so far is taken from the Home Assistant history. A lifetime counter
(Shelly) and a counter that resets daily both work.

Below the bill, **Appliances** shows each appliance's kWh and cost per month (per tariff
when there are several), its share of the month's grid cost and the year's total. The
energy is integrated from the appliance's power sensor every recording interval and
stored per day and tariff from the moment the appliance is added; earlier months never
get it. With an *Energy sensor (kWh)* on the appliance (Settings → Appliances; a total,
daily or monthly counter) the bill uses that counter's increase instead of the power
sensor; a "power" sensor that reports kWh or Wh is treated as such a counter. It is priced with the month's price of each tariff.

### Logs

**Backup**: *Download backup* saves a zip with the database (readings, predictions,
monthly bill), the settings (sensors, tariffs, programs, notifications, API keys) and the
control state. *Restore from backup…* uploads such a zip into a new or reinstalled add-on
and replaces all of its data and settings; the database it replaces is kept once as
`batteryai.db.before-restore`. The local LLM model is not included. The file contains your
API keys, so keep it private.

The add-on's recent log lines (filter by level, search, live update) and the storage
used: database size and rows, how far back the data goes, everything in `/data`, and
free disk space. *Compress old readings* and *Compact database* shrink the database.

### Settings

All settings are stored in `/data/settings.json` and apply immediately when saved.

- **Home Assistant connection** – test shows the version and time zone, or why the
  add-on cannot read data.
- **Prediction engine** – *Claude* (cloud), *Claude via Claude Code* (your Claude
  subscription through a bridge), *ChatGPT* (OpenAI cloud), *Local fast*
  (statistics + rules, light CPU) or *Local slow* (Qwen2.5 3B LLM on the CPU). Also switchable from the header
  dropdown. See *Prediction engines* below.
- **Claude** – API key (never sent back to the browser), model (dropdown with the models
  your key can use; also in the header), effort, language.
- **Claude Code bridge** – URL and token of an HTTP bridge that runs `claude -p` with your
  own Claude Code login (for example a small script inside the Claude Code add-on). It must
  accept `POST /v1/complete` with `Authorization: Bearer <token>` and
  `{"system", "prompt", "model", "effort", "json_schema", "timeout"}`, and answer
  `{"structured_output", "text", "model", "input_tokens", "output_tokens"}`. Model and effort
  come from the Claude card. If the bridge fails, that run uses *Local fast* and notifies you.
  Use only your own bridge and login – a Claude subscription is personal.
- **ChatGPT (OpenAI)** – OpenAI API key (from platform.openai.com; never sent back to the
  browser), model (dropdown with the chat models your key can use; also in the header)
  and reasoning effort for reasoning models (GPT-5, o-series). ChatGPT gets exactly the
  same data, instructions and answer format as Claude. A ChatGPT Plus subscription does
  not include API access – the API is billed separately per token.
- **Prediction schedule** – the times of the daily runs (default 12:00 and 23:00), or
  fill them evenly with *N per day from HH:MM*. Recording interval, history days,
  weekend days.
- **Prediction tuning**
  - *Safety margin* – Claude plans for the predicted consumption plus this %.
  - *Lowest / highest SOC* – Claude's SOC values are kept within this range.
  - *Apply threshold* – a program's SOC is only rewritten when the new value differs by
    at least this many %.
  - *Charge all SOC* – the value used by *Charge all* (98% by default).
  - *Solar forecast correction* – 1–200%; today's and tomorrow's solar forecast are
    multiplied by it before anything uses them (110 = PV comes out 10% above the forecast
    in your home). Readings already stored keep the value they were recorded with.
- **Sensors** – battery SOC, solar forecast today/tomorrow, PV power (W), PV production
  today (kWh), load power (W, kW is converted), consumption today (kWh), grid import
  today (kWh), grid energy meter for the monthly bill (kWh, e.g. Shelly EM), weather,
  minutes to outage, outage duration and emergency outages (probable outages are derived
  from these).
- **Appliances** – your own list of devices with a power sensor (W or kW is converted):
  a name, the sensor, and *Depends on outdoor temperature* for anything that heats or
  cools (heat pump, AC). Add rows with **+ Add appliance**, remove them with **−**.
  Each appliance gets its own tile, chart line and daily bar, and the predictions
  forecast when it will run. Renaming keeps its history; a newly added appliance starts
  recording now (or use Settings → History → Import to fill it from Home Assistant).
- **Deye programs** – for each of the 6 programs: time entity, SOC entity (number,
  input_number or select) and an optional grid charge switch. *Program time
  marks* says how the inverter reads the times: **start** (default, as Deye does it) – a
  program runs from its own time until the next program's time, and P6 runs until P1
  (P1 00:00, P2 03:00 = 00:00 – 03:00; P6 21:00 = 21:00 – 00:00); **end** – a program's
  time is the end of its range, which starts at the previous program's time. Two
  programs with the same time leave one of them unused. BatteryAI never
  changes program times, only SOC and grid charge.
- **Tariffs** – the currency and your own list of tariffs (up to 8): a name, the price
  per kWh and the time windows, such as `23:00-07:00` or several separated by commas
  (`07:00-08:00, 11:00-17:00`). Exactly one tariff is marked **All other times** and
  needs no windows. Add rows with **+ Add tariff**, remove them with **−**. Keep just
  one tariff for a **single price all day**: charging from the grid then saves nothing,
  so the battery is only used for PV and kept for outages, never charged from the grid
  for price reasons. The
  dashboard shows the current tariff, the Economy tab splits grid energy per tariff, and
  every prediction engine charges from the grid in the cheapest tariff. Settings from
  older versions become *Off-peak* (your off-peak windows and price) and *Peak* (all
  other times).
- **Phone notifications** – one or more notify services (phones from the Home Assistant
  Companion app appear as `mobile_app_…`), with a test button. Notifications are normal
  priority, not critical alerts: every prediction, every SOC / grid-charge change, and
  failed predictions can each be switched on or off. Each prediction sends **one**
  notification: the first lines are a brief (tomorrow's use, solar and lowest battery,
  and whether the plan was written to the inverter); pull it down (or long-press it on an
  iPhone) to see the summary and every program with its time range, SOC, grid charge and
  previous value. Tap it, or its **Open BatteryAI** button, to open the panel. A new plan
  replaces the previous plan notification; changes and errors stay as separate
  notifications.
- **History** – rebuild the data from the Home Assistant recorder (10 days by default).
- **Extra instructions** for the AI.

Every entity has a **Test** button showing its current value or why it fails.

## Prediction engines

| Engine | Runs | Speed / load | Quality |
| --- | --- | --- | --- |
| Claude | Anthropic cloud, API key | ~1 min, nothing local | Best: reads all history, weather, outages, tariffs |
| Claude via Claude Code | your Claude subscription through a bridge | 1–3 min, nothing local | Same as Claude |
| ChatGPT | OpenAI cloud, API key | ~1 min, nothing local | Same data and instructions as Claude |
| Local fast | inside the add-on | instant, negligible CPU | Solid baseline: similar-day forecast + fixed rules |
| Local slow | inside the add-on (llama.cpp) | minutes, ~3 GB RAM, all cores | Plans and explains like an AI, from the local fast forecast |

**Local fast** averages the hourly load of the 5 most similar recorded days (same
weekday/weekend type, closest outdoor temperature, recent days preferred), scales heat
pump use with a temperature regression, and shapes PV from your recorded PV power. For
each program in the cheapest tariff it keeps enough energy (plus the safety margin, using
*Battery capacity*) for the following pricier hours that PV will not cover; other programs let the
battery discharge; an expected outage keeps the battery full with grid charge on.

**Local slow** uses Qwen2.5-3B-Instruct (Q4_K_M, about 2 GB). llama.cpp is compiled into
the add-on when it is installed or updated (this takes 10–30 minutes on a Raspberry Pi;
if the build fails the add-on still works and this engine reports it is unavailable).
Download the model once in Settings → Prediction engine; it is stored in `/data/models`
and excluded from backups. The model is loaded in a separate process only while a
prediction runs, so the memory is free the rest of the time.

## Weather

Use a `weather.*` entity: BatteryAI reads the current temperature and asks Home Assistant
for the daily and hourly forecast (`weather.get_forecasts`). Claude relates heat pump
energy to the outdoor temperature in the history and uses tomorrow's temperatures to
predict it. A plain temperature sensor also works, without a forecast.

## Outages

When the outage sensor's state or attributes change, BatteryAI runs an extra
prediction (at most once every 30 minutes). Claude raises the SOC and turns on force
charge before an outage when the battery would not otherwise cover the load — unless
the outage falls in daylight and PV is expected to cover it.

## Night and plan day

A prediction made before 13:00 plans **today** (today's programs are still ahead); a later
one plans tomorrow. In the evening and night programs (the hours without PV in your
recorded data) grid charge stays on with a single tariff, so the battery can recharge if an
unplanned emergency outage comes; with several tariffs it is on in the cheapest tariff and,
in a pricier one, only when the battery would not last until the cheapest tariff begins
(consumption and PV from your history, plus the margin) – then only to the SOC that needs,
and during the cheap hours tonight's cheap programs charge more instead of charging at the
higher price. A scheduled outage or outages in the last days alone do not keep the battery
full: it is used in the day and evening and recharged at night, holding back only what the
expected outages need. Programs outside the cheapest tariff are capped at that need (or at
the *Minimum SOC* when no outage comes before the next grid charge), whatever the prediction
suggested, and a pricier night program does not grid-charge just to reach the cheap hours.
Only in **strict mode** (below), or while emergency outages are on
with *Charge on emergency outages* ticked, the night programs that charge from the grid are
kept at the *Night reserve* SOC (Settings → Prediction tuning, 100% by default, 0 = off). A
pricier-tariff program with grid charge off is never held high: a program's SOC is a floor,
so the grid would cover its load at the higher price. With **Don't touch grid charge** (Battery
control) predictions only set the SOC and never change the grid-charge switches.

## Battery health

Settings → **Batteries**: add each battery (up to 20) and choose its **Type**:
*DIY battery* (your own BMS in Home Assistant, described here), *HV battery* (Deye HV packs from
the inverter registers, below) or *Low voltage battery* (its entities picked one by one – SOC,
voltage, current, power, temperature, SOH, cycles – e.g. the inverter's Battery BMS sensors).
A DIY battery has a name and its BMS entity prefix – the part between `sensor.` and `_battery_voltage`, e.g. `bms0`. *Test* shows what
was found; *+ Add battery* continues from the previous one (bms0 → bms1). The **Battery health**
tab then shows, per pack and refreshed every 10 s: SOC, voltage, current, power, cell delta,
error bitmask, charging cycles, cell count, the BMS's active alarm count, every cell's voltage
and resistance (lowest cell blue, highest red), the temperatures, the online / status sensors
and all `binary_sensor.<prefix>_alarm_*` alarms.

The **Battery log** at the bottom records, every minute: alarms turning on and clearing, a BMS
going offline or back online, a non-zero error bitmask, a cell count other than the first one
seen (16), and abnormal data – a cell below 2.90 V or above 3.62 V, cell delta above 50 mV, a
cell resistance above 2× the pack's median, a temperature above 50 °C (power tube 70 °C) or
below 0 °C, a cell range above 200 mV (also sent to the phone), a pack's SOC more than 15 % or
its voltage more than 0.5 V away from the other packs, a pack's temperature sensors more than
8 °C apart – when it starts and when it ends. Alarms, the error bitmask, the cell count and
offline are also sent to the phone (Phone notifications → *battery alarms*).

**Thresholds** (Battery health, foldable at the top): a yellow and a red limit for the cell
delta, the SOC drift and the voltage drift (defaults 50 / 100 mV, 15 / 30 %, 0.5 / 1 V). Above
yellow a warning is logged; above red it is an alarm – logged in red and sent to the phone (as
a critical alert when *battery alarms as critical alerts* is on). Drift compares batteries of
the same kind. Cell messages are in millivolts and name the cells: "Cell delta 102 mV (above
100 mV) – highest #07 3452 mV (+48 mV from average), lowest #12 3350 mV (−54 mV), average
3404 mV".

**Quiet hours** (Phone notifications, 22:00–09:00 by default): no critical alerts at night.
Battery alarms still arrive, as normal notifications, so the phone's Silent mode or Focus keeps
them quiet; from the end of the quiet hours they are critical again. Clear both times to turn
quiet hours off. *Test critical alert* always sends a critical alert.

**Control** (Battery health → Control): choose a battery and change the BMS's own switches
(`switch.<prefix>_*`) and settings (`number.<prefix>_*`). The page is locked until *Allow
changes* is ticked; each change asks for confirmation, must be within the entity's min/max and is
recorded in the Battery log. These are cell protection settings – change them only when you know
the right values for your cells.

### Deye HV batteries (BOS-G …)

The Solarman integration's per-pack sensors are wrong for some Deye HV batteries (BOS-G Pro on
SG01HP3: 0 V, SOH 3000 %, max cell 0 V – ha-solarman issue #1205). BatteryAI can read the
packs itself: Settings → Batteries → a battery of Type **HV battery** with the **Solarman inverter
entity** (any entity of the inverter's Solarman device), the number of packs (0 = what register
0x2712 reports) and a sensor prefix (default `deye_hv`); how often all HV batteries are read is
set below the list.
It calls `solarman.read_holding_registers` for 0x2710, the 82-register record of the stack
(a PDU with its modules; decimal 10032–10113: cycles 10046, voltage 10047, current 10048 with
offset 30000, SOC 10050, SOH 10051, highest / lowest cell 10052 / 10055, cell temperatures with
offset 40, current limits 10065 / 10066, modules 10070, total energy 10077–10080) and what the
BMS sends to the inverter (0x00D2–0x00DF, battery alarm 0x00DC and fault 0x00DD), checks every value against LiFePO4 limits – trying other scales when the
expected one is implausible – and publishes `sensor.<prefix><N>_battery_voltage`, `_battery_current`,
`_battery_power`, `_battery_capacity_state_of_charge`, `_state_of_health`, `_capacity`,
`_min_cell_voltage`, `_max_cell_voltage`, `_cell_delta_voltage`, the temperatures,
`_charging_cycles` and `binary_sensor.deye_hv<N>_alarm_bms` / `_alarm_fault`. A value that stays
implausible is published as *unknown*. The packs appear on the Battery health tab (alarms,
abnormal data, log) and the **Deye HV registers** card lists every raw register with its decoded
value; *Copy raw registers* gives a text to compare with the Solarman app when a value is off.
These sensors live until Home Assistant restarts and are written again on the next read.

## Prediction strictness

Settings → Prediction tuning → **Prediction strictness**, from −10 (relaxed) to +10 (strict);
0 = the rules as described here. One step changes, in every engine: the energy kept for outages
by 5 % (×0.5 at −10, ×1.5 at +10 – the outage cap, expected outages, local fast and the
tariff-aware pre-outage charge), the room left for PV by 10 % (twice the room at −10, none at
+10) and, for positive values, the floor of every program by 3 % (+10: the minimum SOC + 30 %).
The AI predictions are told the strictness as well.

## Leave room for PV

A Deye program's SOC is both the floor the battery discharges to and the level the grid
charges it to. A program at 100% before sunny hours therefore fills the battery from the grid,
and with zero export the sun is throttled. After every prediction, each program is lowered
below the maximum SOC by the PV surplus still expected after it starts (your recorded PV shape
scaled to today's or tomorrow's forecast, minus the margin), less what the load uses anyway
before the sun comes (a program that ends before the sun only leaves room for the first two
hours of surplus, to keep more reserve overnight) – at most by *Leave room for PV* (Settings → Prediction tuning, 20% by
default, 0 = off), never below the minimum SOC or what an outage in or right after the program
needs. On a cloudy forecast nothing changes. Not applied in strict mode or during the
emergency charge.

## Cell Balance to 100% in morning

A fixed rule in Battery control, without AI. At 06:30, if program 1 is running and the
battery is above 95% (both in Settings → *Cell balance*), program 1 is set to 100% with grid charge on (the *Maximum SOC* does
not apply), so the battery tops up to full and the BMS can balance the cells. While program
1 runs the 100% is held – a prediction that lowers it is put back within a minute. When
program 1 ends, its previous SOC and grid charge come back (unless something else changed
them meanwhile). It is skipped when the battery is at 95% or below, when program 1 is not
running at 06:30, or while Charge all / outage charging is active. Needs program 1's SOC
entity and the battery SOC sensor.

## Grid status and outage patterns

Set *Grid status* (Settings → Sensors): a binary_sensor that is on while there is grid power
(a *problem* sensor counts the other way round), a status such as On-Grid / Off-Grid, or the
grid voltage. BatteryAI checks it every minute and stores every outage (start, end, length);
on first setup it imports the last 14 days from Home Assistant. The dashboard's **Grid**
card shows availability over the chart range, the recent outages and the windows expected
next. Outages tend to repeat at the same times, so yesterday's outages are expected again
today and tomorrow (and today's tomorrow): outages shift a little from day to day, so each window is
expected give or take *Outages may shift by* (2 h): from its earliest possible start to
its latest possible end the programs hold the SOC the window needs, with grid charge on.
With more than *Strict above* hours (6 or 8, 8 by default) without grid yesterday or today
the plan is strict: the maximum SOC before expected outages, every program at least at the
*Strict minimum SOC* (60%) and the night reserve. The AI predictions see the same history
and are told to be strict only then.

## Charge before an outage

**Charge on emergency outages**: set the *Emergency outages* sensor (Settings → Sensors)
and keep this switch on in the Battery control card. While the sensor is on, every program
is held at the *Pre-outage SOC* with grid charge on, right away – the outage schedule and
the AI predictions are ignored until it turns off. Then the previous mode comes back (AI
auto-control re-applies the latest prediction; in advice-only mode the previous SOC values
are restored). It cannot be stopped by hand while the emergency lasts: a mode change starts it again right away, and every minute programs changed by anything else are put back. Untick the switch to stop it.

**Charge before scheduled outages**:
Set *Minutes to outage* (Settings → Sensors; the minutes and SOC are in Prediction tuning), for example
`sensor.svitlo_kyiv_4_1_minutes_to_outage`) and turn on **Charge before outages** in the
Battery control card. When the next outage is *Charge before an outage* minutes away (90
by default), every program is set to the *Pre-outage SOC* (100% by default) with grid
charge on, and you get a notification. When the sensor points to a later outage again,
the previous mode comes back: AI auto-control re-applies the latest prediction, and in
advice-only mode the SOC values from before are restored. Turning AI auto-control on or
pressing *Charge all* ends it early; it then does not start again for the same outage.
The *Probable outages* tile is on while *Minutes to outage* shows a scheduled outage (off when unknown or 9999) and shows how long until it starts; *Emergency outages* has its own tile.

**Tariff-aware** (switch under *Charge before outages*, with several tariffs and an
*Outage duration* sensor such as `sensor.svitlo_kiivska_oblast_2_2_longest_continuous_outage`;
a number in hours or minutes by its unit, or H:MM): instead of always charging to the
pre-outage SOC, BatteryAI works out the energy needed from the recorded average load per
hour (plus the safety margin):
- outage in a pricier tariff: it charges only if the battery cannot last from now until
  the outage ends, and only what the outage itself needs – topping up waits for the cheap
  hours;
- outage in the cheapest tariff: it charges for the whole outage, and if the outage runs
  past the cheap hours, also for the time until they return.

Only the programs that run from now until the outage starts (and up to 30 minutes after, in
case the grid goes later) are raised to that SOC; one that already holds more is left alone.
Later programs keep the plan, so the battery is not recharged at the higher price after the
outage. It ends when the scheduled outage is over.

When the battery needs longer than *Charge before an outage* to get there, the charge starts
earlier, from *Grid charging speed* (Settings → Prediction tuning, 12 % per hour by default).
If the outage gets longer meanwhile (tomorrow's schedule came out), the SOC is raised.

The Battery control card shows the decision and the reason before the outage. While the optional
*Emergency outages* sensor is on (on / true / active, or a number above 0), tariffs are
ignored and the battery is charged to the pre-outage SOC.

## History and database size

All history is kept – nothing is deleted. *History sent to Claude* only limits the daily
detail in each prediction; every prediction also gets a summary of every recorded month,
and (after a year) the same weeks of last year, because PV and usage change with the
season. The Economy tab shows the same monthly summary under *By month*.

Readings are kept in full detail (every few minutes) for *Keep full detail* days (30 by
default, Settings → History). Older readings are compressed to one row per hour: power,
SOC and temperature become hourly averages, energy counters keep their last value, so
daily totals and costs stay the same. Charts, the Economy tab and predictions use both.
A year of data takes a few MB. History sent to Claude can be up to 365 days.

On first start (less than a day of data) BatteryAI imports the configured entities from
the Home Assistant recorder, so the charts and Claude have data right away. New values
are then recorded at the recording interval. *Settings → History* re-imports on demand.

## Safety

Nothing is written to the inverter unless AI auto-control is on, *Apply to inverter* is
pressed, or *Charge all* is pressed. Every write respects the entity's own min/max/step
and the SOC range in *Prediction tuning*, and is listed in the analysis log and sent as a
notification.

## Costs

Each prediction is one Claude API request; token usage is shown in the log. Outage
changes can add extra runs (at most one per 30 minutes).
