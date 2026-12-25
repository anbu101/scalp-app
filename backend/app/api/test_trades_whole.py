# backend/app/api/test_trades_whole.py
# ── UI_SAY_IT_20261225 ── (TD-356) TC-UITRD-0016…0019 · UI_TRADES_20261225 (TD-359) TC-UITRD-0030
# The win rate of Trades and Analytics counts whole trades. The pages group the legs in the browser
# (frontend/src/components/trades/groupTrades.js); the Statement groups them here (statement_routes._positions). This holds the
# two together: made-up books in a throw-away database, read through the REAL routes, grouped by node, counted day by day
# against the Statement. Without node the comparison is skipped and says so; the checks of the routes still run.
#   python3 scripts/run_suites.py backend/app/api/test_trades_whole.py
import json
import os
import random
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

import app.api.paper_trades_routes as P
import app.api.statement_routes as S
import app.api.trade_history_routes as H

FAILS = []
IST = timezone(timedelta(hours=5, minutes=30))
TMP = Path(tempfile.mkdtemp(prefix="trades_whole_"))
DB = TMP / "app.db"
MODULE = Path(__file__).resolve().parents[3] / "frontend" / "src" / "components" / "trades" / "groupTrades.js"


def check(name, cond, detail=""):
    print(f"  {'PASS' if cond else 'FAIL'}  {name}" + (f"  [{detail}]" if detail != "" and not cond else ""))
    if not cond:
        FAILS.append(name)


def ist(s):
    return int(datetime.strptime(s, "%Y-%m-%d %H:%M").replace(tzinfo=IST).timestamp())


PRIVATE = ("tma_trades", "tma2_trades", "vet_trades")
SCHEMA = """
CREATE TABLE trades (trade_id TEXT, strategy_id TEXT, slot TEXT, symbol TEXT, trade_direction TEXT, qty INTEGER, entry_price REAL,
  exit_price REAL, exit_reason TEXT, entry_time INTEGER, exit_time INTEGER, state TEXT, group_id TEXT, trade_class TEXT, sl_price REAL, tp_price REAL);
CREATE TABLE paper_trades (paper_trade_id TEXT, strategy_name TEXT, trade_mode TEXT, symbol TEXT, token INTEGER, side TEXT, trade_direction TEXT,
  entry_time INTEGER, entry_price REAL, candle_ts INTEGER, sl_price REAL, tp_price REAL, rr REAL, lots INTEGER, lot_size INTEGER, qty INTEGER,
  exit_time INTEGER, exit_price REAL, exit_reason TEXT, pnl_points REAL, pnl_value REAL, brokerage REAL, stt REAL, exchange_charges REAL,
  sebi_charges REAL, stamp_duty REAL, gst REAL, total_charges REAL, net_pnl REAL, state TEXT, created_at INTEGER, group_id TEXT, trade_class TEXT);
CREATE TABLE scalp_v3_trades (v3_trade_id TEXT, strategy_name TEXT, paper INTEGER, hedge_symbol TEXT, hedge_side TEXT, hedge_qty INTEGER,
  hedge_entry_price REAL, hedge_sl REAL, hedge_gtt_id TEXT, entry_time INTEGER, exit_time INTEGER, exit_price REAL, exit_reason TEXT,
  realized_pnl REAL, state TEXT);
""" + "".join(f"""CREATE TABLE {t} (id INTEGER PRIMARY KEY, mode TEXT, status TEXT, group_id TEXT, direction TEXT, tradingsymbol TEXT,
  instrument_type TEXT, token INTEGER, qty INTEGER, entry_ts INTEGER, entry_price REAL, sl REAL, tp REAL, exit_ts INTEGER, exit_price REAL,
  exit_reason TEXT, pnl REAL, charges REAL, net_pnl REAL, sell_gtt_id TEXT);
""" for t in PRIVATE)
TABLE = {"TMA_V1": "tma_trades", "TMA_V2": "tma2_trades", "VET_V1": "vet_trades"}
SEQ = [0]


def conn():
    c = sqlite3.connect(DB)
    c.row_factory = sqlite3.Row
    return c


H.DB_PATH = DB
P.get_conn = conn


