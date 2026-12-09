# Conquest Miner V2 — local benchmark record

All results below are from the uploaded starter-kit engine, not from the official online leaderboard.

## Tests completed

| Test | Result |
|---|---|
| `cq check`, 150 turns, seeds 1 and 2 vs C++ starter | Both completed; 0 bot timeouts |
| 20 supplied tournament maps, 100 turns each, V2 as player 0 vs C++ starter | 20 wins / 20 games |
| `cq bench`, 120 turns, seeds 1–2, both seats vs original Python starter | 4 wins / 4 games |
| `cq bench`, 120 turns, seeds 1–2, both seats vs C++ starter | 4 wins / 4 games |
| Four-player free-for-all smoke test, 120 turns, seed 3, vs three C++ starters | V2 ranked first |
| Full 300-turn matches: seed 4, tournament maps m04 and m08 | V2 won all three recorded matches |

## Runtime observations

- No timeout in the 20-map, 100-turn test batch.
- Highest observed turn time in that batch: 152 ms against the engine's 250 ms budget.
- Four-player 120-turn smoke test: highest observed V2 turn time 83 ms.
- Final `cq check` at 150 turns completed both seeds without timeouts.

## Interpretation and limits

- The 20-map result is a 100-turn early-game test against the supplied C++ starter, not a 300-turn tournament guarantee.
- The 120-turn `cq bench` results use only two random seeds.
- The full-length sample is small.
- The starter C++ bot is a baseline opponent, not a proxy for strong participant bots.
- No public Code Conquest leaderboard was available to inspect through the public website/search results during this review.
- The Unstop event description mentions a dynamic in-game market in the offline finals, but the uploaded starter engine exposes fixed rover classes and team upgrades and has no separate market command. Confirm with the organisers whether the finals engine/API differs before relying on this controller unchanged.
