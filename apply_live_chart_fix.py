#!/usr/bin/env python3
# apply_live_chart_fix.py — fence LIVE_CHART_FIX_20261228 (TD-395; DEF-370, DEF-371)
# 28 Dec 2026: two faults of the live charts, both older than today, found while looking at the chart of Sphinx's first trade.
#   DEF-370  Beacon's chart without a trade drew NIFTY's live price (25,324) as a line on BankNifty's candles (62,900), and named it at the top.
#            The live index price is NIFTY's, so it is drawn only on a chart whose index is NIFTY.
#   DEF-371  Since the history was made smaller (Settings, "Make history smaller", TD-362) no live chart drew the candle of the running minute, for
#            any strategy, and the chart's notes said "forming bar unavailable ... 14 columns". The columns are named now.
# Display only: no engine, no order, no backtest reads this. Touches: backtest/replay/live_replay.py and two test files.
# Parent: UI_CHECK_20261228 (dc69e6f2). Tests: see the TESTS line.
# Run: python3 apply_live_chart_fix.py   Undo: --rollback   Flags: --repo PATH, --skip-tests, --force
import os, shutil, signal, subprocess, sys, tempfile
FENCE = 'LIVE_CHART_FIX_20261228'
PARENTS = {'backend/app/backtest/replay/live_replay.py': 'UI_CHECK_20261228'}
BUILD = {"backend/": "desktop/src-tauri/backend/", "frontend/": "desktop/src-tauri/frontend/"}
args = sys.argv[1:]
USAGE = "usage: python3 apply_live_chart_fix.py [--rollback] [--skip-tests] [--force] [--repo PATH]"
if "-h" in args or "--help" in args: print(USAGE); sys.exit(0)
_known = {"--rollback", "--skip-tests", "--force", "--repo"}
_bad = [a for i, a in enumerate(args) if a not in _known and not (i > 0 and args[i - 1] == "--repo")]
if _bad or (args and args[-1] == "--repo"):
    print("x unknown or incomplete argument: " + " ".join(_bad or ["--repo"]) + " (nothing was changed)"); print(USAGE); sys.exit(2)
