#!/usr/bin/env python3
"""Code Conquest — Conquest Miner V2 (competitive Python controller).

Deterministic, dependency-free autonomous rover strategy.
Protocol: READY, then one '<turn>;<commands>' line per turn.
All diagnostics go to stderr; stdout is reserved for the engine protocol.
"""
from __future__ import annotations
import heapq
import math
import sys
from collections import defaultdict

DIRS = (("N", 0, -1), ("E", 1, 0), ("S", 0, 1), ("W", -1, 0))
UPGRADES = ("CARGO", "DRILL", "ARMOR", "WEAPON", "SENSOR")


def log(*args):
    print(*args, file=sys.stderr, flush=True)


def read_block():
    out = []
    for raw in sys.stdin:
        s = raw.strip()
        if s == "END":
            return out
        out.append(s)
    raise EOFError


def md(a, b):
    return abs(a[0] - b[0]) + abs(a[1] - b[1])


class Bot:
    def __init__(self):
        it = iter(read_block())
        h = next(it).split()
        if h[0] != "INIT":
            raise ValueError("expected INIT")
        _, me, players, width, height, max_turns = h
        self.me, self.player_count = int(me), int(players)
        self.w, self.h, self.max_turns = int(width), int(height), int(max_turns)
        self.cfg = {}
        for _ in range(int(next(it).split()[1])):
            k, v = next(it).split(); self.cfg[k] = int(v)
        self.vaults = {}
        for _ in range(int(next(it).split()[1])):
            p, x, y = map(int, next(it).split()); self.vaults[p] = (x, y)
        self.home = self.vaults[self.me]
        self.tile, self.ore, self.coins, self.seen_at = {}, {}, {}, {}
        self.portals = {}
        self.turn = 0
        self.previous_moves = {}
        self.last_scan = -999

    def read_turn(self):
        it = iter(read_block())
        self.turn = int(next(it).split()[1])
        self.players = {}
        for _ in range(int(next(it).split()[1])):
            row = list(map(int, next(it).split()))
            p, bank, alive = row[:3]
            self.players[p] = {"bank": bank, "alive": alive,
                               "levels": dict(zip(UPGRADES, row[3:8]))}
        self.my_rovers, self.enemies = [], []
        for _ in range(int(next(it).split()[1])):
            rid, owner, x, y, hp, cargo, cls, stuck = next(it).split()
            r = {"id": int(rid), "owner": int(owner), "x": int(x), "y": int(y),
                 "hp": int(hp), "cargo": int(cargo), "cls": cls, "stuck": stuck == "1"}
            (self.my_rovers if r["owner"] == self.me else self.enemies).append(r)
        for _ in range(int(next(it).split()[1])):
            x, y, t, ore, coins = next(it).split(); p = (int(x), int(y))
            self.tile[p], self.ore[p], self.coins[p], self.seen_at[p] = t, int(ore), int(coins), self.turn
        for _ in range(int(next(it).split()[1])):
            ax, ay, bx, by = map(int, next(it).split())
            a, b = (ax, ay), (bx, by); self.portals[a] = b; self.portals[b] = a
        warnings = [next(it) for _ in range(int(next(it).split()[1]))]
        for rid, dest in list(self.previous_moves.items()):
            if any((f"M {rid}" in w or f"M {rid}:" in w) and "blocked by rock" in w for w in warnings):
                self.tile[dest] = "#"
                self.ore[dest] = 0
        self.previous_moves.clear()

    def level(self, name):
        return self.players[self.me]["levels"][name]

    def stat(self, cls, key):
        return 100 if cls == "STANDARD" else self.cfg.get(f"{cls.lower()}_{key}", 0)

    def cargo_cap(self, r):
        return max(1, (self.cfg["base_cargo"] + self.cfg["up_cargo"] * self.level("CARGO")) * self.stat(r["cls"], "cargo") // 100)

    def mine_rate(self, r):
        return max(0, (self.cfg["base_mine"] + self.cfg["up_mine"] * self.level("DRILL")) * self.stat(r["cls"], "mine") // 100)

    def attack_rate(self, r):
        return max(0, (self.cfg["base_attack"] + self.cfg["up_attack"] * self.level("WEAPON")) * self.stat(r["cls"], "attack") // 100)

    def cost(self, cls):
        return self.cfg["spawn_cost"] if cls == "STANDARD" else self.cfg[f"{cls.lower()}_cost"]

    def safe(self, p):
        rivals = [v for k, v in self.vaults.items() if k != self.me and self.players[k]["alive"]]
        return not rivals or md(p, self.home) <= min(md(p, v) for v in rivals)

    def inside(self, p):
        return 0 <= p[0] < self.w and 0 <= p[1] < self.h

    def terrain_cost(self, p):
        t = self.tile.get(p)
        if t in ("#", "H"):
            return None
        if t == "~":
            return 2.7
        if t == "P":
            return 1.25
        if t is None:
            return 1.45
        return 1.0

    def danger_costs(self):
        danger = defaultdict(float)
        ar = self.cfg["attack_range"]
        for e in self.enemies:
            ep = (e["x"], e["y"])
            # Visible enemy attack envelope. A high penalty makes it a last resort,
            # rather than disconnecting a rover that needs to escape a threat.
            for y in range(max(0, ep[1]-ar-2), min(self.h, ep[1]+ar+3)):
                for x in range(max(0, ep[0]-ar-2), min(self.w, ep[0]+ar+3)):
                    d = abs(x-ep[0]) + abs(y-ep[1])
                    if d <= ar: danger[(x,y)] = max(danger[(x,y)], 9.0)
                    elif d == ar+1: danger[(x,y)] = max(danger[(x,y)], 3.0)
        tr = self.cfg["turret_range"]
        for p, v in self.vaults.items():
            if p == self.me or not self.players[p]["alive"]: continue
            for y in range(max(0,v[1]-tr-1), min(self.h,v[1]+tr+2)):
                for x in range(max(0,v[0]-tr-1), min(self.w,v[0]+tr+2)):
                    d = abs(x-v[0])+abs(y-v[1])
                    if d <= tr: danger[(x,y)] = max(danger[(x,y)], 12.0)
        return danger

    def dijkstra(self, start, blocked=None, danger=None, use_portals=True):
        blocked = set(blocked or ())
        danger = danger or {}
        dist = {start: 0.0}; first = {start: None}
        heap = [(0.0, start[0], start[1])]
        while heap:
            d, x, y = heapq.heappop(heap); cur = (x,y)
            if d != dist.get(cur): continue
            for name, dx, dy in DIRS:
                entry = (x+dx, y+dy)
                if not self.inside(entry) or entry in blocked: continue
                step = self.terrain_cost(entry)
                if step is None: continue
                dest = self.portals.get(entry, entry) if use_portals else entry
                if dest in blocked or not self.inside(dest):
                    # A blocked portal exit means the engine leaves the rover on entry.
                    dest = entry
                dest_cost = self.terrain_cost(dest)
                if dest_cost is None: continue
                nd = d + step + max(0.0, dest_cost-1.0) + danger.get(dest, 0.0)
                if nd + 1e-9 < dist.get(dest, float("inf")):
                    dist[dest] = nd
                    first[dest] = name if cur == start else first[cur]
                    heapq.heappush(heap, (nd, dest[0], dest[1]))
        return dist, first

    def actual_step_destination(self, pos, direction):
        dx, dy = next((dx,dy) for name,dx,dy in DIRS if name == direction)
        entry = (pos[0]+dx, pos[1]+dy)
        return self.portals.get(entry, entry)

    def home_dir(self, start, paths):
        dist, first = paths
        opts = [(d, first[p]) for p,d in dist.items()
                if md(p, self.home) <= self.cfg["deposit_range"] and first[p] is not None]
        return min(opts)[1] if opts else None

    def home_distances(self):
        # No rover occupancy: this estimates the return leg for ore valuation.
        return self.dijkstra(self.home, use_portals=True)[0]

    def ore_target(self, r, paths, home_dist, reserved):
        dist, first = paths
        room = self.cargo_cap(r) - r["cargo"]
        rate = max(1, self.mine_rate(r))
        best = None
        for p, amount in self.ore.items():
            if amount <= 0 or p in reserved or p not in dist or not self.safe(p): continue
            if self.tile.get(p) in ("#", "H", "~"): continue
            load = min(amount, room)
            if load <= 0: continue
            back = home_dist.get(p, md(p, self.home) * 1.5)
            mine_turns = math.ceil(load / rate)
            # Score expected banked ore per turn spent travelling, mining and returning.
            total = 1.0 + dist[p] + mine_turns + 0.82 * back
            score = load / total
            if r["cls"] == "MINER": score *= 1.10
            age = self.turn - self.seen_at.get(p, self.turn)
            if age > 35: score *= max(0.45, 1.0 - (age-35)/180.0)
            if best is None or score > best[0]: best = (score, p, first[p])
        return None if best is None else (best[1], best[2])

    def frontier_target(self, r, paths, reserved):
        dist, first = paths
        best = None
        for p, d in dist.items():
            if p in self.tile or p in reserved or first[p] is None or not self.safe(p): continue
            gain = 0
            for _, dx, dy in DIRS:
                q = (p[0]+dx, p[1]+dy)
                if self.inside(q) and q not in self.tile: gain += 1
            if gain == 0: continue
            score = (gain ** 1.25) / (1.0 + d)
            # Push one scout toward the centre to reveal ore earlier, but don't
            # send miners deep into an opponent's turret envelope.
            if r["cls"] == "SCOUT":
                centre = (self.w//2, self.h//2)
                score *= 1.0 + 0.20 / (1.0 + md(p, centre)) * 5
            if best is None or score > best[0]: best = (score, p, first[p])
        return None if best is None else (best[1], best[2])

    def choose_upgrade(self, bank, remaining):
        miners = sum(1 for r in self.my_rovers if r["cls"] == "MINER")
        standards = sum(1 for r in self.my_rovers if r["cls"] == "STANDARD")
        active = miners + 0.5 * standards
        drill, armor, weapon = self.level("DRILL"), self.level("ARMOR"), self.level("WEAPON")
        threat = min((md((e["x"],e["y"]), self.home) for e in self.enemies), default=999)
        if threat <= 9 and remaining > 35 and len(self.my_rovers) >= 4:
            if armor < self.cfg["max_level"]:
                cost = self.cfg[f"up_cost_{armor+1}"]
                if bank >= cost:
                    return "ARMOR", cost
            if weapon < self.cfg["max_level"] and standards >= 3:
                cost = self.cfg[f"up_cost_{weapon+1}"]
                if bank >= cost:
                    return "WEAPON", cost
        if drill < self.cfg["max_level"] and remaining > 55:
            cost = self.cfg[f"up_cost_{drill+1}"]
            threshold = (2.5, 4.0, 6.0)[drill] if drill < 3 else 99
            if active >= threshold and bank >= cost:
                return "DRILL", cost
        cargo = self.level("CARGO")
        if drill >= 2 and cargo < self.cfg["max_level"] and remaining > 70:
            cost = self.cfg[f"up_cost_{cargo+1}"]
            if miners >= (5 + 2*cargo) and bank >= cost:
                return "CARGO", cost
        return None, 0

    def combat_assignments(self):
        # First allocate the minimum number of units needed for guaranteed kills.
        assignments = set()
        if not self.enemies:
            return assignments
        candidates = []
        for e in self.enemies:
            ep = (e["x"], e["y"])
            hitters = [r for r in self.my_rovers
                       if md((r["x"],r["y"]), ep) <= self.cfg["attack_range"] and self.attack_rate(r) > 0]
            damage = sum(self.attack_rate(r) for r in hitters)
            if hitters and damage >= e["hp"]:
                value = self.cost(e["cls"]) * self.cfg["bounty_pct"] / 100 + e["cargo"] + 0.5*(100-e["hp"])
                candidates.append((value, e, hitters))
        used = set()
        damage_committed = defaultdict(int)
        for _, e, hitters in sorted(candidates, key=lambda z: z[0], reverse=True):
            need = e["hp"]
            eligible = [r for r in hitters if r["id"] not in used]
            eligible.sort(key=lambda r: (self.attack_rate(r), -r["cargo"]), reverse=True)
            chosen = []
            for r in eligible:
                chosen.append(r); need -= self.attack_rate(r)
                if need <= 0: break
            if need <= 0:
                for r in chosen:
                    assignments.add((r["id"], e["id"]))
                    used.add(r["id"])
                    damage_committed[e["id"]] += self.attack_rate(r)

        # If a rover is already in an enemy's attack range, its movement happens
        # after simultaneous attacks. Trading damage now is usually better than
        # mining and absorbing a free hit. Spare attackers focus the weakest target.
        for r in sorted(self.my_rovers, key=lambda q: (q["hp"], -q["cargo"])):
            if r["id"] in used:
                continue
            pos = (r["x"],r["y"])
            threats = [e for e in self.enemies
                       if md(pos,(e["x"],e["y"])) <= self.cfg["attack_range"]]
            if not threats:
                continue
            viable = []
            for e in threats:
                remaining_hp = e["hp"] - damage_committed[e["id"]]
                if remaining_hp <= 0:
                    continue
                # Prefer finishing already-damaged enemies; otherwise concentrate fire.
                value = (self.cost(e["cls"]) * self.cfg["bounty_pct"] / 100 + e["cargo"] + 20) / max(1, remaining_hp)
                viable.append((value, e))
            if viable:
                _, target = max(viable, key=lambda z: z[0])
                assignments.add((r["id"], target["id"]))
                used.add(r["id"])
                damage_committed[target["id"]] += self.attack_rate(r)
        return assignments

    def decide(self):
        cmds = []
        bank = self.players[self.me]["bank"]
        remaining = self.max_turns - self.turn
        danger = self.danger_costs()
        home_dist = self.home_distances()
        attacks = self.combat_assignments()
        attacked = {rid for rid, _ in attacks}
        for rid, target in attacks:
            cmds.append(f"A {rid} {target}")

        # Work high-cargo and low-health units first so they receive safe routes.
        rovers = sorted(self.my_rovers,
                        key=lambda r: (r["cargo"] / self.cargo_cap(r), -r["hp"], r["id"]), reverse=True)
        occupied = {(r["x"],r["y"]) for r in self.my_rovers + self.enemies}
        occupied_at_start = set(occupied)
        reserved_targets, reserved_steps = set(), set()
        moved = set()
        for r in rovers:
            rid = r["id"]
            if rid in attacked: continue
            pos = (r["x"],r["y"])
            cap = self.cargo_cap(r); room = cap-r["cargo"]
            cargo_ratio = r["cargo"] / max(1,cap)
            current_ore = self.ore.get(pos,0)
            # A nearby enemy that cannot be killed: disengage, especially with cargo.
            near = min((md(pos,(e["x"],e["y"])) for e in self.enemies), default=999)
            if near <= self.cfg["attack_range"] + 1 and (r["hp"] <= 80 or cargo_ratio >= 0.15 or near <= self.cfg["attack_range"]):
                blocked = (occupied - {pos}) | reserved_steps
                paths = self.dijkstra(pos, blocked, danger)
                d = self.home_dir(pos, paths)
                if d and not r["stuck"]:
                    dx,dy = next((dx,dy) for name,dx,dy in DIRS if name == d)
                    entry = (pos[0]+dx,pos[1]+dy)
                    dest = self.portals.get(entry, entry)
                    if dest in (occupied - {pos}) or dest in reserved_steps:
                        dest = entry
                    self.previous_moves[rid] = entry
                    cmds.append(f"M {rid} {d}")
                    occupied.discard(pos); occupied.add(dest); reserved_steps.add(dest); moved.add(rid)
                continue

            # Mine immediately when standing on productive ore, unless full.
            if room > 0 and current_ore > 0 and self.mine_rate(r) > 0:
                cmds.append(f"X {rid}")
                self.ore[pos] = max(0,current_ore-min(room,self.mine_rate(r)))
                reserved_targets.add(pos)
                continue

            should_return = room <= 0 or (r["cargo"] > 0 and cargo_ratio >= 0.78)
            if should_return and md(pos,self.home) > self.cfg["deposit_range"]:
                blocked = (occupied - {pos}) | reserved_steps
                paths = self.dijkstra(pos, blocked, danger)
                d = self.home_dir(pos, paths)
                if d and not r["stuck"]:
                    dx,dy = next((dx,dy) for name,dx,dy in DIRS if name == d)
                    dest=(pos[0]+dx,pos[1]+dy)
                    cmds.append(f"M {rid} {d}"); self.previous_moves[rid]=dest
                    occupied.discard(pos); occupied.add(dest); reserved_steps.add(dest); moved.add(rid)
                continue

            if r["stuck"]: continue
            blocked = (occupied - {pos}) | reserved_steps
            paths = self.dijkstra(pos, blocked, danger)

            # Coins are free bank value when the detour is modest.
            coin_best = None
            for p, amount in self.coins.items():
                if amount <= 0 or p not in paths[0] or p in reserved_targets: continue
                if not self.safe(p) or self.tile.get(p) in ("#","H","~"): continue
                take=min(amount,room)
                if take <= 0: continue
                score=take/(1.0+paths[0][p]+0.7*home_dist.get(p,md(p,self.home)))
                if coin_best is None or score>coin_best[0]: coin_best=(score,p,paths[1][p])
            ore_best = self.ore_target(r, paths, home_dist, reserved_targets) if room>0 else None
            # Ore normally beats coins unless the dropped coins are exceptionally valuable.
            use_coin = coin_best and (ore_best is None or coin_best[0] > 1.20 * (
                min(self.ore.get(ore_best[0],0),room) /
                (1.0+paths[0].get(ore_best[0],99)+math.ceil(min(self.ore.get(ore_best[0],0),room)/max(1,self.mine_rate(r)))+
                 0.82*home_dist.get(ore_best[0],md(ore_best[0],self.home)))))
            target = coin_best[1:] if use_coin else ore_best
            if target:
                cell, direction = target
                reserved_targets.add(cell)
                if cell != pos and direction:
                    dx,dy=next((dx,dy) for name,dx,dy in DIRS if name==direction)
                    entry=(pos[0]+dx,pos[1]+dy); dest=self.portals.get(entry,entry)
                    if dest in (occupied - {pos}) or dest in reserved_steps: dest=entry
                    cmds.append(f"M {rid} {direction}"); self.previous_moves[rid]=entry
                    occupied.discard(pos); occupied.add(dest); reserved_steps.add(dest); moved.add(rid)
                continue

            # Explore an unseen frontier for new ore; scouts naturally reveal more area.
            frontier = self.frontier_target(r, paths, reserved_targets)
            if frontier:
                cell,direction=frontier
                if direction:
                    dx,dy=next((dx,dy) for name,dx,dy in DIRS if name==direction)
                    entry=(pos[0]+dx,pos[1]+dy); dest=self.portals.get(entry,entry)
                    if dest in (occupied - {pos}) or dest in reserved_steps: dest=entry
                    cmds.append(f"M {rid} {direction}"); self.previous_moves[rid]=entry
                    occupied.discard(pos); occupied.add(dest); reserved_steps.add(dest); moved.add(rid)
                continue

            # Cargo should not be stranded just because there is no ore frontier.
            if r["cargo"] > 0 and md(pos,self.home)>self.cfg["deposit_range"]:
                d=self.home_dir(pos,paths)
                if d:
                    dx,dy=next((dx,dy) for name,dx,dy in DIRS if name==d)
                    entry=(pos[0]+dx,pos[1]+dy); dest=self.portals.get(entry,entry)
                    if dest in (occupied - {pos}) or dest in reserved_steps: dest=entry
                    cmds.append(f"M {rid} {d}"); self.previous_moves[rid]=entry
                    occupied.discard(pos); occupied.add(dest); reserved_steps.add(dest); moved.add(rid)

        # Strategic action: buy high-ROI DRILL/CARGO upgrades, otherwise expand miner fleet.
        total=len(self.my_rovers)
        target_fleet=min(self.cfg["max_rovers"], max(14, (self.w*self.h)//34))
        # Spawns resolve after movement, but only trust a vault that was already
        # empty at the start of this turn; a planned move can bounce or be blocked.
        home_occupied=self.home in occupied_at_start
        upgrade, up_cost = self.choose_upgrade(bank,remaining)
        miner_cost=self.cost("MINER")
        if not home_occupied and total < target_fleet and remaining > 24 and bank >= min(miner_cost, self.cost("STANDARD")):
            # Don't delay an affordable high-payback drill upgrade once the field is staffed.
            miners=sum(r["cls"]=="MINER" for r in self.my_rovers)
            drill=self.level("DRILL")
            threshold=(2.5,4.0,6.0)[drill] if drill<3 else 999
            active=miners+0.5*sum(r["cls"]=="STANDARD" for r in self.my_rovers)
            if upgrade and upgrade in ("ARMOR", "WEAPON"):
                cmds.append(f"U {upgrade}")
            elif upgrade == "DRILL" and active >= threshold+0.5:
                cmds.append(f"U {upgrade}")
            else:
                enemy_home_threat = min((md((e["x"],e["y"]), self.home) for e in self.enemies), default=999)
                standards = sum(r["cls"] == "STANDARD" for r in self.my_rovers)
                miners = sum(r["cls"] == "MINER" for r in self.my_rovers)
                spawn_class = "STANDARD" if enemy_home_threat <= 9 and standards < max(3, miners//3) else "MINER"
                if bank >= self.cost(spawn_class):
                    cmds.append(f"S {spawn_class}")
        elif upgrade and bank >= up_cost:
            cmds.append(f"U {upgrade}")
        return cmds


def main():
    bot=Bot(); print("READY",flush=True)
    log(f"Conquest Miner V2 online: p={bot.me} map={bot.w}x{bot.h}")
    while True:
        try: bot.read_turn()
        except EOFError: return
        try: commands=bot.decide()
        except Exception as exc:
            log(f"[turn {bot.turn}] strategy error: {exc!r}"); commands=[]
        print(f"{bot.turn};"+";".join(commands),flush=True)

if __name__=="__main__": main()
