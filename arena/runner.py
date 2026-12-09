#!/usr/bin/env python3
"""Automated Code Conquest Match & Benchmark Arena (uses exact C++14 game.hpp engine)."""
from __future__ import annotations
import concurrent.futures
import csv
import json
import os
import queue
import shlex
import subprocess
import sys
import threading
import time
from collections import defaultdict

ROOT = os.path.dirname(os.path.abspath(__file__))
ENGINE_EXE = os.path.join(ROOT, "engine", "engine_driver.exe")
MAPS_JSON = os.path.join(os.path.dirname(ROOT), "v2_baseline", "code-conquest-starter-kit", "Engine", "maps", "maps.json")


def load_maps():
    with open(MAPS_JSON, "r", encoding="utf-8") as f:
        return json.load(f)["maps"]


def resolve_bot_cmd(bot_dir):
    bot_cmd_path = os.path.join(bot_dir, "bot.cmd")
    with open(bot_cmd_path, "r", encoding="utf-8") as f:
        line = ""
        for raw in f:
            s = raw.strip()
            if s and not s.startswith("#"):
                line = s
                break
    if not line:
        raise RuntimeError(f"Empty bot.cmd in {bot_dir}")
    parts = shlex.split(line)
    if parts[0] in ("python3", "python"):
        parts[0] = sys.executable
        if "-u" not in parts[1:]:
            parts.insert(1, "-u")
    elif not os.path.isabs(parts[0]):
        cand = os.path.join(bot_dir, parts[0])
        if os.path.exists(cand):
            parts[0] = cand
    return parts


class BotRunner:
    def __init__(self, idx, name, bot_dir, log_path=None):
        self.idx = idx
        self.name = name
        self.bot_dir = bot_dir
        self.cmd = resolve_bot_cmd(bot_dir)
        self.log_path = log_path
        self.stderr_file = open(log_path, "w", encoding="utf-8", errors="replace") if log_path else subprocess.DEVNULL
        env = os.environ.copy()
        env["PYTHONUNBUFFERED"] = "1"
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        self.proc = subprocess.Popen(
            self.cmd,
            cwd=bot_dir,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=self.stderr_file,
            bufsize=0,
            env=env,
        )
        self.q = queue.Queue()
        self.closed = False
        self.reader = threading.Thread(target=self._read_loop, daemon=True)
        self.reader.start()

    def _read_loop(self):
        try:
            while True:
                line = self.proc.stdout.readline()
                if not line:
                    self.q.put((None, time.perf_counter()))
                    self.closed = True
                    break
                txt = line.decode("utf-8", errors="replace").rstrip("\r\n")
                self.q.put((txt, time.perf_counter()))
        except Exception:
            self.q.put((None, time.perf_counter()))
            self.closed = True

    def send(self, text):
        self.proc.stdin.write(text.encode("utf-8"))
        self.proc.stdin.flush()

    def read_ready(self, timeout_ms):
        deadline = time.perf_counter() + timeout_ms / 1000.0
        while True:
            rem = deadline - time.perf_counter()
            if rem <= 0:
                return None, "no READY within init_ms"
            try:
                line, _ = self.q.get(timeout=rem)
            except queue.Empty:
                return None, "no READY within init_ms"
            if line is None:
                return None, "closed its output / crashed during init"
            return line, None

    def read_turn_answer(self, expected_turn, timeout_ms, start_t):
        deadline = start_t + timeout_ms / 1000.0
        bad_lines = []
        while True:
            rem = deadline - time.perf_counter()
            if rem <= 0:
                return None, int((time.perf_counter() - start_t) * 1000), "TIMEOUT", bad_lines
            try:
                line, recv_t = self.q.get(timeout=rem)
            except queue.Empty:
                return None, int((time.perf_counter() - start_t) * 1000), "TIMEOUT", bad_lines
            if line is None:
                return None, int((time.perf_counter() - start_t) * 1000), "ELIM closed its output / crashed", bad_lines
            if ";" in line:
                head, body = line.split(";", 1)
            else:
                head, body = line, ""
            try:
                t_val = int(head)
            except ValueError:
                bad_lines.append(line[:60])
                continue
            if t_val == expected_turn:
                ms = max(0, int((recv_t - start_t) * 1000))
                return body, ms, "OK", bad_lines
            elif t_val < expected_turn:
                continue  # stale answer from timed-out turn

    def close(self):
        try:
            if self.proc.stdin:
                self.proc.stdin.close()
        except Exception:
            pass
        try:
            self.proc.wait(timeout=0.3)
        except Exception:
            try:
                self.proc.kill()
                self.proc.wait(timeout=0.3)
            except Exception:
                pass
        if self.log_path and self.stderr_file not in (None, subprocess.DEVNULL):
            try:
                self.stderr_file.close()
            except Exception:
                pass