repo = os.path.abspath(args[args.index("--repo") + 1]) if "--repo" in args else os.getcwd()
def die(m): print("x " + m); sys.exit(1)
if not os.path.isdir(os.path.join(repo, "backend", "app")): die("not the scalp-app repo")
TESTS = ["backend/app/backtest/replay", "backend/app/utils/test_snx_places.py", "backend/app/backtest/util/test_compact_store.py"]
EDITS = {
    'backend/app/backtest/replay/live_replay.py': [
        ('            c.execute("CREATE TEMP TABLE IF NOT EXISTS rp_forming AS SELECT * FROM main.backtest_candles_1m WHERE 0")\n',
         '            from app.recorder.rec_db import union_select, COLS as _RC_COLS\n            # ── LIVE_CHART_FIX_20261228 ── (DEF-371) by name: a history that was made smaller is a view with one column more (rowid)\n            c.execute(f"CREATE TEMP TABLE IF NOT EXISTS rp_forming AS SELECT {_RC_COLS} FROM main.backtest_candles_1m WHERE 0")\n'),
        ('            # Corpus attached it) and adds the forming rows on top.\n            from app.recorder.rec_db import union_select, COLS as _RC_COLS\n            base = union_select(c)\n',
         '            # Corpus attached it) and adds the forming rows on top.\n            base = union_select(c)\n'),
        ('\ndef _index_file(underlying: str) -> str:\n',
         '\ndef _drawn(sid: str, underlying: str) -> str:\n    """── LIVE_CHART_FIX_20261228 ── (DEF-370) The index this strategy\'s chart is drawn on: Beacon\'s is BankNifty, although its Settings name none."""\n    from app.backtest.replay import overlays as OV\n    return str((OV.UNDERLYING_SOURCE.get(sid) or {}).get("underlying") or underlying)\n\n\ndef _index_file(underlying: str) -> str:\n'),
        ('    if live_now and underlying != "SENSEX":   # ── SNX_V1_20261228 ── SPOT_IDENT is NIFTY\'s price, never drawn on a Sensex chart\n',
         '    if live_now and _drawn(sid, underlying) == "NIFTY":   # ── LIVE_CHART_FIX_20261228 ── SPOT_IDENT is NIFTY\'s price, never drawn on a Sensex or a BankNifty chart\n'),
    ],
    'backend/app/backtest/replay/test_live_replay.py': [
        ('check("forming bar never written to the corpus", not corpus_rows("tradingsymbol=? AND ts>=?", (CE, F)))\ncheck("Kite fill wrote the closed 13:03 minute", bool(corpus_rows("tradingsymbol=? AND ts=?", (CE, ts_of(D25, 13, 3)))))\n',
         'check("forming bar never written to the corpus", not corpus_rows("tradingsymbol=? AND ts>=?", (CE, F)))\n# ── LIVE_CHART_FIX_20261228 ── (DEF-371) the same on a history that was made smaller (COMPACT_CANDLES): its candles are a view with one column more\nfrom app.backtest.util import compact_store as _CS   # noqa: E402\n_small = str(Path(DB).with_name("made_smaller.db"))\nwith sqlite3.connect(DB) as _a, sqlite3.connect(_small) as _b:\n    _a.backup(_b)\n_a.close(); _b.close()   # noqa: E702\n_CS.convert(_small)\n_paths = LR.RC.runs_db_path\nRC.runs_db_path = lambda: _small\ntry:\n    r2 = rep("trades", "tma2_trades:1", live=True, fill=False)\nfinally:\n    RC.runs_db_path = _paths\n_c = sqlite3.connect(_small)\n_was = _CS.is_compact(_c); _c.close()   # noqa: E702\ncheck("TC-RPLV-0001 a history that was made smaller: the candle of the running minute is drawn as before, contract and index, and no note about it",\n      _was and r2.get("ok") and r2["legs_bars"][CE][-1:] == [[F, 80.0, 82.0, 79.0, 81.0]] and r2["spot"]["bars"][-1:] == [[F, 23400.0, 23410.0, 23395.0, 23405.0]]\n      and not [n for n in r2["notes"] if "forming bar" in n], (_was, r2.get("error"), (r2.get("legs_bars") or {}).get(CE, [])[-1:], r2.get("notes")))\ncheck("Kite fill wrote the closed 13:03 minute", bool(corpus_rows("tradingsymbol=? AND ts=?", (CE, ts_of(D25, 13, 3)))))\n'),
    ],
    'backend/app/utils/test_snx_places.py': [
        ('    candles(BT_DB.parent / "corpus" / "SENSEX.db", "SENSEX", "SENSEXSPOT", 85000.0, (23, 24))\n    asked = []\n',
         '    candles(BT_DB.parent / "corpus" / "SENSEX.db", "SENSEX", "SENSEXSPOT", 85000.0, (23, 24))\n    candles(BT_DB.parent / "corpus" / "BANKNIFTY.db", "BANKNIFTY", "BANKNIFTYSPOT", 62000.0, (23, 24))\n    asked = []\n'),
        ('              w if not ok else w.get("live"))\n    finally:\n',
         '              w if not ok else w.get("live"))\n        w = tried(LR.build_watch, "BB_V3", fill=False, live=True)   # ── LIVE_CHART_FIX_20261228 ── (DEF-370)\n        ok = isinstance(w, dict) and w.get("ok")\n        closes = {round(b[4]) for b in w["spot"]["bars"]} if ok else set()\n        check("TC-SNXP-0043", "… and Beacon\'s chart without a trade shows BankNifty candles, without NIFTY\'s price on them",\n              ok and closes == {62001} and w["live"]["spot_ltp"] is None and not [o for o in w["spot"]["overlays"] if o.get("kind") == "live"],\n              w if not ok else (closes, w.get("live")))\n    finally:\n'),
    ],
}
NEW = {
}
def copies(rel):
    yield os.path.join(repo, rel)
    for a, b in BUILD.items():
        if rel.startswith(a) and os.path.isdir(os.path.join(repo, b)):
            yield os.path.join(repo, b + rel[len(a):])
def rd(p): return open(p, encoding="utf-8").read()
def wr(p, s): open(p, "w", encoding="utf-8").write(s)
def repo_map():
    for gen, a_ in (("scripts/gen_repo_map.py", []), ("scripts/regression/master_suite.py", ["refresh"])):
        g = os.path.join(repo, gen)
        if os.path.exists(g):
            r = subprocess.run([sys.executable, g] + a_, cwd=repo, capture_output=True, text=True)
            if r.returncode: print(f"  !! {gen} {' '.join(a_)} failed - pre-commit will refresh it")
