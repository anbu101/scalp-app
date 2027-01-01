# backend/app/backtest/replay/test_replay_one_trade.py
#
# ── REPLAY_ONE_TRADE_20261228 ── (TD-400, DEF-382) TC-RPLV-0021 … 0026. The replay of an Ember, Outrider or Breaker trade drew every trade of
# that strategy as one chart: their rows all carry one word as the group. Live Tigris legs keep one group id for days. Throw-away HOME, rows in
# the real tables, read by the pages' own loaders; no Kite.
#
#   cd backend && PYTHONPATH=$PWD python3 app/backtest/replay/test_replay_one_trade.py
import ast
import os
import re
import sqlite3
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

TMP = Path(tempfile.mkdtemp(prefix="replay_one_"))
os.environ["HOME"] = str(TMP)
IST = timezone(timedelta(hours=5, minutes=30))
FAILS, N = [], [0]


def check(tc, name, ok, seen=""):
    N[0] += 1
    print(f"  {'PASS' if ok else 'FAIL'}  {tc} {name}" + ("" if ok else f"  [{str(seen)[:500]}]"))
    if not ok:
        FAILS.append(tc)


def at(d, h, m, s=0):
    return int(datetime(2026, 12, d, h, m, s, tzinfo=IST).timestamp())


from app.backtest.replay import live_replay as LR          # noqa: E402
from app.backtest.replay import replay_core as RC          # noqa: E402
from app.db.migrations.runner import run_migrations        # noqa: E402
from app.db.sqlite import get_conn                         # noqa: E402
from app.event_bus.audit_logger import audit_muted         # noqa: E402

DB = TMP / "bt" / "backtest.db"
DB.parent.mkdir()
RC.runs_db_path = lambda: str(DB)
CE, PE, CEW, PEW = "NIFTY26D2926000CE", "NIFTY26D2926000PE", "NIFTY26D2926300CE", "NIFTY26D2925700PE"
c = sqlite3.connect(DB)
c.execute("CREATE TABLE backtest_candles_1m (instrument_token INTEGER, ts INTEGER, underlying TEXT, tradingsymbol TEXT, instrument_type TEXT, strike REAL,"
          " expiry TEXT, open REAL, high REAL, low REAL, close REAL, volume INTEGER, oi INTEGER, PRIMARY KEY(instrument_token, ts))")
for tok, sym, typ, k, exp, lv in ((1, "NIFTYSPOT", "SPOT", 0.0, "", 26000.0), (11, CE, "CE", 26000.0, "2026-12-29", 90.0), (12, PE, "PE", 26000.0, "2026-12-29", 80.0),
                                  (13, CEW, "CE", 26300.0, "2026-12-29", 20.0), (14, PEW, "PE", 25700.0, "2026-12-29", 15.0)):
    c.executemany("INSERT INTO backtest_candles_1m VALUES (?,?,?,?,?,?,?,?,?,?,?,0,0)",
                  [(tok, at(d, 9, 15) + 60 * i, "NIFTY", sym, typ, k, exp, lv, lv + 3, lv - 3, lv + i % 5) for d in (21, 22, 23, 24, 28) for i in range(375)])
c.commit()
c.close()
LR._now_ts = lambda: at(28, 18, 0)
LR._dump_by_sym = lambda: {}
APP = get_conn()
with audit_muted():
    run_migrations(APP)
check("TC-RPLV-0021", "the rows of this test go into the throw-away HOME", str(TMP) in str(Path.home()) and str(TMP) in APP.execute("PRAGMA database_list").fetchone()[2])


def paper(key, sid, sym, a, b, group, mode="PAPER", dirn="LONG"):
    APP.execute("INSERT INTO paper_trades (paper_trade_id, strategy_name, trade_mode, symbol, token, side, entry_time, entry_price, candle_ts, sl_price, tp_price, rr, lots, lot_size, qty,"
                " exit_time, exit_price, exit_reason, state, created_at, trade_direction, group_id) VALUES (?,?,?,?,0,?,?,90,?,60,0,0,1,65,65,?,?,?,?,?,?,?)",
                (key, sid, mode, sym, sym[-2:], a, a, b, 92.0 if b else None, "EOD" if b else None, "CLOSED" if b else "OPEN", a, dirn, group))


