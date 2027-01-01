# backend/app/api/test_history_exit_day.py
# ── STATEMENT_20261224 ── (DEF-247) TC-STMT-0001…0009; TC-EMF-0589
# Analytics counted a closed trade on the day it was ENTERED; the Dashboard, the Trades page and the fleet totals count it
# on the day it CLOSED, so a position carried overnight sat on different days. /trades/history?day_by=exit counts closed
# legs by exit day (IST). Proof: a seeded fortnight with carried positions, day by day against the Dashboard's own numbers
# (fleet_today realised, closed_recent today_net), each day read from the database as it stood that evening.
#   cd backend && PYTHONPATH=$PWD python3 app/api/test_history_exit_day.py
import inspect
import sqlite3
import sys
import tempfile
import types
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import app.api.closed_recent_routes as CR
import app.api.fleet_today_routes as F
import app.api.paper_trades_routes as P
import app.api.statement_routes as ST
import app.api.trade_history_routes as H

FAILS = []
IST = timezone(timedelta(hours=5, minutes=30))


def check(name, cond, detail=""):
    print(f"  {'PASS' if cond else 'FAIL'}  {name}" + (f"  [{detail}]" if detail != "" and not cond else ""))
    if not cond:
        FAILS.append(name)


def ist(s):
    return int(datetime.strptime(s, "%Y-%m-%d %H:%M").replace(tzinfo=IST).timestamp())