def fresh():
    with conn() as c:
        have = [r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")]
        if not have:
            c.executescript(SCHEMA)
        for t in have:
            c.execute(f"DELETE FROM {t}")


def leg(c, sid, book, gid, side, sym, qty, ent, ext, t_in, t_out, *, priced=True, **more):
    """One leg, written where the app writes it: `side` SHORT or LONG; ext/t_out None = still open."""
    SEQ[0] += 1
    n, closed = SEQ[0], t_out is not None
    ext = ext if closed and priced else None
    pnl = None if ext is None else round((ent - ext if side == "SHORT" else ext - ent) * qty, 2)
    if sid in TABLE:
        c.execute(f"INSERT INTO {TABLE[sid]} (id,mode,status,group_id,direction,tradingsymbol,instrument_type,qty,entry_ts,entry_price,exit_ts,exit_price,"
                  "exit_reason,pnl,charges,net_pnl) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                  (n, book, "OPEN" if not closed else "CLOSED" if priced else "STALE", gid, {"SHORT": "SELL", "LONG": "BUY"}[side], sym, sym[-2:], qty, t_in, ent,
                   t_out if priced else None, ext, "XOVER" if closed else None, pnl, None if pnl is None else 60.0, None if pnl is None else pnl - 60))
    elif sid == "SCALP_V3":
        c.execute("INSERT INTO scalp_v3_trades VALUES (?,?,?,?,?,?,?,?,NULL,?,?,?,?,?,?)",
                  (f"v3_{n}", sid, int(book == "PAPER"), sym, sym[-2:], qty, ent, ent - 9, t_in, t_out, ext, "SL" if closed else None, pnl, "CLOSED" if closed else "OPEN"))
    elif book == "PAPER" or sid in ("ORB_V1", "EMC_V1", "BRK_V1"):          # these three keep their LIVE rows here too
        ch = None if pnl is None else more.get("charges", 55.0)
        c.execute("INSERT INTO paper_trades (paper_trade_id,strategy_name,trade_mode,symbol,side,trade_direction,entry_time,entry_price,sl_price,tp_price,lots,lot_size,"
                  "qty,exit_time,exit_price,exit_reason,pnl_value,total_charges,net_pnl,state,group_id,trade_class) VALUES (?,?,?,?,?,?,?,?,?,?,?,65,?,?,?,?,?,?,?,?,?,?)",
                  (f"p{n}", sid, book, sym, sym[-2:], side, t_in, ent, more.get("sl", 0), more.get("tp", 0), qty // 65, qty, t_out, ext, "EOD" if closed else None, pnl, ch,
                   None if pnl is None else pnl - ch, "CLOSED" if closed else "OPEN", gid, more.get("cls")))
    else:
        c.execute("INSERT INTO trades VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,0,0)",
                  (f"t{n}", sid, "x", sym, side, qty, ent, ext, "EOD" if closed else None, t_in, t_out, "CLOSED" if closed else "PROTECTED", gid, more.get("cls")))


# ── the groups travel with the rows (TC-UITRD-0016) ──
fresh()
D = "2026-12-22 "
with conn() as cn:
    for s, table in TABLE.items():
        for bk in ("PAPER", "LIVE"):
            leg(cn, s, bk, f"{s}-{bk}", "SHORT", "NIFTY26D2925500PE", 65, 100.0, 60.0, ist(D + "10:05"), ist(D + "14:40"))
            leg(cn, s, bk, f"{s}-{bk}", "LONG", "NIFTY26D2924500PE", 65, 9.0, 5.0, ist(D + "10:05"), None)
paper = P.get_paper_trades()
keys = {r["paper_trade_id"].split(":")[0]: set() for r in paper["open"] + paper["closed"]}
for r in paper["open"] + paper["closed"]:
    keys[r["paper_trade_id"].split(":")[0]].add(r.get("group_id"))
check("TC-UITRD-0016 /paper_trades sends the group of the rows of tma, tma2 and vet, open and closed",
      keys == {t: {f"{s}-PAPER"} for s, t in TABLE.items()} and len(paper["open"]) == 3, keys)
live = H.get_trade_history(from_ts=None, to_ts=None, strategy_id=None, day_by="exit")
check("TC-UITRD-0016 so does /trades/history", Counter((r["strategy_id"], r.get("group_id")) for r in live) == {(s, f"{s}-LIVE"): 2 for s in TABLE}, live)

