# Comfort Optimizer

A device-agnostic Home Assistant custom integration that learns each zone's
thermal behaviour and plans the cheapest heating, cooling and dehumidifying
schedule that stays within your comfort limits. It also advises when to open
and close windows.

Status: v0.3.0. Requires Home Assistant 2026.11.0 or newer.

## What it does

- **Keeps each zone inside its comfort limits.** Every 15 minutes it plans
  the next 36 hours for each zone, in 15-minute steps, from the weather
  forecast, the electricity prices and a thermal model learned from that
  zone's own history, including how much heat the house itself holds. It
  then writes the current step's band (low and high
  setpoints, or one setpoint and a mode) to the zone's thermostat.
- **Comfort first, cost second.** Leaving the limits is never traded for a
  lower cost. Within them, it pre-cools or pre-heats before expensive hours
  and coasts through them. With a flat price there is nothing to shift, so it
  just uses the least energy.
- **Keeps a safety margin.** While a zone's model is new or unreliable
  (status `learning`), it keeps 1.5 F from the limits. As the model's
  prediction error falls, the margin shrinks to as little as 0.5 F.
- **Humidity.** With a dehumidifier, it runs it to hold the humidity goal
  (at the cheapest hours when humidity is only slightly high). Without one,
  and only while the zone is already cooling for temperature, it may cool a
  little further (2 F at most, never below 74 F by default) and, with fan
  speed control, run the fan low. It never cools purely to dry the air, and
  it switches a thermostat fan left always on back to an automatic mode.
- **Windows.** It tells the people at home when outdoor air would help, and
  when to close the windows again. While the windows are open it turns the
  HVAC off, and afterwards restores the previous mode. A zone's own window
  sensors pause only that zone.
- **Occupancy (optional).** A zone with occupancy sensors is set back while
  nobody is there, but only as far as it can recover within 20 minutes.
- **Stays out of the way.** Hands-off switches stop all writes. A change made
  at the thermostat by hand pauses that zone for 3 hours, and a thermostat
  turned off by hand stays out of it until you turn it on again (or press
  Resume). Writes are limited
  to one per 30 minutes per thermostat, so cloud thermostat APIs are not
  hammered; a change that protects comfort is not held back by that limit.
- **Fails safe.** On stale data, an error, disabling or unloading, a zone gets
  its "safe band" once: its comfort limits, each end moved in by up to 1.5 F,
  never a pre-cool or coast setting.
- **Device-agnostic.** Every device is a role chosen in the UI. Thermostats,
  sensors, dehumidifiers, zones and price sources can be added, removed or
  swapped without code changes.

## Installation

### HACS (custom repository)

1. In HACS, open the menu (three dots, top right) and choose **Custom
   repositories**.
2. Add `https://github.com/zybron/ha-comfort-optimizer` with the category
   **Integration**.
3. Find **Comfort Optimizer** in HACS, download it, and restart Home
   Assistant.
4. Go to **Settings > Devices & services > Add integration** and choose
   **Comfort Optimizer**.

### Manual

Copy `custom_components/comfort_optimizer` into the `custom_components`
folder of your Home Assistant configuration, restart Home Assistant, then add
the integration as in step 4 above.

## Dashboard

The integration ships its own dashboard, with every home and zone and live
controls. It is built when you open it, so new zones appear by themselves.

To add it: **Settings > Dashboards > Add dashboard**, choose the Comfort
Optimizer strategy, give it a name and save. In storage mode the integration
registers its bundle as a Lovelace resource itself; in YAML mode it logs the
resource line to add.

Upgrade note: registering the resource writes `.storage/lovelace_resources`,
so if your Home Assistant configuration is kept in git (for example with
git-ha-ppens), that file shows up as a change the first time the integration
starts after upgrading to 0.2.0, and gets committed.

- **Home card:** the Enabled switch, status, Cost today, Est. saved and the
  windows state, the Window suggestions switch, quiet hours (shown), and the
  home's comfort defaults with a stepper for each temperature and the
  humidity goal.
- **Zone card, one per zone:** indoor temperature and humidity, the comfort
  band with the target low and high, the reason, a timeline of the plan, the
  zone's comfort settings with a stepper each (a marker shows which the zone
  overrides), the Comfort alerts switch, Cost today, Est. saved and minutes
  outside. A Shadow chip shows while Shadow mode is on. The overflow menu has
  Reset to home values and Re-learn baseline.
- **Add zone card:** opens a sheet to add a zone. The pencil on the home and
  zone cards opens an edit sheet with every setting (including the notify
  mode). Saving a structural change reloads the integration, as the dialogs
  do; a comfort value does not.

Changing things is for administrators: for anyone else the steppers,
switches, pencils, the menu and the add card are hidden or disabled. A step
on a stepper applies at once, with no reload. The same values are live
entities (see Entities), so automations can set them too.

## Configuration

