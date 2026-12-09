#!/usr/bin/env python3
"""Sparring Opponent: Defensive Turtle & Counter-Punch."""
import heapq, sys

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

class DefensiveBot:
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
        self.tile, self.ore, self.coins, self.portals = {}, {}, {}, {}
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

    def step_toward(self, start, goal_fn, blocked):
        if goal_fn(start): return None
        dist = {start: 0.0}; first = {start: None}; pq = [(0.0, start)]
        while pq:
            d, cur = heapq.heappop(pq)
            if d > dist[cur]: continue
            if cur != start and goal_fn(cur): return first[cur]
            for name, dx, dy in DIRS:
                nx, ny = cur[0] + dx, cur[1] + dy
                if not (0 <= nx < self.W and 0 <= ny < self.H): continue
                ent = (nx, ny)
                if ent in blocked or self.tile.get(ent) in ("#", "H"): continue
                dest = self.portals.get(ent, ent)
                if dest in blocked or self.tile.get(dest) in ("#", "H"): dest = ent
                nd = d + (2.0 if self.tile.get(ent) == "~" else 1.2 if ent not in self.tile else 1.0)
                if nd < dist.get(dest, 1e9):
                    dist[dest] = nd
                    first[dest] = name if cur == start else first[cur]
                    heapq.heappush(pq, (nd, dest))
        return None

    def decide(self):
        cmds = []
        bank = self.players[self.me]["bank"]
        rem = self.max_turns - self.turn
        occ = {(r["x"], r["y"]) for r in self.mine + self.enemies}
        miners = [r for r in self.mine if r["cls"] == "MINER"]
        fighters = [r for r in self.mine if r["cls"] == "STANDARD"]

        # Upgrades: ARMOR -> DRILL -> SENSOR
        if rem > 45:
            if self.lvl("ARMOR") < 2 and len(self.mine) >= 4 and bank >= self.cfg[f"up_cost_{self.lvl('ARMOR')+1}"]:
                c = self.cfg[f"up_cost_{self.lvl('ARMOR')+1}"]; cmds.append("U ARMOR"); bank -= c
            elif self.lvl("DRILL") < 3 and len(miners) >= (2, 4, 6)[self.lvl("DRILL")] and bank >= self.cfg[f"up_cost_{self.lvl('DRILL')+1}"]:
                c = self.cfg[f"up_cost_{self.lvl('DRILL')+1}"]; cmds.append("U DRILL"); bank -= c
            elif self.lvl("SENSOR") == 0 and len(self.mine) >= 5 and bank >= self.cfg["up_cost_1"]:
                cmds.append("U SENSOR"); bank -= self.cfg["up_cost_1"]

        if self.home not in occ and rem > 25 and len(self.mine) < 20:
            if len(fighters) * 2 < len(miners) + 2 and bank >= self.cfg["spawn_cost"]:
                cmds.append("S STANDARD")
            elif bank >= self.cfg["miner_cost"]:
                cmds.append("S MINER")

        def mv(r, d):
            if not d or r["stuck"]: return False
            pos = (r["x"], r["y"])
            dx, dy = next((dx, dy) for n, dx, dy in DIRS if n == d)
            ent = (pos[0] + dx, pos[1] + dy)
            dest = self.portals.get(ent, ent)
            if dest in occ: dest = ent
            if dest in occ: return False
            occ.discard(pos); occ.add(dest)
            cmds.append(f"M {r['id']} {d}")
            return True

        res = set()
        for r in self.mine:
            pos = (r["x"], r["y"])
            adj = [e for e in self.enemies if md(pos, (e["x"], e["y"])) <= 1]
            if adj:
                tgt = min(adj, key=lambda e: e["hp"])
                cmds.append(f"A {r['id']} {tgt['id']}"); continue
            hd = md(pos, self.home)
            if r["cargo"] > 0 and (r["cargo"] >= self.cap(r) or rem <= hd + 2) and hd > 1:
                mv(r, self.step_toward(pos, lambda p: md(p, self.home) == 1, occ - {pos})); continue
            if r["cls"] == "STANDARD":
                # Intercept enemies on our side of map, else patrol rich ore / turret perimeter
                near_e = [e for e in self.enemies if md((e["x"], e["y"]), self.home) <= md(self.home, (self.W//2, self.H//2)) + 3]
                if near_e:
                    tgt = min(near_e, key=lambda e: md(pos, (e["x"], e["y"])))
                    tp = (tgt["x"], tgt["y"])
                    mv(r, self.step_toward(pos, lambda p: md(p, tp) <= 1, occ - {pos})); continue
                if self.ore.get(pos, 0) > 0 and r["cargo"] < self.cap(r):
                    cmds.append(f"X {r['id']}")
                else:
                    mv(r, self.step_toward(pos, lambda p: md(p, self.home) in (3, 4) and self.tile.get(p) not in ("#", "H"), occ - {pos}))
                continue
            if self.ore.get(pos, 0) > 0 and r["cargo"] < self.cap(r):
                cmds.append(f"X {r['id']}"); res.add(pos); continue
            # Pick safe/midfield ore
            cands = [(amt / (1.0 + md(pos, p) + md(p, self.home)), p) for p, amt in self.ore.items()
                     if amt > 0 and p not in res and self.tile.get(p) not in ("#", "H")]
            if cands:
                cands.sort(reverse=True)
                top = {p for _, p in cands[:5]}
                d = self.step_toward(pos, lambda p: p in top, occ - {pos})
                if d:
                    res.add(cands[0][1])
                    mv(r, d); continue
            mv(r, self.step_toward(pos, lambda p: any((p[0]+dx, p[1]+dy) not in self.tile for _, dx, dy in DIRS), occ - {pos}))
        return cmds

def main():
    b = DefensiveBot(); print("READY", flush=True)
    while True:
        b.read_turn()
        try: cmds = b.decide()
        except Exception: cmds = []
        print(f"{b.turn};" + ";".join(cmds), flush=True)

if __name__ == "__main__": main()