# ── the LIVE rows that Outrider, Ember and Breaker keep in the paper table (TC-UITRD-0019) ── the Trades page leaves them out;
# they must be marked for that, and Analytics must have every one of them, open or closed, with its charges.
fresh()
with conn() as cn:
    for s in ("ORB_V1", "EMC_V1", "BRK_V1"):
        leg(cn, s, "PAPER", s[:3], "LONG", "NIFTY26D2926000CE", 65, 100.0, 140.0, ist(D + "10:01"), ist(D + "10:40"))
        leg(cn, s, "LIVE", s[:3], "LONG", "NIFTY26D2926100CE", 130, 100.0, 90.0, ist(D + "11:01"), ist(D + "11:40"))
        leg(cn, s, "LIVE", s[:3], "LONG", "NIFTY26D2926200CE", 130, 100.0, None, ist(D + "12:01"), None)
paper = P.get_paper_trades()
rows = paper["open"] + paper["closed"]
check("TC-UITRD-0019 /paper_trades marks the live rows of Outrider, Ember and Breaker, open and closed: the page can leave them out",
      Counter((r["strategy_name"], r["trade_mode"], r["state"]) for r in rows) == {(s, m, st): 1 for s in ("ORB_V1", "EMC_V1", "BRK_V1") for m, st in (("PAPER", "CLOSED"), ("LIVE", "CLOSED"), ("LIVE", "OPEN"))},
      [(r["strategy_name"], r["trade_mode"], r["state"]) for r in rows])
live = H.get_trade_history(from_ts=ist(D + "00:00"), to_ts=None, strategy_id=None, day_by="exit")
by = {(r["strategy_id"], r["state"] == "CLOSED"): r for r in live}
check("TC-UITRD-0019 Analytics has each of them once and none of the paper rows: the closed one with its charges, the open one still open",
      len(live) == 6 and set(by) == {(s, c) for s in ("ORB_V1", "EMC_V1", "BRK_V1") for c in (True, False)} and {r["symbol"] for r in live} == {"NIFTY26D2926100CE", "NIFTY26D2926200CE"}
      and all(r["pnl_value"] == -1300 and r["total_charges"] > 0 and r["net_pnl"] == round(-1300 - r["total_charges"], 2) for (_s, c), r in by.items() if c)
      and all(r["exit_time"] is None and r["in_range"] for (_s, c), r in by.items() if not c), live)

# ── UI_TRADES_20261225 ── (TD-359) Analytics "Open now": what is open is open whatever day it was entered (TC-UITRD-0030)
fresh()
OLD, YDAY = "2026-12-18 ", "2026-12-21 "
with conn() as cn:
    leg(cn, "IC_V2", "LIVE", "carried", "SHORT", "NIFTY26D2926300CE", 65, 100.0, 40.0, ist(OLD + "09:20"), ist(YDAY + "10:00"), cls="L1")   # its call side closed yesterday
    leg(cn, "IC_V2", "LIVE", "carried", "SHORT", "NIFTY26D2925500PE", 65, 100.0, None, ist(OLD + "09:20"), None, cls="L2")
    leg(cn, "TMA_V2", "LIVE", "spread", "SHORT", "NIFTY26D2925000PE", 65, 100.0, None, ist(OLD + "10:20"), None)
    leg(cn, "EMC_V1", "LIVE", "EMC", "LONG", "NIFTY26D2926200CE", 65, 100.0, None, ist(YDAY + "12:01"), None)
    leg(cn, "VET_V1", "LIVE", "gone", "SHORT", "NIFTY26D2924900PE", 65, 100.0, 80.0, ist(OLD + "11:00"), ist(OLD + "12:00"), priced=False)   # closed without a price (no exit time): not open
    leg(cn, "HA_V1", "LIVE", None, "LONG", "NIFTY26D2926100CE", 65, 50.0, 60.0, ist(D + "10:00"), ist(D + "10:30"))
    leg(cn, "HA_V1", "LIVE", None, "LONG", "NIFTY26D2926100CE", 65, 50.0, 60.0, ist(OLD + "10:00"), ist(OLD + "10:30"))


def today(**k):
    return sorted((r["strategy_id"], r["symbol"][-7:], r["state"] == "CLOSED", r["in_range"]) for r in
                  H.get_trade_history(from_ts=ist(D + "00:00"), to_ts=None, strategy_id=k.pop("sid", None), day_by="exit", **k))


