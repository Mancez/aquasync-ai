"""
End-to-end demo: data -> features -> baseline vs AI model -> recommendations.

Run:
    python run_demo.py

Data source is automatic:
  - If the real Zenodo pH reactor CSVs are in data/ph_reactor_raw/, the model is
    TRAINED on that authentic research data.
  - Otherwise it trains on the Hall-Seborg benchmark simulator (clearly labelled).
Evaluation (precision/recall) uses the labelled benchmark test set, because the raw
research data is normal operation only and carries no fault labels -- see README.
"""
import os
import numpy as np
import config, phbench, baseline, evaluate, recommend
from model import AnomalyModel
import load_dataset


def episodes(labels):
    """Return (start, end) index pairs for contiguous label==1 runs."""
    out, on, start = [], False, 0
    for i, v in enumerate(labels):
        if v and not on:
            on, start = True, i
        elif not v and on:
            out.append((start, i)); on = False
    if on:
        out.append((start, len(labels)))
    return out


def main():
    print("=" * 66)
    print("AquaSync AI  -  anomaly detection + recommendations  (demo)")
    print("=" * 66)

    # ---- 1. choose training data ----
    if load_dataset.real_dataset_available():
        train_df = load_dataset.load_real(experiment=0)
        src = "REAL research dataset (Zenodo pH reactor, Terzi et al. 2021)"
    else:
        train_df = phbench.make_train()
        src = "Hall-Seborg benchmark simulator (STAND-IN: add real CSVs to use them)"
    print(f"\n[1] Training data : {src}\n    samples={len(train_df)}")

    # ---- 2. train the AI model on normal operation ----
    model = AnomalyModel().fit(train_df)
    model_path = os.path.join(config.MODEL_DIR, "iforest.joblib")
    model.save(model_path)
    print(f"[2] Trained Isolation Forest on normal data -> {os.path.relpath(model_path)}")

    # ---- 3. labelled test set (benchmark provides the fault labels) ----
    test_df = phbench.make_test()
    n_anom = int(test_df.label.sum())
    print(f"[3] Test set      : {len(test_df)} samples, {n_anom} anomaly samples "
          f"in {len(episodes(test_df.label.to_numpy()))} episodes")

    # ---- 4. detect: baseline rules vs AI model ----
    y_base = baseline.detect(test_df)
    y_model = model.predict_smoothed(test_df)

    # ---- 5. score both and draw the chart ----
    res = evaluate.report(test_df, y_base, y_model)
    print("\n[4] Detector scores (higher F1 = better):")
    print(f"      baseline rules : precision {res['baseline']['precision']}  "
          f"recall {res['baseline']['recall']}  F1 {res['baseline']['f1']}")
    print(f"      AI model       : precision {res['model']['precision']}  "
          f"recall {res['model']['recall']}  F1 {res['model']['f1']}")
    print(f"      chart          : {os.path.relpath(res['chart'])}")

    # ---- 6. recommendations for each real anomaly episode ----
    print("\n[5] Engineer recommendations (observation/evidence/cause/step):")
    for (a, b) in episodes(test_df.label.to_numpy()):
        window = test_df.iloc[a:b]
        rec = recommend.with_llm(window)       # LLM if key set, else template
        print(f"\n  --- episode t={test_df.t.iloc[a]:.0f}-{test_df.t.iloc[b-1]:.0f}s "
              f"(true: {window.scenario.iloc[0]}) ---")
        print(recommend.format_text(rec))

    # ---- 7. if the real data is present, report false-positive rate on it ----
    if load_dataset.real_dataset_available():
        real = load_dataset.load_real(experiment=1)
        fp = model.predict(real).mean()
        print(f"\n[6] Real-data check: flag rate on a normal real experiment = "
              f"{fp*100:.1f}% (lower = fewer false alarms)")

    print("\nDone. Open", os.path.relpath(res["chart"]), "to see the result.")


if __name__ == "__main__":
    main()