def live(key, sid, sym, a, b, group, dirn):
    APP.execute("INSERT INTO trades (trade_id, strategy_id, slot, symbol, token, entry_time, entry_price, qty, buy_order_id, sl_price, tp_price, tp_mode, state, exit_time, exit_price, exit_reason,"
                " trade_direction, group_id, trade_class) VALUES (?,?,?,?,0,?,90,65,'o',0,0,'MANUAL','CLOSED',?,92,'EOD',?,?,?)", (key, sid, key, sym, a, b, dirn, group, key))


def drawn(scope, key):
    with audit_muted():
        o = LR.build_live_replay(scope, key, fill=False)
    days = sorted({datetime.fromtimestamp(m["ts"], IST).day for m in o.get("markers") or []}) if o.get("ok") else o.get("error")
    return sorted((o.get("group") or {}).get("ids") or []), days, o


print("── 1. one option a trade")
WORDS = {"EMC_V1": ("EMC", "EMC"), "ORB_V1": ("ORB", "ORB"), "BRK_V1": ("BRK", "BRK·S2")}
for sid, (w1, w2) in WORDS.items():
    paper(f"{sid}-a", sid, CE, at(22, 10, 5), at(22, 11, 0), w1)
    paper(f"{sid}-b", sid, PE, at(24, 10, 5), at(24, 11, 0), w1)
    paper(f"{sid}-c", sid, CE, at(24, 13, 5), at(24, 14, 0), w2)
    paper(f"{sid}-l", sid, CE, at(23, 10, 5), at(23, 11, 0), w1, mode="LIVE")
    paper(f"{sid}-m", sid, PE, at(24, 12, 5), at(24, 12, 30), w1, mode="LIVE")
    paper(f"{sid}-o", sid, PE, at(28, 10, 5), None, w1)
APP.commit()
for sid in WORDS:
    got = {k: drawn("trades", f"{sid}-{k}")[:2] for k in "abclmo"}
    check("TC-RPLV-0021", f"{sid}: six trades in the book, each opens alone and on its own day", got == {k: ([f"{sid}-{k}"], [d]) for k, d in zip("abclmo", (22, 24, 24, 23, 24, 28))}, got)
    ids, days, o = drawn("trades", f"{sid}-a")
    check("TC-RPLV-0022", f"{sid}: a closed trade of an earlier day is not said to be open, and its chart ends on its day",
          o["group"]["open_legs"] == 0 and not o["live"]["open"] and datetime.fromtimestamp(o["spot"]["bars"][-1][0], IST).day == 22 and round(o["group"]["gross"], 2) == 130.0,
          (o["group"].get("open_legs"), o["live"], o["group"].get("gross"), o.get("window")))
    got = [drawn("analytics", f"{sid}-{k}")[:2] for k in "lm"]
    check("TC-RPLV-0023", f"{sid}: two live trades on the Analytics page open alone too", got == [([f"{sid}-l"], [23]), ([f"{sid}-m"], [24])], got)
    f = LR.find_keys(strategy=sid)
    check("TC-RPLV-0023", f"{sid}: the Dashboard finds the open trade, and only that one is on its chart", f["key"] == f"t|{sid}-o" and drawn("trades", f["key"][2:])[:2] == ([f"{sid}-o"], [28]), f)

print("── 2. baskets stay whole")
for i, (sym, dirn) in enumerate(((CE, "SHORT"), (PE, "SHORT"), (CEW, "LONG"), (PEW, "LONG")), 1):
    for d in (22, 23):
        live(f"T{d}-{i}", "TSG_V1", sym, at(d, 9, 16), at(d, 15, 15), "TSG_V1_2026-12-22", dirn)
    live(f"I{i}", "IC_V2", sym, at(22, 9, 18), at(23, 15, 10), "IC-20261222-aa", dirn)
for d in (22, 23):                                          # Tigris 2, and the paper twins of its live legs: the twins carry the live legs' group id
    live(f"V{d}", "TSG_V2", CE, at(d, 9, 16), at(d, 15, 15), "TSG_V2_2026-12-22", "SHORT")
    paper(f"W{d}", "TSG_V2", CE, at(d, 9, 16), at(d, 15, 15), "TSG_V2_2026-12-22", dirn="SHORT")
