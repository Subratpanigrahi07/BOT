"""Map memory, fog-of-war tracking, and verified symmetry inference."""
from __future__ import annotations

UNKNOWN = 0
OPEN = 1
ROCK = 2
OIL = 3
PORTAL = 4
MINE = 5

CHAR_TO_TILE = {".": OPEN, "#": ROCK, "~": OIL, "P": PORTAL, "H": MINE}
DIRS = (("N", 0, -1), ("E", 1, 0), ("S", 0, 1), ("W", -1, 0))


class MapIntel:
    def __init__(self, me: int, players: int, w: int, h: int, max_turns: int, cfg: dict, vaults: dict):
        self.me = me
        self.P = players
        self.W = w
        self.H = h
        self.N = w * h
        self.max_turns = max_turns
        self.cfg = cfg
        self.vaults = vaults
        self.home = vaults[me]
        self.home_idx = self.home[1] * w + self.home[0]
        self.center = (w // 2, h // 2)
        self.center_idx = self.center[1] * w + self.center[0]

        # Check whether vault geometry confirms exact symmetry
        self.sym_mode = self._detect_symmetry()

        # Observed grids (flat indexed y * W + x)
        self.tile = [UNKNOWN] * self.N
        self.inferred_tile = [UNKNOWN] * self.N
        self.ore = [0] * self.N
        self.ore_prior = [0] * self.N
        self.coins = [0] * self.N
        self.seen_at = [-1] * self.N
        self.ever_seen = [False] * self.N
        self.suspect_mine = [False] * self.N
        self.enemy_touched = [-999] * self.N  # last turn an enemy was seen near this cell

        # Portals: direct and symmetry-inferred
        self.portal_partner = [-1] * self.N
        self.inferred_partner = [-1] * self.N
        self.known_portal_cells = set()
        self.portal_cooldown: dict[int, int] = {}
        self.cur_turn = 0

        # Precompute orbit cells for fast lookup
        self.orbits = [self._compute_orbit(i % w, i // w) for i in range(self.N)]

        # Precompute deposit cells around own vault (prefer adjacent 4 over vault tile itself)
        self.deposit_cells = []
        dr = cfg.get("deposit_range", 1)
        hx, hy = self.home
        for dy in range(-dr, dr + 1):
            for dx in range(-dr, dr + 1):
                if abs(dx) + abs(dy) <= dr:
                    nx, ny = hx + dx, hy + dy
                    if 0 <= nx < w and 0 <= ny < h:
                        self.deposit_cells.append(ny * w + nx)

        # Known vault cells cannot have rock or mines or ore
        for p, (vx, vy) in vaults.items():
            vi = vy * w + vx
            self.inferred_tile[vi] = OPEN

        # Total initial ore estimate once clusters seen
        self.total_observed_ore_tiles = 0

    def _detect_symmetry(self) -> str:
        if self.P == 2 and 0 in self.vaults and 1 in self.vaults:
            x0, y0 = self.vaults[0]
            x1, y1 = self.vaults[1]
            if x1 == self.W - 1 - x0 and y1 == self.H - 1 - y0:
                return "rot180"
        elif self.P == 4 and all(p in self.vaults for p in range(4)):
            x0, y0 = self.vaults[0]
            expected = [
                (x0, y0),
                (self.W - 1 - x0, y0),
                (self.W - 1 - x0, self.H - 1 - y0),
                (x0, self.H - 1 - y0),
            ]
            if all(self.vaults[p] == expected[p] for p in range(4)):
                return "mirror4"
        return "none"

    def _compute_orbit(self, x: int, y: int) -> list[int]:
        w, h = self.W, self.H
        if self.sym_mode == "rot180":
            pts = ((x, y), (w - 1 - x, h - 1 - y))
        elif self.sym_mode == "mirror4":
            pts = ((x, y), (w - 1 - x, y), (w - 1 - x, h - 1 - y), (x, h - 1 - y))
        else:
            return [y * w + x]
        out = []
        for px, py in pts:
            idx = py * w + px
            if idx not in out:
                out.append(idx)
        return out

    def update_cells(self, turn: int, cells: list[tuple[int, int, str, int, int]]):
        w = self.W
        for x, y, t_ch, ore_val, coin_val in cells:
            idx = y * w + x
            t = CHAR_TO_TILE.get(t_ch, OPEN)
            was_mine = self.tile[idx] == MINE
            self.tile[idx] = t
            self.ore[idx] = ore_val
            self.coins[idx] = coin_val
            self.seen_at[idx] = turn
            self.ever_seen[idx] = True
            self.ore_prior[idx] = 0  # direct observation supersedes prior
            if t != MINE:
                self.suspect_mine[idx] = False
            else:
                self.suspect_mine[idx] = True

            if t == PORTAL:
                self.known_portal_cells.add(idx)

            # Propagate immutable terrain & initial priors via verified symmetry
            if self.sym_mode != "none":
                # Permanent terrain: rock, oil, portal, or passable (mine is on passable ground)
                perm_t = OPEN if t == MINE else t
                for m_idx in self.orbits[idx]:
                    if m_idx == idx:
                        continue
                    if not self.ever_seen[m_idx]:
                        self.inferred_tile[m_idx] = perm_t
                        if perm_t == PORTAL:
                            self.known_portal_cells.add(m_idx)
                        if ore_val > 0 and self.ore_prior[m_idx] == 0 and self.enemy_touched[m_idx] < 0:
                            # Discount inferred ore slightly if later in game
                            decay = 1.0 if turn <= 25 else max(0.35, 1.0 - (turn - 25) / 180.0)
                            self.ore_prior[m_idx] = int(ore_val * decay)
                    if t == MINE and not was_mine and not self.ever_seen[m_idx]:
                        self.suspect_mine[m_idx] = True

    def update_portals(self, portal_pairs: list[tuple[int, int, int, int]]):
        w, h = self.W, self.H
        for ax, ay, bx, by in portal_pairs:
            a = ay * w + ax
            b = by * w + bx
            self.portal_partner[a] = b
            self.portal_partner[b] = a
            self.inferred_partner[a] = b
            self.inferred_partner[b] = a
            if self.sym_mode == "rot180":
                ma = (h - 1 - ay) * w + (w - 1 - ax)
                mb = (h - 1 - by) * w + (w - 1 - bx)
                if self.portal_partner[ma] < 0:
                    self.inferred_partner[ma] = mb
                    self.inferred_partner[mb] = ma
            elif self.sym_mode == "mirror4":
                pts_a = ((ax, ay), (w - 1 - ax, ay), (w - 1 - ax, h - 1 - ay), (ax, h - 1 - ay))
                pts_b = ((bx, by), (w - 1 - bx, by), (w - 1 - bx, h - 1 - by), (bx, h - 1 - by))
                for (pxa, pya), (pxb, pyb) in zip(pts_a, pts_b):
                    ia = pya * w + pxa
                    ib = pyb * w + pxb
                    if self.portal_partner[ia] < 0:
                        self.inferred_partner[ia] = ib
                        self.inferred_partner[ib] = ia

    def mark_enemy_presence(self, turn: int, enemies: list[dict]):
        w, h = self.W, self.H
        for e in enemies:
            ex, ey = e["x"], e["y"]
            for dy in range(-2, 3):
                ny = ey + dy
                if not (0 <= ny < h):
                    continue
                for dx in range(-2, 3):
                    nx = ex + dx
                    if 0 <= nx < w and abs(dx) + abs(dy) <= 2:
                        idx = ny * w + nx
                        self.enemy_touched[idx] = turn
                        if not self.ever_seen[idx] and self.ore_prior[idx] > 0:
                            self.ore_prior[idx] = int(self.ore_prior[idx] * 0.5)

    def mark_rock(self, idx: int):
        self.tile[idx] = ROCK
        self.ore[idx] = 0
        self.ore_prior[idx] = 0
        self.ever_seen[idx] = True
        for m_idx in self.orbits[idx]:
            self.inferred_tile[m_idx] = ROCK
            self.ore_prior[m_idx] = 0

    def clear_mine_if_stepped(self, idx: int):
        if self.tile[idx] == MINE:
            self.tile[idx] = OPEN
        self.suspect_mine[idx] = False

    def effective_tile(self, idx: int) -> int:
        t = self.tile[idx]
        if t != UNKNOWN:
            return t
        return self.inferred_tile[idx]

    def is_passable(self, idx: int) -> bool:
        t = self.effective_tile(idx)
        return t != ROCK and self.tile[idx] != MINE

    def unmapped_portals(self) -> list[int]:
        return [idx for idx in self.known_portal_cells if self.inferred_partner[idx] < 0 and self.tile[idx] != ROCK]

    def frontier_gain(self, idx: int) -> int:
        x, y = idx % self.W, idx // self.W
        g = 0
        if y > 0 and not self.ever_seen[idx - self.W]: g += 1
        if y + 1 < self.H and not self.ever_seen[idx + self.W]: g += 1
        if x > 0 and not self.ever_seen[idx - 1]: g += 1
        if x + 1 < self.W and not self.ever_seen[idx + 1]: g += 1
        return g

    def remaining_known_ore(self) -> int:
        return sum(self.ore) + int(0.5 * sum(self.ore_prior))
