"""Dynamic opponent behaviour modelling from legal protocol observations."""
from __future__ import annotations


class OpponentModel:
    def __init__(self, me: int, vaults: dict, w: int, h: int):
        self.me = me
        self.vaults = vaults
        self.home = vaults[me]
        self.W = w
        self.H = h
        self.center = (w // 2, h // 2)
        self.seen_enemy_ids: dict[int, str] = {}
        self.crossings = 0
        self.near_home_ticks = 0
        self.total_enemy_obs = 0
        self.style = "balanced"
        self.confidence = 0.0
        self.aggression = 0.35
        self.economy_focus = 0.50

    def update(self, turn: int, players: dict, enemies: list[dict], my_losses: int):
        rivals = [p for p, info in players.items() if p != self.me and info["alive"]]
        if not rivals:
            return

        home_to_center = abs(self.home[0] - self.center[0]) + abs(self.home[1] - self.center[1])
        for e in enemies:
            self.seen_enemy_ids[e["id"]] = e["cls"]
            self.total_enemy_obs += 1
            d_home = abs(e["x"] - self.home[0]) + abs(e["y"] - self.home[1])
            if d_home < home_to_center:
                self.crossings += 1
            if d_home <= 9:
                self.near_home_ticks += 1

        n_seen = max(1, len(self.seen_enemy_ids))
        std_cnt = sum(1 for c in self.seen_enemy_ids.values() if c == "STANDARD")
        econ_cnt = sum(1 for c in self.seen_enemy_ids.values() if c in ("MINER", "CARRIER"))
        std_ratio = std_cnt / n_seen
        econ_ratio = econ_cnt / n_seen

        max_wep = max(players[p]["levels"]["WEAPON"] for p in rivals)
        max_arm = max(players[p]["levels"]["ARMOR"] for p in rivals)
        max_drill = max(players[p]["levels"]["DRILL"] for p in rivals)
        max_cargo = max(players[p]["levels"]["CARGO"] for p in rivals)

        cross_rate = self.crossings / max(1, self.total_enemy_obs)
        agg = 0.45 * std_ratio + 0.25 * min(1.0, (max_wep + max_arm) / 3.0) + 0.30 * min(1.0, cross_rate * 2.0 + self.near_home_ticks * 0.05)
        eco = 0.50 * econ_ratio + 0.35 * min(1.0, (max_drill + max_cargo) / 3.0) + 0.15 * (1.0 - min(1.0, cross_rate * 1.5))

        self.aggression = max(0.0, min(1.0, agg))
        self.economy_focus = max(0.0, min(1.0, eco))
        self.confidence = min(1.0, (turn / 60.0) * 0.5 + min(1.0, len(self.seen_enemy_ids) / 10.0) * 0.5)

        if self.confidence < 0.25:
            self.style = "unknown"
        elif self.aggression >= 0.55 and (std_ratio >= 0.45 or max_wep >= 1 or self.near_home_ticks >= 3):
            self.style = "aggressive"
        elif self.economy_focus >= 0.55 and econ_ratio >= 0.55 and cross_rate < 0.25:
            self.style = "economic"
        elif cross_rate < 0.10 and max_arm >= 1:
            self.style = "defensive"
        else:
            self.style = "balanced"
