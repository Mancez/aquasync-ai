"""AquaSync AI vs threshold rule on GECCO 2018 (real drinking-water data, labelled events).

Method (kept honest on purpose):
- Chronological split: train (normal rows only) < 2016-09-01, validation 2016-09-01..09-20
  (tune thresholds), test >= 2016-09-20 (reported once, never tuned on).
- Same detector design as the live AquaSync AI: causal behaviour features,
  per-feature robust normal ranges + Isolation Forest, persistence filter.
- Baseline = fixed alarm limits per sensor (classic SCADA/PLC style), also tuned on validation.
"""
from pathlib import Path
HERE = Path(__file__).resolve().parent          # ai/analysis
DATA = HERE / "data"                             # put the downloaded datasets here (see README.md)
EVID = HERE.parent / "evidence"                  # results + charts read by the dashboard
WORK = HERE / "output"                           # large per-row files (not in git)
WORK.mkdir(exist_ok=True); (EVID / "charts").mkdir(parents=True, exist_ok=True)

import json, sys, numpy as np, pandas as pd
REFIT = "--refit" in sys.argv
from sklearn.ensemble import IsolationForest

SENS = ["pH", "Trueb"]   # prototype-matched: AquaSync hardware has pH + turbidity only
T_VAL, T_TEST = pd.Timestamp("2016-09-01"), pd.Timestamp("2016-09-20")

g = pd.read_csv(DATA / "1_gecco2018_water_quality.csv", index_col=0, parse_dates=["Time"])
g = g.sort_values("Time").reset_index(drop=True)
g[SENS] = g[SENS].ffill()                     # sensor gaps: hold last value (online-safe)
y = g.EVENT.astype(int).values

# ---- causal features (only past data, as an online detector would see it) ----
F = {}
for s in SENS:
    x = g[s]
    F[s + "_dev1d"] = (x - x.rolling(1440, min_periods=60).median()).abs()  # level vs last 24 h (seasonal-safe)
    F[s + "_d1"] = x.diff().abs()                                   # minute-to-minute jump
    F[s + "_sd10"] = x.rolling(10, min_periods=3).std()             # short-term variability
    F[s + "_dev60"] = (x - x.rolling(60, min_periods=10).median()).abs()  # drift from recent level
F = pd.DataFrame(F).bfill().fillna(0)

split = np.where(g.Time < T_VAL, "train", np.where(g.Time < T_TEST, "val", "test"))
tr = (split == "train") & (y == 0)

# ---- AI: robust per-feature ranges + Isolation Forest (trained on normal only) ----
med = F[tr].median(); mad = (F[tr] - med).abs().median() * 1.4826 + 1e-9
Z = ((F - med).abs() / mad)
zlim = Z[tr].quantile(0.999) + 1e-9
robust = (Z / zlim).max(axis=1).values            # >1 = outside learned normal range
iso = IsolationForest(n_estimators=200, contamination=0.003, random_state=0).fit(F[tr].values)
isc = -iso.score_samples(F.values)
iso_n = isc / np.quantile(isc[tr], 0.999)
ai_score = np.maximum(robust, iso_n)

# ---- Baseline: fixed limits per raw sensor (classic alarm limits) ----
Rz = ((g[SENS] - g.loc[tr, SENS].median()).abs() / ((g.loc[tr, SENS] - g.loc[tr, SENS].median()).abs().median() * 1.4826 + 1e-9))
rlim = Rz[tr].quantile(0.999) + 1e-9
base_score = (Rz / rlim).max(axis=1).values
ph_med = g.loc[tr, "pH"].median()
ph_score = ((g.pH - ph_med).abs() / ((g.loc[tr, "pH"] - ph_med).abs().quantile(0.999) + 1e-9)).values


def refit_ai_score():
    """deployment-style: after tuning, retrain the normal model on all normal data before the test period"""
    m2 = (split != "test") & (y == 0)
    md = F[m2].median(); ma = (F[m2] - md).abs().median() * 1.4826 + 1e-9
    z2 = (F - md).abs() / ma; zl2 = z2[m2].quantile(0.999) + 1e-9
    it = IsolationForest(n_estimators=200, contamination=0.003, random_state=0).fit(F[m2].values)
    sc2 = -it.score_samples(F.values)
    return np.maximum((z2 / zl2).max(axis=1).values, sc2 / np.quantile(sc2[m2], 0.999))


def persist(flag, m, n):
    """alarm only if >= m of the last n minutes are flagged (same idea as the live 5-of-7 filter)"""
    return (pd.Series(flag.astype(int)).rolling(n, min_periods=1).sum() >= m).values


def events(lbl):
    idx = np.flatnonzero(np.diff(np.r_[0, lbl, 0]))
    return list(zip(idx[::2], idx[1::2]))                     # [start, end)


