# Code Conquest V3 — Final Submission Package

## Upload ONLY This File
- **File to upload**: `Code_Conquest_V3_Submission.zip` (inside this folder `SUBMISSION_PACKAGE/`)

## Official Submission Rules Compliance
| Rule | Official Limit | Verified Value | Status |
|---|---|---|---|
| File type | One `.zip` per upload | `Code_Conquest_V3_Submission.zip` | PASS |
| Zip size | <= 1 MB (1,048,576 bytes) | 25,634 bytes (25.0 KB) | PASS |
| Unzipped size | <= 2 MB (2,097,152 bytes) | 91,468 bytes (89.3 KB) | PASS |
| File count | <= 50 files | 9 files | PASS |
| Required launcher | `bot.cmd` (top level or 1 folder) | `bot.cmd` at top level (`python3 -u bot.py`) | PASS |
| Disallowed items | Encrypted zips, symlinks, `..`, caches, `.cq/`, replays, `node_modules` | None present; pure LF line endings | PASS |

## Files Inside `Code_Conquest_V3_Submission.zip`
- `bot.cmd`
- `bot.py`
- `map_intel.py`
- `nav.py`
- `combat.py`
- `economy.py`
- `opponent.py`
- `strategy.py`
- `README.md`

## Extracted-Archive `cq check` Verification Results (32x32, 150 Turns)
| Opponent | Seed | Turns | Outcome | Score | Max ms (Budget 250) | Timeouts | Engine Warnings |
|---|---:|---:|---|---:|---:|---:|---:|
| `starter_python` | 1 | 150 | WIN | 947 vs 99 | 13 ms | 0 | 0 |
| `starter_python` | 2 | 150 | WIN | 1776 vs 105 | 16 ms | 0 | 0 |
| `starter_cpp` | 1 | 150 | WIN | 947 vs 118 | 10 ms | 0 | 0 |
| `starter_cpp` | 2 | 150 | WIN | 1821 vs 60 | 19 ms | 0 | 0 |

## How to Upload (`https://code-conquest.shaastra.org/submit`)
1. Log in at https://code-conquest.shaastra.org/login and open https://code-conquest.shaastra.org/submit.
2. Drop `SUBMISSION_PACKAGE/Code_Conquest_V3_Submission.zip` into the uploader.
3. Choose **Python** as the language, add an optional team note (e.g. `V3 adaptive strategic bot`), and click **Upload submission**.
4. **IMPORTANT**: If you already have an earlier active submission (e.g., V2), press **Make active** on this new V3 upload so ranked matches use V3 (max 6 uploads/hour; newest 20 kept).
5. If submitting via Unstop Prelims submission portal as well, upload the same `Code_Conquest_V3_Submission.zip` file (Unstop accepts `.zip` up to 50 MB).
