"""
Recommendation layer (the engineer-facing AI output).

For each detected anomaly episode it produces the PRD's required form:
    Observation -> Evidence -> Possible cause -> Inspection step

Two modes, decided automatically:
  - OFFLINE (default): a transparent, rule-based template. No internet, no cost,
    always available. Safe fallback.
  - LLM (optional): if ANTHROPIC_API_KEY is set, the same evidence is sent to the
    Claude API to phrase a richer recommendation. If the call fails for any reason,
    it silently falls back to the template.

The controller never waits on this: recommendations are advisory only.
"""
import json
import numpy as np
import config

try:
    import requests
except ImportError:
    requests = None


def _summarise(window):
    """Pull the key evidence numbers out of one anomaly window (a DataFrame)."""
    ph = window["ph"].to_numpy(dtype=float)
    dose = window["dose"].to_numpy(dtype=float)
    valid = ph[ph > 0.1]
    return {
        "ph_min": float(ph.min()),
        "ph_max": float(ph.max()),
        "ph_mean": float(valid.mean()) if valid.size else 0.0,
        "ph_drop": float(np.min(np.diff(ph))) if ph.size > 1 else 0.0,
        "dose_mean": float(dose.mean()),
        "zero_frac": float(np.mean(ph <= 0.1)),
        "n": int(ph.size),
    }


def _classify(e):
    """Infer a likely pattern from the evidence only (not from any label)."""
    rng = e["ph_max"] - e["ph_min"]
    if e["zero_frac"] > 0.3:
        return ("pH probe signal lost",
                "Check the pH probe, its wiring and the board power; readings are "
                "unusable until it is restored.")
    if e["dose_mean"] > 0.8 and e["ph_mean"] < config.PH_LEGAL_LOW:
        return ("Dosing hard but pH not recovering",
                "Check the base tank level and dosing line for an empty tank or "
                "blockage, and check upstream for a large acid load.")
    if rng < 0.6 and e["dose_mean"] > 0.42 and e["ph_min"] >= config.PH_BAND_LOW:
        return ("Slow drift with rising dose demand",
                "pH is still in band but the controller is dosing harder over time; "
                "check for a feed-concentration change or sensor fouling and "
                "recalibrate if it continues.")
    if e["ph_drop"] < -0.05 or e["ph_min"] < config.PH_BAND_LOW:
        return ("Acid load entering the tank",
                "Check upstream for an acidic batch, spill or raw-material loss; "
                "confirm the base reagent is sufficient to compensate.")
    return ("Unusual treatment pattern",
            "Review the readings around this time and the recent batch log.")


def template(window, scenario_hint=""):
    e = _summarise(window)
    cause, step = _classify(e)
    t0, t1 = float(window["t"].iloc[0]), float(window["t"].iloc[-1])
    evidence = (f"pH {e['ph_min']:.2f}-{e['ph_max']:.2f} (mean {e['ph_mean']:.2f}), "
                f"sharpest step {e['ph_drop']:.2f} pH/sample, mean dose "
                f"{e['dose_mean']*100:.0f}% over {e['n']} samples")
    return {
        "observation": f"Anomaly between t={t0:.0f}s and t={t1:.0f}s.",
        "evidence": evidence,
        "possible_cause": cause,
        "inspection_step": step,
        "source": "template",
    }


def with_llm(window, scenario_hint=""):
    base = template(window, scenario_hint)
    if not config.LLM_API_KEY or requests is None:
        return base
    try:
        prompt = ("You are assisting a wastewater plant engineer. Given this evidence "
                  "from a pH-treatment anomaly, write a concise recommendation as JSON "
                  "with keys observation, evidence, possible_cause, inspection_step. "
                  "Do not invent numbers.\nEvidence: " + json.dumps(_summarise(window)))
        r = requests.post(
            "https://api.anthropic.com/v1/messages",
            headers={"x-api-key": config.LLM_API_KEY,
                     "anthropic-version": "2023-06-01",
                     "content-type": "application/json"},
            json={"model": config.LLM_MODEL, "max_tokens": 400,
                  "messages": [{"role": "user", "content": prompt}]},
            timeout=15,
        )
        r.raise_for_status()
        txt = r.json()["content"][0]["text"]
        data = json.loads(txt)
        data["source"] = "llm"
        return data
    except Exception:
        return base          # any failure -> safe template


def format_text(rec):
    return (f"  Observation     : {rec['observation']}\n"
            f"  Evidence        : {rec['evidence']}\n"
            f"  Possible cause  : {rec['possible_cause']}\n"
            f"  Inspection step : {rec['inspection_step']}\n"
            f"  (source: {rec['source']})")
