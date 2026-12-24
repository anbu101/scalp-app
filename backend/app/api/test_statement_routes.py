# backend/app/api/test_statement_routes.py
# ── STATEMENT_20261224 ── (TD-345) TC-STMT-0020…0038: the monthly statement and return on capital (Analytics → Statement).
# A small database worked out by hand; the routes are called directly.
#   cd backend && PYTHONPATH=$PWD python3 app/api/test_statement_routes.py
import csv
import io
import json
import os
import re
import sqlite3
import sys
import tempfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from fastapi import HTTPException

import app.api.closed_recent_routes as CR
import app.api.paper_trades_routes as P
import app.api.trade_history_routes as H
import app.api.statement_routes as S

FAILS = []
IST = timezone(timedelta(hours=5, minutes=30))


def check(name, cond, detail=""):
    print(f"  {'PASS' if cond else 'FAIL'}  {name}" + (f"  [{detail}]" if detail != "" and not cond else ""))
    if not cond:
        FAILS.append(name)


def ist(s):
    return int(datetime.strptime(s, "%Y-%m-%d %H:%M").replace(tzinfo=IST).timestamp())


def refused(fn, code=400):
    try:
        fn()
    except HTTPException as e:
        return e.status_code == code and e.detail
    return False


TMP = Path(tempfile.mkdtemp(prefix="statement_"))
DB = TMP / "app.db"
SCHEMA = """
CREATE TABLE trades (trade_id TEXT, strategy_id TEXT, slot TEXT, symbol TEXT, trade_direction TEXT, qty INTEGER,
  entry_price REAL, exit_price REAL, exit_reason TEXT, entry_time INTEGER, exit_time INTEGER, state TEXT,
  group_id TEXT, trade_class TEXT);
CREATE TABLE paper_trades (paper_trade_id TEXT, strategy_name TEXT, trade_mode TEXT, symbol TEXT, token INTEGER, side TEXT,
  trade_direction TEXT, entry_time INTEGER, entry_price REAL, candle_ts INTEGER, sl_price REAL, tp_price REAL, rr REAL,
  lots INTEGER, lot_size INTEGER, qty INTEGER, exit_time INTEGER, exit_price REAL, exit_reason TEXT, pnl_points REAL,
  pnl_value REAL, brokerage REAL, stt REAL, exchange_charges REAL, sebi_charges REAL, stamp_duty REAL, gst REAL,
  total_charges REAL, net_pnl REAL, state TEXT, created_at INTEGER, group_id TEXT, trade_class TEXT);
CREATE TABLE vet_trades (id INTEGER PRIMARY KEY, mode TEXT, status TEXT, group_id TEXT, direction TEXT,
  tradingsymbol TEXT, instrument_type TEXT, token INTEGER, qty INTEGER, entry_ts INTEGER, entry_price REAL, sl REAL,
  tp REAL, exit_ts INTEGER, exit_price REAL, exit_reason TEXT, pnl REAL, charges REAL, net_pnl REAL, sell_gtt_id TEXT);
CREATE TABLE tma2_trades (id INTEGER PRIMARY KEY, mode TEXT, status TEXT, group_id TEXT, direction TEXT,
  tradingsymbol TEXT, instrument_type TEXT, token INTEGER, qty INTEGER, entry_ts INTEGER, entry_price REAL, sl REAL,
  tp REAL, exit_ts INTEGER, exit_price REAL, exit_reason TEXT, pnl REAL, charges REAL, net_pnl REAL, sell_gtt_id TEXT);
CREATE TABLE tma_trades (id INTEGER PRIMARY KEY, mode TEXT, status TEXT, group_id TEXT, direction TEXT,
  tradingsymbol TEXT, instrument_type TEXT, token INTEGER, qty INTEGER, entry_ts INTEGER, entry_price REAL, sl REAL,
  tp REAL, exit_ts INTEGER, exit_price REAL, exit_reason TEXT, pnl REAL, charges REAL, net_pnl REAL, sell_gtt_id TEXT);
CREATE TABLE scalp_v3_trades (v3_trade_id TEXT, strategy_name TEXT, paper INTEGER, hedge_symbol TEXT, hedge_side TEXT,
  hedge_qty INTEGER, hedge_entry_price REAL, hedge_sl REAL, hedge_gtt_id TEXT, entry_time INTEGER, exit_time INTEGER,
  exit_price REAL, exit_reason TEXT, realized_pnl REAL, state TEXT);
"""


