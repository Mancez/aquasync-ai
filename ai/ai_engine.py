"""
AquaSync AI engine -- runs on the laptop behind the merged dashboard.

Once per second it receives one controller state (laptop simulation or real ESP32)
and:
  1. builds features from the last few minutes of pH and pump activity,
  2. scores them with an Isolation Forest trained on NORMAL operation only,
  3. compares its verdict with the alarms your CURRENT system already raises,
  4. opens an "episode" for each sustained anomaly and writes a recommendation
     (observation -> evidence -> possible cause -> inspection step).

"Current alarms" (the baseline the AI is compared against) are copied from the
v2.2 firmware/dashboard alarm logic: pH probe fault, controller fault (no response
or dose limit), and pH outside the legal 5.5-9.0 for over 60 s.
"""
import json
import threading
import urllib.request
from collections import deque

import numpy as np
from sklearn.ensemble import IsolationForest
from sklearn.preprocessing import StandardScaler

import config

FEATURES = ["ph", "ph_rate", "ph_mean60", "ph_min60", "ph_std15", "dose60", "dose300",
            "idle_slope60", "dose_response120"]
LABELS = {"ph": "pH level", "ph_rate": "pH change per second", "ph_mean60": "1-min average pH",
          "ph_min60": "1-min minimum pH", "ph_std15": "short-term pH variability",
          "dose60": "dosing in the last minute", "dose300": "dosing in the last 5 minutes",
          "idle_slope60": "pH slope with pumps off", "dose_response120": "pH response to dosing"}
HIST = 600              # seconds of history kept
WARMUP = 60             # seconds before the AI starts scoring
LEGAL_HOLD = 60         # firmware: legal alarm after 60 s outside 5.5-9.0
PERSIST_K, PERSIST_NEED = 7, 5   # flag only if 5 of the last 7 seconds look abnormal
CLOSE_AFTER = 45        # seconds of normal before an episode closes (keeps recovery in one episode)
ONSET = 60              # seconds after the start used to diagnose the cause


def idle_slope(ph, pump, n=90, k=5, guard=3):
    """
    How fast pH moves while NO pump is running (pH per second).

    In a healthy tank pH sits almost still between doses; a hidden acid leak makes
    it keep sliding even with the pumps off. We take every k-second span in the last
    n seconds with no pumping in the span or the `guard` seconds before it (so the
    tail of a dose response is not counted), drop batch jumps, and return the median
    slope. Spans are short because the controller may pulse every ~13 s.
    """
    ph, pump = ph[-n:], pump[-n:]
    if len(ph) <= k + guard + 5:
        return float('nan')
    cs = np.concatenate([[0.0], np.cumsum(pump)])
    i = np.arange(guard, len(ph) - k)
    quiet = (cs[i + k + 1] - cs[i - guard]) == 0
    dph = ph[i + k] - ph[i]
    ok = quiet & (ph[i] > 0.1) & (ph[i + k] > 0.1) & (np.abs(dph) < 0.5)
    return float(np.median(dph[ok] / k)) if ok.sum() >= 5 else float('nan')


NEUTRAL_RESPONSE = 0.2   # pH/s per second of pumping when there is no recent dose to judge


def dose_response(ph, d, n=120, tail=3):
    """
    How much the pH actually moved per second of pumping, in the direction the
    pump should push it (base up, acid down), over the last n seconds. A healthy
    tank responds at ~0.2 pH/s; an empty reagent tank, blocked line or a heavily
    buffered spill responds far less. d: +1 base pump on, -1 acid pump on, 0 off.
    """
    ph, d = ph[-n:], d[-n:]
    vals, i, L = [], 0, len(d)
    while i < L:
        if d[i] == 0:
            i += 1
            continue
        a, s = i, d[i]
        while i < L and d[i] == s:
            i += 1
        b, end = i - 1, min(i - 1 + tail, L - 1)
        if end > b and ph[a] > 0.1 and ph[end] > 0.1:
            vals.append(s * (ph[end] - ph[a]) / (b - a + 1))
    return float(np.median(vals)) if vals else NEUTRAL_RESPONSE


def features(ph, d):
    """ph: pH, d: pump direction (+1 base, -1 acid, 0 off); 1 sample/s, oldest->newest."""
    pump = np.abs(d)
    w60, w15 = ph[-60:], ph[-15:]
    return [ph[-1], ph[-1] - ph[-2], w60.mean(), w60.min(), w15.std(),
            pump[-60:].mean(), pump[-300:].mean(), idle_slope(ph, pump), dose_response(ph, d)]