TMP = Path(tempfile.mkdtemp(prefix="hist_exit_"))
SCHEMA = """
CREATE TABLE trades (trade_id TEXT, strategy_id TEXT, slot TEXT, symbol TEXT, trade_direction TEXT, qty INTEGER,
  entry_price REAL, exit_price REAL, exit_reason TEXT, entry_time INTEGER, exit_time INTEGER, state TEXT,
  group_id TEXT, trade_class TEXT);
CREATE TABLE paper_trades (paper_trade_id TEXT, strategy_name TEXT, trade_mode TEXT, symbol TEXT, trade_direction TEXT,
  qty INTEGER, lots INTEGER, entry_price REAL, exit_price REAL, exit_reason TEXT, entry_time INTEGER, exit_time INTEGER,
  state TEXT, pnl_value REAL, total_charges REAL, net_pnl REAL, group_id TEXT, trade_class TEXT, sl_price REAL,
  tp_price REAL, token INTEGER, side TEXT, candle_ts INTEGER, rr REAL, lot_size INTEGER, pnl_points REAL, brokerage REAL,
  stt REAL, exchange_charges REAL, sebi_charges REAL, stamp_duty REAL, gst REAL, created_at INTEGER);
CREATE TABLE vet_trades (id INTEGER PRIMARY KEY, mode TEXT, status TEXT, group_id TEXT, direction TEXT,
  tradingsymbol TEXT, instrument_type TEXT, token INTEGER, qty INTEGER, entry_ts INTEGER, entry_price REAL, sl REAL,
  tp REAL, exit_ts INTEGER, exit_price REAL, exit_reason TEXT, pnl REAL, charges REAL, net_pnl REAL, sell_gtt_id TEXT);
CREATE TABLE tma2_trades AS SELECT * FROM vet_trades WHERE 0;
CREATE TABLE scalp_v3_trades (v3_trade_id TEXT, strategy_name TEXT, paper INTEGER, hedge_symbol TEXT, hedge_side TEXT,
  hedge_qty INTEGER, hedge_entry_price REAL, hedge_sl REAL, hedge_gtt_id TEXT, entry_time INTEGER, exit_time INTEGER,
  exit_price REAL, exit_reason TEXT, realized_pnl REAL, state TEXT);
"""
# table, id, strategy, group, leg, side, symbol, qty, entry, exit, entered, closed (None = still open at the end)
ROWS = [
    # Icarus: entered Mon, one short stopped Tue, the rest closed Wed (closed over two days, across a week-day line)
    ("trades", "a1", "IC_V2", "G-A", "L1", "SHORT", "NIFTY26D0126000CE", 65, 120.0, 180.0, "2026-11-30 09:20", "2026-12-01 11:02"),
    ("trades", "a2", "IC_V2", "G-A", "L2", "SHORT", "NIFTY26D0125000PE", 65, 110.0, 40.0, "2026-11-30 09:20", "2026-12-02 15:10"),
    ("trades", "a3", "IC_V2", "G-A", "L3", "LONG", "NIFTY26D0126500CE", 65, 9.0, 4.0, "2026-11-30 09:20", "2026-12-02 15:10"),
    ("trades", "a4", "IC_V2", "G-A", "L4", "LONG", "NIFTY26D0124500PE", 65, 8.0, 2.0, "2026-11-30 09:20", "2026-12-02 15:10"),
    # Icefield: one leg closed Thu, one still open
    ("trades", "b1", "IC_V4", "G-B", "L1", "SHORT", "NIFTY26D0826100CE", 65, 90.0, 70.5, "2026-12-02 09:20", "2026-12-03 10:00"),
    ("trades", "b2", "IC_V4", "G-B", "L2", "SHORT", "NIFTY26D0825100PE", 65, 95.0, None, "2026-12-02 09:20", None),
    # Tigris (trades table), same day; Outrider, which books its LIVE rows in paper_trades (option buying)
    ("trades", "c1", "TSG_V1", "G-T", "L1", "SHORT", "NIFTY26D0126200CE", 130, 85.0, 60.0, "2026-12-01 09:16", "2026-12-01 15:20"),
    ("trades", "c2", "TSG_V1", "G-T", "L3", "LONG", "NIFTY26D0126900CE", 130, 5.0, 1.5, "2026-12-01 09:16", "2026-12-01 15:20"),
    ("paper_live", "o1", "ORB_V1", None, "L", "LONG", "NIFTY26D0126200PE", 65, 118.2, 131.4, "2026-12-03 09:31", "2026-12-03 09:52"),
    # Velvet: carried over a weekend (entered Fri, closed Mon)
    ("vet_trades", 1, "VET_V1", "G-C", "MAIN", "SHORT", "NIFTY26D0825500PE", 65, 223.15, 254.15, "2026-12-04 14:00", "2026-12-07 09:20"),
    ("vet_trades", 2, "VET_V1", "G-C", "WING", "LONG", "NIFTY26D0823500PE", 65, 5.05, 3.45, "2026-12-04 14:00", "2026-12-07 09:20"),
    # Timberwolf: carried two nights
    ("tma2_trades", 1, "TMA_V2", "G-D", "SELL", "SELL", "NIFTY26D0825400CE", 130, 191.3, 150.75, "2026-12-07 10:05", "2026-12-09 13:15"),
    ("tma2_trades", 2, "TMA_V2", "G-D", "BUY", "BUY", "NIFTY26D0826400CE", 130, 12.0, 6.0, "2026-12-07 10:05", "2026-12-09 13:15"),
    # Scenic (own table): same day, and one carried
    ("scalp_v3", "s1", "SCALP_V3", None, "CE", "LONG", "NIFTY26D0126000PE", 65, 100.0, 112.0, "2026-12-01 12:00", "2026-12-01 12:30"),
    # PAPER, for the statement: a Tigris pair of one day, a Velvet leg carried a night
    ("paper", "p1", "TSG_V1", None, "L1", "SHORT", "NIFTY26D0126300CE", 65, 70.0, 52.0, "2026-12-01 09:16", "2026-12-01 15:20"),
    ("paper", "p2", "TSG_V1", None, "L3", "LONG", "NIFTY26D0126900CE", 65, 5.0, 1.5, "2026-12-01 09:16", "2026-12-01 15:20"),
    ("vet_paper", 9, "VET_V1", "G-P", "MAIN", "SHORT", "NIFTY26D0825600PE", 65, 200.0, 188.0, "2026-12-02 14:00", "2026-12-03 09:20"),
    ("scalp_v3", "s2", "SCALP_V3", None, "PE", "LONG", "NIFTY26D0826000PE", 65, 100.0, 91.0, "2026-12-03 15:00", "2026-12-04 09:30"),
]