def generic(c, rid, sid, mode, pnl, ch, ent, ext, state="CLOSED", gid=None):
    c.execute("INSERT INTO paper_trades (paper_trade_id,strategy_name,trade_mode,symbol,trade_direction,qty,entry_price,"
              "exit_price,exit_reason,entry_time,exit_time,state,pnl_value,total_charges,net_pnl,group_id)"
              " VALUES (?,?,?,'NIFTY26D0126200PE','LONG',100,100,?,'SECRET_REASON',?,?,?,?,?,?,?)",
              (rid, sid, mode, None if pnl is None else 100 + pnl / 100, ist(ent), ist(ext) if ext else None, state, pnl, ch,
               None if pnl is None else pnl - ch, gid))


def private(c, table, rid, mode, gid, side, pnl, ch, ent, ext):
    px = None if pnl is None else (100 - pnl / 100 if side in ("SELL", "SHORT") else 100 + pnl / 100)
    c.execute(f"INSERT INTO {table} VALUES (?,?,?,?,?,'NIFTY26D0825500PE','PE',1,100,?,100,NULL,NULL,?,?,'SECRET_REASON',?,?,?,NULL)",
              (rid, mode, "CLOSED" if ext else "OPEN", gid, side, ist(ent), ist(ext) if ext else None, px, pnl, ch,
               None if pnl is None else pnl - ch))


with sqlite3.connect(DB) as c:
    c.executescript(SCHEMA)
    # LIVE, December 2026: nets 950 · −3,100 · +180 · +4,850 · +440
    private(c, "tma_trades", 1, "LIVE", "S1", "BUY", 1000, 50, "2026-12-01 09:31", "2026-12-01 09:50")
    private(c, "vet_trades", 1, "LIVE", "G1", "SHORT", -3000, 100, "2026-11-30 13:00", "2026-12-02 09:20")
    private(c, "vet_trades", 2, "LIVE", "G1", "LONG", 200, 20, "2026-11-30 13:00", "2026-12-03 09:20")
    private(c, "tma2_trades", 1, "LIVE", "G2", "SELL", 5000, 150, "2026-12-03 10:00", "2026-12-04 11:00")
    private(c, "tma2_trades", 2, "LIVE", "G2", "BUY", None, None, "2026-12-03 10:00", None)
    private(c, "tma_trades", 2, "LIVE", "S2", "BUY", 500, 60, "2026-12-07 09:31", "2026-12-07 09:50")
    private(c, "vet_trades", 3, "LIVE", "G9", "SHORT", None, None, "2026-12-08 13:00", "2026-12-08 14:00")   # closed, no price
    # LIVE, other months and financial years
    private(c, "tma_trades", 3, "LIVE", "S3", "BUY", 700, 30, "2026-11-30 09:31", "2026-11-30 09:50")
    private(c, "tma_trades", 4, "LIVE", "S4", "BUY", 2000, 80, "2026-04-01 09:31", "2026-04-01 09:50")
    private(c, "tma_trades", 5, "LIVE", "S5", "BUY", -900, 40, "2026-03-31 09:31", "2026-03-31 09:50")
    c.execute("INSERT INTO trades VALUES ('b1','BB_V1','CE','NIFTY25JUN25000CE','LONG',75,100,110,'SECRET_REASON',?,?,'SL_HIT',NULL,NULL)",
              (ist("2025-06-10 10:00"), ist("2025-06-10 11:00")))
    # PAPER, December 2026: one Tigris strangle (no group kept), two Timberwolf spreads five minutes apart, one Scenic leg
    for i in range(4):
        generic(c, f"t{i}", "TSG_V1", "PAPER", 100, 10, f"2026-12-10 09:1{6 + i // 2}", "2026-12-10 15:20")
    for i, (g, t) in enumerate((("P1", "10:00"), ("P1", "10:00"), ("P2", "10:05"), ("P2", "10:05"))):
        private(c, "tma2_trades", 10 + i, "PAPER", g, "SELL" if i % 2 == 0 else "BUY", 50, 5, f"2026-12-11 {t}", "2026-12-11 12:00")
    c.execute("INSERT INTO scalp_v3_trades VALUES ('s1','SCALP_V3',1,'NIFTY26D1526000PE','PE',65,100,90,'g',?,?,110,'SECRET_REASON',650,'CLOSED')",
              (ist("2026-12-14 10:00"), ist("2026-12-14 11:00")))
    generic(c, "k1", "BB_V1", "PAPER", None, None, "2026-12-14 10:00", None, state="SKIPPED")

