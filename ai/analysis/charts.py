"""Poster-ready charts (300 dpi PNG, light background). Every number comes from the result JSON/CSV files."""
from pathlib import Path
HERE = Path(__file__).resolve().parent          # ai/analysis
DATA = HERE / "data"                             # put the downloaded datasets here (see README.md)
EVID = HERE.parent / "evidence"                  # results + charts read by the dashboard
WORK = HERE / "output"                           # large per-row files (not in git)
WORK.mkdir(exist_ok=True); (EVID / "charts").mkdir(parents=True, exist_ok=True)

import json, numpy as np, pandas as pd, matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

OUT = str(EVID / "charts") + "/"
BLUE, GRAY, LGRAY, ORANGE = "#257de0", "#9a9a9a", "#d9d9d9", "#f47230"
TXT, TXT2 = "#191919", "#666666"
plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 13, "text.color": TXT, "axes.labelcolor": TXT2,
                     "xtick.color": TXT2, "ytick.color": TXT2, "axes.edgecolor": LGRAY,
                     "axes.spines.top": False, "axes.spines.right": False})

G = json.load(open(EVID / "gecco_results.json"))
I = json.load(open(EVID / "ismailia_results.json"))
M = [("AI + fixed pH limit (AquaSync design)", "AquaSync: AI + fixed\npH alarm together"),
     ("AquaSync AI", "AI alone\n(learned normal behaviour)"),
     ("Fixed limits, pH only", "Fixed pH alarm limit"),
     ("Fixed limits, all 9 sensors", "Fixed alarm limits\n(all 9 sensors)")]


def hbar(ax, labels, vals, fmt, colors, xmax, title):
    y = np.arange(len(vals))[::-1]
    ax.barh(y, vals, color=colors, height=0.55)
    for yi, v in zip(y, vals):
        ax.text(v + xmax * 0.015, yi, fmt(v), va="center", fontsize=14, fontweight="bold", color=TXT)
    ax.set_yticks(y); ax.set_yticklabels(labels, fontsize=12, color=TXT)
    ax.set_xlim(0, xmax * 1.22); ax.set_xticks([]); ax.spines["bottom"].set_visible(False)
    ax.set_title(title, loc="left", fontsize=14, color=TXT, pad=10)


# 1. GECCO: does the AI help? depends on how many sensors it watches
G2 = json.load(open(EVID / "gecco2_results.json"))
rows = [("AI, 9 sensors\n(pH, conductivity, redox, ...)", G["AquaSync AI"]["test"], BLUE),
        ("AI, pH + turbidity only\n(AquaSync prototype sensors)", G2["AquaSync AI"]["test"], BLUE),
        ("Fixed pH alarm limit", G["Fixed limits, pH only"]["test"], GRAY)]
fig, axs = plt.subplots(1, 2, figsize=(13, 4.8), gridspec_kw=dict(wspace=0.55))
n = rows[0][1]["events"]
hbar(axs[0], [r[0] for r in rows], [r[1]["events_detected"] for r in rows], lambda v: f"{v} / {n}",
     [r[2] for r in rows], n, "Water-quality events caught (test period)")
fa = [r[1]["false_alarms_per_day"] for r in rows]
hbar(axs[1], ["", "", ""], fa, lambda v: f"{v:.2f} / day", [r[2] for r in rows], max(fa),
     "False-alarm episodes per day")
fig.suptitle("The AI adds value when it watches several sensors; with pH + turbidity alone it matches a fixed pH alarm",
             x=0.01, y=1.04, ha="left", fontsize=15, fontweight="bold")
fig.text(0.01, -0.05, "Data: GECCO 2018 Industrial Challenge, Thüringer Fernwasserversorgung (real drinking-water sensors, "
         "1-min data, 22 labelled events in 49 test days). Chronological split; thresholds tuned on validation only.",
         fontsize=10, color=TXT2)
fig.savefig(OUT + "1_gecco_events_vs_false_alarms.png", dpi=300, bbox_inches="tight", facecolor="white"); plt.close(fig)

# 2. GECCO example event: AI raises the alarm, the fixed pH limit stays silent
d = pd.read_csv(WORK / "gecco_scored.csv", parse_dates=["Time"])
ph_th = G["Fixed limits, pH only"]["threshold"]
tr = (d.Time < "2016-09-01") & (~d.EVENT); med = d.loc[tr, "pH"].median(); q = (d.loc[tr, "pH"] - med).abs().quantile(.999)
PHBAND = (med - q * ph_th, med + q * ph_th)
t = d[d.split == "test"].reset_index(drop=True)
lab = t.EVENT.astype(int).values; idx = np.flatnonzero(np.diff(np.r_[0, lab, 0]))
pick = None
for s0, e0 in zip(idx[::2], idx[1::2]):
    if t.ai_alarm[s0:e0].any() and not t.ph_alarm[s0:e0].any() and 20 <= e0 - s0 <= 40:
        pick = (s0, e0); break
s0, e0 = pick; w = t.iloc[max(0, s0 - 90): e0 + 90]
fig, axs = plt.subplots(3, 1, figsize=(13, 6.2), sharex=True, gridspec_kw=dict(height_ratios=[3, 3, 1.1], hspace=0.25))
for ax, col, name in [(axs[0], "Leit", "Conductivity (µS/cm)"), (axs[1], "pH", "pH")]:
    ax.axvspan(t.Time[s0], t.Time[e0 - 1], color="#fde3d3", lw=0)
    ax.plot(w.Time, w[col], color=TXT, lw=2)
    ax.set_ylabel(name, fontsize=12)