def build(name, as_of=None):
    """The database as it stood at `as_of`: a leg not yet closed then is open, one not yet entered is not there."""
    db = TMP / f"{name}.db"
    with sqlite3.connect(db) as c:
        c.executescript(SCHEMA)
        for t, rid, sid, gid, leg, side, sym, qty, ent, ext, ets, xts in ROWS:
            ets, xts = ist(ets), (ist(xts) if xts else None)
            if as_of is not None and ets > as_of:
                continue
            if as_of is not None and xts and xts > as_of:
                xts = ext = None
            op = xts is None
            short = side in ("SHORT", "SELL")
            pnl = None if op else round((ent - ext if short else ext - ent) * qty, 2)
            ch = None if op else round(CR._model_charges(short, ent, ext, qty)[0], 2)   # what close_paper_trade books
            if t == "trades":
                c.execute("INSERT INTO trades VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (
                    rid, sid, leg, sym, side, qty, ent, ext, None if op else "X", ets, xts,
                    "PROTECTED" if op else "CLOSED", gid, leg))
            elif t in ("paper_live", "paper"):
                c.execute(f"INSERT INTO paper_trades VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?{',NULL' * 13})", (
                    rid, sid, "LIVE" if t == "paper_live" else "PAPER", sym, side, qty, qty // 65, ent, ext, None if op else "X", ets, xts,
                    "OPEN" if op else "CLOSED", pnl, ch, None if op else pnl - ch, gid, leg, 0, 0))
            elif t == "scalp_v3":
                c.execute("INSERT INTO scalp_v3_trades VALUES (?,?,0,?,?,?,?,?,?,?,?,?,?,?,?)", (
                    rid, sid, sym, leg, qty, ent, ent - 9, "gtt", ets, xts, ext, None if op else "X", pnl,
                    "OPEN" if op else "CLOSED"))
            else:
                mode, t = ("PAPER", "vet_trades") if t == "vet_paper" else ("LIVE", t)
                c.execute(f"INSERT INTO {t} VALUES (?,?,?,?,?,?,?,1,?,?,?,NULL,NULL,?,?,?,?,?,?,NULL)", (
                    rid, mode, "OPEN" if op else "CLOSED", gid, side, sym, sym[-2:], qty, ets, ent, xts, ext,
                    None if op else "X", pnl, None if op else 40.0, None if op else pnl - 40.0))
    return db


def use(db):
    H.DB_PATH = db
    CR._db_path = lambda: str(db)
    CR._cache.clear()


F._mode = lambda sid: "LIVE"
F._allowed = lambda sid: True
F._ltp = lambda sym: 1.0
F._stop_for = lambda sid, book: None
F._market_open = lambda: False
F._rest_quote = lambda syms: {}

HAS = "day_by" in inspect.signature(H.get_trade_history).parameters
check("TC-STMT-0001 /trades/history takes day_by", HAS)
if not HAS:
    print("\nFAIL: 1 failed (no day_by: Analytics can only count by entry day)")
    sys.exit(1)

full = build("full")
DAYS = [f"2026-11-{d:02d}" for d in range(27, 31)] + [f"2026-12-{d:02d}" for d in range(1, 11)]


def hist(day, **kw):
    use(full)
    a = ist(day + " 00:00")
    return H.get_trade_history(from_ts=a, to_ts=a + 86400, strategy_id=kw.pop("sid", None), **kw)


def closed_in(rows):
    return [r for r in rows if r["state"] == "CLOSED" and r["exit_price"] is not None and r.get("in_range") is not False]


# ── TC-STMT-0001: without day_by nothing changes for anyone else who calls it ──
old = hist("2026-11-30")
check("TC-STMT-0001 the default still filters by entry day, same rows, no new field",
      sorted(r["trade_id"] for r in old) == ["a1", "a2", "a3", "a4"] and all("in_range" not in r for r in old),
      [r["trade_id"] for r in old])
check("TC-STMT-0001 an unknown day_by falls back to the default", hist("2026-11-30", day_by="bogus") == old)

# ── TC-STMT-0002: day by day, Analytics = the Dashboard ──
def paper_conn():
    c = sqlite3.connect(full)
    c.row_factory = sqlite3.Row
    return c


P.get_conn = paper_conn
ST._today = lambda: date(2026, 12, 24)
use(full)
stated = {b: {d["day"]: d["gross"] for m in ("2026-11", "2026-12") for d in ST.get_statement(month=m, book=b)["days"]} for b in ("LIVE", "PAPER")}
bad, net_bad, st_bad, seen = [], [], [], 0
for day in DAYS:
    rows = closed_in(hist(day, day_by="exit"))
    mine = round(sum(r["pnl_value"] for r in rows), 2)
    evening = ist(day + " 23:55")
    use(build("eod_" + day, evening))
    warns = []
    out = F._totals(F._compute(evening, warns), {}, CR._day_start(evening))
    dash = out["LIVE"]["realised"]
    seen += bool(rows)
    if abs(mine - dash) > 0.005 or warns:
        bad.append((day, mine, dash, warns))
    st_bad += [(day, b, stated[b].get(day, 0), out[b]["realised"]) for b in stated if abs(stated[b].get(day, 0) - out[b]["realised"]) > 0.005]
    CR.time = types.SimpleNamespace(time=lambda: evening)
    for sid in ("TSG_V1", "SCALP_V3", "ORB_V1"):
        card = sum(g["net_today"] for g in CR.get_closed_recent(sid)["groups"] if g["book"] == "LIVE")
        page = round(sum(r["net_pnl"] for r in rows if r["strategy_id"] == sid), 2)
        if abs(card - page) > 0.011:
            net_bad.append((day, sid, page, card))
