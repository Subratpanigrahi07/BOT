#!/usr/bin/env python3
"""Run multi-opponent tournament evaluation and save CSV + Markdown summary."""
from __future__ import annotations
import argparse
import csv
import json
import math
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import runner

BOTS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "bots")


def wilson_ci(wins, n, z=1.96):
    if n == 0:
        return 0.0, 0.0
    p = wins / n
    denom = 1 + z * z / n
    center = (p + z * z / (2 * n)) / denom
    half = (z * math.sqrt((p * (1 - p) + z * z / (4 * n)) / n)) / denom
    return max(0.0, (center - half) * 100.0), min(100.0, (center + half) * 100.0)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("bot", help="Path to candidate bot directory")
    ap.add_argument("--name", default=None)
    ap.add_argument("--opponents", nargs="+", default=[
        "starter_python", "starter_cpp", "v2_bot",
        "opp_economic", "opp_aggressive", "opp_defensive", "opp_balanced", "opp_random"
    ])
    ap.add_argument("--maps-limit", type=int, default=20, help="Number of maps from maps.json (max 20)")
    ap.add_argument("--extra-seeds", type=int, default=0)
    ap.add_argument("--jobs", type=int, default=8)
    ap.add_argument("--out-dir", required=True)
    args = ap.parse_args()

    os.makedirs(args.out_dir, exist_ok=True)
    maps = runner.load_maps()[:args.maps_limit]
    extra = list(range(1001, 1001 + args.extra_seeds))
    cand_name = args.name or os.path.basename(os.path.abspath(args.bot))

    all_rows = []
    summaries = []
    t_start = time.perf_counter()

    for opp in args.opponents:
        opp_dir = os.path.join(BOTS_DIR, opp) if not os.path.isdir(opp) else opp
        opp_name = os.path.basename(os.path.abspath(opp_dir))
        csv_p = os.path.join(args.out_dir, f"{cand_name}_vs_{opp_name}.csv")
        t0 = time.perf_counter()
        s, rows = runner.run_benchmark(
            args.bot, opp_dir, maps_subset=maps, extra_seeds=extra,
            jobs=args.jobs, csv_out=csv_p, label_a=cand_name, label_b=opp_name
        )
        dt = time.perf_counter() - t0
        lo, hi = wilson_ci(s["wins"], s["games"])
        s["ci95_low"] = round(lo, 1)
        s["ci95_high"] = round(hi, 1)
        s["elapsed_s"] = round(dt, 1)
        summaries.append(s)
        for r in rows:
            r["opponent"] = opp_name
            all_rows.append(r)
        print(f"[{cand_name} vs {opp_name:15s}] {s['wins']:2d}W-{s['losses']:2d}L-{s['draws']:1d}D "
              f"({s['win_rate']:5.1f}% CI[{lo:4.1f},{hi:4.1f}]) "
              f"score {s['avg_score_a']:6.1f} vs {s['avg_score_b']:6.1f} (diff {s['avg_diff']:+7.1f}) "
              f"max_ms={s['max_ms_a']:3d} warn={s['avg_warnings_a']:4.1f} ({dt:.1f}s)", flush=True)

    # Overall totals
    tot_g = sum(s["games"] for s in summaries)
    tot_w = sum(s["wins"] for s in summaries)
    tot_l = sum(s["losses"] for s in summaries)
    tot_d = sum(s["draws"] for s in summaries)
    lo, hi = wilson_ci(tot_w, tot_g)
    overall = {
        "candidate": cand_name,
        "total_games": tot_g,
        "total_wins": tot_w,
        "total_losses": tot_l,
        "total_draws": tot_d,
        "overall_win_rate": round(tot_w / tot_g * 100.0, 2) if tot_g else 0.0,
        "ci95": [round(lo, 1), round(hi, 1)],
        "avg_score": round(sum(r["score_a"] for r in all_rows) / len(all_rows), 1),
        "avg_opp_score": round(sum(r["score_b"] for r in all_rows) / len(all_rows), 1),
        "avg_diff": round(sum(r["score_diff"] for r in all_rows) / len(all_rows), 1),
        "max_ms": max(r["max_ms_a"] for r in all_rows),
        "total_timeouts": sum(r["timeouts_a"] for r in all_rows),
        "total_elims": sum(1 for r in all_rows if r["elim_a"]),
        "total_elapsed_s": round(time.perf_counter() - t_start, 1),
        "by_opponent": summaries,
    }
    with open(os.path.join(args.out_dir, f"{cand_name}_summary.json"), "w", encoding="utf-8") as f:
        json.dump(overall, f, indent=2)
    with open(os.path.join(args.out_dir, f"{cand_name}_all_matches.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(all_rows[0].keys()))
        w.writeheader()
        w.writerows(all_rows)
    print("\n=== OVERALL ===")
    print(f"{cand_name}: {tot_w}W-{tot_l}L-{tot_d}D / {tot_g} ({overall['overall_win_rate']:.1f}% CI[{lo:.1f},{hi:.1f}]), "
          f"avg diff {overall['avg_diff']:+.1f}, max_ms={overall['max_ms']}, timeouts={overall['total_timeouts']}, "
          f"elims={overall['total_elims']} ({overall['total_elapsed_s']}s)")


if __name__ == "__main__":
    main()