def read_exact(stream, nbytes):
    chunks = []
    rem = nbytes
    while rem > 0:
        c = stream.read(rem)
        if not c:
            raise RuntimeError(f"Unexpected EOF reading {nbytes} bytes (remaining {rem})")
        chunks.append(c)
        rem -= len(c)
    return b"".join(chunks).decode("utf-8")


def run_match(
    bot_dirs,
    seed=1,
    width=32,
    height=32,
    turns=300,
    extra_sets=None,
    bot_names=None,
    replay_path=None,
    log_dir=None,
    init_ms=3000,
    turn_ms=250,
    collect_telemetry=True,
):
    P = len(bot_dirs)
    if bot_names is None:
        bot_names = [os.path.basename(os.path.abspath(d)) for d in bot_dirs]
    cmd = [
        ENGINE_EXE,
        "-s", str(seed),
        "--players", str(P),
        "--width", str(width),
        "--height", str(height),
        "--turns", str(turns),
        "--names", ",".join(bot_names),
    ]
    for kv in (extra_sets or []):
        cmd.extend(["--set", kv])
    actual_replay = replay_path
    tmp_replay = False
    if collect_telemetry and not actual_replay:
        os.makedirs(os.path.join(ROOT, "_tmp_replays"), exist_ok=True)
        actual_replay = os.path.join(ROOT, "_tmp_replays", f"r_{os.getpid()}_{threading.get_ident()}_{seed}.json")
        tmp_replay = True
    if actual_replay:
        cmd.extend(["--replay", actual_replay])

    eng = subprocess.Popen(
        cmd,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        bufsize=0,
    )
    bots = []
    try:
        for i, bdir in enumerate(bot_dirs):
            lp = os.path.join(log_dir, f"p{i}_{bot_names[i]}.stderr.log") if log_dir else None
            bots.append(BotRunner(i, bot_names[i], bdir, lp))

        # Read INIT blocks from engine
        init_payloads = {}
        while True:
            hdr = eng.stdout.readline().decode("utf-8")
            if not hdr:
                raise RuntimeError("Engine terminated prematurely during INIT")
            hdr = hdr.strip()
            if hdr == "INIT_DONE":
                break
            if hdr.startswith("INIT_PLAYER "):
                _, pid_s, n_s = hdr.split()
                pid, nbytes = int(pid_s), int(n_s)
                init_payloads[pid] = read_exact(eng.stdout, nbytes)

        # Send INIT to bots in parallel and wait for READY
        init_status = [None] * P
        def do_init(p):
            try:
                t0 = time.perf_counter()
                bots[p].send(init_payloads[p])
                line, err = bots[p].read_ready(init_ms)
                if err:
                    init_status[p] = f"FAIL {err}"
                else:
                    init_status[p] = f"MS {int((time.perf_counter() - t0)*1000)}"
            except Exception as e:
                init_status[p] = f"FAIL init error: {e}"

        threads = [threading.Thread(target=do_init, args=(p,)) for p in range(P)]
        for th in threads: th.start()
        for th in threads: th.join()

        for p in range(P):
            eng.stdin.write((init_status[p] + "\n").encode("utf-8"))
        eng.stdin.flush()

        # Telemetry accumulators from frames
        warnings_count = [0] * P
        warning_samples = [[] for _ in range(P)]
        warning_cats = [defaultdict(int) for _ in range(P)]
        bad_stdout_lines = [0] * P
        total_rover_turns = [0] * P
        idle_rover_turns = [0] * P
        move_commands = [0] * P

        # Main loop
        result = None
        while True:
            hdr = eng.stdout.readline().decode("utf-8")
            if not hdr:
                raise RuntimeError("Engine terminated prematurely in main loop")
            hdr = hdr.strip()
            if hdr.startswith("RESULT "):
                result = json.loads(hdr[len("RESULT "):])
                break
            if not hdr.startswith("TURN "):
                continue
            turn_num = int(hdr.split()[1])
            frames = {}
            while True:
                fh = eng.stdout.readline().decode("utf-8").strip()
                if fh == "FRAMES_DONE":
                    break
                if fh.startswith("FRAME "):
                    _, pid_s, n_s = fh.split()
                    pid, nbytes = int(pid_s), int(n_s)
                    frames[pid] = read_exact(eng.stdout, nbytes)

            # Parse warnings & rover count from frames for telemetry
            if collect_telemetry:
                for p, fr in frames.items():
                    lines = fr.splitlines()
                    idx = 0
                    while idx < len(lines):
                        ln = lines[idx]
                        if ln.startswith("ROVERS "):
                            rc = int(ln.split()[1])
                            my_cnt = 0
                            for j in range(idx + 1, idx + 1 + rc):
                                if int(lines[j].split()[1]) == p:
                                    my_cnt += 1
                            total_rover_turns[p] += my_cnt
                            idx += 1 + rc
                            continue
                        if ln.startswith("WARNINGS "):
                            wc = int(ln.split()[1])
                            warnings_count[p] += wc
                            for j in range(idx + 1, idx + 1 + wc):
                                wtxt = lines[j]
                                if len(warning_samples[p]) < 8:
                                    warning_samples[p].append(f"t{turn_num}:{wtxt}")
                                if "stuck in oil" in wtxt: warning_cats[p]["oil_stuck"] += 1
                                elif "blocked by rock" in wtxt: warning_cats[p]["rock_blocked"] += 1
                                elif "portal exit is blocked" in wtxt: warning_cats[p]["portal_blocked"] += 1
                                elif "vault tile is occupied" in wtxt: warning_cats[p]["spawn_blocked"] += 1
                                elif "cargo full" in wtxt: warning_cats[p]["cargo_full"] += 1
                                elif "no ore here" in wtxt: warning_cats[p]["no_ore"] += 1
                                elif "target not found" in wtxt or "out of range" in wtxt: warning_cats[p]["bad_target"] += 1
                                else: warning_cats[p]["other"] += 1
                            idx += 1 + wc
                            continue
                        idx += 1

            # Dispatch frames concurrently to alive bots
            responses = {}
            def do_turn(p):
                try:
                    t0 = time.perf_counter()
                    bots[p].send(frames[p])
                    body, ms, status, bads = bots[p].read_turn_answer(turn_num, turn_ms, t0)
                    bad_stdout_lines[p] += len(bads)
                    if status == "OK":
                        responses[p] = f"OK {ms} {body}"
                        if collect_telemetry:
                            acted_rids = set()
                            for seg in body.split(";"):
                                seg = seg.strip()
                                if not seg: continue
                                sp = seg.split()
                                if sp[0] in ("M", "X", "A", "T", "R") and len(sp) >= 2:
                                    acted_rids.add(sp[1])
                                    if sp[0] == "M": move_commands[p] += 1
                            # approximate idle from last frame rover count delta
                    elif status == "TIMEOUT":
                        responses[p] = f"TIMEOUT {ms}"
                    else:
                        responses[p] = status
                except Exception as e:
                    responses[p] = f"ELIM pipe error: {e}"

            ths = [threading.Thread(target=do_turn, args=(p,)) for p in sorted(frames.keys())]
            for th in ths: th.start()
            for th in ths: th.join()

            for p in sorted(frames.keys()):
                eng.stdin.write((responses[p] + "\n").encode("utf-8"))
            eng.stdin.flush()

        eng.wait(timeout=5)
        result["telemetry"] = []
        for p in range(P):
            result["telemetry"].append({
                "warnings": warnings_count[p],
                "warning_cats": dict(warning_cats[p]),
                "warning_samples": warning_samples[p],
                "bad_stdout_lines": bad_stdout_lines[p],
                "total_rover_turns": total_rover_turns[p],
                "move_commands": move_commands[p],
            })

        if collect_telemetry and actual_replay and os.path.exists(actual_replay):
            with open(actual_replay, "r", encoding="utf-8") as rf:
                rep = json.load(rf)
            warps = [0] * P
            mines_hit = [0] * P
            turret_hits = [0] * P
            cargo_lost_combat = [0] * P
            acted_turns = [0] * P
            rover_owner = {}
            prev_rovers = {}
            for tr in rep.get("turns", []):
                cur_rovers = {rv[0]: rv for rv in tr["rovers"]}
                for rid, rv in cur_rovers.items():
                    rover_owner[rid] = rv[1]
                for ev in tr.get("events", []):
                    kind = ev[0]
                    if kind == "warp":
                        own = rover_owner.get(ev[1])
                        if own is not None: warps[own] += 1
                    elif kind == "haz":
                        own = rover_owner.get(ev[1])
                        if own is not None: mines_hit[own] += 1
                    elif kind == "turret":
                        own = rover_owner.get(ev[2])
                        if own is not None: turret_hits[own] += 1
                    elif kind == "die" and ev[2] == "combat":
                        rv = prev_rovers.get(ev[1])
                        if rv is not None:
                            cargo_lost_combat[rv[1]] += rv[5]
                prev_rovers = cur_rovers
            for p in range(P):
                result["telemetry"][p]["warps"] = warps[p]
                result["telemetry"][p]["mines_hit"] = mines_hit[p]
                result["telemetry"][p]["turret_hits"] = turret_hits[p]
                result["telemetry"][p]["cargo_lost_combat"] = cargo_lost_combat[p]

        return result
    finally:
        for b in bots:
            b.close()
        try:
            eng.kill()
            eng.wait(timeout=1)
        except Exception:
            pass
        if tmp_replay and actual_replay and os.path.exists(actual_replay):
            try:
                os.remove(actual_replay)
            except Exception:
                pass


