<div align="center">

# AquaSync AI

**Adaptive pH neutralisation and aeration controller for small-factory wastewater**

[![Firmware CI](https://github.com/Mancez/aquasync-ai/actions/workflows/firmware-ci.yml/badge.svg)](https://github.com/Mancez/aquasync-ai/actions/workflows/firmware-ci.yml)
![Platform](https://img.shields.io/badge/platform-ESP32-1f6feb)
![Framework](https://img.shields.io/badge/framework-Arduino-00979D)
![Dependencies](https://img.shields.io/badge/external%20libraries-none-2ea44f)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue)](LICENSE)

[**Website**](https://Mancez.github.io/aquasync-ai/) ·
[**Live dashboard demo**](https://Mancez.github.io/aquasync-ai/dashboard/) ·
[**3D model**](https://Mancez.github.io/aquasync-ai/model/) ·
[**Poster**](AquaSync_AI_Poster_A1.pdf) ·
[**Cost model**](AquaSync_ROI_Model.xlsx) ·
[**Concept video**](media/AquaSync_AI_Concept_Demo.mp4) ·
[**3D film**](media/AquaSync_AI_3D_How_It_Works.mp4) ·
[**AI layer**](ai/README.md)

AIMS Student Symposium 2026 · Group 4 · International Islamic University Malaysia (IIUM)

</div>

---

## Table of contents

- [The problem](#the-problem)
- [The solution](#the-solution)
- [Architecture](#architecture)
- [How the control works](#how-the-control-works)
- [AI layer](#ai-layer)
- [Features](#features)
- [Quick start](#quick-start)
- [Repository structure](#repository-structure)
- [Documentation](#documentation)
- [Results](#results)
- [Roadmap](#roadmap)
- [Team](#team)

## The problem

Malaysian factories must keep effluent within **pH 5.5–9.0** (Environmental Quality (Industrial Effluent) Regulations 2009, Standard B). Polluting a river can now bring a fine of up to **RM 10 million** and mandatory jail. Large plants use industrial PLC dosing systems, but most **small and medium factories** (dye houses, metal finishers, food processors) still dose acid and base **by hand**. That wastes chemical, overshoots, and risks non-compliance.

> AquaSync AI treats **industrial process wastewater**, not domestic sewage.

## The solution

A low-cost ESP32 controller that sits on the factory's neutralisation tank and:

1. **Measures** pH and turbidity continuously.
2. **Doses** acid or base in short, measured pulses, then **learns** how this tank responds.
3. **Aerates** only as hard as the water needs, based on turbidity.
4. **Stops itself** on any fault and tells the operator in plain language.
5. **Keeps a person in control** through its own Wi-Fi dashboard. No internet, app or subscription needed.
6. **Watches itself with AI** (laptop layer, v3): a machine-learning model learns normal operation, flags problems the fixed alarms miss or catch late, and tells the engineer what to check.

## Architecture

```mermaid
flowchart LR
    subgraph SENSE["Sense"]
        PH["pH probe<br/>PH-4502C"]
        TU["Turbidity<br/>sensor"]
    end
    subgraph DECIDE["Decide · ESP32"]
        F["Filter +<br/>validate"]
        C["Adaptive dosing<br/>state machine"]
        A["Turbidity →<br/>aeration"]
        S["Safety<br/>supervisor"]
    end
    subgraph ACT["Act"]
        P1["Acid pump"]
        P2["Base pump"]
        AE["Aerator (PWM)"]
    end
    W["Web dashboard<br/>192.168.4.1"]
    PH --> F
    TU --> F
    F --> C
    F --> A
    C --> P1
    C --> P2
    A --> AE
    S -. stop .-> C
    S -. stop .-> AE
    W <-->|JSON API| C
```

Full details: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) covers the hardware block diagram, pin map, firmware modules, network and the layered safety design.

## How the control works

```mermaid
stateDiagram-v2
    direction LR
    [*] --> IDLE
    IDLE --> DOSING: pH outside band
    DOSING --> MIXING: pulse done (0.4–3 s)
    MIXING --> IDLE: after 10 s, learn gain
    MIXING --> FAULT: 3 pulses, no response
    IDLE --> FAULT: 90 s/h limit
    FAULT --> IDLE: operator acknowledges
```

```
pulse (s) = clamp( |target − pH| / gain × 0.6 , 0.4 , 3.0 )
gain      = 0.7 × gain + 0.3 × (ΔpH / pulse)        ← learned on site, saved to flash
aerator   = 30 % + 70 % × turbidity load
```

Step-by-step flows, a worked example, fault handling and operator procedures: [docs/WORKFLOW.md](docs/WORKFLOW.md).

## AI layer

The ESP32 keeps all control and safety. A Python service on a laptop adds the AI on top, reading the controller over its existing JSON API (no firmware change):

```mermaid
flowchart LR
    E["ESP32 controller<br/>control + safety"] -- "/api/state (1 Hz)" --> F["9 behaviour features<br/>pH, slope with pumps off,<br/>response to dosing, dosing rate…"]
    F --> M["Anomaly model<br/>learned normal ranges +<br/>Isolation Forest"]
    M --> R["Recommendation<br/>observation · evidence ·<br/>cause · check (+ Claude LLM)"]
    R --> D["Merged dashboard<br/>AI vs current alarms"]
    D -. "manual dose / aerator / e-stop<br/>(hardware-in-the-loop mode)" .-> E
```

| Layer | Runs on | What it is |
|---|---|---|
| Adaptive dosing (learned gain) | ESP32 | Adaptive controller, not machine learning |
| **Anomaly detection** | Laptop | Machine learning, trained only on normal operation (no fault labels needed) |
| **Recommendations** | Laptop | Evidence-based template, or the Claude API when online |

Self-test on the simulated tank (3 independent runs per fault, `ai/selftest.py`):

| Fault | AI flags it | Current alarms | AI diagnosis |
|---|---|---|---|
| Strong acid spill | +4 s | +60 s | Strong acid shock |
| Base tank runs empty | +4 to +17 s | +39 s | Base dosing not raising pH |
| pH probe failure | +0 s | +0 s | Probe signal lost |
| **Slow acid leak** | **+52 to +58 s** | **silent** | Continuous acid load |
| 3 h of normal operation | 2 false alarms | n/a | n/a |

These numbers come from the simulated tank, not from a real plant. Details, modes and the demo script: [ai/README.md](ai/README.md).

## Features

| | |
|---|---|
| **Adaptive dosing** | Pulse-and-measure control that learns each tank's buffering. No manual tuning |
| **Smart aeration** | Aerator speed follows turbidity, from 30 % for clear water to 100 % for very cloudy water |
| **Layered safety** | Hardware e-stop, sensor validation, 3 s pulse cap, 90 s/h dose cap, no-response fault |
| **Local dashboard** | Live pH, turbidity, pumps, trend chart, plain-language event log, manual control |
| **24 h history** | pH and turbidity history chart, time-in-band and legal-compliance stats, alarm log, CSV export |
| **Test mode + easy calibration** | Run the real pumps and aerator on a simulated pH when a sensor isn't ready; calibrate the pH probe from the dashboard, no reflashing |
| **Phone alarms** | Faults, e-stop, probe loss and out-of-limit pH pushed to your phone with the free [ntfy](https://ntfy.sh) app |
| **Works offline** | Own Wi-Fi network (`AquaSync-AI`). Optional join to a phone hotspot (`aquasync.local`) |
| **Open API** | JSON over HTTP for logging or SCADA integration ([docs/API.md](docs/API.md)) |
| **AI anomaly detection** | Laptop ML layer flags spills, empty reagent tanks, probe loss and slow leaks that fixed alarms miss, and shows *why* |
| **AI recommendations** | Each anomaly comes with observation, evidence, likely cause and what to check |
| **Hardware-in-the-loop demo** | The laptop simulates only the pH; the real pumps and aerator are driven through the ESP32 |
| **Zero dependencies** | Uses only the ESP32 Arduino core. Remembers settings across power cuts |

## Quick start

**Try the dashboard now (no hardware needed):** open the [live demo](https://Mancez.github.io/aquasync-ai/dashboard/). It runs a simulator of the same control logic, pre-filled with 24 hours of simulated factory history. Use **Demo scenarios** (acid spill, empty base tank, probe failure) to watch the controller react, and turn on **Phone alerts** to receive the alarms on your phone.

**Run it on hardware:**

```text
1. Arduino IDE 2 → Boards Manager → install "esp32 by Espressif Systems"
2. Board: ESP32 Dev Module
3. Flash firmware/AquaSync_pH_Calibration → calibrate with 6.86 / 4.01 / 9.18 buffers
4. Open firmware/AquaSync_ESP32_v2/AquaSync_ESP32_v2.ino
     • set AP_PASS to your own password (8+ characters)
     • paste calibration values into section 3
5. Upload → join Wi-Fi "AquaSync-AI" → open http://192.168.4.1
```

Wiring, calibration, a first-run checklist and troubleshooting: [docs/HARDWARE.md](docs/HARDWARE.md).

**Run the AI dashboard (laptop, Python 3.10+ or Anaconda):**

```text
cd ai
pip install -r requirements.txt
python server.py --mode demo                      # no hardware: open http://localhost:8000
python server.py --mode hil --pulse-scale 0.5     # real pumps: laptop joined to the AquaSync-AI Wi-Fi
```

On Windows, double-click `ai/start_demo.bat` or `ai/start_symposium.bat`.

## Repository structure

```text
aquasync-ai/
├── firmware/
│   ├── AquaSync_ESP32_v2/          Main controller firmware + embedded dashboard
│   └── AquaSync_pH_Calibration/    Guided pH calibration sketch
├── dashboard/
│   └── index.html                  Dashboard source (demo mode when not on the ESP32)
├── ai/                             Laptop AI layer: anomaly detection, recommendations, merged dashboard
├── model/                          Interactive 3D model (three.js) of how AquaSync works
├── blender/                        Blender script that builds and renders the 3D explainer film
├── docs/
│   ├── ARCHITECTURE.md             System, hardware, firmware and safety architecture
│   ├── WORKFLOW.md                 Control, operator, commissioning and dev workflows
│   ├── API.md                      HTTP API reference
│   ├── HARDWARE.md                 Bill of materials, wiring, flashing, calibration
│   ├── wiring.html                 Wiring diagram
│   └── build.html                  Enclosure and build layout
├── index.html                      Project website (GitHub Pages)
├── journal/                        Build photos
├── media/                          Concept demo video and 3D explainer film (Blender)
├── AquaSync_AI_Poster_A1.pdf       Symposium poster
├── AquaSync_ROI_Model.xlsx         Cost and payback model
├── .github/workflows/              CI: compiles both sketches for ESP32
├── CHANGELOG.md
├── SECURITY.md
└── LICENSE
```

## Documentation

| Document | What's inside |
|---|---|
| [Architecture](docs/ARCHITECTURE.md) | Context, block diagrams, pin map, firmware modules, timing, network, safety layers, design decisions |
| [Workflows](docs/WORKFLOW.md) | Control loop, dosing state machine, aeration, faults, operator and commissioning procedures, development flow |
| [API reference](docs/API.md) | Every endpoint, field and command, with examples |
| [AI layer](ai/README.md) | Modes, demo script, where the AI is, self-test results, dataset |
| [Hardware guide](docs/HARDWARE.md) | Bill of materials, wiring rules, flashing, calibration, checklist, troubleshooting |
| [Wiring diagram](docs/wiring.html) · [Build layout](docs/build.html) | Drawings |

## Results

Bench prototype (December 2026):

- ✅ The aerator rose from **30 % to 54 %** by itself as the water clouded (turbidity signal 3.16 V → 2.18 V).
- ✅ A pH sensor fault **stopped dosing** and raised an alert.
- ✅ Hardware-in-the-loop: the laptop drives the real pumps and aerator through the ESP32's API while the pH is simulated (the pH probe is being replaced).
- 🔄 pH calibration and hand-dosing versus AquaSync trials are in progress.
- AI layer results so far are from the simulated tank (see [AI layer](#ai-layer)).

**Business case (modelled, not yet field-measured):** about **RM 10,000 a year** saved and a **17-month payback** for a 50 m³/day dye house, with a prototype cost of about RM 600 and a factory version of about RM 14,000. See the [cost model](AquaSync_ROI_Model.xlsx).

**Scope:** AquaSync AI covers the neutralisation and aeration stage only. It does not replace full biological or chemical treatment.

## Roadmap

- [x] Adaptive pulse dosing with learned gain
- [x] Turbidity-driven aeration
- [x] Local web dashboard and JSON API (v2)
- [x] 24 h history, alarm log, CSV export and phone alarms (v2.1)
- [x] AI layer: anomaly detection, recommendations, merged dashboard, hardware-in-the-loop (v3)
- [ ] Retrain the AI on real data from the repaired pH probe
- [ ] Hand-dosing versus AquaSync chemical-use trial
- [ ] Data logging to SD card / CSV export
- [ ] Industrial-grade pH transmitter (4–20 mA) and IP65 enclosure
- [ ] Pilot at a partner SME

## Team

| | Role |
|---|---|
| **Muhammad Akmal Fahmi Bin Mohd Fairus** | Project lead: electronics, firmware, chemistry, business case |
| **Muhammad Ikhwan Bin Azhar** | Testing and trials, symposium demonstration |

Department of Electrical and Computer Engineering, IIUM Gombak. Contact: akmalfahmi370@gmail.com

### Use of AI tools

AI assistants helped draft the firmware, website, poster, dashboard, video and documentation. The team selected the parts, built, wired, calibrated and tested the hardware, and checked the outputs.

## License

Released under the [MIT License](LICENSE).