mine = [("HA_V1", "26100CE", True, True)]
check("TC-UITRD-0030 /trades/history as before when nothing is asked: an open trade of an earlier day does not come with today", today() == mine, today())
want = sorted(mine + [("IC_V2", "26300CE", True, False), ("IC_V2", "25500PE", False, False), ("TMA_V2", "25000PE", False, False), ("EMC_V1", "26200CE", False, False)])
check("TC-UITRD-0030 with open_now every open trade comes, whole, and the leg it closed yesterday is still marked as outside the days asked for",
      "open_now" in H.get_trade_history.__code__.co_varnames and today(open_now=True) == want, today(open_now=True) if "open_now" in H.get_trade_history.__code__.co_varnames else "no such option")
check("TC-UITRD-0030 open_now asks for the chosen strategies only", "open_now" in H.get_trade_history.__code__.co_varnames
      and today(open_now=True, sid="TMA_V2") == [("TMA_V2", "25000PE", False, False)])

# ── the same count as the Statement (TC-UITRD-0017, 0018) ──
NODE = shutil.which("node") or next((n for n in ("/usr/local/bin/node", "/opt/homebrew/bin/node") if os.path.exists(n)), None)
DRIVER = """
import { readFileSync } from "node:fs";
const G = await import(`data:text/javascript;base64,${readFileSync(process.argv[2]).toString("base64")}`);
const out = JSON.parse(readFileSync(0, "utf8")).map(({ rows, book, from, to }) => {
  const s = G.tradeStats(G.groupTrades(rows, { book, from, to }));
  return [s.closed, s.won + s.lost, s.legs];
});
console.log(JSON.stringify(out));
"""


def counted(cases):
    f = TMP / "driver.mjs"
    f.write_text(DRIVER, encoding="utf-8")
    r = subprocess.run([NODE, str(f), str(MODULE)], input=json.dumps(cases), capture_output=True, text=True, timeout=120)
    if r.returncode:
        raise SystemExit(r.stderr[-2000:])
    return json.loads(r.stdout)


def cases_of(days):
    """(what the page would ask and get, what the Statement says) for every day, for the whole stretch and for all time, both books."""
    asked, want = [], []
    got = P.get_paper_trades()
    every = got["open"] + got["closed"]
    for bk in ("LIVE", "PAPER"):
        legs, _none = S._legs(bk)
        done = Counter(d for d, _sid in S._positions(legs))
        spans = [(ist(d + " 00:00"), ist(d + " 00:00") + 86400, [d]) for d in days]
        spans += [(ist(days[1] + " 00:00"), None, days[1:]), (None, None, None)]
        for a, b, of in spans:
            rows = every if bk == "PAPER" else H.get_trade_history(from_ts=a, to_ts=b, strategy_id=None, day_by="exit")
            asked.append({"rows": rows, "book": bk, "from": a, "to": b})
            want.append(sum(n for d, n in done.items() if of is None or d.isoformat() in of or (b is None and of is not None and d.isoformat() >= of[0])))
    return asked, want


if not NODE or not MODULE.exists():
    print("  skip TC-UITRD-0017, 0018 (" + ("node is not installed" if not NODE else "the frontend is not beside this copy") + ")")
