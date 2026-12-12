# Changelog

The version is shown as `version` on `sensor.solis_power_down` and in the startup log line.

## 2.5.0 (2026-12-11)

- Power Down baseline: set `power_down: baseline_entity` to the Octopus integration's "Octoplus Power Down Baseline" sensor (enable it first; it's disabled by default) and every half-hour of a joined session exports at least that half-hour's baseline plus `baseline_margin_kwh` (0.1 kWh), so net usage is negative for the whole session. The export then runs at a steady rate from the start of the session instead of self-use first, and gives up the evening reserve and battery held for later windows for it, down to the floor. If even that can't cover it (or the export limit is too low), the session is planned as before. New attributes on `sensor.solis_power_down`: `baseline_kwh`, `baseline_export_kw`, `baseline_covered`, `released_for_baseline_kwh`.

## 2.4.1 (2026-12-03)

- Fixed: a Power Down session now always exports at least `power_down: min_export_kwh` (0.5 kWh). When the battery has no spare energy, the app gives up the evening reserve (and battery held for later windows) for it, down to the floor. Before, it only gave up battery held for an Axle event, so on a low battery the session exported nothing ("export skipped: not enough spare energy").
- Once the export has run part of a session, only what's still needed for the minimum counts.

## 2.4.0 (2026-11-20)

- Power Down sessions always export at least `power_down: min_export_kwh` (0.5 kWh) to earn the session's token, using battery held for a later Axle event that the pre-charge refills.
- The app checks its slots' switch, current and stop SOC against the inverter every minute, and rewrites a slot that something else changed.
- The discharge stop SOC is never written below `battery: min_cut_off_soc` (7%, the lowest Solis accepts).
- Exports that finish at the floor stop at the floor, not 3% above it.
- Renault: going back to the normal charge window backs off retries (up to `max_retry_minutes`, 60) while the Renault servers fail.
- Fixed: every check crashed under pyscript (`not implemented ast ast_generatorexp`).

## 2.3.0

- Axle pre-charge: top the battery up just before an Axle export event.
