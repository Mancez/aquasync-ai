# AquaSync AI — merged dashboard + AI layer

Your v2.2 dashboard, served from a laptop, with an AI layer added on top. It runs in
three modes:

| Mode | pH | Pumps & aerator | Use it for |
|------|----|-----------------|------------|
| `hil` (hardware-in-the-loop) | simulated on the laptop | **REAL**, driven through the ESP32 | **the symposium**: shows the prototype working |
| `demo` | simulated | simulated | rehearsing, or if the ESP32 isn't available |
| `live` | real ESP32 sensor | real | after the pH probe is repaired |

Nothing on the ESP32 changes. **There's no reflash.** The laptop uses the ESP32's existing
`/api/cmd` endpoints (manual dose, aerator, e-stop), exactly like your manual-mode tests.

---

## Before Thursday (do this at home, with internet)

1. Install Python 3.10 or newer (python.org; tick **"Add Python to PATH"**).
2. In this folder, run:
   ```
   pip install -r requirements.txt
   ```
3. Rehearse with no hardware: double-click **`start_demo.bat`** (or run `python server.py --mode demo`)
   and open **http://localhost:8000**.

Install now: once the laptop joins the ESP32's Wi-Fi it has no internet, so `pip install` won't work then.

## At the symposium (real pumps)

1. Power the ESP32 and pumps. On the laptop, join the Wi-Fi **AquaSync-AI**.
2. Double-click **`start_symposium.bat`** (runs `python server.py --mode hil --pulse-scale 0.5`).
3. Open **http://localhost:8000**. The header shows **PROTOTYPE · REAL PUMPS**.
4. Optional: visitors can join AquaSync-AI on their phones and open the
   "on a phone" address the server prints. If Windows asks, allow Python on private networks.

`--pulse-scale 0.5` makes each real pulse half as long as the simulated one, so the
pumps still move visibly but use less test water and less of the ESP32's own
**90 s/hour dose limit**. If the ESP32 refuses doses, the "Prototype hardware" card says
so. That's your on-device safety working. Power-cycling the ESP32 resets the hourly budget.

---

## 3-minute demo script for judges

1. **The prototype is real.** Point at the "Prototype hardware" card while a pump
   pulses and the aerator changes speed. Only the pH reading is simulated, because the probe is
   offline. Press **EMERGENCY STOP** and the real hardware stops, then release it.
2. **What the AI learned.** The AI band shows the live anomaly index. "It learned
   180 min of normal operation; 0 is the alarm threshold."
3. **Press "Slow acid leak (AI-only)".** pH stays in band, and your current alarms
   (probe fault, controller fault, legal limit for 60 s) stay **SILENT**. In about a minute
   the **AI INSIGHT** banner appears: *Continuous acid load (slow drift)*. The card
   explains why: "pH keeps falling with the pumps off", with evidence numbers.
4. **Press "Refill tank & reset"**, then **"Strong acid spill"**. The AI flags it in about 4 s;
   the current legal-limit alarm needs 60 s. The badge shows **"AI 56 s earlier"**.
5. **Close:** "Control and safety stay on the ESP32. The AI is an advisory layer:
   it catches problems the fixed alarms can't see, earlier, and tells the engineer
   what to check."

---

## Where the AI is (be precise when asked)

| Layer | Runs on | What it is |
|-------|---------|-----------|
| Adaptive dosing (learned gain) | ESP32 | adaptive controller, not ML |
| **Anomaly detection** | laptop | **ML**: per-feature normal ranges learned from data + Isolation Forest for unusual combinations |
| **Recommendations** | laptop | evidence-based template; **Claude (LLM)** if `ANTHROPIC_API_KEY` is set and there's internet |

The AI computes 9 behaviour features every second (pH level, rate, 1-min mean/min,
variability, dosing in the last 1 and 5 min, **pH slope with the pumps off**, **pH
response to dosing**). It's trained only on normal operation, so it needs no fault labels.
A reading of 0 (no probe signal) goes through a **data-quality check** first and is never
fed into the model.

### Self-test results (`python selftest.py`, 3 independent simulated tanks each)

| Fault | AI flags it | Current alarms | AI diagnosis |
|-------|-------------|----------------|--------------|
| Strong acid spill | +4 s | +60 s | Strong acid shock |
| Base tank empty | +4 to +17 s | +39 s | Base dosing not raising pH |
| pH probe failure | +0 s | +0 s | Probe signal lost |
| **Slow acid leak** | **+52 to +58 s** | **silent** | Continuous acid load |
| 3 h normal operation | 2 false alarms | n/a | n/a |

These numbers come from the **simulated tank**. Say so if asked. Real-plant accuracy
needs data from the repaired probe or a factory pilot.

---

## Files

| File | Role |
|------|------|
| `server.py` | laptop server: dashboard + ESP32-compatible API + AI endpoints; demo / hil / live |
| `web/dashboard.html` | your v2.2 dashboard + AI panels + prototype-hardware panel |
| `tanksim.py` | Python port of the v2.2 control logic + tank model (+ slow-leak scenario) |
| `ai_engine.py` | features, hybrid anomaly model, comparison with current alarms, recommendations |
| `selftest.py` | headless test of every scenario + false-alarm rate |
| `start_demo.bat`, `start_symposium.bat` | one-click launchers (Windows) |
| `run_demo.py`, `phbench.py`, `load_dataset.py`, `model.py`, `features.py`, `baseline.py`, `evaluate.py`, `recommend.py`, `logger.py` | earlier offline research benchmark (Hall–Seborg pH model; loader for the Terzi et al. 2021 Zenodo dataset) |

## Stack summary (say it out loud)

> An ESP32 controller with on-device safety; a Python laptop service with a
> scikit-learn anomaly model trained on normal operation; Claude API for plain-language
> recommendations; and one web dashboard that drives the real pumps over Wi-Fi.
