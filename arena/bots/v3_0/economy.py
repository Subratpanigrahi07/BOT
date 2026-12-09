"""Economic valuation, ROI-driven upgrades/spawning, and Miner-Carrier logistics."""
from __future__ import annotations
import math
from combat import class_cost, rover_cargo_cap, rover_max_hp, rover_mine_rate, rover_atk, class_stat
from map_intel import MapIntel, OIL, MINE, ROCK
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
    allow_oil: bool = True,
) -> tuple[int, float] | None:
    """
    Returns (best_cell_idx, score) maximizing expected banked ore per turn
    while respecting remaining turns, oil delay, risk, and enemy distance.
    """
    W, N = intel.W, intel.N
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

    best_idx = -1
    best_score = -1.0

    for idx in range(N):
        if idx in reserved_targets:
            continue
        d_to = dist_from_r[idx]
        if d_to >= INF * 0.5:
            continue
        t = tile[idx] if tile[idx] != 0 else eff[idx]
        if t == ROCK or tile[idx] == MINE:
            continue
        if not allow_oil and t == OIL:
            continue

        # Check coins first (0 mining turns!)
        c_amt = coins[idx]
        if c_amt > 0:
            d_back = home_dist[idx]
            if d_back >= INF * 0.5:
                continue
            # Must be able to reach coin AND get home in time
            if d_to + d_back + 0.5 > rem_turns:
                continue
            load = min(c_amt, room)
            total_turns = max(1.0, d_to + 0.85 * d_back)
            score = (load * 1.35) / total_turns - risk_cost[idx] * 0.6
            if score > best_score:
                best_score = score
                best_idx = idx

        # Check observed ore or symmetry-inferred prior ore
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
        # Time constraint: need at least d_to + 1 mine + d_back <= rem_turns
        # (Wait: if d_to == 0 and on ore, need 1 mine + d_back <= rem_turns)
        oil_pen = 1.0 if (t == OIL and idx != pos) else 0.0
        min_needed = d_to + oil_pen + 1.0 + d_back
        if min_needed > rem_turns:
            continue

        max_mine_turns = max(1, int(rem_turns - d_to - oil_pen - d_back))
        load = min(o_amt, room, max_mine_turns * rate)
        if load <= 0:
            continue
        mine_turns = math.ceil(load / rate)
        # Note: if ore is oil, stepping in costs +1 turn (already accounted in dist_from_r if oil enter=2!)
        total_turns = max(1.0, d_to + mine_turns + 0.82 * d_back)
        score = load / total_turns

        if is_miner:
            score *= 1.12
        if inferred:
            # Slightly discount unverified inferred ore vs directly confirmed ore
            score *= 0.72
        else:
            age = intel.seen_at[idx]
            if age >= 0:
                stale = max(0, (intel.seen_at[pos] if intel.seen_at[pos] >= 0 else 0) - age)
                if stale > 30:
                    score *= max(0.50, 1.0 - (stale - 30) / 200.0)
        if enemy_touched[idx] >= 0:
            score *= 0.78

        # Subtract risk proportional to carried cargo + rover value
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
) -> tuple[str | None, str | None]:
    """
    Decide (upgrade_cmd, spawn_cmd) using quantitative ROI over remaining turns,
    opponent posture, and map depletion.
    Returns e.g. ("DRILL", None) or (None, "MINER") or both if affordable.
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

    # Estimate remaining accessible ore and deposit cycle
    known_ore = intel.remaining_known_ore()
    eff_rem = max(0.0, rem - max(4.0, avg_ore_dist + 2.0))

    # Threat near home or center
    near_home_enemies = sum(1 for e in enemies if abs(e["x"] - intel.home[0]) + abs(e["y"] - intel.home[1]) <= 10)
    damaged_rovers = [r for r in my_rovers if r["hp"] < rover_max_hp(cfg, lvls, r["cls"]) * 0.72]
    threatened_damaged = sum(
        1 for r in damaged_rovers
        if any(abs(e["x"] - r["x"]) + abs(e["y"] - r["y"]) <= 2 for e in enemies)
    )

    def up_cost(name: str) -> int:
        lv = lvls[name]
        if lv >= max_lvl:
            return 10**9
        return cfg.get(f"up_cost_{lv + 1}", cfg["up_cost_3"] * 2)

    # --- 1. Evaluate Upgrades ---
    best_up = None
    best_up_roi = 0.0

    # Tactical instant-heal ARMOR check when multiple rovers are in danger
    c_arm = up_cost("ARMOR")
    if lvls["ARMOR"] < max_lvl and bank >= c_arm and rem > 20:
        heal_value = sum(
            min(rover_max_hp(cfg, lvls, r["cls"]) - r["hp"] + 20, cfg["up_hp"] * class_stat(cfg, r["cls"], "hp") // 100)
            for r in my_rovers
            if any(abs(e["x"] - r["x"]) + abs(e["y"] - r["y"]) <= 3 for e in enemies)
        )
        combat_bodies = n_stds + 0.5 * n_miners + 0.6 * n_carriers
        armor_score = heal_value * 2.2 + combat_bodies * (28.0 if opp_model.aggression >= 0.45 else 14.0) * min(1.0, rem / 120.0) - c_arm
        if threatened_damaged >= 2 or near_home_enemies >= 2:
            armor_score += 120.0
        if armor_score > best_up_roi:
            best_up_roi = armor_score
            best_up = ("ARMOR", c_arm)

    # DRILL upgrade ROI
    c_drl = up_cost("DRILL")
    if lvls["DRILL"] < max_lvl and bank >= c_drl and eff_rem > 15:
        # Weighted active mining duty (miners spend ~40% of turns clicking X, more with carriers)
        duty = 0.42 if n_carriers == 0 else 0.58
        delta_fleet_mine = (
            n_miners * (cfg["up_mine"] * class_stat(cfg, "MINER", "mine") / 100.0)
            + n_stds * (cfg["up_mine"] * class_stat(cfg, "STANDARD", "mine") / 100.0)
            + n_scouts * (cfg["up_mine"] * class_stat(cfg, "SCOUT", "mine") / 100.0)
        )
        # Future miners likely to spawn add future value if still early
        projected_extra_miners = min(4.0, max(0.0, (eff_rem - 40) / 30.0))
        delta_fleet_mine += projected_extra_miners * (cfg["up_mine"] * 2.0) * 0.5
        expected_gain = min(known_ore * 0.55 + 1500.0, delta_fleet_mine * duty * eff_rem)
        drill_roi = expected_gain - c_drl * 1.15
        if drill_roi > best_up_roi:
            best_up_roi = drill_roi
            best_up = ("DRILL", c_drl)

    # SENSOR lv1: prevents blind 60-HP mine hits across entire fleet + boosts vision!
    c_sen = up_cost("SENSOR")
    if lvls["SENSOR"] == 0 and bank >= c_sen and rem > 65 and n_all >= 4:
        hazard_pct = cfg.get("hazard_pct", 4)
        # Preventing ~3-4 mine hits saves 180-240 HP (~200-300 ore equivalent) + faster ore discovery
        sensor_roi = (hazard_pct * 32.0 + 95.0) * min(1.0, rem / 160.0) - c_sen
        if sensor_roi > best_up_roi:
            best_up_roi = sensor_roi
            best_up = ("SENSOR", c_sen)

    # CARGO upgrade: valuable once DRILL >= 1 and fleet travels far (>= 8 tiles) or has carriers
    c_crg = up_cost("CARGO")
    if lvls["CARGO"] < max_lvl and lvls["DRILL"] >= 1 and bank >= c_crg and eff_rem > 40 and (n_miners + n_carriers) >= 4:
        # Each level saves ~1 return trip per ~3 loads on Miners, ~33% trips on Carriers
        trip_save_gain = (n_miners * 18.0 + n_carriers * 45.0) * (avg_ore_dist / 8.0) * min(1.0, eff_rem / 120.0)
        cargo_roi = trip_save_gain - c_crg * 1.25
        if cargo_roi > best_up_roi:
            best_up_roi = cargo_roi
            best_up = ("CARGO", c_crg)

    # WEAPON upgrade: high value when fighting / contesting with Standards
    c_wep = up_cost("WEAPON")
    if lvls["WEAPON"] < max_lvl and bank >= c_wep and rem > 35 and (n_stds >= 3 or near_home_enemies >= 2):
        wep_roi = (n_stds * 55.0 + n_miners * 10.0) * (0.6 + 0.6 * opp_model.aggression) * min(1.0, rem / 110.0) - c_wep
        if wep_roi > best_up_roi:
            best_up_roi = wep_roi
            best_up = ("WEAPON", c_wep)

    # --- 2. Evaluate Spawn Options ---
    area = intel.W * intel.H
    # Target fleet size adapts to map size and remaining ore!
    base_cap = max(14, min(max_rovers, area // 42 + 2))
    if known_ore < 400 and turn > 60:
        base_cap = min(base_cap, max(8, n_all + 2))
    target_fleet = min(max_rovers, base_cap)

    best_spawn = None
    best_spawn_roi = 0.0
    if home_will_be_free and n_all < target_fleet and rem > max(16, int(avg_ore_dist * 1.8 + 6)):
        # Option A: Early SCOUT (1st scout if none, early map discovery)
        c_sct = class_cost(cfg, "SCOUT")
        if n_scouts == 0 and turn <= 45 and rem > 90 and bank >= c_sct:
            # Very high info + mine sense value in opening!
            scout_roi = 185.0 - c_sct
            if scout_roi > best_spawn_roi:
                best_spawn_roi = scout_roi
                best_spawn = ("SCOUT", c_sct)

        # Option B: MINER (core economic engine)
        c_min = class_cost(cfg, "MINER")
        if bank >= c_min and eff_rem > 10:
            m_rate = (cfg["base_mine"] + cfg["up_mine"] * lvls["DRILL"]) * class_stat(cfg, "MINER", "mine") / 100.0
            m_cap = (cfg["base_cargo"] + cfg["up_cargo"] * lvls["CARGO"]) * class_stat(cfg, "MINER", "cargo") / 100.0
            cycle = max(4.0, 2.0 * avg_ore_dist + math.ceil(m_cap / max(1.0, m_rate)))
            trips = eff_rem / cycle
            # Discount as fleet grows (diminishing returns / cluster crowding)
            crowd = max(0.30, 1.0 - max(0, n_miners - 6) * 0.05)
            expected_banked = trips * m_cap * crowd
            miner_roi = expected_banked - c_min * 1.05
            if miner_roi > best_spawn_roi:
                best_spawn_roi = miner_roi
                best_spawn = ("MINER", c_min)

        # Option C: STANDARD (combat, center control, defense, bounty hunting)
        c_std = class_cost(cfg, "STANDARD")
        if bank >= c_std and rem > 22:
            desired_std_ratio = 0.22 + 0.25 * opp_model.aggression
            if near_home_enemies >= 2:
                desired_std_ratio = max(desired_std_ratio, 0.40)
            cur_std_ratio = n_stds / max(1, n_all)
            need_fighters = cur_std_ratio < desired_std_ratio or near_home_enemies > n_stds
            if need_fighters:
                # Combat value + secondary mining value
                std_val = (130.0 + 110.0 * opp_model.aggression + (80.0 if near_home_enemies >= 1 else 0.0)) * min(1.0, rem / 85.0)
                std_roi = std_val - c_std
                if std_roi > best_spawn_roi:
                    best_spawn_roi = std_roi
                    best_spawn = ("STANDARD", c_std)

        # Option D: CARRIER (if miners >= 3 and avg ore distance >= 7.5 and not drowning in carriers)
        c_car = class_cost(cfg, "CARRIER")
        if bank >= c_car and n_miners >= 3 and n_carriers * 3 < n_miners and avg_ore_dist >= 7.5 and eff_rem > 35:
            if opp_model.aggression < 0.72:
                car_cap = (cfg["base_cargo"] + cfg["up_cargo"] * lvls["CARGO"]) * class_stat(cfg, "CARRIER", "cargo") / 100.0
                car_roi = (car_cap * 1.15 * min(1.0, eff_rem / 90.0)) - c_car * 1.1
                if car_roi > best_spawn_roi:
                    best_spawn_roi = car_roi
                    best_spawn = ("CARRIER", c_car)

    # Combine or pick highest ROI between Upgrade and Spawn (note: Upgrade runs Step 1, Spawn runs Step 10!)
    chosen_up = None
    chosen_spawn = None
    if best_up and best_spawn:
        # Can we afford BOTH right now?
        if bank >= best_up[1] + best_spawn[1]:
            chosen_up = best_up[0]
            chosen_spawn = best_spawn[0]
        elif best_up_roi > best_spawn_roi * 1.08:
            chosen_up = best_up[0]
        else:
            chosen_spawn = best_spawn[0]
    elif best_up:
        chosen_up = best_up[0]
    elif best_spawn:
        chosen_spawn = best_spawn[0]

    # Wait: if Turn 1 (bank=100) and we want MINER (115) in 1 turn vs SCOUT (70) now:
    # Let SCOUT/MINER compete normally via ROI!
    return chosen_up, chosen_spawn
