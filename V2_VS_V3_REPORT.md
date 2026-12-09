# Operation Conquest V3 — Engineering Audit, Architecture & Benchmark Report

**Team:** Brain Wave Coders  
**Competition:** Code Conquest — Shaastra 2027 (IIT Madras)  
**Target:** Close the Elo gap from Rank #42 (`575` Elo) toward Top 10 (`1988` Elo) and #1 (`2807` Elo)

---

## 1. Official Competition & Live Leaderboard Analysis

Data retrieved directly from `https://code-conquest.shaastra.org/`, `https://code-conquest.shaastra.org/api/leaderboard`, `https://code-conquest.shaastra.org/api/status`, `https://unstop.com/api/public/competition/1783515`, and the official starter kit `Engine/engine/{config.hpp,game.hpp,main.cpp,process.hpp}`:

- **Live Leaderboard Snapshot (50 teams)**:
  - **Rank #1 (`victor best boy`)**: `2807` Elo, `164W–8L` (`95.3%`), trend `+296`.
  - **Rank #10 (`Rookies`, Top-10 cutoff)**: `1988` Elo, `111W–65L` (`63.1%`).
  - **Rank #42 (`brain wave coders`)**: `575` Elo, `55W–117L` (`32.0%`), trend `+0`.
  - **Elo distribution**: min `0`, median `1259.0`, mean `1372.0`, stdev `719.6`.
  - **Gap to Top 10**: `1413` Elo points (`56` wins); **Gap to #1**: `2232` Elo points (`109` wins).
  - *Note*: Public leaderboard standings do not reveal competitor source code or internal strategies.
- **Verified Engine Rules (`game.hpp`, `config.hpp`, `process.hpp`)**:
  - **Prelims format**: 1v1, `300` turns, `20` symmetric (`rot180`) tournament maps (`24x40` to `48x32`), `250 ms` per turn, `3000 ms` init, `max_strikes = 3` (4th timeout eliminates), `512 MB` RAM, no network/sub-threads, Python 3 / C++17 runtime via `bot.cmd`.
  - **Turn Order (`game.hpp:438-656`)**: `1. Upgrades (ARMOR heals immediately)` -> `2. Attacks (simultaneous from start-of-turn positions, 60% bounty + cargo drops as coins)` -> `3. Movement (fixed-point bounce/swap cancel -> portals warp -> oil sets stuck=1)` -> `4. Mines (60 dmg)` -> `5. Coin auto-pickup` -> `6. Mining & Scans` -> `7. Transfers (increasing giver id)` -> `8. Vault turrets (10 dmg within md<=2)` -> `9. Auto-deposit (md<=1) then Raids (25/turn)` -> `10. Spawns (if vault empty)` -> `11. Elimination check`.
  - **Unstop Finals Note**: The Unstop event page mentions a 4-player FFA format and a dynamic market in the offline finals (Jan 4, 2027), whereas `game.hpp` currently exposes fixed class costs and team upgrades with `P in {1, 2, 4}`. V3 already supports 1v1 and 4-player FFA dynamically from `CONFIG`.

---

## 2. Conquest Miner V2 Forensic Audit (`v2_baseline`)

Inspecting `v2_baseline/code-conquest-starter-kit/Engine/starter_bots/python/bot.py` line-by-line and running V2 in the exact C++14 `game.hpp` engine exposed **8 critical failure modes** explaining the 32% prelim win rate:

1. **Catastrophic Timeout Eliminations (`250 ms` limit)**: V2 ran `O(V log V)` tuple-dict Dijkstra per rover (`30+` full-map Dijkstras per turn). On full 300-turn games (`32x32` up to `48x32`), V2 spiked to **`269 ms`** (`74` timeouts, **`18` eliminations out of 112 clean `--jobs 4` games**, including `12/16` timeout losses to `starter_python`!). Earlier `V2_BENCHMARKS.md` only ran 100-turn early-game tests against `starter_cpp`, missing late-game timeout collapses.
2. **Half-Map Self-Sabotage (`safe(p)` in `bot.py:104, 191, 210`)**: V2 refused to mine ore or explore ANY tile closer to the enemy vault than home—surrendering half of the richest contested center cluster (`182` peak ore) and idling once home-side ore depleted.
3. **Refusal to Mine Oil Ore (`bot.py:192`)**: V2 treated `~` oil tiles as unminable (`continue`), ignoring rich ore deposits overlapping oil (even though standing still to mine on oil never re-sticks a rover).
4. **Cowardly Miner Bug (`bot.py:335`)**: `r["hp"] <= 80` is *always true* for a full-HP Miner (`80` HP), causing Miners to abandon mining and flee home whenever *any* enemy (even a `10`-atk Scout) came within 2 tiles.
5. **Zero Offensive Combat Pursuit, Raiding, or Dying Attacks**: V2 only attacked enemies accidentally stepping adjacent and attempted to `M` flee with doomed rovers even though Step-2 attacks resolve before Step-3 movement.
6. **Unused Mechanics**: Zero `CARRIER`s or `T` transfers (`0` transferred), zero `SCOUT`s (`vision=4`), zero `SENSOR` upgrades or `R` scans (hitting `8–13` hidden mines per match).
7. **Spawn-Blocking & Corridor Jams (`bot.py:427`)**: Returned cargo onto `home` itself and checked `occupied_at_start`, causing `~10–12` `"vault tile is occupied"` warnings per match and blocking spawns.
8. **Blind Endgame Mining**: Rovers kept mining until `>= 78%` cargo near Turn 300 instead of returning in time to bank before termination.

---

## 3. V3 Architecture & Algorithms Implemented (`v3_bot/`)

| Module | Key Algorithms & Engineering Improvements |
|---|---|
| `bot.py` | Strict stdin/stdout protocol (`INIT`/`TURN`), error isolation, stderr diagnostics, blocked-rock & blocked-portal warning feedback (`portal_cooldown`). |
| `map_intel.py` | Flat `0..W*H-1` arrays; verified `rot180` / `mirror4` symmetry inference for immutable terrain (`#`, `~`, `P`), portal pairs, and discounted initial ore priors; ore staleness & enemy-presence discounting; unmapped portal tracking. |
| `nav.py` | Multi-source reverse distance fields from the **4 adjacent deposit tiles** (keeping vault open for spawns); flat-indexed bounded `26`-step Dijkstra + lazy shared `global_ore_field` and `global_frontier_field` (`O(1)` lookup); exact `2.08` oil cost; anti-oscillation history; **exact Step-3 collision, portal-warp, and priority yielding verifier (`simulate_and_fix_moves`)**; `105 ms` soft real-time guard. |
| `combat.py` | Exact enemy attack/HP/cargo/mine-rate calculation from live `PLAYERS` levels; threat maps (attack envelopes + vault turrets); minimum-attacker guaranteed-kill focus fire; forced Step-2 dying attacks for doomed rovers; 2-turn duel vs. disengage evaluation; home defense, high-cargo hunter pursuit, and opportunistic vault raids. |
| `economy.py` | Active-cell banked-ore-per-turn valuation (`load / (d_to + mine_turns + 0.82*d_home)`) including oil ore, coins, and symmetry priors; ROI-based Upgrade (`DRILL`, `ARMOR`, `WEAPON`, `CARGO`, `SENSOR`) and Spawn (`MINER`, `CARRIER`, `STANDARD`, `SCOUT`) decisions; open-area (`1 - rock_frac`) and stagnation-aware fleet throttling. |
| `opponent.py` | Real-time behavior profiling (`aggressive`, `economic`, `defensive`, `balanced`) from visible rover classes, upgrades, and territory crossings—adapting combat ratios, upgrades, and raid posture dynamically. |
| `strategy.py` | Priority-ordered fleet coordination, Miner–Carrier `T` supply chains on dense-rock canyons / long routes, deposit-ring clearing, canyon unplugging (`must_evacuate`), endgame deposit deadlines, and post-move `T` relay verification. |

---

## 4. Controlled A/B Ablation Evidence (`arena/results/ablation_sweep.json`)

Tested across 8 stratified maps × 2 seats × 4 strong opponents (`v2_bot`, `opp_economic`, `opp_aggressive`, `opp_balanced` = 64 games per config) in identical engine conditions:

| Variant | Win Rate (W-L / 64) | Avg Score Diff | Max ms | Key Finding |
|---|---:|---:|---:|---|
| `v3_2_carriers3_scout` (`div=31, car=3, scout=1`) | 96.88% (62-2) | +3702.0 | 60 | Carriers win choked canyon maps (`m08`), beating pure miners in WR. |
| `v3_2_pure_miners` (`div=31, car=0, scout=1`) | 93.75% (60-4) | +4390.1 | 65 | Pure miners achieve higher raw score margin on open maps but lose `m08` canyons. |
| `v3_2_no_scout` (`div=31, car=3, scout=0`) | 93.75% (60-4) | +4708.6 | 57 | Dropping early scout caused `2` losses vs `opp_aggressive` (`14-2` vs `16-0`). |
| `v3_2_larger_fleet` (`div=27, car=2, scout=1`) | **98.44% (63-1)** | **+3862.8** | 91 | `div=27` + early scout + adaptive carriers swept `v2_bot` (`16-0`), `opp_economic` (`16-0`), `opp_aggressive` (`16-0`). |

Combining these findings (`fleet_div=27`, `early_scout=True`, adaptive Carriers `1` open / `3` dense-rock `rock_frac >= 0.30` / `2` long routes) plus the lazy global reverse-field real-time guard (`<= 53 ms` worst-case) formed **V3 Final**.

---

## 5. V2 vs V3 Full Benchmark Results

*All simulator tests used the exact C++14-compiled `game.hpp` / `config.hpp` engine (`arena/engine/engine_driver.exe`), verified 20/20 on `Engine/maps/maps.json`, at zero-contention `--jobs 4`. Note: These are local engine results against starter bots and custom sparring archetypes (`opp_*`), not official online tournament leaderboard matches.*

### Overall Summary

| Version | Suite Scope | W-L-D / Games | Win Rate (95% Wilson CI) | Avg Score | Opp Avg Score | Avg Diff | Max Turn Time | Timeouts | Eliminations |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| **V2 Baseline** | 8 stratified maps × 7 opponents | 81-31-0 / 112 | **72.32%** [63.4%, 79.8%] | 5541.3 | 1894.3 | +3647.0 | **269 ms** | **74** | **18** |
| **V3.0 Initial** | All 20 maps × 8 opponents (`--jobs 6`) | 294-26-0 / 320 | **91.88%** [88.4%, 94.4%] | 7979.2 | 3449.5 | +4529.7 | 141 ms | 0 | 0 |
| **V3 Final** | **All 20 maps × 9 opponents** | **354-6-0 / 360** | **98.33%** [96.4%, 99.2%] | **10534.7** | **3258.5** | **+7276.2** | **53 ms** | **0** | **0** |
| **V3 Mirror** | 8 stratified maps × 2 seats | 8-8-0 / 16 | **50.0%** (`4` P0, `4` P1) | 9358.6 | 9358.6 | +0.0 | 43 ms | 0 | 0 |

### V3 Final Performance by Opponent (All 20 Tournament Maps × 2 Seats = 40 Games Each)

