#!/usr/bin/env python3
"""Package and verify Code_Conquest_V3_Submission.zip against every official submitting.md and cq check rule."""
import os
import py_compile
import shutil
import stat
import tempfile
import zipfile

ROOT = r"c:\Users\subra\OneDrive\CODE CONQUEST"
V3_DIR = os.path.join(ROOT, "v3_bot")
ZIP_PATH = os.path.join(ROOT, "Code_Conquest_V3_Submission.zip")
SUBMIT_DIR = os.path.join(ROOT, "SUBMISSION_PACKAGE")
SUBMIT_ZIP_PATH = os.path.join(SUBMIT_DIR, "Code_Conquest_V3_Submission.zip")
SUBMIT_GUIDE_PATH = os.path.join(SUBMIT_DIR, "SUBMIT_CHECKLIST.md")

INCLUDE_FILES = [
    "bot.cmd",
    "bot.py",
    "map_intel.py",
    "nav.py",
    "combat.py",
    "economy.py",
    "opponent.py",
    "strategy.py",
    "README.md",
]


def package_and_verify():
    # 1. Syntax & line-ending check every file
    for fn in INCLUDE_FILES:
        p = os.path.join(V3_DIR, fn)
        assert os.path.isfile(p), f"Missing required file: {p}"
        raw = open(p, "rb").read()
        if b"\r\n" in raw:
            open(p, "wb").write(raw.replace(b"\r\n", b"\n"))
        if fn.endswith(".py"):
            py_compile.compile(p, doraise=True)

    # 2. Write clean zip with bot.cmd at top level (no caches/replays/junk)
    with zipfile.ZipFile(ZIP_PATH, "w", compression=zipfile.ZIP_DEFLATED) as z:
        for fn in INCLUDE_FILES:
            z.write(os.path.join(V3_DIR, fn), arcname=fn)

    # 3. Verify every official rule from submitting.md
    zip_size = os.path.getsize(ZIP_PATH)
    with zipfile.ZipFile(ZIP_PATH, "r") as z:
        infos = z.infolist()
        names = [i.filename for i in infos]
        unzip_size = sum(i.file_size for i in infos)
        assert "bot.cmd" in names, "bot.cmd missing at top level"
        assert len(infos) <= 50, f"Too many files: {len(infos)}"
        assert zip_size <= 1_048_576, f"Zip too large: {zip_size}"
        assert unzip_size <= 2_097_152, f"Unzipped too large: {unzip_size}"
        for info in infos:
            n = info.filename
            assert not (info.flag_bits & 0x1), f"Encrypted entry: {n}"
            assert not stat.S_ISLNK(info.external_attr >> 16), f"Symlink not allowed: {n}"
            assert ".." not in n and not n.startswith("/") and "\\" not in n, f"Illegal path: {n}"
            assert not any(bad in n for bad in ("__pycache__", ".pyc", ".cq", "node_modules", "replay")), f"Disallowed artifact: {n}"
            assert b"\r" not in z.read(n), f"CRLF found in {n}"

    # 4. Copy ONLY this single .zip into SUBMISSION_PACKAGE/ and write SUBMIT_CHECKLIST.md
    os.makedirs(SUBMIT_DIR, exist_ok=True)
    for old in os.listdir(SUBMIT_DIR):
        if old.endswith(".zip"):
            os.remove(os.path.join(SUBMIT_DIR, old))
    shutil.copy2(ZIP_PATH, SUBMIT_ZIP_PATH)

    # 5. Extract ZIP into isolated temp dir and run cq-check-equivalent tests (seeds 1 & 2, 150 turns, vs starter_python & starter_cpp)
    import sys
    sys.path.insert(0, os.path.join(ROOT, "arena"))
    import runner

    tmp = tempfile.mkdtemp(prefix="cc_v3_verify_")
    check_rows = []
    try:
        with zipfile.ZipFile(SUBMIT_ZIP_PATH, "r") as z:
            z.extractall(tmp)
        bot_cmd_line = open(os.path.join(tmp, "bot.cmd"), "r", encoding="utf-8").read().strip()
        assert bot_cmd_line == "python3 -u bot.py", f"Unexpected bot.cmd: {bot_cmd_line!r}"
        for opp in ("starter_python", "starter_cpp"):
            opp_dir = os.path.join(ROOT, "arena", "bots", opp)
            for seed in (1, 2):
                res = runner.run_match([tmp, opp_dir], seed=seed, width=32, height=32, turns=150, collect_telemetry=True)
                p0 = res["players"][0]
                t0 = res["telemetry"][0]
                assert not p0["eliminated"], f"Eliminated on {opp} s{seed}: {p0['reason']}"
                assert p0["timeouts"] == 0, f"Timeouts on {opp} s{seed}: {p0['timeouts']}"
                assert p0["max_ms"] <= 150, f"Slow turn >60% budget: {p0['max_ms']} ms"
                assert t0["bad_stdout_lines"] == 0, "Stdout leak detected"
                check_rows.append(
                    f"| `{opp}` | {seed} | 150 | {'WIN' if res['winner']==0 else 'LOSS'} | "
                    f"{p0['score']} vs {res['players'][1]['score']} | {p0['max_ms']} ms | {p0['timeouts']} | {t0['warnings']} |"
                )
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    guide = f"""# Code Conquest V3 — Final Submission Package

## Upload ONLY This File
- **File to upload**: `Code_Conquest_V3_Submission.zip` (inside this folder `SUBMISSION_PACKAGE/`)

## Official Submission Rules Compliance
| Rule | Official Limit | Verified Value | Status |
|---|---|---|---|
| File type | One `.zip` per upload | `Code_Conquest_V3_Submission.zip` | PASS |
| Zip size | <= 1 MB (1,048,576 bytes) | {zip_size:,} bytes ({zip_size/1024:.1f} KB) | PASS |
| Unzipped size | <= 2 MB (2,097,152 bytes) | {unzip_size:,} bytes ({unzip_size/1024:.1f} KB) | PASS |
| File count | <= 50 files | {len(infos)} files | PASS |
| Required launcher | `bot.cmd` (top level or 1 folder) | `bot.cmd` at top level (`python3 -u bot.py`) | PASS |
| Disallowed items | Encrypted zips, symlinks, `..`, caches, `.cq/`, replays, `node_modules` | None present; pure LF line endings | PASS |

## Files Inside `Code_Conquest_V3_Submission.zip`
{chr(10).join(f"- `{n}`" for n in names)}

## Extracted-Archive `cq check` Verification Results (32x32, 150 Turns)
| Opponent | Seed | Turns | Outcome | Score | Max ms (Budget 250) | Timeouts | Engine Warnings |
|---|---:|---:|---|---:|---:|---:|---:|
{chr(10).join(check_rows)}

## How to Upload (`https://code-conquest.shaastra.org/submit`)
1. Log in at https://code-conquest.shaastra.org/login and open https://code-conquest.shaastra.org/submit.
2. Drop `SUBMISSION_PACKAGE/Code_Conquest_V3_Submission.zip` into the uploader.
3. Choose **Python** as the language, add an optional team note (e.g. `V3 adaptive strategic bot`), and click **Upload submission**.
4. **IMPORTANT**: If you already have an earlier active submission (e.g., V2), press **Make active** on this new V3 upload so ranked matches use V3 (max 6 uploads/hour; newest 20 kept).
5. If submitting via Unstop Prelims submission portal as well, upload the same `Code_Conquest_V3_Submission.zip` file (Unstop accepts `.zip` up to 50 MB).
"""
    with open(SUBMIT_GUIDE_PATH, "w", encoding="utf-8", newline="\n") as f:
        f.write(guide)

    print(f"ZIP OK: {ZIP_PATH} ({zip_size} bytes, {unzip_size} unzipped, {len(infos)} files)")
    print(f"SUBMISSION FOLDER READY: {SUBMIT_DIR}")
    for r in check_rows:
        print(" ", r)


if __name__ == "__main__":
    package_and_verify()
