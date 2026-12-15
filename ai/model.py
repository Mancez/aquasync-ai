"""
Anomaly model: an Isolation Forest trained on NORMAL operation only (one-class
style). It learns the shape of the healthy feature cloud; anything that doesn't
fit scores as anomalous. Chosen because it is light (fine on an 8 GB laptop, no
GPU), fast, needs no labels to train, and handles multi-feature interactions the
flat threshold rules cannot.

Engineering analogy: like learning the normal vibration signature of a motor, then
flagging any new pattern that doesn't match -- without being told in advance what
every possible fault looks like.
"""
import numpy as np
import joblib
from sklearn.ensemble import IsolationForest
from sklearn.preprocessing import StandardScaler
import features
import config


class AnomalyModel:
    def __init__(self):
        self.scaler = StandardScaler()
        self.iforest = IsolationForest(
            n_estimators=300,
            contamination=config.MODEL_CONTAMINATION,
            random_state=config.MODEL_RANDOM_STATE,
        )

    def fit(self, df_normal):
        X = self.scaler.fit_transform(features.matrix(df_normal))
        self.iforest.fit(X)
        return self

    def anomaly_score(self, df):
        """Higher = more anomalous (0-ish normal, large positive = clearly off)."""
        X = self.scaler.transform(features.matrix(df))
        return -self.iforest.decision_function(X)

    def predict(self, df):
        """1 = anomaly, 0 = normal (raw, per-sample)."""
        X = self.scaler.transform(features.matrix(df))
        return (self.iforest.predict(X) == -1).astype(int)

    def predict_smoothed(self, df, k=5, need=3):
        """
        Persistence filter: only keep a flag if at least `need` of the last `k`
        samples were flagged. Isolated one-off spikes (noise) are dropped, so a
        real sustained fault is reported but a single jittery reading is not --
        this trades a little latency for far fewer false alarms.
        """
        raw = self.predict(df)
        out = np.zeros_like(raw)
        for i in range(len(raw)):
            lo = max(0, i - k + 1)
            if raw[lo:i + 1].sum() >= need:
                out[i] = 1
        return out

    def save(self, path):
        joblib.dump({"scaler": self.scaler, "iforest": self.iforest}, path)

    @classmethod
    def load(cls, path):
        obj = cls()
        d = joblib.load(path)
        obj.scaler, obj.iforest = d["scaler"], d["iforest"]
        return obj
