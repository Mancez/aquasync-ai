"""
Baseline detector: simple, transparent threshold rules -- the same kind of logic
the ESP32 firmware already uses. This is the bar the AI must beat; if the ML model
cannot outperform these rules, the AI is not earning its place (a PRD success
criterion). Returns one flag per sample (1 = anomaly).

Rules:
  R1  pH outside the legal band [5.5, 9.0]         (includes pH == 0 sensor fault)
  R2  |d(pH)/dt| above RULE_PH_RATE                (sudden change)
  R3  dosing hard but pH barely responding         (no-response / dose fault)
"""
import numpy as np
import pandas as pd
import config


def detect(df: pd.DataFrame) -> np.ndarray:
    ph = df["ph"].to_numpy(dtype=float)
    dose = df["dose"].to_numpy(dtype=float)
    ph_rate = np.abs(np.diff(ph, prepend=ph[:1]))

    r1 = (ph < config.PH_LEGAL_LOW) | (ph > config.PH_LEGAL_HIGH)
    r2 = ph_rate > config.RULE_PH_RATE
    r3 = (dose > config.RULE_DOSE_HIGH) & (ph_rate < config.RULE_NO_RESPONSE_PH)
    return (r1 | r2 | r3).astype(int)
