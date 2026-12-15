"""
Live logger for the real ESP32 controller.

Polls the firmware's JSON API (GET /api/state on its access point) and appends each
reading to a CSV in the project data contract, so the SAME feature/model code works
on live hardware once your pH sensor is repaired. Rows are written with label = -1
(unlabelled); you label episodes afterwards, or run the model in detect-only mode.

Usage (on the same Wi-Fi as the ESP32):
    python logger.py --minutes 30 --out data/live_session.csv
    python logger.py --testmode spill      # drive a TEST-MODE scenario via /api/cmd

This file only needs `requests`; it is never imported by the offline demo.
"""
import argparse
import csv
import time
import config

try:
    import requests
except ImportError:
    requests = None


def read_state():
    """One /api/state sample mapped to the contract (base pump -> dose)."""
    r = requests.get(config.STATE_ENDPOINT, timeout=3)
    r.raise_for_status()
    s = r.json()
    return {
        "t": time.time(),
        "ph": float(s.get("ph", 0.0)) if not s.get("sensorFault") else 0.0,
        "dose": 1.0 if s.get("base") else 0.0,   # base-pump on -> dosing input
        "label": -1,                              # live data is unlabelled
        "scenario": "live",
    }


def trigger(scenario: str):
    """Fire a TEST-MODE scenario on the device (acid / empty / refill)."""
    requests.get(config.CMD_ENDPOINT, params={"test": 1}, timeout=3)
    requests.get(config.CMD_ENDPOINT, params={"sim": scenario}, timeout=3)
    print("Triggered test scenario:", scenario)


def run(minutes: float, out: str):
    if requests is None:
        raise SystemExit("Install requests first:  pip install requests")
    n = int(minutes * 60 / config.POLL_INTERVAL_S)
    print(f"Logging {minutes} min from {config.STATE_ENDPOINT} -> {out}")
    with open(out, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=config.SCHEMA)
        w.writeheader()
        for _ in range(n):
            try:
                w.writerow(read_state())
                f.flush()
            except Exception as e:                 # sensor off / Wi-Fi drop: keep going
                print("  skip:", e)
            time.sleep(config.POLL_INTERVAL_S)
    print("Done.")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--minutes", type=float, default=10)
    p.add_argument("--out", default="data/live_session.csv")
    p.add_argument("--testmode", help="trigger a TEST-MODE scenario, then exit")
    a = p.parse_args()
    if a.testmode:
        trigger(a.testmode)
    else:
        run(a.minutes, a.out)
