#!/usr/bin/env python3
# apply_replay_one_trade.py — fence REPLAY_ONE_TRADE_20261228 (TD-400; DEF-382)
# 28 Dec 2026: the Trade Replay of an Ember (EMC_V1), Outrider (ORB_V1) or Breaker (BRK_V1) trade shows that trade alone. Every row of theirs
# carries the same word as its group, so one trade opened with all trades of the strategy on its chart. The live legs of Tigris keep one group
# id for days while the app runs: its chart now shows the legs of one day.
# Display only: no engine, no order, no backtest reads this. Parent: REPLAY_OWN_INDEX_20261228. New suite: test_replay_one_trade.py.
# Run: python3 apply_replay_one_trade.py   Undo: --rollback   Flags: --repo PATH, --skip-tests, --force
import os, shutil, signal, subprocess, sys, tempfile
FENCE = 'REPLAY_ONE_TRADE_20261228'
PARENTS = {'backend/app/backtest/replay/live_replay.py': 'REPLAY_OWN_INDEX_20261228'}
BUILD = {"backend/": "desktop/src-tauri/backend/", "frontend/": "desktop/src-tauri/frontend/"}
args = sys.argv[1:]
USAGE = "usage: python3 apply_replay_one_trade.py [--rollback] [--skip-tests] [--force] [--repo PATH]"
if "-h" in args or "--help" in args: print(USAGE); sys.exit(0)
_known = {"--rollback", "--skip-tests", "--force", "--repo"}
_bad = [a for i, a in enumerate(args) if a not in _known and not (i > 0 and args[i - 1] == "--repo")]
if _bad or (args and args[-1] == "--repo"):
    print("x unknown or incomplete argument: " + " ".join(_bad or ["--repo"]) + " (nothing was changed)"); print(USAGE); sys.exit(2)
