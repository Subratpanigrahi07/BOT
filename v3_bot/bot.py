#!/usr/bin/env python3
"""Code Conquest V3 — Adaptive Multi-Rover Strategic Controller."""
from __future__ import annotations
import sys
import time

from map_intel import MapIntel
from strategy import StrategyController

UPGRADES = ("CARGO", "DRILL", "ARMOR", "WEAPON", "SENSOR")


def log(*args):
    print(*args, file=sys.stderr, flush=True)


def read_block() -> list[str]:
    out = []
    for raw in sys.stdin:
        s = raw.strip()
        if s == "END":
            return out
        out.append(s)
    raise EOFError


class Bot:
    def __init__(self):
        it = iter(read_block())
        h = next(it).split()
        if h[0] != "INIT":
            raise ValueError(f"Expected INIT, got {h[0]}")
        _, me, players, width, height, max_turns = h
        self.me = int(me)
        self.P = int(players)
        self.W = int(width)
        self.H = int(height)
        self.max_turns = int(max_turns)

        self.cfg = {}
        for _ in range(int(next(it).split()[1])):
            k, v = next(it).split()
            self.cfg[k] = int(v)

        self.vaults = {}
        for _ in range(int(next(it).split()[1])):
            p, x, y = map(int, next(it).split())
            self.vaults[p] = (x, y)

        self.intel = MapIntel(self.me, self.P, self.W, self.H, self.max_turns, self.cfg, self.vaults)
        self.ctrl = StrategyController(self.intel)
        self.turn = 0
        self.players = {}
        self.my_rovers = []
        self.enemies = []

    def read_turn(self):
        it = iter(read_block())
        self.turn = int(next(it).split()[1])

        self.players = {}
        for _ in range(int(next(it).split()[1])):
            row = list(map(int, next(it).split()))
            p, bank, alive = row[:3]
            self.players[p] = {
                "bank": bank,
                "alive": alive,
                "levels": dict(zip(UPGRADES, row[3:8])),
            }

        self.my_rovers, self.enemies = [], []
        for _ in range(int(next(it).split()[1])):
            rid, owner, x, y, hp, cargo, cls, stuck = next(it).split()
            r = {
                "id": int(rid),
                "owner": int(owner),
                "x": int(x),
                "y": int(y),
                "hp": int(hp),
                "cargo": int(cargo),
                "cls": cls,
                "stuck": stuck == "1",
            }
            if r["owner"] == self.me:
                self.my_rovers.append(r)
                self.intel.clear_mine_if_stepped(r["y"] * self.W + r["x"])
            else:
                self.enemies.append(r)

        cells = []
        for _ in range(int(next(it).split()[1])):
            x, y, t, ore, coins = next(it).split()
            cells.append((int(x), int(y), t, int(ore), int(coins)))
        self.intel.update_cells(self.turn, cells)

        portals = []
        for _ in range(int(next(it).split()[1])):
            ax, ay, bx, by = map(int, next(it).split())
            portals.append((ax, ay, bx, by))
        if portals:
            self.intel.update_portals(portals)

        self.intel.mark_enemy_presence(self.turn, self.enemies)

        warnings = [next(it) for _ in range(int(next(it).split()[1]))]
        if warnings:
            for rid, dest in list(self.ctrl.prev_moves.items()):
                for w in warnings:
                    if f"M {rid} " in w or f"M {rid}:" in w:
                        if "blocked by rock" in w:
                            self.intel.mark_rock(dest)
                        elif "portal exit is blocked" in w:
                            self.intel.portal_cooldown[dest] = self.turn + 4
            for w in warnings[:3]:
                log(f"[t{self.turn}] warn: {w}")
        self.intel.cur_turn = self.turn
        self.ctrl.prev_moves.clear()

    def decide(self) -> list[str]:
        return self.ctrl.decide_turn(self.turn, self.players, self.my_rovers, self.enemies)


def main():
    bot = Bot()
    print("READY", flush=True)
    log(f"Code Conquest V3 online: p={bot.me} P={bot.P} map={bot.W}x{bot.H} sym={bot.intel.sym_mode}")
    while True:
        try:
            bot.read_turn()
        except EOFError:
            return
        t0 = time.perf_counter()
        try:
            cmds = bot.decide()
        except Exception as exc:
            log(f"[t{bot.turn}] error: {exc!r}")
            cmds = []
        dt_ms = (time.perf_counter() - t0) * 1000.0
        if dt_ms > 150.0:
            log(f"[t{bot.turn}] slow turn: {dt_ms:.1f}ms rovers={len(bot.my_rovers)}")
        print(f"{bot.turn};" + ";".join(cmds), flush=True)


if __name__ == "__main__":
    main()