def applied(cur, rel): return all(nw in cur for _, nw in EDITS[rel])
if "--rollback" in args:
    n = 0
    for rel in EDITS:
        for p in copies(rel):
            if not os.path.exists(p): continue
            cur, bak = rd(p), p + ".bak-" + FENCE
            if not applied(cur, rel):
                if os.path.exists(bak): print("  not applied here, backup left:", os.path.relpath(bak, repo))
                continue
            back = cur                     # take out exactly what was put in: a later edit elsewhere in the file stays
            for old, nw in reversed(EDITS[rel]): back = back.replace(nw, old)
            wr(p, back); n += 1
            if os.path.exists(bak): os.remove(bak)
    for rel, body in NEW.items():
        for p in copies(rel):
            if not os.path.exists(p): continue
            if rd(p) != body: print("  changed since apply, left as is:", os.path.relpath(p, repo)); continue
            os.remove(p); n += 1
            d = os.path.dirname(p)
            if os.path.isdir(os.path.join(d, "__pycache__")) and not [x for x in os.listdir(d) if x != "__pycache__"]:
                shutil.rmtree(os.path.join(d, "__pycache__"), ignore_errors=True)
            if os.path.isdir(d) and not os.listdir(d): os.rmdir(d)
    repo_map(); print(f"rolled back {n} file(s)"); sys.exit(0)
for _pf, _fence in PARENTS.items():
    if not os.path.exists(os.path.join(repo, _pf)): die(f"{_pf} missing")
    if _fence not in rd(os.path.join(repo, _pf)): die(f"parent fence {_fence} missing in {_pf}")
plan = []
for rel in EDITS:
    for p in copies(rel):
        if not os.path.exists(p): die(f"{os.path.relpath(p, repo)} missing")
        cur = rd(p)
        if applied(cur, rel): print("  already applied:", os.path.relpath(p, repo)); continue
        if FENCE in cur: die(f"{os.path.relpath(p, repo)} carries {FENCE} but not this change: half applied or edited; --rollback first")
        new = cur
        for old, nw in EDITS[rel]:
            if new.count(old) != 1: die(f"{os.path.relpath(p, repo)}: expected 1 match, found {new.count(old)}: {old[:80]!r}")
            new = new.replace(old, nw)
        plan.append((p, cur, new))
for rel, body in NEW.items():
    for p in copies(rel):
        if os.path.exists(p) and rd(p) == body: print("  already applied:", os.path.relpath(p, repo)); continue
        if os.path.exists(p): die(f"{os.path.relpath(p, repo)} exists with other content")
        plan.append((p, None, body))
if not plan: print("ok already applied"); sys.exit(0)
st = subprocess.run(["git", "status", "--porcelain", "--"] + [os.path.relpath(p, repo) for p, _, _ in plan], cwd=repo, capture_output=True, text=True).stdout
if st.strip() and "--force" not in args: die("uncommitted changes on a target:\n" + st)
def _term(*_): raise KeyboardInterrupt   # a kill (SIGTERM) restores like Ctrl-C
signal.signal(signal.SIGTERM, _term)
done, made = [], []
def undo():
    for p, cur in reversed(done):
        if cur is None:
            if os.path.exists(p): os.remove(p)
        else:
            wr(p, cur)
            if os.path.exists(p + ".bak-" + FENCE): os.remove(p + ".bak-" + FENCE)
    for d in reversed(made):
        shutil.rmtree(os.path.join(d, "__pycache__"), ignore_errors=True)
        if os.path.isdir(d) and not os.listdir(d): os.rmdir(d)
    repo_map()
try:
    for p, cur, new in plan:
        d = os.path.dirname(p)
        if not os.path.isdir(d): os.makedirs(d); made.append(d)
        if cur is not None: wr(p + ".bak-" + FENCE, cur)
        done.append((p, cur)); wr(p, new)
        print("  " + ("wrote" if cur is None else "patched"), os.path.relpath(p, repo))
except BaseException as e:
    undo(); die(f"write failed {e!r} - restored")
repo_map()
if "--skip-tests" not in args:
    rs = os.path.join(repo, "scripts", "run_suites.py")   # every suite gets a throw-away HOME (DEF-094, DEF-113)
    home = tempfile.mkdtemp(prefix="apply_home_")
    env = dict(os.environ, HOME=home, TMPDIR=home)
    try:
        r = subprocess.run([sys.executable, rs] + TESTS, cwd=repo, env=env, capture_output=True, text=True)
    except BaseException:   # Ctrl-C or a kill mid-test: never leave the change applied but untested
        undo(); shutil.rmtree(home, ignore_errors=True); die("interrupted during the tests - restored")
    shutil.rmtree(home, ignore_errors=True)
    print("  " + ((r.stdout.strip().splitlines() or [""])[-1] or r.stderr.strip()[-300:]))
    if r.returncode or "No such file" in r.stdout:
        print(r.stdout[-3000:])
        undo(); die("suites failed - restored")
print(f"ok {FENCE} applied: Beacon's chart has no NIFTY price any more, and every live chart draws the running minute again. Commit the changed files and this script.")
