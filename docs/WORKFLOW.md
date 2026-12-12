# Workflows

This document covers how AquaSync AI behaves at runtime, how an operator uses it, and how the project is developed and tested.

- [1. Control loop](#1-control-loop-every-200-ms)
- [2. Adaptive dosing state machine](#2-adaptive-dosing-state-machine)
- [3. Aeration workflow](#3-aeration-workflow)
- [4. Fault handling](#4-fault-handling)
- [5. Operator workflow](#5-operator-workflow)
- [6. Commissioning workflow](#6-commissioning-workflow)
- [7. Development workflow](#7-development-workflow)

---

## 1. Control loop (every 200 ms)

```mermaid
flowchart TD
    S([controlTick]) --> R["Read pH and turbidity<br/>(21-sample trimmed mean)"]
    R --> C["Convert: mV → pH, mV → turbidity load %"]
    C --> V{"pH signal<br/>300–3100 mV?"}
    V -- no --> SF["sensorFault = true<br/>block dosing"]
    V -- yes --> OK["sensorFault = false"]
    SF --> H
    OK --> H["Reset hourly dose counter<br/>if an hour has passed"]
    H --> A["Set aerator PWM<br/>(see section 3)"]
    A --> M{"Manual dose<br/>running?"}
    M -- yes --> MT["Stop it when time is up,<br/>e-stop or auto mode"] --> E([end])
    M -- no --> B{"E-stop, manual mode,<br/>fault or sensor fault?"}
    B -- yes --> ST["Stop any pump,<br/>state = IDLE"] --> E
    B -- no --> SM["Run dosing state machine<br/>(section 2)"] --> E
```

## 2. Adaptive dosing state machine

The controller doses in **short pulses**, waits for the tank to mix, measures how far the pH actually moved, then **learns** from it. Because it never doses continuously, it cannot overshoot badly even if the water chemistry changes.

```mermaid
stateDiagram-v2
    [*] --> IDLE
    IDLE --> IDLE: pH inside band (default 6.5–8.5)
    IDLE --> FAULT: pH outside band and 90 s/h limit reached
    IDLE --> DOSING: pH outside band, size pulse, start acid or base pump
    DOSING --> MIXING: pulse time elapsed, stop pump
    MIXING --> IDLE: after 10 s, pH moved ≥ 0.05, update learned gain
    MIXING --> IDLE: after 10 s, pH moved < 0.05, no-response count + 1
    MIXING --> FAULT: 3rd pulse with no response
    FAULT --> IDLE: operator acknowledges
```

### 2.1 Sizing a pulse

```
target      = (phLow + phHigh) / 2            e.g. 7.5
error       = |target − pH now|               e.g. |7.5 − 5.2| = 2.3
pulse (s)   = clamp( error / gain × 0.6 , 0.4 , 3.0 )
pump        = base if pH < phLow, acid if pH > phHigh
```

The **0.6 factor** deliberately aims for 60 % of the correction, so the tank approaches the band from one side instead of overshooting it.

### 2.2 Learning the gain

After each mixing wait:

```
moved  = pH change in the intended direction
gain   = clamp( 0.7 × gain + 0.3 × (moved / pulse seconds) , 0.02 , 3.0 )   [pH per second]
```

- Starting gain: **0.30 pH/s**. It is saved to flash after every update, so a reboot does not lose what was learned.
- A strongly buffered tank (one that resists pH change) drives the gain down, so the next pulses get longer.
- A weakly buffered tank drives it up, so the pulses get shorter.

### 2.3 Worked example

| Step | pH | Gain (pH/s) | Action |
|---|---|---|---|
| 1 | 5.20 | 0.30 | Below 6.5 → base pulse = min(2.3 / 0.30 × 0.6, 3.0) = **3.0 s** |
| 2 | 5.65 after mixing | 0.30 → 0.255 | Moved 0.45 in 3 s (0.15 pH/s) → gain = 0.7×0.30 + 0.3×0.15 |
| 3 | 5.65 | 0.255 | Error 1.85 → 1.85 / 0.255 × 0.6 = 4.35 → **3.0 s** (capped) |
| … | … | … | Pulses shrink as pH nears the band |
| n | ≥ 6.5 | learned value | Inside band → IDLE, no dosing |

## 3. Aeration workflow

```mermaid
flowchart LR
    T["Turbidity signal (mV)"] --> Q{"E-stop?"}
    Q -- yes --> Z["Aerator 0 %"]
    Q -- no --> M{"Auto mode?"}
    M -- no --> U["Operator slider 0–100 %"]
    M -- yes --> F{"Signal < 300 mV?<br/>(no sensor)"}
    F -- yes --> S["Safe fixed 60 %"]
    F -- no --> L["load % = (clear − mV) / (clear − dirty) × 100<br/>aerator = 30 % + 70 % × load"]
```

Clear water runs the aerator at **30 %** to save energy. Very cloudy water runs it at **100 %**. On the bench prototype, the aerator rose from 30 % to 54 % by itself as the water clouded.

## 4. Fault handling

```mermaid
flowchart TD
    subgraph Triggers
        T1["pH signal out of range"]
        T2["3 pulses, no response"]
        T3["Hourly dose limit"]
        T4["E-stop (hardware or dashboard)"]
    end
    T1 --> SF["Sensor fault<br/>dosing blocked until signal returns"]
    T2 --> F["FAULT<br/>pumps locked, message logged"]
    T3 --> F
    T4 --> E["All pumps and aerator OFF"]
    F --> ACK{"Operator: Acknowledge<br/>or switch to Auto"}
    ACK --> RST["Fault cleared, counters reset,<br/>dosing re-enabled"]
    SF --> AUTO["Clears itself once the<br/>probe reads normally"]
    E --> REL["Released from dashboard<br/>or switch"]
```

### 4.1 Alarm notifications

```mermaid
flowchart LR
    D["Alarm detector<br/>(every 200 ms)"] -->|rising edge| Q["Queue alert"]
    Q --> W{"Pump running?"}
    W -- yes --> Q
    W -- no --> N{"Internet via<br/>hotspot?"}
    N -- no --> Q
    N -- yes --> P["HTTPS POST<br/>ntfy.sh/topic"] --> PH["📱 Phone notification"]
    D --> DB["Dashboard banner,<br/>beep, alarm history"]
```

| Alarm | Severity | Trigger |
|---|---|---|
| Emergency stop pressed | Alarm | E-stop engaged |
| pH probe fault | Alarm | pH signal outside 300–3100 mV |
| Controller fault | Alarm | 3 pulses with no response, or hourly dose limit |
| Turbidity sensor lost | Warning | Turbidity signal under 300 mV |
| pH outside legal limit | Warning | Tank pH below 5.5 or above 9.0 for over 1 minute |

Every fault is written to the event log in plain language (for example *"FAULT: pH not responding to base. Check chemical tank and tubing."*), so the operator knows what to check.

## 5. Operator workflow

```mermaid
sequenceDiagram
    actor Op as Operator
    participant Ph as Phone browser
    participant ESP as ESP32
    Op->>Ph: Join Wi-Fi "AquaSync-AI"
    Ph->>ESP: GET /
    ESP-->>Ph: Dashboard
    loop every 1 s
        Ph->>ESP: GET /api/state
        ESP-->>Ph: pH, turbidity, pumps, status
        Ph->>ESP: GET /api/log?since=id
        ESP-->>Ph: new events
    end
    Op->>Ph: Change pH band to 6.5–8.5
    Ph->>ESP: /api/cmd?low=6.5&high=8.5
    ESP-->>Ph: saved to flash, logged
    Note over ESP: Fault: no response
    ESP-->>Ph: status = FAULT
    Op->>Op: Refill base tank
    Op->>Ph: Acknowledge
    Ph->>ESP: /api/cmd?ack=1
    ESP-->>Ph: dosing re-enabled
```

**Typical shift:**
1. Open the dashboard and check the status reads *pH in band*.
2. Look at the 5-minute pH trend and the acid/base totals.
3. If a fault appears, read the log line, fix the cause (refill, unblock, clean probe) and press **Acknowledge**.
4. For maintenance, switch to **Manual**. The pumps are held off and you can give a single dose of up to 3 s.

## 6. Commissioning workflow

```mermaid
flowchart LR
    A["Wire and inspect<br/>(docs/wiring.html)"] --> B["Flash calibration sketch"]
    B --> C["pH 6.86 and 4.01 buffers<br/>record mV"]
    C --> D["Turbidity: clear and<br/>dirty water mV"]
    D --> E["Measure pump flow<br/>(mL/s)"]
    E --> F["Enter values in<br/>AquaSync_ESP32_v2.ino"]
    F --> G["Flash main firmware"]
    G --> H["Dry run in Manual mode<br/>(each pump, aerator)"]
    H --> I["Switch to Auto<br/>watch first 3 pulses"]
```

Detailed steps are in [`HARDWARE.md`](HARDWARE.md).

## 7. Development workflow

```mermaid
flowchart LR
    E["Edit firmware<br/>or dashboard"] --> L["Test dashboard locally<br/>(demo mode in browser)"]
    L --> P["Commit and push<br/>to main"]
    P --> CI["GitHub Actions:<br/>compile both sketches for ESP32"]
    P --> PG["GitHub Pages:<br/>publish website + dashboard demo"]
    CI --> FL["Flash to ESP32<br/>bench test"]
```

- **Dashboard:** `dashboard/index.html` is the source. After editing it, paste the same HTML between `R"rawliteral(` and `)rawliteral"` in the firmware so the ESP32 serves the new version.
- **Firmware:** every push compiles both sketches against the ESP32 Arduino core ([`.github/workflows/firmware-ci.yml`](../.github/workflows/firmware-ci.yml)).
- **Website:** `index.html` at the repository root is served by GitHub Pages.
- **Versions:** record changes in [`CHANGELOG.md`](../CHANGELOG.md).
