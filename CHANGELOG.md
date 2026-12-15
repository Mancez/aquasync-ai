# Changelog

All notable changes to AquaSync AI.

## [3.1.0] - 2026-12

### Added
- **Real-data evidence panel** on the dashboard ("AI tested on real-world data"), served from `ai/evidence/` via `/api/evidence`:
  - GECCO 2018 (real drinking-water sensors, 49 test days, 22 labelled events): AI with 9 sensors caught 22/22 events vs 11/22 for a fixed pH alarm (2.69 vs 0.04 false-alarm episodes per day). With only pH + turbidity (the prototype's sensors) the AI caught 12/22: no real gain.
  - Ismailia sewage plant (2,737 daily records): treated-water BOD > 50 mg/L on 35% of AI-flagged unusual inlet days vs 23% of normal days (Fisher's exact p = 0.017).
- `ai/analysis/`: reproducible scripts (chronological split, thresholds tuned on validation only).

### Changed
- Recommendation cards are shorter: badge, title, one-line summary, one action. Full evidence is behind "Show AI evidence". At most 2 cards, newest first. Vague "unusual pattern" events show only if they last 30 s or more, as a one-line "AI watching" note.

## [3.0.0] - 2026-12

### Added
- **AI layer** (`ai/`), a Python service on a laptop that reads the controller over `/api/state`:
  - Anomaly detection trained only on normal operation: 9 behaviour features per second, per-feature learned normal ranges plus an Isolation Forest, a persistence filter, and a data-quality gate for "no pH signal".
  - Comparison with the current firmware alarms (probe fault, controller fault, legal limit > 60 s): which events only the AI caught, and how many seconds earlier.
  - Recommendations in the form observation, evidence, likely cause, what to check. Template offline, or the Claude API when `ANTHROPIC_API_KEY` is set.
  - New scenario: **slow acid leak**. pH stays in band, the current alarms stay silent, and the AI catches it.
- **Merged dashboard** (`ai/web/dashboard.html`): the v2.2 dashboard plus an AI anomaly chart, "AI vs your current alarms", recommendation cards, an AI insight banner and a prototype-hardware card.
- **Hardware-in-the-loop mode** (`server.py --mode hil`): the laptop simulates only the pH; every dose is sent to the ESP32 as a manual command, so the real pumps and aerator run. E-stop is forwarded, and refusals from the ESP32's own safety are shown. `--pulse-scale` shortens real pulses for long demos.
- `ai/selftest.py`: a headless test of every scenario and of the false-alarm rate. Offline research benchmark with a loader for the Terzi et al. (2021) pH reactor dataset (Zenodo 10.5281/zenodo.3956067).
- Windows launchers `start_demo.bat` and `start_symposium.bat` (find Anaconda Python automatically).

### Changed
- The dashboard card "AI dosing brain" is renamed **"Adaptive dosing · learned gain"** in the merged dashboard. It is an adaptive controller, not machine learning, which keeps the AI claims precise.

### Unchanged
- ESP32 firmware v2.2: no reflash needed.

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
