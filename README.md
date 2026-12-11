# AquaSync AI

**Low-cost, AI-controlled wastewater neutralisation and aeration for small factories.**
AIMS Student Symposium 2026 · Group 4 · International Islamic University Malaysia (IIUM)

Small factories (textile dyeing, metal finishing, food processing) must neutralise their wastewater before it reaches the drain or river. Most still dose chemicals by eye. AquaSync AI replaces the guesswork: an ESP32 reads pH and turbidity, learns how each tank responds to a dose, and drives two dosing pumps and an aerator. It stops itself on faults, and a person always has the final say.

| | |
|---|---|
| 🌐 **Website** | `https://<your-username>.github.io/aquasync-ai/` |
| 📊 **Dashboard (demo mode)** | `https://<your-username>.github.io/aquasync-ai/dashboard/` |
| 🎬 **Concept video** | [`media/AquaSync_AI_Concept_Demo.mp4`](media/AquaSync_AI_Concept_Demo.mp4) |
| 🖨️ **A1 poster** | [`AquaSync_AI_Poster_A1.pdf`](AquaSync_AI_Poster_A1.pdf) |
| 📈 **Cost model** | [`AquaSync_ROI_Model.xlsx`](AquaSync_ROI_Model.xlsx) |

## How it works

```
 pH probe ─┐                         ┌─► Acid pump  (relay, D2)
           ├─► ESP32 + AI ─► relays ─┼─► Base pump  (relay, D4)
 Turbidity ┘   (validate, decide)    └─► Aerator    (MOSFET PWM, D13)
                    │
                    └─► Own Wi-Fi dashboard (http://192.168.4.1) · manual mode · emergency stop
```

1. **Measure** pH (D35) and turbidity (D34) every 200 ms, median-filtered.
2. **Think**: if pH is outside the band (default 6.5–8.5), size a pulse from the **learned gain** (pH change per second of pumping).
3. **Dose** one short pulse (0.4–3 s), then wait 10 s for mixing.
4. **Check** how far pH moved and update the gain. Three pulses with no response trigger a fault and stop dosing.

The aerator speed follows turbidity (30% for clear water, up to 100% for dirty water). Hard limits apply throughout: 90 s of pumping per hour, an emergency stop, and sensor-loss detection.

## Repository

```
index.html                 Project website (GitHub Pages root)
journal/                   Build photos used on the website
dashboard/index.html       Control dashboard (runs in demo mode when not on the ESP32)
firmware/
  AquaSync_ESP32_v2/       Main firmware: control logic + built-in web dashboard (no Blynk)
  AquaSync_pH_Calibration/ pH calibration sketch (buffers 4.00 / 6.86 / 9.18)
docs/wiring.html           Wiring diagram
docs/build.html            Build concept sketch
media/                     Concept demo video
AquaSync_AI_Poster_A1.pdf  Symposium poster
AquaSync_ROI_Model.xlsx    Cost and payback model
```

## Flashing the firmware

1. Arduino IDE → board **ESP32 Dev Module** (package "esp32 by Espressif"). No extra libraries needed.
2. In `AquaSync_ESP32_v2.ino`, set **`AP_PASS`** to your own password (8+ characters). Optionally fill `HOTSPOT_SSID` / `HOTSPOT_PASS` so it also joins your phone hotspot.
3. Paste your calibration values (`PH_MV_AT_686`, `PH_MV_AT_401`, `TURB_MV_CLEAR`, `TURB_MV_DIRTY`, `PUMP_ML_PER_S`).
4. Upload. If you see "Wrong boot mode", unplug the D2 wire, upload, then plug it back in.
5. Join the **AquaSync-AI** Wi-Fi and open **http://192.168.4.1** (or `http://aquasync.local`).

## Hardware

ESP32 NodeMCU-32S · PH-4502C board + E-201-C probe · analogue turbidity sensor · 4-channel relay module (active-LOW) · 2 × 12 V peristaltic pumps · IRF520 MOSFET module + aerator · Mean Well RD-65A (5 V / 12 V) · 3 A fuse · emergency stop · 10k/20k dividers on both analogue inputs · flyback diodes (1N4007 on the pumps, 1N5819 on the aerator).

## Results so far (bench prototype)

- The aerator sped up from **30% to 54%** by itself as the water clouded (turbidity signal 3.16 V → 2.18 V).
- A sensor fault stopped dosing and raised an alert.
- pH calibration and hand-vs-AquaSync trials are in progress.

The savings figures (≈ RM 10,000 a year and a 17-month payback for a 50 m³/day dye house) are **modelled** in the Excel file and have not yet been measured in a factory.

## How we used AI

AI tools helped us write the firmware, design the website, poster, dashboard and video, and polish the writing. We chose the parts, built, soldered, wired, calibrated and tested everything ourselves.

## Team

- **Muhammad Akmal Fahmi Bin Mohd Fairus**: electronics, chemistry, business case
- **Muhammad Ikhwan Bin Azhar**: bench testing, trials, symposium demo

## License

MIT. See [LICENSE](LICENSE).
