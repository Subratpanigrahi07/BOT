#!/usr/bin/env python3
"""Sparring Opponent: Elite Economic Forge (Miners + Carriers + Scouts + Transfers)."""
import heapq, math, sys
from collections import deque

DIRS = (("N", 0, -1), ("E", 1, 0), ("S", 0, 1), ("W", -1, 0))
UPGRADES = ("CARGO", "DRILL", "ARMOR", "WEAPON", "SENSOR")

def read_block():
    out = []
    for raw in sys.stdin:
        s = raw.strip()
        if s == "END": return out
        out.append(s)
    sys.exit(0)

def md(a, b): return abs(a[0] - b[0]) + abs(a[1] - b[1])

class ForgeBot:
    def __init__(self):
        it = iter(read_block())
        _, me, P, w, h, mt = next(it).split()
        self.me, self.P, self.W, self.H, self.max_turns = int(me), int(P), int(w), int(h), int(mt)
        self.cfg = {}
        for _ in range(int(next(it).split()[1])):
            k, v = next(it).split(); self.cfg[k] = int(v)
        self.vaults = {}
        for _ in range(int(next(it).split()[1])):
            p, x, y = map(int, next(it).split()); self.vaults[p] = (x, y)
        self.home = self.vaults[self.me]
        self.tile, self.ore, self.coins = {}, {}, {}
        self.portals = {}
        self.turn = 0

    def read_turn(self):
        it = iter(read_block())
        self.turn = int(next(it).split()[1])
        self.players = {}
        for _ in range(int(next(it).split()[1])):
            row = list(map(int, next(it).split()))
            self.players[row[0]] = {"bank": row[1], "alive": row[2], "levels": dict(zip(UPGRADES, row[3:8]))}
        self.mine, self.enemies = [], []
        for _ in range(int(next(it).split()[1])):
            rid, own, x, y, hp, cargo, cls, stuck = next(it).split()
            r = {"id": int(rid), "owner": int(own), "x": int(x), "y": int(y), "hp": int(hp),
                 "cargo": int(cargo), "cls": cls, "stuck": stuck == "1"}
            (self.mine if r["owner"] == self.me else self.enemies).append(r)
        for _ in range(int(next(it).split()[1])):
            x, y, t, o, c = next(it).split(); p = (int(x), int(y))
            self.tile[p] = t; self.ore[p] = int(o); self.coins[p] = int(c)
        for _ in range(int(next(it).split()[1])):
            ax, ay, bx, by = map(int, next(it).split())
            self.portals[(ax, ay)] = (bx, by); self.portals[(bx, by)] = (ax, ay)
        for _ in range(int(next(it).split()[1])):
            next(it)

    def lvl(self, n): return self.players[self.me]["levels"][n]
    def stat(self, c, k): return 100 if c == "STANDARD" else self.cfg.get(f"{c.lower()}_{k}", 0)
    def cap(self, r): return max(1, (self.cfg["base_cargo"] + self.cfg["up_cargo"]*self.lvl("CARGO")) * self.stat(r["cls"], "cargo") // 100)
    def rate(self, r): return max(0, (self.cfg["base_mine"] + self.cfg["up_mine"]*self.lvl("DRILL")) * self.stat(r["cls"], "mine") // 100)
    def atk(self, r): return max(0, (self.cfg["base_attack"] + self.cfg["up_attack"]*self.lvl("WEAPON")) * self.stat(r["cls"], "attack") // 100)
    def cost(self, c): return self.cfg["spawn_cost"] if c == "STANDARD" else self.cfg[f"{c.lower()}_cost"]

    def bfs_from(self, goals, blocked):
        dist = {}; first = {}
        q = deque()
        for g in goals:
            if g not in blocked and self.tile.get(g) not in ("#", "H"):
                dist[g] = 0; first[g] = g; q.append(g)
        return dist

    def step_toward(self, start, goal_fn, blocked):
        if goal_fn(start): return None
        dist = {start: 0.0}; first = {start: None}
        pq = [(0.0, start)]
        while pq:
            d, cur = heapq.heappop(pq)
            if d > dist[cur]: continue
            if cur != start and goal_fn(cur):
                return first[cur]
            for name, dx, dy in DIRS:
                nx, ny = cur[0] + dx, cur[1] + dy
                if not (0 <= nx < self.W and 0 <= ny < self.H): continue
                ent = (nx, ny)
                if ent in blocked: continue
                t = self.tile.get(ent)
                if t in ("#", "H"): continue
                dest = self.portals.get(ent, ent)
                if dest in blocked or self.tile.get(dest) in ("#", "H"):
                    dest = ent
                c = 2.0 if t == "~" else (1.3 if t is None else 1.0)
                nd = d + c
                if nd < dist.get(dest, 1e9):
                    dist[dest] = nd
                    first[dest] = name if cur == start else first[cur]
                    heapq.heappush(pq, (nd, dest))
        return None

    def decide(self):
        cmds = []
        bank = self.players[self.me]["bank"]
        rem = self.max_turns - self.turn
        miners = [r for r in self.mine if r["cls"] == "MINER"]
        carriers = [r for r in self.mine if r["cls"] == "CARRIER"]
        scouts = [r for r in self.mine if r["cls"] == "SCOUT"]
        occ = {(r["x"], r["y"]) for r in self.mine + self.enemies}
        res_ore = set()

        # Economic build: 1 Scout -> Miners + Carriers -> DRILL -> SENSOR -> CARGO
        did_up = False
        if rem > 45:
            if self.lvl("DRILL") < 3 and len(miners) >= (2, 4, 6)[self.lvl("DRILL")]:
                c = self.cfg[f"up_cost_{self.lvl('DRILL')+1}"]
                if bank >= c: cmds.append("U DRILL"); bank -= c; did_up = True
            elif self.lvl("SENSOR") == 0 and len(self.mine) >= 5 and bank >= self.cfg["up_cost_1"]:
                cmds.append("U SENSOR"); bank -= self.cfg["up_cost_1"]; did_up = True
            elif self.lvl("CARGO") < 2 and len(carriers) >= 2 and bank >= self.cfg[f"up_cost_{self.lvl('CARGO')+1}"]:
                c = self.cfg[f"up_cost_{self.lvl('CARGO')+1}"]
                cmds.append("U CARGO"); bank -= c; did_up = True

        if self.home not in occ and rem > 25 and len(self.mine) < min(self.cfg["max_rovers"], 24):
            if len(scouts) == 0 and bank >= self.cost("SCOUT"):
                cmds.append("S SCOUT")
            elif len(carriers) * 2 < len(miners) and len(miners) >= 2 and bank >= self.cost("CARRIER"):
                cmds.append("S CARRIER")
            elif bank >= self.cost("MINER"):
                cmds.append("S MINER")

        # Attack only guaranteed/opportunistic adjacent if no better move or low hp enemy
        staying_carriers = {r["id"]: r for r in carriers if r["cargo"] < self.cap(r) - 20 and md((r["x"], r["y"]), self.home) > 1}
        moved_or_acted = set()

        def try_move(r, d):
            if not d or r["stuck"]: return False
            pos = (r["x"], r["y"])
            dx, dy = next((dx, dy) for n, dx, dy in DIRS if n == d)
            ent = (pos[0] + dx, pos[1] + dy)
            dest = self.portals.get(ent, ent)
            if dest in occ: dest = ent
            if dest in occ: return False
            occ.discard(pos); occ.add(dest)
            cmds.append(f"M {r['id']} {d}")
            moved_or_acted.add(r["id"])
            return True

        # Process miners/standards first for transfers/mining, then carriers
        for r in self.mine:
            pos = (r["x"], r["y"])
            adj_e = [e for e in self.enemies if md(pos, (e["x"], e["y"])) <= 1]
            if adj_e:
                tgt = min(adj_e, key=lambda e: e["hp"])
                if tgt["hp"] <= self.atk(r) or r["cls"] == "STANDARD":
                    cmds.append(f"A {r['id']} {tgt['id']}"); moved_or_acted.add(r["id"]); continue

            if r["cls"] == "CARRIER":
                home_d = md(pos, self.home)
                must_home = (r["cargo"] > 0 and rem <= home_d + 3) or r["cargo"] >= int(self.cap(r) * 0.72)
                if must_home and home_d > 1:
                    d = self.step_toward(pos, lambda p: md(p, self.home) == 1, occ - {pos})
                    try_move(r, d); continue
                # Move adjacent to fullest miner with cargo
                full_miners = [m for m in miners if m["cargo"] > 0]
                if full_miners:
                    best_m = max(full_miners, key=lambda m: m["cargo"] / (1.0 + md(pos, (m["x"], m["y"]))))
                    mp = (best_m["x"], best_m["y"])
                    if md(pos, mp) > 1:
                        d = self.step_toward(pos, lambda p: md(p, mp) == 1, occ - {pos})
                        try_move(r, d)
                elif r["cargo"] > 0 and home_d > 1:
                    d = self.step_toward(pos, lambda p: md(p, self.home) == 1, occ - {pos})
                    try_move(r, d)
                continue

            if r["cls"] == "SCOUT":
                if r["cargo"] > 0 and rem <= md(pos, self.home) + 2:
                    d = self.step_toward(pos, lambda p: md(p, self.home) == 1, occ - {pos})
                    if try_move(r, d): continue
                d = self.step_toward(pos, lambda p: self.coins.get(p, 0) > 0 or any((p[0]+dx, p[1]+dy) not in self.tile for _, dx, dy in DIRS), occ - {pos})
                if try_move(r, d): continue
                if self.ore.get(pos, 0) > 0 and r["cargo"] < self.cap(r):
                    cmds.append(f"X {r['id']}")
                continue

            # MINER / STANDARD
            home_d = md(pos, self.home)
            if r["cargo"] > 0 and rem <= home_d + 2 and home_d > 1:
                d = self.step_toward(pos, lambda p: md(p, self.home) == 1, occ - {pos})
                try_move(r, d); continue

            # Transfer to adjacent carrier if we have >= 40% cargo or are full
            if r["cargo"] >= 30:
                adj_c = [c for c in carriers if md(pos, (c["x"], c["y"])) <= 1 and c["cargo"] < self.cap(c) and c["id"] not in moved_or_acted]
                if adj_c:
                    c = max(adj_c, key=lambda x: self.cap(x) - x["cargo"])
                    cmds.append(f"T {r['id']} {c['id']}"); continue

            if r["cargo"] >= self.cap(r) and home_d > 1:
                d = self.step_toward(pos, lambda p: md(p, self.home) == 1, occ - {pos})
                try_move(r, d); continue

            if self.ore.get(pos, 0) > 0 and r["cargo"] < self.cap(r) and self.rate(r) > 0:
                cmds.append(f"X {r['id']}"); res_ore.add(pos); continue

            # Find best ore or coin
            cands = []
            for p, amt in self.ore.items():
                if amt > 0 and p not in res_ore and self.tile.get(p) not in ("#", "H"):
                    cands.append((amt / (1.5 + md(pos, p) + 0.5*md(p, self.home)), p))
            for p, amt in self.coins.items():
                if amt > 0 and p not in res_ore and self.tile.get(p) not in ("#", "H"):
                    cands.append((amt * 1.8 / (1.0 + md(pos, p)), p))
            if cands:
                cands.sort(reverse=True)
                top = {p for _, p in cands[:6]}
                d = self.step_toward(pos, lambda p: p in top and p not in res_ore, occ - {pos})
                if d:
                    res_ore.add(cands[0][1])
                    try_move(r, d); continue
            d = self.step_toward(pos, lambda p: any((p[0]+dx, p[1]+dy) not in self.tile for _, dx, dy in DIRS), occ - {pos})
            try_move(r, d)
        return cmds

def main():
    b = ForgeBot(); print("READY", flush=True)
    while True:
        b.read_turn()
        try: cmds = b.decide()
        except Exception: cmds = []
        print(f"{b.turn};" + ";".join(cmds), flush=True)

if __name__ == "__main__": main()
