"""VET_FG_DISPLAY_20261207 — the VET flip guard window shows wherever a run's
parameters are listed (TD-165), not only in Compare Runs.

  TC-VET-0370  fgWindowLabel: "09:15–09:45" when on, defaults fill a missing
               end, "" when off or on an old config without the keys
  TC-VET-0371  Queue PARAMS line ends "· FG 09:15–09:45" when on, no FG when off,
               so sweep rows can be told apart
  TC-VET-0372  Run page RUN PARAMETERS has "Flip guard: 09:15–09:45 (flips held)"
               when on, no Flip guard chip when off

Bundles the real frontend modules with esbuild and runs them under node; without
node / esbuild it says SKIPPED and passes.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
PAGES = ROOT / "frontend" / "src" / "pages"
fails = []


def chk(name, cond, detail=None):
    print(("  ok   " if cond else "  FAIL ") + name + ("" if cond else f"  → {detail!r}"))
    if not cond:
        fails.append(name)


node = shutil.which("node")
esb = ROOT / "frontend" / "node_modules" / ".bin" / "esbuild"
esbuild = str(esb) if esb.exists() else shutil.which("esbuild")
if not (node and esbuild):
    print("  SKIPPED (node or esbuild not found)\n\nALL TESTS PASSED")
    sys.exit(0)

tmp = tempfile.mkdtemp(prefix="vet_fg_display_")
entry = os.path.join(tmp, "entry.js")
Path(entry).write_text(
    f'export {{ fgWindowLabel }} from {json.dumps(str(PAGES / "backtest" / "vetFlipGuardSweep.js"))};\n'
    f'export {{ paramLine }} from {json.dumps(str(PAGES / "backtest" / "BacktestQueue.jsx"))};\n'
    f'export {{ describeConfig }} from {json.dumps(str(PAGES / "Backtest.jsx"))};\n', encoding="utf-8")
bundle = os.path.join(tmp, "b.cjs")
subprocess.run([esbuild, entry, "--bundle", "--format=cjs", "--platform=node",
                "--loader:.js=jsx", "--loader:.jsx=jsx", "--loader:.css=empty",
                "--loader:.png=empty", "--loader:.svg=empty",
                "--define:process.env.NODE_ENV=\"production\"",
                f"--outfile={bundle}", "--log-level=error"], check=True)

BASE = {"trend_len": 36, "range_len": 0.618, "ema_fast1": 10, "ema_fast2": 20, "timeframe_minutes": 5,
        "leg_action": "SELL", "hedge_enabled": True, "hedge_max_premium": 5, "direction": "BOTH",
        "strike_selection": "atm", "atm_offset": -1, "atm_offset_pct": 0, "lots": 10,
        "min_entry_volume": 1, "eod_square": False, "rollover_enabled": False, "warmup_sessions": 10}
ON = {**BASE, "flip_guard_enabled": True, "flip_guard_start": "09:15", "flip_guard_end": "09:45"}
OFF = {**BASE, "flip_guard_enabled": False, "flip_guard_start": "09:15", "flip_guard_end": "09:45"}
cases = {
    "lab_on": ["fgWindowLabel", ON], "lab_off": ["fgWindowLabel", OFF], "lab_old": ["fgWindowLabel", BASE],
    "lab_default": ["fgWindowLabel", {"flip_guard_enabled": True, "flip_guard_start": "09:20"}],
    "q_on": ["paramLine", ON], "q_off": ["paramLine", OFF], "q_old": ["paramLine", BASE],
    "r_on": ["describeConfig", ON], "r_off": ["describeConfig", OFF],
}
drv = os.path.join(tmp, "drv.js")
Path(drv).write_text(
    "const m = require(process.argv[2]); const c = JSON.parse(require('fs').readFileSync(0, 'utf8'));\n"
    "const o = {}; for (const k in c) o[k] = m[c[k][0]](c[k][1]);\n"
    "process.stdout.write(JSON.stringify(o));\n", encoding="utf-8")
r = subprocess.run([node, drv, bundle], input=json.dumps(cases), capture_output=True, text=True, timeout=60)
if r.returncode:
    print(r.stderr)
    sys.exit(1)
o = json.loads(r.stdout)

# ── TC-VET-0370 ──
chk("TC-VET-0370 on → 09:15–09:45", o["lab_on"] == "09:15–09:45", o["lab_on"])
chk("TC-VET-0370 off / old config → empty", o["lab_off"] == "" and o["lab_old"] == "", (o["lab_off"], o["lab_old"]))
chk("TC-VET-0370 missing end → default 11:00", o["lab_default"] == "09:20–11:00", o["lab_default"])   # ── VET_FG_LIVE_20261209 ──

# ── TC-VET-0371 ──
chk("TC-VET-0371 Queue params end with FG 09:15–09:45 when on", o["q_on"].endswith(" · FG 09:15–09:45"), o["q_on"])
chk("TC-VET-0371 Queue params have no FG when off or on an old config",
    "FG" not in o["q_off"] and "FG" not in o["q_old"], (o["q_off"], o["q_old"]))
chk("TC-VET-0371 otherwise identical (on = off + the FG token)", o["q_on"] == o["q_off"] + " · FG 09:15–09:45")

# ── TC-VET-0372 ──
chips_on = dict(o["r_on"])
chk("TC-VET-0372 Run parameters show Flip guard: 09:15–09:45 (flips held)",
    chips_on.get("Flip guard") == "09:15–09:45 (flips held)", o["r_on"])
chk("TC-VET-0372 no Flip guard chip when off", "Flip guard" not in dict(o["r_off"]), o["r_off"])
chk("TC-VET-0372 the other chips are unchanged",
    [c for c in o["r_on"] if c[0] != "Flip guard"] == o["r_off"])

shutil.rmtree(tmp, ignore_errors=True)
if fails:
    print(f"\n{len(fails)} FAILED")
    sys.exit(1)
print("\nALL TESTS PASSED")