axs[0].text(t.Time[s0], axs[0].get_ylim()[0], "  labelled event", va="bottom", fontsize=11, color=ORANGE)
al = w.ai_alarm.astype(bool)
axs[2].scatter(w.Time[al], np.ones(al.sum()), marker="|", s=260, color=BLUE, lw=2.5)
axs[2].set_yticks([1, 0]); axs[2].set_yticklabels(["AI alarm", "Fixed pH alarm"], fontsize=12); axs[2].set_ylim(-0.6, 1.6)
axs[2].text(w.Time.iloc[len(w) // 2], 0, "silent", va="center", ha="center", fontsize=11, color=TXT2)
axs[2].spines["left"].set_visible(False)
lo, hi = PHBAND
axs[1].axhspan(lo, hi, color="#eef4fc", lw=0, zorder=0)
axs[1].text(w.Time.iloc[3], hi, "fixed pH alarm band", va="top", fontsize=10, color=TXT2)
fig.suptitle(f"Example event, {t.Time[s0]:%d %b %Y %H:%M}: pH stays inside the fixed alarm band, the AI flags the change",
             x=0.01, ha="left", fontsize=15, fontweight="bold")
fig.savefig(OUT + "2_gecco_example_event.png", dpi=300, bbox_inches="tight", facecolor="white"); plt.close(fig)

# 3. Ismailia: inlet pH and flow by year (two panels, shared year axis)
yr = pd.DataFrame(I["pH_inf_and_flow_by_year"]); yr.index = yr.index.astype(int)
fig, axs = plt.subplots(2, 1, figsize=(11, 6), sharex=True, gridspec_kw=dict(hspace=0.3))
axs[0].plot(yr.index, yr.pH_inf, color=BLUE, lw=2.5, marker="o", ms=8)
axs[0].set_ylabel("Mean inlet pH")
axs[1].plot(yr.index, yr.Flow / 1000, color=GRAY, lw=2.5, marker="o", ms=8)
axs[1].set_ylabel("Mean inlet flow\n(thousand m³/day)")
for ax, col, f in [(axs[0], "pH_inf", "{:.2f}"), (axs[1], "Flow", "{:.0f}k")]:
    for yy in [yr.index[0], yr.index[-2]]:
        v = yr.loc[yy, col] / (1000 if col == "Flow" else 1)
        ax.annotate(f.format(v), (yy, v), textcoords="offset points", xytext=(0, 10), ha="center", fontsize=12, color=TXT)
axs[1].set_xticks(yr.index)
fig.suptitle("Real sewage plant, 2000–2008: inlet pH fell as inflow rose (r = %.2f)" % I["corr_pH_inf"]["Flow"],
             x=0.01, ha="left", fontsize=15, fontweight="bold")
fig.text(0.01, -0.03, "Data: Ismailia sewage treatment plant, Egypt (2,737 daily records, CC BY 4.0). Correlation, not proven cause.",
         fontsize=10, color=TXT2)
fig.savefig(OUT + "3_ismailia_ph_and_flow_by_year.png", dpi=300, bbox_inches="tight", facecolor="white"); plt.close(fig)

# 4. Ismailia: what made unusual days unusual + downstream effect
dr = I["drivers_of_anomalous_days"]
nice = {"DO_inf high": "High inlet dissolved oxygen", "TSS_inf high": "High inlet suspended solids",
        "pH_inf low": "Low inlet pH", "VSS_inf high": "High inlet volatile solids",
        "BOD5_inf high": "High inlet organic load (BOD)", "TSS_inf low": "Low inlet suspended solids",
        "VSS_inf low": "Low inlet volatile solids"}
items = sorted(dr.items(), key=lambda kv: -kv[1])
fig, axs = plt.subplots(1, 2, figsize=(14, 4.8), gridspec_kw=dict(width_ratios=[1.6, 1], wspace=0.75))
hbar(axs[0], [nice.get(k, k) for k, _ in items], [v for _, v in items], lambda v: f"{v} days",
     [BLUE if k == "pH_inf low" else GRAY for k, _ in items], max(dr.values()),
     f"Main reason for the {I['anomalous_days']} unusual inlet days")
b = I["final_BOD5_eff_over_50_pct"]
hbar(axs[1], ["Unusual inlet days", "Normal days"], [b["anomalous_days"], b["normal_days"]],
     lambda v: f"{v:.0f}%", [BLUE, GRAY], 50, "Days with final effluent BOD > 50 mg/L")
fig.suptitle("Unusual inlet days are linked to worse treated water", x=0.01, y=1.06, ha="left", fontsize=15, fontweight="bold")
fig.text(0.01, -0.05, "Isolation Forest flagged the most unusual 3% of 2,737 days; the reason shown is the inlet variable furthest "
         "from its normal range. 50 mg/L = Malaysian Standard B BOD limit, shown for reference only.", fontsize=10, color=TXT2)
fig.savefig(OUT + "4_ismailia_unusual_days.png", dpi=300, bbox_inches="tight", facecolor="white"); plt.close(fig)
print("charts saved to", OUT)
