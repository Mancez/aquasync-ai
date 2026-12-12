# Hardware, Build and Calibration

- [1. Bill of materials](#1-bill-of-materials)
- [2. Wiring](#2-wiring)
- [3. Flashing the firmware](#3-flashing-the-firmware)
- [4. Calibration](#4-calibration)
- [5. First run checklist](#5-first-run-checklist)
- [6. Troubleshooting](#6-troubleshooting)

---

## 1. Bill of materials

| # | Part | Qty | Role |
|---|---|---|---|
| 1 | ESP32 NodeMCU-32S | 1 | Controller, Wi-Fi, web server |
| 2 | PH-4502C pH board + E-201-C probe | 1 | pH measurement |
| 3 | Analogue turbidity sensor module | 1 | Turbidity / solids load |
| 4 | 4-channel 5 V relay module (active LOW) | 1 | Switches the two dosing pumps |
| 5 | 12 V peristaltic dosing pump | 2 | Acid and base dosing |
| 6 | IRF520 MOSFET module | 1 | PWM speed control of the aerator |
| 7 | 12 V aerator / air pump | 1 | Aeration |
| 8 | Mean Well RD-65A (5 V + 12 V) | 1 | Power supply |
| 9 | 3 A fuse + holder | 1 | Over-current protection |
| 10 | Latching emergency-stop switch | 1 | Hard cut-off |
| 11 | 10 kΩ and 20 kΩ resistors | 2 each | 5 V to 3.3 V dividers on both analogue inputs |
| 12 | 1N4007 diode | 2 | Flyback protection, pumps |
| 13 | 1N5819 Schottky diode | 1 | Flyback protection, aerator |
| 14 | pH buffers 4.01 / 6.86 / 9.18 | 1 set | Calibration |

The prototype costs about **RM 600**. The installed factory version is costed in [`AquaSync_ROI_Model.xlsx`](../AquaSync_ROI_Model.xlsx).

## 2. Wiring

See the full drawing in [`wiring.html`](wiring.html) and the pin map in [`ARCHITECTURE.md`](ARCHITECTURE.md#32-pin-map).

Key rules:
- **Always use the dividers.** The pH and turbidity boards output up to 5 V. The ESP32 ADC is rated to 3.3 V.
- **Common ground.** The 5 V and 12 V rails share one ground with the ESP32.
- **Diodes across every motor**, with the stripe toward +12 V.
- **Fuse on the mains side**, and the e-stop placed so it cuts the pumps and aerator.
- **Power from the supply, not USB, in operation.** The ESP32 must share the supply's ground with the relays.

## 3. Flashing the firmware

1. Install **Arduino IDE 2** and the board package **esp32 by Espressif Systems** (Boards Manager).
2. Select **Tools → Board → ESP32 Dev Module** and the correct COM port.
3. Open `firmware/AquaSync_ESP32_v2/AquaSync_ESP32_v2.ino`.
4. Edit section **1. WI-FI**:
   ```cpp
   const char* AP_PASS = "your-own-password";   // 8+ characters
   const char* HOTSPOT_SSID = "";                // optional: your phone hotspot (2.4 GHz)
   const char* HOTSPOT_PASS = "";
   ```
5. Edit section **3. CALIBRATION** with your values (next section).
6. Click **Upload**. If you get *"Wrong boot mode detected"*, unplug the wire on GPIO2, upload, then reconnect it.
7. Open Serial Monitor at **115200 baud**. You should see one status line per second.

No extra libraries are needed.

## 4. Calibration

### 4.1 pH (two-point, with a check)

1. Flash `firmware/AquaSync_pH_Calibration/AquaSync_pH_Calibration.ino`. The pumps and aerator stay off throughout.
2. Serial Monitor at 115200 baud, line ending **Newline**.
3. Probe in **pH 6.86** buffer. Wait for `STABLE`, type `7` and press Enter.
4. Rinse. Probe in **pH 4.01**. Wait for `STABLE`, type `4` and press Enter.
5. Rinse. Probe in **pH 9.18**. Wait for `STABLE`, type `9` to check the result.
6. Copy the two printed lines into section 3 of the main firmware:
   ```cpp
   float PH_MV_AT_686 = ....;
   float PH_MV_AT_401 = ....;
   ```

A healthy probe gives a difference of **100–700 mV** between the 6.86 and 4.01 buffers. The sketch warns you if it falls outside that range.

### 4.1b Calibrating from the dashboard (no reflash)

With firmware v2.2 you can calibrate from the dashboard's *pH sensor & calibration* card:

1. Probe in **pH 6.86**: wait until *Stability* shows **STABLE**, press **Capture pH 6.86**.
2. Rinse, probe in **pH 4.01**: wait for STABLE, press **Capture pH 4.01**.
3. Optional: rinse, probe in **pH 9.18**, press **Check with pH 9.18** (PASS = within 0.2).

The values are saved on the ESP32 and survive power cuts. **Reset to code values** restores the numbers in the firmware file.

### 4.1c Sensor troubleshooting

1. **Board check without probe:** short the BNC centre pin to its outer ring. Po should read about **2.5 V** (D35 ≈ 1.65 V after the divider). If not, turn the potentiometer nearest the BNC.
2. **Wiring:** board on **5 V** with common GND; use **Po** (not Do/To) through the 10k/20k divider.
3. **Probe:** soak at least 1 hour in KCl storage solution (or pH 4 buffer); never store in distilled water. No change between buffers = dead probe.
4. **Noise when pumps run:** power from the supply, separate the probe cable from motor wires, check the flyback diodes.

### 4.1d Test mode (demo backup)

If the pH probe or turbidity sensor is not ready, tap **Test mode** on the dashboard. pH and turbidity are simulated on the ESP32, while the **real pumps, aerator, control logic and alarms** keep running. The dashboard shows *TEST MODE* and phone alerts are tagged "(test mode)". Use the scenario buttons (acid spill, empty base tank, refill) to show the controller reacting.

### 4.2 Turbidity

With the main firmware running, read `turb mV` on the Serial Monitor:
- probe in clean tap water → `TURB_MV_CLEAR`
- probe in very cloudy water (for example water with soil stirred in) → `TURB_MV_DIRTY`

### 4.3 Pump flow

In Manual mode, give five 3 s doses from one pump into a measuring cylinder (15 s in total). Divide the mL collected by 15 and set `PUMP_ML_PER_S`. Repeat for the other pump if they differ.

### 4.4 Phone alarms (optional)

1. Install the free **ntfy** app (Android or iPhone).
2. Tap **+** and subscribe to a private topic name, for example the one shown in the dashboard's *Phone alerts* card (server `ntfy.sh`).
3. Paste the same name into `NTFY_TOPIC` in the firmware and fill `HOTSPOT_SSID` / `HOTSPOT_PASS` so the ESP32 has internet.
4. Upload. Press the dashboard e-stop once to test: your phone should ring.

Anyone who knows the topic name can read the alerts, so use a long random name.

Shortcut for the demo dashboard: open `https://mancez.github.io/aquasync-ai/dashboard/?topic=<your-topic>&alerts=1` on any device and phone alerts are switched on there with your topic.

## 5. First run checklist

- [ ] Both relays click OFF at power-up (pumps must not run at boot)
- [ ] Dashboard opens at `http://192.168.4.1`
- [ ] pH reads 6.8–6.9 in the 6.86 buffer
- [ ] Manual mode: each pump runs for exactly the dose time
- [ ] Aerator slider changes the aerator speed
- [ ] Dashboard **E-STOP** stops everything; the hardware e-stop cuts power
- [ ] Unplugging the pH probe board shows *FAULT: check pH probe*
- [ ] Auto mode: the first pulses are logged with their response and learned gain

## 6. Troubleshooting

| Symptom | Likely cause | Fix |
|---|---|---|
| *Wrong boot mode* on upload | GPIO2 held by the relay input | Unplug GPIO2 during upload |
| pH stuck near 0 or 14, sensor fault | Divider missing, board unpowered, probe dry | Check wiring; soak the probe in storage solution |
| pH drifts slowly | Probe not conditioned, or ground loop | Recalibrate; make sure grounds are common |
| *pH not responding to base/acid* fault | Chemical tank empty, tube blocked or air-locked | Refill or prime, then **Acknowledge** |
| Aerator stuck at 60 % | No turbidity signal (`turbFault`) | Check the turbidity board power and AO wire |
| Pumps run at boot | Relay logic inverted | Check `RELAY_ACTIVE_LOW` matches your relay board |
| Dashboard shows **DEMO** on the ESP32 | Phone is not on the AquaSync-AI network | Join the network; turn off mobile data if the phone keeps switching |
| ESP32 resets when a pump starts | Supply dip or missing flyback diode | Fit the diodes; power from the RD-65A, not USB |
