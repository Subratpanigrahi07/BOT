"""Ultra-fast flat-indexed navigation, reverse distance fields, and exact collision resolver."""
from __future__ import annotations
import heapq
from map_intel import MapIntel, UNKNOWN, OPEN, ROCK, OIL, PORTAL, MINE

INF = 1e9
DX = (0, 1, 0, -1)
DY = (-1, 0, 1, 0)
DIR_NAMES = ("N", "E", "S", "W")


class NavEngine:
    def __init__(self, intel: MapIntel):
        self.intel = intel
        self.W = intel.W
        self.H = intel.H
        self.N = intel.N
        self.neighbors = []
        for idx in range(self.N):
            x, y = idx % self.W, idx // self.W
            nbs = []
            for d in range(4):
                nx, ny = x + DX[d], y + DY[d]
                if 0 <= nx < self.W and 0 <= ny < self.H:
                    nbs.append((d, ny * self.W + nx))
            self.neighbors.append(tuple(nbs))

        self.prev_pos: dict[int, int] = {}
        self.prev2_pos: dict[int, int] = {}
        self.stagnant_turns: dict[int, int] = {}
        self.last_cargo: dict[int, int] = {}

    def build_step_costs(self, sensor_lvl: int, risk_arr: list[float] | None = None, avoid_home_tile: bool = False) -> list[float]:
        intel = self.intel
        N = self.N
        eff = intel.inferred_tile
        obs = intel.tile
        suspect = intel.suspect_mine
        costs = [1.0] * N
        unknown_pen = 1.28 if sensor_lvl == 0 else 1.12
        for i in range(N):
            t = obs[i]
            if t == ROCK or t == MINE:
                costs[i] = INF
                continue
            if t == UNKNOWN:
                it = eff[i]
                if it == ROCK:
                    costs[i] = INF
                    continue
                elif it == OIL:
                    c = 2.08
                elif it == PORTAL:
                    c = 1.04
                elif it == OPEN:
                    c = 1.02
                else:
                    c = unknown_pen
            elif t == OIL:
                c = 2.08
            elif t == PORTAL:
                c = 1.03
            else:
                c = 1.0
            if suspect[i] and sensor_lvl == 0:
                c += 2.2
            if risk_arr is not None:
                c += risk_arr[i]
            costs[i] = c
        if avoid_home_tile:
            costs[intel.home_idx] += 0.85
        return costs

    def reverse_field(
        self,
        goal_cells: list[tuple[int, float]],
        enter_costs: list[float],
        use_portals: bool = True,
        blocked: set[int] | None = None,
    ) -> tuple[list[float], list[int]]:
        N = self.N
        dist = [INF] * N
        best_dir = [-1] * N
        partners = self.intel.inferred_partner
        cooldown = self.intel.portal_cooldown
        cur_t = self.intel.cur_turn
        blk = blocked or set()
        rev_portal = [[] for _ in range(N)]
        if use_portals:
            for ent in range(N):
                ex = partners[ent]
                if ex >= 0 and cooldown.get(ent, -1) < cur_t and ent not in blk and ex not in blk and enter_costs[ent] < INF and enter_costs[ex] < INF:
                    rev_portal[ex].append(ent)

        pq = []
        for g, init_d in goal_cells:
            if g not in blk and enter_costs[g] < INF and init_d < dist[g]:
                dist[g] = init_d
                heapq.heappush(pq, (init_d, g))

        nbs_all = self.neighbors
        heappop = heapq.heappop
        heappush = heapq.heappush

        while pq:
            d, cur = heappop(pq)
            if d > dist[cur]:
                continue
            if not (use_portals and partners[cur] >= 0):
                step_cost = enter_costs[cur]
                if step_cost < INF:
                    nd = d + step_cost
                    for d_rev, u in nbs_all[cur]:
                        if u in blk or enter_costs[u] >= INF:
                            continue
                        if nd + 1e-9 < dist[u]:
                            dist[u] = nd
                            best_dir[u] = d_rev ^ 2
                            heappush(pq, (nd, u))
            if use_portals and rev_portal[cur]:
                c_cur = enter_costs[cur]
                if c_cur < INF:
                    for ent in rev_portal[cur]:
                        nd = d + c_cur + 0.04
                        for d_rev, u in nbs_all[ent]:
                            if u in blk or enter_costs[u] >= INF:
                                continue
                            if nd + 1e-9 < dist[u]:
                                dist[u] = nd
                                best_dir[u] = d_rev ^ 2
                                heappush(pq, (nd, u))
        return dist, best_dir

    def forward_dijkstra(
        self,
        start: int,
        enter_costs: list[float],
        blocked: set[int] | None = None,
        use_portals: bool = True,
        max_dist: float = INF,
    ) -> tuple[list[float], list[int]]:
        """Fast flat-indexed bounded Dijkstra."""
        N = self.N
        dist = [INF] * N
        first = [-1] * N
        dist[start] = 0.0
        pq = [(0.0, start)]
        partners = self.intel.inferred_partner
        cooldown = self.intel.portal_cooldown
        cur_t = self.intel.cur_turn
        nbs_all = self.neighbors
        blk = blocked or set()
        heappop = heapq.heappop
        heappush = heapq.heappush

        while pq:
            d, cur = heappop(pq)
            if d > dist[cur] or d > max_dist:
                continue
            fc = first[cur]
            for dir_idx, ent in nbs_all[cur]:
                if ent in blk or enter_costs[ent] >= INF:
                    continue
                p_ex = partners[ent] if (use_portals and cooldown.get(ent, -1) < cur_t) else -1
                if p_ex >= 0:
                    # Stepping onto a portal whose exit is blocked fails to warp & triggers warning
                    if p_ex in blk or enter_costs[p_ex] >= INF:
                        continue
                    dest = p_ex
                    nd = d + enter_costs[dest] + 0.04
                else:
                    dest = ent
                    nd = d + enter_costs[dest]
                if nd + 1e-9 < dist[dest]:
                    dist[dest] = nd
                    first[dest] = dir_idx if cur == start else fc
                    if nd < max_dist:
                        heappush(pq, (nd, dest))
        return dist, first

    def best_dir_from_field(
        self,
        rid: int,
        pos: int,
        field_dist: list[float],
        enter_costs: list[float],
        staying_occ: set[int],
        claimed_next: set[int],
        avoid_cells: set[int] | None = None,
    ) -> int:
        best = None
        partners = self.intel.inferred_partner
        cooldown = self.intel.portal_cooldown
        cur_t = self.intel.cur_turn
        cur_d = field_dist[pos]
        prev = self.prev_pos.get(rid, -1)
        prev2 = self.prev2_pos.get(rid, -1)
        av = avoid_cells or set()
        for dir_idx, ent in self.neighbors[pos]:
            if enter_costs[ent] >= INF or ent in staying_occ or ent in av:
                continue
            p_ex = partners[ent] if cooldown.get(ent, -1) < cur_t else -1
            if p_ex >= 0:
                if p_ex in staying_occ or p_ex in claimed_next or enter_costs[p_ex] >= INF or p_ex in av:
                    continue
                dest = p_ex
            else:
                dest = ent
            if dest in staying_occ or dest in claimed_next or dest in av:
                continue
            nd = enter_costs[dest] + field_dist[dest]
            if dest == prev or dest == prev2:
                nd += 0.45
            if best is None or nd < best[0]:
                best = (nd, dir_idx, dest)
        if best is not None and best[1] >= 0 and (best[0] < cur_d + 2.5 or cur_d >= INF):
            return best[1]
        return -1

    def simulate_and_fix_moves(
        self,
        my_rovers: list[dict],
        enemies: list[dict],
        rover_cmds: dict[int, tuple[str, int]],
        enter_costs: list[float],
        want_spawn_clear: bool = False,
        priority_map: dict[int, float] | None = None,
    ) -> tuple[dict[int, tuple[str, int]], dict[int, int]]:
        """
        Simulate exact engine Step 3 (movement collisions, swaps, AND portal warps)
        and resolve conflicts by pushing lower-priority IDLE blockers or rerouting.
        Returns (fixed_cmds, final_positions_by_id).
        """
        W, H = self.W, self.H
        partners = self.intel.portal_partner
        all_rovers = my_rovers + enemies
        by_id = {r["id"]: r for r in all_rovers}
        start_pos = {r["id"]: r["y"] * W + r["x"] for r in all_rovers}
        start_occ = {pos: rid for rid, pos in start_pos.items()}
        pmap = priority_map or {}

        cmds = dict(rover_cmds)
        for _pass in range(8):
            tx = {}
            moving = {}
            for r in all_rovers:
                rid = r["id"]
                pos = start_pos[rid]
                act = cmds.get(rid)
                if r["owner"] == self.intel.me and act and act[0] == "M" and not r["stuck"]:
                    d = act[1]
                    nx, ny = r["x"] + DX[d], r["y"] + DY[d]
                    if 0 <= nx < W and 0 <= ny < H and enter_costs[ny * W + nx] < INF:
                        tx[rid] = ny * W + nx
                        moving[rid] = True
                        continue
                tx[rid] = pos
                moving[rid] = False

            # Iterative bounce detection
            bounced_ids = set()
            while True:
                changed = False
                claims = {}
                for rid, dst in tx.items():
                    claims[dst] = claims.get(dst, 0) + 1
                for r in my_rovers:
                    rid = r["id"]
                    if not moving[rid]:
                        continue
                    dst = tx[rid]
                    pos = start_pos[rid]
                    bounce = claims[dst] > 1
                    if not bounce:
                        j_id = start_occ.get(dst)
                        if j_id is not None and j_id != rid and moving.get(j_id, False) and tx[j_id] == pos:
                            bounce = True
                    if bounce:
                        bounced_ids.add(rid)
                        tx[rid] = pos
                        moving[rid] = False
                        changed = True
                if not changed:
                    break

            # Simulate Step 3b portal warps to detect blocked portal exits
            occ_after_move = {tx[r["id"]] for r in all_rovers}
            blocked_portal_ids = set()
            for r in my_rovers:
                rid = r["id"]
                if moving[rid]:
                    c = tx[rid]
                    ex = partners[c]
                    if ex >= 0:
                        if ex in occ_after_move:
                            blocked_portal_ids.add(rid)
                        else:
                            occ_after_move.discard(c)
                            occ_after_move.add(ex)
                            tx[rid] = ex

            spawn_blocker = None
            if want_spawn_clear:
                h_idx = self.intel.home_idx
                for r in my_rovers:
                    if tx[r["id"]] == h_idx:
                        spawn_blocker = r["id"]
                        break

            problem_ids = bounced_ids | blocked_portal_ids
            if spawn_blocker is not None:
                problem_ids.add(spawn_blocker)
            if not problem_ids:
                return cmds, tx

            # Try to resolve ONE conflict per pass
            # Check if a bounced mover hit a friendly IDLE rover (or swap with lower-priority mover)
            resolved = False
            # Compute target destinations originally requested before bounce
            req_dest = {}
            for r in my_rovers:
                rid = r["id"]
                act = cmds.get(rid)
                if act and act[0] == "M" and not r["stuck"]:
                    req_dest[rid] = start_pos[rid] + DY[act[1]] * W + DX[act[1]]

            for rid in sorted(problem_ids, key=lambda x: pmap.get(x, 0.0), reverse=True):
                if rid in bounced_ids and rid in req_dest:
                    dst = req_dest[rid]
                    blocker_id = start_occ.get(dst)
                    if blocker_id is not None and blocker_id in by_id and by_id[blocker_id]["owner"] == self.intel.me:
                        b_rover = by_id[blocker_id]
                        b_act = cmds.get(blocker_id)
                        b_can_yield = (not b_rover["stuck"]) and (not b_act or b_act[0] in ("IDLE", "M"))
                        if b_can_yield and pmap.get(rid, 0.0) >= pmap.get(blocker_id, 0.0):
                            # Move the blocker to a free adjacent cell (not start_pos[rid])
                            taken = {tx[o["id"]] for o in all_rovers if o["id"] != blocker_id}
                            taken.add(dst)
                            if want_spawn_clear:
                                taken.add(self.intel.home_idx)
                            b_pos = start_pos[blocker_id]
                            for d_alt, ent in self.neighbors[b_pos]:
                                if ent != start_pos[rid] and enter_costs[ent] < INF and ent not in taken:
                                    # Also avoid portal exit conflict
                                    ex = partners[ent]
                                    if ex >= 0 and (ex in taken or enter_costs[ex] >= INF):
                                        continue
                                    cmds[blocker_id] = ("M", d_alt)
                                    resolved = True
                                    break
                            if resolved:
                                break

            if resolved:
                continue

            # Otherwise reroute the lowest-priority problematic rover
            fix_rid = min(problem_ids, key=lambda x: (pmap.get(x, 0.0), by_id[x]["cargo"], by_id[x]["hp"]))
            r_fix = by_id[fix_rid]
            pos = start_pos[fix_rid]
            taken = {tx[o["id"]] for o in all_rovers if o["id"] != fix_rid}
            if want_spawn_clear:
                taken.add(self.intel.home_idx)
            alt_dir = -1
            if not r_fix["stuck"]:
                for d_alt, ent in self.neighbors[pos]:
                    if enter_costs[ent] < INF and ent not in taken:
                        j_id = start_occ.get(ent)
                        if j_id is not None and moving.get(j_id, False) and tx[j_id] == pos:
                            continue
                        ex = partners[ent]
                        if ex >= 0 and (ex in taken or enter_costs[ex] >= INF):
                            continue
                        alt_dir = d_alt
                        break
            if alt_dir >= 0:
                cmds[fix_rid] = ("M", alt_dir)
            elif self.intel.ore[pos] > 0 and r_fix["cls"] != "CARRIER" and fix_rid not in blocked_portal_ids:
                cmds[fix_rid] = ("X", 0)
            else:
                cmds[fix_rid] = ("IDLE", 0)

        # Fallback final end positions
        final_pos = {}
        for r in all_rovers:
            rid = r["id"]
            pos = start_pos[rid]
            act = cmds.get(rid)
            if r["owner"] == self.intel.me and act and act[0] == "M" and not r["stuck"]:
                ent = pos + DY[act[1]] * W + DX[act[1]]
                ex = partners[ent]
                final_pos[rid] = ex if ex >= 0 else ent
            else:
                final_pos[rid] = pos
        return cmds, final_pos

    def update_history(self, my_rovers: list[dict]):
        W = self.W
        alive_ids = set()
        for r in my_rovers:
            rid = r["id"]
            alive_ids.add(rid)
            pos = r["y"] * W + r["x"]
            prev = self.prev_pos.get(rid, -1)
            if prev >= 0 and prev != pos:
                self.prev2_pos[rid] = prev
                self.stagnant_turns[rid] = 0
            else:
                if self.last_cargo.get(rid, r["cargo"]) == r["cargo"]:
                    self.stagnant_turns[rid] = self.stagnant_turns.get(rid, 0) + 1
                else:
                    self.stagnant_turns[rid] = 0
            self.prev_pos[rid] = pos
            self.last_cargo[rid] = r["cargo"]
        for rid in list(self.prev_pos.keys()):
            if rid not in alive_ids:
                self.prev_pos.pop(rid, None)
                self.prev2_pos.pop(rid, None)
                self.stagnant_turns.pop(rid, None)
                self.last_cargo.pop(rid, None)
