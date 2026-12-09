#!/usr/bin/env python3
"""Controlled A/B parameter & architecture sweep for V3."""
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ab_opt

V3_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "v3_bot")
OPPS = ["v2_bot", "opp_economic", "opp_aggressive", "opp_balanced"]

CONFIGS = [
    ("v3_2_carriers3_scout", {"V3_CARRIERS": "1", "V3_MAX_CARRIERS": "3", "V3_SCOUT": "1", "V3_FLEET_DIV": "31"}),
    ("v3_2_pure_miners",     {"V3_CARRIERS": "0", "V3_MAX_CARRIERS": "0", "V3_SCOUT": "1", "V3_FLEET_DIV": "31"}),
    ("v3_2_no_scout",        {"V3_CARRIERS": "1", "V3_MAX_CARRIERS": "3", "V3_SCOUT": "0", "V3_FLEET_DIV": "31"}),
    ("v3_2_larger_fleet",    {"V3_CARRIERS": "1", "V3_MAX_CARRIERS": "2", "V3_SCOUT": "1", "V3_FLEET_DIV": "27"}),
]

results = []
for name, env_vars in CONFIGS:
    for k, v in env_vars.items():
        os.environ[k] = v
    t0 = time.perf_counter()
    res = ab_opt.eval_candidate(V3_DIR, OPPS, stratified=True, jobs=6)
    res["name"] = name
    res["env"] = env_vars
    results.append(res)
    print(f"\n=== {name} ({time.perf_counter()-t0:.1f}s) ===", flush=True)
    print(f"WIN={res['win_rate']}% ({res['wins']}/{res['games']}) diff={res['avg_diff']:+.1f} max_ms={res['max_ms']} warn={res['avg_warn']}", flush=True)
    for opp, line in res["per_opp"].items():
        print(f"  {opp:15s}: {line}", flush=True)

out_p = os.path.join(os.path.dirname(os.path.abspath(__file__)), "results", "ablation_sweep.json")
os.makedirs(os.path.dirname(out_p), exist_ok=True)
with open(out_p, "w", encoding="utf-8") as f:
    json.dump(results, f, indent=2)
print("\nSaved sweep results to", out_p)