conn = sqlite3.connect(DB)
conn.row_factory = sqlite3.Row
P.get_conn = lambda: conn
H.DB_PATH = DB
S.CAPITAL_FILE = TMP / "state" / "statement_capital.json"
S._today = lambda: date(2026, 12, 24)

live = S.get_statement(month="2026-12", book="LIVE")
s = live["summary"]

# ── TC-STMT-0020: the month, worked out by hand ──
check("TC-STMT-0020 gross, charges and net of the month", (s["gross"], s["charges"], s["net"]) == (3700, 380, 3320), s)
check("TC-STMT-0020 trading days, positions closed, winning days", (s["trading_days"], s["positions"], s["winning_days"]) == (5, 3, 4), s)
check("TC-STMT-0020 best and worst day", (s["best"]["day"], s["best"]["net"], s["worst"]["day"], s["worst"]["net"])
      == ("2026-12-04", 4850, "2026-12-02", -3100), (s["best"], s["worst"]))
check("TC-STMT-0020 the largest fall runs from the highest daily close to the lowest after it",
      (s["fall"], s["fall_from"], s["fall_to"]) == (3100, "2026-12-01", "2026-12-02"), s)
check("TC-STMT-0020 the table per day, with the running net", [(d["day"][-2:], d["net"], d["run"]) for d in live["days"]]
      == [("01", 950, 950), ("02", -3100, -2150), ("03", 180, -1970), ("04", 4850, 2880), ("07", 440, 3320)], live["days"])
check("TC-STMT-0020 booked charges are not marked as estimated", s["est"] is False and not any(d["est"] for d in live["days"]))

# ── TC-STMT-0021: a month that only falls ──
mar = S.get_statement(month="2026-03", book="LIVE")["summary"]
check("TC-STMT-0021 a loss on the first day is a fall from the start of the month",
      (mar["fall"], mar["fall_from"], mar["fall_to"], mar["winning_days"]) == (940, None, "2026-03-31", 0), mar)

# ── TC-STMT-0022: positions ──
strat = {x["name"]: x for x in live["strategies"]}
check("TC-STMT-0022 a position closed over two days is one, on the day its last leg closed; with a leg still open it is none, "
      "and its closed leg still counts in rupees",
      strat["Velvet"]["positions"] == 1 and strat["Velvet"]["net"] == -2920 and strat["Timberwolf"]["positions"] == 0
      and strat["Timberwolf"]["net"] == 4850 and [d["positions"] for d in live["days"]] == [1, 0, 1, 0, 1], (strat, live["days"]))
check("TC-STMT-0022 the strategies add up to the month", round(sum(x["net"] for x in live["strategies"]), 2) == s["net"]
      and sum(x["positions"] for x in live["strategies"]) == s["positions"])
check("TC-STMT-0022 the days add up to the month", round(sum(x["net"] for x in live["days"]), 2) == s["net"]
      and sum(x["positions"] for x in live["days"]) == s["positions"])

# ── TC-STMT-0023: LIVE and PAPER never together ──
paper = S.get_statement(month="2026-12", book="PAPER")
ps = {x["name"]: x for x in paper["strategies"]}
check("TC-STMT-0023 the paper statement holds paper trades only",
      set(ps) == {"Tigris", "Timberwolf", "Scenic"} and paper["summary"]["gross"] == 400 + 200 + 650, (set(ps), paper["summary"]))
