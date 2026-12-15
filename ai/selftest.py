"""
Headless self-test of the merged-dashboard AI (no browser, no hardware).

1. Each demo scenario runs on a FRESH simulated tank (10 min normal, then the
   fault), and we report when the AI flagged it, when your CURRENT alarms fired
   (probe fault / controller fault / legal pH limit > 60 s), and the AI's diagnosis.
2. A long run of normal operation counts AI false alarms.

    python selftest.py
"""
import time
from tanksim import TankSim
from ai_engine import AIEngine

SCENARIOS = [("acid", "Strong acid spill"), ("empty", "Base tank runs empty"),
             ("probe", "pH probe failure"), ("drift", "Slow acid leak (drift)")]
WARM, AFTER = 600, 420


def run_scenario(ai_template, cmd, seed):
    ai = AIEngine()
    ai.m, ai.normal = ai_template.m, ai_template.normal
    sim = TankSim(seed=seed)
    for s in range(WARM + AFTER):
        if s == WARM:
            sim.cmd({"sim": cmd})
        sim.step(1.0)
        ai.update(sim.state_json(), float(s))
    pre = [e for e in ai.episodes if e["start"] < WARM - 5]
    hits = [e for e in ai.episodes if e["start"] >= WARM - 5]
    rule_t = next((i for i, f in enumerate(ai.rule_flags) if f), None)
    # rule_flags keeps the last 300 s only; recompute alarm time from episodes/rules
    return ai, hits, pre


def main():
    t0 = time.time()
    base = AIEngine()
    base.fit_on_simulation(seconds=10800)
    print(f"AI trained on {base.trained_on} ({time.time() - t0:.1f}s)\n")
    print(f"{'scenario':26s}{'seed':>5s}{'AI flag':>9s}{'alarm':>8s}  diagnosis")
    for cmd, label in SCENARIOS:
        for seed in (5, 8, 21):
            ai, hits, pre = run_scenario(base, cmd, seed)
            if hits:
                e = hits[0]
                rf = e["rule_first"]
                alarm = "silent" if rf is None else f"{rf - WARM:+.0f}s"
                cause = e["rec"]["cause"] if e["rec"] else "-"
                ev = (e["rec"] or {}).get("_e", {})
                cause += (f"   (resp {ev.get('response', 0):.2f}, slope "
                          f"{ev.get('idle_slope', 0) * 60:+.2f}/min, min pH {ev.get('ph_min', 0):.1f})")
                print(f"{label:26s}{seed:>5d}{e['start'] - WARM:>+8.0f}s{alarm:>8s}  {cause}"
                      + (f"   [{len(pre)} early FP]" if pre else ""))
            else:
                print(f"{label:26s}{seed:>5d}{'MISSED':>9s}")

    # long normal run -> false alarm rate
    ai = AIEngine()
    ai.m, ai.normal = base.m, base.normal
    sim = TankSim(seed=99)
    hours = 3
    for s in range(hours * 3600):
        sim.step(1.0)
        ai.update(sim.state_json(), float(s))
    faults = sum("FAULT" in l["m"] for l in sim.logs)
    print(f"\nnormal operation {hours} h: {len(ai.episodes)} AI alarms "
          f"(starts {[int(e['start']) for e in ai.episodes][:8]}), controller faults in last log: {faults}")
    print(f"done in {time.time() - t0:.0f}s")


if __name__ == "__main__":
    main()
