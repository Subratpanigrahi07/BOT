#!/usr/bin/env python3
"""Run clean zero-contention (--jobs 4) V2 baseline and V3 mirror symmetry benchmark."""
import csv
import json
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ab_opt
import runner

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def wilson(w, n):
    if not n:
        return 0.0, 0.0
    p = w / n
    z = 1.96
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = (z * math.sqrt((p * (1 - p) + z * z / (4 * n)) / n)) / d
    return max(0.0, (c - h) * 100), min(100.0, (c + h) * 100)


def main():
    all_maps = runner.load_maps()
    strat = [m for m in all_maps if m["id"] in ab_opt.STRATIFIED_IDS]
    v3 = os.path.join(ROOT, "v3_bot")
    v2 = os.path.join(ROOT, "arena", "bots", "v2_bot")

    # 1. V3 mirror match symmetry check (16 games, 8 stratified maps x 2 seats)
    ms, _ = runner.run_benchmark(
        v3, v3, maps_subset=strat, jobs=4, label_a="v3_a", label_b="v3_b",
        csv_out=os.path.join(ROOT, "arena", "results", "v3_final_rt", "v3_mirror.csv"),
    )
    print("V3 MIRROR:", json.dumps(ms), flush=True)

    # 2. Clean V2 baseline on identical --jobs 4 across 8 stratified maps x 7 opponents = 112 games
    opps = ["starter_python", "starter_cpp", "opp_economic", "opp_aggressive", "opp_defensive", "opp_balanced", "opp_random"]
    out_dir = os.path.join(ROOT, "arena", "results", "v2_clean_baseline")
    os.makedirs(out_dir, exist_ok=True)
    sums, all_rows = [], []
    for opp in opps:
        od = os.path.join(ROOT, "arena", "bots", opp)
        s, rows = runner.run_benchmark(
            v2, od, maps_subset=strat, jobs=4,
            csv_out=os.path.join(out_dir, f"v2_clean_vs_{opp}.csv"),
            label_a="v2_clean", label_b=opp,
        )
        lo, hi = wilson(s["wins"], s["games"])
        s["ci95_low"], s["ci95_high"] = round(lo, 1), round(hi, 1)
        sums.append(s)
        for r in rows:
            r["opponent"] = opp
            all_rows.append(r)
        print(
            f"[v2_clean vs {opp:15s}] {s['wins']:2d}W-{s['losses']:2d}L ({s['win_rate']:5.1f}%) "
            f"score {s['avg_score_a']:6.1f} vs {s['avg_score_b']:6.1f} diff={s['avg_diff']:+7.1f} "
            f"max_ms={s['max_ms_a']} to={s['timeouts_a']} elim={s['elims_a']}",
            flush=True,
        )

    tg = sum(x["games"] for x in sums)
    tw = sum(x["wins"] for x in sums)
    tl = sum(x["losses"] for x in sums)
    td = sum(x["draws"] for x in sums)
    lo, hi = wilson(tw, tg)
    ov = {
        "candidate": "v2_clean",
        "total_games": tg,
        "total_wins": tw,
        "total_losses": tl,
        "total_draws": td,
        "overall_win_rate": round(tw / tg * 100, 2),
        "ci95": [round(lo, 1), round(hi, 1)],
        "avg_score": round(sum(r["score_a"] for r in all_rows) / len(all_rows), 1),
        "avg_opp_score": round(sum(r["score_b"] for r in all_rows) / len(all_rows), 1),
        "avg_diff": round(sum(r["score_diff"] for r in all_rows) / len(all_rows), 1),
        "max_ms": max(r["max_ms_a"] for r in all_rows),
        "total_timeouts": sum(r["timeouts_a"] for r in all_rows),
        "total_elims": sum(1 for r in all_rows if r["elim_a"]),
        "by_opponent": sums,
    }
    with open(os.path.join(out_dir, "v2_clean_summary.json"), "w", encoding="utf-8") as f:
        json.dump(ov, f, indent=2)
    with open(os.path.join(out_dir, "v2_clean_all_matches.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(all_rows[0].keys()))
        w.writeheader()
        w.writerows(all_rows)
    print("V2 CLEAN SUMMARY:", json.dumps({k: v for k, v in ov.items() if k != "by_opponent"}), flush=True)


if __name__ == "__main__":
    main()
