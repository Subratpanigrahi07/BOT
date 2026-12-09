"""Ultra-fast flat-indexed navigation, reverse distance fields, and exact collision resolver."""
from __future__ import annotations
import heapq
from map_intel import MapIntel, UNKNOWN, OPEN, ROCK, OIL, PORTAL, MINE

INF = 1e9
# Engine direction order: 0:N, 1:E, 2:S, 3:W
DX = (0, 1, 0, -1)
DY = (-1, 0, 1, 0)
DIR_NAMES = ("N", "E", "S", "W")


class NavEngine:
    def __init__(self, intel: MapIntel):
        self.intel = intel
        self.W = intel.W
        self.H = intel.H
        self.N = intel.N
        # Precompute 4 neighbors for every cell once
        self.neighbors = []
        for idx in range(self.N):
            x, y = idx % self.W, idx // self.W
            nbs = []
            for d in range(4):
                nx, ny = x + DX[d], y + DY[d]
                if 0 <= nx < self.W and 0 <= ny < self.H:
                    nbs.append((d, ny * self.W + nx))
            self.neighbors.append(tuple(nbs))

        # Track last positions per rover id to prevent 2-step oscillation
        self.prev_pos: dict[int, int] = {}
        self.prev2_pos: dict[int, int] = {}

    def build_step_costs(self, sensor_lvl: int, risk_arr: list[float] | None = None, avoid_home_tile: bool = False) -> list[float]:
        """Cost to ENTER cell `i`."""
        intel = self.intel
        N = self.N
        eff = intel.inferred_tile
        obs = intel.tile
        suspect = intel.suspect_mine
        costs = [1.0] * N
        unknown_pen = 1.32 if sensor_lvl == 0 else 1.15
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
            # Prefer using adjacent 4 deposit tiles so vault remains open for spawning
            costs[intel.home_idx] += 0.85
        return costs

    def reverse_field(
        self,
        goal_cells: list[tuple[int, float]],
        enter_costs: list[float],
        use_portals: bool = True,
    ) -> tuple[list[float], list[int]]:
        """Multi-source reverse Dijkstra: returns (dist_to_goal, best_first_dir) for every cell."""
        N = self.N
        dist = [INF] * N
        best_dir = [-1] * N
        partners = self.intel.inferred_partner
        # Build reverse portal map: if stepping onto `ent` teleports to `exit`,
        # then in reverse from `exit` we can reach `ent` (Wait: reverse of neighbor -> ent -> exit!)
        rev_portal = [[] for _ in range(N)]
        if use_portals:
            for ent in range(N):
                ex = partners[ent]
                if ex >= 0 and enter_costs[ent] < INF and enter_costs[ex] < INF:
                    rev_portal[ex].append(ent)

        pq = []
        for g, init_d in goal_cells:
            if enter_costs[g] < INF and init_d < dist[g]:
                dist[g] = init_d
                heapq.heappush(pq, (init_d, g))

        nbs_all = self.neighbors
        heappop = heapq.heappop
        heappush = heapq.heappush

        while pq:
            d, cur = heappop(pq)
            if d > dist[cur]:
                continue
            # Regular reverse step: predecessor `u` moves via direction `d_move` into `cur`
            # Cost of moving `u -> cur` is enter_costs[cur] (assuming cur is NOT a portal that warps elsewhere!)
            if not (use_portals and partners[cur] >= 0):
                step_cost = enter_costs[cur]
                if step_cost < INF:
                    nd = d + step_cost
                    for d_rev, u in nbs_all[cur]:
                        if enter_costs[u] >= INF:
                            continue
                        if nd + 1e-9 < dist[u]:
                            dist[u] = nd
                            # u -> cur is opposite of cur -> u: (d_rev ^ 2)
                            best_dir[u] = d_rev ^ 2
                            heappush(pq, (nd, u))
            # Reverse portal teleport: some `ent` warped onto `cur`! So predecessor `u` stepped onto `ent`
            if use_portals and rev_portal[cur]:
                c_cur = enter_costs[cur]
                if c_cur < INF:
                    for ent in rev_portal[cur]:
                        nd = d + c_cur + 0.04
                        for d_rev, u in nbs_all[ent]:
                            if enter_costs[u] >= INF:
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
        """Single-source forward Dijkstra using flat arrays; returns (dist, first_dir)."""
        N = self.N
        dist = [INF] * N
        first = [-1] * N
        dist[start] = 0.0
        pq = [(0.0, start)]
        partners = self.intel.inferred_partner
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
                dest = partners[ent] if (use_portals and partners[ent] >= 0) else ent
                if dest != ent and (dest in blk or enter_costs[dest] >= INF):
                    dest = ent
                nd = d + enter_costs[dest]
                if dest != ent:
                    nd += 0.04
                if nd + 1e-9 < dist[dest]:
                    dist[dest] = nd
                    first[dest] = dir_idx if cur == start else fc
                    if nd < max_dist:
                        heappush(pq, (nd, dest))
        return dist, first

    def step_toward_target(
        self,
        start: int,
        target: int,
        enter_costs: list[float],
        blocked: set[int] | None = None,
        use_portals: bool = True,
    ) -> int:
        """Early-stopping A* / Dijkstra to a single target cell; returns first dir (0..3) or -1."""
        if start == target:
            return -1
        W = self.W
        tx, ty = target % W, target // W
        sx, sy = start % W, start // W
        # Only use admissible Manhattan heuristic if no portals could shortcut
        use_h = not (use_portals and self.intel.known_portal_cells)
        N = self.N
        g_score = [INF] * N
        first = [-1] * N
        g_score[start] = 0.0
        h0 = (abs(sx - tx) + abs(sy - ty)) if use_h else 0.0
        pq = [(h0, 0.0, start)]
        partners = self.intel.inferred_partner
        nbs_all = self.neighbors
        blk = blocked or set()
        heappop = heapq.heappop
        heappush = heapq.heappush

        while pq:
            _, d, cur = heappop(pq)
            if cur == target:
                return first[cur]
            if d > g_score[cur]:
                continue
            fc = first[cur]
            for dir_idx, ent in nbs_all[cur]:
                if ent in blk or enter_costs[ent] >= INF:
                    continue
                dest = partners[ent] if (use_portals and partners[ent] >= 0) else ent
                if dest != ent and (dest in blk or enter_costs[dest] >= INF):
                    dest = ent
                nd = d + enter_costs[dest] + (0.04 if dest != ent else 0.0)
                if nd + 1e-9 < g_score[dest]:
                    g_score[dest] = nd
                    first[dest] = dir_idx if cur == start else fc
                    h = (abs(dest % W - tx) + abs(dest // W - ty)) if use_h else 0.0
                    heappush(pq, (nd + h, nd, dest))
        return -1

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
        """Choose best valid movement direction along a reverse distance field (with anti-oscillation & portal check)."""
        best = None
        partners = self.intel.inferred_partner
        cur_d = field_dist[pos]
        prev = self.prev_pos.get(rid, -1)
        prev2 = self.prev2_pos.get(rid, -1)
        av = avoid_cells or set()
        for dir_idx, ent in self.neighbors[pos]:
            if enter_costs[ent] >= INF or ent in staying_occ or ent in av:
                continue
            dest = partners[ent] if partners[ent] >= 0 else ent
            if dest != ent and (dest in staying_occ or dest in claimed_next or enter_costs[dest] >= INF):
                # Portal exit blocked -> would stay on ent
                dest = ent
            if dest in staying_occ or dest in claimed_next or dest in av:
                continue
            # Also check swap: don't swap with a rover that moved from dest -> pos? Handled in exact resolver too.
            nd = enter_costs[dest] + field_dist[dest]
            if dest == prev or dest == prev2:
                nd += 0.45
            if best is None or nd < best[0]:
                best = (nd, dir_idx, dest)
        if best is not None and (best[1] >= 0) and (best[0] < cur_d + 2.5 or cur_d >= INF):
            return best[1]
        return -1

    def simulate_and_fix_moves(
        self,
        my_rovers: list[dict],
        enemies: list[dict],
        rover_cmds: dict[int, tuple[str, int]],
        enter_costs: list[float],
        want_spawn_clear: bool = False,
    ) -> dict[int, tuple[str, int]]:
        """
        Simulate exact engine step-3 collision & portal rules (`game.hpp:492-538`)
        so friendly moves NEVER bounce or accidentally block spawns/portals.
        rover_cmds: rid -> (kind, arg) where kind in {'M','X','A','T','R','IDLE'}.
        """
        W = self.W
        partners = self.intel.portal_partner
        all_rovers = my_rovers + enemies
        start_occ = {}
        for r in all_rovers:
            start_occ[r["y"] * W + r["x"]] = r["id"]

        # Iteratively verify our moves against each other and stationary enemies
        cmds = dict(rover_cmds)
        for _pass in range(6):
            tx = {}
            ty_moving = {}
            for r in all_rovers:
                rid = r["id"]
                pos = r["y"] * W + r["x"]
                act = cmds.get(rid)
                if r["owner"] == self.intel.me and act and act[0] == "M" and not r["stuck"]:
                    d = act[1]
                    nx, ny = r["x"] + DX[d], r["y"] + DY[d]
                    if 0 <= nx < W and 0 <= ny < self.H and enter_costs[ny * W + nx] < INF:
                        tx[rid] = ny * W + nx
                        ty_moving[rid] = True
                        continue
                tx[rid] = pos
                ty_moving[rid] = False

            # Detect bounces (exact engine fixed-point loop)
            bounced_my = []
            claims = {}
            for rid, dst in tx.items():
                claims[dst] = claims.get(dst, 0) + 1
            for r in my_rovers:
                rid = r["id"]
                if not ty_moving[rid]:
                    continue
                pos = r["y"] * W + r["x"]
                dst = tx[rid]
                bounce = claims[dst] > 1
                if not bounce and dst in start_occ:
                    j_id = start_occ[dst]
                    if j_id != rid and ty_moving.get(j_id, False) and tx[j_id] == pos:
                        bounce = True
                if bounce:
                    bounced_my.append(r)

            if not bounced_my:
                # Check if a moving rover blocks home vault when we want to spawn
                if want_spawn_clear:
                    h_idx = self.intel.home_idx
                    for r in my_rovers:
                        rid = r["id"]
                        if ty_moving[rid] and tx[rid] == h_idx:
                            bounced_my.append(r)
                            break
                if not bounced_my:
                    break

            # Reroute the lowest-cargo / lowest-priority bounced rover to an open neighbor or IDLE
            bounced_my.sort(key=lambda r: (r["cargo"], r["hp"]))
            r_fix = bounced_my[0]
            rid = r_fix["id"]
            pos = r_fix["y"] * W + r_fix["x"]
            # Find occupied cells by non-bouncing rovers
            taken = {tx[o["id"]] for o in all_rovers if o["id"] != rid}
            if want_spawn_clear:
                taken.add(self.intel.home_idx)
            alt_dir = -1
            for d, ent in self.neighbors[pos]:
                if enter_costs[ent] < INF and ent not in taken:
                    # Don't head-on swap with someone moving into pos
                    j_id = start_occ.get(ent)
                    if j_id is not None and ty_moving.get(j_id, False) and tx[j_id] == pos:
                        continue
                    alt_dir = d
                    break
            if alt_dir >= 0:
                cmds[rid] = ("M", alt_dir)
            else:
                # Try mining if standing on ore, else IDLE
                if self.intel.ore[pos] > 0 and r_fix["cls"] != "CARRIER":
                    cmds[rid] = ("X", 0)
                else:
                    cmds[rid] = ("IDLE", 0)
        return cmds

    def update_history(self, my_rovers: list[dict]):
        W = self.W
        alive_ids = set()
        for r in my_rovers:
            rid = r["id"]
            alive_ids.add(rid)
            pos = r["y"] * W + r["x"]
            if rid in self.prev_pos and self.prev_pos[rid] != pos:
                self.prev2_pos[rid] = self.prev_pos[rid]
            self.prev_pos[rid] = pos
        for rid in list(self.prev_pos.keys()):
            if rid not in alive_ids:
                self.prev_pos.pop(rid, None)
                self.prev2_pos.pop(rid, None)
