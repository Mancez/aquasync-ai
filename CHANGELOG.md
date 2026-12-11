# Changelog

All notable changes to AquaSync AI.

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
