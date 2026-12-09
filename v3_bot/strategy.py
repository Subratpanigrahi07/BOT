"""Coordinated multi-rover fleet controller and strategic orchestrator (V3.1)."""
from __future__ import annotations
import time
from combat import (
    build_threat_maps,
    class_cost,
    enemy_kill_value,
    rover_atk,
    rover_cargo_cap,
    rover_max_hp,
    rover_mine_rate,
    solve_adjacent_combat,
)
from economy import choose_team_orders, evaluate_ore_targets
from map_intel import MapIntel, MINE, OIL, ROCK, UNKNOWN
from nav import DIR_NAMES, DX, DY, INF, NavEngine
from opponent import OpponentModel


class StrategyController:
    def __init__(self, intel: MapIntel):
        self.intel = intel
        self.nav = NavEngine(intel)
        self.opp = OpponentModel(intel.me, intel.vaults, intel.W, intel.H)
        self.last_scan_turn = -999
        self.prev_moves: dict[int, int] = {}
        # Tunable strategy config (verified via controlled A/B ablations)
        self.use_carriers = True
        self.max_carriers = 1
        self.early_scout = True
        self.fleet_div = 27

    def decide_turn(self, turn: int, players: dict, my_rovers: list[dict], enemies: list[dict]) -> list[str]:
        t_start = time.perf_counter()
        intel = self.intel
        nav = self.nav
        cfg = intel.cfg
        W, H, N = intel.W, intel.H, intel.N
        rem = intel.max_turns - turn
        soft_budget_s = max(0.05, cfg.get("turn_ms", 250) * 0.42 / 1000.0)
        my_lvls = players[intel.me]["levels"]
        sensor_lvl = my_lvls["SENSOR"]
        bank = players[intel.me]["bank"]

        self.opp.update(turn, players, enemies, 0)

        adj_threat, risk_cost = build_threat_maps(intel, players, enemies)
        fast_costs = nav.build_step_costs(sensor_lvl, risk_arr=None, avoid_home_tile=True)
        safe_costs = nav.build_step_costs(sensor_lvl, risk_arr=risk_cost, avoid_home_tile=True)

        dep_goals = [(c, 0.85 if c == intel.home_idx else 0.0) for c in intel.deposit_cells]
        home_dist, _ = nav.reverse_field(dep_goals, fast_costs, use_portals=True)
        safe_home_dist, _ = nav.reverse_field(dep_goals, safe_costs, use_portals=True)

        # Build active target lists ONCE per turn (20x faster than looping 1..N per rover!)
        active_ore = []
        active_coins = []
        active_frontier = []
        ore_dists = []
        for i in range(N):
            if fast_costs[i] < INF:
                if intel.ore[i] > 0 or intel.ore_prior[i] > 0:
                    active_ore.append(i)
                    if intel.ore[i] > 0 and home_dist[i] < INF * 0.5:
                        ore_dists.append(home_dist[i])
                if intel.coins[i] > 0:
                    active_coins.append(i)
            if not intel.ever_seen[i] and safe_costs[i] < INF:
                if intel.ore_prior[i] > 0 or intel.frontier_gain(i) > 0:
                    active_frontier.append(i)

        avg_ore_dist = (sum(ore_dists) / len(ore_dists)) if ore_dists else (W + H) * 0.25

        rover_at_home = next((r for r in my_rovers + enemies if r["y"] * W + r["x"] == intel.home_idx), None)
        home_free_hint = rover_at_home is None or (rover_at_home["owner"] == intel.me and not rover_at_home["stuck"])

        stagnant_cnt = sum(1 for r in my_rovers if nav.stagnant_turns.get(r["id"], 0) >= 3)
        up_cmd, spawn_cmd = choose_team_orders(
            intel, players, my_rovers, enemies, self.opp, turn, home_free_hint, avg_ore_dist,
            stagnant_count=stagnant_cnt, use_carriers=self.use_carriers, max_carriers=self.max_carriers,
            early_scout=self.early_scout, fleet_div=self.fleet_div,
        )
        pending_armor = up_cmd == "ARMOR"
        planned_up_cost = cfg.get(f"up_cost_{my_lvls[up_cmd] + 1}", 0) if up_cmd else 0
        eff_bank_after_up = bank - planned_up_cost

        # 1. Step-2 adjacent combat
        adj_attacks, doomed_rids = solve_adjacent_combat(
            intel, players, my_rovers, enemies, adj_threat, pending_armor_heal=pending_armor
        )

        cmds_map: dict[int, tuple[str, int]] = {}
        for rid, eid in adj_attacks.items():
            cmds_map[rid] = ("A", eid)

        enemy_occ = {e["y"] * W + e["x"] for e in enemies}
        staying_occ = set(enemy_occ)
        for r in my_rovers:
            rid = r["id"]
            pos = r["y"] * W + r["x"]
            if rid in cmds_map or r["stuck"]:
                staying_occ.add(pos)

        claimed_next: set[int] = set()
        claim_source: dict[int, int] = {}
        reserved_targets: set[int] = set()
        for r in my_rovers:
            if r["id"] in cmds_map:
                reserved_targets.add(r["y"] * W + r["x"])

        # Precompute shared home-threat reverse field if enemies are near home
        home_threats = [e for e in enemies if abs(e["x"] - intel.home[0]) + abs(e["y"] - intel.home[1]) <= 10]
        threat_field_dist = None
        if home_threats:
            t_goals = []
            for e in home_threats:
                for d_n in range(4):
                    nx, ny = e["x"] + DX[d_n], e["y"] + DY[d_n]
                    if 0 <= nx < W and 0 <= ny < H:
                        nidx = ny * W + nx
                        if fast_costs[nidx] < INF:
                            t_goals.append((nidx, 0.0))
            if t_goals:
                threat_field_dist, _ = nav.reverse_field(t_goals, fast_costs, use_portals=True)

        # Precheck waiting Carriers that have an adjacent Miner with >= 30 cargo
        carriers = [r for r in my_rovers if r["cls"] == "CARRIER" and r["id"] not in cmds_map]
        waiting_carriers: list[dict] = []
        for c in carriers:
            cpos = c["y"] * W + c["x"]
            ccap = rover_cargo_cap(cfg, my_lvls, "CARRIER")
            hd = safe_home_dist[cpos] if safe_home_dist[cpos] < INF * 0.5 else home_dist[cpos]
            must_return = c["cargo"] > 0 and (
                c["cargo"] >= int(ccap * 0.72)
                or rem <= hd + 4.0
                or (adj_threat[cpos] > 0 and c["cargo"] >= 60)
            )
            if not must_return and c["cargo"] < ccap - 15 and cpos not in claimed_next:
                adj_loaded_miner = any(
                    m["cls"] == "MINER" and m["cargo"] >= 30 and abs(m["x"] - c["x"]) + abs(m["y"] - c["y"]) <= 1
                    and m["id"] not in cmds_map
                    for m in my_rovers
                )
                if adj_loaded_miner:
                    waiting_carriers.append(c)
                    staying_occ.add(cpos)
                    cmds_map[c["id"]] = ("IDLE", 0)

        # Priority map for collision & yielding decisions
        priority_map: dict[int, float] = {}
        for r in my_rovers:
            pos = r["y"] * W + r["x"]
            cap = rover_cargo_cap(cfg, my_lvls, r["cls"])
            cr = r["cargo"] / max(1, cap)
            hd = home_dist[pos]
            urgent = 10.0 if (r["cargo"] > 0 and rem <= hd + 4.0) else 0.0
            stagnant_b = min(3.0, nav.stagnant_turns.get(r["id"], 0) * 0.6)
            cls_b = 1.5 if r["cls"] == "STANDARD" else (0.8 if r["cls"] == "SCOUT" else (0.5 if r["cls"] == "CARRIER" else 0.3))
            priority_map[r["id"]] = urgent + cr * 5.0 + cls_b + stagnant_b + (0.001 * (1000 - r["id"]))

        unassigned = [r for r in my_rovers if r["id"] not in cmds_map]
        unassigned.sort(key=lambda r: priority_map[r["id"]], reverse=True)

        def assign_move(r: dict, d_idx: int) -> bool:
            if d_idx < 0 or r["stuck"]:
                return False
            pos = r["y"] * W + r["x"]
            ent = pos + DY[d_idx] * W + DX[d_idx]
            if fast_costs[ent] >= INF or ent in staying_occ or ent in claimed_next:
                return False
            p_ex = intel.inferred_partner[ent] if intel.portal_cooldown.get(ent, -1) < turn else -1
            if p_ex >= 0:
                if p_ex in staying_occ or p_ex in claimed_next or fast_costs[p_ex] >= INF:
                    return False
                dest = p_ex
            else:
                dest = ent
            cmds_map[r["id"]] = ("M", d_idx)
            claimed_next.add(dest)
            claim_source[dest] = pos
            self.prev_moves[r["id"]] = ent
            return True

        global_ore_field: list[float] | None = None
        global_frontier_field: list[float] | None = None

        def get_global_ore_field() -> list[float] | None:
            nonlocal global_ore_field
            if global_ore_field is not None:
                return global_ore_field
            goals = []
            for idx in active_coins:
                if idx not in reserved_targets:
                    goals.append((idx, max(0.0, 2.0 - intel.coins[idx] * 0.04)))
            for idx in active_ore:
                if idx not in reserved_targets:
                    amt = intel.ore[idx] if intel.ore[idx] > 0 else int(intel.ore_prior[idx] * 0.5)
                    if amt > 0:
                        goals.append((idx, max(0.0, 8.0 - amt * 0.04)))
            if not goals:
                return None
            global_ore_field, _ = nav.reverse_field(goals, safe_costs, use_portals=True)
            return global_ore_field

        def get_global_frontier_field() -> list[float] | None:
            nonlocal global_frontier_field
            if global_frontier_field is not None:
                return global_frontier_field
            goals = [(idx, 0.0) for idx in active_frontier if idx not in reserved_targets]
            if not goals:
                return None
            global_frontier_field, _ = nav.reverse_field(goals, safe_costs, use_portals=True)
            return global_frontier_field

        def move_home(r: dict, use_safe: bool = True) -> bool:
            pos = r["y"] * W + r["x"]
            if pos in intel.deposit_cells and pos != intel.home_idx:
                staying_occ.add(pos)
                return False
            costs = safe_costs if use_safe else fast_costs
            field = safe_home_dist if use_safe else home_dist
            avoid = {intel.home_idx} if spawn_cmd is not None else None
            d = nav.best_dir_from_field(r["id"], pos, field, costs, staying_occ, claimed_next, avoid_cells=avoid)
            if d >= 0 and assign_move(r, d):
                return True
            blk = staying_occ | claimed_next | ({intel.home_idx} if spawn_cmd else set())
            dist_f, first_f = nav.forward_dijkstra(pos, costs, blk, use_portals=True, max_dist=42.0)
            best_d = None
            for c in intel.deposit_cells:
                if c != intel.home_idx and first_f[c] >= 0:
                    cand = (dist_f[c], first_f[c])
                    if best_d is None or cand < best_d:
                        best_d = cand
            if best_d is not None:
                return assign_move(r, best_d[1])
            return False

        rivals_alive = [p for p, info in players.items() if p != intel.me and info["alive"]]
        raid_target_vault = None
        if rivals_alive:
            best_rv = max(rivals_alive, key=lambda p: players[p]["bank"])
            if players[best_rv]["bank"] >= 90:
                vx, vy = intel.vaults[best_rv]
                guards = sum(1 for e in enemies if abs(e["x"] - vx) + abs(e["y"] - vy) <= 4)
                if guards <= 1:
                    raid_target_vault = vy * W + vx

        assigned_raid = 0
        assigned_hunters = 0
        need_relay: list[dict] = []

        for r in unassigned:
            rid = r["id"]
            pos = r["y"] * W + r["x"]
            cls = r["cls"]
            cap = rover_cargo_cap(cfg, my_lvls, cls)
            room = cap - r["cargo"]
            cargo_ratio = r["cargo"] / max(1, cap)
            hd = home_dist[pos]
            shd = safe_home_dist[pos]
            max_hp = rover_max_hp(cfg, my_lvls, cls)
            must_evacuate = pos in claimed_next

            # A. Endgame deposit deadline: generous margin so cargo NEVER strands at turn 300!
            if r["cargo"] > 0:
                eff_hd = min(hd, shd) if shd < INF * 0.5 else hd
                if rem <= eff_hd + 3.8 and pos not in intel.deposit_cells:
                    if rem + 0.5 >= eff_hd:
                        if move_home(r, use_safe=(adj_threat[pos] == 0 and rem > eff_hd + 2.0)):
                            continue
                    else:
                        need_relay.append(r)

            # B. Escape acute threat for non-combatants carrying cargo or wounded
            if not must_evacuate and cls != "STANDARD" and enemies:
                near_e_dist = min(abs(e["x"] - r["x"]) + abs(e["y"] - r["y"]) for e in enemies)
                danger_e = any(
                    abs(e["x"] - r["x"]) + abs(e["y"] - r["y"]) <= 2
                    and rover_atk(cfg, players[e["owner"]]["levels"], e["cls"]) >= 15
                    for e in enemies
                )
                if near_e_dist <= 2 and (danger_e or r["hp"] <= max_hp * 0.45 or cargo_ratio >= 0.35):
                    if move_home(r, use_safe=True):
                        continue

            # C. Full or high-cargo return (unless a Carrier with space is right nearby on a far patch!)
            ccap_val = rover_cargo_cap(cfg, my_lvls, "CARRIER")
            carrier_nearby = (
                cls == "MINER"
                and hd >= 9.0
                and rem > hd + 7.0
                and any(
                    c["cargo"] < int(ccap_val * 0.72)
                    and abs(c["x"] - r["x"]) + abs(c["y"] - r["y"]) <= 4
                    and ccap_val - c["cargo"] >= max(35, r["cargo"])
                    for c in carriers
                )
            )
            return_thresh = 0.86 if cls == "MINER" else (0.72 if cls == "CARRIER" else 0.78)
            if (room <= 0 and not carrier_nearby) or (r["cargo"] > 0 and cargo_ratio >= return_thresh and not carrier_nearby):
                if pos not in intel.deposit_cells or pos == intel.home_idx:
                    if move_home(r, use_safe=True):
                        continue

            # D. Miner -> adjacent waiting Carrier transfer (ONLY if NOT required to evacuate!)
            if not must_evacuate and cls == "MINER" and r["cargo"] >= 30:
                adj_c = [
                    c for c in waiting_carriers
                    if abs(c["x"] - r["x"]) + abs(c["y"] - r["y"]) <= cfg.get("transfer_range", 1)
                    and rover_cargo_cap(cfg, my_lvls, "CARRIER") - c["cargo"] >= 20
                ]
                if adj_c:
                    c_tgt = max(adj_c, key=lambda c: rover_cargo_cap(cfg, my_lvls, "CARRIER") - c["cargo"])
                    cmds_map[rid] = ("T", c_tgt["id"])
                    staying_occ.add(pos)
                    continue
                # Or wait 1 turn if full on far patch & Carrier is 1-2 tiles away coming to collect!
                if room <= 0 and carrier_nearby:
                    staying_occ.add(pos)
                    continue

            # E. Mine immediately if standing on ore (unless must evacuate or endgame return)
            cur_ore = intel.ore[pos]
            m_rate = rover_mine_rate(cfg, my_lvls, cls)
            if not must_evacuate and cls in ("MINER", "STANDARD") and room > 0 and cur_ore > 0 and m_rate > 0 and pos != intel.home_idx:
                if rem >= hd + 3.0 and (cls == "MINER" or not home_threats):
                    cmds_map[rid] = ("X", 0)
                    staying_occ.add(pos)
                    intel.ore[pos] = max(0, cur_ore - min(room, m_rate))
                    reserved_targets.add(pos)
                    continue

            # F. Scout role: scan (using eff_bank_after_up!), coins, unmapped portals, frontier
            if cls == "SCOUT":
                scan_cost = cfg.get("scan_cost", 25)
                if (
                    not must_evacuate
                    and sensor_lvl == 0
                    and turn - self.last_scan_turn >= 18
                    and eff_bank_after_up >= scan_cost + 120
                    and rem > 80
                    and len(active_frontier) > N * 0.25
                ):
                    if abs(r["x"] - intel.home[0]) + abs(r["y"] - intel.home[1]) >= 6:
                        cmds_map[rid] = ("R", 0)
                        eff_bank_after_up -= scan_cost
                        self.last_scan_turn = turn
                        staying_occ.add(pos)
                        continue

                if not r["stuck"] and (time.perf_counter() - t_start) < soft_budget_s:
                    blk = staying_occ | claimed_next
                    dist_f, first_f = nav.forward_dijkstra(pos, safe_costs, blk, use_portals=True, max_dist=32.0)
                    best_coin = None
                    if room > 0:
                        for idx in active_coins:
                            if idx not in reserved_targets and first_f[idx] >= 0:
                                sc = min(intel.coins[idx], room) / (1.0 + dist_f[idx])
                                if best_coin is None or sc > best_coin[0]:
                                    best_coin = (sc, idx)
                    if best_coin and best_coin[0] >= 5.0:
                        reserved_targets.add(best_coin[1])
                        if assign_move(r, first_f[best_coin[1]]):
                            continue

                    best_p = None
                    for pidx in intel.unmapped_portals():
                        if first_f[pidx] >= 0 and dist_f[pidx] <= 12.0:
                            if best_p is None or dist_f[pidx] < best_p[0]:
                                best_p = (dist_f[pidx], pidx)
                    if best_p and assign_move(r, first_f[best_p[1]]):
                        continue

                    best_fr = None
                    cx, cy = intel.center
                    for idx in active_frontier:
                        if idx in reserved_targets or first_f[idx] < 0:
                            continue
                        fg = intel.frontier_gain(idx)
                        x, y = idx % W, idx // W
                        d_center = abs(x - cx) + abs(y - cy)
                        center_w = 1.6 if turn <= 40 else 1.0
                        prior_b = 1.0 + intel.ore_prior[idx] * 0.015
                        sc = ((fg ** 1.2 + 0.5) * prior_b * center_w) / (1.5 + dist_f[idx] + 0.12 * d_center)
                        if best_fr is None or sc > best_fr[0]:
                            best_fr = (sc, idx)
                    if best_fr:
                        reserved_targets.add(best_fr[1])
                        if assign_move(r, first_f[best_fr[1]]):
                            continue

            # G. Carrier role
            if cls == "CARRIER" and not r["stuck"] and (time.perf_counter() - t_start) < soft_budget_s:
                blk = staying_occ | claimed_next
                dist_f, first_f = nav.forward_dijkstra(pos, safe_costs, blk, use_portals=True, max_dist=30.0)
                best_coin = None
                if room > 0:
                    for idx in active_coins:
                        if idx not in reserved_targets and first_f[idx] >= 0 and rem >= dist_f[idx] + home_dist[idx] + 2:
                            sc = min(intel.coins[idx], room) / (1.0 + dist_f[idx] + 0.7 * home_dist[idx])
                            if best_coin is None or sc > best_coin[0]:
                                best_coin = (sc, idx)
                if best_coin and best_coin[0] >= 4.0:
                    reserved_targets.add(best_coin[1])
                    if assign_move(r, first_f[best_coin[1]]):
                        continue

                miner_cands = [
                    m for m in my_rovers
                    if m["cls"] == "MINER" and (m["cargo"] >= 20 or home_dist[m["y"] * W + m["x"]] >= 7)
                ]
                best_m_step = None
                for m in miner_cands:
                    mx, my = m["x"], m["y"]
                    for d_n in range(4):
                        nx, ny = mx + DX[d_n], my + DY[d_n]
                        if 0 <= nx < W and 0 <= ny < H:
                            nidx = ny * W + nx
                            if first_f[nidx] >= 0 and dist_f[nidx] < INF * 0.5:
                                sc = (25.0 + m["cargo"] * 1.5) / (1.5 + dist_f[nidx])
                                if best_m_step is None or sc > best_m_step[0]:
                                    best_m_step = (sc, nidx)
                if best_m_step and assign_move(r, first_f[best_m_step[1]]):
                    continue
                if r["cargo"] > 0 and move_home(r, use_safe=True):
                    continue

            # H. Standard combat / defense / hunter / center control / raid
            if cls == "STANDARD" and not r["stuck"]:
                if threat_field_dist is not None:
                    d_t = nav.best_dir_from_field(rid, pos, threat_field_dist, fast_costs, staying_occ, claimed_next)
                    if d_t >= 0 and threat_field_dist[pos] <= 12.0 and assign_move(r, d_t):
                        continue

                if (time.perf_counter() - t_start) < soft_budget_s:
                    blk = staying_occ | claimed_next
                    dist_f, first_f = nav.forward_dijkstra(pos, fast_costs, blk, use_portals=True, max_dist=26.0)
                    if enemies and assigned_hunters < 6:
                        best_hunt = None
                        my_a = rover_atk(cfg, my_lvls, "STANDARD")
                        for e in enemies:
                            ex, ey = e["x"], e["y"]
                            best_adj = None
                            for d_n in range(4):
                                nx, ny = ex + DX[d_n], ey + DY[d_n]
                                if 0 <= nx < W and 0 <= ny < H:
                                    nidx = ny * W + nx
                                    if first_f[nidx] >= 0:
                                        if best_adj is None or dist_f[nidx] < best_adj[0]:
                                            best_adj = (dist_f[nidx], nidx)
                            if not best_adj or best_adj[0] > 24.0:
                                continue
                            if risk_cost[best_adj[1]] > 12.0 and r["hp"] < 120:
                                continue
                            val = enemy_kill_value(cfg, players, e, intel.home)
                            if e["hp"] <= my_a * 2:
                                val *= 1.4
                            sc = val / (2.0 + best_adj[0])
                            if best_hunt is None or sc > best_hunt[0]:
                                best_hunt = (sc, best_adj[1])
                        if best_hunt and best_hunt[0] >= 5.0:
                            assigned_hunters += 1
                            if assign_move(r, first_f[best_hunt[1]]):
                                continue

                    if (
                        raid_target_vault is not None
                        and assigned_raid < 2
                        and r["cargo"] <= 20
                        and r["hp"] >= 90
                        and rem >= 24
                        and first_f[raid_target_vault] >= 0
                        and dist_f[raid_target_vault] <= 22.0
                        and self.opp.style in ("economic", "defensive", "unknown")
                    ):
                        assigned_raid += 1
                        if assign_move(r, first_f[raid_target_vault]):
                            continue

            # I. General Economic Mining / Coins / Exploration
            if not r["stuck"]:
                blk = staying_occ | claimed_next
                within_budget = (time.perf_counter() - t_start) < soft_budget_s
                if within_budget:
                    # Fast bounded 26-step search (covers almost all nearby ore in <0.4ms!)
                    dist_f, first_f = nav.forward_dijkstra(pos, safe_costs, blk, use_portals=True, max_dist=26.0)
                    target_res = evaluate_ore_targets(
                        intel, r, my_lvls, dist_f, safe_home_dist, risk_cost, reserved_targets,
                        rem, active_ore, active_coins, allow_oil=True
                    )
                    if target_res:
                        t_idx, _ = target_res
                        reserved_targets.add(t_idx)
                        if t_idx != pos and first_f[t_idx] >= 0:
                            if assign_move(r, first_f[t_idx]):
                                continue

                # Shared O(1) global ore field fallback (ZERO expensive unbounded Dijkstras!)
                if rem > hd + 4 and (active_ore or active_coins):
                    gf = get_global_ore_field()
                    if gf is not None and gf[pos] < INF * 0.5:
                        d_g = nav.best_dir_from_field(rid, pos, gf, safe_costs, staying_occ, claimed_next)
                        if d_g >= 0 and assign_move(r, d_g):
                            continue

                # Explore frontier within budget, else O(1) global frontier field
                if within_budget and active_frontier:
                    best_fr = None
                    cx, cy = intel.center
                    for idx in active_frontier:
                        if idx in reserved_targets or first_f[idx] < 0:
                            continue
                        fg = intel.frontier_gain(idx)
                        x, y = idx % W, idx // W
                        prior_b = 1.0 + intel.ore_prior[idx] * 0.02
                        sc = ((fg ** 1.15 + 0.4) * prior_b) / (1.5 + dist_f[idx] + 0.1 * (abs(x - cx) + abs(y - cy)))
                        if best_fr is None or sc > best_fr[0]:
                            best_fr = (sc, idx)
                    if best_fr:
                        reserved_targets.add(best_fr[1])
                        if assign_move(r, first_f[best_fr[1]]):
                            continue

                if active_frontier:
                    ff = get_global_frontier_field()
                    if ff is not None and ff[pos] < INF * 0.5:
                        d_ff = nav.best_dir_from_field(rid, pos, ff, safe_costs, staying_occ, claimed_next)
                        if d_ff >= 0 and assign_move(r, d_ff):
                            continue

                if r["cargo"] > 0 and pos not in intel.deposit_cells:
                    if move_home(r, use_safe=True):
                        continue
                # Keep deposit ring clear: idle empty rovers shouldn't camp inside md<=2 of home!
                if r["cargo"] == 0 and abs(r["x"] - intel.home[0]) + abs(r["y"] - intel.home[1]) <= 2:
                    away_cands = []
                    hx, hy = intel.home
                    for d_n, ent in nav.neighbors[pos]:
                        if safe_costs[ent] >= INF or ent in staying_occ or ent in claimed_next:
                            continue
                        ex, ey = ent % W, ent // W
                        hd_n = abs(ex - hx) + abs(ey - hy)
                        away_cands.append((hd_n, -safe_costs[ent], d_n))
                    if away_cands:
                        away_cands.sort(reverse=True)
                        if away_cands[0][0] >= abs(r["x"] - hx) + abs(r["y"] - hy):
                            if assign_move(r, away_cands[0][2]):
                                continue

            # J. CRITICAL CANYON / CORRIDOR UNPLUGGER:
            # If an ally already claimed our cell `pos`, OR we are blocking spawn at home, MUST step aside!
            if (pos in claimed_next or (pos == intel.home_idx and spawn_cmd is not None)) and not r["stuck"]:
                avoid_src = claim_source.get(pos, -1)
                cands = []
                for d_n, ent in nav.neighbors[pos]:
                    if ent == avoid_src or safe_costs[ent] >= INF or ent in staying_occ or ent in claimed_next:
                        continue
                    if ent == intel.home_idx and spawn_cmd is not None:
                        continue
                    p_ex = intel.inferred_partner[ent] if intel.portal_cooldown.get(ent, -1) < turn else -1
                    if p_ex >= 0 and (p_ex in staying_occ or p_ex in claimed_next or safe_costs[p_ex] >= INF):
                        continue
                    # Prefer stepping toward home or open ground (more neighbors = not trapping in dead end)
                    openness = sum(1 for _, nb in nav.neighbors[ent] if safe_costs[nb] < INF)
                    cands.append((openness, -safe_costs[ent], d_n))
                if cands:
                    cands.sort(reverse=True)
                    if assign_move(r, cands[0][2]):
                        continue

            if rid not in cmds_map:
                staying_occ.add(pos)

        # Verify zero friendly bounces, portal blocks, or spawn blocks
        verified_cmds, final_pos = nav.simulate_and_fix_moves(
            my_rovers, enemies, cmds_map, fast_costs,
            want_spawn_clear=(spawn_cmd is not None), priority_map=priority_map,
        )

        # Verify T (transfer) recipients will ACTUALLY be in transfer_range at Step 7!
        tr = cfg.get("transfer_range", 1)
        by_id = {r["id"]: r for r in my_rovers}
        for r in my_rovers:
            rid = r["id"]
            act = verified_cmds.get(rid)
            if act and act[0] == "T":
                tgt_id = act[1]
                p_giver = final_pos[rid]
                p_tgt = final_pos.get(tgt_id, -1)
                if p_tgt < 0 or (abs(p_giver % W - p_tgt % W) + abs(p_giver // W - p_tgt // W)) > tr:
                    verified_cmds[rid] = ("IDLE", 0)

        # Post-move Endgame Relay Transfers (safe because final_pos is exact!)
        for r in need_relay:
            rid = r["id"]
            act = verified_cmds.get(rid)
            if act and act[0] != "IDLE":
                continue
            p_giver = final_pos[rid]
            gx, gy = p_giver % W, p_giver // W
            hd_g = home_dist[p_giver]
            best_a = None
            for a in my_rovers:
                aid = a["id"]
                if aid == rid or aid in doomed_rids:
                    continue
                p_a = final_pos[aid]
                if abs(p_a % W - gx) + abs(p_a // W - gy) <= tr:
                    free = rover_cargo_cap(cfg, my_lvls, a["cls"]) - a["cargo"]
                    if free >= 10 and home_dist[p_a] < hd_g:
                        cand = (home_dist[p_a], -free, aid)
                        if best_a is None or cand < best_a:
                            best_a = cand
            if best_a is not None:
                verified_cmds[rid] = ("T", best_a[2])

        home_occupied_after = any(final_pos[r["id"]] == intel.home_idx for r in my_rovers + enemies)

        out: list[str] = []
        if up_cmd:
            out.append(f"U {up_cmd}")
        if spawn_cmd and not home_occupied_after:
            eff_bank = eff_bank_after_up
            for r in my_rovers:
                if r["cargo"] > 0 and r["id"] not in doomed_rids:
                    if final_pos[r["id"]] in intel.deposit_cells:
                        eff_bank += r["cargo"]
            if eff_bank >= class_cost(cfg, spawn_cmd):
                out.append(f"S {spawn_cmd}")

        for r in my_rovers:
            act = verified_cmds.get(r["id"])
            if not act or act[0] == "IDLE":
                continue
            kind, arg = act
            if kind == "M":
                out.append(f"M {r['id']} {DIR_NAMES[arg]}")
            elif kind == "X":
                out.append(f"X {r['id']}")
            elif kind == "A":
                out.append(f"A {r['id']} {arg}")
            elif kind == "T":
                out.append(f"T {r['id']} {arg}")
            elif kind == "R":
                out.append(f"R {r['id']}")

        nav.update_history(my_rovers)
        return out