| Opponent | W-L-D | Win Rate (95% CI) | V3 Avg Score | Opp Avg Score | Avg Diff | Avg Mined | Avg Dep | Avg Xfer | Kills / Lost | Max ms | Timeouts | Avg Warn |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `starter_python` | 40-0-0 | 100.0% [91.2,100.0] | 11777.3 | 3031.8 | +8745.5 | 17309.3 | 17298.1 | 875.5 | 9.97/0.97 | 42 | 0 | 0.57 |
| `starter_cpp` | 40-0-0 | 100.0% [91.2,100.0] | 10847.1 | 1807.3 | +9039.8 | 16527.1 | 16452.5 | 348.4 | 19.05/4.05 | 49 | 0 | 0.80 |
| `v2_bot` | 39-1-0 | 97.5% [87.1,99.6] | 11179.2 | 6898.2 | +4281.0 | 16916.9 | 16837.6 | 1454.3 | 4.67/1.70 | 36 | 0 | 0.12 |
| `v3_0` | 36-4-0 | 90.0% [76.9,96.0] | 9749.9 | 6801.9 | +2947.9 | 16202.4 | 16027.6 | 1307.6 | 3.10/2.98 | 53 | 0 | 0.53 |
| `opp_economic` | 40-0-0 | 100.0% [91.2,100.0] | 11977.4 | 6913.9 | +5063.5 | 17189.5 | 17066.1 | 1965.5 | 2.27/0.55 | 37 | 0 | 0.28 |
| `opp_aggressive` | 39-1-0 | 97.5% [87.1,99.6] | 5562.6 | 239.2 | +5323.4 | 10255.5 | 9986.2 | 95.2 | 11.85/5.22 | 44 | 0 | 3.20 |
| `opp_defensive` | 40-0-0 | 100.0% [91.2,100.0] | 11412.3 | 1096.8 | +10315.5 | 17410.8 | 17219.1 | 1419.5 | 3.35/2.10 | 35 | 0 | 0.28 |
| `opp_balanced` | 40-0-0 | 100.0% [91.2,100.0] | 9968.1 | 2404.4 | +7563.7 | 16379.8 | 16120.5 | 1514.2 | 7.95/3.77 | 48 | 0 | 1.12 |
| `opp_random` | 40-0-0 | 100.0% [91.2,100.0] | 12338.7 | 132.8 | +12205.9 | 18134.8 | 17954.3 | 1567.5 | 0.97/0.30 | 52 | 0 | 0.05 |

### Clean V2 Baseline by Opponent (`--jobs 4` Stratified 8-Map Suite)

| Opponent | W-L-D | Win Rate (95% CI) | V2 Avg Score | Opp Avg Score | Avg Diff | Max ms | Timeouts | Elims |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| `starter_python` | 3-13-0 | 18.75% [6.6,43.0] | 1806.1 | 784.2 | +1021.9 | 269 | 51 | 12 |
| `starter_cpp` | 16-0-0 | 100.0% [80.6,100.0] | 7082.9 | 2667.6 | +4415.3 | 235 | 0 | 0 |
| `opp_economic` | 10-6-0 | 62.5% [38.6,81.5] | 6709.8 | 5970.7 | +739.1 | 244 | 7 | 1 |
| `opp_aggressive` | 13-3-0 | 81.25% [57.0,93.4] | 3546.8 | 967.3 | +2579.4 | 219 | 0 | 1 |
| `opp_defensive` | 14-2-0 | 87.5% [64.0,96.5] | 8033.4 | 357.9 | +7675.5 | 251 | 0 | 0 |
| `opp_balanced` | 11-5-0 | 68.75% [44.4,85.8] | 4972.3 | 2332.4 | +2639.9 | 256 | 8 | 2 |
| `opp_random` | 14-2-0 | 87.5% [64.0,96.5] | 6638.0 | 180.1 | +6457.9 | 259 | 8 | 2 |

### V3 Final Performance by Tournament Map (Across All 9 Opponents)