else:
    fresh()
    d1, d2, d3 = "2026-12-21", "2026-12-22", "2026-12-23"
    with conn() as cn:
        for bk in ("LIVE", "PAPER"):
            for k, (side, sym, ent) in enumerate((("SHORT", "NIFTY26D2926300CE", 142.0), ("SHORT", "NIFTY26D2925700PE", 128.0), ("LONG", "NIFTY26D2926800CE", 12.0), ("LONG", "NIFTY26D2925200PE", 11.0))):
                leg(cn, "IC_V2", bk, f"A{bk}", side, sym, 650, ent, ent / 2, ist(d1 + " 09:20"), ist((d2 if k == 0 else d3) + " 11:00"), cls=f"L{k + 1}")   # closed over two days
                leg(cn, "IC_V2", bk, f"B{bk}", side, sym, 650, ent, ent / 2, ist(d2 + " 09:20"), None if k else ist(d2 + " 12:00"), cls=f"L{k + 1}")   # three legs still open
                for day in (d1, d2):                                                       # Tigris: LIVE legs share one group for days
                    leg(cn, "TSG_V1", bk, "TSG_V1_2026-12-21" if bk == "LIVE" else None, side, sym, 650, ent, ent / 3, ist(day + " 09:16") + k, ist(day + " 15:10"), cls=f"L{k + 1}")
            leg(cn, "TMA_V2", bk, "T1", "SHORT", "NIFTY26D2925500PE", 65, 100.0, 60.0, ist(d1 + " 10:05"), ist(d2 + " 14:40"))
            leg(cn, "TMA_V2", bk, "T1", "LONG", "NIFTY26D2924500PE", 65, 9.0, 5.0, ist(d1 + " 10:05"), ist(d2 + " 14:40"))
            leg(cn, "VET_V1", bk, "V1", "SHORT", "NIFTY26D2925500PE", 65, 100.0, 60.0, ist(d1 + " 10:05"), ist(d1 + " 14:40"))
            leg(cn, "VET_V1", bk, "V2", "SHORT", "NIFTY26D2925500PE", 65, 100.0, None, ist(d1 + " 10:07"), ist(d1 + " 14:40"), priced=False)     # closed without a price
            for h in (10, 11):                                                              # one word as group on every row
                leg(cn, "ORB_V1", bk, "ORB", "LONG", "NIFTY26D2926000CE", 130, 100.0, 140.0, ist(d2 + f" {h}:01"), ist(d2 + f" {h}:40"))
            leg(cn, "SCALP_V3", bk, None, "LONG", "NIFTY26D2926000CE", 65, 100.0, 112.0, ist(d3 + " 12:00"), ist(d3 + " 12:30"))
    asked, want = cases_of([d1, d2, d3])
    got = counted(asked)
    check("TC-UITRD-0017 day by day both pages count the trades the Statement counts: carried, partly closed, Tigris, no price",
          [g[0] for g in got] == want and want[:3] == [2, 4, 2], (want, got))
    check("TC-UITRD-0017 every counted trade is won or lost, and its legs are counted beside it", all(g[1] <= g[0] <= g[2] for g in got) and got[4][2] > 2 * got[4][0], got)

    R, bad, trades = random.Random(20261225), 0, 0
    SIDS = ["IC_V1", "IC_V2", "IC_V4", "TMA_V1", "TMA_V2", "VET_V1", "TSG_V1", "TSG_V2", "ORB_V1", "EMC_V1", "BRK_V1", "SCALP_V1", "SCALP_V3", "BB_V1", "HA_V1", "PST_SELL"]
    asked, want, days = [], [], [f"2026-12-{d:02d}" for d in range(14, 20)]
    for _ in range(40):
        fresh()
        with conn() as cn:
            for _ in range(R.randint(4, 26)):
                s, bk, t0 = R.choice(SIDS), R.choice(("LIVE", "PAPER")), ist(R.choice(days) + " 09:16") + R.randint(0, 20000)
                many = s[:2] in ("IC", "TM", "VE", "TS")
                gid = None if R.random() < .3 else f"G{R.randint(0, 9)}" if many else s[:3]
                for _k in range(R.choice((1, 2, 4, 5, 8)) if many else 1):
                    t_in = t0 + R.choice((0, 0, 0, 5, 300, 599, 600, 601, 4000, 90000))
                    t_out = t_in + R.choice((60, 3000, 90000, 180000)) if R.random() < .85 else None
                    leg(cn, s, bk, gid, R.choice(("SHORT", "LONG")), f"NIFTY26D29{R.randrange(24000, 27000, 50)}{R.choice(('CE', 'PE'))}", 65, R.randint(10, 300), R.randint(1, 300), t_in, t_out,
                        priced=R.random() < .97)
        a, w = cases_of(days)
        asked, want = asked + a, want + w
    got = counted(asked)
    off = [(asked[i]["book"], want[i], g[0]) for i, g in enumerate(got) if g[0] != want[i]]
    check(f"TC-UITRD-0018 forty random books, {len(want)} periods, {sum(want)} counts: the pages and the Statement never differ", not off and sum(want) > 500, off[:5])

shutil.rmtree(TMP, ignore_errors=True)
print(f"\n{'FAIL' if FAILS else 'OK'}: {len(FAILS)} failed")
sys.exit(1 if FAILS else 0)