repo = os.path.abspath(args[args.index("--repo") + 1]) if "--repo" in args else os.getcwd()
def die(m): print("x " + m); sys.exit(1)
if not os.path.isdir(os.path.join(repo, "backend", "app")): die("not the scalp-app repo")
TESTS = ["backend/app/backtest/replay", "backend/app/utils/test_snx_places.py"]
EDITS = {
    'backend/app/backtest/replay/live_replay.py': [
        ('KEEP_DAYS = 7                   # keep_job: trades that ended this many days ago or later\n',
         'KEEP_DAYS = 7                   # keep_job: trades that ended this many days ago or later\n# ── REPLAY_ONE_TRADE_20261228 ── (DEF-382) These buy one option a trade and write the same word on every row as its group ("EMC", "ORB", "BRK"),\n# so the chart of one trade drew all of them. A row of theirs is a trade of its own, as the Trades page and the Statement count it.\nONE_OPTION = frozenset({"EMC_V1", "ORB_V1", "BRK_V1"})\n'),
        ('    """→ (strategy_id, normalised legs of the key\'s group) — explicit\n    group_id first, else same strategy + entry minute + expiry (the\n    backtest replay\'s grouping)."""\n',
         '    """→ (strategy_id, normalised legs of the key\'s group) — the row alone for\n    a strategy that buys one option a trade, else explicit group_id, else same\n    strategy + entry minute + expiry (the backtest replay\'s grouping)."""\n'),
        ('    if _own_index(sid):   # ── REPLAY_OWN_INDEX_20261228 ── one option a trade; every row of theirs carries the same group ("BB3", "SNX")\n',
         '    from app.api.closed_recent_routes import BASKET_STRATEGIES as TIGRIS   # ── REPLAY_ONE_TRADE_20261228 ──\n    if _own_index(sid) or sid in ONE_OPTION:   # ── REPLAY_OWN_INDEX_20261228 ── one option a trade; every row of theirs carries the same group ("BB3", "SNX")\n'),
        ('        cand = [r for r in same if (r.get("group_id") or None) == me["group_id"]]\n',
         '        cand = [r for r in same if (r.get("group_id") or None) == me["group_id"]]\n        if sid in TIGRIS:   # ── REPLAY_ONE_TRADE_20261228 ── its live legs keep one group id for days while the app runs, and it holds nothing overnight\n            cand = [r for r in cand if _num(r.get("entry_time")) is not None and RC.ist_date(int(_num(r["entry_time"]))) == RC.ist_date(me["entry_ts"])]\n'),
    ],
}
NEW = {
    'backend/app/backtest/replay/test_replay_one_trade.py': '# backend/app/backtest/replay/test_replay_one_trade.py\n#\n# ── REPLAY_ONE_TRADE_20261228 ── (TD-400, DEF-382) TC-RPLV-0021 … 0026. The replay of an Ember, Outrider or Breaker trade drew every trade of\n# that strategy as one chart: their rows all carry one word as the group. Live Tigris legs keep one group id for days. Throw-away HOME, rows in\n# the real tables, read by the pages\' own loaders; no Kite.\n#\n#   cd backend && PYTHONPATH=$PWD python3 app/backtest/replay/test_replay_one_trade.py\nimport ast\nimport os\nimport re\nimport sqlite3\nimport sys\nimport tempfile\nfrom datetime import datetime, timedelta, timezone\nfrom pathlib import Path\n\nTMP = Path(tempfile.mkdtemp(prefix="replay_one_"))\nos.environ["HOME"] = str(TMP)\nIST = timezone(timedelta(hours=5, minutes=30))\nFAILS, N = [], [0]\n\n\ndef check(tc, name, ok, seen=""):\n    N[0] += 1\n    print(f"  {\'PASS\' if ok else \'FAIL\'}  {tc} {name}" + ("" if ok else f"  [{str(seen)[:500]}]"))\n    if not ok:\n        FAILS.append(tc)\n\n\ndef at(d, h, m, s=0):\n    return int(datetime(2026, 12, d, h, m, s, tzinfo=IST).timestamp())\n\n\nfrom app.backtest.replay import live_replay as LR          # noqa: E402\nfrom app.backtest.replay import replay_core as RC          # noqa: E402\nfrom app.db.migrations.runner import run_migrations        # noqa: E402\nfrom app.db.sqlite import get_conn                         # noqa: E402\nfrom app.event_bus.audit_logger import audit_muted         # noqa: E402\n\nDB = TMP / "bt" / "backtest.db"\nDB.parent.mkdir()\nRC.runs_db_path = lambda: str(DB)\nCE, PE, CEW, PEW = "NIFTY26D2926000CE", "NIFTY26D2926000PE", "NIFTY26D2926300CE", "NIFTY26D2925700PE"\nc = sqlite3.connect(DB)\nc.execute("CREATE TABLE backtest_candles_1m (instrument_token INTEGER, ts INTEGER, underlying TEXT, tradingsymbol TEXT, instrument_type TEXT, strike REAL,"\n          " expiry TEXT, open REAL, high REAL, low REAL, close REAL, volume INTEGER, oi INTEGER, PRIMARY KEY(instrument_token, ts))")\nfor tok, sym, typ, k, exp, lv in ((1, "NIFTYSPOT", "SPOT", 0.0, "", 26000.0), (11, CE, "CE", 26000.0, "2026-12-29", 90.0), (12, PE, "PE", 26000.0, "2026-12-29", 80.0),\n                                  (13, CEW, "CE", 26300.0, "2026-12-29", 20.0), (14, PEW, "PE", 25700.0, "2026-12-29", 15.0)):\n    c.executemany("INSERT INTO backtest_candles_1m VALUES (?,?,?,?,?,?,?,?,?,?,?,0,0)",\n                  [(tok, at(d, 9, 15) + 60 * i, "NIFTY", sym, typ, k, exp, lv, lv + 3, lv - 3, lv + i % 5) for d in (21, 22, 23, 24, 28) for i in range(375)])\nc.commit()\nc.close()\nLR._now_ts = lambda: at(28, 18, 0)\nLR._dump_by_sym = lambda: {}\nAPP = get_conn()\nwith audit_muted():\n    run_migrations(APP)\ncheck("TC-RPLV-0021", "the rows of this test go into the throw-away HOME", str(TMP) in str(Path.home()) and str(TMP) in APP.execute("PRAGMA database_list").fetchone()[2])\n\n\ndef paper(key, sid, sym, a, b, group, mode="PAPER", dirn="LONG"):\n    APP.execute("INSERT INTO paper_trades (paper_trade_id, strategy_name, trade_mode, symbol, token, side, entry_time, entry_price, candle_ts, sl_price, tp_price, rr, lots, lot_size, qty,"\n                " exit_time, exit_price, exit_reason, state, created_at, trade_direction, group_id) VALUES (?,?,?,?,0,?,?,90,?,60,0,0,1,65,65,?,?,?,?,?,?,?)",\n                (key, sid, mode, sym, sym[-2:], a, a, b, 92.0 if b else None, "EOD" if b else None, "CLOSED" if b else "OPEN", a, dirn, group))\n\n\ndef live(key, sid, sym, a, b, group, dirn):\n    APP.execute("INSERT INTO trades (trade_id, strategy_id, slot, symbol, token, entry_time, entry_price, qty, buy_order_id, sl_price, tp_price, tp_mode, state, exit_time, exit_price, exit_reason,"\n                " trade_direction, group_id, trade_class) VALUES (?,?,?,?,0,?,90,65,\'o\',0,0,\'MANUAL\',\'CLOSED\',?,92,\'EOD\',?,?,?)", (key, sid, key, sym, a, b, dirn, group, key))\n\n\ndef drawn(scope, key):\n    with audit_muted():\n        o = LR.build_live_replay(scope, key, fill=False)\n    days = sorted({datetime.fromtimestamp(m["ts"], IST).day for m in o.get("markers") or []}) if o.get("ok") else o.get("error")\n    return sorted((o.get("group") or {}).get("ids") or []), days, o\n\n\nprint("── 1. one option a trade")\nWORDS = {"EMC_V1": ("EMC", "EMC"), "ORB_V1": ("ORB", "ORB"), "BRK_V1": ("BRK", "BRK·S2")}\nfor sid, (w1, w2) in WORDS.items():\n    paper(f"{sid}-a", sid, CE, at(22, 10, 5), at(22, 11, 0), w1)\n    paper(f"{sid}-b", sid, PE, at(24, 10, 5), at(24, 11, 0), w1)\n    paper(f"{sid}-c", sid, CE, at(24, 13, 5), at(24, 14, 0), w2)\n    paper(f"{sid}-l", sid, CE, at(23, 10, 5), at(23, 11, 0), w1, mode="LIVE")\n    paper(f"{sid}-m", sid, PE, at(24, 12, 5), at(24, 12, 30), w1, mode="LIVE")\n    paper(f"{sid}-o", sid, PE, at(28, 10, 5), None, w1)\nAPP.commit()\nfor sid in WORDS:\n    got = {k: drawn("trades", f"{sid}-{k}")[:2] for k in "abclmo"}\n    check("TC-RPLV-0021", f"{sid}: six trades in the book, each opens alone and on its own day", got == {k: ([f"{sid}-{k}"], [d]) for k, d in zip("abclmo", (22, 24, 24, 23, 24, 28))}, got)\n    ids, days, o = drawn("trades", f"{sid}-a")\n    check("TC-RPLV-0022", f"{sid}: a closed trade of an earlier day is not said to be open, and its chart ends on its day",\n          o["group"]["open_legs"] == 0 and not o["live"]["open"] and datetime.fromtimestamp(o["spot"]["bars"][-1][0], IST).day == 22 and round(o["group"]["gross"], 2) == 130.0,\n          (o["group"].get("open_legs"), o["live"], o["group"].get("gross"), o.get("window")))\n    got = [drawn("analytics", f"{sid}-{k}")[:2] for k in "lm"]\n    check("TC-RPLV-0023", f"{sid}: two live trades on the Analytics page open alone too", got == [([f"{sid}-l"], [23]), ([f"{sid}-m"], [24])], got)\n    f = LR.find_keys(strategy=sid)\n    check("TC-RPLV-0023", f"{sid}: the Dashboard finds the open trade, and only that one is on its chart", f["key"] == f"t|{sid}-o" and drawn("trades", f["key"][2:])[:2] == ([f"{sid}-o"], [28]), f)\n\nprint("── 2. baskets stay whole")\nfor i, (sym, dirn) in enumerate(((CE, "SHORT"), (PE, "SHORT"), (CEW, "LONG"), (PEW, "LONG")), 1):\n    for d in (22, 23):\n        live(f"T{d}-{i}", "TSG_V1", sym, at(d, 9, 16), at(d, 15, 15), "TSG_V1_2026-12-22", dirn)\n    live(f"I{i}", "IC_V2", sym, at(22, 9, 18), at(23, 15, 10), "IC-20261222-aa", dirn)\nfor d in (22, 23):                                          # Tigris 2, and the paper twins of its live legs: the twins carry the live legs\' group id\n    live(f"V{d}", "TSG_V2", CE, at(d, 9, 16), at(d, 15, 15), "TSG_V2_2026-12-22", "SHORT")\n    paper(f"W{d}", "TSG_V2", CE, at(d, 9, 16), at(d, 15, 15), "TSG_V2_2026-12-22", dirn="SHORT")\nlive("T22-5", "TSG_V1", CE, at(22, 12, 0), at(22, 15, 15), "TSG_V1_2026-12-22", "SHORT")\nlive("I5", "IC_V2", CE, at(23, 11, 0), at(23, 15, 10), "IC-20261222-aa", "SHORT")\nfor sid in ("SCALP_V2",):                                   # no longer built, but its old rows are still on the page\n    for i, sym in enumerate((CE, PE, CEW), 1):\n        paper(f"S{i}", sid, sym, at(22, 10, i), at(22, 11, 0), "5b1c-one-per-trade")\nAPP.commit()\nfour = lambda p, n: [f"{p}{i}" for i in range(1, n + 1)]    # noqa: E731\ngot = [drawn("analytics", k)[:2] for k in ("T22-1", "T22-5", "T23-2")]\ncheck("TC-RPLV-0024", "live Tigris, the same group id on two days: each day\'s basket opens alone, with the leg added at noon", got == [(four("T22-", 5), [22]), (four("T22-", 5), [22]), (four("T23-", 4), [23])], got)\ngot = [drawn("analytics", "V22")[:2], drawn("trades", "W23")[:2]]\ncheck("TC-RPLV-0024", "Tigris 2 the same, live and as paper twin", got == [(["V22"], [22]), (["W23"], [23])], got)\ngot = drawn("analytics", "I5")[:2]\ncheck("TC-RPLV-0025", "a condor held overnight keeps all its legs, the one added on the second day too", got == (four("I", 5), [22, 23]), got)\ngot = drawn("trades", "S2")[0]\ncheck("TC-RPLV-0025", "an old SCALP_V2 trade keeps its three legs", got == four("S", 3), got)\n\nprint("── 3. nobody else writes one word for all trades")\n# file → what it writes as group_id. A new writer, or a new expression, fails here until somebody looks: one word for every trade belongs in\n# LR.ONE_OPTION (or the strategy has an index of its own); an id per position needs nothing.\nWORD = {"emc_manager.py": "\'EMC\'", "orb_manager.py": "\'ORB\'", "brk_manager.py": "tag", "beacon_manager.py": "GROUP", "sphinx_manager.py": "GROUP"}\nPER_TRADE = {"ic_group_manager.py": "group_id", "tsg_manager.py": "self._group_id", "tma_common.py": "row.get(\'group_id\')", "tma2_common.py": "row.get(\'group_id\')",\n             "vet_common.py": "row.get(\'group_id\')", "shadow_book.py": "group_id"}\nAPPDIR, seen, sids = Path(__file__).resolve().parents[2], {}, {}\nfor f in [*(APPDIR / "engine").rglob("*.py"), *(APPDIR / "trading").rglob("*.py")]:\n    if f.name.startswith("test_"):\n        continue\n    t = f.read_text(encoding="utf-8")\n    if not re.search(r"insert_paper_trade|insert_trade|mirror_open", t):\n        continue\n    for n in ast.walk(ast.parse(t)):\n        if isinstance(n, ast.Call) and getattr(n.func, "id", getattr(n.func, "attr", "")) in ("insert_paper_trade", "insert_trade", "mirror_open"):\n            for k in n.keywords:\n                if k.arg == "group_id" and not (isinstance(k.value, ast.Constant) and k.value.value is None):\n                    seen.setdefault(f.name, set()).add(ast.unparse(k.value))\n    if f.name in WORD:\n        sids[f.name] = re.search(r\'^STRATEGY_ID\\s*=\\s*"(\\w+)"\', t, re.M).group(1)\ncheck("TC-RPLV-0026", "who writes which group is known", seen == {k: {v} for k, v in {**WORD, **PER_TRADE}.items()}, seen)\ncheck("TC-RPLV-0026", "… and the replay takes each of those that write one word as one option a trade", len(sids) == 5 and all(s in LR.ONE_OPTION or LR._own_index(s) for s in sids.values()), sids)\n\nprint(f"\\n{N[0] - len(FAILS)} passed, {len(FAILS)} failed")\nsys.exit(1 if FAILS else 0)\n',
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
print(f"ok {FENCE} applied: a replayed trade of Ember, Outrider or Breaker shows that trade alone. Commit the changed files and this script.")
