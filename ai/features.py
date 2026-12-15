"""
Feature engineering: turn the raw (t, ph, dose) time-series into the numeric
features both detectors use. Everything here works the same on research data,
benchmark data, and live ESP32 logs, because they all share the data contract.

Why these features (engineering intuition):
  - ph                : absolute level
  - ph_rate           : how fast pH is moving (sudden jumps = disturbance)
  - ph_dev            : distance from the neutral setpoint
  - dose              : how hard the controller is dosing
  - dose_rate         : change in dosing
  - ph_roll_std/range : local volatility over a short window
A healthy process keeps these in a tight cloud; faults push one or more out of it.
"""
import numpy as np
import pandas as pd
import config

FEATURES = ["ph", "ph_rate", "ph_dev", "dose", "dose_rate", "ph_roll_std", "ph_roll_range"]


def build(df: pd.DataFrame) -> pd.DataFrame:
    w = config.WINDOW
    out = pd.DataFrame(index=df.index)
    out["ph"] = df["ph"]
    out["ph_rate"] = df["ph"].diff().fillna(0.0)
    out["ph_dev"] = (df["ph"] - config.PH_SETPOINT).abs()
    out["dose"] = df["dose"]
    out["dose_rate"] = df["dose"].diff().fillna(0.0)
    roll = df["ph"].rolling(w, min_periods=1)
    out["ph_roll_std"] = roll.std().fillna(0.0)
    out["ph_roll_range"] = (roll.max() - roll.min()).fillna(0.0)
    return out[FEATURES]


def matrix(df: pd.DataFrame) -> np.ndarray:
    return build(df).to_numpy(dtype=float)
