"""Coordinated multi-rover fleet controller and strategic orchestrator."""
from __future__ import annotations
import math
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

    def decide_turn(self, turn: int, players: dict, my_rovers: list[dict], enemies: list[dict]) -> list[str]:
        intel = self.intel
        nav = self.nav
        cfg = intel.cfg
        W, H, N = intel.W, intel.H, intel.N
        rem = intel.max_turns - turn
        my_lvls = players[intel.me]["levels"]
        sensor_lvl = my_lvls["SENSOR"]
        bank = players[intel.me]["bank"]

        # Update opponent model
        self.opp.update(turn, players, enemies, 0)

        # Build threat & step-cost fields ONCE per turn
        adj_threat, risk_cost = build_threat_maps(intel, players, enemies)
        fast_costs = nav.build_step_costs(sensor_lvl, risk_arr=None, avoid_home_tile=True)
        safe_costs = nav.build_step_costs(sensor_lvl, risk_arr=risk_cost, avoid_home_tile=True)

        # Multi-source reverse distance fields from the 4 deposit neighbors around home
        dep_goals = []
        for c in intel.deposit_cells:
            pen = 0.85 if c == intel.home_idx else 0.0
            dep_goals.append((c, pen))
        home_dist, _ = nav.reverse_field(dep_goals, fast_costs, use_portals=True)
        safe_home_dist, _ = nav.reverse_field(dep_goals, safe_costs, use_portals=True)

        # Estimate average distance of known ore from home for ROI math
        ore_dists = [home_dist[i] for i in range(N) if intel.ore[i] > 0 and home_dist[i] < INF * 0.5]
        avg_ore_dist = (sum(ore_dists) / len(ore_dists)) if ore_dists else (W + H) * 0.25

        # Check if home vault is empty at start or will vacate
        rover_at_home = next((r for r in my_rovers + enemies if r["y"] * W + r["x"] == intel.home_idx), None)
        home_free_hint = rover_at_home is None or (rover_at_home["owner"] == intel.me and not rover_at_home["stuck"])

        # Decide team upgrade & spawn BEFORE movement/combat so ARMOR heal is known
        up_cmd, spawn_cmd = choose_team_orders(
            intel, players, my_rovers, enemies, self.opp, turn, home_free_hint, avg_ore_dist
        )
        pending_armor = up_cmd == "ARMOR"

        # 1. Solve Step-2 adjacent combat
        adj_attacks, doomed_rids = solve_adjacent_combat(
            intel, players, my_rovers, enemies, adj_threat, pending_armor_heal=pending_armor
        )

        # Track state of rovers for coordination
        cmds_map: dict[int, tuple[str, int]] = {}
        for rid, eid in adj_attacks.items():
            cmds_map[rid] = ("A", eid)

        # Occupancy tracking
        enemy_occ = {e["y"] * W + e["x"] for e in enemies}
        staying_occ = set(enemy_occ)
        for r in my_rovers:
            rid = r["id"]
            pos = r["y"] * W + r["x"]
            if rid in cmds_map or r["stuck"]:
                staying_occ.add(pos)

        claimed_next: set[int] = set()
        reserved_targets: set[int] = set()
        # Reserve targets currently being attacked/mined by staying rovers
        for r in my_rovers:
            if r["id"] in cmds_map:
                reserved_targets.add(r["y"] * W + r["x"])

        def assign_move(r: dict, d_idx: int) -> bool:
            if d_idx < 0 or r["stuck"]:
                return False
            pos = r["y"] * W + r["x"]
            ent = pos + DY[d_idx] * W + DX[d_idx]
            if fast_costs[ent] >= INF or ent in staying_occ or ent in claimed_next:
                return False
            dest = intel.inferred_partner[ent] if intel.inferred_partner[ent] >= 0 else ent
            if dest != ent and (dest in staying_occ or dest in claimed_next or fast_costs[dest] >= INF):
                dest = ent
            if dest in staying_occ or dest in claimed_next:
                return False
            cmds_map[r["id"]] = ("M", d_idx)
            claimed_next.add(dest)
            self.prev_moves[r["id"]] = ent
            return True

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
            # Fallback full Dijkstra avoiding blocked cells
            blk = staying_occ | claimed_next | ({intel.home_idx} if spawn_cmd else set())
            dist_f, first_f = nav.forward_dijkstra(pos, costs, blk, use_portals=True, max_dist=45.0)
            best_d = None
            for c in intel.deposit_cells:
                if c != intel.home_idx and first_f[c] >= 0:
                    cand = (dist_f[c], first_f[c])
                    if best_d is None or cand < best_d:
                        best_d = cand
            if best_d is not None:
                return assign_move(r, best_d[1])
            return False

        # Identify enemy threats near home / miners
        home_threats = [
            e for e in enemies
            if abs(e["x"] - intel.home[0]) + abs(e["y"] - intel.home[1]) <= 10
        ]

        # Pre-check Carriers that want to stay adjacent to miners for transfers (T)
        carriers = [r for r in my_rovers if r["cls"] == "CARRIER" and r["id"] not in cmds_map]
        waiting_carriers: list[dict] = []
        for c in carriers:
            cpos = c["y"] * W + c["x"]
            ccap = rover_cargo_cap(cfg, my_lvls, "CARRIER")
            hd = safe_home_dist[cpos] if safe_home_dist[cpos] < INF * 0.5 else home_dist[cpos]
            must_return = c["cargo"] > 0 and (
                c["cargo"] >= int(ccap * 0.72)
                or rem <= hd + 2.5
                or (adj_threat[cpos] > 0 and c["cargo"] >= 60)
            )
            if not must_return and c["cargo"] < ccap - 15:
                # Check if an adjacent miner has >= 30 cargo to transfer this turn
                adj_loaded_miner = any(
                    m["cls"] == "MINER" and m["cargo"] >= 30 and abs(m["x"] - c["x"]) + abs(m["y"] - c["y"]) <= 1
                    and m["id"] not in cmds_map
                    for m in my_rovers
                )
                if adj_loaded_miner:
                    waiting_carriers.append(c)
                    staying_occ.add(cpos)
                    cmds_map[c["id"]] = ("IDLE", 0)

        # Order remaining rovers:
        # 1. Endgame cargo returns & threatened high-cargo units
        # 2. Combat STANDARDs
        # 3. SCOUTs
        # 4. MINERs & CARRIERs
        unassigned = [r for r in my_rovers if r["id"] not in cmds_map]

        def rover_priority(r: dict):
            pos = r["y"] * W + r["x"]
            cap = rover_cargo_cap(cfg, my_lvls, r["cls"])
            cr = r["cargo"] / max(1, cap)
            hd = home_dist[pos]
            urgent = 1 if (r["cargo"] > 0 and rem <= hd + 3.0) else 0
            return (urgent, cr, r["cls"] == "STANDARD", r["cls"] == "SCOUT", -r["hp"])

        unassigned.sort(key=rover_priority, reverse=True)

        # Precompute rival vault raid eligibility
        rivals_alive = [p for p, info in players.items() if p != intel.me and info["alive"]]
        raid_target_vault = None
        if rivals_alive:
            best_rv = max(rivals_alive, key=lambda p: players[p]["bank"])
            if players[best_rv]["bank"] >= 90:
                vx, vy = intel.vaults[best_rv]
                # Only raid if few enemy defenders are visibly camping their vault
                guards = sum(1 for e in enemies if abs(e["x"] - vx) + abs(e["y"] - vy) <= 4)
                if guards <= 1:
                    raid_target_vault = vy * W + vx

        assigned_raid = 0
        assigned_hunters = 0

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

            # A. Endgame deposit deadline: MUST return if cargo > 0 and remaining turns tight
            if r["cargo"] > 0:
                # Can we reach deposit cell within rem turns?
                eff_hd = min(hd, shd) if shd < INF * 0.5 else hd
                if rem <= eff_hd + 2.5 and pos not in intel.deposit_cells:
                    if rem + 0.5 >= eff_hd:
                        if move_home(r, use_safe=(adj_threat[pos] == 0 and rem > eff_hd + 1.5)):
                            continue
                    else:
                        # Cannot reach home on foot! Try Endgame Relay Transfer to closer ally
                        closer = [
                            a for a in my_rovers
                            if a["id"] != rid and abs(a["x"] - r["x"]) + abs(a["y"] - r["y"]) <= cfg.get("transfer_range", 1)
                            and rover_cargo_cap(cfg, my_lvls, a["cls"]) - a["cargo"] >= 10
                            and home_dist[a["y"] * W + a["x"]] < hd
                        ]
                        if closer:
                            tgt_a = min(closer, key=lambda a: home_dist[a["y"] * W + a["x"]])
                            cmds_map[rid] = ("T", tgt_a["id"])
                            staying_occ.add(pos)
                            continue

            # B. Escape acute threat for non-combatants carrying cargo or wounded
            if cls != "STANDARD" and enemies:
                near_e_dist = min(abs(e["x"] - r["x"]) + abs(e["y"] - r["y"]) for e in enemies)
                danger_e = any(
                    abs(e["x"] - r["x"]) + abs(e["y"] - r["y"]) <= 2
                    and rover_atk(cfg, players[e["owner"]]["levels"], e["cls"]) >= 15
                    for e in enemies
                )
                if near_e_dist <= 2 and (danger_e or r["hp"] <= max_hp * 0.45 or cargo_ratio >= 0.35):
                    if move_home(r, use_safe=True):
                        continue

            # C. Full or high-cargo return (also if standing on home spawn tile with nothing to do)
            return_thresh = 0.84 if cls == "MINER" else (0.72 if cls == "CARRIER" else 0.78)
            if room <= 0 or (r["cargo"] > 0 and cargo_ratio >= return_thresh):
                if pos not in intel.deposit_cells or pos == intel.home_idx:
                    if move_home(r, use_safe=True):
                        continue

            # D. Miner -> adjacent waiting Carrier transfer (T)
            if cls == "MINER" and r["cargo"] >= 30:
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

            # E. Mine immediately if standing on worthwhile ore (including oil!) and safe
            cur_ore = intel.ore[pos]
            m_rate = rover_mine_rate(cfg, my_lvls, cls)
            if cls in ("MINER", "STANDARD") and room > 0 and cur_ore > 0 and m_rate > 0 and pos != intel.home_idx:
                # Only mine if we have time to bring it home
                if rem >= hd + 2:
                    # Wait: for STANDARD, only mine on spot if no urgent combat nearby
                    if cls == "MINER" or not home_threats:
                        cmds_map[rid] = ("X", 0)
                        staying_occ.add(pos)
                        intel.ore[pos] = max(0, cur_ore - min(room, m_rate))
                        reserved_targets.add(pos)
                        continue

            # F. Scout special role: scan dense unrevealed mine hazard zone (if SENSOR==0) or explore/unmapped portals
            if cls == "SCOUT":
                if (
                    sensor_lvl == 0
                    and turn - self.last_scan_turn >= 18
                    and bank >= cfg.get("scan_cost", 25) + 120
                    and rem > 80
                    and sum(1 for i in range(N) if not intel.ever_seen[i]) > N * 0.25
                ):
                    # Scan near center or rich ore cluster where miners are heading
                    if abs(r["x"] - intel.home[0]) + abs(r["y"] - intel.home[1]) >= 6:
                        cmds_map[rid] = ("R", 0)
                        bank -= cfg.get("scan_cost", 25)
                        self.last_scan_turn = turn
                        staying_occ.add(pos)
                        continue

                if not r["stuck"]:
                    blk = staying_occ | claimed_next
                    dist_f, first_f = nav.forward_dijkstra(pos, safe_costs, blk, use_portals=True)
                    # 1. Grab uncontested coins right nearby
                    best_coin = None
                    if room > 0:
                        for idx in range(N):
                            if intel.coins[idx] > 0 and idx not in reserved_targets and first_f[idx] >= 0:
                                sc = min(intel.coins[idx], room) / (1.0 + dist_f[idx])
                                if best_coin is None or sc > best_coin[0]:
                                    best_coin = (sc, idx)
                    if best_coin and best_coin[0] >= 5.0:
                        reserved_targets.add(best_coin[1])
                        if assign_move(r, first_f[best_coin[1]]):
                            continue

                    # 2. Step onto nearby unmapped portal to discover shortcut!
                    unmapped = intel.unmapped_portals()
                    best_p = None
                    for pidx in unmapped:
                        if first_f[pidx] >= 0 and dist_f[pidx] <= 12.0:
                            if best_p is None or dist_f[pidx] < best_p[0]:
                                best_p = (dist_f[pidx], pidx)
                    if best_p:
                        if assign_move(r, first_f[best_p[1]]):
                            continue

                    # 3. Highest information-gain frontier (prefer center early, then high ore priors)
                    best_fr = None
                    cx, cy = intel.center
                    for idx in range(N):
                        if intel.ever_seen[idx] or idx in reserved_targets or first_f[idx] < 0 or safe_costs[idx] >= INF:
                            continue
                        fg = intel.frontier_gain(idx)
                        if fg == 0 and intel.ore_prior[idx] == 0:
                            continue
                        x, y = idx % W, idx // W
                        d_center = abs(x - cx) + abs(y - cy)
                        center_w = 1.6 if turn <= 40 else 1.0
                        prior_bonus = 1.0 + intel.ore_prior[idx] * 0.015
                        sc = ((fg ** 1.2 + 0.5) * prior_bonus * center_w) / (1.5 + dist_f[idx] + 0.12 * d_center)
                        if best_fr is None or sc > best_fr[0]:
                            best_fr = (sc, idx)
                    if best_fr:
                        reserved_targets.add(best_fr[1])
                        if assign_move(r, first_f[best_fr[1]]):
                            continue

            # G. Carrier role: move toward fullest miners on the map or collect high-value coins
            if cls == "CARRIER" and not r["stuck"]:
                blk = staying_occ | claimed_next
                dist_f, first_f = nav.forward_dijkstra(pos, safe_costs, blk, use_portals=True)
                # Grab big dropped coins first
                best_coin = None
                if room > 0:
                    for idx in range(N):
                        if intel.coins[idx] > 0 and idx not in reserved_targets and first_f[idx] >= 0:
                            if rem >= dist_f[idx] + home_dist[idx] + 1:
                                sc = min(intel.coins[idx], room) / (1.0 + dist_f[idx] + 0.7 * home_dist[idx])
                                if best_coin is None or sc > best_coin[0]:
                                    best_coin = (sc, idx)
                if best_coin and best_coin[0] >= 4.0:
                    reserved_targets.add(best_coin[1])
                    if assign_move(r, first_f[best_coin[1]]):
                        continue

                # Seek miners with cargo (or mining far from home)
                miner_cands = [
                    m for m in my_rovers
                    if m["cls"] == "MINER" and (m["cargo"] >= 20 or home_dist[m["y"] * W + m["x"]] >= 6)
                ]
                best_m_step = None
                for m in miner_cands:
                    mx, my = m["x"], m["y"]
                    # Target an open neighbor of the miner
                    for d_n in range(4):
                        nx, ny = mx + DX[d_n], my + DY[d_n]
                        if 0 <= nx < W and 0 <= ny < H:
                            nidx = ny * W + nx
                            if first_f[nidx] >= 0 and dist_f[nidx] < INF * 0.5:
                                sc = (25.0 + m["cargo"] * 1.5) / (1.5 + dist_f[nidx])
                                if best_m_step is None or sc > best_m_step[0]:
                                    best_m_step = (sc, nidx)
                if best_m_step:
                    if assign_move(r, first_f[best_m_step[1]]):
                        continue
                if r["cargo"] > 0 and move_home(r, use_safe=True):
                    continue

            # H. Standard combat / defense / hunting / raiding role
            if cls == "STANDARD" and not r["stuck"]:
                # Compute combat-appropriate costs (ignore own threat slightly unless turret/outnumbered)
                c_costs = fast_costs
                blk = staying_occ | claimed_next
                dist_f, first_f = nav.forward_dijkstra(pos, c_costs, blk, use_portals=True)

                # 1. Defend home against incoming threats
                if home_threats:
                    tgt_e = min(home_threats, key=lambda e: dist_f[e["y"] * W + e["x"]] if first_f[e["y"] * W + e["x"]] >= 0 else 999)
                    epos = tgt_e["y"] * W + tgt_e["x"]
                    adj_cells = [
                        (dist_f[(tgt_e["y"] + DY[d]) * W + (tgt_e["x"] + DX[d])], (tgt_e["y"] + DY[d]) * W + (tgt_e["x"] + DX[d]))
                        for d in range(4)
                        if 0 <= tgt_e["x"] + DX[d] < W and 0 <= tgt_e["y"] + DY[d] < H
                        and first_f[(tgt_e["y"] + DY[d]) * W + (tgt_e["x"] + DX[d])] >= 0
                    ]
                    if adj_cells:
                        _, goal_c = min(adj_cells)
                        if assign_move(r, first_f[goal_c]):
                            continue

                # 2. Hunt high-value exposed enemies (high cargo, miners/carriers, wounded)
                if enemies and assigned_hunters < 5:
                    best_hunt = None
                    my_a = rover_atk(cfg, my_lvls, "STANDARD")
                    for e in enemies:
                        ex, ey = e["x"], e["y"]
                        e_idx = ey * W + ex
                        # Check nearest reachable adjacent square
                        best_adj = None
                        for d_n in range(4):
                            nx, ny = ex + DX[d_n], ey + DY[d_n]
                            if 0 <= nx < W and 0 <= ny < H:
                                nidx = ny * W + nx
                                if first_f[nidx] >= 0:
                                    if best_adj is None or dist_f[nidx] < best_adj[0]:
                                        best_adj = (dist_f[nidx], nidx)
                        if not best_adj or best_adj[0] > 14.0:
                            continue
                        # Avoid charging into enemy vault turrets or overwhelming enemy packs
                        if risk_cost[best_adj[1]] > 12.0 and r["hp"] < 120:
                            continue
                        val = enemy_kill_value(cfg, players, e, intel.home)
                        # Bonus if we kill quickly
                        if e["hp"] <= my_a * 2:
                            val *= 1.4
                        sc = val / (2.0 + best_adj[0])
                        if best_hunt is None or sc > best_hunt[0]:
                            best_hunt = (sc, best_adj[1])
                    if best_hunt and best_hunt[0] >= 8.5:
                        assigned_hunters += 1
                        if assign_move(r, first_f[best_hunt[1]]):
                            continue

                # 3. Opportunistic vault raid if healthy, low cargo, undefended rich enemy vault
                if (
                    raid_target_vault is not None
                    and assigned_raid < 2
                    and r["cargo"] <= 20
                    and r["hp"] >= 90
                    and rem >= 22
                    and first_f[raid_target_vault] >= 0
                    and dist_f[raid_target_vault] <= 18.0
                    and self.opp.style in ("economic", "defensive", "unknown")
                ):
                    assigned_raid += 1
                    if assign_move(r, first_f[raid_target_vault]):
                        continue

            # I. General Economic Mining / Coin / Unmapped Portal / Frontier Exploration (Miners, idle Standards, idle Scouts)
            if not r["stuck"]:
                blk = staying_occ | claimed_next
                dist_f, first_f = nav.forward_dijkstra(pos, safe_costs, blk, use_portals=True)
                target_res = evaluate_ore_targets(
                    intel, r, my_lvls, dist_f, safe_home_dist, risk_cost, reserved_targets, rem, allow_oil=True
                )
                if target_res:
                    t_idx, _ = target_res
                    reserved_targets.add(t_idx)
                    if t_idx != pos and first_f[t_idx] >= 0:
                        if assign_move(r, first_f[t_idx]):
                            continue

                # No reachable ore -> explore unmapped portals or frontier
                best_fr = None
                cx, cy = intel.center
                for idx in range(N):
                    if intel.ever_seen[idx] or idx in reserved_targets or first_f[idx] < 0 or safe_costs[idx] >= INF:
                        continue
                    fg = intel.frontier_gain(idx)
                    if fg == 0 and intel.ore_prior[idx] == 0:
                        continue
                    x, y = idx % W, idx // W
                    prior_b = 1.0 + intel.ore_prior[idx] * 0.02
                    sc = ((fg ** 1.15 + 0.4) * prior_b) / (1.5 + dist_f[idx] + 0.1 * (abs(x - cx) + abs(y - cy)))
                    if best_fr is None or sc > best_fr[0]:
                        best_fr = (sc, idx)
                if best_fr:
                    reserved_targets.add(best_fr[1])
                    if assign_move(r, first_f[best_fr[1]]):
                        continue

                # If still idle with cargo, bank it!
                if r["cargo"] > 0 and pos not in intel.deposit_cells:
                    if move_home(r, use_safe=True):
                        continue
                # If standing on home spawn tile when we want to spawn, step off!
                if pos == intel.home_idx and spawn_cmd is not None:
                    for d_n in range(4):
                        nx, ny = r["x"] + DX[d_n], r["y"] + DY[d_n]
                        if 0 <= nx < W and 0 <= ny < H:
                            nidx = ny * W + nx
                            if safe_costs[nidx] < INF and nidx not in staying_occ and nidx not in claimed_next:
                                if assign_move(r, d_n):
                                    break

            # Otherwise rover stays put
            if rid not in cmds_map:
                staying_occ.add(pos)

        # Verify zero friendly bounces / spawn-blocking through exact engine step-3 simulation
        verified_cmds = nav.simulate_and_fix_moves(
            my_rovers, enemies, cmds_map, fast_costs, want_spawn_clear=(spawn_cmd is not None)
        )

        # Check if home will actually be empty after verified moves before emitting S
        home_occupied_after = False
        for r in my_rovers + enemies:
            pos = r["y"] * W + r["x"]
            act = verified_cmds.get(r["id"])
            if r["owner"] == intel.me and act and act[0] == "M" and not r["stuck"]:
                d = act[1]
                dest = pos + DY[d] * W + DX[d]
                # Check portal warp
                p_ex = intel.portal_partner[dest]
                if p_ex >= 0:
                    dest = p_ex
                if dest == intel.home_idx:
                    home_occupied_after = True
            else:
                if pos == intel.home_idx:
                    home_occupied_after = True

        # Format output commands
        out: list[str] = []
        if up_cmd:
            out.append(f"U {up_cmd}")
        if spawn_cmd and not home_occupied_after:
            # Verify bank after upgrade (Step 1) + estimated deposits? Actually keep spawn safe using start bank - up_cost,
            # OR also deposits from rovers ending within deposit_range!
            up_c = cfg.get(f"up_cost_{my_lvls[up_cmd] + 1}", 0) if up_cmd else 0
            eff_bank = bank - up_c
            # Check guaranteed deposits this turn from rovers ending in deposit_cells
            for r in my_rovers:
                if r["cargo"] > 0:
                    pos = r["y"] * W + r["x"]
                    act = verified_cmds.get(r["id"])
                    end_pos = pos
                    if act and act[0] == "M" and not r["stuck"]:
                        d = act[1]
                        ent = pos + DY[d] * W + DX[d]
                        p_ex = intel.portal_partner[ent]
                        end_pos = p_ex if p_ex >= 0 else ent
                    if end_pos in intel.deposit_cells and r["id"] not in doomed_rids:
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