def run_benchmark(bot_a, bot_b, maps_subset=None, extra_seeds=None, jobs=4, csv_out=None, label_a=None, label_b=None):
    name_a = label_a or os.path.basename(os.path.abspath(bot_a))
    name_b = label_b or os.path.basename(os.path.abspath(bot_b))
    maps = maps_subset if maps_subset is not None else load_maps()
    tasks = []
    for m in maps:
        tasks.append((m["id"], m["seed"], m["width"], m["height"], 0))
        tasks.append((m["id"], m["seed"], m["width"], m["height"], 1))
    for s in (extra_seeds or []):
        tasks.append((f"s{s}", s, 32, 32, 0))
        tasks.append((f"s{s}", s, 32, 32, 1))

    rows = []
    def worker(task):
        mid, seed, w, h, seat_a = task
        dirs = [bot_a, bot_b] if seat_a == 0 else [bot_b, bot_a]
        names = [name_a, name_b] if seat_a == 0 else [name_b, name_a]
        res = run_match(dirs, seed=seed, width=w, height=h, bot_names=names, collect_telemetry=True)
        pa = res["players"][seat_a]
        pb = res["players"][1 - seat_a]
        ta = res["telemetry"][seat_a]
        tb = res["telemetry"][1 - seat_a]
        outcome = "WIN" if res["winner"] == seat_a else ("LOSS" if res["winner"] == (1 - seat_a) else "DRAW")
        return {
            "map_id": mid, "seed": seed, "width": w, "height": h, "seat_a": seat_a,
            "turns_played": res["turns_played"], "outcome": outcome,
            "score_a": pa["score"], "score_b": pb["score"], "score_diff": pa["score"] - pb["score"],
            "mined_a": pa["mined"], "mined_b": pb["mined"],
            "deposited_a": pa["deposited"], "deposited_b": pb["deposited"],
            "raided_a": pa["raided"], "raided_b": pb["raided"],
            "picked_a": pa["picked"], "picked_b": pb["picked"],
            "transferred_a": pa["transferred"], "transferred_b": pb["transferred"],
            "kills_a": pa["kills"], "kills_b": pb["kills"],
            "lost_a": pa["lost"], "lost_b": pb["lost"],
            "rovers_a": pa["rovers"], "rovers_b": pb["rovers"],
            "spawned_a": pa["spawned"], "spawned_b": pb["spawned"],
            "scans_a": pa["scans"], "scans_b": pb["scans"],
            "levels_a": "/".join(map(str, pa["levels"])),
            "levels_b": "/".join(map(str, pb["levels"])),
            "classes_a": "/".join(map(str, pa["spawned_by_class"])),
            "classes_b": "/".join(map(str, pb["spawned_by_class"])),
            "avg_ms_a": pa["avg_ms"], "max_ms_a": pa["max_ms"],
            "timeouts_a": pa["timeouts"], "elim_a": pa["eliminated"], "reason_a": pa["reason"],
            "avg_ms_b": pb["avg_ms"], "max_ms_b": pb["max_ms"],
            "timeouts_b": pb["timeouts"], "elim_b": pb["eliminated"],
            "warnings_a": ta["warnings"], "warps_a": ta.get("warps", 0),
            "mines_hit_a": ta.get("mines_hit", 0), "cargo_lost_a": ta.get("cargo_lost_combat", 0),
            "warning_cats_a": json.dumps(ta["warning_cats"]),
        }

    with concurrent.futures.ThreadPoolExecutor(max_workers=jobs) as ex:
        for r in ex.map(worker, tasks):
            rows.append(r)

    if csv_out:
        os.makedirs(os.path.dirname(csv_out), exist_ok=True)
        with open(csv_out, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
            w.writeheader()
            w.writerows(rows)

    n = len(rows)
    wins = sum(1 for r in rows if r["outcome"] == "WIN")
    losses = sum(1 for r in rows if r["outcome"] == "LOSS")
    draws = sum(1 for r in rows if r["outcome"] == "DRAW")
    p0_wins = sum(1 for r in rows if r["seat_a"] == 0 and r["outcome"] == "WIN")
    p1_wins = sum(1 for r in rows if r["seat_a"] == 1 and r["outcome"] == "WIN")
    avg_sa = sum(r["score_a"] for r in rows) / n
    avg_sb = sum(r["score_b"] for r in rows) / n
    avg_diff = sum(r["score_diff"] for r in rows) / n
    avg_mined = sum(r["mined_a"] for r in rows) / n
    avg_dep = sum(r["deposited_a"] for r in rows) / n
    avg_xfer = sum(r["transferred_a"] for r in rows) / n
    avg_kills = sum(r["kills_a"] for r in rows) / n
    avg_lost = sum(r["lost_a"] for r in rows) / n
    avg_warps = sum(r["warps_a"] for r in rows) / n
    avg_mines = sum(r["mines_hit_a"] for r in rows) / n
    avg_warn = sum(r["warnings_a"] for r in rows) / n
    max_ms = max(r["max_ms_a"] for r in rows)
    timeouts = sum(r["timeouts_a"] for r in rows)
    elims = sum(1 for r in rows if r["elim_a"])
    summary = {
        "matchup": f"{name_a} vs {name_b}",
        "games": n, "wins": wins, "losses": losses, "draws": draws,
        "win_rate": round(wins / n * 100.0, 2),
        "p0_wins": p0_wins, "p1_wins": p1_wins,
        "avg_score_a": round(avg_sa, 1), "avg_score_b": round(avg_sb, 1),
        "avg_diff": round(avg_diff, 1),
        "avg_mined_a": round(avg_mined, 1), "avg_deposited_a": round(avg_dep, 1),
        "avg_xfer_a": round(avg_xfer, 1),
        "avg_kills_a": round(avg_kills, 2), "avg_lost_a": round(avg_lost, 2),
        "avg_warps_a": round(avg_warps, 2), "avg_mines_hit_a": round(avg_mines, 2),
        "avg_warnings_a": round(avg_warn, 2),
        "max_ms_a": max_ms, "timeouts_a": timeouts, "elims_a": elims,
    }
    return summary, rows


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("bot_a")
    ap.add_argument("bot_b")
    ap.add_argument("--jobs", type=int, default=4)
    ap.add_argument("--extra-seeds", type=int, default=0)
    ap.add_argument("--csv", default=None)
    args = ap.parse_args()
    extra = list(range(1001, 1001 + args.extra_seeds))
    s, _ = run_benchmark(args.bot_a, args.bot_b, extra_seeds=extra, jobs=args.jobs, csv_out=args.csv)
    print(json.dumps(s, indent=2))
