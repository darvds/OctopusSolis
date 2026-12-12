# Solis Octopus

One [pyscript](https://github.com/custom-components/pyscript) app for Home Assistant that runs a **Solis** home battery for everything **Octopus** (and **Axle Energy**) related. It controls the inverter **locally**, through the [Solis Modbus](https://github.com/Pho3niX90/solis_modbus) integration's entities. Nothing goes through SolisCloud.

It replaces three separate apps, which each drove the inverter on their own:

- [Solis EV-Follow](https://github.com/darvds/SolisOctopusEVFollow): charge the battery while the car is really being smart-charged.
- [Octopus Happy Hour](https://github.com/darvds/OctopusHappyHour): charge during Happy Hours / Power Ups, boost the Cosy hot water, run your actions.
- [Solis Power Down](https://github.com/darvds/SolisOctopusPowerDown): export during Octopus Power Down sessions, a daily peak window and around Axle Energy events.

[Cosy WC Tuner](https://github.com/darvds/OctopusCosyWCTuner) never touches the battery, so it stays a separate app.

## Why one app

Separately, the three apps could get in each other's way:

- **Wiped slots.** EV-Follow cleared Happy Hour's charge slot every time it restarted.
- **Charging and exporting at once.** A happy hour or EV dispatch during the peak window left the inverter with a charge slot and a discharge slot at the same time.
- **Axle ignored.** Only Power Down stayed off the inverter during Axle events.
- **Lost switch changes.** Each app read the 12 slot on/off states and then wrote its own. Two apps doing that at once could undo each other's change.
Now one app decides what every slot should hold, in one pass, with one priority order. It sends the changes to the inverter in one batch, with a lock around every write.

## Priority

| | Feature | What happens |
|---|---|---|
| 1 | **Axle Energy event** | Depends on your Axle mode (see [Axle Energy](#axle-energy)). With **Self-Dispatch** the app tops the battery up just before an Axle export event, exports during it, and pauses EV and happy hour charging into it. With **Events Only** Axle drives the battery, and the app makes no inverter writes during the event and its grace period. |
| 2 | **EV-Follow charging** | While the car is smart-charging, the battery charges too, and any export window it overlaps is paused for those half-hours. |
| 3 | **Octopus Power Down** | Exports everything above the evening reserve. It beats happy hour charging if they ever overlap. |
| 4 | **Happy Hour / Power Up** | Charges at full speed and pauses any overlapping peak export. It can charge alongside EV-Follow. |
| 5 | **Daily peak export** | Exports what's spare in the peak window (e.g. 16:00–19:00). |
| 6 | **Core overnight window** | Always programmed in its own charge slot. |

Before an Axle export event or a Power Down session, earlier export windows **hold battery back** for it. That covers as much as the battery could export at full power, and shows as `held_for_power_down_kwh`. A Power Down session always exports at least `min_export_kwh` (0.5 kWh) to earn its token. When there isn't enough spare, it gives up battery held for later windows and the evening reserve for it, down to the floor. That release shows as `released_for_min_export_kwh`.

## The features

**EV-Follow (charge slot 2).** Octopus bills a half-hour at the cheap rate when a dispatch is scheduled in any part of it **and** the car charges in it. So the battery charges in a half-hour only when both hold:
- the dispatch sensor's `planned_dispatches` (or started/completed dispatches) has a dispatch in that half-hour, and
- the charger draws current in it, for at least `debounce_seconds`.

The charger reading only confirms the car really charges in a scheduled dispatch; it's never a reason to charge on its own. The slot is set to the current half-hour, and the next half-hour is never booked ahead: it's added on the first check inside it, once the car is seen charging there and a dispatch is scheduled in it. Charging that carries on across the boundary doesn't wait for `debounce_seconds` again. When the car stops, the battery finishes the half-hour (it's already cheap) and then stops. If the dispatch schedule can't be read, the battery doesn't charge. The core window `23:30-05:30` lives in charge slot 1.

**Happy Hour / Power Up (charge slot 3).** Booked sessions, plus Weekend Happy Hours booked automatically if `auto_join` is on, are charged at `charge_current` up to `charge_soc`. When one starts, the Cosy hot water is boosted, your `start_actions` run and you get a notification. `end_actions` run when it ends.

**Renault car charge schedule (optional).** With a `renault:` section, the car's charge schedule is moved into each happy hour, `prepare_minutes` (10) before it starts, so the car charges on the free electricity. When the happy hour ends, or is cancelled, the schedule goes back to `normal_window` (`23:30-05:30` by default). See [Renault](#renault).

**Export (discharge slot 1).** Power Down sessions (joined automatically) and the daily peak window. For each window the app predicts:
- house load, from your load sensor's history at that time of day
- solar, from an optional Solcast forecast
- the battery at the start
- the reserve the house needs until the cheap window

Everything above the reserve is exported, capped by your inverter, battery current and export limit. The export isn't spread thinly over the window. While a Solis timed discharge slot runs, the battery holds the slot's current, and the grid covers any house load above it. A slow, spread-out discharge would import every time the kettle or oven went on. Instead:
- the inverter stays in **self-use** for the first part of the window, so the battery covers the house as usual
- it discharges at **full rate** for the last part (up to your export limit plus the house), timed so the battery reaches the reserve as the window ends

So the grid only covers house load above roughly the full discharge rate. The planned full-rate part shows as `export_window` (the session itself is `window`).

The slot is written `prepare_minutes` before the window, starting at the full-rate part. Every minute it's re-planned from the real SOC. Before the full-rate part begins, its start moves if the house uses more or less than predicted. It isn't moved later while the slot can still run at `export_keep_start_rate` of full rate from the start already written, so the inverter isn't rewritten for every 1% of SOC. Once the full-rate part is running, its start stays put and only the current is adjusted, so the battery ends at the reserve.

The slot's stop SOC is `stop_soc_margin` (3%) below that finish. At the floor (`floor_soc`, or `min_cut_off_soc` if that's higher: 7%, the lowest Solis accepts) there's no margin: the stop SOC is the floor and the export finishes there. When a Solis timed discharge reaches its stop SOC before the slot ends, the battery idles and the grid covers the house for the rest of the slot. So the app ends the export itself when the battery reaches the planned finish, switching back to self-use, and the inverter's stop SOC is only a fail-safe.

**Axle Energy.** See [Axle Energy](#axle-energy) below.

**Fail-safe.** Every slot has a fixed time window and stop SOC, so the inverter starts and stops by itself. If Home Assistant, pyscript or the Modbus link goes down, nothing runs past its window.

## Axle Energy

The app reads the [Axle Energy integration](https://www.home-assistant.io/integrations/axle_energy/)'s event type, start and end sensors. How it acts on them depends on the mode you've picked in your Axle account settings. Axle's article *Self-Dispatch Mode: How it Works* explains the modes:

| Axle mode | Who drives the battery | Set in this app |
|---|---|---|
| **Self-Dispatch** | You. Axle *"doesn't send any commands to your inverter… no forced discharges, and no changes to your settings or modes."* | `axle: control: true` |
| **Events Only** | Axle *"send[s] commands to start your export at the beginning of an event and reset[s] your battery at the end."* | `axle: control: false` (the default) |

In both modes Axle pays the same way: it credits *"whatever you export to the grid during the scheduled event window"*. Standard events are announced the day before, and short-notice events, which you opt into, come 2 hours ahead. Event times never change once an event has started.

**With `control: true` (Self-Dispatch)**
- **Export events** are planned like any other export window and written `prepare_minutes` before the event. The battery exports everything above the **floor** (`battery.floor_soc`), at full rate towards the end of the event (self-use before that), capped by your inverter, battery current and export limit.
  - The usual evening reserve isn't kept, because Axle's payment per kWh normally beats what the evening costs. Set `keep_evening_reserve: true` to keep it.
  - Battery is still held back for a later Power Down session before the cheap window.
- **Before an event**, earlier peak and Power Down windows hold back what the event can export.
- **Pre-charge** (`pre_charge`, on by default). If the battery won't hold enough at the event start to export at full rate for the whole event, the app charges the shortfall from the grid just before the event, in its own charge slot (`slots: axle_charge`, slot 4).
  - It works out what the event can export: the full discharge rate (your export limit plus the house, capped by the inverter and battery current), for the length of the event, on top of where the export finishes (the floor, or the evening reserve with `keep_evening_reserve`).
  - It compares that with the battery it predicts at the event start, and charges the difference at `pre_charge_current`, up to the SOC that covers it.
  - The charge is timed to **end as the event starts**, starting as late as it can (on a 5-minute step). Charging *during* the event would cancel out export at the meter. While the slot runs, the grid covers the house, so the battery stops draining too.
  - It charges at whatever the rate is. At Axle's £1/kWh, even peak-rate electricity (~36p, ~40p after losses) leaves about 60p/kWh.
  - The slot is written `prepare_minutes` ahead and sized from the latest SOC. Before it starts it can move earlier, but never later, and it's dropped if the charge is no longer needed. Once it's running it stays until the event, holding the battery at the target SOC if it gets there early.
  - Shortfalls under `pre_charge_min_kwh` (0.5 kWh) are ignored. A short-notice event charges as much as fits before it starts.
  - It never charges from the grid during a Power Down session (it waits until the session ends), and a peak export it overlaps is paused.
  - The plan shows as `pre_charge_*` (and `battery_at_start_without_pre_charge_kwh`) on `sensor.solis_power_down`, and as `axle_pre_charge` on both sensors. You get one notification when it's armed.
- **During an export event**, EV-Follow doesn't start or extend its slot. A half-hour that's already running finishes at the event start. A happy hour charges right up to the event start, then stops.
- **Import events** pause exports. Charging (EV, happy hour) carries on as normal.
- When the event ends, normal planning resumes straight away, with no grace period.

**With `control: false` (Events Only)**, the app holds battery back before export events and makes no inverter writes during any Axle event plus `grace_minutes`. The one exception is switching off one of its own slots that would otherwise still be running.

> **Match the app to your Axle mode.** Never set `control: true` while Axle is still in Events Only, or both will drive the battery. Switch Axle to Self-Dispatch first (Axle account → Settings), then set `control: true`. Axle advises against switching modes often.

## Renault

The app sets the car's charge schedule with the Renault integration's `renault.charge_set_schedules` action:

- During a happy hour (from `prepare_minutes` before it), the schedule is the happy hour, rounded out to the car's 15-minute steps. Back-to-back happy hours are one schedule.
- The rest of the time, it's `normal_window`. That's also written once at startup, and again when the clocks change: Renault schedules are in UTC, so 23:30 is `T22:30Z` in summer and `T23:30Z` in winter.
- The same window is set for every day of the week, in one schedule (`schedule_id`). Other schedules on the car aren't touched.
- Only changes are sent. A failed write is retried every `retry_minutes`. After 3 failures you get one notification.
- You're told when the schedule is restored after a happy hour, and the happy hour notifications mention the car.

Set up:

1. Add the [Renault integration](https://www.home-assistant.io/integrations/renault/).
2. Set the car's charge mode to **schedule mode** (the integration's charge mode select, or the My Renault app). In "always charge" mode the car ignores schedules.
3. Find the car's **device ID**: Settings → Devices & services → Renault → your car. It's the last part of the page's URL (`/config/devices/device/<device id>`). Put it in `renault: vehicle`.
4. Check which schedule number your normal 23:30-05:30 schedule is (usually 1), and set `schedule_id` if it isn't.

Your charger has to let the car charge during the happy hour too. If Octopus controls it (Intelligent Octopus), you may need a `start_actions` entry to turn it on, like the commented example in [`configuration.example.yaml`](configuration.example.yaml).

The car's current schedule shows in the `car_schedule` attribute of `sensor.octopus_happy_hour`.

## Solis Modbus

The app drives the inverter only through the [Solis Modbus](https://github.com/Pho3niX90/solis_modbus) integration's *Grid Time of Use* entities. For slot `N`, with the prefix `solis`:

| | Charge slot | Discharge slot |
|---|---|---|
| Window | `time.solis_grid_time_of_use_charge_start_slot_N` / `..._charge_end_slot_N` | `time.solis_grid_time_of_use_discharge_start_slot_N` / `..._discharge_end_slot_N` |
| Current (A) | `number.solis_grid_time_of_use_charge_battery_current_slot_N` | `number.solis_grid_time_of_use_discharge_battery_current_slot_N` |
| Stop SOC (%) | `number.solis_grid_time_of_use_charge_cut_off_soc_slot_N` | `number.solis_grid_time_of_use_discharge_cut_off_soc_slot_N` |
| On/off | `switch.solis_grid_time_of_use_charging_period_N` | `switch.solis_grid_time_of_use_discharge_period_N` |

- Writes use the standard `time.set_value`, `number.set_value` and `switch.turn_on` / `turn_off` actions, one at a time, under one lock.
- A slot is switched off before it's cleared, and only switched on once its window, current and SOC are written. A failed write stops the batch, so a half-written slot is never switched on. It's retried at the next check.
- Every check, the app compares its slots' switch, current and stop SOC with what Solis Modbus shows. If something else changed them (Axle, the Solis app, a write that didn't take), the slot is rewritten and the change is logged. It waits 90 s after a write before checking, and stops after 3 rewrites in a row of the same difference, in case the inverter won't take a value.
- Switches already in the right state aren't written again. Solis Modbus keeps the other slots' on/off bits as they are.
- Entities created by older Solis Modbus versions keep their old IDs (e.g. `switch.solis_solis_grid_time_of_use_charging_period_1`). When the exact ID isn't there, the app uses the one entity whose ID ends the same way, and logs which one.
- The prefix comes from the inverter's device name in Solis Modbus. It's found automatically from `time.*_grid_time_of_use_charge_start_slot_1`. With more than one inverter, set `inverter_prefix`.
- At startup the log says whether every slot entity the app needs was found. The prefix in use shows in the `inverter_prefix` attribute of `sensor.solis_octopus`.

### Moving over from the SolisCloud version

1. Install and set up Solis Modbus, and check the *Grid Time of Use* entities above show your current slots.
2. Remove `key_id`, `secret`, `username`, `password`, `plantId`, `inverter_sn` / `inverter_id` and `sync_inverter_time` from the `solis_octopus:` block. They're ignored now. Solis Modbus syncs the inverter clock itself.
3. Restart with `diagnostics_only: true` and check the log, as below.
4. Optionally, revoke the SolisCloud API key, so nothing else can change the inverter from the cloud.

## Requirements

- Home Assistant with [pyscript](https://github.com/custom-components/pyscript) (HACS).
- A Solis hybrid inverter:
  - **6-slot "Grid Time of Use" firmware** (HMI ≥ `4B00`)
  - **time-of-use / timed charge-discharge enabled**
- The [Solis Modbus](https://github.com/Pho3niX90/solis_modbus) integration (HACS), connected to the inverter (e.g. over a Modbus TCP data logger or an RS485 adapter):
  - **not** in essential-only / read-only mode, so the slot entities exist and can be written.
  - Its clock sync on (the default), so the inverter's clock matches Home Assistant's.
- The [Octopus Energy integration](https://github.com/BottlecapDave/HomeAssistant-OctopusEnergy):
  - **EV-Follow:** the intelligent dispatching sensor set to "started dispatches only".
  - **Happy Hour:** the power up events entity **enabled**. It's disabled by default.
  - **Power Down:** Octoplus enrolment.
- For Axle: the Axle Energy integration.
- For the prediction: a house load sensor with long-term statistics, and a battery SOC sensor.

Each feature can be switched off. Leave its section out, or set `enabled: false`.

## Moving over from the three apps

1. Copy `pyscript/apps/solis_octopus.py` to `<config>/pyscript/apps/`.
2. **Delete** `solis_ev_follow.py`, `octopus_happy_hour.py` and `solis_power_down.py` from `<config>/pyscript/apps/`.
3. In `configuration.yaml`, replace their three blocks with one `solis_octopus:` block. [`configuration.example.yaml`](configuration.example.yaml) shows every option. The settings keep their old names inside each section. These ones moved:

   | Old | New |
   |---|---|
   | `ev_slot` / `charge_slot` / `discharge_slot` | `slots: ev / happy_hour / export` |
   | `battery_capacity_kwh` | `battery: capacity_kwh` |
   | `battery_voltage` / `battery_voltage_sensor` | `battery: voltage` / `voltage_sensor` |
   | `peak_export`, `peak_window`, `peak_export_rate`, `peak_export_switch`, `notify_peak` | `peak_export: enabled, window, rate, switch, notify` |
   | `axle_events`, `axle_event_*_sensor`, `axle_grace_minutes` | `axle: enabled, event_*_sensor, grace_minutes` |
   | `clear_other_slots` (EV-Follow) | `slots: clear_other_charge_slots` (off by default) |

4. Restart Home Assistant with `diagnostics_only: true`. The app then logs what it *would* write, boost and run, without changing anything. Check the log and `sensor.solis_octopus` for an evening, then set it to `false` and restart.

Your dashboards keep working. `sensor.solis_ev_charge_slot`, `sensor.octopus_happy_hour` (+ `binary_sensor.octopus_happy_hour_active`) and `sensor.solis_power_down` (+ `binary_sensor.solis_power_down_active`) keep their names.

## Configuration

**Top level**

| Option | Default | Description |
|---|---|---|
| `inverter_prefix` | auto | Solis Modbus entity ID prefix: `solis` for `time.solis_grid_time_of_use_charge_start_slot_1`. Only needed with more than one inverter. |
| `inverter_control` | `true` | `false` to never write the inverter (happy hour boosts, actions and the car schedule still run) |
| `inverter_timezone` | HA time zone | Time zone of the inverter clock and slots |
| `core_window` | `23:30-05:30` | Octopus cheap overnight window |
| `notify_service` | none | e.g. `notify.mobile_app_phone`, or a list |
| `notify_data` | none | Extra `data` for notifications |
| `diagnostics_only` | `false` | Log instead of writing, boosting or running actions |
| `startup_delay_seconds` | `60` | Wait for other integrations after startup |
| `control_retries`, `verify_readback` | `3`, `false` | Retries per entity write, and whether to check the entity's state after writing |

**`slots:`**

| Option | Default | Description |
|---|---|---|
| `core` | `1` | Charge slot for the core window |
| `ev` | `2` | Charge slot for EV-Follow |
| `happy_hour` | `3` | Charge slot for happy hours |
| `export` | `1` | Discharge slot for exports |
| `axle_charge` | `4` | Charge slot for the Axle pre-charge (`axle: control: true` with `pre_charge` on) |
| `clear_other_charge_slots` | `false` | Clear unused charge slots once at startup. Leave it off if Axle or anything else uses them. |

**`battery:`**

| Option | Default | Description |
|---|---|---|
| `soc_sensor` | **required for exports** | Battery SOC (%) |
| `capacity_kwh` | `10` | Usable capacity |
| `floor_soc` | `15` | Lowest SOC an export discharges to |
| `min_cut_off_soc` | `7` | Lowest stop SOC the inverter accepts in a discharge slot. Solis refuses anything lower and keeps the slot's old value, so the slot's stop SOC is never written below this. |
| `core_charge_soc` | `100` | SOC reached by the end of the cheap window |
| `load_power_sensor` | none | House load (W or kW) for the history |
| `history_days` | `14` | Days of history to average |
| `default_load_kw` | `0.5` | Load for hours without history |
| `reserve_margin` | `1.2` | Multiplier on the evening load |
| `solar_forecast_sensors` | none | Solcast `detailedForecast` sensors |
| `voltage_sensor` / `voltage` | none / `51.2` | Battery voltage, used to convert kW to amps |
| `max_discharge_kw` | `5.0` | Inverter / battery limit |
| `max_discharge_amps` | `100` | Discharge current limit |
| `export_limit_kw` | `3.68` | Your export limit |
| `discharge_efficiency` | `0.95` | Battery-to-AC efficiency |
| `charge_efficiency` | `0.95` | AC-to-battery efficiency, for sizing the Axle pre-charge |
| `min_export_kw` | `0.2` | Only export when it exports at least this rate |
| `export_start_step_minutes` | `5` | The full-rate export starts on a multiple of this many minutes |
| `stop_soc_margin` | `3` | The slot's stop SOC sits this many % below where the export plans to finish (never below `floor_soc`), so the app ends the export, not the inverter. Not used when the export finishes at the floor. |
| `export_keep_start_rate` | `0.8` | Keep an already-written start while the slot can still run at this share of full rate from it |
| `current_step_amps` | `5` | Minimum change before the current is rewritten |
| `prepare_minutes` | `15` | Write the discharge slot this long before a window |

**`ev_follow:`**

| Option | Default | Description |
|---|---|---|
| `dispatch_sensor` | **required** | `binary_sensor.octopus_energy_<id>_intelligent_dispatching` |
| `charger_switch` | `switch.hypervolt_charging` | Charger on/off |
| `charger_current` | `sensor.hypervolt_charger_current` | Charger current (A) |
| `min_current_amps` | `3` | Minimum current that counts as charging |
| `debounce_seconds` | `60` | How long charging must last before the battery starts |
| `manage_core_slot` | `true` | Program the core window |

**`happy_hour:`**

| Option | Default | Description |
|---|---|---|
| `power_up_events_entity` | **required** | `event.octopus_energy_<account>_octoplus_power_up_events` |
| `weekend_happy_hours_entity` | derived | Token count sensor |
| `auto_join` | `false` | Book available Weekend Happy Hours while you have tokens |
| `join_selection` | `earliest` | `earliest` or `latest` |
| `battery_charge` | `true` | Charge the battery during happy hours |
| `charge_current`, `charge_soc` | `100`, `100` | Charge current (A) and target SOC |
| `prepare_minutes` | `5` | Write the charge slot this long before |
| `heat_pump_id` / `water_heater_entity` | none | The Cosy water heater |
| `hot_water_boost`, `hot_water_temperature` | `true` with a water heater, `50` | Boost during happy hours |
| `start_actions`, `end_actions` | none | HA actions to run |
| `notify_scheduled`, `notify_end` | `true`, `true` | Notify on booking and at the end |

**`renault:`**

| Option | Default | Description |
|---|---|---|
| `vehicle` | **required** | The car's device ID in the Renault integration |
| `name` | `Car` | Used in logs and notifications, e.g. `Renault 5` |
| `schedule_id` | `1` | The car's charge schedule to rewrite |
| `normal_window` | `core_window` | Schedule outside happy hours |
| `prepare_minutes` | `10` | Move the schedule this long before a happy hour |
| `retry_minutes` | `5` | Wait between retries after a failed write. Moving into a happy hour always retries this often. |
| `max_retry_minutes` | `60` | Going back to the normal window backs off while Renault's servers keep failing: 5, 10, 20, 40 minutes, then hourly |
| `notify` | `true` | Notify when the schedule is restored, and when it can't be set |

**`power_down:`**

| Option | Default | Description |
|---|---|---|
| `power_down_events_entity` | **required** | `event.octopus_energy_<account>_octoplus_power_down_events` |
| `auto_join` | `true` | Join every available session |
| `min_export_kwh` | `0.5` | Always export at least this much in a session, so it earns the session's token. When there isn't enough spare battery, the app gives up what it held back for later windows and the evening reserve, down to the floor, so the evening may need more from the grid. `0` turns this off. |
| `baseline_entity` | none | The Octopus integration's Power Down baseline sensor, e.g. `sensor.octopus_energy_electricity_<serial>_<mpan>_octoplus_power_down_baseline` (disabled by default in that integration: enable it under its device). Each half-hour of the next joined session then exports at least its baseline plus `baseline_margin_kwh`, so net usage stays negative: the export runs at a steady rate from the start of the session, using the evening reserve and battery held for later windows if needed (down to the floor). If that still isn't enough, the session is planned as usual and `baseline_covered` is `false`. |
| `baseline_margin_kwh` | `0.1` | Extra export per half-hour on top of the baseline, for load spikes the battery's discharge current doesn't cover |
| `cover_baseline` | `true` if `baseline_entity` is set | Turn the baseline cover off without removing the entity |

**`peak_export:`**

| Option | Default | Description |
|---|---|---|
| `window` | `16:00-19:00` | Daily peak window |
| `rate` | `16` | Peak export rate (p/kWh), used for the value estimate |
| `switch` | none | `input_boolean` that turns peak exports off when it's off |
| `notify` | `false` | Notify when a peak export is armed |

**`axle:`**

| Option | Default | Description |
|---|---|---|
| `event_type_sensor` | `sensor.axle_energy_event_type` | Axle event type (`export` / `import`) |
| `event_start_sensor` | `sensor.axle_energy_event_start` | Axle event start |
| `event_end_sensor` | `sensor.axle_energy_event_end` | Axle event end |
| `control` | `false` | `true` if your Axle account is in **Self-Dispatch** mode: the app exports during Axle export events. `false` for **Events Only**: Axle drives the battery and the app stands aside. |
| `keep_evening_reserve` | `false` | With `control: true`: keep the evening reserve during Axle exports instead of exporting down to the floor |
| `pre_charge` | `true` | With `control: true`: top the battery up from the grid just before an Axle export event, so it can export at full rate for the whole event. See [Axle Energy](#axle-energy). |
| `pre_charge_current` | `battery.max_discharge_amps` | Charge current (A) for the pre-charge, capped at `max_discharge_kw` |
| `pre_charge_min_kwh` | `0.5` | Don't pre-charge for a smaller shortfall than this |
| `pre_charge_step_minutes` | `5` | The pre-charge starts on a multiple of this many minutes |
| `grace_minutes` | `10` | With `control: false`: stay off the inverter this long after an event |

## Monitoring

- **`sensor.solis_octopus`**
  - **State:** `idle`, `charging` (EV, happy hour or Axle pre-charge), `exporting` or `axle_event`.
  - **Attributes:**
    - `decision`: e.g. "export paused: EV charging"
    - `slots`: what each slot holds
    - which features are on
    - any slot config problems
- **`sensor.solis_power_down`** (+ `_active`): the export plan.
  - **States:** `planned`, `armed`, `exporting`, `paused`, `no_spare_energy`, `axle_upcoming`, `axle_event`.
  - **Attributes:** the prediction, `held_for_power_down_kwh`, `estimated_export_value_pence`, and `power_down_events` / `axle_events` health.
- **`sensor.octopus_happy_hour`** (+ `_active`): booked happy hours, tokens, the charge slot, the boost, the car schedule (with `renault:`) and `power_up_events` health.
  - With `renault:`, the `car_schedule` attribute has `mode`, `window`, `in_sync` and `failures`.
- **`sensor.solis_ev_charge_slot`**: the EV slot, charger amps and dispatch state.
- **Actions** (Developer Tools → Actions):
  - `pyscript.solis_octopus_reconcile`: join sessions and re-plan now.
  - `pyscript.solis_octopus_preview`: log what every feature would do next, without writing.
  - `pyscript.solis_octopus_clear`: switch off and clear every slot the app uses. They're rewritten at the next check.
- **Debug logging:**
  ```yaml
  logger:
    logs:
      pyscript.solis_octopus: debug
  ```

## Troubleshooting

- **A feature isn't doing anything.** Check the `features` attribute on `sensor.solis_octopus`. Then check the `*_events` health attributes on its own sensor. A typo in an entity ID shows as `missing`, with a `warning`.
- **"Not starting: fix the slots config first".** Two features are set to the same charge slot. The details are in `slot_problems` on `sensor.solis_octopus`.
- **The export slot is on but the battery doesn't discharge.** Check the slot's stop SOC on the inverter. The app now rewrites it if it differs from what it wrote; look for "slot changed on the inverter" in the log and `decision`.
- **Slots at the wrong times.** Check the inverter clock (Solis Modbus's clock sync) and `inverter_timezone`.
- **"Solis Modbus entities missing or unavailable".** The log names them. Check the Solis Modbus integration is connected, isn't in read-only mode, and shows the *Grid Time of Use* entities for your inverter. If your entity IDs start with something other than the detected prefix, set `inverter_prefix`.
- **Axle's settings get overwritten (Events Only).** Make sure Axle doesn't use the same Solis slots as this app, and change `slots:` if it does. Or switch Axle to Self-Dispatch and set `axle: control: true`.
- **Before sharing logs**, remove inverter serial numbers and your Octopus account ID.

## Development

The tests use only the Python standard library (3.9+), plus PyYAML for the example-config test:

```bash
python3 -m unittest discover -s tests -t .
```

`tests/harness.py` loads the app with fakes for pyscript's globals, the clock, HA states and services, recorder history and the Solis Modbus entities. The test suites come from the three original apps (EV-Follow, Happy Hour, Power Down), run against the combined app. On top of those, `tests/test_arbiter.py` runs every feature at once and covers:
- each clash listed under [Why one app](#why-one-app)
- one batch of writes per pass
- the write lock

CI runs the suite on every push.

## Credits

- [Pho3niX90/solis_modbus](https://github.com/Pho3niX90/solis_modbus): local Modbus control of Solis inverters, and the entities this app writes.
- [BottlecapDave/HomeAssistant-OctopusEnergy](https://github.com/BottlecapDave/HomeAssistant-OctopusEnergy): Octoplus, dispatch and Cosy entities and actions.
- The Axle Energy integration in Home Assistant core.

Not affiliated with Solis, Octopus Energy, Axle Energy or Home Assistant.

## License

[MIT](LICENSE)
