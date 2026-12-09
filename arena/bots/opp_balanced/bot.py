#!/usr/bin/env python3
"""Sparring Opponent: Strong Balanced All-Rounder (Scouts + Miners + Fighters + Center Control)."""
import heapq, math, sys
from collections import defaultdict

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

class BalancedBot:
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
    def rate(self, r): return max(0, (self.cfg["base_mine"] + self.cfg["up_mine"]*self.lvl("DRILL")) * self.stat(r["cls"], "mine") // 100)
    def atk(self, r): return max(0, (self.cfg["base_attack"] + self.cfg["up_attack"]*self.lvl("WEAPON")) * self.stat(r["cls"], "attack") // 100)

    def dijkstra(self, start, blocked, avoid_turrets=True):
        dist = {start: 0.0}; first = {start: None}; pq = [(0.0, start)]
        rivals = [v for p, v in self.vaults.items() if p != self.me and self.players[p]["alive"]]
        while pq:
            d, cur = heapq.heappop(pq)
            if d > dist[cur]: continue
            for name, dx, dy in DIRS:
                nx, ny = cur[0] + dx, cur[1] + dy
                if not (0 <= nx < self.W and 0 <= ny < self.H): continue
                ent = (nx, ny)
                if ent in blocked or self.tile.get(ent) in ("#", "H"): continue
                dest = self.portals.get(ent, ent)
                if dest in blocked or self.tile.get(dest) in ("#", "H"): dest = ent
                t = self.tile.get(ent)
                step = 2.1 if t == "~" else (1.3 if t is None else 1.0)
                if avoid_turrets and any(md(dest, v) <= 2 for v in rivals): step += 12.0
                nd = d + step
                if nd < dist.get(dest, 1e9):
                    dist[dest] = nd
                    first[dest] = name if cur == start else first[cur]
                    heapq.heappush(pq, (nd, dest))
        return dist, first

    def decide(self):
        cmds = []
        bank = self.players[self.me]["bank"]
        rem = self.max_turns - self.turn
        occ = {(r["x"], r["y"]) for r in self.mine + self.enemies}
        miners = sum(r["cls"] == "MINER" for r in self.mine)
        scouts = sum(r["cls"] == "SCOUT" for r in self.mine)
        standards = sum(r["cls"] == "STANDARD" for r in self.mine)

        # Upgrades: SENSOR 1 -> DRILL 1,2 -> ARMOR 1 -> WEAPON 1
        if rem > 40:
            if self.lvl("SENSOR") == 0 and len(self.mine) >= 4 and bank >= self.cfg["up_cost_1"]:
                cmds.append("U SENSOR"); bank -= self.cfg["up_cost_1"]
            elif self.lvl("DRILL") < 2 and miners >= (2, 4)[self.lvl("DRILL")] and bank >= self.cfg[f"up_cost_{self.lvl('DRILL')+1}"]:
                c = self.cfg[f"up_cost_{self.lvl('DRILL')+1}"]; cmds.append("U DRILL"); bank -= c
            elif self.lvl("ARMOR") < 2 and len(self.mine) >= 6 and bank >= self.cfg[f"up_cost_{self.lvl('ARMOR')+1}"]:
                c = self.cfg[f"up_cost_{self.lvl('ARMOR')+1}"]; cmds.append("U ARMOR"); bank -= c
            elif self.lvl("WEAPON") < 1 and standards >= 4 and bank >= self.cfg["up_cost_1"]:
                cmds.append("U WEAPON"); bank -= self.cfg["up_cost_1"]

        if self.home not in occ and rem > 24 and len(self.mine) < 22:
            if scouts == 0 and bank >= self.cfg["scout_cost"]:
                cmds.append("S SCOUT")
            elif standards < 2 + miners // 3 and bank >= self.cfg["spawn_cost"]:
                cmds.append("S STANDARD")
            elif bank >= self.cfg["miner_cost"]:
                cmds.append("S MINER")

        home_d, _ = self.dijkstra(self.home, set(), avoid_turrets=True)
        res = set()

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

        for r in sorted(self.mine, key=lambda x: x["cargo"]/max(1, self.cap(x)), reverse=True):
            pos = (r["x"], r["y"])
            adj = [e for e in self.enemies if md(pos, (e["x"], e["y"])) <= 1]
            if adj:
                tgt = min(adj, key=lambda e: (e["hp"], -e["cargo"]))
                if tgt["hp"] <= self.atk(r) or r["cls"] == "STANDARD" or r["hp"] > 40:
                    cmds.append(f"A {r['id']} {tgt['id']}"); continue
            hd = home_d.get(pos, md(pos, self.home))
            if r["cargo"] > 0 and (r["cargo"] >= self.cap(r) or rem <= hd + 2.5) and md(pos, self.home) > 1:
                dist, first = self.dijkstra(pos, occ - {pos})
                opts = [(d, first[p]) for p, d in dist.items() if md(p, self.home) == 1 and first[p]]
                if opts: mv(r, min(opts)[1])
                continue
            if r["cls"] != "STANDARD" and self.ore.get(pos, 0) > 0 and r["cargo"] < self.cap(r) and self.rate(r) > 0:
                cmds.append(f"X {r['id']}"); res.add(pos); continue

            dist, first = self.dijkstra(pos, occ - {pos})
            if r["cls"] == "STANDARD" and self.enemies:
                tgt = min(self.enemies, key=lambda e: dist.get((e["x"], e["y"]), 999) - e["cargo"]*0.05)
                tp = (tgt["x"], tgt["y"])
                adj_t = [(dist[p], first[p]) for p in dist if md(p, tp) <= 1 and first[p]]
                if adj_t and min(adj_t)[0] <= 12:
                    mv(r, min(adj_t)[1]); continue

            best = None
            room = self.cap(r) - r["cargo"]
            if room > 0:
                for p, amt in self.coins.items():
                    if amt > 0 and p in dist and p not in res and first[p]:
                        sc = min(amt, room) * 1.4 / (1.0 + dist[p] + 0.7*home_d.get(p, 10))
                        if not best or sc > best[0]: best = (sc, p, first[p])
                for p, amt in self.ore.items():
                    if amt > 0 and p in dist and p not in res and first[p] and self.tile.get(p) not in ("#", "H"):
                        load = min(amt, room)
                        sc = load / (1.0 + dist[p] + math.ceil(load/max(1, self.rate(r))) + 0.8*home_d.get(p, 10))
                        if not best or sc > best[0]: best = (sc, p, first[p])
            if best:
                res.add(best[1]); mv(r, best[2]); continue
            # Explore
            fr = []
            for p, d in dist.items():
                if p not in self.tile and p not in res and first[p]:
                    fr.append((1.0 / (1.0 + d + 0.2*md(p, (self.W//2, self.H//2))), p, first[p]))
            if fr:
                fr.sort(reverse=True); res.add(fr[0][1]); mv(r, fr[0][2]); continue
            if r["cargo"] > 0 and md(pos, self.home) > 1:
                opts = [(d, first[p]) for p, d in dist.items() if md(p, self.home) == 1 and first[p]]
                if opts: mv(r, min(opts)[1])
        return cmds

def main():
    b = BalancedBot(); print("READY", flush=True)
    while True:
        b.read_turn()
        try: cmds = b.decide()
        except Exception: cmds = []
        print(f"{b.turn};" + ";".join(cmds), flush=True)

if __name__ == "__main__": main()
