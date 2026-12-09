"""Economic valuation, ROI-driven upgrades/spawning, and Miner-Carrier logistics."""
from __future__ import annotations
import math
from combat import class_cost, class_stat, rover_atk, rover_cargo_cap, rover_max_hp, rover_mine_rate
from map_intel import MINE, OIL, ROCK, MapIntel
from nav import INF


def evaluate_ore_targets(
    intel: MapIntel,
    r: dict,
    levels: dict,
    dist_from_r: list[float],
    home_dist: list[float],
    risk_cost: list[float],
    reserved_targets: set[int],
    rem_turns: int,
    active_ore: list[int],
    active_coins: list[int],
    allow_oil: bool = True,
) -> tuple[int, float] | None:
    """Fast active-cell ore & coin target valuation (banked ore per turn)."""
    W = intel.W
    cap = rover_cargo_cap(intel.cfg, levels, r["cls"])
    room = cap - r["cargo"]
    rate = rover_mine_rate(intel.cfg, levels, r["cls"])
    if room <= 0 or rate <= 0:
        return None

    ore = intel.ore
    ore_prior = intel.ore_prior
    coins = intel.coins
    tile = intel.tile
    eff = intel.inferred_tile
    seen_at = intel.seen_at
    enemy_touched = intel.enemy_touched
    is_miner = r["cls"] == "MINER"
    pos = r["y"] * W + r["x"]
    cur_seen = seen_at[pos] if seen_at[pos] >= 0 else 0

    best_idx = -1
    best_score = -1.0

    for idx in active_coins:
        if idx in reserved_targets:
            continue
        d_to = dist_from_r[idx]
        if d_to >= INF * 0.5:
            continue
        d_back = home_dist[idx]
        if d_back >= INF * 0.5 or d_to + d_back + 1.5 > rem_turns:
            continue
        load = min(coins[idx], room)
        if load <= 0:
            continue
        score = (load * 1.40) / max(1.0, d_to + 0.85 * d_back) - risk_cost[idx] * 0.55
        if score > best_score:
            best_score = score
            best_idx = idx

    for idx in active_ore:
        if idx in reserved_targets:
            continue
        d_to = dist_from_r[idx]
        if d_to >= INF * 0.5:
            continue
        t = tile[idx] if tile[idx] != 0 else eff[idx]
        if not allow_oil and t == OIL:
            continue

        o_amt = ore[idx]
        inferred = False
        if o_amt <= 0:
            o_amt = ore_prior[idx]
            inferred = o_amt > 0
        if o_amt <= 0:
            continue

        d_back = home_dist[idx]
        if d_back >= INF * 0.5:
            continue

        oil_pen = 1.0 if (t == OIL and idx != pos) else 0.0
        if d_to + oil_pen + 1.0 + d_back + 1.5 > rem_turns:
            continue

        max_mine_turns = max(1, int(rem_turns - d_to - oil_pen - d_back - 1.5))
        load = min(o_amt, room, max_mine_turns * rate)
        if load <= 0:
            continue
        mine_turns = math.ceil(load / rate)
        total_turns = max(1.0, d_to + mine_turns + 0.82 * d_back)
        score = load / total_turns

        if is_miner:
            score *= 1.12
        if inferred:
            score *= 0.72
        else:
            age = seen_at[idx]
            if age >= 0 and cur_seen - age > 30:
                score *= max(0.50, 1.0 - (cur_seen - age - 30) / 200.0)
        if enemy_touched[idx] >= 0:
            score *= 0.78

        score -= risk_cost[idx] * (0.45 + 0.01 * r["cargo"])
        if score > best_score:
            best_score = score
            best_idx = idx

    if best_idx < 0 or best_score <= 0.0:
        return None
    return best_idx, best_score


