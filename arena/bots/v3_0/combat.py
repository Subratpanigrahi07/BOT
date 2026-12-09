"""Tactical combat solver, threat mapping, and squad targeting."""
from __future__ import annotations
import math
from map_intel import MapIntel


def class_stat(cfg: dict, cls: str, key: str) -> int:
    if cls == "STANDARD":
        return 100 if key in ("hp", "cargo", "mine", "attack") else 0
    return cfg.get(f"{cls.lower()}_{key}", 0)


def class_cost(cfg: dict, cls: str) -> int:
    return cfg["spawn_cost"] if cls == "STANDARD" else cfg[f"{cls.lower()}_cost"]


def rover_atk(cfg: dict, levels: dict, cls: str) -> int:
    return max(0, (cfg["base_attack"] + cfg["up_attack"] * levels["WEAPON"]) * class_stat(cfg, cls, "attack") // 100)


def rover_max_hp(cfg: dict, levels: dict, cls: str) -> int:
    return max(1, (cfg["base_hp"] + cfg["up_hp"] * levels["ARMOR"]) * class_stat(cfg, cls, "hp") // 100)


def rover_cargo_cap(cfg: dict, levels: dict, cls: str) -> int:
    return max(1, (cfg["base_cargo"] + cfg["up_cargo"] * levels["CARGO"]) * class_stat(cfg, cls, "cargo") // 100)


def rover_mine_rate(cfg: dict, levels: dict, cls: str) -> int:
    return max(0, (cfg["base_mine"] + cfg["up_mine"] * levels["DRILL"]) * class_stat(cfg, cls, "mine") // 100)


def build_threat_maps(
    intel: MapIntel,
    players: dict,
    enemies: list[dict],
) -> tuple[list[int], list[float]]:
    """
    Returns:
      adj_threat[idx]: guaranteed damage from enemies currently within attack_range.
      risk_cost[idx]: soft navigation penalty from enemy attack envelopes + enemy vault turrets.
    """
    W, H, N = intel.W, intel.H, intel.N
    cfg = intel.cfg
    ar = cfg.get("attack_range", 1)
    tr = cfg.get("turret_range", 2)
    tdmg = cfg.get("turret_damage", 10)

    adj_threat = [0] * N
    risk_cost = [0.0] * N

    for e in enemies:
        eatk = rover_atk(cfg, players[e["owner"]]["levels"], e["cls"])
        if eatk <= 0:
            continue
        ex, ey = e["x"], e["y"]
        r_ext = ar + 2
        for dy in range(-r_ext, r_ext + 1):
            ny = ey + dy
            if not (0 <= ny < H):
                continue
            for dx in range(-r_ext, r_ext + 1):
                nx = ex + dx
                if not (0 <= nx < W):
                    continue
                d = abs(dx) + abs(dy)
                idx = ny * W + nx
                if d <= ar:
                    adj_threat[idx] += eatk
                    risk_cost[idx] += 4.0 + eatk * 0.15
                elif d == ar + 1:
                    risk_cost[idx] += 1.6 + eatk * 0.08
                elif d == ar + 2:
                    risk_cost[idx] += 0.4

    for p, (vx, vy) in intel.vaults.items():
        if p == intel.me or not players[p]["alive"]:
            continue
        for dy in range(-tr - 1, tr + 2):
            ny = vy + dy
            if not (0 <= ny < H):
                continue
            for dx in range(-tr - 1, tr + 2):
                nx = vx + dx
                if not (0 <= nx < W):
                    continue
                d = abs(dx) + abs(dy)
                idx = ny * W + nx
                if d <= tr:
                    risk_cost[idx] += 10.0 + tdmg * 0.25
                elif d == tr + 1:
                    risk_cost[idx] += 1.5

    return adj_threat, risk_cost


def enemy_kill_value(cfg: dict, players: dict, e: dict, home: tuple[int, int]) -> float:
    cost = class_cost(cfg, e["cls"])
    bounty = cost * cfg.get("bounty_pct", 60) / 100.0
    cargo_val = e["cargo"] * 0.75
    rate = rover_mine_rate(cfg, players[e["owner"]]["levels"], e["cls"])
    d_home = abs(e["x"] - home[0]) + abs(e["y"] - home[1])
    threat_bonus = 25.0 if d_home <= 8 else (10.0 if e["cls"] == "STANDARD" else 5.0)
    return bounty + cargo_val + rate * 1.2 + threat_bonus


def solve_adjacent_combat(
    intel: MapIntel,
    players: dict,
    my_rovers: list[dict],
    enemies: list[dict],
    adj_threat: list[int],
    pending_armor_heal: bool = False,
) -> tuple[dict[int, int], set[int]]:
    """
    Decides Step-2 adjacent attacks `A <rid> <target_id>`.
    Returns:
      attacks: rid -> target_enemy_id
      doomed_rids: set of friendly rovers taking lethal adj damage this turn
    """
    W = intel.W
    cfg = intel.cfg
    ar = cfg.get("attack_range", 1)
    my_lvls = players[intel.me]["levels"]
    attacks: dict[int, int] = {}
    if not enemies or not my_rovers:
        return attacks, set()

    # Effective HP if ARMOR upgrade is queued this turn (Step 1 heals before Step 2)
    def eff_hp(r: dict) -> int:
        hp = r["hp"]
        if pending_armor_heal:
            hp += cfg["up_hp"] * class_stat(cfg, r["cls"], "hp") // 100
        return hp

    doomed_rids: set[int] = set()
    for r in my_rovers:
        pos = r["y"] * W + r["x"]
        if adj_threat[pos] >= eff_hp(r):
            doomed_rids.add(r["id"])

    # Map adjacency
    adj_enemies_of: dict[int, list[dict]] = {}
    adj_friends_of: dict[int, list[dict]] = {}
    for r in my_rovers:
        rx, ry = r["x"], r["y"]
        lst = [e for e in enemies if abs(e["x"] - rx) + abs(e["y"] - ry) <= ar]
        if lst:
            adj_enemies_of[r["id"]] = lst
    for e in enemies:
        ex, ey = e["x"], e["y"]
        lst = [r for r in my_rovers if abs(r["x"] - ex) + abs(r["y"] - ey) <= ar and rover_atk(cfg, my_lvls, r["cls"]) > 0]
        if lst:
            adj_friends_of[e["id"]] = lst

    used_rids: set[int] = set()
    dmg_on_enemy: dict[int, int] = {e["id"]: 0 for e in enemies}

    # Phase 1: Minimum-attacker focus fire for guaranteed kills (highest value first)
    kill_cands = []
    for e in enemies:
        hitters = adj_friends_of.get(e["id"], [])
        if not hitters:
            continue
        tot_atk = sum(rover_atk(cfg, my_lvls, r["cls"]) for r in hitters)
        if tot_atk >= e["hp"]:
            val = enemy_kill_value(cfg, players, e, intel.home)
            kill_cands.append((val, e, hitters))
    kill_cands.sort(key=lambda z: z[0], reverse=True)

    for _, e, hitters in kill_cands:
        avail = [r for r in hitters if r["id"] not in used_rids]
        need = e["hp"] - dmg_on_enemy[e["id"]]
        if need <= 0:
            continue
        if sum(rover_atk(cfg, my_lvls, r["cls"]) for r in avail) < need:
            continue
        # Prefer spending doomed rovers, Standards, low-cargo rovers first
        avail.sort(
            key=lambda r: (
                r["id"] in doomed_rids,
                r["cls"] == "STANDARD",
                rover_atk(cfg, my_lvls, r["cls"]),
                -r["cargo"],
            ),
            reverse=True,
        )
        chosen = []
        acc = 0
        for r in avail:
            chosen.append(r)
            acc += rover_atk(cfg, my_lvls, r["cls"])
            if acc >= need:
                break
        if acc >= need:
            for r in chosen:
                attacks[r["id"]] = e["id"]
                used_rids.add(r["id"])
                dmg_on_enemy[e["id"]] += rover_atk(cfg, my_lvls, r["cls"])

    # Phase 2: Doomed rovers MUST attack before dying in Step 2!
    for r in my_rovers:
        rid = r["id"]
        if rid in used_rids or rid not in doomed_rids:
            continue
        cands = adj_enemies_of.get(rid, [])
        if not cands or rover_atk(cfg, my_lvls, r["cls"]) <= 0:
            continue
        # Hit enemy closest to dying or highest value
        best_e = max(
            cands,
            key=lambda e: (
                (e["hp"] - dmg_on_enemy[e["id"]] <= rover_atk(cfg, my_lvls, r["cls"])),
                enemy_kill_value(cfg, players, e, intel.home) / max(1, e["hp"] - dmg_on_enemy[e["id"]]),
            ),
        )
        attacks[rid] = best_e["id"]
        used_rids.add(rid)
        dmg_on_enemy[best_e["id"]] += rover_atk(cfg, my_lvls, r["cls"])

    # Phase 3: Non-doomed rovers already adjacent to surviving enemies — duel vs disengage evaluation
    for r in sorted(my_rovers, key=lambda x: (x["cls"] == "STANDARD", x["hp"], -x["cargo"]), reverse=True):
        rid = r["id"]
        if rid in used_rids:
            continue
        cands = adj_enemies_of.get(rid, [])
        if not cands:
            continue
        my_atk = rover_atk(cfg, my_lvls, r["cls"])
        if my_atk <= 0:
            continue
        # Only look at enemies still alive after Phase 1 & 2
        alive_cands = [e for e in cands if e["hp"] - dmg_on_enemy[e["id"]] > 0]
        if not alive_cands:
            continue

        cap = rover_cargo_cap(cfg, my_lvls, r["cls"])
        cargo_ratio = r["cargo"] / max(1, cap)
        # Pick best target
        tgt = max(
            alive_cands,
            key=lambda e: enemy_kill_value(cfg, players, e, intel.home) / max(1, e["hp"] - dmg_on_enemy[e["id"]]),
        )
        rem_e_hp = tgt["hp"] - dmg_on_enemy[tgt["id"]]
        eatk = rover_atk(cfg, players[tgt["owner"]]["levels"], tgt["cls"])
        my_hp = eff_hp(r)
        pos = r["y"] * W + r["x"]
        in_dmg = max(1, adj_threat[pos])

        # How many turns to kill tgt vs die to adjacent threat?
        my_ttk = math.ceil(rem_e_hp / my_atk)
        # Count nearby friendly combat allies within 2 tiles that can join next turn
        allies_near = sum(
            rover_atk(cfg, my_lvls, a["cls"])
            for a in my_rovers
            if a["id"] != rid and abs(a["x"] - tgt["x"]) + abs(a["y"] - tgt["y"]) <= 2
        )
        eff_ttk = math.ceil(rem_e_hp / max(1, my_atk + allies_near // 2))
        my_surv_turns = math.ceil(my_hp / in_dmg)

        # Should we stand & fight or retreat?
        if r["cls"] == "STANDARD":
            # Standards fight if favorable or can finish soon or enemy is carrying cargo,
            # unless heavily outnumbered & carrying big cargo
            if cargo_ratio >= 0.70 and my_surv_turns <= 2 and eff_ttk > 1:
                continue  # disengage home with cargo
            if eff_ttk <= my_surv_turns + 1 or tgt["cargo"] >= 35 or tgt["hp"] <= 40:
                attacks[rid] = tgt["id"]
                used_rids.add(rid)
                dmg_on_enemy[tgt["id"]] += my_atk
        else:
            # Miner / Carrier / Scout: fight if we win the duel cleanly (e.g., vs Scout/low-HP)
            # or have very low cargo and are faster to kill them than they kill us
            if r["cargo"] >= 35 or (eatk >= 20 and my_hp <= 60):
                continue  # disengage & run!
            if my_ttk < my_surv_turns or (eff_ttk == 1 and my_surv_turns >= 2):
                attacks[rid] = tgt["id"]
                used_rids.add(rid)
                dmg_on_enemy[tgt["id"]] += my_atk

    return attacks, doomed_rids
