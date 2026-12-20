# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.3.1] - 2026-12-20

### Fixed

- The zone card showed the indoor and outside temperature in Celsius on a
  Fahrenheit home (and the reverse on a Celsius home).

## [0.3.0] - 2026-12-20

### Changed

- The thermal model now also tracks the heat stored in the house (walls,
  floors, furniture), which follows the indoor temperature over about 12
  hours. Each nightly fit tries the model with and without it and keeps it
  only when it is at least as accurate. It improves forecasts after the
  weather turns. The planner, the unoccupied setback and Est. saved use it.
- `sensor.<zone>_model_error` has two new attributes, `stored_heat_used` and
  `simple_model_error` (the error without stored heat).
- Planning takes longer (about 1.6 times) while stored heat is used.
- Going back to an earlier version makes it discard the saved zone model: it
  learns again from the kept samples, and the zone returns to Shadow mode.

### Added

- `tools/replay.py --cross-check` also plans the simulated house with the
  model without stored heat.
- `tools/model_eval.py` compares both models on a zone's saved samples.

## [0.2.0] - 2026-12-13

### Added

- A dashboard, added from **Settings > Dashboards > Add dashboard** with the
  Comfort Optimizer strategy: a home card, one card per zone and an add-zone
  card, with steppers, switches, a plan timeline, and edit and add-zone
  sheets. Changing things needs an administrator.
- Live comfort entities: `number` entities for the temperature limits and the
  humidity goal and `time` entities for sleep and quiet hours, for the home
  and for each zone (the zone's effective value, with an `overridden`
  attribute). A change applies at once with no reload, and is checked like the
  dialogs. A "Reset to home values" button per zone clears its overrides.
- A home-wide "Window suggestions" switch and a per-zone "Comfort alerts"
  switch, both on by default, to turn notices off without touching control.
- Est. saved sensors (home and per zone): what the zone's own thermostat
  would have cost, from its recorder history before the optimizer took
  control, simulated at the same weather and prices, minus the actual cost.
  The dehumidifier is included when the zone has one with a usable history and
  a learned humidity model; otherwise it is left out of both sides and the
  `dehumidifier_included` attribute says so. In shadow mode the sensor should
  sit near 0, as a check on the model. A "Re-learn baseline" button learns the
  baseline again.
- A cost per zone, as well as the home's.
- A websocket API for the dashboard (get, update home, add, update and remove
  zone). Only `get` is open to non-administrators, with sensitive fields left out.

### Changed

- Documented: the comfort alert ignores quiet hours (it is urgent); only the
  window notices follow them. This was already the behavior.
- Config validation is shared by the dialogs, the live entities and the
  websocket API. The dashboard now checks every value with the dialogs' own
  selectors (range, type, options and entity type) and shows a refused value
  under its field, so it can no longer save, for example, a stale time of 0.
- The dashboard refreshes by itself after a zone is added or removed (the
  refresh event is now sent for every dashboard, not only the default one).
- Saving the Configure dialog or a zone's Reconfigure dialog no longer turns
  the Window suggestions or Comfort alerts switch back on.
- A failure while estimating Est. saved is logged and never affects control.
- The dashboard files being served, or the resource registered, failing no
  longer stops the home from being set up.

## [0.1.4] - 2026-12-05

### Changed

- A thermostat turned off by hand now stays off. Before, the zone paused for
  the manual-change time (3 hours by default) and then turned the HVAC back on.
  Now the zone stays paused (`paused_manual`, attribute `held_off`) until the
  thermostat is turned on by hand, when the usual pause starts, or **Resume**
  is pressed. A "Hours to pause after a manual change" of 0 still turns manual
  detection off.

### Fixed

- The safe band (disabling the integration, stale data, an error, shadow mode
  turned on) no longer turns on a thermostat that reads off. It only did so
  for an "off" that someone else set; the "off" for open windows is still ours
  and still comes back.

## [0.1.3] - 2026-12-05

### Fixed

- A window notification button ("I opened them" / "I closed them") now shows
  on the windows-open switch and the zone status at once. Before, both waited
  for the next 15-minute cycle, so the switch looked like the tap had failed.

## [0.1.2] - 2026-12-05

### Fixed

- "(prices estimated)" and `price_fallback` no longer show every afternoon and
  evening when the price sensor publishes today and tomorrow. The 36-hour plan
  runs past the end of tomorrow then; those hours are still estimated from the
  last known day, but only a gap before the end of tomorrow is reported.

## [0.1.1] - 2026-12-05

### Added

- Brand icon (`brand/icon.png` and `icon@2x.png`), shown by Home Assistant and HACS.

## [0.1.0] - 2026-12-05

First release. Requires Home Assistant 2026.11.0 or newer.

### Added

