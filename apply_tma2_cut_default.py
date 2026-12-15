#!/usr/bin/env python3
# apply_tma2_cut_default.py — fence TMA2_CUT_DEFAULT_20261215 (parent TMA2_WEEKEND_KICKER_20261214)
# Anbu 15 Dec 2026: "Yes, cut losers". Timberwolf's default is now "Carry winners, cut losers"
# (cut_neg_mtm_eod ON), as in Bible Ed 1 and the weekend-kicker study. New setups, the Backtest
# form and the Settings page start with it ON. A setup that already saved its own choice keeps it.
#   backend/app/config/strategy_loader.py   TMA_V2 default cut_neg_mtm_eod True
#   frontend/src/pages/Settings.jsx         DEFAULT_TMA2_CONFIG.cut_neg_mtm_eod true
#   frontend/src/pages/Backtest.jsx         tma2MtmCut starts ON when nothing is saved
# Run: python3 apply_tma2_cut_default.py   Undo: --rollback   Flags: --repo PATH, --skip-tests, --force
import os, shutil, subprocess, sys, tempfile
FENCE, PARENT = "TMA2_CUT_DEFAULT_20261215", "TMA2_WEEKEND_KICKER_20261214"
BUILD = {"backend/": "desktop/src-tauri/backend/", "frontend/": "desktop/src-tauri/frontend/"}
args = sys.argv[1:]
repo = os.path.abspath(args[args.index("--repo") + 1]) if "--repo" in args else os.getcwd()
def die(m): print("✗ " + m); sys.exit(1)
if not os.path.isdir(os.path.join(repo, "backend", "app")): die("not the scalp-app repo")
EDITS = {
 "backend/app/config/strategy_loader.py": [(
  '        "cut_neg_mtm_eod": False,          # frozen study: carry all\n        "session_start": "09:15",\n        "session_end":   "15:10",',
  '        "cut_neg_mtm_eod": True,           # ── TMA2_CUT_DEFAULT_20261215 ── Bible Ed 1: carry winners, cut losers (was False: carry all)\n        "session_start": "09:15",\n        "session_end":   "15:10",')],
 "frontend/src/pages/Settings.jsx": [(
  '  trade_mode: "POSITIONAL",\n  cut_neg_mtm_eod: false,\n  session_start: "09:15",\n  session_end: "15:10",',
  '  trade_mode: "POSITIONAL",\n  cut_neg_mtm_eod: true,   // ── TMA2_CUT_DEFAULT_20261215 ── carry winners, cut losers (Bible Ed 1)\n  session_start: "09:15",\n  session_end: "15:10",')],
 "frontend/src/pages/Backtest.jsx": [(
  'useState(tma2Saved.mtmCut ?? false);   // ── NEG_MTM_EOD_CUT ──',
  'useState(tma2Saved.mtmCut ?? true);   // ── NEG_MTM_EOD_CUT ── ── TMA2_CUT_DEFAULT_20261215 ── ON unless saved')],
}
def targets():
    for rel in EDITS:
        yield rel, os.path.join(repo, rel)
        for a, b in BUILD.items():
            if rel.startswith(a) and os.path.isdir(os.path.join(repo, b)):
                yield rel, os.path.join(repo, b + rel[len(a):])
if "--rollback" in args:
    n = 0
    for _, p in targets():
        if os.path.exists(p + ".bak-" + FENCE): shutil.copy2(p + ".bak-" + FENCE, p); os.remove(p + ".bak-" + FENCE); n += 1
    print(f"rolled back {n} file(s)"); sys.exit(0)
if PARENT not in open(os.path.join(repo, "backend/app/engine/tma2/tma2_trade_manager.py"), encoding="utf-8").read(): die(f"parent fence {PARENT} missing")
st = subprocess.run(["git", "status", "--porcelain", "--"] + list(EDITS), cwd=repo, capture_output=True, text=True).stdout
if st.strip() and "--force" not in args: die("uncommitted changes on a target:\n" + st)
plan = []
for rel, p in targets():
    cur = open(p, encoding="utf-8").read()
    if FENCE in cur: print("  already applied:", rel); continue
    new = cur
    for old, nw in EDITS[rel]:
        if new.count(old) != 1: die(f"{rel}: expected 1 match, found {new.count(old)}")
        new = new.replace(old, nw)
    plan.append((p, cur, new))
if not plan: print("✓ already applied"); sys.exit(0)
done = []
try:
    for p, cur, new in plan:
        open(p + ".bak-" + FENCE, "w", encoding="utf-8").write(cur); open(p, "w", encoding="utf-8").write(new); done.append((p, cur)); print("  wrote", os.path.relpath(p, repo))
except Exception as e:
    for p, cur in done: open(p, "w", encoding="utf-8").write(cur)
    die(f"write failed {e!r} — restored")
if "--skip-tests" not in args:
    be = os.path.join(repo, "backend"); py = os.path.join(be, "venv", "bin", "python")
    py = py if os.path.exists(py) else sys.executable
    env = dict(os.environ, PYTHONPATH=be, SCALP_TEST_MODE="1", HOME=tempfile.mkdtemp(prefix="cutdef_"))
    env["TMPDIR"] = env["HOME"]
    code = ("import sys;sys.path.insert(0,%r);from app.config.strategy_loader import _load_strategy_config_ex_uncached as L;"
            "c,d=L('TMA_V2');assert (not d) and c['cut_neg_mtm_eod'] is True and c['weekend_kicker']['enabled'] is True,c;print('default ok')" % be)
    bad = []
    r = subprocess.run([py, "-c", code], cwd=be, env=env, capture_output=True, text=True); print("  default:", (r.stdout or r.stderr).strip().splitlines()[-1]); bad += [] if r.returncode == 0 else ["default"]
    for t in ["app/engine/tma2/test_tma2_weekend_kicker_live.py", "app/engine/tma2/test_tma2_trend_rules_live.py", "app/engine/tma2/test_tma2_e2e.py", "app/backtest/tma/test_tma2_weekend_kicker_bt.py", "app/backtest/tma/test_tma_carry_open_tp.py"]:
        r = subprocess.run([py, t], cwd=be, env=env, capture_output=True, text=True)
        print(("  ✓ " if r.returncode == 0 else "  ✗ ") + t); bad += [] if r.returncode == 0 else [t]
    shutil.rmtree(env["HOME"], ignore_errors=True)
    esb = os.path.join(repo, "frontend", "node_modules", ".bin", "esbuild")
    if os.path.exists(esb):
        for rel in EDITS:
            if rel.endswith(".jsx") and subprocess.run([esb, os.path.join(repo, rel), "--loader:.jsx=jsx", "--log-level=error"], capture_output=True).returncode: bad.append(rel)
    if bad:
        for p, cur in done: open(p, "w", encoding="utf-8").write(cur); os.remove(p + ".bak-" + FENCE)
        die("failed: " + ", ".join(bad) + " — restored")
print(f"✓ {FENCE} applied. Next: ./desktop/build-scalp.sh both, restart the app.")