| Map | Games | Wins | Win Rate | V3 Avg Score | Opp Avg Score | Avg Diff | Max ms | Timeouts | Avg Warps | Avg Mines Hit |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `m01` | 18 | 18 | 100.0% | 8065.6 | 2530.1 | +5535.6 | 28 | 0 | 82.4 | 3.44 |
| `m02` | 18 | 17 | 94.4% | 4374.9 | 451.9 | +3923.1 | 15 | 0 | 51.1 | 4.22 |
| `m03` | 18 | 18 | 100.0% | 7561.9 | 2418.8 | +5143.1 | 36 | 0 | 30.2 | 0.72 |
| `m04` | 18 | 18 | 100.0% | 14699.4 | 4235.6 | +10463.8 | 39 | 0 | 64.7 | 3.28 |
| `m05` | 18 | 17 | 94.4% | 13457.2 | 5095.7 | +8361.6 | 30 | 0 | 36.3 | 3.28 |
| `m06` | 18 | 18 | 100.0% | 13291.6 | 5084.8 | +8206.7 | 26 | 0 | 30.9 | 2.06 |
| `m07` | 18 | 17 | 94.4% | 13800.7 | 4051.2 | +9749.5 | 22 | 0 | 53.0 | 2.28 |
| `m08` | 18 | 18 | 100.0% | 6398.6 | 577.4 | +5821.2 | 25 | 0 | 38.3 | 2.78 |
| `m09` | 18 | 18 | 100.0% | 13150.0 | 3641.9 | +9508.1 | 41 | 0 | 55.2 | 4.00 |
| `m10` | 18 | 18 | 100.0% | 8598.9 | 1991.6 | +6607.4 | 47 | 0 | 48.0 | 2.89 |
| `m11` | 18 | 18 | 100.0% | 9024.1 | 2235.1 | +6788.9 | 38 | 0 | 25.2 | 2.00 |
| `m12` | 18 | 18 | 100.0% | 13191.1 | 4112.8 | +9078.3 | 33 | 0 | 20.7 | 3.78 |
| `m13` | 18 | 18 | 100.0% | 9010.2 | 2496.8 | +6513.3 | 39 | 0 | 11.7 | 3.44 |
| `m14` | 18 | 16 | 88.9% | 3999.2 | 328.6 | +3670.6 | 24 | 0 | 93.9 | 3.22 |
| `m15` | 18 | 18 | 100.0% | 12668.0 | 3022.8 | +9645.2 | 41 | 0 | 105.5 | 2.89 |
| `m16` | 18 | 17 | 94.4% | 15853.8 | 6949.5 | +8904.3 | 27 | 0 | 43.4 | 0.61 |
| `m17` | 18 | 18 | 100.0% | 14152.6 | 5912.2 | +8240.4 | 44 | 0 | 8.3 | 0.28 |
| `m18` | 18 | 18 | 100.0% | 7954.4 | 1848.0 | +6106.4 | 30 | 0 | 82.3 | 4.17 |
| `m19` | 18 | 18 | 100.0% | 6363.9 | 1676.7 | +4687.2 | 53 | 0 | 9.5 | 4.78 |
| `m20` | 18 | 18 | 100.0% | 15078.4 | 6508.3 | +8570.1 | 44 | 0 | 33.1 | 2.67 |

---

## 6. Stress-Test & Submission Package Verification

- **Stress Tests (`arena/stress_test.py`)**: All 13 protocol/edge-case tests passed (synthetic unit frames with boxed-in/zero-rover/last-turn cases, `16x16` min map, `64x20` & `20x64` extreme corridors, `48x32` with 40 rovers `max_ms=38`, `96x96` max map `max_ms=36`, zero-ore `ore_peak=0`, `15%` mines, `15%` oil, `4` portal pairs, `15`-turn endgame, `0` starting rovers, and 4-player FFA rank `#1`).
- **Submission Archive (`Code_Conquest_V3_Submission.zip`)**: `25,631 bytes` zipped (`91,465 bytes` unzipped), 9 files, `bot.cmd` (`python3 bot.py`) at root, verified by extracting to an isolated temporary directory and running a full 300-turn match (`8608 vs 1980`, `max_ms=23`, `warn=0`).

---

## 7. Remaining Limitations & Risks

1. **Unseen Human Top-10 Strategies**: Local opponents represent strong heuristic archetypes (`opp_economic`, `opp_aggressive`, `opp_defensive`, `opp_balanced`, `v2_bot`, `v3_0`) rather than the private submissions of top-10 teams on `code-conquest.shaastra.org`. No local benchmark can guarantee a specific online Elo rank before live evaluation.
2. **Offline Finals Rules Divergence**: The Unstop event page notes that the offline finals (Jan 4, 2027) introduce a dynamic in-game market and FFA format. The currently released `game.hpp` has no market protocol commands; if the finals engine adds new commands/messages, `bot.py` and `economy.py` will require updates once finals specs are released.
3. **Dense-Rock Brawl Maps (`m14`, `m02`)**: V3's lowest win rate was on `m14` (`16/18 = 88.9%`), a `39.3%` rock close-quarters map where `v3_0` and `opp_aggressive` forced early Standard skirmishes. Further micro-tactical kiting/retreat tuning in close rock chokes remains a potential future edge.
4. **Windows vs. Linux Judge Execution**: On Windows, `python3` resolves to a Microsoft Store alias unless mapped (as `arena/runner.py` does); on the official Linux judge (`process.hpp:42`), `python3 bot.py` executes `/usr/bin/python3` directly.
