"""
Evaluation: does the AI actually beat the baseline? Computes precision / recall /
F1 for both detectors against the ground-truth labels, and draws a chart showing
pH over time with the true anomaly windows shaded and each detector's hits marked.
Saves the chart to output/evaluation.png.
"""
import numpy as np
import matplotlib
matplotlib.use("Agg")                      # headless: write a file, no display
import matplotlib.pyplot as plt
from sklearn.metrics import precision_score, recall_score, f1_score
import os
import config


def metrics(y_true, y_pred):
    return {
        "precision": round(float(precision_score(y_true, y_pred, zero_division=0)), 3),
        "recall":    round(float(recall_score(y_true, y_pred, zero_division=0)), 3),
        "f1":        round(float(f1_score(y_true, y_pred, zero_division=0)), 3),
    }


def _shade(ax, labels):
    """Shade contiguous ground-truth anomaly windows."""
    on = False
    start = 0
    for i, v in enumerate(labels):
        if v and not on:
            on, start = True, i
        elif not v and on:
            ax.axvspan(start, i, color="#F0605A", alpha=0.12)
            on = False
    if on:
        ax.axvspan(start, len(labels), color="#F0605A", alpha=0.12)


def report(df, y_base, y_model, out_png=None):
    y_true = df["label"].to_numpy(dtype=int)
    m_base = metrics(y_true, y_base)
    m_model = metrics(y_true, y_model)

    out_png = out_png or os.path.join(config.OUT_DIR, "evaluation.png")
    t = df["t"].to_numpy()
    ph = df["ph"].to_numpy()

    fig, ax = plt.subplots(2, 1, figsize=(12, 7), sharex=True,
                           gridspec_kw={"height_ratios": [3, 1]})
    _shade(ax[0], y_true)
    ax[0].plot(t, ph, color="#0B2533", lw=1.3, label="pH")
    ax[0].axhline(config.PH_LEGAL_LOW, ls="--", color="#F2B45A", lw=1)
    ax[0].axhline(config.PH_LEGAL_HIGH, ls="--", color="#F2B45A", lw=1)
    ax[0].set_ylabel("pH"); ax[0].set_title(
        "AquaSync AI anomaly detection  (shaded = true anomalies)")
    ax[0].legend(loc="upper right", fontsize=8)

    # Only mark actual detections (flag == 1), one row per detector.
    _shade(ax[1], y_true)
    yb = y_base.astype(bool); ym = y_model.astype(bool)
    ax[1].vlines(t[yb], 1.05, 1.9, color="#86A6B4", lw=1.2)
    ax[1].vlines(t[ym], 0.1, 0.95, color="#13A0C6", lw=1.2)
    ax[1].text(t[-1], 1.47, f"  baseline  F1={m_base['f1']}", va="center", fontsize=8, color="#5b6b72")
    ax[1].text(t[-1], 0.52, f"  AI model  F1={m_model['f1']}", va="center", fontsize=8, color="#0e7ea0")
    ax[1].set_yticks([0.5, 1.5]); ax[1].set_yticklabels(["AI", "rules"], fontsize=8)
    ax[1].set_ylim(-0.1, 2.1); ax[1].set_xlabel("time (s)")
    fig.tight_layout(); fig.savefig(out_png, dpi=110); plt.close(fig)

    return {"baseline": m_base, "model": m_model, "chart": out_png}
