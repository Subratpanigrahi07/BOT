#!/usr/bin/env python3
"""Sparring Opponent: Deterministic Pseudo-Random Noisy Bot (stress tests erratic play)."""
import random, sys

DIRS = (("N", 0, -1), ("E", 1, 0), ("S", 0, 1), ("W", -1, 0))
CLASSES = ("STANDARD", "MINER", "CARRIER", "SCOUT")

def read_block():
    out = []
    for raw in sys.stdin:
        s = raw.strip()
        if s == "END": return out
        out.append(s)
    sys.exit(0)

def md(a, b): return abs(a[0] - b[0]) + abs(a[1] - b[1])

class RandomBot:
    def __init__(self):
        it = iter(read_block())
        _, me, P, w, h, mt = next(it).split()
        self.me, self.W, self.H = int(me), int(w), int(h)
        self.cfg = {}
        for _ in range(int(next(it).split()[1])):
            k, v = next(it).split(); self.cfg[k] = int(v)
        self.vaults = {}
        for _ in range(int(next(it).split()[1])):
            p, x, y = map(int, next(it).split()); self.vaults[p] = (x, y)
        self.home = self.vaults[self.me]
        self.tile, self.ore = {}, {}
        self.rng = random.Random(1337 + self.me)

    def read_turn(self):
        it = iter(read_block())
        self.turn = int(next(it).split()[1])
        self.players = {}
        for _ in range(int(next(it).split()[1])):
            row = list(map(int, next(it).split()))
            self.players[row[0]] = {"bank": row[1], "alive": row[2], "levels": row[3:8]}
        self.mine, self.enemies = [], []
        for _ in range(int(next(it).split()[1])):
            rid, own, x, y, hp, cargo, cls, stuck = next(it).split()
            r = {"id": int(rid), "owner": int(own), "x": int(x), "y": int(y), "hp": int(hp),
                 "cargo": int(cargo), "cls": cls, "stuck": stuck == "1"}
            (self.mine if r["owner"] == self.me else self.enemies).append(r)
        for _ in range(int(next(it).split()[1])):
            x, y, t, o, _ = next(it).split(); self.tile[(int(x), int(y))] = t; self.ore[(int(x), int(y))] = int(o)
        for _ in range(int(next(it).split()[1])): next(it)
        for _ in range(int(next(it).split()[1])): next(it)

    def decide(self):
        cmds = []
        bank = self.players[self.me]["bank"]
        if len(self.mine) < 16 and bank >= 115 and self.rng.random() < 0.4:
            cls = self.rng.choice(["STANDARD", "MINER", "SCOUT"])
            cmds.append(f"S {cls}")
        for r in self.mine:
            pos = (r["x"], r["y"])
            adj = [e for e in self.enemies if md(pos, (e["x"], e["y"])) <= 1]
            if adj and self.rng.random() < 0.85:
                cmds.append(f"A {r['id']} {self.rng.choice(adj)['id']}")
            elif self.ore.get(pos, 0) > 0 and r["cls"] != "CARRIER" and r["cargo"] < 60 and self.rng.random() < 0.7:
                cmds.append(f"X {r['id']}")
            elif not r["stuck"]:
                valid = [(n, pos[0]+dx, pos[1]+dy) for n, dx, dy in DIRS
                         if 0 <= pos[0]+dx < self.W and 0 <= pos[1]+dy < self.H and self.tile.get((pos[0]+dx, pos[1]+dy)) != "#"]
                if valid:
                    if r["cargo"] >= 45:
                        valid.sort(key=lambda z: md((z[1], z[2]), self.home))
                        cmds.append(f"M {r['id']} {valid[0][0]}")
                    else:
                        cmds.append(f"M {r['id']} {self.rng.choice(valid)[0]}")
        return cmds

def main():
    b = RandomBot(); print("READY", flush=True)
    while True:
        b.read_turn()
        print(f"{b.turn};" + ";".join(b.decide()), flush=True)

if __name__ == "__main__": main()
