# Changelog

All notable changes to AquaSync AI.

## [2.2.0] - 2026-12

### Added
- **Test mode** (`/api/cmd?test=1`): pH and turbidity are simulated on the ESP32 while the pumps, aerator, control logic, dashboard and alarms run for real. Scenarios: acidic batch, alkaline batch, empty base tank, refill (`sim=acid|alkali|empty|refill`). Clearly labelled on the dashboard and in phone alerts.
- **pH calibration from the dashboard** (`cal=7|4|9|reset`): capture the 6.86 and 4.01 buffers once the 5-second reading is stable, check with 9.18, saved in flash. No reflashing needed.
- Dashboard *pH sensor & calibration* card: probe signal, 5 s stability, calibration points and buffer gap.

## [2.1.1] - 2026-12

### Added
- Dashboard link that switches phone alerts on automatically: `dashboard/?topic=<your-topic>&alerts=1`.
- Demo scenarios now send an instant phone alert; the confirmed alarm follows 40–60 s later.
- Phone alerts card shows whether alerts are on or off in the current browser.
- Interactive 3D model (`model/`, three.js) and a Blender-rendered 3D explainer film (`media/AquaSync_AI_3D_How_It_Works.mp4`, scripts in `blender/`).

### Changed
- Poster legal pH limit corrected to 5.5–9.0 (Standard B), matching the website.

## [2.1.0] - 2026-12

### Added
- **Phone alarms** through the free ntfy app: e-stop, pH probe fault, controller faults (no response, hourly limit), lost turbidity sensor, and tank pH outside the legal limit (5.5–9.0) for over 1 minute.
  - Firmware: queued and sent only when no pump is running (`NTFY_TOPIC`, needs a hotspot with internet).
  - Dashboard: opt-in from the *Phone alerts* card, with a test button and on-screen pop-ups and beep.
- **History:** 24 h pH and turbidity chart (1 h / 6 h / 24 h), alarm markers, time-in-band and legal-compliance statistics, acid/base use, and CSV export. Saved in the browser in live mode.
- **Alarm history** with raised and cleared times, plus an alarm banner with silence.
- **Demo mode:** realistic simulated factory day (batch discharges, an empty base tank, a probe glitch, an acid spill, a maintenance e-stop) and on-demand demo scenarios.

## [2.0.0] - 2026-12

### Added
- Built-in web dashboard served by the ESP32 (no Blynk, no cloud, no account).
- JSON API: `/api/state`, `/api/log`, `/api/history`, `/api/cmd` ([docs/API.md](docs/API.md)).
- Own Wi-Fi access point `AquaSync-AI` and `aquasync.local` (mDNS); optional phone-hotspot join.
- pH band and learned gain saved to flash.
- Event log and 5-minute pH trend.
- Manual mode with capped single doses; dashboard emergency stop.
- Turbidity sensor check: aerator holds a safe 60 % if the signal is lost.
- Dashboard demo mode with a built-in simulator (used on GitHub Pages).
- Continuous integration: both sketches compile for ESP32 on every push.

### Changed
- Control logic unchanged from v1.2 (pulse 0.4–3 s, 10 s mixing, 3-pulse no-response fault, 90 s/h cap).

### Removed
- Blynk dependency.

## [1.2.0] - 2026

- Adaptive pulse dosing with learned gain, turbidity-driven aeration, safety limits. Dashboard on Blynk.

## [1.0.0] - 2026

- First bench prototype: pH and turbidity readings, relay pumps, Blynk monitoring.
