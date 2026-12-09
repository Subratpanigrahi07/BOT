#!/usr/bin/env python3
"""Part 15 Stress Tests & Edge-Case Verification for Code Conquest Bots."""
from __future__ import annotations
import json
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import runner

BOTS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "bots")


def test_engine_edge_cases(bot_dir: str) -> list[dict]:
    opp = os.path.join(BOTS_DIR, "opp_balanced")
    cases = [
        ("min_map_16x16", dict(seed=7, width=16, height=16, turns=120, extra_sets=[])),
        ("wide_map_64x20", dict(seed=13, width=64, height=20, turns=150, extra_sets=[])),
        ("tall_map_20x64", dict(seed=19, width=20, height=64, turns=150, extra_sets=[])),
        ("huge_40rovers_48x32", dict(seed=82, width=48, height=32, turns=160, extra_sets=["start_bank=4000", "max_rovers=40"])),
        ("max_96x96_perf", dict(seed=5, width=96, height=96, turns=80, extra_sets=["start_bank=2500", "max_rovers=40"])),
        ("no_ore_zero_peak", dict(seed=11, width=24, height=24, turns=80, extra_sets=["ore_clusters=0", "ore_peak=0"])),
        ("dense_mines_15pct", dict(seed=22, width=32, height=32, turns=180, extra_sets=["hazard_pct=15"])),
        ("heavy_oil_15pct", dict(seed=33, width=32, height=32, turns=180, extra_sets=["oil_pct=15"])),
        ("max_portals_4", dict(seed=44, width=36, height=28, turns=200, extra_sets=["portal_pairs=4"])),
        ("short_endgame_15turns", dict(seed=55, width=24, height=24, turns=15, extra_sets=["start_bank=300"])),
        ("low_start_0_rovers", dict(seed=66, width=24, height=24, turns=100, extra_sets=["start_rovers=0", "start_bank=100"])),
    ]
    results = []
    for name, kw in cases:
        res = runner.run_match([bot_dir, opp], **kw, collect_telemetry=True)
        p0 = res["players"][0]
        t0 = res["telemetry"][0]
        passed = (not p0["eliminated"]) and p0["timeouts"] == 0 and t0["bad_stdout_lines"] == 0
        rec = {
            "case": name, "passed": passed, "winner": res["winner"],
            "score": p0["score"], "opp_score": res["players"][1]["score"],
            "max_ms": p0["max_ms"], "avg_ms": p0["avg_ms"],
            "timeouts": p0["timeouts"], "warnings": t0["warnings"],
            "elim": p0["eliminated"], "reason": p0["reason"],
            "warning_cats": t0["warning_cats"],
        }
        results.append(rec)
        print(f"[EDGE {name:22s}] pass={passed} score={p0['score']:5d} vs {res['players'][1]['score']:5d} "
              f"max_ms={p0['max_ms']:3d} avg_ms={p0['avg_ms']:2d} warn={t0['warnings']:2d} {t0['warning_cats']}", flush=True)

    # Also test 4-player FFA!
    res4 = runner.run_match(
        [bot_dir, os.path.join(BOTS_DIR, "opp_balanced"), os.path.join(BOTS_DIR, "opp_economic"), os.path.join(BOTS_DIR, "opp_aggressive")],
        seed=94, width=36, height=36, turns=200, collect_telemetry=True,
    )
    p0 = res4["players"][0]
    t0 = res4["telemetry"][0]
    passed4 = (not p0["eliminated"]) and p0["timeouts"] == 0 and t0["bad_stdout_lines"] == 0
    results.append({
        "case": "ffa_4player_36x36", "passed": passed4, "rank": p0["rank"],
        "score": p0["score"], "max_ms": p0["max_ms"], "avg_ms": p0["avg_ms"],
        "timeouts": p0["timeouts"], "warnings": t0["warnings"],
    })
    print(f"[EDGE {'ffa_4player_36x36':22s}] pass={passed4} rank=#{p0['rank']} score={p0['score']:5d} "
          f"max_ms={p0['max_ms']:3d} avg_ms={p0['avg_ms']:2d} warn={t0['warnings']:2d}", flush=True)
    return results