check("TC-STMT-0023 four Tigris legs entered together are one position; two Timberwolf spreads five minutes apart are two",
      ps["Tigris"]["positions"] == 1 and ps["Timberwolf"]["positions"] == 2 and ps["Scenic"]["positions"] == 1, ps)

# ── TC-STMT-0024: charges that are worked out are marked ──
check("TC-STMT-0024 charges the app did not book are worked out and marked as estimated, on every line they touch",
      ps["Scenic"]["est"] and ps["Scenic"]["charges"] > 0 and not ps["Tigris"]["est"] and paper["summary"]["est"]
      and [d["est"] for d in paper["days"]] == [False, False, True], (ps, paper["days"]))
check("TC-STMT-0024 a closed trade with no price is left out and counted, not guessed", live["unpriced"] == 1 and paper["unpriced"] == 0,
      (live["unpriced"], paper["unpriced"]))
check("TC-STMT-0024 only on the statement of its own financial year, and the CSV says it too",
      S.get_statement(month="2026-03", book="LIVE")["unpriced"] == 0
      and "with no exit price,1" in S.get_statement_csv(month="2026-12", book="LIVE").body.decode()
      and "Left out" not in S.get_statement_csv(month="2026-03", book="LIVE").body.decode(), S.get_statement(month="2026-03", book="LIVE")["unpriced"])

with sqlite3.connect(DB) as c:           # booked with its profit but no exit price: nothing to work the charges out from
    c.execute("INSERT INTO tma_trades VALUES (90,'LIVE','CLOSED','S90','BUY','X','PE',1,100,?,100,NULL,NULL,?,NULL,'X',500,NULL,NULL,NULL)",
              (ist("2026-06-10 10:00"), ist("2026-06-10 11:00")))
jun = S.get_statement(month="2026-06", book="LIVE")["summary"]
with sqlite3.connect(DB) as c:
    c.execute("DELETE FROM tma_trades WHERE id=90")
check("TC-STMT-0024 where the charges cannot be worked out the profit still counts and the line is marked", (jun["gross"], jun["charges"], jun["est"]) == (500, 0, True), jun)

# ── TC-STMT-0025: no capital yet ──
check("TC-STMT-0025 with no capital the rupees show and the return says what to do",
      s["ret"] is None and s["capital"] is None and s["capital_note"] == "Add your capital to see this", s)

# ── TC-STMT-0026: capital in force on the month's first trading day ──
S.add_capital({"from": "2026-04-01", "amount": 400000})
S.add_capital({"from": "2026-12-02", "amount": 900000})
r1 = S.get_statement(month="2026-12", book="LIVE")["summary"]
S.add_capital({"from": "2026-12-01", "amount": 500000})
got = S.get_statement(month="2026-12", book="LIVE")
r2 = got["summary"]
check("TC-STMT-0026 a change after the first trading day waits for the next month", (r1["capital"], r1["ret"]) == (400000, 0.83), r1)
check("TC-STMT-0026 a change on the first trading day counts for the month", (r2["capital"], r2["ret"], r2["capital_day"])
      == (500000, 0.66, "2026-12-01"), r2)
check("TC-STMT-0026 the first trading day skips weekends and holidays",
      S._first_trading_day("2026-08") == date(2026, 8, 3) and S._first_trading_day("2026-05") == date(2026, 5, 4)
      and S._first_trading_day("2026-12") == date(2026, 12, 1))
before = S.get_statement(month="2026-03", book="LIVE")["summary"]
check("TC-STMT-0026 a month before the first capital has no return, and says from when there is one",
      before["ret"] is None and "1 Apr 2026" in before["capital_note"], before)

# ── TC-STMT-0036: a month that starts on a weekend: 1 August 2026 is a Saturday, trading starts on Monday the 3rd ──
S.add_capital({"from": "2026-08-03", "amount": 450000})
aug = S.get_statement(month="2026-08", book="LIVE")["summary"]
S.remove_capital(day="2026-08-03")
check("TC-STMT-0036 capital from Monday the 3rd counts for August, whose 1st was a Saturday", (aug["capital"], aug["capital_day"]) == (450000, "2026-08-03"), aug)

