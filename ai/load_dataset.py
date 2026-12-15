"""
Loader for the AUTHENTIC research dataset.

Dataset: "pH reactor dataset", Politecnico di Milano (Zenodo 3956067).
Paper:   Terzi, Bonassi, Farina, Scattolini (2021), "Learning model predictive
         control with long short-term memory networks", Int. J. Robust Nonlinear
         Control. The underlying plant is the Hall & Seborg (1989) pH-neutralization
         benchmark: input u = alkaline flow, output y = pH.

HOW TO GET THE DATA (do this once on your laptop -- it has internet):
    1. Open https://doi.org/10.5281/zenodo.3956067
    2. Download PH_U.csv and PH_Y.csv  (or the Train/Val/Test pairs)
    3. Put them in:   aquasync_ai/data/ph_reactor_raw/
Then this loader uses them automatically; nothing else changes.

Each PH_U*.csv / PH_Y*.csv holds one experiment per column, 2000 samples each.
We treat each column as an independent run, normalise pH-input to our contract,
and (optionally) inject clearly-labelled anomalies so the detector has positives
to be evaluated against -- the raw research data is normal operation only.
"""
import os
import numpy as np
import pandas as pd
import config


def real_dataset_available() -> bool:
    u = os.path.join(config.DATASET_DIR, "PH_U.csv")
    y = os.path.join(config.DATASET_DIR, "PH_Y.csv")
    return os.path.exists(u) and os.path.exists(y)


def _normalise(series: np.ndarray, lo: float, hi: float) -> np.ndarray:
    """Map a raw range to [0,1] (used for the dosing input)."""
    if hi - lo < 1e-9:
        return np.zeros_like(series)
    return np.clip((series - lo) / (hi - lo), 0.0, 1.0)


def load_real(experiment: int = 0) -> pd.DataFrame:
    """Load one experiment (column) from the real Zenodo CSVs into the contract."""
    u = pd.read_csv(os.path.join(config.DATASET_DIR, "PH_U.csv"), header=None)
    y = pd.read_csv(os.path.join(config.DATASET_DIR, "PH_Y.csv"), header=None)
    # One experiment per column; pick one.
    uu = u.iloc[:, experiment].to_numpy(dtype=float)
    yy = y.iloc[:, experiment].to_numpy(dtype=float)
    n = min(len(uu), len(yy))
    df = pd.DataFrame({
        "t": np.arange(n, dtype=float),
        "ph": yy[:n],
        "dose": _normalise(uu[:n], uu.min(), uu.max()),
        "label": 0,            # the research data is normal operation
        "scenario": "normal",
    })
    return df[config.SCHEMA]


if __name__ == "__main__":
    if real_dataset_available():
        d = load_real()
        print("Loaded REAL pH reactor dataset:", d.shape)
        print(d.head())
    else:
        print("Real dataset not found in", config.DATASET_DIR)
        print("Follow the download steps in the docstring, then re-run.")
        print("Until then, run_demo.py falls back to the benchmark simulator.")
