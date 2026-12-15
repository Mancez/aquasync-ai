"""
Benchmark pH-neutralization simulator  (STAND-IN DATA, clearly labelled).

This is NOT arbitrary synthetic noise. It implements the published physics of the
same benchmark the real dataset comes from: the Hall & Seborg (1989) pH-neutralization
reactor used by Terzi et al. (2021). A strong-acid disturbance flow and a strong-base
control flow mix in a tank; pH follows from the charge-balance invariant Wa through the
titration curve. The real dataset adds a carbonate buffer term we omit here, so this is
a faithful-but-simplified stand-in used only to prove the pipeline runs end to end.

The moment you drop the real Zenodo CSVs into data/ph_reactor_raw/, run_demo.py loads
those instead and this file is not used for the research result.

Output: the project data contract (t, ph, dose, label, scenario).
"""
import numpy as np
import pandas as pd
import config

KW = 1e-14            # water ion product
KA = 1e-7             # buffer dissociation constant (pKa = 7, like a bicarbonate buffer)
CB = 1.0e-2           # buffer capacity -> flattens the curve near neutral so pH is controllable
V = 8.0               # tank volume -> sets the time constant (~V/flow)
WA_ACID = 1.2e-2      # reaction invariant of the acid feed (net acid, +)
WA_BASE = -2.4e-2     # reaction invariant of the base feed (stronger base -> dosing headroom)
Q_ACID_NOMINAL = 1.0  # nominal acid disturbance flow
DT = 1.0              # sample period (s)


def ph_from_wa(wa: float) -> float:
    """
    Buffered titration curve. Solve the charge balance for [H+]:
        Wa = [H+] - Kw/[H+] - CB*Ka/(Ka+[H+])
    (strong-acid excess = free protons - hydroxide - dissociated buffer).
    Bisection on pH; the buffer term makes the curve gentle near pH 7, matching
    the buffered benchmark reactor and making closed-loop control feasible.
    """
    def g(p):
        h = 10.0 ** (-p)
        return (h - KW / h - CB * KA / (KA + h)) - wa
    lo, hi = 0.0, 14.0
    for _ in range(60):
        mid = 0.5 * (lo + hi)
        if g(mid) > 0:          # g decreases with pH; too much acid -> go higher pH
            lo = mid
        else:
            hi = mid
    return 0.5 * (lo + hi)


KP = 0.9              # controller proportional gain (base flow per pH error)
KI = 0.12             # controller integral gain
SETPOINT = 7.0


def _simulate(n: int, rng: np.random.Generator, anomalies: bool):
    """
    Closed-loop controlled operation (what AquaSync actually runs): a PI controller
    adjusts the base flow to hold pH at the setpoint against a drifting acid
    disturbance. NORMAL operation therefore stays inside the band; the four injected
    faults are genuine departures from it. (The firmware's real controller is pulse
    dosing with a learned gain; this is a faithful control-loop stand-in.)
    """
    # Acid disturbance as a slow random walk around nominal (normal process variation)
    q_acid = np.empty(n)
    q = Q_ACID_NOMINAL
    for k in range(n):
        q += rng.normal(0.0, 0.01)
        q_acid[k] = np.clip(q, 0.7, 1.4)

    wa_acid = np.full(n, WA_ACID)            # acid strength (fouling can raise it)
    label = np.zeros(n, dtype=int)
    scen = np.array(["normal"] * n, dtype=object)
    sensor_blackout = np.zeros(n, dtype=bool)
    base_blocked = np.zeros(n, dtype=bool)
    spike = np.ones(n)                       # acid-flow multiplier (spill)

    if anomalies:
        a, b = 600, 660                      # 1) probe loses signal
        sensor_blackout[a:b] = True; label[a:b] = 1; scen[a:b] = "sensor_fault"
        a, b = 900, 985                      # 2) acid spill overwhelms control
        spike[a:b] = 3.5; label[a:b] = 1; scen[a:b] = "spill"
        a, b = 1300, 1400                    # 3) base line blocked (dose high, no flow)
        base_blocked[a:b] = True; label[a:b] = 1; scen[a:b] = "dose_fault"
        a, b = 1650, 1820                    # 4) slow fouling drift (stays near band)
        wa_acid[a:b] = np.linspace(WA_ACID, WA_ACID * 2.4, b - a)
        label[a:b] = 1; scen[a:b] = "drift"

    wa = 0.0
    ph = np.zeros(n)
    dose_cmd = np.zeros(n)
    integ = 0.0
    last_good_ph = SETPOINT
    for k in range(n):
        meas_prev = last_good_ph
        # ---- controller (acts on the measured pH; holds setpoint) ----
        err = SETPOINT - meas_prev           # pH too acidic -> err>0 -> more base
        integ = np.clip(integ + KI * err * DT, -2.0, 2.0)
        q_base_cmd = float(np.clip(KP * err + integ + Q_ACID_NOMINAL, 0.0, 2.0))
        dose_cmd[k] = q_base_cmd
        q_base_act = 0.0 if base_blocked[k] else q_base_cmd

        # ---- plant (titration dynamics) ----
        qa = q_acid[k] * spike[k]
        dwa = (qa * (wa_acid[k] - wa) + q_base_act * (WA_BASE - wa)) / V
        wa += dwa * DT
        true_ph = ph_from_wa(wa)
        meas = true_ph + rng.normal(0.0, 0.03)
        if sensor_blackout[k]:
            ph[k] = 0.0                      # no signal
        else:
            ph[k] = float(np.clip(meas, 0.0, 14.0))
            last_good_ph = ph[k]

    df = pd.DataFrame({
        "t": np.arange(n, dtype=float) * DT,
        "ph": ph,
        "dose": np.clip(dose_cmd / 2.0, 0.0, 1.0),         # recorded (commanded) dose
        "label": label,
        "scenario": scen,
    })
    return df[config.SCHEMA]


def make_train(n: int = 3000, seed: int = 1) -> pd.DataFrame:
    """Normal-only run for training the one-class anomaly model."""
    return _simulate(n, np.random.default_rng(seed), anomalies=False)


def make_test(n: int = 2000, seed: int = 7) -> pd.DataFrame:
    """Run with four labelled anomaly episodes for evaluation."""
    return _simulate(n, np.random.default_rng(seed), anomalies=True)


if __name__ == "__main__":
    tr, te = make_train(), make_test()
    print("train:", tr.shape, "| test:", te.shape,
          "| test anomalies:", int(te.label.sum()))
    print(te[te.label == 1].scenario.value_counts().to_dict())