# ── TC-STMT-0037: months end at midnight IST, not UTC ──
with sqlite3.connect(DB) as c:
    c.execute("INSERT INTO trades VALUES ('e1','BB_V1','CE','NIFTY25JUN25000CE','LONG',75,100,110,'X',?,?,'CLOSED',NULL,NULL)", (ist("2025-07-31 15:00"), ist("2025-08-01 00:10")))
    c.execute("INSERT INTO trades VALUES ('e2','BB_V1','CE','NIFTY25JUN25000CE','LONG',75,100,120,'X',?,?,'CLOSED',NULL,NULL)", (ist("2025-07-31 15:00"), ist("2025-07-31 23:59")))
edge = {m: [(d["day"], d["gross"]) for d in S.get_statement(month=m, book="LIVE")["days"]] for m in ("2025-07", "2025-08")}
with sqlite3.connect(DB) as c:
    c.execute("DELETE FROM trades WHERE trade_id IN ('e1','e2')")
check("TC-STMT-0037 ten past midnight IST on the 1st is the new month, a minute to midnight the old one",
      edge == {"2025-07": [("2025-07-31", 1500)], "2025-08": [("2025-08-01", 750)]}, edge)

# ── TC-STMT-0038: one position each, with the group ids the engines really write. The option buyers put one word on every paper
# trade they ever make; Tigris puts the day on its LIVE legs, and keeps that day while the app runs on into the next ones ──
with sqlite3.connect(DB) as c:
    for i, (sid, gid, a, b) in enumerate((("ORB_V1", "ORB", "2026-10-05 09:31", "2026-10-05 09:50"), ("ORB_V1", "ORB", "2026-10-06 09:31", "2026-10-06 09:50"),
                                          ("ORB_V1", "ORB", "2026-10-07 09:31", "2026-10-07 09:50"), ("EMC_V1", "EMC", "2026-10-06 10:00", "2026-10-06 10:05"),
                                          ("EMC_V1", "EMC", "2026-10-06 10:06", "2026-10-06 10:30"), ("BRK_V1", "BRK", "2026-10-06 11:00", "2026-10-06 11:30"),
                                          ("BRK_V1", "BRK·S2", "2026-10-06 11:01", "2026-10-06 11:30"))):
        generic(c, f"g{i}", sid, "PAPER", 100 if i else 10, 10, a, b, gid=gid)       # the first day ends at zero after charges
    generic(c, "g9", "EMC_V1", "PAPER", None, None, "2026-10-07 10:00", None, state="OPEN", gid="EMC")
    for i, (a, b) in enumerate((("2026-10-05 09:16", "2026-10-05 15:20"), ("2026-10-05 09:17", "2026-10-05 13:00"), ("2026-10-05 09:31", "2026-10-05 15:20"),
                                ("2026-10-06 09:16", "2026-10-06 15:20"), ("2026-10-06 09:17", "2026-10-06 15:20"))):
        c.execute("INSERT INTO trades VALUES (?,'TSG_V2',?,'NIFTY26O0626000CE','SHORT',65,100,90,'X',?,?,'CLOSED','TSG_V2_2026-10-05','L1')",
                  (f"v{i}", f"TSG_V2_L{i}", ist(a), ist(b)))
oct_ = {b: S.get_statement(month="2026-10", book=b) for b in ("LIVE", "PAPER")}
with sqlite3.connect(DB) as c:
    c.execute("DELETE FROM paper_trades WHERE paper_trade_id LIKE 'g%'")
    c.execute("DELETE FROM trades WHERE trade_id LIKE 'v%'")
each = {b: ({x["name"]: x["positions"] for x in o["strategies"]}, [(d["day"][-2:], d["positions"]) for d in o["days"]]) for b, o in oct_.items()}
check("TC-STMT-0038 every trade of Outrider, Ember and Breaker is a position of its own, on the day it closed, also while one is open",
      each["PAPER"] == ({"Outrider": 3, "Ember": 2, "Breaker": 2}, [("05", 1), ("06", 5), ("07", 1)]), each["PAPER"])
