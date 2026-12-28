#!/usr/bin/env python3
# apply_replay_open_trade.py — fence REPLAY_OPEN_TRADE_20261228 (TD-403; DEF-389, DEF-390)
# 28 Dec 2026: the Dashboard's chart and meter of an open trade show the right one. In PAPER+LIVE mode the paper copy of a live leg hid it, so
# the LIVE row opened the chart without a trade; now each book opens its own, and LIVE goes first where no book is asked for. The paper legs of
# Tigris and Tigris 2 have no group id, so after the noon buy only that buy was drawn; now the whole basket of the day is, as for LIVE.
# Display only: no engine, no order, no backtest reads this. Parent: REPLAY_ONE_TRADE_20261228. New suite: test_replay_open_trade.py.
# Run: python3 apply_replay_open_trade.py   Undo: --rollback   Flags: --repo PATH, --skip-tests, --force
import os, shutil, signal, subprocess, sys, tempfile
FENCE = 'REPLAY_OPEN_TRADE_20261228'
PARENTS = {'backend/app/backtest/replay/live_replay.py': 'REPLAY_ONE_TRADE_20261228'}
BUILD = {"backend/": "desktop/src-tauri/backend/", "frontend/": "desktop/src-tauri/frontend/"}
args = sys.argv[1:]
USAGE = "usage: python3 apply_replay_open_trade.py [--rollback] [--skip-tests] [--force] [--repo PATH]"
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
        ('    a strategy that buys one option a trade, else explicit group_id, else same\n    strategy + entry minute + expiry (the backtest replay\'s grouping)."""\n',
         '    a strategy that buys one option a trade, all legs of the day for Tigris,\n    else explicit group_id, else same strategy + entry minute + expiry (the\n    backtest replay\'s grouping)."""\n'),
        ('        cand = [hit]\n    elif me["group_id"]:\n        cand = [r for r in same if (r.get("group_id") or None) == me["group_id"]]\n        if sid in TIGRIS:   # ── REPLAY_ONE_TRADE_20261228 ── its live legs keep one group id for days while the app runs, and it holds nothing overnight\n            cand = [r for r in cand if _num(r.get("entry_time")) is not None and RC.ist_date(int(_num(r["entry_time"]))) == RC.ist_date(me["entry_ts"])]\n',
         '        cand = [hit]\n    elif sid in TIGRIS:   # ── REPLAY_OPEN_TRADE_20261228 ── (DEF-390) one basket a day and nothing overnight. Its live legs keep one group id for days\n        # while the app runs, its paper legs have none: joined by the minute, the noon buy stood there without the strangle that was still open\n        cand = [r for r in same if _num(r.get("entry_time")) is not None and RC.ist_date(int(_num(r["entry_time"]))) == RC.ist_date(me["entry_ts"])]\n    elif me["group_id"]:\n        cand = [r for r in same if (r.get("group_id") or None) == me["group_id"]]\n'),
        ('        if not me["group_id"] and t["expiry"] != me["expiry"]:\n',
         '        if not me["group_id"] and sid not in TIGRIS and t["expiry"] != me["expiry"]:\n'),
        ('    Rows on both pages (paper_trades LIVE rows) are listed once, as Trades."""\n',
         '    Rows on both pages (paper_trades LIVE rows) are listed once, as Trades.\n    No book asked for: a LIVE position goes before a paper one."""\n'),
        ('            dk = (sid, sym, int(et))\n            if dk in seen:\n                continue\n            seen.add(dk)\n            bk = (str(r.get("trade_mode") or "PAPER").upper() if scope == "trades" else "LIVE")\n',
         '            bk = (str(r.get("trade_mode") or "PAPER").upper() if scope == "trades" else "LIVE")\n            dk = (sid, sym, int(et), bk)     # ── REPLAY_OPEN_TRADE_20261228 ── (DEF-389) PAPER+LIVE: the paper copy of the same second is a trade of its own\n            if dk in seen:\n                continue\n            seen.add(dk)\n'),
        ('        near.sort(key=lambda e: (0 if (sym and e["symbol"] == sym) else 1, abs(e["entry_ts"] - int(entry_ts))))\n',
         '        near.sort(key=lambda e: (0 if (sym and e["symbol"] == sym) else 1, abs(e["entry_ts"] - int(entry_ts)), e["book"] != "LIVE"))\n'),
        ('            target = max(opens, key=lambda e: (e["entry_ts"], e["k"]))\n        else:\n            nav = sorted((e for e in ents if e["sid"] == sid), key=lambda e: (e["entry_ts"], e["k"]))\n',
         '            target = max(opens, key=lambda e: (e["book"] == "LIVE", e["entry_ts"], e["k"]))   # ── REPLAY_OPEN_TRADE_20261228 ──\n        else:\n            real = {(e["symbol"], e["entry_ts"]) for e in ents if e["sid"] == sid and e["book"] == "LIVE"}   # its paper copy is not a second step for Prev\n            nav = sorted((e for e in ents if e["sid"] == sid and (e["book"] == "LIVE" or (e["symbol"], e["entry_ts"]) not in real)),\n                         key=lambda e: (e["entry_ts"], e["k"]))\n'),
        ('        target = max(opens or pool, key=lambda e: (e["entry_ts"], e["k"]))\n',
         '        target = max(opens or pool, key=lambda e: (e["entry_ts"], e["book"] == "LIVE", e["k"]))\n'),
    ],
}
NEW = {
    'backend/app/backtest/replay/test_replay_open_trade.py': '# backend/app/backtest/replay/test_replay_open_trade.py\n#\n# ── REPLAY_OPEN_TRADE_20261228 ── (TD-403, DEF-389, DEF-390) TC-RPLV-0027 … 0033. The Dashboard\'s chart of an open trade. In PAPER+LIVE mode\n# the paper copy of a live leg hid it: the LIVE row opened the chart without a trade. A paper Tigris 2 basket showed its noon buy alone.\n# Throw-away HOME; the rows are booked by the app\'s own insert_trade / shadow book / paper repo and read by the pages\' own loaders; no Kite.\n#\n#   cd backend && PYTHONPATH=$PWD python3 app/backtest/replay/test_replay_open_trade.py\nimport os\nimport sqlite3\nimport sys\nimport tempfile\nfrom datetime import datetime, timedelta, timezone\nfrom pathlib import Path\n\nTMP = Path(tempfile.mkdtemp(prefix="replay_open_"))\nos.environ["HOME"] = str(TMP)\nIST = timezone(timedelta(hours=5, minutes=30))\nFAILS, N = [], [0]\n\n\ndef check(tc, name, ok, seen=""):\n    N[0] += 1\n    print(f"  {\'PASS\' if ok else \'FAIL\'}  {tc} {name}" + ("" if ok else f"  [{str(seen)[:500]}]"))\n    if not ok:\n        FAILS.append(tc)\n\n\ndef at(d, h, m, s=0):\n    return int(datetime(2026, 12, d, h, m, s, tzinfo=IST).timestamp())\n\n\nfrom app.backtest.replay import live_replay as LR          # noqa: E402\nfrom app.backtest.replay import replay_core as RC          # noqa: E402\nfrom app.db import paper_trades_repo as PR                 # noqa: E402\nfrom app.db import trades_repo as TR                       # noqa: E402\nfrom app.db.migrations.runner import run_migrations        # noqa: E402\nfrom app.db.sqlite import get_conn                         # noqa: E402\nfrom app.event_bus.audit_logger import audit_muted         # noqa: E402\nfrom app.risk import execution_modes as XM                 # noqa: E402\nfrom app.trading import shadow_book as SB                  # noqa: E402\n\nDB = TMP / "bt" / "backtest.db"\nDB.parent.mkdir()\nRC.runs_db_path = lambda: str(DB)\nCE, PE, NOON = "NIFTY26D2926000CE", "NIFTY26D2926000PE", "NIFTY2710526100CE"          # the noon buy may be of the next expiry\nc = sqlite3.connect(DB)\nc.execute("CREATE TABLE backtest_candles_1m (instrument_token INTEGER, ts INTEGER, underlying TEXT, tradingsymbol TEXT, instrument_type TEXT, strike REAL,"\n          " expiry TEXT, open REAL, high REAL, low REAL, close REAL, volume INTEGER, oi INTEGER, PRIMARY KEY(instrument_token, ts))")\nfor tok, sym, typ, k, exp, lv in ((1, "NIFTYSPOT", "SPOT", 0.0, "", 26000.0), (11, CE, "CE", 26000.0, "2026-12-29", 90.0), (12, PE, "PE", 26000.0, "2026-12-29", 90.0),\n                                  (13, NOON, "CE", 26100.0, "2027-01-05", 90.0)):\n    c.executemany("INSERT INTO backtest_candles_1m VALUES (?,?,?,?,?,?,?,?,?,?,?,0,0)",\n                  [(tok, at(d, 9, 15) + 60 * i, "NIFTY", sym, typ, k, exp, lv, lv + 3, lv - 3, lv + i % 5) for d in (23, 24, 28) for i in range(375)])\nc.commit()\nc.close()\nNOW = [at(28, 13, 0)]\nLR._now_ts = lambda: NOW[0]\nLR._dump_by_sym = lambda: {}\nAPP = get_conn()\nwith audit_muted():\n    run_migrations(APP)\ncheck("TC-RPLV-0027", "the rows of this test go into the throw-away HOME", str(TMP) in APP.execute("PRAGMA database_list").fetchone()[2])\nBOTH = set()\nXM.shadow_active = lambda sid: sid in BOTH\n\n\ndef when(table, idc, key, a, b):\n    APP.execute(f"UPDATE {table} SET entry_time=? WHERE {idc}=?", (a, key))\n    if b:\n        APP.execute(f"UPDATE {table} SET exit_time=?, exit_price=95, exit_reason=\'EOD\', state=\'CLOSED\' WHERE {idc}=?", (b, key))\n\n\ndef live(key, sid, sym, a, b=None, group=None, dirn="SHORT", late=0):\n    """A real leg as the managers book it; with the mode PAPER+LIVE the shadow book books its paper copy by itself (late = seconds after it)."""\n    with audit_muted():\n        TR.insert_trade(trade_id=key, strategy_id=sid, slot=key, symbol=sym, token=0, entry_price=90.0, qty=65, buy_order_id="o", sl_price=0.0, tp_price=0.0,\n                        tp_mode="MANUAL", state="PROTECTED", trade_direction=dirn, group_id=group, trade_class=key)\n        twin = SB.link_for(key) if sid in BOTH else None\n    when("trades", "trade_id", key, a, b)\n    if twin:\n        when("paper_trades", "paper_trade_id", twin, a + late, b)\n    APP.commit()\n    return twin\n\n\ndef paper(key, sid, sym, a, b=None, dirn="SHORT", mode="PAPER", group=None):\n    with audit_muted():\n        PR.insert_paper_trade(paper_trade_id=key, strategy_name=sid, trade_mode=mode, symbol=sym, token=0, side=sym[-2:], entry_price=90.0, candle_ts=a, sl_price=0.0, tp_price=0.0,\n                              rr=0.0, lots=1, lot_size=65, qty=65, trade_direction=dirn, group_id=group, trade_class=key)\n        twin = SB.link_for(key) if sid in BOTH and mode == "LIVE" else None\n    when("paper_trades", "paper_trade_id", key, a, b)\n    if twin:\n        when("paper_trades", "paper_trade_id", twin, a, b)\n    APP.commit()\n    return twin\n\n\ndef clear():\n    for t in ("trades", "paper_trades", "shadow_links"):\n        try:\n            APP.execute(f"DELETE FROM {t}")\n        except sqlite3.OperationalError:                    # shadow_links comes with the first copy\n            pass\n    APP.commit()\n\n\ndef find(sid, book=None, **k):\n    with audit_muted():\n        return LR.find_keys(strategy=sid, book=book, **k)\n\n\ndef chart(key):\n    with audit_muted():\n        o = LR.build_live_replay({"t": "trades", "a": "analytics"}[key[0]], key[2:], fill=False)\n    return o if o.get("ok") else {"group": {"ids": o.get("error"), "open_legs": None}}\n\n\nprint("── 1. PAPER+LIVE: the live position and its paper copy")\nBOTH.add("TSG_V1")\nfor late in (0, 1):\n    clear()\n    tw = [live(k, "TSG_V1", s, at(28, 9, 16), group="TSG_V1_2026-12-28", late=late) for k, s in (("T1", CE), ("T2", PE))]\n    check("TC-RPLV-0027", f"the shadow book made both copies ({late} s later)", all(tw) and all(LR.row_key(r, "trades") in tw for r in LR.load_rows("trades")), tw)\n    f = find("TSG_V1", "LIVE")\n    check("TC-RPLV-0028", f"the LIVE row of the Dashboard opens the live position, not \'watching for an entry\' (copy {late} s later)",\n          f.get("key") in ("a|T1", "a|T2") and not f.get("watch") and f["nav"] == ["a|T1", "a|T2", "w|TSG_V1"] and sorted(chart(f["key"])["group"]["ids"]) == ["T1", "T2"], f)\n    f = find("TSG_V1", "PAPER")\n    check("TC-RPLV-0028", f"the PAPER row opens the paper copy (copy {late} s later)", f["key"][2:] in tw and sorted(chart(f["key"])["group"]["ids"]) == sorted(tw), f)\n    f = find("TSG_V1")\n    check("TC-RPLV-0029", f"no book asked for (the live chart, the meters): the real position (copy {late} s later)", f["key"][:3] == "a|T" and f["book"] == "LIVE", f)\nwith audit_muted():\n    from app.api.live_replay_routes import _meter_slim\n    m = _meter_slim("TSG_V1", False)\ncheck("TC-RPLV-0029", "… and the card\'s meter is that of the open position", m.get("ok") and not m["watch"] and m["key"][:3] == "a|T", m)\nAPP.execute("UPDATE trades SET exit_time=?, exit_price=95, state=\'CLOSED\'", (at(28, 11, 0),))\nAPP.commit()\nf = find("TSG_V1", "LIVE")\ncheck("TC-RPLV-0030", "the live legs are closed, the paper ones not: LIVE watches for an entry", f.get("watch") is True, f)\ncheck("TC-RPLV-0030", "… and without a book the paper position is shown", find("TSG_V1")["key"][2:] in tw, find("TSG_V1"))\nAPP.execute("UPDATE paper_trades SET exit_time=?, exit_price=95, state=\'CLOSED\'", (at(28, 11, 0),))\nAPP.execute("UPDATE paper_trades SET entry_time=?", (at(28, 9, 16),))\nAPP.commit()\nf = find("TSG_V1")\ncheck("TC-RPLV-0030", "nothing open: Prev walks through each trade once, the live row and not its copy", f["key"] == "w|TSG_V1" and f["nav"] == ["a|T1", "a|T2", "w|TSG_V1"], f)\nfor book, want in (("LIVE", ["a|T1"]), ("PAPER", [f"t|{tw[0]}"]), (None, ["a|T1"])):\n    f = find("TSG_V1", book, symbol=CE, entry_ts=at(28, 9, 16))\n    check("TC-RPLV-0030", f"a closed trade of the panel, book {book}: that book\'s row", [f.get("key")] == want, f)\n\nprint("── 2. a strategy that keeps its LIVE rows in the paper table (they are on both pages)")\nclear()\nBOTH.add("EMC_V1")\ntw = paper("E1", "EMC_V1", CE, at(28, 10, 5), mode="LIVE", dirn="LONG", group="EMC")\ncheck("TC-RPLV-0031", "the shadow book made the copy", bool(tw), tw)\nf, g = find("EMC_V1", "LIVE"), find("EMC_V1", "PAPER")\ncheck("TC-RPLV-0031", "LIVE opens the live row, PAPER the copy, and the live row is listed once although both pages have it",\n      (f.get("key"), f.get("nav")) == ("t|E1", ["t|E1", "w|EMC_V1"]) and g.get("key") == f"t|{tw}", (f, g))\ncheck("TC-RPLV-0031", "no book asked for: the live row", find("EMC_V1")["key"] == "t|E1", find("EMC_V1"))\n\nprint("── 3. the paper basket of Tigris 2")\nBOTH.clear()\nclear()\npaper("L0", "TSG_V2", CE, at(24, 9, 16), at(24, 15, 15))\npaper("L1", "TSG_V2", CE, at(28, 9, 16))\npaper("L2", "TSG_V2", PE, at(28, 9, 16))\npaper("X1", "TSG_V1", CE, at(28, 9, 16))\npaper("NB", "TSG_V2", NOON, at(28, 12, 1), dirn="LONG")\nf = find("TSG_V2")\no = chart(f["key"])\ncheck("TC-RPLV-0032", "after the noon buy the chart of the open position holds the strangle too, and no leg of another day or of Tigris 1",\n      f["key"] == "t|NB" and sorted(o["group"]["ids"]) == ["L1", "L2", "NB"] and o["group"]["open_legs"] == 3, (f, o["group"]))\nw = o.get("waiting") or {}\ncheck("TC-RPLV-0032", "… and the exit meter counts the money of the whole basket", o.get("live", {}).get("open") is True and any(i["text"].startswith("basket MTM") for i in w.get("items", []))\n      and all(x[-7:] in (w.get("action") or "").replace(" ", "") for x in ("26000CE", "26000PE", "26100CE")), w)\nAPP.execute("UPDATE paper_trades SET exit_time=?, exit_price=80, exit_reason=\'SL\', state=\'CLOSED\' WHERE paper_trade_id=\'L1\'", (at(28, 12, 30),))\nAPP.commit()\no = chart(find("TSG_V2")["key"])\ncheck("TC-RPLV-0032", "a leg that is closed since stays on the chart; two are open", sorted(o["group"]["ids"]) == ["L1", "L2", "NB"] and o["group"]["open_legs"] == 2, o["group"])\ngot = {k: sorted(chart(f"t|{k}")["group"]["ids"]) for k in ("L0", "L1", "L2", "X1")}\ncheck("TC-RPLV-0032", "opened from any leg the basket is the same; the other day and Tigris 1 stand alone", got == {"L0": ["L0"], "L1": ["L1", "L2", "NB"], "L2": ["L1", "L2", "NB"], "X1": ["X1"]}, got)\nclear()\nlive("V1", "TSG_V2", CE, at(28, 9, 16), group="TSG_V2_2026-12-24")\nlive("V2", "TSG_V2", NOON, at(28, 12, 1), group="TSG_V2_2026-12-24", dirn="LONG")\nlive("V0", "TSG_V2", CE, at(24, 9, 16), at(24, 15, 15), group="TSG_V2_2026-12-24")\ncheck("TC-RPLV-0032", "live and paper of the same day give the same basket", sorted(chart(find("TSG_V2")["key"])["group"]["ids"]) == ["V1", "V2"], find("TSG_V2"))\nclear()\nfor k, s, a in (("H1", CE, at(28, 10, 5)), ("H2", PE, at(28, 10, 5)), ("H3", CE, at(28, 12, 1))):\n    paper(k, "HA_V1", s, a, dirn="LONG")\ncheck("TC-RPLV-0033", "the others without a group are joined by the minute as before", sorted(chart("t|H1")["group"]["ids"]) == ["H1", "H2"] and chart("t|H3")["group"]["ids"] == ["H3"], "")\n\nprint(f"\\n{N[0] - len(FAILS)} passed, {len(FAILS)} failed")\nsys.exit(1 if FAILS else 0)\n',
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
print(f"ok {FENCE} applied: the Dashboard chart of an open trade shows the LIVE position in PAPER+LIVE mode and the whole paper basket of Tigris. Commit the changed files and this script.")