check("TC-STMT-0002 every day of the fortnight: Analytics' closed P&L = the Dashboard's realised", not bad and seen == 6,
      (seen, bad))
check("TC-STMT-0002 and the closed-positions card's net of the day", not net_bad, net_bad)
check("TC-STMT-0008 every day of the fortnight: the Statement's P&L before charges = the Dashboard's realised, LIVE and PAPER apart",
      not st_bad and len(stated["LIVE"]) == 6 and len(stated["PAPER"]) == 2, (st_bad, stated))

by_entry = {d: round(sum(r["pnl_value"] for r in hist(d) if r["state"] == "CLOSED"), 2) for d in DAYS}
by_exit = {d: round(sum(r["pnl_value"] for r in closed_in(hist(d, day_by="exit"))), 2) for d in DAYS}
check("TC-STMT-0002 the fixture can see the fault: by entry day the totals differ, the sum is the same",
      by_entry != by_exit and abs(sum(by_entry.values()) - sum(by_exit.values())) < 0.01, (by_entry, by_exit))

# ── TC-STMT-0003: a position keeps all its legs, whichever day of its closing is shown ──
d1, d2 = hist("2026-12-01", day_by="exit"), hist("2026-12-02", day_by="exit")
ga1 = {r["trade_id"]: r["in_range"] for r in d1 if r.get("group_id") == "G-A"}
ga2 = {r["trade_id"]: r["in_range"] for r in d2 if r.get("group_id") == "G-A"}
check("TC-STMT-0003 a condor closed over two days shows its four legs on both, each leg counted once",
      ga1 == {"a1": True, "a2": False, "a3": False, "a4": False} and ga2 == {"a1": False, "a2": True, "a3": True, "a4": True},
      (ga1, ga2))
gb = {r["trade_id"]: (r["state"], r["in_range"]) for r in hist("2026-12-03", day_by="exit") if r.get("group_id") == "G-B"}
check("TC-STMT-0003 a leg closed today brings the open legs of its position, so the position still reads as open",
      gb == {"b1": ("CLOSED", True), "b2": ("PROTECTED", False)}, gb)

# ── TC-STMT-0009: Tigris stamps its LIVE legs with the day the app started trading and keeps that id while the app runs on ──
with sqlite3.connect(full) as c:
    for rid, a, b in (("w1", "2026-12-14 09:16", "2026-12-14 15:20"), ("w2", "2026-12-15 09:16", "2026-12-15 11:00"), ("w3", "2026-12-15 09:16", "2026-12-16 09:16")):
        c.execute("INSERT INTO trades VALUES (?,'TSG_V2',?,'NIFTY26D1526000CE','SHORT',65,100,90,'X',?,?,'CLOSED','TSG_V2_2026-12-14','L1')", (rid, rid, ist(a), ist(b)))
tig = {d: sorted((r["trade_id"], r["in_range"]) for r in hist(d, day_by="exit")) for d in ("2026-12-14", "2026-12-15", "2026-12-16")}
with sqlite3.connect(full) as c:
    c.execute("DELETE FROM trades WHERE trade_id LIKE 'w%'")
check("TC-STMT-0009 the legs of another day's Tigris basket are not brought in with it; a leg closed the next morning still is",
      tig == {"2026-12-14": [("w1", True)], "2026-12-15": [("w2", True), ("w3", False)], "2026-12-16": [("w2", False), ("w3", True)]}, tig)

# ── TC-STMT-0004: open trades as before, by entry day ──
o = [(r["trade_id"], r["in_range"]) for r in hist("2026-12-02", day_by="exit") if r["state"] != "CLOSED"]
check("TC-STMT-0004 an open leg is found on its entry day", o == [("b2", True)], o)
check("TC-STMT-0004 and not on a later day with nothing closed in its position", hist("2026-12-08", day_by="exit") == [])

