"""
Laptop tank simulator for the merged dashboard.  SIMULATED pH -- clearly labelled.

A Python port of two things you already have:
  - the AquaSync v2.2 firmware control logic (pulse dosing, 10 s mixing wait,
    learned gain, 3-pulse no-response fault, hourly dose limit, e-stop, and
    "no dosing while the pH probe is faulty"), and
  - the tank model from your dashboard's built-in demo simulator (production
    batches, buffer, strong acid spill, empty base tank, probe failure),
plus one scenario the firmware cannot simulate: a slow acid leak (drift).

It returns exactly the same JSON fields as the ESP32's /api/state, so the
dashboard works unchanged. In hardware-in-the-loop mode every pump pulse it
decides on is also sent to the real ESP32 (see server.py), so the real pumps
and aerator move while only the broken pH reading is simulated.
"""
import random

SUB = 0.2                     # internal step (s) -- same as the firmware control tick
PH_PER_S_BASE = 0.198         # pH change per second of pumping (dashboard model)


class TankSim:
    PULSE_MIN, PULSE_MAX = 0.4, 3.0
    MIX_WAIT = 10.0
    GAIN_START = 0.30
    MIN_RESPONSE = 0.05
    NO_RESPONSE_LIMIT = 3
    PUMP_ML_PER_S = 1.5
    MANUAL_MAX = 3.0
    AER_MIN, AER_MAX = 30, 100

    def __init__(self, seed=None, dose_limit_s=400.0, batch_every=(90.0, 150.0)):
        # dose_limit_s: the firmware uses 90 s/h for real factory batches (~every
        # 30 min). The demo compresses batches to ~every 2 min, so the laptop's own
        # limit is scaled up; the REAL ESP32 still enforces its 90 s/h on hardware.
        self.rng = random.Random(seed)
        self.dose_limit = dose_limit_s
        self.batch_every = batch_every
        self.t = 0.0
        # ---- plant ----
        self.ph_true = 7.1
        self.buf = 1.0
        self.turb, self.turb_target = 22.0, 22.0
        self.base_empty = False
        self.probe_until = -1.0
        self.leak, self.leak_target = 0.0, 0.0
        self.next_batch = 45.0
        # ---- controller (firmware state) ----
        self.ph_now = 7.1
        self.ph_low, self.ph_high = 6.5, 8.5
        self.auto, self.estop, self.fault = True, False, False
        self.fault_msg = ""
        self.manual_pct = 50
        self.state = "idle"
        self.pump = None
        self.last_pump = None
        self.phase_end = self.pump_start = 0.0
        self.manual_pulse = False
        self.pulse_len = self.ph_at_pulse = 0.0
        self.gain = self.GAIN_START
        self.no_resp = 0
        self.acid_ml = self.base_ml = 0.0
        self.pump_s_hour = 0.0
        self.hour_start = 0.0
        self.aer_pct = 0
        self.sensor_fault = False
        # ---- outputs ----
        self.logs, self.log_counter = [], 0
        self.events = []          # (kind, value) for hardware-in-the-loop: ("dose", (pump, s))
        self.log("AquaSync AI laptop simulation started. Pumps off.")

    # ------------------------------------------------------------ helpers
    def log(self, msg):
        self.log_counter += 1
        self.logs.append({"id": self.log_counter, "t": int(self.t), "m": msg})
        if len(self.logs) > 40:
            self.logs.pop(0)

    def _start_pump(self, pump, secs):
        self._stop_pump()
        self.pump, self.last_pump = pump, pump
        self.pump_start = self.t
        self.phase_end = self.t + secs
        self.events.append(("dose", (pump, round(secs, 1))))

    def _stop_pump(self):
        if self.pump:
            ran = self.t - self.pump_start
            if self.pump == "acid":
                self.acid_ml += ran * self.PUMP_ML_PER_S
            else:
                self.base_ml += ran * self.PUMP_ML_PER_S
            self.pump_s_hour += ran
        self.pump = None
        self.manual_pulse = False

    def _set_fault(self, msg):
        self._stop_pump()
        self.state, self.fault, self.fault_msg = "idle", True, msg
        self.log("FAULT: " + msg + " Dosing stopped, operator alerted.")

    def _clear_fault(self):
        self.fault, self.fault_msg, self.no_resp = False, "", 0
        self.log("Operator acknowledged fault. Dosing re-enabled.")

    def predicted_pulse(self):
        if self.ph_low <= self.ph_now <= self.ph_high:
            return 0.0
        err = abs((self.ph_low + self.ph_high) / 2 - self.ph_now)
        return max(self.PULSE_MIN, min(self.PULSE_MAX, err / self.gain * 0.6))

    def status(self):
        if self.estop:
            return "EMERGENCY STOP"
        if self.sensor_fault:
            return "FAULT: check pH probe"
        if self.fault:
            return "FAULT: " + self.fault_msg
        if not self.auto:
            return ("Manual " + self.pump + " dose") if self.manual_pulse and self.pump else "Manual mode"
        if self.state == "dosing":
            return f"Dosing {self.pump} {self.pulse_len:.1f} s"
        if self.state == "mixing":
            return "Mixing, checking response"
        if self.ph_now < self.ph_low:
            return "pH low"
        if self.ph_now > self.ph_high:
            return "pH high"
        return "pH in band"

    # ------------------------------------------------------------ simulation
    def step(self, dt):
        for _ in range(max(1, int(round(dt / SUB)))):
            self._tick()

    def _batch(self):
        r = self.rng
        direction = -1 if r.random() < 0.55 else 1
        self.ph_true = max(2.0, min(12.0, self.ph_true + direction * (1.0 + r.random() * 1.2)))
        self.turb_target = 18 + r.random() * 65
        self.log(f"New batch from the production line: pH {self.ph_true:.2f}.")

    def _tick(self):
        r = self.rng
        self.t += SUB
        t = self.t
        if t >= self.next_batch and self.state == "idle" and self.pump is None:
            self._batch()
            self.next_batch = t + r.uniform(*self.batch_every)
        if t - self.hour_start >= 3600:
            self.hour_start, self.pump_s_hour = t, 0.0
        # turbidity
        self.turb += (self.turb_target - self.turb) * 0.1 * SUB
        self.turb_target += (22 - self.turb_target) * 0.002 * SUB
        # pumps act on the tank
        if self.pump == "base" and not self.base_empty:
            self.ph_true += PH_PER_S_BASE * self.buf * SUB
        elif self.pump == "acid":
            self.ph_true -= PH_PER_S_BASE * self.buf * SUB
        self.buf += (1 - self.buf) * 0.0003 * SUB
        # slow acid leak (drift scenario) ramps in over a few minutes
        self.leak += (self.leak_target - self.leak) * 0.02 * SUB
        self.ph_true -= self.leak * SUB
        self.ph_true += (7.15 - self.ph_true) * 0.0004 * SUB + (r.random() - 0.5) * 0.004
        self.ph_true = max(1.0, min(13.0, self.ph_true))
        # measurement: probe noise (~0.02 pH, typical for a hobby pH board), then the
        # same 0.7/0.3 low-pass filter as the firmware
        self.ph_now = 0.7 * self.ph_now + 0.3 * (self.ph_true + r.gauss(0.0, 0.02))
        self.sensor_fault = t < self.probe_until
        # aerator follows turbidity (as firmware)
        if self.estop:
            self.aer_pct = 0
        elif self.auto:
            self.aer_pct = int(self.AER_MIN + (self.AER_MAX - self.AER_MIN) * self.turb / 100.0)
        else:
            self.aer_pct = self.manual_pct
        self._control()

    def _control(self):
        """Line-by-line port of controlTick() in AquaSync_ESP32_v2.2.ino."""
        t = self.t
        if self.manual_pulse:
            if self.estop or self.auto or t >= self.phase_end:
                self._stop_pump()
                self.log("Manual dose finished.")
            return
        if self.estop or not self.auto or self.fault or self.sensor_fault:
            if self.pump:
                self._stop_pump()
                self.log(f"Pump stopped ({self.status()}).")
            self.state = "idle"
            return
        if self.state == "dosing":
            if t >= self.phase_end:
                self._stop_pump()
                self.state, self.phase_end = "mixing", t + self.MIX_WAIT
        elif self.state == "mixing":
            if t >= self.phase_end:
                if self.last_pump == "base":
                    moved = self.ph_now - self.ph_at_pulse
                else:
                    moved = self.ph_at_pulse - self.ph_now
                if moved < self.MIN_RESPONSE:
                    self.no_resp += 1
                    self.log(f"pH moved only {moved:.2f} after pulse "
                             f"({self.no_resp}/{self.NO_RESPONSE_LIMIT} with no response).")
                    if self.no_resp >= self.NO_RESPONSE_LIMIT:
                        self._set_fault(f"pH not responding to {self.last_pump}. "
                                        "Check chemical tank and tubing.")
                else:
                    self.no_resp = 0
                    self.gain = max(0.02, min(3.0, 0.7 * self.gain + 0.3 * moved / self.pulse_len))
                    self.log(f"Response {moved:.2f} pH in {self.pulse_len:.1f} s. "
                             f"Learned gain now {self.gain:.2f} pH/s.")
                self.state = "idle"
        elif self.ph_now < self.ph_low or self.ph_now > self.ph_high:
            if self.pump_s_hour >= self.dose_limit:
                self._set_fault("Hourly dose limit reached.")
                return
            length = self.predicted_pulse()
            p = "base" if self.ph_now < self.ph_low else "acid"
            self.pulse_len, self.ph_at_pulse = length, self.ph_now
            side = f"below {self.ph_low:.1f}. Base" if p == "base" else f"above {self.ph_high:.1f}. Acid"
            self.log(f"pH {self.ph_now:.2f} {side} pulse {length:.1f} s.")
            self._start_pump(p, length)
            self.state = "dosing"

    # ------------------------------------------------------------ API (same as ESP32)
    def state_json(self):
        mv = 0 if self.sensor_fault else int(1650 - (self.ph_now - 6.86) * 80.7)
        return {
            "ph": 0.0 if self.sensor_fault else round(self.ph_now, 2),
            "phMv": mv, "turb": int(self.turb), "turbMv": int(2800 - self.turb * 18),
            "aerPct": self.aer_pct,
            "acid": self.pump == "acid", "base": self.pump == "base",
            "state": self.state, "status": self.status(),
            "auto": self.auto, "estop": self.estop, "fault": self.fault,
            "faultMsg": self.fault_msg, "sensorFault": self.sensor_fault, "turbFault": False,
            "phLow": self.ph_low, "phHigh": self.ph_high, "gain": round(self.gain, 3),
            "noResp": self.no_resp, "noRespLimit": self.NO_RESPONSE_LIMIT,
            "pumpS": round(self.pump_s_hour, 1), "pumpLimit": int(self.dose_limit),
            "acidMl": round(self.acid_ml, 1), "baseMl": round(self.base_ml, 1),
            "lastPulse": round(self.pulse_len, 2), "nextPulse": round(self.predicted_pulse(), 2),
            "uptime": int(self.t), "logId": self.log_counter, "rssi": 0,
            "test": True, "mvAvg": mv, "mvSpan": 3, "mvN": 25, "cal686": 1650, "cal401": 1880,
        }

    def log_since(self, since):
        return [l for l in self.logs if l["id"] > since]

    def cmd(self, q):
        """Handle the same query parameters as the firmware's /api/cmd."""
        if "mode" in q:
            want_auto = q["mode"] == "auto"
            if want_auto and not self.auto and self.fault:
                self._clear_fault()
            if want_auto != self.auto:
                self.auto = want_auto
                if self.manual_pulse:
                    self._stop_pump()
                self.log("Automatic control on." if self.auto else "Manual mode. Pumps held off.")
        if "estop" in q:
            s = q["estop"] == "1"
            if s != self.estop:
                self.estop = s
                if s:
                    self._stop_pump()
                    self.state = "idle"
                self.log("EMERGENCY STOP pressed." if s else "Emergency stop released.")
        if "ack" in q and self.fault:
            self._clear_fault()
        if "low" in q or "high" in q:
            lo = float(q.get("low", self.ph_low))
            hi = float(q.get("high", self.ph_high))
            if lo >= 4.0 and hi <= 10.0 and hi - lo >= 0.5:
                self.ph_low, self.ph_high = lo, hi
                self.log(f"pH limits set to {lo:.1f} to {hi:.1f}.")
            else:
                self.log("Rejected pH limits (must be 4.0-10.0, 0.5 apart).")
        if "aer" in q:
            self.manual_pct = max(0, min(100, int(float(q["aer"]))))
        if "dose" in q:
            s = max(0.2, min(self.MANUAL_MAX, float(q.get("s", 1.0))))
            if self.auto:
                self.log("Manual dose refused: switch to Manual first.")
            elif self.estop:
                self.log("Manual dose refused: emergency stop is on.")
            elif self.pump:
                self.log("Manual dose refused: a pump is already running.")
            else:
                p = "acid" if q["dose"] == "acid" else "base"
                self.pulse_len = s
                self._start_pump(p, s)
                self.manual_pulse = True
                self.log(f"Manual {p} dose {s:.1f} s.")
        if "reset" in q:
            self.acid_ml = self.base_ml = 0.0
            self.log("Dose totals reset.")
        if "test" in q:
            self.log("pH is simulated on the laptop (the pH probe is not in use).")
        if "sim" in q:
            s = q["sim"]
            if s == "acid":
                self.ph_true, self.buf, self.turb_target = 2.3, 0.3, 88
                self.log(f"Test: strong acid spill enters the tank (pH {self.ph_true:.2f}).")
            elif s == "alkali":
                self.ph_true, self.turb_target = 10.0, 60
                self.log("Test: alkaline batch arrives (pH 10.00).")
            elif s == "empty":
                self.base_empty = True
                self.ph_true = min(self.ph_true, 4.6)
                self.log(f"Test: acidic batch arrives (pH {self.ph_true:.2f}) and the base tank is empty.")
            elif s == "probe":
                self.probe_until = self.t + 60
                self.log("Test: pH probe signal lost (60 s).")
            elif s == "drift":
                self.leak_target = 0.02
                self.log("Test: slow acid leak starts upstream (pH drift).")
            elif s == "refill":
                self.base_empty = False
                self.leak_target = self.leak = 0.0
                self.probe_until = -1.0
                if self.fault:
                    self._clear_fault()
                self.log("Test: tanks refilled, leak fixed, probe restored.")