check("TC-STMT-0020 a day that ends at zero is a trading day, not a winning one",
      (oct_["PAPER"]["summary"]["trading_days"], oct_["PAPER"]["summary"]["winning_days"], oct_["PAPER"]["days"][0]["net"]) == (3, 2, 0), oct_["PAPER"]["summary"])
check("TC-STMT-0038 Tigris 2 LIVE: a basket and a later buy are two, and each day has its own, as the Dashboard counts them",
      each["LIVE"] == ({"Tigris 2": 3}, [("05", 2), ("06", 1)]), each["LIVE"])

# ── TC-STMT-0027: the financial year ──
y = got["year"]
yr = {m["month"]: m for m in y["rows"]}
check("TC-STMT-0027 April to March, twelve months", y["label"] == "April 2026 to March 2027"
      and [m["month"] for m in y["rows"]] == [f"2026-{m:02d}" for m in range(4, 13)] + ["2027-01", "2027-02", "2027-03"], y["rows"])
check("TC-STMT-0027 net and return per month", (yr["2026-04"]["net"], yr["2026-04"]["ret"], yr["2026-11"]["net"], yr["2026-11"]["ret"],
      yr["2026-12"]["net"], yr["2026-12"]["ret"]) == (1920, 0.48, 670, 0.17, 3320, 0.66), yr)
check("TC-STMT-0027 the year's total: the rupees added, the monthly returns added (not compounded)",
      y["total"]["net"] == 5910 and y["total"]["ret"] == 1.31 and y["total"]["positions"] == 5, y["total"])
prev = S.get_statement(month="2026-03", book="LIVE")["year"]
check("TC-STMT-0027 March belongs to the year before, and a year with a month without capital has no total return",
      prev["label"] == "April 2025 to March 2026" and prev["total"]["ret"] is None and prev["total"]["net"] < 0, prev["total"])
check("TC-STMT-0027 a month to come has no figures", yr["2027-01"]["future"] and yr["2027-01"]["ret"] is None and not yr["2026-12"]["future"] and yr["2026-05"]["net"] == 0)

# ── TC-STMT-0028: the list of months ──
ids = [m["id"] for m in got["months"]]
check("TC-STMT-0028 every month from the first closed trade to this one, newest first",
      ids[0] == "2026-12" and ids[-1] == "2025-06" and len(ids) == 19 and got["months"][0]["label"] == "December 2026", ids)
check("TC-STMT-0028 with no month asked: this month", S.get_statement(month=None, book="LIVE")["month"] == "2026-12")
check("TC-STMT-0028 a month that is not over is marked", got["running"] is True and S.get_statement(month="2026-11", book="LIVE")["running"] is False)

# ── TC-STMT-0029: what is typed as capital is checked ──
bad = [{}, {"from": "2026-13-01", "amount": 1}, {"from": "20260401", "amount": 5}, {"from": "2026-04-01"}, {"from": "2026-04-01", "amount": 0},
       {"from": "2026-04-01", "amount": -5}, {"from": "2026-04-01", "amount": True}, {"from": "2026-04-01", "amount": "5 lakh"},
       {"from": "2026-04-01", "amount": float("nan")}, {"from": "2026-04-01", "amount": float("inf")}, {"from": "2026-04-01", "amount": 1e13}, {"from": "2026-04-01", "amount": 10 ** 400},
       {"from": "1999-04-01", "amount": 5}, {"from": "2031-04-01", "amount": 5}, {"from": ["2026-04-01"], "amount": 5}]
was = S.CAPITAL_FILE.read_text()
missed = []
for b in bad:
    try:
        missed += [] if refused(lambda: S.add_capital(b)) else [b]
    except Exception as e:
        missed.append((str(b)[:40], repr(e)))
check("TC-STMT-0029 a wrong date or amount is refused with a reason and nothing is saved", not missed and S.CAPITAL_FILE.read_text() == was, missed)
S.add_capital({"from": "2026-12-01", "amount": 600000.25})
ent = S.get_statement(month="2026-12", book="LIVE")["capital"]
check("TC-STMT-0029 the same date replaces its entry; newest first",
      [(e["from"], e["amount"]) for e in ent] == [("2026-12-02", 900000), ("2026-12-01", 600000.25), ("2026-04-01", 400000)], ent)