class AIEngine:
    def __init__(self):
        self.lock = threading.Lock()
        self.t, self.ph, self.pump = deque(maxlen=HIST), deque(maxlen=HIST), deque(maxlen=HIST)
        self.base, self.acid = deque(maxlen=HIST), deque(maxlen=HIST)
        self.scores, self.ai_flags, self.rule_flags = (deque(maxlen=300) for _ in range(3))
        self.raw = deque(maxlen=PERSIST_K)
        self.legal_since = None
        self.m = None
        self.last_slope = 0.0
        self.drivers = []
        self.trained_on = ""
        self.normal = {"dose300": 0.05, "ph_mean": 7.2}
        self.episodes, self.open_ep, self.ep_id = [], None, 0
        self.rules_only, self.rule_ep = 0, None
        self.last_state = {}

    # ------------------------------------------------------------ training
    @staticmethod
    def _rows(ph, pump, start):
        """Feature rows for every second from `start`, carrying the slope forward."""
        rows, last = [], 0.0
        for i in range(start, len(ph)):
            r = features(ph[max(0, i + 1 - HIST):i + 1], pump[max(0, i + 1 - HIST):i + 1])
            if np.isnan(r[7]):
                r[7] = last
            last = r[7]
            rows.append(r)
        return rows

    def _fit(self, X, source):
        """
        Hybrid normal-behaviour model, learned only from normal data:
          * per-feature normal ranges (robust median / spread) -> catches a single
            behaviour going far out of range, and tells us WHICH one (explainable);
          * Isolation Forest -> catches unusual COMBINATIONS of features.
        Both are scaled so that 0 = alarm threshold, set so ~0.1-0.3% of normal
        seconds exceed it before the persistence filter.
        """
        scaler = StandardScaler().fit(X)
        iforest = IsolationForest(n_estimators=200, contamination=0.003,
                                  random_state=config.MODEL_RANDOM_STATE).fit(scaler.transform(X))
        med = np.median(X, axis=0)
        spread = np.maximum(np.median(np.abs(X - med), axis=0) * 1.4826,
                            np.maximum(0.1 * X.std(axis=0), 1e-3))
        # each feature gets its OWN limit: the extent of 99.9% of normal seconds,
        # plus 25% headroom (one global limit would be set by the noisiest feature)
        p999 = np.maximum(np.percentile(np.abs(X - med) / spread, 99.9, axis=0), 1.0)
        if_scores = -iforest.decision_function(scaler.transform(X))
        m = {"scaler": scaler, "iforest": iforest, "med": med, "spread": spread,
             "p999": p999, "headroom": 1.25, "if_ref": float(max(if_scores.std(), 1e-3))}
        with self.lock:
            self.m, self.trained_on = m, source
            self.normal = {"dose300": float(med[6]), "ph_mean": float(med[2]),
                           "response": float(med[8])}

    def _score(self, row):
        """Anomaly index (0 = threshold) and the two features that drive it."""
        m = self.m
        # r = how far each behaviour is, relative to the edge of its learned normal range
        r = np.abs(np.array(row) - m["med"]) / m["spread"] / m["p999"]
        if_s = -m["iforest"].decision_function(m["scaler"].transform([row]))[0] / m["if_ref"]
        index = float(max(r.max() / m["headroom"] - 1.0, if_s))
        top = np.argsort(-r)[:2]
        drivers = [{"feature": LABELS[FEATURES[i]], "x_normal": round(float(r[i]), 1)}
                   for i in top]
        return index, drivers

    def fit_on_simulation(self, seconds=10800, seeds=(11, 12, 13)):
        """Learn 'normal' from the laptop tank running with no faults (several runs)."""
        from tanksim import TankSim
        rows = []
        for seed in seeds:
            sim = TankSim(seed=seed)
            ph, pump = [], []
            for _ in range(seconds // len(seeds) + 300):
                sim.step(1.0)
                st = sim.state_json()
                ph.append(st["ph"])
                pump.append(1.0 if st["base"] else (-1.0 if st["acid"] else 0.0))
            rows += self._rows(np.array(ph), np.array(pump), 300)
        self._fit(np.array(rows), f"{seconds // 60} min of simulated normal operation "
                                  f"({len(seeds)} independent runs)")

    def learn_normal(self):
        """'Teach normal': refit on the last few minutes the operator says are normal."""
        with self.lock:
            ph, pump = np.array(self.ph), np.array(self.pump)
        if len(ph) < 180:
            return False, "Need at least 3 minutes of data first."
        self._fit(np.array(self._rows(ph, pump, 60)),
                  f"last {len(ph)} s of operator-confirmed normal data")
        return True, f"Re-trained on the last {len(ph)} s."

    # ------------------------------------------------------------ per-second update
    def update(self, st, now):
        sensor = bool(st.get("sensorFault"))
        ph = 0.0 if sensor else float(st.get("ph", 0.0))
        pump = 1.0 if st.get("base") else (-1.0 if st.get("acid") else 0.0)   # direction
        with self.lock:
            self.last_state = st
            self.t.append(now); self.ph.append(ph); self.pump.append(pump)
            self.base.append(1.0 if st.get("base") else 0.0)
            self.acid.append(1.0 if st.get("acid") else 0.0)

            # ---- baseline: the alarms the current system already raises ----
            out_legal = (not sensor) and (ph < config.PH_LEGAL_LOW or ph > config.PH_LEGAL_HIGH)
            if out_legal:
                self.legal_since = self.legal_since or now
            else:
                self.legal_since = None
            legal = out_legal and now - self.legal_since >= LEGAL_HOLD
            rule = bool(sensor or st.get("fault") or legal)

            # ---- AI ----
            # Data-quality gate first: a reading of 0 / probe fault is "no signal", not a
            # measurement, so it is flagged directly and never fed to the model.
            score, flag = 0.0, False
            if ph <= 0.1:
                self.raw.append(True)
                flag, score = True, 1.0
                self.drivers = [{"feature": "pH signal (data-quality check)", "x_normal": None}]
            elif self.m is not None and len(self.ph) >= WARMUP:
                row = features(np.array(self.ph), np.array(self.pump))
                if np.isnan(row[7]):
                    row[7] = self.last_slope
                self.last_slope = row[7]
                score, self.drivers = self._score(row)
                self.raw.append(score > 0)
                flag = sum(self.raw) >= PERSIST_NEED
            self.scores.append(round(score, 3))
            self.ai_flags.append(int(flag))
            self.rule_flags.append(int(rule))
            self._track(now, flag, rule, score)

    def _track(self, now, flag, rule, score):
        # rule episodes (to count alarms the AI missed)
        if rule and self.rule_ep is None:
            self.rule_ep = {"start": now, "overlap": self.open_ep is not None}
        elif rule and self.open_ep is not None:
            self.rule_ep["overlap"] = True
        elif not rule and self.rule_ep is not None:
            if not self.rule_ep["overlap"]:
                self.rules_only += 1
            self.rule_ep = None

        ep = self.open_ep
        if flag:
            if ep is None:
                self.ep_id += 1
                ep = {"id": self.ep_id, "start": now, "last": now, "end": None, "peak": score,
                      "rule_first": None, "rec": None, "llm_sent": False,
                      "drivers": list(self.drivers)}
                if self.rule_ep is not None:            # alarm was already active
                    ep["rule_first"] = self.rule_ep["start"]
                    self.rule_ep["overlap"] = True
                self.episodes.append(ep)
                self.open_ep = ep
            if score >= ep["peak"]:
                ep["peak"], ep["drivers"] = score, list(self.drivers)
            ep["last"] = now
        if ep is not None:
            if rule and ep["rule_first"] is None:
                ep["rule_first"] = now
            age = now - ep["start"]
            if age >= 8 and (ep["rec"] is None or int(age) % 10 == 0):
                ep["rec"] = self._recommend(ep, now)
            if not flag and now - ep["last"] >= CLOSE_AFTER:
                ep["end"] = ep["last"]
                ep["rec"] = self._recommend(ep, now)
                self.open_ep = None
                if config.LLM_API_KEY and not ep["llm_sent"]:
                    ep["llm_sent"] = True
                    threading.Thread(target=self._llm_upgrade, args=(ep,), daemon=True).start()
        if len(self.episodes) > 30:
            self.episodes.pop(0)

    # ------------------------------------------------------------ recommendations
    def _evidence(self, ep, now):
        # Diagnose from the ONSET of the episode (20 s before to 60 s after the start):
        # that is where the cause shows; later samples are mostly the recovery.
        t = np.array(self.t)
        sel = (t >= ep["start"] - 20) & (t <= ep["start"] + ONSET)
        ph, base, acid = np.array(self.ph)[sel], np.array(self.base)[sel], np.array(self.acid)[sel]
        valid = ph[ph > 0.1]
        direction = np.array(self.pump)
        pump = np.abs(direction)
        upto = int(sel.nonzero()[0][-1]) + 1 if sel.any() else len(pump)
        allph = np.array(self.ph)
        return {
            "idle_slope": idle_slope(allph[:upto], pump[:upto]) if upto > 61 else 0.0,
            "response": dose_response(allph[:upto], direction[:upto]) if upto > 10 else NEUTRAL_RESPONSE,
            "duration_s": int((ep["end"] or now) - ep["start"]),
            "ph_min": float(valid.min()) if valid.size else 0.0,
            "ph_max": float(valid.max()) if valid.size else 0.0,
            "ph_mean": float(valid.mean()) if valid.size else 0.0,
            "ph_change": float(valid[-1] - valid[0]) if valid.size > 1 else 0.0,
            "ph_last": float(valid[-1]) if valid.size else 0.0,
            "no_signal_frac": float(np.mean(ph <= 0.1)) if ph.size else 0.0,
            "base_duty": float(base.mean()) if base.size else 0.0,
            "acid_duty": float(acid.mean()) if acid.size else 0.0,
            "dose300": float(pump[-300:].mean()) if pump.size else 0.0,
            "normal_dose300": self.normal["dose300"],
            "controller_fault": self.last_state.get("faultMsg") or "",
        }

    def _recommend(self, ep, now):
        e = self._evidence(ep, now)
        ratio = e["dose300"] / max(e["normal_dose300"], 1e-3)
        if e["no_signal_frac"] > 0.3:
            cause = "pH probe signal lost"
            step = ("Check the pH probe, its cable and the board power. Dosing is blocked "
                    "until the signal returns, so the tank is unprotected meanwhile.")
        elif e["base_duty"] > 0.03 and e["response"] < 0.03:
            cause = "Base dosing is not raising the pH"
            step = ("The base pump is running but the pH is not responding. Check the base "
                    "reagent tank level and the dosing line for an empty tank, blockage or "
                    "air lock.")
        elif e["ph_min"] < 3.5:
            cause = "Strong acid shock entering the tank"
            step = ("Check upstream for an acid spill or abnormal batch. The tank is "
                    "responding only weakly, so recovery will be slow; confirm there is "
                    "enough base reagent.")
        elif e["idle_slope"] < -0.006 and e["ph_mean"] >= 6.0:
            cause = "Continuous acid load (slow drift)"
            step = (f"pH keeps falling by {abs(e['idle_slope']) * 60:.1f} pH/min even with the "
                    "pumps off, so the controller is quietly working harder. Look for an "
                    "acid leak or concentration change upstream before the base runs out.")
        elif e["ph_max"] > 9.5:
            cause = "Strong alkaline shock entering the tank"
            step = "Check upstream for an alkaline spill or cleaning-in-place discharge."
        elif ratio > 1.8 and e["ph_mean"] >= 6.0:
            cause = "Rising chemical demand"
            step = (f"pH is still being held, but dosing is {ratio:.1f}x normal. Check for a "
                    "change in the incoming wastewater before the reagent runs out.")
        else:
            cause = "Unusual treatment pattern"
            step = "Review the event log and the most recent batches around this time."
        # one plain sentence for the card (the full evidence stays behind "Show AI evidence")
        summary = {
            "pH probe signal lost": f"No pH signal for {e['no_signal_frac'] * 100:.0f}% of this event.",
            "Base dosing is not raising the pH": f"Base pump on {e['base_duty'] * 100:.0f}% of the time, but pH barely moves.",
            "Strong acid shock entering the tank": f"pH fell to {e['ph_min']:.1f}; the tank is responding weakly.",
            "Continuous acid load (slow drift)": f"pH keeps falling {abs(e['idle_slope']) * 60:.1f} pH/min with the pumps off.",
            "Strong alkaline shock entering the tank": f"pH rose to {e['ph_max']:.1f}.",
            "Rising chemical demand": f"Dosing is {ratio:.1f}x normal just to hold the pH.",
        }.get(cause, f"pH {e['ph_min']:.1f} to {e['ph_max']:.1f}; no clear cause yet.")
        # one action line for the card: what the engineer should do first
        action = {
            "pH probe signal lost": "Check the pH probe, its cable and the board power.",
            "Base dosing is not raising the pH": "Check the base reagent tank level and the dosing line.",
            "Strong acid shock entering the tank": "Check upstream for an acid spill or abnormal batch.",
            "Continuous acid load (slow drift)": "Look for an acid leak upstream before the base runs out.",
            "Strong alkaline shock entering the tank": "Check upstream for an alkaline spill or cleaning discharge.",
            "Rising chemical demand": "Check the incoming wastewater before the reagent runs out.",
        }.get(cause, "Review the event log and recent batches.")
        evidence = (f"pH {e['ph_min']:.2f}-{e['ph_max']:.2f} (mean {e['ph_mean']:.2f}); "
                    f"dosing {e['dose300'] * 100:.0f}% of the last 5 min vs "
                    f"{e['normal_dose300'] * 100:.0f}% normally; pH response to dosing "
                    f"{e['response']:.2f} pH/s (normal about {NEUTRAL_RESPONSE:.1f}); "
                    f"pH slope with pumps off "
                    f"{e['idle_slope'] * 60:+.2f} pH/min (normal about 0); "
                    f"{e['duration_s']} s so far")
        if e["no_signal_frac"] > 0.3:
            evidence = f"no pH signal for {e['no_signal_frac'] * 100:.0f}% of the episode; " + evidence
        drv = [d for d in ep.get("drivers", []) if d.get("x_normal")]
        why = ", ".join(f"{d['feature']} ({d['x_normal']:.1f}x the edge of its normal range)"
                        for d in drv if d["x_normal"] >= 1.0)
        obs = "The AI flagged behaviour that does not match the normal operation it learned"
        obs += f"; strongest signals: {why}." if why else "."
        return {"observation": obs, "summary": summary, "action": action, "vague": cause == "Unusual treatment pattern",
                "evidence": evidence, "cause": cause, "step": step, "source": "AI template",
                "_e": e}

    def _llm_upgrade(self, ep):
        """Optional: ask Claude to phrase the recommendation from the same evidence."""
        try:
            e = (ep.get("rec") or {}).get("_e")
            prompt = ("You support a wastewater pH-treatment engineer. From this evidence of "
                      "an anomaly flagged by a machine-learning detector, reply with ONLY a "
                      "JSON object with keys observation, evidence, cause, step (one short "
                      "sentence each). Do not invent numbers.\nEvidence: " + json.dumps(e))
            body = json.dumps({"model": config.LLM_MODEL, "max_tokens": 400,
                               "messages": [{"role": "user", "content": prompt}]}).encode()
            req = urllib.request.Request(
                "https://api.anthropic.com/v1/messages", data=body, method="POST",
                headers={"x-api-key": config.LLM_API_KEY, "anthropic-version": "2023-06-01",
                         "content-type": "application/json"})
            with urllib.request.urlopen(req, timeout=15) as r:
                text = json.loads(r.read())["content"][0]["text"]
            data = json.loads(text[text.index("{"): text.rindex("}") + 1])
            with self.lock:
                ep["rec"] = {**ep["rec"], **{k: str(data[k]) for k in
                             ("observation", "evidence", "cause", "step") if k in data},
                             "source": "Claude (LLM)"}
        except Exception:
            pass        # keep the template recommendation

    # ------------------------------------------------------------ dashboard view
    def snapshot(self):
        with self.lock:
            eps = []
            for ep in reversed(self.episodes[-10:]):
                rf = ep["rule_first"]
                rec = {k: v for k, v in (ep["rec"] or {}).items() if k != "_e"} or None
                eps.append({"id": ep["id"], "start": ep["start"], "end": ep["end"],
                            "open": ep["end"] is None, "peak": round(ep["peak"], 2),
                            "caught_by_rules": rf is not None,
                            "lead_s": None if rf is None else round(rf - ep["start"]),
                            "drivers": ep.get("drivers", []),
                            "rec": rec})
            both = [e for e in self.episodes if e["rule_first"] is not None]
            leads = [e["rule_first"] - e["start"] for e in both if e["rule_first"] > e["start"]]
            return {
                "ready": self.m is not None, "trained_on": self.trained_on, "drivers": self.drivers,
                "warming": len(self.ph) < WARMUP, "warmup_left": max(0, WARMUP - len(self.ph)),
                "score": self.scores[-1] if self.scores else 0.0,
                "ai_flag": bool(self.ai_flags and self.ai_flags[-1]),
                "rule_flag": bool(self.rule_flags and self.rule_flags[-1]),
                "scores": list(self.scores), "ai_flags": list(self.ai_flags),
                "rule_flags": list(self.rule_flags),
                "counters": {"ai_only": len(self.episodes) - len(both), "both": len(both),
                             "rules_only": self.rules_only,
                             "avg_lead_s": round(sum(leads) / len(leads)) if leads else None},
                "normal": self.normal, "episodes": eps, "features": FEATURES,
            }

    def reset_history(self):
        with self.lock:
            self.episodes, self.open_ep, self.rules_only, self.rule_ep = [], None, 0, None