def evaluate(alarm, mask):
    a, t = alarm[mask], y[mask]
    tp = int((a & (t == 1)).sum()); fp = int((a & (t == 0)).sum()); fn = int((~a & (t == 1)).sum())
    P = tp / (tp + fp) if tp + fp else 0.0; R = tp / (tp + fn) if tp + fn else 0.0
    F1 = 2 * P * R / (P + R) if P + R else 0.0
    ev = events(t); det = []; delays = []
    for s0, e0 in ev:
        hit = np.flatnonzero(a[s0:e0])
        det.append(len(hit) > 0)
        if len(hit): delays.append(int(hit[0]))
    # false-alarm episodes: alarm runs that never touch an event
    fa = 0
    for s0, e0 in events(a.astype(int)):
        if t[s0:e0].sum() == 0: fa += 1
    days = mask.sum() / 1440
    return dict(precision=round(P, 3), recall=round(R, 3), f1=round(F1, 3),
                events=len(ev), events_detected=int(sum(det)),
                median_delay_min=float(np.median(delays)) if delays else None,
                false_alarm_episodes=fa, false_alarms_per_day=round(fa / days, 2), days=round(days, 1))


def tune(score, mask):
    best = None
    for th in np.round(np.arange(0.5, 6.01, 0.1), 2):
        for m, n in [(1, 1), (2, 3), (3, 5), (5, 7)]:
            r = evaluate(persist(score > th, m, n), mask)
            if best is None or r["f1"] > best[0]["f1"]:
                best = (r, th, (m, n))
    return best


val, test = split == "val", split == "test"
out = {}
for name, sc in [("AquaSync AI", ai_score), ("Fixed limits, pH + turbidity", base_score),
                 ("Fixed limits, pH only", ph_score)]:
    rv, th, mn = tune(sc, val)
    if REFIT and name == "AquaSync AI":
        sc = refit_ai_score()
    rt = evaluate(persist(sc > th, *mn), test)
    out[name] = dict(threshold=float(th), persistence=f"{mn[0]} of {mn[1]} min", validation=rv, test=rt)
    if name == "AquaSync AI":
        g["ai_alarm"] = persist(sc > th, *mn); g["ai_score"] = sc
    elif name == "Fixed limits, pH only":
        g["ph_alarm"] = persist(sc > th, *mn)
    elif name.startswith("Fixed limits, pH +"):
        g["rule_alarm"] = persist(sc > th, *mn)

# AquaSync design = AI runs NEXT TO the existing fixed pH alarm (alarm if either fires)
both = g.ai_alarm.values | g.ph_alarm.values
out["AI + fixed pH limit (AquaSync design)"] = dict(test=evaluate(both, test))
# per-event first-alarm minute, both detectors (honest timing comparison)
tt = g[test].reset_index(drop=True); lb = tt.EVENT.astype(int).values
per = []
for s0, e0 in events(lb):
    fa_ai = np.flatnonzero(tt.ai_alarm.values[s0:e0]); fa_ph = np.flatnonzero(tt.ph_alarm.values[s0:e0])
    per.append(dict(start=str(tt.Time[s0]), minutes=int(e0 - s0),
                    ai_first_min=int(fa_ai[0]) if len(fa_ai) else None,
                    ph_rule_first_min=int(fa_ph[0]) if len(fa_ph) else None))
out["per_event_test"] = per
both_first = [min(x for x in (p["ai_first_min"], p["ph_rule_first_min"]) if x is not None) for p in per
              if p["ai_first_min"] is not None or p["ph_rule_first_min"] is not None]
out["timing_summary_test"] = dict(
    ai_earlier=sum(1 for p in per if p["ai_first_min"] is not None and (p["ph_rule_first_min"] is None or p["ai_first_min"] < p["ph_rule_first_min"])),
    same_minute=sum(1 for p in per if p["ai_first_min"] is not None and p["ai_first_min"] == p["ph_rule_first_min"]),
    ph_rule_earlier=sum(1 for p in per if p["ph_rule_first_min"] is not None and (p["ai_first_min"] is None or p["ph_rule_first_min"] < p["ai_first_min"])),
    combined_median_first_min=float(np.median(both_first)) if both_first else None)

out["split"] = dict(train=f"{g.Time.min():%Y-%m-%d} to 2016-08-31 (normal rows only)",
                    validation="2016-09-01 to 2016-09-19", test=f"2016-09-20 to {g.Time.max():%Y-%m-%d}",
                    rows_total=int(len(g)), event_minutes_total=int(y.sum()))

# which sensors drive AI alarms in the test period (explainability for the poster)
zt = (Z / zlim)[test & g.ai_alarm.values]
drivers = zt.idxmax(axis=1).str.split("_").str[0].replace({"Cl": "Cl"}).value_counts(normalize=True).round(3)
out["ai_alarm_drivers_test"] = drivers.to_dict()

json.dump(out, open(EVID / ("gecco2_results%s.json" % ("_refit" if REFIT else "")), "w"), indent=2, default=str)
g[["Time"] + SENS + ["EVENT", "ai_score", "ai_alarm", "ph_alarm", "rule_alarm"]].assign(split=split).to_csv(
    WORK / "gecco2_scored.csv", index=False)
print(json.dumps(out, indent=2, default=str))