def choose_team_orders(
    intel: MapIntel,
    players: dict,
    my_rovers: list[dict],
    enemies: list[dict],
    opp_model,
    turn: int,
    home_will_be_free: bool,
    avg_ore_dist: float,
    stagnant_count: int = 0,
    use_carriers: bool = True,
    max_carriers: int = 1,
    early_scout: bool = True,
    fleet_div: int = 27,
) -> tuple[str | None, str | None]:
    """
    Opponent-adaptive quantitative ROI controller for Upgrades and Spawns.
    """
    cfg = intel.cfg
    rem = intel.max_turns - turn
    bank = players[intel.me]["bank"]
    lvls = players[intel.me]["levels"]
    max_lvl = cfg.get("max_level", 3)
    max_rovers = cfg.get("max_rovers", 40)

    n_all = len(my_rovers)
    n_miners = sum(1 for r in my_rovers if r["cls"] == "MINER")
    n_stds = sum(1 for r in my_rovers if r["cls"] == "STANDARD")
    n_carriers = sum(1 for r in my_rovers if r["cls"] == "CARRIER")
    n_scouts = sum(1 for r in my_rovers if r["cls"] == "SCOUT")

    known_ore = intel.remaining_known_ore()
    eff_rem = max(0.0, rem - max(4.0, avg_ore_dist + 2.5))

    near_home_enemies = sum(1 for e in enemies if abs(e["x"] - intel.home[0]) + abs(e["y"] - intel.home[1]) <= 10)
    enemy_combat_seen = sum(1 for c in opp_model.seen_enemy_ids.values() if c == "STANDARD")
    rivals_alive = [p for p, info in players.items() if p != intel.me and info["alive"]]
    opp_wep = max((players[p]["levels"]["WEAPON"] for p in rivals_alive), default=0)
    opp_arm = max((players[p]["levels"]["ARMOR"] for p in rivals_alive), default=0)
    real_combat_threat = (
        near_home_enemies >= 2
        or enemy_combat_seen >= 3
        or opp_wep >= 1
        or opp_arm >= 1
        or opp_model.aggression >= 0.48
    )

    damaged_rovers = [r for r in my_rovers if r["hp"] < rover_max_hp(cfg, lvls, r["cls"]) * 0.72]
    threatened_damaged = sum(
        1 for r in damaged_rovers
        if any(
            abs(e["x"] - r["x"]) + abs(e["y"] - r["y"]) <= 2
            and rover_atk(cfg, players[e["owner"]]["levels"], e["cls"]) >= 15
            for e in enemies
        )
    )

    def up_cost(name: str) -> int:
        lv = lvls[name]
        if lv >= max_lvl:
            return 10**9
        return cfg.get(f"up_cost_{lv + 1}", cfg["up_cost_3"] * 2)

    # --- 1. Upgrade ROI ---
    best_up = None
    best_up_roi = 0.0

    # ARMOR: only buy when real combat threat / active damaged rovers vs real fighters exist!
    c_arm = up_cost("ARMOR")
    if lvls["ARMOR"] < max_lvl and bank >= c_arm and rem > 24 and (real_combat_threat or threatened_damaged >= 2):
        heal_value = sum(
            min(rover_max_hp(cfg, lvls, r["cls"]) - r["hp"] + 20, cfg["up_hp"] * class_stat(cfg, r["cls"], "hp") // 100)
            for r in my_rovers
            if any(abs(e["x"] - r["x"]) + abs(e["y"] - r["y"]) <= 3 and rover_atk(cfg, players[e["owner"]]["levels"], e["cls"]) >= 15 for e in enemies)
        )
        combat_bodies = n_stds + 0.45 * n_miners + 0.35 * n_carriers
        armor_score = heal_value * 2.4 + combat_bodies * (34.0 if real_combat_threat else 8.0) * min(1.0, rem / 110.0) - c_arm
        if threatened_damaged >= 2 or near_home_enemies >= 2 or (enemy_combat_seen >= 4 and lvls["ARMOR"] == 0):
            armor_score += 150.0
        if real_combat_threat and n_stds >= 3 and opp_arm > lvls["ARMOR"]:
            armor_score += 95.0
        if armor_score > best_up_roi:
            best_up_roi = armor_score
            best_up = ("ARMOR", c_arm)

    # DRILL: top economic multiplier
    c_drl = up_cost("DRILL")
    if lvls["DRILL"] < max_lvl and bank >= c_drl and eff_rem > 18:
        if not (threatened_damaged >= 2 and lvls["ARMOR"] == 0 and real_combat_threat):
            duty = 0.44 if n_carriers == 0 else 0.56
            delta_fleet_mine = (
                n_miners * (cfg["up_mine"] * class_stat(cfg, "MINER", "mine") / 100.0)
                + n_stds * (cfg["up_mine"] * class_stat(cfg, "STANDARD", "mine") / 100.0)
                + n_scouts * (cfg["up_mine"] * class_stat(cfg, "SCOUT", "mine") / 100.0)
            )
            projected_extra_miners = min(5.0, max(0.0, (eff_rem - 35) / 25.0))
            delta_fleet_mine += projected_extra_miners * (cfg["up_mine"] * 2.0) * 0.55
            expected_gain = min(known_ore * 0.65 + 2200.0, delta_fleet_mine * duty * eff_rem)
            drill_roi = expected_gain - c_drl * 1.10
            if drill_roi > best_up_roi:
                best_up_roi = drill_roi
                best_up = ("DRILL", c_drl)

    # SENSOR lv1: buy ONLY AFTER DRILL >= 1 and fleet >= 6 (don't stall early Miner ramp!)
    c_sen = up_cost("SENSOR")
    if lvls["SENSOR"] == 0 and lvls["DRILL"] >= 1 and bank >= c_sen and rem > 75 and n_all >= 6:
        hazard_pct = cfg.get("hazard_pct", 4)
        sensor_roi = (hazard_pct * 30.0 + 75.0) * min(1.0, rem / 160.0) - c_sen
        if sensor_roi > best_up_roi:
            best_up_roi = sensor_roi
            best_up = ("SENSOR", c_sen)

    # CARGO: high ROI once DRILL >= 2 (or DRILL >= 1 and avg_ore_dist >= 9) and >= 5 miners/carriers
    c_crg = up_cost("CARGO")
    if lvls["CARGO"] < max_lvl and lvls["DRILL"] >= 1 and bank >= c_crg and eff_rem > 42 and (n_miners + n_carriers) >= 5:
        if lvls["DRILL"] >= 2 or avg_ore_dist >= 9.5:
            trip_save = (n_miners * 20.0 + n_carriers * 50.0) * (avg_ore_dist / 7.5) * min(1.0, eff_rem / 120.0)
            cargo_roi = trip_save - c_crg * 1.15
            if cargo_roi > best_up_roi:
                best_up_roi = cargo_roi
                best_up = ("CARGO", c_crg)

    # WEAPON: only if we actively have combat Standards AND real combat threat
    c_wep = up_cost("WEAPON")
    if lvls["WEAPON"] < max_lvl and bank >= c_wep and rem > 35 and n_stds >= 3 and real_combat_threat:
        wep_roi = (n_stds * 62.0 + n_miners * 8.0) * (0.5 + 0.7 * opp_model.aggression) * min(1.0, rem / 100.0) - c_wep
        if opp_wep > lvls["WEAPON"] or opp_arm > lvls["WEAPON"]:
            wep_roi += 85.0
        if wep_roi > best_up_roi:
            best_up_roi = wep_roi
            best_up = ("WEAPON", c_wep)

    # --- 2. Spawn ROI (scaled by open map passability & congestion!) ---
    seen_cnt = sum(1 for s in intel.ever_seen if s)
    rock_cnt = sum(1 for t in intel.tile if t == ROCK)
    rock_frac = (rock_cnt / seen_cnt) if seen_cnt >= 40 else 0.22
    open_area = intel.N * max(0.35, 1.0 - rock_frac)
    target_fleet = min(max_rovers, max(12, int(open_area / max(18.0, fleet_div * (1.0 - 0.15 * min(1.0, rock_frac))))))
    if known_ore < 500 and turn > 70:
        target_fleet = min(target_fleet, max(8, n_all + 2))
    # Congestion throttle: don't dump ore into bodies if corridors are jammed!
    if stagnant_count >= 4 and turn > 50 and not real_combat_threat:
        target_fleet = min(target_fleet, n_all)

    best_spawn = None
    best_spawn_roi = 0.0
    if home_will_be_free and n_all < target_fleet and rem > max(16, int(avg_ore_dist * 1.9 + 6)):
        c_sct = class_cost(cfg, "SCOUT")
        if early_scout and n_scouts == 0 and turn <= 40 and rem > 100 and bank >= c_sct:
            scout_roi = 185.0 - c_sct
            if scout_roi > best_spawn_roi:
                best_spawn_roi = scout_roi
                best_spawn = ("SCOUT", c_sct)

        c_min = class_cost(cfg, "MINER")
        if bank >= c_min and eff_rem > 10:
            m_rate = (cfg["base_mine"] + cfg["up_mine"] * lvls["DRILL"]) * class_stat(cfg, "MINER", "mine") / 100.0
            m_cap = (cfg["base_cargo"] + cfg["up_cargo"] * lvls["CARGO"]) * class_stat(cfg, "MINER", "cargo") / 100.0
            cycle = max(4.0, 2.0 * avg_ore_dist + math.ceil(m_cap / max(1.0, m_rate)))
            trips = eff_rem / cycle
            crowd = max(0.35, 1.0 - max(0, n_miners - 10) * 0.035)
            miner_roi = trips * m_cap * crowd - c_min * 1.05
            if miner_roi > best_spawn_roi:
                best_spawn_roi = miner_roi
                best_spawn = ("MINER", c_min)

        c_std = class_cost(cfg, "STANDARD")
        if bank >= c_std and rem > 22:
            if real_combat_threat:
                desired_std_ratio = 0.25 + 0.30 * opp_model.aggression
                if near_home_enemies >= 2:
                    desired_std_ratio = max(desired_std_ratio, 0.42)
                need_std = (n_stds / max(1, n_all)) < desired_std_ratio or near_home_enemies > n_stds
                std_val = (150.0 + 140.0 * opp_model.aggression + (90.0 if near_home_enemies >= 1 else 0.0)) * min(1.0, rem / 80.0)
            else:
                need_std = (n_miners >= 7 and n_stds < 1) or (n_miners >= 13 and n_stds < 2 and opp_model.style == "economic")
                std_val = 145.0 * min(1.0, rem / 100.0) if need_std else 0.0
            if need_std:
                std_roi = std_val - c_std
                if std_roi > best_spawn_roi:
                    best_spawn_roi = std_roi
                    best_spawn = ("STANDARD", c_std)

        c_car = class_cost(cfg, "CARRIER")
        # Carriers excel on dense-rock canyon corridors and very long supply routes
        eff_max_car = max_carriers + (2 if rock_frac >= 0.30 else (1 if avg_ore_dist >= 11.5 else 0))
        if (
            use_carriers
            and bank >= c_car
            and n_miners >= 4
            and n_carriers < eff_max_car
            and n_carriers * 3 < n_miners
            and (avg_ore_dist >= 9.0 or rock_frac >= 0.30)
            and eff_rem > 42
            and not real_combat_threat
        ):
            car_cap = (cfg["base_cargo"] + cfg["up_cargo"] * lvls["CARGO"]) * class_stat(cfg, "CARRIER", "cargo") / 100.0
            car_roi = (car_cap * (1.20 if rock_frac >= 0.33 else 1.12) * min(1.0, eff_rem / 90.0)) - c_car * 1.10
            if car_roi > best_spawn_roi:
                best_spawn_roi = car_roi
                best_spawn = ("CARRIER", c_car)

    chosen_up = None
    chosen_spawn = None
    if best_up and best_spawn:
        if bank >= best_up[1] + best_spawn[1]:
            chosen_up = best_up[0]
            chosen_spawn = best_spawn[0]
        elif best_up_roi > best_spawn_roi * 1.05:
            chosen_up = best_up[0]
        else:
            chosen_spawn = best_spawn[0]
    elif best_up:
        chosen_up = best_up[0]
    elif best_spawn:
        chosen_spawn = best_spawn[0]

    return chosen_up, chosen_spawn