S.remove_capital(day="2026-12-02")
check("TC-STMT-0029 an entry can be removed; one that is not there is refused",
      len(S._capital()[0]) == 2 and refused(lambda: S.remove_capital(day="2026-12-02"), 404))
check("TC-STMT-0029 the file is written whole: nothing left beside it", os.listdir(S.CAPITAL_FILE.parent) == ["statement_capital.json"],
      os.listdir(S.CAPITAL_FILE.parent))
keep = S.CAPITAL_FILE.read_text()
S._write_json(S.CAPITAL_FILE, {"entries": [{"from": str(date(2020, 1, 1) + timedelta(days=i)), "amount": 1} for i in range(S.MAX_ENTRIES)]})
check("TC-STMT-0029 no more than 200 entries", bool(refused(lambda: S.add_capital({"from": "2026-12-03", "amount": 5}))) and len(S._capital()[0]) == 200, len(S._capital()[0]))
S.CAPITAL_FILE.write_text(keep)

# ── TC-STMT-0030: a damaged capital file ──
good = S.CAPITAL_FILE.read_text()
for broken in ("\udcff\udcfe\udc81 not text", "{not json", "[]", '{"entries": 5}', '{"entries": [{"from": "x", "amount": 5}, 7, {"from": "2026-04-01", "amount": "a"}]}'):
    S.CAPITAL_FILE.write_bytes(broken.encode("utf-8", "surrogateescape"))
    try:
        d = S.get_statement(month="2026-12", book="LIVE")
    except Exception as e:
        check(f"TC-STMT-0030 {broken.encode('utf-8', 'surrogateescape')[:20]}", False, repr(e))
        continue
    if d["summary"]["net"] != 3320 or d["summary"]["ret"] is not None or not d["capital_error"]:
        check(f"TC-STMT-0030 {broken[:20]}", False, d["summary"])
check("TC-STMT-0030 a damaged capital file: the rupees still show and the page says the capital could not be read", not [f for f in FAILS if "0030" in f])
S.CAPITAL_FILE.write_text("{not json")
S.add_capital({"from": "2026-12-01", "amount": 100000})
kept = [p.name for p in S.CAPITAL_FILE.parent.iterdir() if p.name != S.CAPITAL_FILE.name]
check("TC-STMT-0030 the next entry works and the damaged file is kept beside it",
      S.get_statement(month="2026-12", book="LIVE")["summary"]["ret"] == 3.32 and len(kept) == 1
      and (S.CAPITAL_FILE.parent / kept[0]).read_text() == "{not json", kept)
(S.CAPITAL_FILE.parent / kept[0]).unlink()
if os.name == "posix" and os.geteuid() != 0:
    os.chmod(S.CAPITAL_FILE, 0)
    try:
        S.add_capital({"from": "2026-12-01", "amount": 200000})
        ok = S.get_statement(month="2026-12", book="LIVE")["summary"]["capital"] == 200000 and len(list(S.CAPITAL_FILE.parent.iterdir())) == 2
    except Exception as e:
        ok = repr(e)
    check("TC-STMT-0030 a file the app may not read does not block a new entry either, and it is kept", ok is True, ok)
S.CAPITAL_FILE.unlink()
S.CAPITAL_FILE.write_text(good)
now = S.get_statement(month="2026-12", book="LIVE")

# ── TC-STMT-0031: the CSV holds the page's numbers ──
res = S.get_statement_csv(month="2026-12", book="LIVE")
text = res.body.decode("utf-8-sig")
rows = list(csv.reader(io.StringIO(text)))
flat = {r[0]: r[1:] for r in rows if r}
check("TC-STMT-0031 the download is a named CSV file", "attachment" in res.headers["content-disposition"]
      and "scalp-statement-live-2026-12.csv" in res.headers["content-disposition"] and res.media_type.startswith("text/csv"), dict(res.headers))