There is one home per Home Assistant instance (the config entry), and one or
more zones inside it (config subentries). A zone is an area with its own
climate equipment: one thermostat, plus optional sensors and devices.

Set up the home first, then add zones from the integration's page (**Add
zone**). Each zone starts in shadow mode (see
[Start in shadow mode](#start-in-shadow-mode)).

Temperatures are entered in Home Assistant's temperature unit (F or C). The
unit is fixed when the home is created. The defaults below are in F; a
Celsius home gets them converted.

All examples in this README use invented entity ids.

### 1. The home

| Field | Required | Accepts |
|---|---|---|
| Weather | yes | A `weather` entity with an hourly forecast. |
| Price source | yes | Price sensor with a forecast, Rate schedule, or Flat price (see below). |
| Price sensor | with a price sensor | A `sensor` whose state is the price now and whose attributes hold a forecast. |
| Default price | with a rate schedule | The price per kWh outside every rate period. |
| Flat price | with a flat price | The price per kWh at all times. |
| Outdoor temperature sensor | no | A temperature `sensor`. Used for current conditions instead of the weather entity. |
| Outdoor humidity sensor | no | A humidity `sensor`. Used for current conditions instead of the weather entity. |
| Air quality sensor | no | A numeric or text air quality `sensor`. Opening the windows is only suggested while the air is good. |
| People to notify | no | `person` entities. Passed to the notify script, and used for the "someone is home" check of the open advice. |
| Notify method | if people are set | Script or Notify services (see [Notifications](#notifications)). |
| Notify script | with the script method | A `script` entity that takes the fields in the [notify script contract](#the-notify-script-contract). |
| Notify services | with the services method | One or more `notify.*` services. |
| Hands-off switches | no | `input_boolean`, `switch` or `binary_sensor` entities. While any is on, nothing is written to any thermostat. |
| Home window and door sensors | no | `binary_sensor`s (door, window or opening). If any is open, the whole home counts as open. |

**Price sources**

- **Price sensor with a forecast.** The sensor's state is the price now. The
  forecast is read from its attributes: `prices_today` / `prices_tomorrow`
  (lists of `{time or start, price or value}`), `raw_today` / `raw_tomorrow`
  (lists of `{start, end, value}`), or `forecast` (either shape). The setup
  form checks that the sensor has at least 2 timed prices. When tomorrow's
  prices are missing, each uncovered step takes the price at the same
  wall-clock time on the nearest day that has one (up to 7 days back, then
  forward). Steps after the end of tomorrow borrow prices the same way
  every afternoon, since sources publish two days at most; that is expected
  and not reported. While a step before the end of tomorrow borrows a
  price, the `price_fallback` attribute of the cost and status sensors is
  true and the zone's reason ends in " (prices estimated)".
- **Rate schedule.** Named rate periods, each with a price, the days it
  applies, a start and an end time, and optional month/day dates for a
  seasonal tariff. A period whose end is earlier than its start crosses
  midnight. The end time is exclusive. Each 15-minute step takes the price of
  the first period that matches at the start of that step (its own weekday,
  time and date), otherwise the default price, so a period may start or end
  inside an hour. A date range whose start is later than
  its end wraps the new year. Choosing the schedule asks for the first period
  straight away. Add or remove periods later under the integration's
  **Configure > Rate periods**.
- **Flat price.** One price for every hour.

If no price can be read at all, the repair issue "Electricity prices
unavailable" appears and the zones are planned for comfort only, as if every
hour cost the same. The issue clears once prices can be read again.

**Comfort settings** (the collapsed "Comfort settings" section). These apply
to the whole home. Each zone can override any of them.

| Setting | Default | Meaning |
|---|---|---|
| Maximum temperature | 78 F | The warmest allowed, at any time. |
| Minimum temperature, awake | 70 F | The coolest allowed outside the sleep hours. |
| Minimum temperature, asleep | 67 F | The coolest allowed from sleep start to sleep end. |
| Sleep start / Sleep end | 23:00 / 06:00 | The sleep hours. |
| Humidity goal | 55 % | Relative humidity to stay at or below. |
| Maximum / Minimum temperature, unoccupied | 82 F / 64 F | Used while a zone with occupancy sensors is unoccupied. |
| Humidity goal, unoccupied | 60 % | Used while a zone is unoccupied. |
| Pre-conditioning limit | 74 F | Pre-cooling never goes below this and pre-heating never above it, unless comfort requires it. |
| Lowest temperature when cooling to dehumidify | 74 F | Extra cooling for humidity never goes below this. |
| Most overcooling to dehumidify | 2.0 F | How far below the planned cooling setpoint cooling may go to remove humidity. |
| Quiet hours start / end | 22:00 / 07:00 | No "open the windows" notice during these hours. |

Each minimum must be at or below its maximum, and each humidity goal must be
from 0 to 100.

### 2. Zones

Add each zone from the integration's page with **Add zone**.

| Field | Required | Accepts |
|---|---|---|
| Name | yes | The zone's name, unique in the home. Its entity ids are derived from it. |
| Thermostat | yes | A `climate` entity that can heat, cool, or both. A heat/cool range is used when the device supports one; otherwise a single setpoint plus switching between heat and cool. |
| Temperature sensors | no | Temperature `sensor`s. Without any, the thermostat's own reading is used. Unavailable sensors are skipped. |
| Combine temperatures by | yes | Average (default), Lowest or Highest. |
| Humidity sensors | no | Humidity `sensor`s. Without any, the thermostat's humidity is used, if it has one. |
| HVAC power or energy sensor | no | A power (W, kW) or energy (Wh, kWh) `sensor`. Without one, energy is estimated from run time and the rated power. |
| HVAC rated power | without a power sensor | kW while running. |
| Dehumidifier | no | A `humidifier` entity with the dehumidifier device class. |
| Dehumidifier power or energy sensor | no | As for the HVAC. |
| Dehumidifier rated power | dehumidifier without a power sensor | W while running. |
| Fan speed control | no | A `select` or `fan` entity, used only to run the fan low while cooling to dehumidify. |
| Zone window and door sensors | no | `binary_sensor`s (door, window or opening). See [Windows](#windows). |
| Occupancy sensors | no | `binary_sensor`s (occupancy, presence or motion). The zone is occupied while any is on. Without any, it always counts as occupied. |
| Bedroom | yes (default off) | Treat the zone as occupied through the sleep hours, whatever its sensors say (motion sensors miss sleeping people). |
| Minimum low-high gap | yes (default 2 F) | The smallest gap the thermostat allows between its low and high setpoints. Must be less than 10 F (5.6 C). |

The collapsed **Advanced** section:

| Setting | Default | Meaning |
|---|---|---|
| Smallest setpoint change to write | 1.0 F | Smaller changes are not written, unless urgent. |
| Minutes between writes | 30 | The shortest time between writes to the thermostat, unless urgent or comfort-protecting. |
| Hours to pause after a manual change | 3 | A change made by hand pauses the zone this long (0 turns it off, and with it the hold on a thermostat turned off by hand). |
| Minutes before a zone counts as unoccupied | 30 | How long every occupancy sensor must be off. |
| Recovery target in minutes | 20 | How far an unoccupied zone may drift: no further than it can get back from in this time. |
| Minutes before a reading is stale | 60 | Readings older than this count as missing. |

Urgent writes skip both write limits: the first write after a zone becomes
occupied, after a manual-change pause ends (or **Resume** is pressed), after
control returns (the home enabled again, a hands-off switch off, or shadow
mode turned off) and after the windows close, and every safe band write.
Turning the HVAC off for open windows, and back on, is not limited either.

Comfort-protecting writes skip only the minutes between writes: a zone whose
indoor temperature is outside its current limits, or whose plan says comfort
is at risk, has a new band written at once. It must still differ by the
smallest setpoint change (a mode change counts), so a zone that stays at
risk does not rewrite the same band every cycle.

The next step, **Comfort overrides**, lists every comfort setting. Leave a
field blank to use the home's value.

### Changing things later

- **Home settings:** the integration's **Configure** button. Changing the
  home settings is refused while they would conflict with a zone's comfort
  overrides; the error names the zone.
- **A zone:** its **Change zone** (reconfigure) entry. This is also how to
  swap a device. The zone keeps its entities, unique ids and history. When
  the thermostat changes, the learned model is kept as a starting point but
  marked low-confidence, so the zone shows `learning` until the next
  successful refit. The planner keeps the full margin (and the
  low-confidence setback cap) until 7 days of samples (672) have been
  collected since the swap, even after that refit. The swap time survives a
  restart; reset learning clears it.
- Every change reloads the integration. Data waiting to be saved is
  written first, so a reload loses no samples.
- **Removing** a zone or the whole integration deletes its stored samples,
  models and state; a save that was still waiting is cancelled, so no file
  comes back afterwards.

## Notifications

People get three kinds of notice: "Open the windows", "Close the windows"
(plus up to two reminders) and, in the late evening, "Windows still marked
open". A "Comfort alert" (no buttons) goes out once per incident when a
zone has been outside its limits for 30 minutes while its minutes are
counted (see [Entities](#entities)). All text is plain ASCII.

While the home is disabled (`switch.comfort_optimizer_enabled` off) no
window notices are sent; the window state still follows the buttons and
sensors. Hands-off still sends them: it only keeps the integration off the
thermostats.

Two switches turn notices off without touching control. The home's "Window
suggestions" switch (on by default) stops all three window notices (open,
close with its reminders, and forgotten); the window state and the AC pause
keep working. Each zone's "Comfort alerts" switch (on by default) stops that
zone's comfort alert only. Both apply at once, without a reload. Quiet hours
affect only the "open the windows" notice: the comfort alert is urgent, so it
is sent during quiet hours too.

Each notice goes to the notify script, or to each notify service, once. The
notify method is required only when **People to notify** is set; with no
script or services set, notices are only logged.

### The notify script contract

With the **Script** method, the integration calls `script.turn_on` on the
chosen script, passing these variables:

| Field | Type | Value |
|---|---|---|
| `people` | list of strings | The `person` entity ids from **People to notify**. |
| `presence_filter` | string | Always `"home"`: notify only the people who are home. |
| `title` | string | The notice title, for example "Open the windows". |
| `message` | string | The notice text. |
| `actions` | list | Mobile app action buttons, each `{"action": ..., "title": ...}`. Empty when the notice has no buttons. |

The script decides how to reach each person. A minimal example, which
notifies the people who are home through a person-to-phone map (adapt the
map to your own setup):

```yaml
comfort_notify:
  alias: Comfort Optimizer notify
  mode: queued
  fields:
    people:
      description: Person entity ids to notify.
    presence_filter:
      description: '"home" to notify only the people who are home.'
    title:
      description: The notice title.
    message:
      description: The notice text.
    actions:
      description: Mobile app action buttons (may be empty).
  variables:
    phones:
      person.alice: notify.mobile_app_alice_phone
      person.bob: notify.mobile_app_bob_phone
  sequence:
    - repeat:
        for_each: >-
          {{ people | select('is_state', 'home') | list
             if presence_filter == 'home' else people }}
        sequence:
          - if: "{{ repeat.item in phones }}"
            then:
              - action: "{{ phones[repeat.item] }}"
                data:
                  title: "{{ title }}"
                  message: "{{ message }}"
                  data:
                    actions: "{{ actions }}"
```

### Notify services

With the **Notify services** method, each chosen `notify.*` service is called
with `title` and `message`, plus `data: {actions: [...]}` when the notice has
buttons. The services are called for every notice whoever is home; the
"someone is home" check still applies to the open advice.

### Buttons

Without home window sensors (button mode), the notices carry Home Assistant
companion app action buttons:

| Notice | Buttons | Action id |
|---|---|---|
| Open the windows | I opened them, Not now | `COMFORT_OPT_OPENED_<entry_id>`, `COMFORT_OPT_NOT_NOW_<entry_id>` |
| Close the windows, Windows still marked open | I closed them | `COMFORT_OPT_CLOSED_<entry_id>` |

`<entry_id>` is the home's config entry id. The integration listens for
`mobile_app_notification_action` events with these actions. If your notices
go somewhere without buttons, use the
`switch.comfort_optimizer_windows_open` switch instead. With home window
sensors the notices have no buttons, because the sensors report the state.
Zone window sensors do not change this.

## Start in shadow mode

Every new zone starts with **Shadow mode** on
(`switch.<zone>_shadow_mode`). In shadow mode the zone plans every cycle,
updates all its sensors and logs each write it would make to the logbook
("Comfort Optimizer <zone>: would set 70-76 (...)"), but it makes no device
calls at all: no setpoints, no HVAC off for open windows, no dehumidifier or
fan changes. Its minutes outside comfort are not counted.

Suggested first run:

1. Leave the zone in shadow mode for a few days. While a zone has under 2
   days of samples, it seeds them from the recorder's history of its
   entities when Home Assistant starts. It refits its models after seeding
   and daily at 03:30. It needs at least 2 days of 15-minute samples for a
   model, and at least 7 days before the model can leave low confidence.
2. Watch `sensor.<zone>_status`, `sensor.<zone>_target_low` /
   `_target_high`, `sensor.<zone>_reason` and the logbook. The `plan`
   attribute of the status sensor holds the whole 36-hour plan, for a chart.
3. Check `sensor.<zone>_model_error` (the 4-hour-ahead prediction error over
   the last 7 days). Its `stored_heat_used` attribute says whether the
   model tracks the heat stored in the house, and `simple_model_error` what
   the error would be without it.
4. When the plan looks sensible, turn shadow mode off. The first write then
   happens at once.

To stop everything at once, turn off `switch.comfort_optimizer_enabled`:
each zone it controls gets its safe band once, then nothing more is written.
A zone that is off for open windows stays off until they close, then gets
its previous mode and safe band once (see Windows).

## Windows

**Open advice.** Every cycle the home checks whether opening the windows
would help. All of these must hold for the next 2 hours of forecast:
outdoor air would move at least one zone toward comfort and none toward a
limit, the outdoor air is dry enough for the humidity goal, the air quality
is good (when an air quality sensor is set: a number at or below 50, or a
text state of Good, Very good or Excellent), no rain is forecast, it is not
quiet hours, and someone is home (any of the people to notify, when set).
`binary_sensor.comfort_optimizer_windows_favorable` shows the verdict, with
the reason in its `reason` attribute. When it turns on while the windows are
closed, one "Open the windows" notice goes out per favorable spell, unless
"Not now" was tapped in the last 3 hours.

**Open state.** The windows are open when:

- **Button mode** (no home window sensors): someone taps **I opened them**,
  or turns on `switch.comfort_optimizer_windows_open`. **I closed them** or
  turning the switch off closes them.
- **Sensor mode** (any home window sensor configured): the home sensors
  decide. The home counts as open while any of them is open. The
  windows-open switch then refuses changes, and the notices have no
  buttons. If every home sensor is unavailable, the state stays as it was.

Zone window sensors never open the whole home, and on their own they do
not make sensor mode: a home with only zone sensors keeps the buttons and
the switch.

**While open**, and while the home is enabled and not hands-off, every zone
that is not in shadow mode and not paused for a manual change has its HVAC
turned off, and its previous mode is remembered (this survives a restart).
Dehumidifiers are turned off too. The zones run free and are not written
to.

**A zone's own window sensors** pause only that zone. While any of them is
on, the zone is handled as above (HVAC off with its mode remembered,
dehumidifier off, status `windows_open`, minutes outside comfort not
counted) and the other zones keep their plans. The same rules apply: not in
shadow mode, not while paused for a manual change, not while disabled or
hands-off, and no safe band is written over it. If the HVAC cannot be
turned off, the next cycle tries again. Once all its own sensors are off,
the zone resumes; if the whole home is open by then, it stays off and
resumes with the home.

If all of a paused zone's own sensors read unknown or unavailable (for
example right after a restart, before they report), the zone stays off for
up to 30 minutes. If none of them reports by then, they count as closed,
the zone resumes, and a warning naming the zone is logged. Sensors that do
not report never start a new pause.

**Close advice.** While open, "Close the windows" is sent when rain is
forecast within 30 minutes, a zone comes within 1 F of a limit, indoor
humidity goes more than 5 points above the goal, the forecast is missing,
outdoor air no longer helps, or outdoor air is too humid (or its humidity is
unknown). Up to two reminders follow, 30 minutes apart.

**Closing** restores each zone's previous mode and resumes planning. A zone
whose own window sensor is still open stays off until that sensor closes.

**Out of control while a zone is off for the windows.** The remembered mode
is kept:

- **Disabled** (master switch off, no hands-off switch on): when the windows
  close (or at the 23:30 auto-clear), each zone gets its previous mode back
  and its safe band once; nothing more is written while disabled.
- **Hands-off:** nothing is written. The zones stay off until control
  returns, then resume as usual. If the windows are still open when control
  returns, a zone whose HVAC was turned on by hand meanwhile is turned off
  again and keeps the mode remembered before.
- **Unloading or removing the integration:** each such zone gets its mode
  back and its safe band once, but only while its windows and the home
  read closed (and no hands-off switch is on). Otherwise it stays off and a
  warning naming the zone is logged.

**Forgotten tap** (button mode, or sensor mode while no home sensor reports): if
the home is still marked open at 23:00, a "Windows still marked open"
reminder goes out. At 23:30 the open state is cleared and control resumes.

## Entities

The home has a device named "Comfort Optimizer", and each zone has a device
named after the zone. Entity ids are derived from those names; the examples
below assume a zone named "Living room".

**Home**

| Entity | What it is |
|---|---|
| `switch.comfort_optimizer_enabled` | Master on/off. Turning it off writes each controlled zone's safe band once, then nothing. Survives a restart. |
| `switch.comfort_optimizer_windows_open` | The window state in button mode. Refuses changes in sensor mode. |
| `binary_sensor.comfort_optimizer_windows_favorable` | On while opening the windows would help. Attribute `reason`. |
| `switch.comfort_optimizer_window_suggestions` | On by default. Off stops all three window notices (open, close with reminders, forgotten); the window state and the AC pause keep working. Home-wide. |
| `number.comfort_optimizer_max_temperature`, `_min_temperature_awake`, `_min_temperature_asleep`, `_away_max_temperature`, `_away_min_temperature`, `number.comfort_optimizer_humidity_goal` | The home's comfort values, live: a change is validated like the dialogs, stored and applied at once, with no reload. |
| `time.comfort_optimizer_sleep_start`, `_sleep_end`, `_quiet_start`, `_quiet_end` | The home's sleep hours and quiet hours, live. |
| `sensor.comfort_optimizer_cost_today` | Estimated HVAC and dehumidifier cost today, in Home Assistant's currency, from each zone's measured or estimated energy and the price in force at the start of each 15-minute step. Resets at local midnight. Attribute `price_fallback`: true while the plan borrows prices (see Price sources). |
| `sensor.comfort_optimizer_est_saved` | Est. saved today: the sum of the zones' Est. saved, over the zones that have a baseline. Unavailable while none has. |
| `sensor.comfort_optimizer_minutes_outside_today` | Minutes outside the comfort limits today, summed over the zones. |
| `sensor.comfort_optimizer_minutes_outside_month` | The same for this month. |

**Each zone**

| Entity | What it is |
|---|---|
| `switch.living_room_comfort_alerts` | On by default. Off stops this zone's comfort alert (see Notifications). |
| `number.living_room_max_temperature`, `_min_temperature_awake`, `_min_temperature_asleep`, `_away_max_temperature`, `_away_min_temperature`, `number.living_room_humidity_goal` | The zone's effective comfort values, live (the home's unless the zone overrides one). The `overridden` attribute says which. Changing one makes it a zone override, with no reload. |
| `time.living_room_sleep_start`, `_sleep_end` | The zone's effective sleep hours, live, with the same `overridden` attribute. Quiet hours are the home's only. |
| `button.living_room_reset_to_home_values` | Clears all of the zone's comfort overrides, so it follows the home's values. |
| `sensor.living_room_status` | The zone status (below). |
| `sensor.living_room_target_low` | The low end of the band applied now (unknown without a plan). |
| `sensor.living_room_target_high` | The high end, including any humidity adjustment. |
| `sensor.living_room_reason` | The plan's reason in plain text, for example "holding comfort range". Ends in " (prices estimated)" while the plan borrows prices (see Price sources). |
| `sensor.living_room_model_error` | The thermal model's 4-hour-ahead prediction error (a temperature difference). Diagnostic. |
| `sensor.living_room_est_saved` | Est. saved today: what the zone's own thermostat (and dehumidifier) would have cost minus what the zone actually cost, in Home Assistant's currency (see Est. saved). Unavailable until the zone has a baseline. |
| `sensor.living_room_minutes_outside_today` | Minutes outside the zone's limits today. |
| `sensor.living_room_minutes_outside_month` | The same for this month. |
| `button.living_room_resume` | Ends a manual-change pause now, or a hold on a thermostat turned off by hand (the plan is written at once, which turns it on). |
| `button.living_room_reset_learning` | Forgets the zone's samples and learned models. |
| `button.living_room_re_learn_baseline` | Learns the zone's baseline again (see Est. saved). |
| `switch.living_room_shadow_mode` | Plan and log without writing. On for a new zone. Turning it on writes the zone's safe band once (not while the windows are open, the zone is paused for a manual change, or the home is disabled or hands-off), so no pre-cool or coast setting is left behind. |

**Est. saved.** The baseline is what the zone did before the optimizer: the
thermostat's cool and heat setpoints (and the dehumidifier's target and on/off)
for each hour of a weekday and of a weekend day, taken as the usual value of the
last 28 days of the recorder's history of those devices. It is learned once,
when the zone's Shadow mode is first turned off (28 days ending then), and again
by the Re-learn baseline button, from the 28 days ending when Shadow mode was
last turned off (or now, while the zone is in Shadow mode). If the history
cannot be read the zone works as before without a baseline, and the next
turn-off of Shadow mode tries again. At every 15-minute step the optimizer
simulates that schedule with the zone's learned models: its own indoor
temperature (and humidity), restarted from the real ones at local midnight,
and the energy it would have used at the price in force. Est. saved is that
cost minus the zone's actual cost today. The attributes give the learned
`schedule`, `cool_fallback` and `heat_fallback` (no history for that mode, so
the comfort limit stands in), the history window (`source_start`,
`source_end`), `left_shadow_at`, and `dehumidifier_included`. A zone without a
dehumidifier, without a learned dehumidifier schedule or without a fitted
humidity model leaves the dehumidifier out of both sides (the attribute is
false). The sensor also runs while the zone is in Shadow mode, where the
optimizer changes nothing: it then compares the model with reality and should
sit near 0, which makes it a sanity check on the model.

**Status values**, highest priority first:

| State | Meaning |
|---|---|
| `hands_off` | The home is disabled or a hands-off switch is on. Nothing is written. |
| `error` | The cycle failed for this zone. The safe band is written, unless the windows are open or the zone is paused for a manual change. See the `last_error` attribute. |
| `stale_data` | No indoor temperature or thermostat update for the stale time, or no outdoor temperature at all. The safe band is written once (not while the windows are open). |
| `windows_open` | The home or this zone's windows are open. |
| `paused_manual` | Paused after a change made by hand, until `pause_until`. A thermostat turned off by hand holds the zone here with no end time (`held_off`), until it is turned on by hand (the usual pause then starts) or Resume is pressed. |
| `learning` | No model yet, a low-confidence model, seeding from the recorder, or no indoor reading yet. The planner keeps the full margin. |
| `shadow` | Shadow mode is on. |
| `active` | Planning and writing normally. |

The status sensor's attributes:

- `plan`: up to 144 steps (36 h), each `{t, low, high, t_pred, rh_pred,
  price}`. Not recorded in the database.
- `unit`: `F` or `C`, the unit of the plan's temperatures.
- `pause_until`: when a manual-change pause ends, or null.
- `held_off`: true while the thermostat is held off by hand (no end time).
- `occupied`: whether the zone counts as occupied.
- `comfort_at_risk`: true when the plan cannot keep the zone in its limits,
  or the last write was not applied.
- `last_error`: the last error, or null.
- `price_fallback`: true while the plan borrows prices for a step before the end of tomorrow.

**Minutes outside comfort** count time with the temperature outside the
limits, or humidity more than 5 points above the goal. They don't count while
the home is disabled or hands-off, in shadow mode, on stale data, while the
zone is paused for a manual change (the setting is the person's own, so no
comfort alert blames the HVAC for it), or while the windows are open.

**Repair issues:** "Electricity prices unavailable" (see above), and
"Thermostat settings not applied in zone ..." when a write failed twice or
the thermostat still showed other settings after a retry. Each clears on its
own once the problem is gone.

**Diagnostics:** the integration's diagnostics download holds the
configuration (people and notify targets redacted), each zone's model
parameters, last plan, the last 8 plans (time, mode, low, high, reason,
feasible; kept in memory only, so they start again after a restart), status
and pause, the window and monitor state, and the `price_fallback` flag.

## Replay tool

`tools/replay.py` replays recorded history through the core planner, to see
what the optimizer would have done and what it would have cost. It needs only
Python 3.14 and numpy, not Home Assistant. On Windows, `--tz` with an IANA
name also needs the `tzdata` package.

```sh
py -3.14 tools/replay.py --history history.csv --roles roles.json \
    --prices prices.csv --weather weather.csv --unit C --tz Europe/Amsterdam
```

It fits the models on the first 70% of the history's days, then simulates
the rest step by step and compares the simulated cost with what the house
actually used. `--json` prints the report as JSON. Run
`py -3.14 tools/replay.py --help` for every option.

Input files:

- `--history`: a CSV with the header `entity_id,state,last_changed`, as
  exported from Home Assistant's History panel. Times need an offset. An
  attribute series is written as rows whose entity id is
  `<entity>|<attribute>`, for example `climate.living_room|current_temperature`.
- `--roles`: JSON that maps history entity ids to roles (`t_in`, `rh_in`,
  `occupancy`, `rh_out`, `hvac_action`, `power`, `dehum_state`,
  `dehum_power`), plus `power_kind` (W, kW, Wh or kWh) when a power role is
  given (`dehum_power` is in W), and optional `rated_kw` and
  `dehum_rated_w`. `t_in` and
  `hvac_action` are required. For example:

  ```json
  {
    "entities": {
      "climate.living_room|current_temperature": "t_in",
      "climate.living_room|hvac_action": "hvac_action",
      "sensor.living_room_humidity": "rh_in",
      "sensor.hvac_power": "power"
    },
    "power_kind": "W",
    "rated_kw": 3.0
  }
  ```

- `--weather`, `--prices` and the optional `--dew`: CSVs with the header
  `time,value` (outdoor temperature, price per kWh as a step function, and
  outdoor dew point). Times are ISO 8601 with an offset. End each file with a
  row at the end of its range: weather and prices are never extrapolated.
- `--settings`: optional JSON of comfort settings (the setting names in
  `core/types.py` `ComfortSettings`, times as `"HH:MM"`).

**`--tz` is required for UTC exports.** The History panel writes UTC times
(`Z`), which say nothing about the home's time zone, so the sleep hours would
be wrong. Without `--tz` the tool takes the UTC offset of the earliest
history row; for an all-UTC history it exits with status 2 and asks for
`--tz` (`--tz UTC` is accepted).

Exit status: 0 when the replay ran, 1 when the models could not be fitted or
no step could be simulated (the report says why), 2 for bad input.

`--cross-check` also plans the same simulated house with the model without
stored heat, and reports the minutes outside comfort for both.

The replay advances the simulated house with the fitted model, so it cannot
show how accurate that model is. `tools/model_eval.py` does: on a copy of a
zone's `.storage/comfort_optimizer.*.samples` file it fits the models on the
data before each night and scores them on the following day.

```
py -3.14 tools/model_eval.py SAMPLES_FILE --from 2026-12-05
```

## Development

Requirements: Python 3.14 locally, plus key-based SSH access to an SSH host
with Docker for the full suite.

- **Core tests (local, pure Python):**
  `py -3.14 -m pytest tests/core tests/test_replay.py -q`
  (the core package and the replay tool).
  These need only `pytest`, `pytest-asyncio` and `numpy` in the local Python
  3.14, plus `tzdata` on Windows (it has no system time zone database):
  `py -3.14 -m pip install tzdata pytest pytest-asyncio numpy`.
  `custom_components/comfort_optimizer/core/` must not import Home
  Assistant.
- **All tests (remote container):** `tools/test.sh [pytest args]`.
  It copies the working tree to a fresh per-run directory
  (`<base>/runs/<run id>`) on an SSH host with Docker, and runs pytest in a
  throwaway, per-run container.
  - **Image:** tagged by a hash of `requirements_test.txt` and
    `Dockerfile.test` (`comfort-optimizer-test:<hash>`). It is built only when
    that tag is missing.
  - **Concurrent runs:** each run has its own directory and container. Runs
    with the same requirements share one image. Runs with different
    requirements use different images.
  - **Cleanup:** the run directory and the container are removed on exit,
    including Ctrl-C. No remote process is ever signalled. Ctrl-C during an
    image build can leave that build running on the host for a while (CPU
    only). It doesn't start a container. It normally doesn't tag an image
    either; if it does, that image is identical to what a normal build of the
    same files produces. Finished layers stay in the build cache. If the run
    directory can't be deleted, the script prints a warning naming it.
  - **Sweep:** each run also removes leftovers older than 24 h: run
    directories inside `<base>/runs/` and run containers (only names in the
    run-id format), and images of other hashes that no container uses. A
    leftover it can't delete produces a warning, not a failed run.
  - **Missing image:** a run that starts with an older-hash image more than
    24 h old, while another run with different requirements sweeps, can fail
    with `docker: Error response from daemon: No such image:
    comfort-optimizer-test:<hash>`. Re-run it. `docker run` uses
    `--pull=never`, so it never tries Docker Hub.
  - **Manual cleanup:** `docker image ls comfort-optimizer-test`, then
    `docker rmi comfort-optimizer-test:<hash>`.
  - **Exit status:**
    - 0-5: pytest's own exit code, passed through.
    - 1 or 2 can also come from a failed setup step (docker build, file
      transfer, remote mkdir/cd) before pytest runs; the stderr message says
      which.
    - 64: a missing or invalid `COMFORT_TEST_HOST` or `COMFORT_TEST_DIR`
      (nothing connected).
    - 78: refused on the host (missing parent directory, or a RAM-backed
      base).
    - 125-127: from docker (for example 125 for a missing image).
    - 130 or 143: interrupted by Ctrl-C or SIGTERM.
    - 255: an ssh failure (can't connect or authenticate).

  Two settings configure it, and both are required. Set them in the
  environment, or in `tools/test.local.env` (git-ignored; the script sources
  it when present), for example:

  ```bash
  COMFORT_TEST_HOST=myhost
  COMFORT_TEST_DIR=/mnt/user/<share>/comfort-optimizer-test
  ```

  Unusual values are rejected before anything connects:
  - `COMFORT_TEST_HOST`: the SSH host or SSH alias. It takes the form
    `[user@]host`, and each part must match `[A-Za-z0-9_][A-Za-z0-9._-]*`.
  - `COMFORT_TEST_DIR`: the absolute base directory on that host. It must be
    on the array/pool under `/mnt/` (on Unraid everything else is RAM), at least two
    levels below it (so not a bare `/mnt/user` or `/mnt/cache`), using only
    `[A-Za-z0-9._/-]`, with no empty, `.` or `..` components.

    On the host, it also refuses a base whose parent directory doesn't exist
    (the script creates only the base itself and `runs/` inside it), and a
    base on tmpfs, ramfs or rootfs, which is where paths land if the array is
    stopped or `/mnt/user` is unmounted.
- **CI:** GitHub Actions runs pytest on Python 3.14 and hassfest on every
  push and pull request. The HACS validator job runs too, but only while the
  repository is public (it cannot validate a private one).
- **Layout:** `custom_components/comfort_optimizer/core/` is the pure-Python
  logic (models, planner, prices, windows, occupancy), with only the standard
  library and numpy. The rest of the package is the Home Assistant layer
  (config flow, coordinator, zones, device writes, entities). `tools/replay.py`
  drives the core without Home Assistant.

The test harness is `pytest-homeassistant` (published by Home Assistant core),
pinned to the release that bundles Home Assistant 2026.11.3. The older
`pytest-homeassistant-custom-component` package stopped at Home Assistant
2026.10.4 and is deprecated upstream.

### Home Assistant test harness on Windows

Tried on 2026-12-02 (Windows 11, Python 3.14.10): `requirements_test.txt`
installs cleanly into a venv, but pytest cannot load the harness plugin.
`homeassistant.runner` imports `fcntl`, which does not exist on Windows
(`ImportError: Error importing plugin "pytest_homeassistant.plugins": No module
named 'fcntl'`). So HA-layer tests (anything using the `hass` fixture) run only
through `tools/test.sh` and CI. Do not install the harness into the Python you
use for local core tests: once installed, the plugin fails every pytest run on
Windows.

## License

MIT. See [LICENSE](LICENSE).
