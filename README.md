# Operation Conquest — V3 Autonomous Bot (`Brain Wave Coders`)

Competitive Python 3 controller and automated C++14 simulation/benchmarking arena for **Shaastra 2027 Code Conquest**.

## Project Layout

- `Code_Conquest_V3_Submission.zip`: Final tournament submission archive (`bot.cmd` at root, `25.6 KB` zipped / `91.5 KB` unzipped, 9 files, Python stdlib only).
- `Code_Conquest_V2_Submission.zip` & `v2_baseline/`: Preserved original V2 baseline submission and starter kit.
- `v3_bot/`: Final V3 modular Python bot source (`bot.cmd`, `bot.py`, `map_intel.py`, `nav.py`, `combat.py`, `economy.py`, `opponent.py`, `strategy.py`, `README.md`).
- `arena/`: Automated match, benchmark, ablation, and stress-test system built around a C++14-compiled exact `game.hpp` / `config.hpp` engine driver (`arena/engine/engine_driver.exe`, verified 20/20 against `Engine/maps/maps.json`):
  - `arena/runner.py`: Parallel subprocess protocol runner with exact millisecond timing & event telemetry.
  - `arena/run_suite.py`: Full 20-map × 2-seat multi-opponent tournament suite.
  - `arena/ab_opt.py` & `arena/sweep_v3.py`: Controlled A/B ablation framework.
  - `arena/run_v2_baseline.py`: Clean zero-contention V2 baseline + V3 mirror benchmark.
  - `arena/stress_test.py`: Protocol unit tests, extreme map dimensions (`16x16` to `96x96`), 40-rover stress, dense mines/oil/portals, zero-ore, and 4-player FFA tests.
  - `arena/bots/`: Sparring opponents (`starter_python`, `starter_cpp`, `v2_bot`, `v3_0`, `opp_economic`, `opp_aggressive`, `opp_defensive`, `opp_balanced`, `opp_random`).
  - `arena/results/`: Raw CSV match datasets and JSON summaries.
- `build_submission.py`: Packages `Code_Conquest_V3_Submission.zip`, validates limits/syntax, and runs a full extracted-archive match check.
- `V2_VS_V3_REPORT.md`: Full V2 audit, V3 engineering rationale, ablation data, V2-vs-V3 benchmark comparisons, and known limitations/risks.

## Launch & Verification

- Official Linux runtime (`bot.cmd`): `python3 bot.py`
- Verify & repackage submission: `python build_submission.py`
- Run edge-case & protocol stress tests: `python arena/stress_test.py v3_bot`
- Run full 20-map benchmark suite: `python arena/run_suite.py v3_bot --name v3_final --jobs 4 --out-dir arena/results/v3_final_rt`
