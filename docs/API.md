# HTTP API Reference

The ESP32 serves a small JSON API on port 80. The dashboard uses it, and you can call it from any browser, script or SCADA system on the same network.

**Base URL:** `http://192.168.4.1` (ESP32 access point) or `http://aquasync.local` (mDNS, when on the same hotspot)

| Method | Path | Purpose |
|---|---|---|
| GET | `/` | Dashboard (HTML) |
| GET | `/api/state` | Live readings and status |
| GET | `/api/log?since=<id>` | Event log entries newer than `id` |
| GET | `/api/history` | pH trend, last 300 s at 1 sample/s |
| GET / POST | `/api/cmd?...` | Commands |

---

## `GET /api/state`

Returns the full controller state. `Cache-Control: no-store`. Example (illustrative values):

```json
{
  "ph": 7.12, "phMv": 1712, "turb": 24, "turbMv": 2368, "aerPct": 47,
  "acid": false, "base": false, "state": "idle", "status": "pH in band",
  "auto": true, "estop": false, "fault": false, "faultMsg": "",
  "sensorFault": false, "turbFault": false,
  "phLow": 6.5, "phHigh": 8.5, "gain": 0.284,
  "noResp": 0, "noRespLimit": 3, "pumpS": 12.4, "pumpLimit": 90,
  "acidMl": 4.5, "baseMl": 14.1, "lastPulse": 1.80, "nextPulse": 0.00,
  "uptime": 3721, "logId": 57, "rssi": 0
}
```

| Field | Type | Meaning |
|---|---|---|
| `ph` | number | Smoothed pH |
| `phMv` | int | Raw pH board signal at the ADC (mV) |
| `turb` | int | Turbidity load, 0 (clear) to 100 (very cloudy) |
| `turbMv` | int | Raw turbidity signal (mV) |
| `aerPct` | int | Aerator output, % |
| `acid`, `base` | bool | Pump currently running |
| `state` | string | `idle`, `dosing` or `mixing` |
| `status` | string | Plain-language status line |
| `auto` | bool | `true` = automatic control, `false` = manual |
| `estop` | bool | Emergency stop active |
| `fault`, `faultMsg` | bool, string | Latched fault and its reason |
| `sensorFault` | bool | pH signal outside 300–3100 mV |
| `turbFault` | bool | Turbidity signal below 300 mV (aerator held at 60 %) |
| `phLow`, `phHigh` | number | Target band |
| `gain` | number | Learned response, pH per second of pumping |
| `noResp`, `noRespLimit` | int | Pulses in a row with no pH response, and the fault limit |
| `pumpS`, `pumpLimit` | number | Pump seconds used this hour, and the hourly cap |
| `acidMl`, `baseMl` | number | Chemical dosed since last reset (mL) |
| `lastPulse`, `nextPulse` | number | Last pulse length and the predicted next one (s) |
| `uptime` | int | Seconds since boot |
| `logId` | int | ID of the newest log entry |
| `rssi` | int | Hotspot signal strength (dBm), 0 if not joined |
| `test` | bool | Test mode active (simulated pH and turbidity) |
| `mvAvg`, `mvSpan`, `mvN` | int | pH probe signal: 5 s average (mV), spread (mV), samples collected (25 = full) |
| `cal686`, `cal401` | int | Current calibration points (mV) |

## `GET /api/log?since=<id>`

Returns up to the last 40 events with an ID greater than `since`.

```json
[
  {"id": 56, "t": 3698, "m": "pH 6.21 below 6.5. Base pulse 1.8 s."},
  {"id": 57, "t": 3710, "m": "Response 0.42 pH in 1.8 s. Learned gain now 0.28 pH/s."}
]
```

`t` is seconds since boot.

## `GET /api/history`

```json
{"ph": [7.10, 7.11, 7.11, 7.12]}
```

Oldest first, at most 300 values.

## `/api/cmd`

Parameters can be combined in one request. Every accepted change is written to the event log.

| Parameter | Example | Effect | Rules |
|---|---|---|---|
| `mode` | `mode=auto` / `mode=manual` | Switch control mode | Switching to auto also clears a latched fault |
| `estop` | `estop=1` / `estop=0` | Engage / release emergency stop | Engaging stops pumps and aerator at once |
| `ack` | `ack=1` | Acknowledge a fault | Resets the no-response counter |
| `low`, `high` | `low=6.5&high=8.5` | Set pH band (saved to flash) | 4.0 ≤ low, high ≤ 10.0, at least 0.5 apart |
| `aer` | `aer=70` | Manual aerator % | 0–100, used in manual mode |
| `dose`, `s` | `dose=base&s=1.5` | One manual dose | Manual mode only, no e-stop, no pump running, 0.2–3 s, within hourly cap |
| `reset` | `reset=1` | Zero the acid/base totals | |
| `test` | `test=1` / `test=0` | Test mode on/off: simulated pH and turbidity, real pumps and aerator | Clears faults and resets the simulated tank |
| `sim` | `sim=acid` | Test scenario: `acid` (pH 4.2), `alkali` (pH 10.0), `empty` (base tank empty), `refill` | Test mode only |
| `cal` | `cal=7` | pH calibration: `7` capture 6.86 buffer, `4` capture 4.01 buffer, `9` check with 9.18, `reset` back to code values | Test mode off; reading must be stable (≤ 8 mV over 5 s); saved in flash |

Returns the updated state JSON.

### Examples

```bash
# read state
curl http://192.168.4.1/api/state

# set the band to the Standard B limits with a margin
curl "http://192.168.4.1/api/cmd?low=6.0&high=8.5"

# manual 1 s base dose
curl "http://192.168.4.1/api/cmd?mode=manual"
curl "http://192.168.4.1/api/cmd?dose=base&s=1"

# emergency stop
curl "http://192.168.4.1/api/cmd?estop=1"
```

> **Security note:** the API has no login. Access is limited to devices that know the Wi-Fi password, so set a strong `AP_PASS` before deployment.
