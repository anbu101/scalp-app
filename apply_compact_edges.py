#!/usr/bin/env python3
# apply_compact_edges.py — fence COMPACT_EDGES_20261225 (TD-362)
# 25 Dec 2026: on a history in the smaller format, a backtest that reaches past the recorder's start (31 Aug 2026) was
# 1.4 to 2 times slower: "the last option candle" took 36 s per ask through the compact view, against one index step on the
# usual format. The store now answers first / last / how many (edge_ts, expiries, max_expiry, span) from its own indexes, and
# the five places that asked (backtest pack preparation, seam check, BankNifty expiry check, full-chain date, coverage) use
# them. On the usual format they run the same statements as before. Same answers in both formats (TC-CMP-0027).
# Tests: see the TESTS line.
# Run: python3 apply_compact_edges.py   Undo: --rollback   Flags: --repo PATH, --skip-tests, --force
import os, shutil, signal, subprocess, sys, tempfile
FENCE = "COMPACT_EDGES_20261225"
PARENTS = {
 'backend/app/api/backtest_routes.py': 'COMPACT_CANDLES_20261225',
 'backend/app/api/test_compact_route.py': 'COMPACT_CANDLES_20261225',
 'backend/app/backtest/dhan/banknifty_backfill.py': 'BNF_BACKFILL_20261225',
 'backend/app/backtest/queue_worker.py': 'FIB_V1_20261224',
 'backend/app/backtest/util/compact_store.py': 'COMPACT_CANDLES_20261225',
 'backend/app/backtest/util/test_compact_store.py': 'COMPACT_CANDLES_20261225',
 'backend/app/recorder/rec_seam.py': 'SEAM_CHECK_20261031',
}
BUILD = {"backend/": "desktop/src-tauri/backend/", "frontend/": "desktop/src-tauri/frontend/"}
args = sys.argv[1:]
USAGE = "usage: python3 apply_compact_edges.py [--rollback] [--skip-tests] [--force] [--repo PATH]"
if "-h" in args or "--help" in args: print(USAGE); sys.exit(0)
_known = {"--rollback", "--skip-tests", "--force", "--repo"}
_bad = [a for i, a in enumerate(args) if a not in _known and not (i > 0 and args[i - 1] == "--repo")]
if _bad or (args and args[-1] == "--repo"):
    print("x unknown or incomplete argument: " + " ".join(_bad or ["--repo"]) + " (nothing was changed)"); print(USAGE); sys.exit(2)
