"""Process insights from a real sewage plant (Ismailia ISTP, Egypt, 2000-2008, daily, CC BY 4.0).

No anomaly labels exist, so this is unsupervised: learn what a normal inlet day looks like,
flag unusual days, then explain WHICH inlet conditions drive them and what happens downstream.
This is the "learn from data so the company can improve the process" part of AquaSync AI.
"""
from pathlib import Path
HERE = Path(__file__).resolve().parent          # ai/analysis
DATA = HERE / "data"                             # put the downloaded datasets here (see README.md)
EVID = HERE.parent / "evidence"                  # results + charts read by the dashboard
WORK = HERE / "output"                           # large per-row files (not in git)
WORK.mkdir(exist_ok=True); (EVID / "charts").mkdir(parents=True, exist_ok=True)

import json, numpy as np, pandas as pd
from scipy.stats import fisher_exact
from sklearn.ensemble import IsolationForest

d = pd.read_csv(DATA / "Ismailia_WWTP_monitoring_2000-2008.csv")
d["date"] = pd.to_datetime(d.SampleDate, format="%d-%m-%y")
INF = ["pH_inf", "Flow", "BOD5_inf", "TSS_inf", "VSS_inf", "DO_inf", "Temp"]
inl = d[d.Stage == 1][["date"] + INF].reset_index(drop=True)          # inlet values repeat per stage
fin = d[d.Stage == 3][["date", "pH_eff", "BOD5_eff", "TSS_eff"]].reset_index(drop=True)  # final outlet
x = inl.merge(fin, on="date")

# robust z per inlet variable (median / MAD) -> explains what is unusual on a flagged day
med = x[INF].median(); mad = (x[INF] - med).abs().median() * 1.4826
z = (x[INF] - med) / mad

iso = IsolationForest(n_estimators=300, contamination=0.03, random_state=0).fit(x[INF])
x["anomaly"] = iso.predict(x[INF]) == -1
x["score"] = -iso.score_samples(x[INF])
x["driver"] = z.abs().idxmax(axis=1)
x["driver_dir"] = np.where(z.lookup(z.index, x.driver) > 0, "high", "low") if hasattr(z, "lookup") else \
    np.where(np.array([z.at[i, c] for i, c in zip(z.index, x.driver)]) > 0, "high", "low")

n, na = len(x), int(x.anomaly.sum())
A, N = x[x.anomaly], x[~x.anomaly]
res = {
    "days": n, "period": f"{x.date.min():%Y-%m-%d} to {x.date.max():%Y-%m-%d}",
    "anomalous_days": na, "anomalous_pct": round(100 * na / n, 1),
    "pH_inf": dict(mean=round(x.pH_inf.mean(), 2), min=float(x.pH_inf.min()), max=float(x.pH_inf.max()),
                   p5=float(x.pH_inf.quantile(.05)), p95=float(x.pH_inf.quantile(.95))),
    "final_pH_eff_range": [float(x.pH_eff.min()), float(x.pH_eff.max())],
    "final_pH_days_outside_6_9": int((~x.pH_eff.between(6, 9)).sum()),
    "pH_inf_and_flow_by_year": x.groupby(x.date.dt.year)[["pH_inf", "Flow"]].mean().round(2).to_dict(),
    "contamination_setting": "model told to flag the most unusual 3% of days",
    "drivers_of_anomalous_days": (A.driver + " " + A.driver_dir).value_counts().to_dict(),
    "anomalous_vs_normal_mean": {c: [round(A[c].mean(), 2), round(N[c].mean(), 2)]
                                 for c in INF + ["BOD5_eff", "TSS_eff", "pH_eff"]},
    "final_BOD5_eff_over_50_pct": {"anomalous_days": round(100 * (A.BOD5_eff > 50).mean(), 1),
                                   "normal_days": round(100 * (N.BOD5_eff > 50).mean(), 1)},
    "bod_fisher_p": round(float(fisher_exact([[int((A.BOD5_eff > 50).sum()), int((A.BOD5_eff <= 50).sum())],
                                              [int((N.BOD5_eff > 50).sum()), int((N.BOD5_eff <= 50).sum())]])[1]), 3),
    "anomalies_by_year": x.groupby(x.date.dt.year).anomaly.sum().astype(int).to_dict(),
    "pH_inf_monthly_mean": x.groupby(x.date.dt.month).pH_inf.mean().round(2).to_dict(),
    "corr_pH_inf": x[INF].corr()["pH_inf"].round(2).drop("pH_inf").to_dict(),
}
json.dump(res, open(EVID / "ismailia_results.json", "w"), indent=2, default=str)
x.to_csv(WORK / "ismailia_scored.csv", index=False)
print(json.dumps(res, indent=2, default=str))