- **Home and zones.** One config entry per home holds the shared roles
  (weather, price source, outdoor sensors, air quality, people and notify
  method, hands-off switches, home window sensors) and the comfort settings.
  Zones are config subentries, each with its own thermostat, optional
  temperature, humidity, power, window and occupancy sensors, optional
  dehumidifier and fan speed control, and optional comfort overrides. Zones
  can be added, changed (including a device swap that keeps the zone's
  entities and history) and removed from the UI. After a thermostat swap the
  model stays low-confidence for planning until 7 days of samples have been
  collected since the swap.
- **Price sources:** a price sensor with a forecast in its attributes, a rate
  schedule of named periods entered in the UI (weekdays, times and optional
  seasonal dates; each 15-minute step is priced at its start), or a flat
  price. The cost of each sampled step uses the price in force at the
  step's start. Missing future prices fall back to the
  same wall-clock time on the nearest covered day; while they do, the cost
  and status sensors carry `price_fallback: true` and the reason ends in
  " (prices estimated)".
- **Learned models per zone:** a thermal model and a humidity model, fitted
  by least squares on a rolling store of 15-minute samples (120 days),
  seeded from the recorder and refitted daily at 03:30. Model quality is the
  4-hour-ahead prediction error over the last 7 days.
- **Planner:** a dynamic program over indoor temperature that plans 36 hours
  in 15-minute steps every 15 minutes. It keeps each zone inside its comfort
  limits first, then minimises cost by pre-conditioning and coasting. The
  safety margin scales with model quality (1.5 F down to 0.5 F). Supports
  heat/cool range thermostats and single-setpoint thermostats.
- **Humidity handling:** a dehumidifier runs to hold the humidity goal,
  preferring cheap hours; without one, cooling may go a little further (and
  the fan run low) only while the zone is already cooling for temperature.
  An always-on thermostat fan is set back to an automatic mode.
- **Occupancy:** optional per-zone setback while unoccupied, capped by a
  recovery time target, with a bedroom option for the sleep hours.
- **Device writes:** a minimum change and a minimum interval between writes
  (a comfort-protecting change skips the interval, not the minimum change),
  clamping to the device's capabilities, verification with one retry and a
  repair issue, a 3-hour pause after a manual change at the thermostat, and
  a safe band on stale data, errors, disabling and unloading.
- **Window advice:** open and close notices (with companion app buttons in
  button mode), a "Not now" snooze, close reminders, a forgotten-tap reminder
  and auto-clear, contact sensor support, and the HVAC turned off while open
  with the previous mode restored afterwards. A zone's own window sensors
  pause only that zone. While disabled, closing the windows restores the
  previous mode and writes the safe band once; while hands-off the mode is
  kept until control returns (a zone turned on by hand meanwhile is turned
  off again if the windows are still open); unloading or removing the integration
  restores it when the windows read closed (else a warning).
- **Notifications** through a notify script (fields `people`,
  `presence_filter`, `title`, `message`, `actions`) or notify services, in
  plain ASCII. A comfort alert after 30 minutes outside the limits (not
  counted during a manual pause). No
  window notices while the home is disabled (hands-off still sends them).
- **Shadow mode** per zone, on for new zones: plan and log without any device
  calls. Turning it on leaves the safe band once, as disabling does.
- **Entities:** enabled and windows-open switches, a windows-favorable binary
  sensor, cost today (HVAC and dehumidifier) and minutes outside comfort (today and month) for the
  home; status (with the plan as an attribute), target low and high, reason,
  model error, minutes outside, resume and reset-learning buttons and a
  shadow-mode switch for each zone.
- **Storage** per zone (samples, models, runtime state) and per home. The
  large samples file is saved after a 60 s delay and the home's monitor and
  cost churn after 30 s (the enabled flag, the window state with the stored
  modes, a manual pause and shadow mode are saved at once); pending saves are written
  at unload, and removing a zone or the integration cancels them, so no
  file comes back.
- **Diagnostics** download, with people and notify targets redacted, and
  each zone's last 8 plans (memory only).
- **Repair issues** for an unavailable price source and for thermostat
  settings that were not applied.
- **Replay tool** (`tools/replay.py`): replays recorded history through the
  core planner and compares the simulated cost with the actual one.

[0.1.4]: https://github.com/zybron/ha-comfort-optimizer/releases/tag/v0.1.4
[0.1.3]: https://github.com/zybron/ha-comfort-optimizer/releases/tag/v0.1.3
[0.1.2]: https://github.com/zybron/ha-comfort-optimizer/releases/tag/v0.1.2
[0.1.1]: https://github.com/zybron/ha-comfort-optimizer/releases/tag/v0.1.1
[0.1.0]: https://github.com/zybron/ha-comfort-optimizer/releases/tag/v0.1.0