check("TC-STMT-0031 the same numbers as the page, plain so a spreadsheet can add them",
      flat["Net P&L after charges"][0] == "3320.00" and flat["P&L before charges"][0] == "3700.00" and flat["Charges"][0] == "380.00"
      and flat["Velvet"][:2] == ["1", "-2800.00"] and flat["2026-12-02"][:4] == ["0", "-3000.00", "100.00", "-3100.00"]
      and flat["April 2026"][3] == "1920.00" and "₹" not in text, flat)
check("TC-STMT-0031 it says LIVE and the month", flat["Trades"][0] == "LIVE" and flat["Month"][0] == "December 2026", flat)

# ── TC-STMT-0032: the print page ──
html_ = S.get_statement_print(month="2026-12", book="LIVE").body.decode()
check("TC-STMT-0032 the print page has the page's figures in Indian grouping, a Print button that is not printed, and A4 margins",
      "December 2026" in html_ and "+₹3,320" in html_ and "−₹3,100" in html_ and "₹6,00,000" in html_ and "window.print()" in html_
      and "@page" in html_ and "@media print" in html_, html_[:300])
check("TC-STMT-0032 rupees round to the nearest one, as on the page", (S._rs(-1234567.5), S._rs(99.4), S._rs(-0.4)) == ("−₹12,34,568", "+₹99", "₹0"),
      (S._rs(-1234567.5), S._rs(99.4), S._rs(-0.4)))
check("TC-STMT-0032 it loads nothing from anywhere", not re.search(r"(?:src|href)\s*=|url\(|@import", html_))

# ── TC-STMT-0033: nothing the limited view hides ──
blob = json.dumps(now) + json.dumps(paper) + text + html_
check("TC-STMT-0033 codenames only: no strategy ids, exit reasons, symbols or trade ids in the page's data, the CSV or the print page",
      not re.search(r"SECRET_REASON|NIFTY2|_V\d|\bG1\b|vet_trades", blob), re.findall(r"SECRET_REASON|NIFTY2\w*|\w+_V\d", blob)[:5])
server = (Path(S.__file__).parents[1] / "api_server.py").read_text()
line = next((x for x in server.splitlines() if "include_router(statement_router" in x), "")
check("TC-STMT-0033 every licence reads its own statement (no admin gate), and the route sits above the page files",
      line and "_require_admin_ui" not in line and server.index("include_router(statement_router") < server.index("_UISERVE_sys"), line)

# ── TC-STMT-0034: wrong questions ──
check("TC-STMT-0034 a wrong month or book is refused, never guessed",
      refused(lambda: S.get_statement(month="2026-13", book="LIVE")) and refused(lambda: S.get_statement(month="x", book="LIVE"))
      and refused(lambda: S.get_statement(month="2026-12", book="BOTH")) and refused(lambda: S.get_statement_csv(month="0001-01", book="LIVE"))
      and refused(lambda: S.get_statement(month="2027-01", book="LIVE")))

# ── TC-STMT-0035: a new install, and a database that cannot be read ──
empty = TMP / "empty.db"
sqlite3.connect(empty).executescript(SCHEMA)
c2 = sqlite3.connect(empty)
c2.row_factory = sqlite3.Row
P.get_conn = lambda: c2
H.DB_PATH = TMP / "not_there.db"
e1, e2 = S.get_statement(month=None, book="LIVE"), S.get_statement(month=None, book="PAPER")
check("TC-STMT-0035 nothing traded yet: an empty statement, not an error", all(e["summary"]["positions"] == 0 and e["days"] == []
      and e["summary"]["best"] is None and [m["id"] for m in e["months"]] == ["2026-12"] for e in (e1, e2)), e1["summary"])
check("TC-STMT-0035 its CSV and print page open too", S.get_statement_csv(month=None, book="LIVE").status_code == 200
      and "No trade closed" in S.get_statement_print(month=None, book="LIVE").body.decode())
c3 = sqlite3.connect(":memory:")
P.get_conn = lambda: c3
check("TC-STMT-0035 paper trades that cannot be read are said so, never shown as zero", refused(lambda: S.get_statement(month=None, book="PAPER"), 503))

print(f"\n{'FAIL' if FAILS else 'OK'}: {len(FAILS)} failed")
sys.exit(1 if FAILS else 0)
