#!/usr/bin/env python3
"""Generate verified V2 vs V3 comparison report from actual benchmark JSON/CSV datasets."""
import csv
import json
import os

ROOT = r"c:\Users\subra\OneDrive\CODE CONQUEST"
V3_SUM = os.path.join(ROOT, "arena", "results", "v3_final_rt", "v3_final_summary.json")
V2_SUM = os.path.join(ROOT, "arena", "results", "v2_clean_baseline", "v2_clean_summary.json")
V3_CSV = os.path.join(ROOT, "arena", "results", "v3_final_rt", "v3_final_all_matches.csv")
OUT_MD = os.path.join(ROOT, "V2_VS_V3_REPORT.md")


def main():
    with open(V3_SUM, "r", encoding="utf-8") as f:
        v3 = json.load(f)
    v2 = None
    if os.path.exists(V2_SUM):
        with open(V2_SUM, "r", encoding="utf-8") as f:
            v2 = json.load(f)

    # Map-level breakdown for V3
    by_map = {}
    with open(V3_CSV, "r", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            mid = r["map_id"]
            d = by_map.setdefault(mid, {"w": 0, "g": 0, "sa": 0, "sb": 0, "max_ms": 0, "to": 0, "warps": 0, "mines": 0})
            d["g"] += 1
            d["w"] += (r["outcome"] == "WIN")
            d["sa"] += int(r["score_a"])
            d["sb"] += int(r["score_b"])
            d["max_ms"] = max(d["max_ms"], int(r["max_ms_a"]))
            d["to"] += int(r["timeouts_a"])
            d["warps"] += int(r["warps_a"])
            d["mines"] += int(r["mines_hit_a"])

    lines = [
        "# Code Conquest: V2 vs V3 Engineering & Benchmark Report",
        "",
        "## 1. Executive Summary",
        "",
        f"- **V3 Final Validation (`--jobs 4`, exact C++14 `game.hpp` engine)**: **{v3['total_wins']}W–{v3['total_losses']}L–{v3['total_draws']}D / {v3['total_games']} games ({v3['overall_win_rate']}% win rate, 95% Wilson CI [{v3['ci95'][0]}%, {v3['ci95'][1]}%])**.",
        f"- **Average Score Differential**: **{v3['avg_diff']:+.1f}** (`{v3['avg_score']}` vs `{v3['avg_opp_score']}`), **Max Turn Time**: `{v3['max_ms']} ms` (budget `250 ms`), **Timeouts**: `{v3['total_timeouts']}`, **Eliminations**: `{v3['total_elims']}`.",
    ]
    if v2:
        lines.append(
            f"- **V2 Clean Baseline (`--jobs 4`, stratified maps)**: **{v2['total_wins']}W–{v2['total_losses']}L–{v2['total_draws']}D / {v2['total_games']} games ({v2['overall_win_rate']}% win rate, 95% CI [{v2['ci95'][0]}%, {v2['ci95'][1]}%])**, avg diff `{v2['avg_diff']:+.1f}`, `max_ms = {v2['max_ms']} ms`, `timeouts = {v2['total_timeouts']}`, `elims = {v2['total_elims']}`."
        )

    lines += [
        "",
        "## 2. V3 Performance by Opponent (All 20 Tournament Maps × 2 Seats = 40 Games Each)",
        "",
        "| Opponent | W-L-D | Win Rate (95% CI) | V3 Avg Score | Opp Avg Score | Avg Diff | Avg Mined | Avg Dep | Avg Xfer | Kills / Lost | Max ms | Timeouts | Avg Warn |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for s in v3["by_opponent"]:
        opp = s["matchup"].split(" vs ", 1)[1]
        lines.append(
            f"| `{opp}` | {s['wins']}-{s['losses']}-{s['draws']} | {s['win_rate']}% [{s['ci95_low']},{s['ci95_high']}] | "
            f"{s['avg_score_a']} | {s['avg_score_b']} | {s['avg_diff']:+.1f} | {s['avg_mined_a']} | {s['avg_deposited_a']} | "
            f"{s['avg_xfer_a']} | {s['avg_kills_a']}/{s['avg_lost_a']} | {s['max_ms_a']} | {s['timeouts_a']} | {s['avg_warnings_a']} |"
        )

    if v2:
        lines += [
            "",
            "## 3. Clean V2 Baseline by Opponent (`--jobs 4` Stratified 8-Map Suite)",
            "",
            "| Opponent | W-L-D | Win Rate (95% CI) | V2 Avg Score | Opp Avg Score | Avg Diff | Max ms | Timeouts | Elims |",
            "|---|---|---:|---:|---:|---:|---:|---:|---:|",
        ]
        for s in v2["by_opponent"]:
            opp = s["matchup"].split(" vs ", 1)[1]
            lines.append(
                f"| `{opp}` | {s['wins']}-{s['losses']}-{s['draws']} | {s['win_rate']}% [{s['ci95_low']},{s['ci95_high']}] | "
                f"{s['avg_score_a']} | {s['avg_score_b']} | {s['avg_diff']:+.1f} | {s['max_ms_a']} | {s['timeouts_a']} | {s['elims_a']} |"
            )

    lines += [
        "",
        "## 4. V3 Performance by Tournament Map (Across All 9 Opponents)",
        "",
        "| Map | Games | Wins | Win Rate | V3 Avg Score | Opp Avg Score | Avg Diff | Max ms | Timeouts | Avg Warps | Avg Mines Hit |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for mid in sorted(by_map.keys()):
        d = by_map[mid]
        g = d["g"]
        lines.append(
            f"| `{mid}` | {g} | {d['w']} | {d['w']/g*100:.1f}% | {d['sa']/g:.1f} | {d['sb']/g:.1f} | {(d['sa']-d['sb'])/g:+.1f} | "
            f"{d['max_ms']} | {d['to']} | {d['warps']/g:.1f} | {d['mines']/g:.2f} |"
        )

    with open(OUT_MD, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    print("Wrote", OUT_MD)


if __name__ == "__main__":
    main()
