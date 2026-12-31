# GeneratorAI

Shows what a diesel generator did and what it cost. It only reads Home Assistant: no service is ever called and nothing
is written to the generator controller or the inverter.

- **Hours and energy** come from the controller's own counters in Home Assistant's long-term statistics, so days from
  before the add-on was installed are there too. If a counter goes back (the controller lost its memory), that hour is
  worked out from the mean speed and power.
- **Fuel.** The tank sender moves in steps of about 9 %, so the level is exact only at the moment it drops a step.
  Consumption is measured between such drops, without a refuel in between, and compared with the data sheet
  (3.5 / 4.7 / 6.3 l/h at 50 / 75 / 100 %). The result scales with the tank capacity in Settings.
  When the litres of every refuel between two full tanks are entered on the Fuel tab, consumption is taken from them instead.
- **Price** of diesel is read twice a day from the KLO page of index.minfin.com.ua (source: A-95). It can be set by hand.
- **Cost of an engine hour** = fuel + maintenance + wear. Maintenance and wear are counted only after their prices are
  entered in Settings.
- **Imbalance** is the largest deviation of a phase current from the mean of the three. Currents are whole amps, so it is
  not shown below a mean of 5 A.
- **Events** are read from the controller state. The controller's alarm list is not used.
