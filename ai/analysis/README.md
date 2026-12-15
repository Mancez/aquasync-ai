# AquaSync AI: real-data evaluation

These scripts produce every number and chart in the dashboard's "AI tested on real-world data" panel
(`../evidence/`). Thresholds are tuned on validation data only; the test period is reported once.

## 1. Get the data (put the files in `data/`)

| File | Source |
|---|---|
| `1_gecco2018_water_quality.csv` | GECCO 2018 Industrial Challenge dataset, Zenodo: https://zenodo.org/records/3884398 |
| `Ismailia_WWTP_monitoring_2000-2008.csv` | Ismailia sewage treatment plant monitoring data, 2000–2008 (CC BY 4.0), from the dataset's README |

## 2. Run (Python 3.9+, numpy, pandas, scikit-learn, scipy, matplotlib)

```
python eval_gecco.py            # AI vs fixed alarms, 9 sensors     -> ../evidence/gecco_results.json
python eval_gecco_2sensors.py   # same, pH + turbidity only         -> ../evidence/gecco2_results.json
python eval_ismailia.py         # unusual inlet days, sewage plant  -> ../evidence/ismailia_results.json
python charts.py                # the 4 charts                      -> ../evidence/charts/
```

Per-row scored files go to `output/` (not in git). Restart the dashboard to see new results.