def test_protocol_unit_frames(bot_dir: str) -> bool:
    """Send synthetic / degenerate / adversarial INIT + TURN frames directly over stdin."""
    cmd = runner.resolve_bot_cmd(bot_dir)
    proc = subprocess.Popen(cmd, cwd=bot_dir, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        init = (
            "INIT 0 2 16 16 20\n"
            "CONFIG 38\n"
            "width 16\nheight 16\nmax_turns 20\n"
            "start_bank 100\nstart_rovers 2\nspawn_cost 100\nmax_rovers 40\n"
            "base_hp 100\nbase_cargo 60\nbase_mine 10\nbase_attack 20\nbase_vision 4\nbase_sense 0\n"
            "attack_range 1\ntransfer_range 1\n"
            "miner_cost 115\nminer_hp 80\nminer_cargo 140\nminer_mine 200\nminer_attack 50\nminer_vision 0\nminer_sense 0\n"
            "carrier_cost 75\ncarrier_hp 120\ncarrier_cargo 300\ncarrier_mine 0\ncarrier_attack 50\ncarrier_vision 0\ncarrier_sense 0\n"
            "scout_cost 70\nscout_hp 60\nscout_cargo 50\nscout_mine 50\nscout_attack 50\nscout_vision 3\nscout_sense 2\n"
            "max_level 3\nup_cost_1 150\nup_cost_2 300\nup_cost_3 600\n"
            "up_hp 40\nup_cargo 30\nup_mine 5\nup_attack 10\nup_vision 1\nup_sense 1\n"
            "hazard_damage 60\nscan_cost 25\nscan_radius 6\nturret_damage 10\nturret_range 2\n"
            "salvage_pct 0\nbounty_pct 60\nraid_rate 25\ndeposit_range 1\nturn_ms 250\ninit_ms 3000\nmax_strikes 3\n"
            "VAULTS 2\n0 2 2\n1 13 13\nEND\n"
        )
        # Fix CONFIG count accurately
        cfg_lines = [ln for ln in init.splitlines() if ln and not ln.startswith(("INIT", "CONFIG", "VAULTS", "0 ", "1 ", "END"))]
        init = (
            "INIT 0 2 16 16 20\n"
            f"CONFIG {len(cfg_lines)}\n" + "\n".join(cfg_lines) + "\n"
            "VAULTS 2\n0 2 2\n1 13 13\nEND\n"
        )
        proc.stdin.write(init)
        proc.stdin.flush()
        ready = proc.stdout.readline().strip()
        assert ready == "READY", f"Expected READY, got {ready!r}"

        # Test 1: Boxed-in rover surrounded by rocks + enemy adjacent + full cargo
        turn1 = (
            "TURN 1\nPLAYERS 2\n0 100 1 0 0 0 0 0\n1 100 1 0 0 0 0 0\n"
            "ROVERS 2\n0 0 2 2 10 60 STANDARD 0\n1 1 2 3 100 50 STANDARD 0\n"
            "CELLS 5\n2 2 . 0 0\n1 2 # 0 0\n3 2 # 0 0\n2 1 # 0 0\n2 3 . 0 0\n"
            "PORTALS 0\nWARNINGS 0\nEND\n"
        )
        proc.stdin.write(turn1); proc.stdin.flush()
        ans1 = proc.stdout.readline().strip()
        assert ans1.startswith("1;"), f"Bad ans1: {ans1!r}"

        # Test 2..6: Repeated identical frames with 0 rovers
        for t in range(2, 7):
            ft = (
                f"TURN {t}\nPLAYERS 2\n0 0 1 0 0 0 0 0\n1 100 1 0 0 0 0 0\n"
                "ROVERS 0\nCELLS 1\n2 2 . 0 0\nPORTALS 0\nWARNINGS 0\nEND\n"
            )
            proc.stdin.write(ft); proc.stdin.flush()
            ans = proc.stdout.readline().strip()
            assert ans == f"{t};" or ans.startswith(f"{t};"), f"Bad ans{t}: {ans!r}"

        # Test 7: Turn 20 (last turn) with cargo 1 tile from vault & adjacent enemy
        turn20 = (
            "TURN 20\nPLAYERS 2\n0 100 1 0 0 0 0 0\n1 100 1 0 0 0 0 0\n"
            "ROVERS 2\n5 0 4 2 80 60 MINER 0\n6 1 5 2 20 0 STANDARD 0\n"
            "CELLS 4\n4 2 . 0 0\n3 2 . 0 0\n2 2 . 0 0\n5 2 . 0 0\n"
            "PORTALS 0\nWARNINGS 0\nEND\n"
        )
        proc.stdin.write(turn20); proc.stdin.flush()
        ans20 = proc.stdout.readline().strip()
        assert ans20.startswith("20;"), f"Bad ans20: {ans20!r}"
        print(f"[UNIT PROTOCOL] PASSED! sample responses: {ans1!r}, {ans20!r}")
        return True
    finally:
        proc.kill()
        proc.wait()


if __name__ == "__main__":
    bot = sys.argv[1]
    ok_u = test_protocol_unit_frames(bot)
    res = test_engine_edge_cases(bot)
    assert ok_u and all(r["passed"] for r in res), "Some stress tests failed!"
    print("ALL STRESS TESTS PASSED!")
