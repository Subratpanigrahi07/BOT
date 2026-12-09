# Code Conquest V3 — Brain Wave Coders

Autonomous multi-rover strategic controller for **Code Conquest** (Python 3 standard library only, zero external dependencies).

## Launch & Execution

- **Entrypoint (`bot.cmd`)**: `python3 bot.py`
- **Environment**: Python 3.8+ (tested on Python 3.13.1), single-process stdin/stdout protocol (`INIT` -> `READY`, `TURN` -> `<turn>;<commands>`), diagnostics strictly on `stderr`.
- **Execution footprint**: Typical turn time `4–35 ms` with an internal `105 ms` soft real-time guard ensuring zero timeouts against the `250 ms` engine budget.

## Architecture Overview

- `bot.py`: Protocol parser, turn loop, error recovery, and stderr diagnostics.
- `map_intel.py`: Persistent fog-of-war memory, verified `rot180`/`mirror4` symmetry terrain & initial-ore inference, portal pair symmetry, blocked-portal cooldowns, ore-staleness tracking, and mine suspicion flags.
- `nav.py`: Flat-indexed bounded Dijkstra & multi-source reverse distance fields (from the 4 vault deposit neighbors so the spawn tile stays open), exact oil-turn modeling (`2.08` cost), portal-aware routing, anti-oscillation history, and an exact Step-3 collision/portal/yield verifier (`simulate_and_fix_moves`).
- `combat.py`: Exact enemy stat computation from live `CONFIG` & `PLAYERS` upgrade levels, threat maps (enemy attack envelopes + vault turrets), minimum-attacker guaranteed-kill focus fire, doomed-rover dying attacks, and 2-turn duel vs. disengage evaluation.
- `economy.py`: Active-cell banked-ore-per-turn valuation (including oil ore, coins, inferred priors, return distance, and remaining-turn horizon), quantitative Upgrade & Spawn ROI engine (`DRILL`, `CARGO`, `SENSOR`, `ARMOR`, `WEAPON`; `MINER`, `CARRIER`, `STANDARD`, `SCOUT`), open-area & congestion-aware fleet scaling.
- `opponent.py`: Real-time opponent classification (`aggressive`, `economic`, `defensive`, `balanced`) from visible classes, upgrades, and territory crossings.
- `strategy.py`: Fleet-level coordination, Miner-Carrier `T` supply chains on dense-rock/long routes, endgame deposit deadlines & post-move relay transfers, canyon unplugging & deposit-ring clearing, and soft real-time budget fallback.
