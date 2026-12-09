# Conquest Miner V2 — competitive Python controller

The official Python starter controller is upgraded in `Engine/starter_bots/python/bot.py`.
The engine, C++ starter, maps, protocol, CLI wheel, and VS Code extension are preserved.

## Strategy upgrades

- **Weighted Dijkstra navigation:** known rocks/mines are blocked; oil and unknown terrain carry extra movement cost; discovered portal pairs are used as shortcuts.
- **Return-aware mining economics:** ore targets are ranked by estimated banked ore per turn, including travel to the patch, mining actions, and the return trip to the vault.
- **Fog-of-war memory:** observed terrain, ore and dropped coins persist between turns; old ore observations lose confidence over time.
- **Multi-rover coordination:** rovers reserve deposits and next-step cells to reduce duplicate assignments and movement conflicts.
- **Combat focus fire:** only enough rovers are assigned to secure a kill; remaining units can attack a second threat. If an enemy is already in attack range, spare rovers trade damage instead of blindly mining.
- **Threat-aware economy:** the bot can invest in ARMOR/WEAPON when enemies approach home, otherwise it prioritises DRILL and later CARGO.
- **Adaptive fleet composition:** miner fleet size scales with map area; standard rovers can be spawned as defenders when an enemy approaches.
- **Protocol safety:** stdout contains only protocol responses; diagnostics go to stderr.

The bot is deterministic and uses only the Python standard library. It is a heuristic strategy, not an ML-trained model.

## Run locally

From `Engine/`:

```bash
make
./conquest starter_bots/python starter_bots/cpp
```

Use the included CLI from the project root:

```bash
pip install tools/code_conquest_cli-0.1.0-py3-none-any.whl
cq check Engine/starter_bots/python
cq bench Engine/starter_bots/python --vs cpp -n 20
```

## Important validation notes

See `V2_BENCHMARKS.md` for local test conditions and results. Local results are not official tournament leaderboard results and do not guarantee performance against unknown human submissions.