repo = os.path.abspath(args[args.index("--repo") + 1]) if "--repo" in args else os.getcwd()
def die(m): print("x " + m); sys.exit(1)
if not os.path.isdir(os.path.join(repo, "backend", "app")): die("not the scalp-app repo")
TESTS = ['backend/app/backtest/util/test_compact_store.py', 'backend/app/api/test_compact_route.py', 'backend/app/backtest/dhan/test_banknifty_backfill.py', 'backend/app/api/test_banknifty_backfill_route.py', 'backend/app/recorder/test_seam.py', 'backend/app/recorder/test_recorder.py']
EDITS = {'backend/app/api/backtest_routes.py': [('            if hi is None:\n                e = c.execute("SELECT MAX(expiry) FROM backtest_candles_1m WHERE underlying=? AND expiry>\'\'",\n                              (underlying,)).fetchone()[0]\n            else:\n                e = c.execute("SELECT MAX(expiry) FROM backtest_candles_1m WHERE underlying=? AND expiry>\'\' "\n                              "AND expiry<?", (underlying, hi)).fetchone()[0]\n            if not e:\n                break\n            t = c.execute("SELECT MAX(ts) FROM backtest_candles_1m WHERE underlying=? AND expiry=? "\n                          "AND instrument_token>=?", (underlying, e, 9_000_000_000)).fetchone()[0]\n', '            from app.backtest.util import compact_store as _cs\n            e = _cs.max_expiry(c, underlying, hi)             # ── COMPACT_EDGES_20261225 ──\n            if not e:\n                break\n            t = _cs.edge_ts(c, "MAX", underlying, expiry=e, min_token=9_000_000_000)\n'), ('        row = c.execute(\n            "SELECT MIN(ts), MAX(ts), COUNT(*) FROM backtest_candles_1m WHERE underlying = ?",\n            (underlying,),\n        ).fetchone()\n', '        from app.backtest.util import compact_store as _cs\n        row = _cs.span(c, underlying)                         # ── COMPACT_EDGES_20261225 ──\n')], 'backend/app/api/test_compact_route.py': [('# ── COMPACT_CANDLES_20261225 ── TC-CMP-0017…0021\n', '# ── COMPACT_CANDLES_20261225 ── TC-CMP-0017…0021, 0028\n'), ('      "the status lists the main history and each stock file with format, candles, size after and room needed; a file without candles is left out", st)\n\nprint("What a start refuses")\n', '      "the status lists the main history and each stock file with format, candles, size after and room needed; a file without candles is left out", st)\n\ncov0 = R.coverage("NIFTY")                                  # ── COMPACT_EDGES_20261225 ──\nprint("What a start refuses")\n'), ('check("TC-CMP-0019", d[0] == 400 and "already" in d[1], "a file that is already smaller is refused", d)\ninv = R._scan_corpus_db(MAIN)\n', 'check("TC-CMP-0019", d[0] == 400 and "already" in d[1], "a file that is already smaller is refused", d)\ncov1 = R.coverage("NIFTY")\ncheck("TC-CMP-0028", cov0 == cov1 and cov0.get("available") is True and cov0["candles"] == 3000 and cov0["date_from"] <= cov0["date_to"] and "error" not in cov0,\n      "the date range the Backtest page offers (first day, last day, candles, full-chain date) is the same before and after the conversion", (cov0, cov1))\ninv = R._scan_corpus_db(MAIN)\n')], 'backend/app/backtest/dhan/banknifty_backfill.py': [('        exps = [r[0] for r in conn.execute(\n            "SELECT DISTINCT expiry FROM backtest_candles_1m WHERE underlying=? "\n            "AND expiry<>\'\' ORDER BY expiry", (UNDERLYING,))]\n        last_day = _ist_day(top) if top else None\n        checked, suspect = 0, []\n        for exp in exps:\n            if last_day is None or date.fromisoformat(exp) >= last_day:\n                continue                              # still trading, or no spot to judge by\n            t1 = conn.execute("SELECT MAX(ts) FROM backtest_candles_1m WHERE underlying=? "\n                              "AND expiry=?", (UNDERLYING, exp)).fetchone()[0]\n', '        exps = _cs.expiries(conn, UNDERLYING)                # ── COMPACT_EDGES_20261225 ──\n        last_day = _ist_day(top) if top else None\n        checked, suspect = 0, []\n        for exp in exps:\n            if last_day is None or date.fromisoformat(exp) >= last_day:\n                continue                              # still trading, or no spot to judge by\n            t1 = _cs.edge_ts(conn, "MAX", UNDERLYING, expiry=exp)\n')], 'backend/app/backtest/queue_worker.py': [('        _last = max([r[0] for r in (p.execute("SELECT MAX(ts) FROM backtest_candles_1m WHERE underlying=\'NIFTY\' "\n                                              "AND instrument_type=?", (k,)).fetchone() for k in ("CE", "PE"))\n                     if r[0] is not None] or [0])\n', '        # ── COMPACT_EDGES_20261225 ── one index step in either format (36 s each through the compact view)\n        from app.backtest.util import compact_store as _cs\n        _last = max([t for t in (_cs.edge_ts(p, "MAX", "NIFTY", k) for k in ("CE", "PE")) if t is not None] or [0])\n')], 'backend/app/backtest/util/compact_store.py': [('    return {"shrunk_only": True, "before_gb": round(before, 2), "after_gb": round(os.path.getsize(db_path) / 1e9, 2)}\n\n\n# ───────────────────────── whole-history reads ─────────────────────────\n# Through the view these would look up every candle\'s contract name, which they do not need.\n', '    return {"shrunk_only": True, "before_gb": round(before, 2), "after_gb": round(os.path.getsize(db_path) / 1e9, 2)}\n\n\n# ── COMPACT_EDGES_20261225 ── first / last / how many ──────────────────────\n# SQLite answers MIN(ts) or MAX(ts) from one index step on a table, but not through the\n# compact view (it would read every candle: 36 s on the main history). These ask the\n# groups and the candles\' own indexes instead; on the usual format they run the plain\n# statement the callers ran before.\n\ndef _edge_where(underlying, instrument_type, expiry, g=""):\n    w, a = [], []\n    for col, val in (("underlying", underlying), ("instrument_type", instrument_type), ("expiry", expiry)):\n        if val is not None:\n            w.append(f"{g}{col}=?"); a.append(val)\n    return w, a\n\n\ndef edge_ts(conn, fn: str, underlying=None, instrument_type=None, expiry=None, min_token=None):\n    """MIN or MAX ts of the candles of an underlying / type / expiry (any may be left out),\n    optionally only contracts whose token is min_token or higher. None when there are none."""\n    fn = "MAX" if str(fn).upper() == "MAX" else "MIN"\n    if not is_compact(conn):\n        w, a = _edge_where(underlying, instrument_type, expiry)\n        if min_token is not None:\n            w.append("instrument_token>=?"); a.append(int(min_token))\n        return conn.execute(f"SELECT {fn}(ts) FROM {NAME}" + (" WHERE " + " AND ".join(w) if w else ""), a).fetchone()[0]\n    w, a = _edge_where(underlying, instrument_type, expiry, "g.")\n    if min_token is None:\n        sql = (f"SELECT {fn}((SELECT {fn}(c.ts) FROM {CANDLES} c WHERE c.grp_id = g.grp_id)) FROM {GROUPS} g"\n               + (" WHERE " + " AND ".join(w) if w else ""))\n    else:\n        w.append("k.instrument_token>=?"); a.append(int(min_token))\n        sql = (f"SELECT {fn}((SELECT {fn}(c.ts) FROM {CANDLES} c WHERE c.contract_id = k.contract_id)) "\n               f"FROM {CONTRACTS} k JOIN {GROUPS} g ON g.grp_id = k.grp_id WHERE " + " AND ".join(w))\n    return conn.execute(sql, a).fetchone()[0]\n\n\ndef expiries(conn, underlying: str) -> list:\n    """The expiry dates an underlying has candles for, in order (\'\' — spot — left out)."""\n    if not is_compact(conn):\n        return [r[0] for r in conn.execute(f"SELECT DISTINCT expiry FROM {NAME} WHERE underlying=? "\n                                           "AND expiry<>\'\' ORDER BY expiry", (underlying,))]\n    return [r[0] for r in conn.execute(\n        f"SELECT DISTINCT g.expiry FROM {GROUPS} g WHERE g.underlying=? AND g.expiry<>\'\' AND EXISTS "\n        f"(SELECT 1 FROM {CANDLES} c WHERE c.grp_id = g.grp_id) ORDER BY g.expiry", (underlying,))]\n\n\ndef max_expiry(conn, underlying: str, below=None):\n    """The latest expiry with candles (before `below` when given), or None."""\n    if not is_compact(conn):\n        if below is None:\n            return conn.execute(f"SELECT MAX(expiry) FROM {NAME} WHERE underlying=? AND expiry>\'\'", (underlying,)).fetchone()[0]\n        return conn.execute(f"SELECT MAX(expiry) FROM {NAME} WHERE underlying=? AND expiry>\'\' AND expiry<?",\n                            (underlying, below)).fetchone()[0]\n    xs = [e for e in expiries(conn, underlying) if below is None or e < below]\n    return xs[-1] if xs else None\n\n\ndef span(conn, underlying: str) -> tuple:\n    """(first ts, last ts, candles) of an underlying."""\n    if not is_compact(conn):\n        return tuple(conn.execute(f"SELECT MIN(ts), MAX(ts), COUNT(*) FROM {NAME} WHERE underlying = ?", (underlying,)).fetchone())\n    n = conn.execute(f"SELECT COUNT(*) FROM {GROUPS} g JOIN {CANDLES} c ON c.grp_id = g.grp_id WHERE g.underlying = ?",\n                     (underlying,)).fetchone()[0]\n    return (edge_ts(conn, "MIN", underlying), edge_ts(conn, "MAX", underlying), n)\n\n\n# ───────────────────────── whole-history reads ─────────────────────────\n# Through the view these would look up every candle\'s contract name, which they do not need.\n')], 'backend/app/backtest/util/test_compact_store.py': [('# ── COMPACT_CANDLES_20261225 ── TC-CMP-0001…0016\n', '# ── COMPACT_CANDLES_20261225 ── TC-CMP-0001…0016, 0027\n'), ('      and not CS.is_compact(ca) and not CS.has_candles(sqlite3.connect(":memory:")), "the highest row number, the count and the format are told for either format")\nca.close()\n', '      and not CS.is_compact(ca) and not CS.has_candles(sqlite3.connect(":memory:")), "the highest row number, the count and the format are told for either format")\n# ── COMPACT_EDGES_20261225 ── first / last / how many, without reading every candle\ndef brute(c, fn, w="1", a=()):\n    return c.execute(f"SELECT {fn}(ts) FROM backtest_candles_1m WHERE {w}", a).fetchone()[0]\ntoks = sorted(r[0] for r in ca.execute("SELECT DISTINCT instrument_token FROM backtest_candles_1m WHERE instrument_type=\'CE\'"))\nmid = toks[len(toks) // 2]\nexps_ = [r[0] for r in ca.execute("SELECT DISTINCT expiry FROM backtest_candles_1m WHERE underlying=\'NIFTY\' AND expiry<>\'\' ORDER BY 1")]\nasks = [(fn, kw, w, a) for fn in ("MIN", "MAX") for kw, w, a in (\n    ({}, "1", ()), ({"underlying": "NIFTY"}, "underlying=?", ("NIFTY",)),\n    ({"underlying": "NIFTY", "instrument_type": "CE"}, "underlying=? AND instrument_type=?", ("NIFTY", "CE")),\n    ({"underlying": "NIFTY", "instrument_type": "SPOT"}, "underlying=? AND instrument_type=?", ("NIFTY", "SPOT")),\n    ({"underlying": "NIFTY", "expiry": exps_[0]}, "underlying=? AND expiry=?", ("NIFTY", exps_[0])),\n    ({"underlying": "NIFTY", "instrument_type": "CE", "min_token": mid}, "underlying=? AND instrument_type=? AND instrument_token>=?", ("NIFTY", "CE", mid)),\n    ({"underlying": "NIFTY", "expiry": exps_[-1], "min_token": mid}, "underlying=? AND expiry=? AND instrument_token>=?", ("NIFTY", exps_[-1], mid)),\n    ({"underlying": "NOPE"}, "underlying=?", ("NOPE",)),\n    ({"underlying": "NIFTY", "instrument_type": "CE", "min_token": 10 ** 15}, "instrument_token>=?", (10 ** 15,)))]\nwrong = [(fn, kw) for fn, kw, w, a in asks if not (CS.edge_ts(ca, fn, **kw) == CS.edge_ts(cb, fn, **kw) == brute(ca, fn, w, a))]\ncheck("TC-CMP-0027", not wrong and len(asks) == 18 and CS.edge_ts(cb, "MAX", "NOPE") is None,\n      "the first and last minute of an underlying, a type, an expiry or a token range are the same from both formats, and nothing when there is none", wrong)\ncheck("TC-CMP-0027", CS.expiries(ca, "NIFTY") == CS.expiries(cb, "NIFTY") == exps_ and len(exps_) >= 1 and CS.expiries(cb, "NOPE") == []\n      and CS.max_expiry(ca, "NIFTY") == CS.max_expiry(cb, "NIFTY") == exps_[-1]\n      and CS.max_expiry(ca, "NIFTY", exps_[0]) == CS.max_expiry(cb, "NIFTY", exps_[0]) is None\n      and CS.max_expiry(ca, "NIFTY", "9999") == CS.max_expiry(cb, "NIFTY", "9999") == exps_[-1],\n      "the expiry dates, and the latest one before a date, are the same from both formats", (CS.expiries(cb, "NIFTY"), exps_))\ncheck("TC-CMP-0027", CS.span(ca, "NIFTY") == CS.span(cb, "NIFTY") == (brute(ca, "MIN"), brute(ca, "MAX"), N) and CS.span(cb, "NOPE") == CS.span(ca, "NOPE") == (None, None, 0),\n      "first minute, last minute and candle count of an underlying are the same from both formats", (CS.span(ca, "NIFTY"), CS.span(cb, "NIFTY")))\nseen_sql = []\ncb.set_trace_callback(seen_sql.append)\nCS.edge_ts(cb, "MAX", "NIFTY", "CE"); CS.edge_ts(cb, "MAX", "NIFTY", "CE", min_token=mid); CS.expiries(cb, "NIFTY")\ncb.set_trace_callback(None)\nplans = [" | ".join(r[3] for r in cb.execute("EXPLAIN QUERY PLAN " + q)) for q in seen_sql if q.lstrip().upper().startswith("SELECT") and "bt_c1m" in q]\ncheck("TC-CMP-0027", len(plans) == 3 and not any("SCAN c" in x for x in plans) and all("SEARCH c USING" in x for x in plans),\n      "on the smaller format each of these is answered by index steps, never by reading every candle", plans)\nca.close()\n')], 'backend/app/recorder/rec_seam.py': [('        last = c.execute("SELECT MAX(ts) FROM backtest_candles_1m WHERE underlying=\'NIFTY\' AND instrument_type=\'CE\' "\n                         "AND instrument_token >= ?", (RD.DHAN_TOKEN_FLOOR,)).fetchone()[0]\n', '        from app.backtest.util import compact_store as _cs      # ── COMPACT_EDGES_20261225 ──\n        last = _cs.edge_ts(c, "MAX", "NIFTY", "CE", min_token=RD.DHAN_TOKEN_FLOOR)\n')]}
NEW = {}
EXE = []   # new files that get the run bit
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
        if cur is None and any(p.endswith(x) for x in EXE): os.chmod(p, 0o755)
        print("  " + ("wrote" if cur is None else "patched"), os.path.relpath(p, repo))
except BaseException as e:
    undo(); die(f"write failed {e!r} - restored")
repo_map()
if "--skip-tests" not in args:
    rs = os.path.join(repo, "scripts", "run_suites.py")   # every suite gets a throw-away HOME (DEF-094, DEF-113)
    home = tempfile.mkdtemp(prefix="cmped_")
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
print("ok " + FENCE + " applied. The app shows it after the next build. Commit the changed files and this script.")
