#!/usr/bin/env python3
"""Controlled A/B Benchmark & Parameter Sweep Runner."""
from __future__ import annotations
import argparse
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import runner

BOTS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "bots")
# Stratified 8-map slice covering varied sizes, rock %, oil, mines
STRATIFIED_IDS = {"m01", "m02", "m05", "m08", "m10", "m14", "m16", "m20"}


def eval_candidate(bot_dir: str, opponents: list[str], stratified: bool = True, jobs: int = 6):
    all_maps = runner.load_maps()
    maps = [m for m in all_maps if m["id"] in STRATIFIED_IDS] if stratified else all_maps
    tot_w = tot_g = 0
    tot_diff = 0.0
    max_ms = 0
    tot_warn = 0
    per_opp = {}
    t0 = time.perf_counter()
    for opp in opponents:
        opp_dir = opp if os.path.isdir(opp) else os.path.join(BOTS_DIR, opp)
        s, _ = runner.run_benchmark(bot_dir, opp_dir, maps_subset=maps, jobs=jobs)
        per_opp[opp] = s
        tot_w += s["wins"]
        tot_g += s["games"]
        tot_diff += s["avg_diff"] * s["games"]
        max_ms = max(max_ms, s["max_ms_a"])
        tot_warn += s["avg_warnings_a"] * s["games"]
    return {
        "win_rate": round(tot_w / tot_g * 100.0, 2) if tot_g else 0.0,
        "wins": tot_w,
        "games": tot_g,
        "avg_diff": round(tot_diff / tot_g, 1) if tot_g else 0.0,
        "max_ms": max_ms,
        "avg_warn": round(tot_warn / tot_g, 2) if tot_g else 0.0,
        "elapsed_s": round(time.perf_counter() - t0, 1),
        "per_opp": {
            k: f"{v['wins']}W-{v['losses']}L ({v['win_rate']}%, diff {v['avg_diff']:+.1f}, max_ms={v['max_ms_a']})"
            for k, v in per_opp.items()
        },
    }


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("bot")
    ap.add_argument("--opponents", nargs="+", default=["v2_bot", "opp_economic", "opp_aggressive", "opp_defensive", "opp_balanced"])
    ap.add_argument("--full", action="store_true")
    ap.add_argument("--jobs", type=int, default=6)
    args = ap.parse_args()
    res = eval_candidate(args.bot, args.opponents, stratified=not args.full, jobs=args.jobs)
    print(json.dumps(res, indent=2))