live("T22-5", "TSG_V1", CE, at(22, 12, 0), at(22, 15, 15), "TSG_V1_2026-12-22", "SHORT")
live("I5", "IC_V2", CE, at(23, 11, 0), at(23, 15, 10), "IC-20261222-aa", "SHORT")
for sid in ("SCALP_V2",):                                   # no longer built, but its old rows are still on the page
    for i, sym in enumerate((CE, PE, CEW), 1):
        paper(f"S{i}", sid, sym, at(22, 10, i), at(22, 11, 0), "5b1c-one-per-trade")
APP.commit()
four = lambda p, n: [f"{p}{i}" for i in range(1, n + 1)]    # noqa: E731
got = [drawn("analytics", k)[:2] for k in ("T22-1", "T22-5", "T23-2")]
check("TC-RPLV-0024", "live Tigris, the same group id on two days: each day's basket opens alone, with the leg added at noon", got == [(four("T22-", 5), [22]), (four("T22-", 5), [22]), (four("T23-", 4), [23])], got)
got = [drawn("analytics", "V22")[:2], drawn("trades", "W23")[:2]]
check("TC-RPLV-0024", "Tigris 2 the same, live and as paper twin", got == [(["V22"], [22]), (["W23"], [23])], got)
got = drawn("analytics", "I5")[:2]
check("TC-RPLV-0025", "a condor held overnight keeps all its legs, the one added on the second day too", got == (four("I", 5), [22, 23]), got)
got = drawn("trades", "S2")[0]
check("TC-RPLV-0025", "an old SCALP_V2 trade keeps its three legs", got == four("S", 3), got)

print("── 3. nobody else writes one word for all trades")
# file → what it writes as group_id. A new writer, or a new expression, fails here until somebody looks: one word for every trade belongs in
# LR.ONE_OPTION (or the strategy has an index of its own); an id per position needs nothing.
WORD = {"orb_manager.py": "'ORB'", "brk_manager.py": "tag", "sphinx_manager.py": "self.GROUP"}
THROUGH = {"beacon_manager.py", "ember_manager.py"}         # ── LIVE_DAY1_20261229 ── Beacon's manager is Sphinx's, with a word of its own; ── EMBER_F_20270101 ── so is Ember's
PER_TRADE = {"ic_group_manager.py": "group_id", "tsg_manager.py": "self._group_id", "tma_common.py": "row.get('group_id')", "tma2_common.py": "row.get('group_id')",
             "vet_common.py": "row.get('group_id')", "shadow_book.py": "group_id"}
APPDIR, seen, sids = Path(__file__).resolve().parents[2], {}, {}
for f in [*(APPDIR / "engine").rglob("*.py"), *(APPDIR / "trading").rglob("*.py")]:
    if f.name.startswith("test_"):
        continue
    t = f.read_text(encoding="utf-8")
    if f.name in WORD or f.name in THROUGH:
        sids[f.name] = re.search(r'^STRATEGY_ID\s*=\s*"(\w+)"', t, re.M).group(1)
    if not re.search(r"insert_paper_trade|insert_trade|mirror_open", t):
        continue
    for n in ast.walk(ast.parse(t)):
        if isinstance(n, ast.Call) and getattr(n.func, "id", getattr(n.func, "attr", "")) in ("insert_paper_trade", "insert_trade", "mirror_open"):
            for k in n.keywords:
                if k.arg == "group_id" and not (isinstance(k.value, ast.Constant) and k.value.value is None):
                    seen.setdefault(f.name, set()).add(ast.unparse(k.value))
check("TC-RPLV-0026", "who writes which group is known", seen == {k: {v} for k, v in {**WORD, **PER_TRADE}.items()}, seen)
check("TC-RPLV-0026", "… and the replay takes each of those that write one word as one option a trade", len(sids) == 5 and all(s in LR.ONE_OPTION or LR._own_index(s) for s in sids.values()), sids)

print(f"\n{N[0] - len(FAILS)} passed, {len(FAILS)} failed")
sys.exit(1 if FAILS else 0)