# ── TC-STMT-0005: IST days: 05:00 IST is still the day before in UTC ──
with sqlite3.connect(full) as c:
    c.execute("INSERT INTO trades VALUES ('z1','BB_V1','CE','X26CE','LONG',1,1,2,'X',?,?,'CLOSED',NULL,NULL)",
              (ist("2026-12-20 10:00"), ist("2026-12-22 05:00")))
    c.execute("INSERT INTO trades VALUES ('z2','BB_V1','CE','X26CE','LONG',1,1,3,'X',?,NULL,'CLOSED',NULL,NULL)",
              (ist("2026-12-21 10:00"),))
    c.execute("INSERT INTO trades VALUES ('z3','BB_V1','CE','X26CE','LONG',1,1,2,'X',?,?,'CLOSED',NULL,NULL)",
              (ist("2026-12-22 10:00"), ist("2026-12-23 00:00")))
check("TC-STMT-0005 the day is the IST day", [r["trade_id"] for r in hist("2026-12-22", day_by="exit")] == ["z1"])
check("TC-STMT-0005 a leg closed at midnight itself is on the new day only", [r["trade_id"] for r in hist("2026-12-23", day_by="exit")] == ["z3"])
check("TC-STMT-0006 a closed row with no exit time stays on its entry day, so nothing vanishes from the page",
      [r["trade_id"] for r in hist("2026-12-21", day_by="exit")] == ["z2"])

# ── TC-STMT-0007: the strategy filter and open-ended ranges ──
vet = hist("2026-12-07", day_by="exit", sid="VET_V1")
allr = H.get_trade_history(from_ts=None, to_ts=None, strategy_id=None, day_by="exit")
check("TC-STMT-0007 the strategy filter works with it", [r["strategy_id"] for r in vet] == ["VET_V1"] * 2, vet)
check("TC-STMT-0007 all time = every row, all in range", len(allr) == len(ROWS) - 3 + 3 and all(r["in_range"] for r in allr), len(allr))
since = H.get_trade_history(from_ts=ist("2026-12-07 00:00"), to_ts=None, strategy_id="TMA_V2", day_by="exit")
check("TC-STMT-0007 a range with no end", [r["in_range"] for r in since] == [True, True], since)

# ── TC-EMF-0589: ── EMBER_F_20270101 ── the charges of a real option trade are the ones the app stored for it; without them, those of its exchange ──
from app.db import live_rows as LR   # noqa: E402
db2 = TMP / "charges.db"
with sqlite3.connect(db2) as c:
    c.executescript(SCHEMA)
    for col, kind in (*LR._NEW, ("token", "INTEGER"), ("sl_price", "REAL"), ("tp_price", "REAL"), ("created_at", "INTEGER")):
        c.execute(f"ALTER TABLE trades ADD COLUMN {col} {kind}")
    for rid, sym, ch in (("s1", "SENSEX2710785000CE", None), ("s2", "SENSEX2710785000CE", 77.77), ("n1", "NIFTY2710526200CE", None)):
        c.execute("INSERT INTO trades (trade_id, strategy_id, symbol, trade_direction, qty, lots, entry_price, exit_price, exit_reason, entry_time, exit_time, state, total_charges)"
                  " VALUES (?,'SNX_V1',?,'LONG',250,10,300,360,'TP',?,?,'CLOSED',?)", (rid, sym, ist("2027-01-07 10:00"), ist("2027-01-07 11:00"), ch))
use(db2)
got = {r["trade_id"]: (r["total_charges"], r["charges_est"], round(r["pnl_value"] - r["net_pnl"], 2)) for r in H.get_trade_history(from_ts=None, to_ts=None, strategy_id=None, day_by="exit")}
bse, nse = (round(CR._model_charges(False, 300, 360, 250, x)[0], 2) for x in ("SENSEX2710785000CE", "NIFTY2710526200CE"))
check("TC-EMF-0589 a real Sensex trade shows the charges stored with it, not an estimate; one without stored charges shows those of BSE, a NIFTY one those of NSE",
      bse != nse and got == {"s1": (bse, True, bse), "s2": (77.77, False, 77.77), "n1": (nse, True, nse)}, (got, bse, nse))

print(f"\n{'FAIL' if FAILS else 'OK'}: {len(FAILS)} failed")
sys.exit(1 if FAILS else 0)
