# System Architecture

This document describes how AquaSync AI is put together, from the probes in the tank to the dashboard on the operator's phone.

- [1. Context](#1-context)
- [2. System overview](#2-system-overview)
- [3. Hardware architecture](#3-hardware-architecture)
- [4. Firmware architecture](#4-firmware-architecture)
- [5. Network and dashboard](#5-network-and-dashboard)
- [6. Safety architecture](#6-safety-architecture)
- [7. Design decisions](#7-design-decisions)
- [8. AI layer (laptop)](#8-ai-layer-laptop)

---

## 1. Context

Small factories (SMEs) such as dye houses, metal finishers and food processors produce **process wastewater** that is too acidic or alkaline to discharge. It must be neutralised to the band allowed by Malaysia's Environmental Quality (Industrial Effluent) Regulations 2009 (pH 5.5–9.0, Standard B). This is not sewage treatment. Today the dosing is often done by hand, which wastes chemical and risks fines.

AquaSync AI sits on the factory's neutralisation tank, just before the discharge point.

```mermaid
flowchart LR
    F["Factory process<br/>(dyeing, rinsing, plating)"] --> T["Neutralisation tank"]
    T --> D["Drain / river<br/>(regulated discharge)"]
    A["AquaSync AI<br/>controller"] -- "measures pH and turbidity" --> T
    A -- "doses acid / base, aerates" --> T
    O["Operator's phone"] <-- "Wi-Fi dashboard" --> A
```

## 2. System overview

AquaSync AI has three layers: **sense**, **decide** and **act**. A fourth layer, the **dashboard**, keeps a person in control.

```mermaid
flowchart LR
    subgraph SENSE["Sense"]
        PH["pH probe E-201-C<br/>+ PH-4502C board"]
        TU["Turbidity sensor<br/>(analogue)"]
    end
    subgraph DECIDE["Decide (ESP32)"]
        FIL["Trimmed-mean filter<br/>+ validation"]
        CTL["Adaptive dosing<br/>state machine"]
        AER["Turbidity to<br/>aerator mapping"]
        SAF["Safety supervisor"]
        NVS[("Flash (NVS)<br/>limits + learned gain")]
    end
    subgraph ACT["Act"]
        RA["Relay IN1<br/>acid pump"]
        RB["Relay IN2<br/>base pump"]
        MO["MOSFET PWM<br/>aerator"]
    end
    subgraph UI["Human in the loop"]
        WEB["Web dashboard<br/>192.168.4.1"]
    end
    PH --> FIL
    TU --> FIL
    FIL --> CTL
    FIL --> AER
    CTL --> RA
    CTL --> RB
    AER --> MO
    SAF -. "can stop" .-> CTL
    SAF -. "can stop" .-> MO
    CTL <--> NVS
    WEB <--> |"HTTP JSON API"| CTL
```

## 3. Hardware architecture

### 3.1 Block diagram

```mermaid
flowchart TB
    MAINS["230 V AC"] --> FUSE["3 A fuse"] --> PSU["Mean Well RD-65A<br/>5 V / 12 V"]
    ESTOP["Emergency stop<br/>(latching)"] --- PSU
    PSU -- "5 V" --> ESP["ESP32 NodeMCU-32S"]
    PSU -- "5 V" --> PHB["PH-4502C board"]
    PSU -- "5 V" --> TUB["Turbidity board"]
    PSU -- "5 V" --> REL["4-ch relay module<br/>(active LOW)"]
    PSU -- "12 V" --> REL
    PSU -- "12 V" --> MOS["IRF520 MOSFET module"]
    PHB -- "Po, 10k/20k divider" --> D35["GPIO35 (ADC)"]
    TUB -- "AO, 10k/20k divider" --> D34["GPIO34 (ADC)"]
    D35 --- ESP
    D34 --- ESP
    ESP -- "GPIO2" --> REL
    ESP -- "GPIO4" --> REL
    ESP -- "GPIO13 PWM" --> MOS
    REL -- "12 V" --> PA["Acid pump<br/>+ 1N4007"]
    REL -- "12 V" --> PB["Base pump<br/>+ 1N4007"]
    MOS -- "12 V" --> AE["Aerator<br/>+ 1N5819"]
```

### 3.2 Pin map

| ESP32 pin | Direction | Connected to | Notes |
|---|---|---|---|
| GPIO35 | Analogue in | PH-4502C `Po` | Through 10 kΩ / 20 kΩ divider (5 V to 3.3 V). Input-only pin |
| GPIO34 | Analogue in | Turbidity `AO` | Through 10 kΩ / 20 kΩ divider. Input-only pin |
| GPIO2 | Digital out | Relay `IN1`, acid pump | Active LOW. Boot strap pin: disconnect if upload fails |
| GPIO4 | Digital out | Relay `IN2`, base pump | Active LOW |
| GPIO13 | PWM out | MOSFET `SIG`, aerator | 0–255 duty |
| 5 V / GND | Power | PSU 5 V rail | Common ground with the 12 V rail |

The full drawing is in [`wiring.html`](wiring.html) and the enclosure layout is in [`build.html`](build.html).

## 4. Firmware architecture

Firmware: [`firmware/AquaSync_ESP32_v2/AquaSync_ESP32_v2.ino`](../firmware/AquaSync_ESP32_v2/AquaSync_ESP32_v2.ino). It is a single sketch with no external libraries, built on the ESP32 Arduino core (`WiFi`, `WebServer`, `ESPmDNS`, `Preferences`).

### 4.1 Modules

| Module | Responsibility | Key functions |
|---|---|---|
| Configuration | Wi-Fi, pins, calibration, control limits | constants at top of file |
| Sensing | Read ADC (21-sample trimmed mean), convert to pH and turbidity load | `readMv()`, `controlTick()` |
| Validation | Flag a disconnected or out-of-range probe | `sensorFault`, `turbFault` |
| Dosing controller | State machine: IDLE, DOSING, MIXING. Sizes pulses and learns gain | `controlTick()`, `predictedPulse()` |
| Aeration | Map turbidity load to 30–100 % PWM | `controlTick()` |
| Safety supervisor | E-stop, hourly cap, no-response fault, sensor fault | `setFault()`, `clearFault()` |
| Persistence | Save pH limits and learned gain across reboots | `Preferences` (`saveSettings()`) |
| Event log | 40-entry ring buffer of plain-language events | `logMsg()` |
| History | 300 s ring buffer of pH, 1 sample/s | `hist[]` |
| Web server | Serves the dashboard and JSON API | `handleRoot()`, `handleState()`, `handleCmd()` |
| Dashboard | Self-contained HTML/JS stored in flash (`PROGMEM`) | `DASHBOARD_HTML` |

### 4.2 Main loop timing

The loop never blocks. Each task runs on its own `millis()` timer, so the web server stays responsive while a pump runs.

| Task | Period |
|---|---|
| `server.handleClient()` | every loop pass |
| `controlTick()`: sense, decide, act | 200 ms |
| pH history sample | 1 s |
| Serial telemetry line (for calibration) | 1 s |
| Hotspot reconnect attempt (only with no pump running) | 30 s |
| Hourly dose counter reset | 1 h |

### 4.3 Signal processing

```
ADC (mV, 11 dB) → 21 samples, sorted, mean of middle 11 (trimmed mean) → pH = 6.86 + (mV − mV₆.₈₆) × (6.86 − 4.01) / (mV₆.₈₆ − mV₄.₀₁)
                                                → smoothed: pH = 0.7 × previous + 0.3 × new (clamped 0–14)
                                                → turbidity load % = (mV_clear − mV) / (mV_clear − mV_dirty) × 100, clamped 0–100
```

Two-point calibration values come from the calibration sketch ([`docs/HARDWARE.md`](HARDWARE.md#4-calibration)).

The dosing logic is described step by step in [`WORKFLOW.md`](WORKFLOW.md).

## 5. Network and dashboard

```mermaid
flowchart LR
    subgraph ESP32
        AP["Access point<br/>SSID AquaSync-AI<br/>192.168.4.1"]
        STA["Station (optional)<br/>joins phone hotspot"]
        WS["WebServer :80"]
        MD["mDNS<br/>aquasync.local"]
    end
    P1["Phone / laptop"] -- "joins AP" --> AP --> WS
    P2["Device on hotspot"] --> STA --> WS
    MD -.-> WS
    WS -- "GET /" --> HTML["Dashboard (PROGMEM)"]
    WS -- "GET /api/state · /api/log · /api/history" --> JSON["JSON"]
    WS -- "GET/POST /api/cmd" --> CMD["Commands"]
```

- **No cloud, no app, no account.** The ESP32 runs its own Wi-Fi network, so the system works in a factory with no internet.
- The dashboard polls `/api/state` every second and fetches new log lines with `/api/log?since=<id>`.
- If the dashboard cannot reach an ESP32 (two failed requests), it switches to **DEMO** mode and runs a client-side simulator of the same control logic. That is how the hosted copy on GitHub Pages works.

The endpoint reference is in [`API.md`](API.md).

## 6. Safety architecture

Safety checks are layered. Each layer can stop dosing without depending on the layers above it.

```mermaid
flowchart TB
    L1["1 · Hardware<br/>latching emergency stop, 3 A fuse, flyback diodes,<br/>relays default OFF at boot"]
    L2["2 · Sensor validation<br/>pH signal outside 300–3100 mV → dosing blocked<br/>turbidity signal under 300 mV → aerator fixed at 60 %"]
    L3["3 · Dose limits<br/>pulse 0.4–3 s, 10 s mixing wait between pulses,<br/>max 90 s pumping per hour"]
    L4["4 · Response check<br/>3 pulses with no pH change → FAULT, pumps locked"]
    L5["5 · Human in the loop<br/>dashboard e-stop, manual mode, fault acknowledge"]
    L1 --> L2 --> L3 --> L4 --> L5
```

| Hazard | Mitigation |
|---|---|
| Probe unplugged or broken | `sensorFault` blocks all automatic dosing |
| Empty chemical tank or blocked tube | No-response counter trips a fault after 3 pulses |
| Runaway dosing (software bug, bad calibration) | Hard cap of 90 s of pumping per hour, 3 s maximum per pulse |
| Overshoot from dosing too fast | Pulse sized at 60 % of the predicted correction, then a 10 s mixing wait |
| Pumps firing during boot | Relay pins driven OFF before `pinMode()`, active-LOW logic handled in `relayWrite()` |
| Operator needs to take over | Manual mode holds pumps off. Manual dose capped at 3 s and refused while the e-stop is on |
| Power loss | Limits and learned gain stored in flash. System restarts in a safe idle state |

## 7. Design decisions

| Decision | Alternatives considered | Why |
|---|---|---|
| Pulse-and-wait adaptive dosing | Fixed timers; PID | pH response is slow and highly non-linear (buffering). PID on a slow non-linear tank overshoots. Short pulses with a measured response are safe and self-tuning |
| Learned gain (pH per second), exponential average 0.7 / 0.3 | Fixed gain | Each factory's water buffers differently. The gain adapts on site and is kept across reboots |
| Local web dashboard on the ESP32 | Blynk (used in v1.x), MQTT cloud | No internet dependency, no account, no subscription, works on any phone browser. Blynk went offline when the board was powered from the supply rather than USB |
| No external libraries | Arduino JSON, async web server | Easier for a factory technician to install. Nothing to version-match |
| ESP32 + off-the-shelf modules | PLC + industrial pH transmitter | About RM 600 for the prototype and about RM 14,000 for an installed factory version, against far more for an industrial PLC system. Sized for SMEs |

## 8. AI layer (laptop)

From v3 a Python service on a laptop adds an advisory AI layer. It never sits inside the control loop: the ESP32 keeps dosing and every safety rule even if the laptop is off.

```mermaid
flowchart LR
    subgraph ESP32["ESP32 (unchanged v2.2)"]
        CTL["Control + safety"]
        API["/api/state · /api/cmd"]
    end
    subgraph LAPTOP["Laptop: ai/"]
        SRV["server.py<br/>same API + /api/ai"]
        SIM["tanksim.py<br/>simulated pH (hil / demo)"]
        AI["ai_engine.py<br/>features → anomaly model → recommendation"]
        WEB["web/dashboard.html"]
    end
    CTL --- API
    API -- "state, 1 Hz (live)" --> SRV
    SRV -- "manual dose / aerator / e-stop (hil)" --> API
    SIM --> SRV
    SRV --> AI --> WEB
```

- **Modes.** `demo` simulates everything. `hil` simulates only the pH, while the real pumps and aerator run through the ESP32's manual commands. `live` uses the ESP32's own sensors.
- **Model.** Nine features per second. Per-feature normal ranges (robust median and spread, a separate limit for each feature) plus an Isolation Forest for unusual combinations. Flag when 5 of the last 7 seconds look abnormal. Trained only on normal operation.
- **Baseline.** The AI is always compared with the firmware's own alarms, so the dashboard shows when it adds value and when it misses something.
- **Safety.** The ESP32 still enforces e-stop, the 90 s/h dose limit and the manual pulse cap on every laptop command. Refusals are surfaced on the dashboard.

Details: [ai/README.md](../ai/README.md).

