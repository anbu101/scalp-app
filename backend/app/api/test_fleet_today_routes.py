# backend/app/api/test_fleet_today_routes.py
#
# ── DASH_MODERN_20260925 ── behavioural suite for GET /api/fleet/today and
# the MTM sampler. Route function called directly (no TestClient — build-Mac
# httpx pin). Timestamps on the REAL epoch clock; LTPStore, config mode,
# licence and the TSG stop are stubbed at the module's seams.
#
#   cd backend && PYTHONPATH=$PWD python3 app/api/test_fleet_today_routes.py

import os
import sqlite3
import sys
import tempfile
import time

import app.api.closed_recent_routes as CR
import app.api.trade_history_routes as H
import app.api.fleet_today_routes as F
import app.api.app_settings_api as S
from app.license import license_state

FAILS = []


def check(name, cond, detail=""):
    print(f"  {'PASS' if cond else 'FAIL'}  {name}" + (f"  [{detail}]" if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


NOW = int(time.time()) - int(os.environ.get("FLEET_TEST_LAG", "0"))
DAY0 = CR._day_start(NOW)
db = os.path.join(tempfile.mkdtemp(prefix="fleet_today_"), "app.db")
CR._db_path = lambda: db
H.DB_PATH = db
CR.CACHE_TTL_S = 0
F.CACHE_TTL_S = 0
MODES = {}
LTPS = {}
DENY = set()
F._mode = lambda sid: MODES.get(sid, "PAPER")
F._ltp = lambda sym: LTPS.get(sym)
F._allowed = lambda sid: sid not in DENY
F._stop_for = lambda sid, book: (-35000.0 if sid == "TSG_V1" else None)
F._market_open = lambda: False
REST = {"calls": [], "answer": {}}
F._rest_quote = lambda syms: (REST["calls"].append(list(syms)), dict(REST["answer"]))[1]
license_state.ui_level = lambda: "admin"

with sqlite3.connect(db) as c:
    c.executescript("""
    CREATE TABLE paper_trades (paper_trade_id TEXT, strategy_name TEXT, trade_mode TEXT, symbol TEXT,
      trade_direction TEXT, qty INTEGER, lots INTEGER, entry_price REAL, exit_price REAL,
      exit_reason TEXT, entry_time INTEGER, exit_time INTEGER, state TEXT,
      pnl_value REAL, total_charges REAL, net_pnl REAL, group_id TEXT, trade_class TEXT);
    CREATE TABLE trades (trade_id TEXT, strategy_id TEXT, slot TEXT, symbol TEXT, trade_direction TEXT,
      qty INTEGER, entry_price REAL, exit_price REAL, exit_reason TEXT, entry_time INTEGER,
      exit_time INTEGER, state TEXT);
    CREATE TABLE tma2_trades (id INTEGER PRIMARY KEY, mode TEXT, status TEXT, group_id TEXT, direction TEXT,
      tradingsymbol TEXT, instrument_type TEXT, token INTEGER, qty INTEGER, entry_ts INTEGER, entry_price REAL,
      sl REAL, tp REAL, exit_ts INTEGER, exit_price REAL, exit_reason TEXT, pnl REAL, charges REAL, net_pnl REAL,
      sell_gtt_id TEXT);
    """)
_n = [0]


def paper(sid, sym, direction, ent, ext, reason, ent_ts, ext_ts, qty=650, mode="PAPER", cls=None, booked=True):
    _n[0] += 1
    g = ch = n = None
    if ext is not None and ext_ts and booked:
        g = (ent - ext) * qty if direction == "SHORT" else (ext - ent) * qty
        ch, n = 50.0, g - 50.0
    with sqlite3.connect(db) as c:
        c.execute("INSERT INTO paper_trades VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                  (f"p{_n[0]}", sid, mode, sym, direction, qty, qty // 65, ent, ext, reason, ent_ts, ext_ts,
                   "OPEN" if not ext_ts else "CLOSED", g, ch, n, None, cls))


def live(sid, sym, direction, ent, ext, reason, ent_ts, ext_ts, qty=65):
    _n[0] += 1
    with sqlite3.connect(db) as c:
        c.execute("INSERT INTO trades VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                  (f"t{_n[0]}", sid, "CE_1", sym, direction, qty, ent, ext, reason, ent_ts, ext_ts,
                   "CLOSED" if ext_ts else "PROTECTED"))


def tma2(direction, sym, ent, ent_ts, qty=650, status="OPEN"):
    with sqlite3.connect(db) as c:
        c.execute("INSERT INTO tma2_trades (mode,status,group_id,direction,tradingsymbol,instrument_type,qty,entry_ts,entry_price)"
                  " VALUES ('PAPER',?,?,?,?,?,?,?,?)", (status, "g1", direction, sym, sym[-2:], qty, ent_ts, ent))


def feed():
    F.CACHE.clear()
    return F.get_fleet_today()


def row(out, sid, book="PAPER"):
    return next((r for r in out["strategies"] if r["id"] == sid and r["book"] == book), None)


print("── 1. clock + empty fleet")
check("minute-of-day on the real clock", 0 <= F._now_min(NOW) < 1440 and F._hhmm(NOW).count(":") == 1)
g = time.gmtime(NOW + F.IST_OFF)
check("day key is the IST date", F._day_key(NOW) == f"{g.tm_year:04d}-{g.tm_mon:02d}-{g.tm_mday:02d}")
o = feed()
check("ok, nothing traded → no strategy rows", o["ok"] and o["strategies"] == [], o.get("error"))
check("every allowed strategy listed idle once", sorted(x["id"] for x in o["idle"]) == sorted(F.FLEET_IDS))
check(f"fleet {len(F.FLEET_IDS)}, active 0", o["fleet"] == len(F.FLEET_IDS) and o["active"] == 0)   # ── INDEX_PATH_20261117 ── DEF-040: was a fixed 14 (EMC_V1, LVB_V1 joined)
check("per-book totals present and zero", o["totals"]["LIVE"]["gross"] == 0 and o["totals"]["PAPER"]["gross"] == 0)
check("session bounds 09:15 → 15:45", o["session"]["open_min"] == 555 and o["session"]["close_min"] == 945)   # CAS_DEC2026_20261204

print("── 2. TSG_V1 paper strangle: 4 open legs, live marks")
E = DAY0 + 9 * 3600 + 16 * 60                         # 09:16 today
for sym, d, ent, ltp in [("NIFTY26SEP23150CE", "SHORT", 110.10, 97.90), ("NIFTY26SEP23150PE", "SHORT", 117.95, 117.75),
                         ("NIFTY26SEP23650CE", "LONG", 7.40, 5.35), ("NIFTY26SEP22500PE", "LONG", 7.70, 7.60)]:
    paper("TSG_V1", sym, d, ent, None, None, E, None, cls="L")
    LTPS[sym] = ltp
o = feed()
t = row(o, "TSG_V1")
check("row present, OPEN, 4 legs, not carried", t and t["state"] == "OPEN" and t["open_legs"] == 4 and not t["carried"])
check("unrealised = Σ (entry−ltp)×qty on shorts, (ltp−entry)×qty on longs = 6662.5",
      t and abs(t["unrealised"] - 6662.5) < 1e-6 and t["realised"] == 0 and abs(t["gross"] - 6662.5) < 1e-6, t and t["unrealised"])
check("stop from the seam, risk_to_stops = gross − stop", t and t["stop"] == -35000.0 and abs(o["totals"]["PAPER"]["risk_to_stops"] - 41662.5) < 1e-6)
check("last event: entered 4 legs at 09:16", t and t["last_event"]["kind"] == "entry" and t["last_event"]["text"] == "Entered 4 legs at 09:16", t and t["last_event"])
check("no marks missing, not approx", t and t["ltp_missing"] == 0 and t["approx"] is False)
check("TSG no longer idle, active 1", "TSG_V1" not in [x["id"] for x in o["idle"]] and o["active"] == 1)
check("PAPER totals carry it, LIVE totals untouched", abs(o["totals"]["PAPER"]["gross"] - 6662.5) < 1e-6 and o["totals"]["LIVE"]["gross"] == 0)
check("peak = gross when no samples yet", t and t["peak"] == t["gross"] and t["path"] == [])

print("── 3. a tick that stops → the last seen mark is used (FLEET_MARKS_20260928)")
del LTPS["NIFTY26SEP22500PE"]
t = row(feed(), "TSG_V1")
check("one leg loses its tick → valued at its last mark: unrealised unchanged, stale 1, not approx",
      t and abs(t["unrealised"] - 6662.5) < 1e-6 and t["marks_stale"] == 1 and t["ltp_missing"] == 0 and t["approx"] is False, t and (t["unrealised"], t["marks_stale"]))
LTPS["NIFTY26SEP22500PE"] = 7.60

print("── 4. ORB_V1: two closed today (booked charges)")
paper("ORB_V1", "NIFTY26SEP23100CE", "LONG", 118.20, 117.62, "SL", DAY0 + 9 * 3600 + 31 * 60, DAY0 + 9 * 3600 + 52 * 60)
paper("ORB_V1", "NIFTY26SEP23100PE", "LONG", 104.30, 106.79, "TARGET", DAY0 + 9 * 3600 + 58 * 60, DAY0 + 10 * 3600 + 42 * 60)
o = feed()
r = row(o, "ORB_V1")
check("CLOSED, 2 trades, 0 open", r and r["state"] == "CLOSED" and r["closed_trades"] == 2 and r["open_legs"] == 0)
check("realised gross 1241.5 (−377 + 1618.5), charges 100, net 1141.5", r and abs(r["realised"] - 1241.5) < 1e-6 and r["charges"] == 100 and abs(r["net"] - 1141.5) < 1e-6, r and (r["realised"], r["charges"]))
check("last event = the TARGET exit at 10:42", r and r["last_event"]["text"] == "Exited 23100PE TARGET at 10:42", r and r["last_event"])
check("fleet PAPER gross = TSG unrealised + ORB realised", abs(o["totals"]["PAPER"]["gross"] - (6662.5 + 1241.5)) < 1e-6)
check("fleet PAPER closed_trades 2, open_legs 4", o["totals"]["PAPER"]["closed_trades"] == 2 and o["totals"]["PAPER"]["open_legs"] == 4)

print("── 5. yesterday's close is not today")
paper("BB_V1", "BANKNIFTY26SEP55000PE", "LONG", 121.40, 118.09, "SL", DAY0 - 6 * 3600, DAY0 - 3600)
o = feed()
check("BB_V1 stays idle", row(o, "BB_V1") is None and "BB_V1" in [x["id"] for x in o["idle"]])

print("── 6. TMA_V2 carried spread through the private-table mapper")
tma2("SELL", "NIFTY26SEP23300PE", 92.40, DAY0 - 86400 + 10 * 3600)
tma2("BUY", "NIFTY26SEP22900PE", 4.10, DAY0 - 86400 + 10 * 3600)
LTPS["NIFTY26SEP23300PE"] = 94.65
LTPS["NIFTY26SEP22900PE"] = 4.85
r = row(feed(), "TMA_V2")
check("OPEN, 2 legs, carried", r and r["state"] == "OPEN" and r["open_legs"] == 2 and r["carried"] is True)
check("since-entry P&L: short −1462.5 + hedge +487.5 = −975", r and abs(r["unrealised"] + 975) < 1e-6, r and r["unrealised"])
check("no stop for TMA (—)", r and r["stop"] is None)

print("── 7. LIVE book is its own row and its own total")
paper("TSG_V1", "NIFTY26SEP23200CE", "SHORT", 100.0, None, None, E, None, qty=65, mode="LIVE")
LTPS["NIFTY26SEP23200CE"] = 90.0
live("HA_V1", "NIFTY26SEP23000CE", "LONG", 50.0, 56.0, "TP", DAY0 + 10 * 3600, DAY0 + 10 * 3600 + 600)
MODES["TSG_V1"] = "PAPER_LIVE"
o = feed()
tl = row(o, "TSG_V1", "LIVE")
check("TSG_V1 has a LIVE row and a PAPER row", tl is not None and row(o, "TSG_V1", "PAPER") is not None)
check("LIVE row unrealised (100−90)×65 = 650, mode PAPER_LIVE", tl and abs(tl["unrealised"] - 650) < 1e-6 and tl["mode"] == "PAPER_LIVE")
hl = row(o, "HA_V1", "LIVE")
check("trades-table LIVE close counted today, gross 390", hl and hl["state"] == "CLOSED" and abs(hl["realised"] - 390) < 1e-6, hl and hl["realised"])
check("LIVE total = 650 + 390, PAPER total unchanged",
      abs(o["totals"]["LIVE"]["gross"] - 1040) < 1e-6 and abs(o["totals"]["PAPER"]["gross"] - (6662.5 + 1241.5 - 975)) < 1e-6,
      (o["totals"]["LIVE"]["gross"], o["totals"]["PAPER"]["gross"]))
check("active counts strategies, not rows (TSG once)", o["active"] == 4 and o["fleet"] == len(F.FLEET_IDS))

print("── 8. masking for standard licences, applied after the cache")
F.CACHE_TTL_S = 60
o_admin = feed()
license_state.ui_level = lambda: "standard"
o_std = F.get_fleet_today()                             # served from the cache
check("admin sees the reason", row(o_admin, "ORB_V1")["last_event"]["reason"] == "TARGET")
check("standard sees CLOSED in reason and text", row(o_std, "ORB_V1")["last_event"]["reason"] == "CLOSED"
      and "TARGET" not in row(o_std, "ORB_V1")["last_event"]["text"])
check("cached rows were not mutated", F.CACHE["rows"] and next(r for r in F.CACHE["rows"] if r["key"] == "ORB_V1:PAPER")["last_event"]["reason"] == "TARGET")
license_state.ui_level = lambda: "admin"
F.CACHE_TTL_S = 0

print("── 9. licence filter")
DENY.add("ORB_V1")
o = feed()
check("a strategy the licence excludes is absent from rows AND idle", row(o, "ORB_V1") is None and "ORB_V1" not in [x["id"] for x in o["idle"]] and o["fleet"] == len(F.FLEET_IDS) - 1)
DENY.clear()

print("── 10. sampler")
r1 = F.sample_now(now=NOW, force=False)
check("gated on the session when not forced", r1["sampled"] is False and r1["reason"] == "market closed")
r1 = F.sample_now(now=NOW, force=True)
check("forced sample writes every active row (no separate fleet key any more)", r1["sampled"] and r1["keys"] == 5, r1)
r2 = F.sample_now(now=NOW, force=True)
with sqlite3.connect(db) as c:
    n_rows = c.execute("SELECT COUNT(*) FROM fleet_mtm_samples").fetchone()[0]
    keys = sorted(k for (k,) in c.execute("SELECT DISTINCT key FROM fleet_mtm_samples"))
check("same minute twice → replaced, not duplicated", n_rows == 5, n_rows)
check("keys are <ID>:<BOOK>", keys == sorted(["TSG_V1:PAPER", "TSG_V1:LIVE", "ORB_V1:PAPER", "TMA_V2:PAPER", "HA_V1:LIVE"]), keys)
o = feed()
t = row(o, "TSG_V1")
check("route returns the row's path [[minute, mtm]]", t["path"] == [[F._now_min(NOW), round(t["gross"], 2)]], t["path"])
check("fleet paths per book = Σ row paths", o["paths"]["PAPER"] == [[F._now_min(NOW), round(o["totals"]["PAPER"]["gross"], 2)]] and len(o["paths"]["LIVE"]) == 1)
check("peak from samples + now", t["peak"] == t["gross"] and o["totals"]["PAPER"]["peak"] == o["totals"]["PAPER"]["gross"])
with sqlite3.connect(db) as c:
    c.execute("INSERT INTO fleet_mtm_samples VALUES (?,?,?,?)", (F._day_key(NOW - 20 * 86400), "X:PAPER", 600, 1.0))
    c.execute("INSERT INTO fleet_mtm_samples VALUES (?,?,?,?)", (F._day_key(NOW - 2 * 86400), "X:PAPER", 600, 1.0))
    c.commit()
F.sample_now(now=NOW, force=True)
with sqlite3.connect(db) as c:
    old = c.execute("SELECT COUNT(*) FROM fleet_mtm_samples WHERE key='X:PAPER'").fetchone()[0]
check("retention: 20-day-old sample dropped, 2-day-old kept", old == 1, old)
F._market_open = lambda: True
F._last_sampled[0] = None
with sqlite3.connect(db) as c:
    c.execute("DELETE FROM fleet_mtm_samples")
    c.commit()
o = feed()
with sqlite3.connect(db) as c:
    n_rows = c.execute("SELECT COUNT(*) FROM fleet_mtm_samples").fetchone()[0]
check("route self-samples once per minute while the market is open", n_rows == 5 and o["session"]["market_open"] is True, n_rows)
stamp1 = F._last_sampled[0]
feed()
stamp2 = F._last_sampled[0]
with sqlite3.connect(db) as c:
    n2 = c.execute("SELECT COUNT(*) FROM fleet_mtm_samples").fetchone()[0]
check("…and not again in the same minute (a new minute between the two polls writes one more set)",
      n2 == (5 if stamp1 == stamp2 else 10), (n2, stamp1, stamp2))
F._market_open = lambda: False
check("job entry point never raises", F.fleet_mtm_sample_job() is None)

print("── 10b. book path = Σ row paths, forward-filled (FLEET_CHART_V2_20260928)")
_rows = [{"key": "A:PAPER", "book": "PAPER", "state": "OPEN"}, {"key": "B:PAPER", "book": "PAPER", "state": "CLOSED"},
         {"key": "C:PAPER", "book": "PAPER", "state": "IDLE"}, {"key": "D:LIVE", "book": "LIVE", "state": "OPEN"}]
_paths = {"A:PAPER": [[600, 100.0], [602, 300.0]], "B:PAPER": [[601, 50.0], [603, -20.0]], "C:PAPER": [[600, 999.0]], "D:LIVE": [[601, 7.0]]}
bp = F._book_paths(_paths, _rows)
check("minutes = union of the book's rows; missing minutes carry the last value",
      bp["PAPER"] == [[600, 100.0], [601, 150.0], [602, 350.0], [603, 280.0]], bp["PAPER"])
check("idle rows excluded, books separate", bp["LIVE"] == [[601, 7.0]])
check("a strategy that misses a minute never dents the total", bp["PAPER"][2][1] - bp["PAPER"][1][1] == 200.0)
check("no rows → empty path", F._book_paths({}, [])["PAPER"] == [])

print("── 11. one bad strategy never blanks the fleet")
_real = F._legs_for
F._legs_for = lambda sid, w: (_ for _ in ()).throw(RuntimeError("boom")) if sid == "HA_V1" else _real(sid, w)
o = feed()
check("HA_V1 reported in warnings, others intact", o["ok"] and any("HA_V1" in w for w in o.get("warnings", [])) and row(o, "TSG_V1") is not None)
F._legs_for = _real

print("── 12. app settings: dashboard_layout")
check("default modern", S._merge_defaults({})["dashboard_layout"] == "modern")
check("legacy honoured", S._merge_defaults({"dashboard_layout": "legacy"})["dashboard_layout"] == "legacy")
check("garbage → modern", S._merge_defaults({"dashboard_layout": "x"})["dashboard_layout"] == "modern")
check("model default modern", S.AppSettings().dashboard_layout == "modern")
check("theme untouched", S._merge_defaults({"theme": "arcade"})["theme"] == "arcade")

print("── 13. week / month P/L per book (FLEET_KPIS_PERIOD_20260928)")
# ── UI_CHECK_20261228 ── (DEF-358) the expiry week, Wednesday to Tuesday, and the month from the 1st
import calendar as _cal
_d = lambda y, m, d: _cal.timegm((y, m, d, 0, 0, 0)) - F.IST_OFF
check("the week starts on the Wednesday after the last expiry, from Wednesday to Tuesday, also over a month's and a year's end",
      all(F._week_from(_d(2026, 12, d)) == _d(2026, 12, 23) for d in range(23, 30)) and F._week_from(_d(2026, 12, 30)) == _d(2026, 12, 30)
      and F._week_from(_d(2027, 1, 5)) == _d(2026, 12, 30))
check("the month starts on the 1st", F._month_from(_d(2026, 12, 28)) == _d(2026, 12, 1) and F._month_from(_d(2027, 1, 1)) == _d(2027, 1, 1) and F._month_from(_d(2026, 3, 31)) == _d(2026, 3, 1))
# the sums below lie 3, 20 and 40 days back: windows of six days and a month, whatever day this suite runs on
F._week_from, F._month_from = (lambda day0: day0 - 6 * 86400), (lambda day0: day0 - 30 * 86400)
mf = F._month_from(DAY0)
o0 = feed()
w0, m0 = o0["totals"]["PAPER"]["week_net"], o0["totals"]["PAPER"]["month_net"]
check("week includes yesterday's BB_V1 close (not only today)", abs(w0 - (1141.5 - 2201.5)) < 1e-6, w0)
check("live book has its own week figure (HA_V1: +390 gross less modelled charges)", o0["totals"]["LIVE"]["week_trades"] == 1 and 0 < o0["totals"]["LIVE"]["week_net"] < 390, o0["totals"]["LIVE"])
paper("ORB_V1", "NIFTY26SEP23000CE", "LONG", 100.0, 100.5, "TARGET", DAY0 - 3 * 86400 + 36000, DAY0 - 3 * 86400 + 37800)   # +325 gross, +275 net, 3 days ago
paper("ORB_V1", "NIFTY26SEP23000PE", "LONG", 100.0, 101.0, "TARGET", DAY0 - 20 * 86400 + 36000, DAY0 - 20 * 86400 + 37800)  # +650 gross, +600 net, 20 days ago
paper("ORB_V1", "NIFTY26AUG23000PE", "LONG", 100.0, 102.0, "TARGET", DAY0 - 40 * 86400 + 36000, DAY0 - 40 * 86400 + 37800)  # 40 days ago: outside
o1 = feed()
w1, m1 = o1["totals"]["PAPER"]["week_net"], o1["totals"]["PAPER"]["month_net"]
check("3-day-old trade counts in week and month", abs(w1 - w0 - 275) < 1e-6, (w0, w1))
check("20-day-old trade counts in month only", abs(m1 - m0 - 275 - 600) < 1e-6, (m0, m1))
check("40-day-old trade counts in neither", o1["totals"]["PAPER"]["month_trades"] == o0["totals"]["PAPER"]["month_trades"] + 2)
check("window day keys present", o1["totals"]["PAPER"]["week_from"] == F._day_key(DAY0 - 6 * 86400) and o1["totals"]["PAPER"]["month_from"] == F._day_key(mf))
r = row(o1, "ORB_V1")
check("row carries its own week/month", r["week"]["trades"] == 3 and r["month"]["trades"] == 4)

print("── 14. last-seen marks survive the close and a restart (FLEET_MARKS_20260928)")
F._seen_marks.clear(); F._marks_dirty.clear(); F._marks_last_write[0] = 0.0
LTPS["NIFTY26SEP23150CE"] = 97.90
o = feed()
t = row(o, "TSG_V1")
check("live marks → no stale legs", t["marks_stale"] == 0 and t["mark_asof"] is None and t["ltp_missing"] == 0)
n = F._persist_marks(NOW, force=True)
with sqlite3.connect(db) as c:
    stored = dict((s, l) for s, l in c.execute("SELECT symbol, ltp FROM fleet_last_marks"))
check("marks persisted to fleet_last_marks", "NIFTY26SEP23150CE" in stored and abs(stored["NIFTY26SEP23150CE"] - 97.90) < 1e-9, (n, len(stored)))
saved = t["unrealised"]
del LTPS["NIFTY26SEP23150CE"]                         # the tick stops (15:40) …
t = row(feed(), "TSG_V1")
check("leg without a live tick is valued at its last seen mark: unrealised unchanged, not approx",
      abs(t["unrealised"] - saved) < 1e-6 and t["marks_stale"] == 1 and NOW <= t["mark_asof"] <= int(time.time()) + 1 and t["ltp_missing"] == 0 and t["approx"] is False, (t["unrealised"], saved, t["marks_stale"], t["mark_asof"], NOW))
F._seen_marks.clear()                                 # … and the backend restarts
t = row(feed(), "TSG_V1")
check("after a restart the mark comes back from the table", abs(t["unrealised"] - saved) < 1e-6 and t["marks_stale"] == 1)
o = feed()
check("book totals carry the stale count and the oldest mark time", o["totals"]["PAPER"]["marks_stale"] == 1 and NOW <= o["totals"]["PAPER"]["mark_asof"] <= int(time.time()) + 1, o["totals"]["PAPER"].get("mark_asof"))
paper("BB_V2", "NIFTY26SEP99999CE", "LONG", 10.0, None, None, E, None)   # never marked anywhere
t2 = row(feed(), "BB_V2")
check("a symbol never seen still counts 0 and flags approx", t2["ltp_missing"] == 1 and t2["approx"] is True and t2["marks_stale"] == 0)
LTPS["NIFTY26SEP23150CE"] = 97.90

print("── 15. never-marked symbols priced once from REST (FLEET_MARKS_REST_20260928)")
F._rest_last[0] = 0.0
REST["calls"].clear()
REST["answer"] = {"NIFTY26SEP99999CE": (12.0, NOW - 3600)}
t2 = row(feed(), "BB_V2")
check("one batched call carried exactly the unmarked symbols", len(REST["calls"]) == 1 and REST["calls"][0] == ["NIFTY26SEP99999CE"], REST["calls"])
check("leg priced from REST: (12−10)×650 = 1300, shown as a stale mark at the quote's last_trade_time",
      abs(t2["unrealised"] - 1300) < 1e-6 and t2["ltp_missing"] == 0 and t2["approx"] is False and t2["marks_stale"] == 1 and t2["mark_asof"] == NOW - 3600, (t2["unrealised"], t2["marks_stale"], t2["mark_asof"]))
paper("BB_V2", "NIFTY26SEP99998CE", "LONG", 10.0, None, None, E, None)   # a second unmarked symbol appears
feed()
check("throttled: no second call inside REST_EVERY_S", len(REST["calls"]) == 1, REST["calls"])
F._rest_last[0] = 0.0
REST["answer"] = {}
t2 = row(feed(), "BB_V2")
check("after the throttle a call goes out for the still-unmarked symbol only", len(REST["calls"]) == 2 and REST["calls"][1] == ["NIFTY26SEP99998CE"], REST["calls"])
check("REST returning nothing → that leg still counts 0 and flags approx", t2["ltp_missing"] == 1 and t2["approx"] is True and abs(t2["unrealised"] - 1300) < 1e-6)
F._persist_marks(NOW, force=True)
with sqlite3.connect(db) as c:
    stored = dict(c.execute("SELECT symbol, ltp FROM fleet_last_marks"))
check("REST mark persisted like any other", stored.get("NIFTY26SEP99999CE") == 12.0)
_0916 = DAY0 + 9 * 3600 + 16 * 60
check("quiet window: no REST at 09:16, allowed at 09:20 and 15:45",
      F._rest_allowed(_0916) is False and F._rest_allowed(DAY0 + 9 * 3600 + 20 * 60) is True and F._rest_allowed(DAY0 + 15 * 3600 + 45 * 60) is True)
_real = F._rest_quote
F._rest_quote = lambda syms: (_ for _ in ()).throw(RuntimeError("kite down"))
F._rest_last[0] = 0.0
o = feed()
check("a failing REST seam never breaks the feed", o["ok"] and any("marks rest" in w for w in o.get("warnings", [])))
F._rest_quote = _real

print("── 16. SCALP_V3 / V5 open paper trades reach the feed (FLEET_V3V5_OPEN_20260929)")
with sqlite3.connect(db) as c:
    c.executescript("""
    CREATE TABLE scalp_v3_trades (v3_trade_id TEXT, strategy_name TEXT, paper INTEGER, hedge_symbol TEXT, hedge_side TEXT,
      hedge_qty INTEGER, hedge_entry_price REAL, hedge_sl REAL, entry_time INTEGER, exit_time INTEGER, exit_price REAL,
      exit_reason TEXT, realized_pnl REAL, state TEXT);
    CREATE TABLE scalpv5_trades (v5_trade_id TEXT, strategy_name TEXT, paper INTEGER, symbol TEXT, side TEXT, qty INTEGER,
      entry_price REAL, sl_price REAL, tp_price REAL, entry_time INTEGER, exit_time INTEGER, exit_price REAL,
      exit_reason TEXT, realized_pnl REAL, state TEXT);
    """)
    c.execute("INSERT INTO scalp_v3_trades VALUES ('v3a','SCALP_V3',1,'NIFTY26SEP22500CE','BUY',650,160.55,140.55,?,NULL,NULL,NULL,NULL,'OPEN')", (E,))
    c.execute("INSERT INTO scalp_v3_trades VALUES ('v3b','SCALP_V3',1,'NIFTY26SEP22600CE','BUY',650,150.00,130.00,?,?,152.00,'TP',1300.0,'CLOSED')", (E - 1800, E - 600))
    c.execute("INSERT INTO scalpv5_trades VALUES ('v5a','SCALP_V5',1,'NIFTY26SEP22700PE','SELL',650,100.00,120.00,80.00,?,NULL,NULL,NULL,NULL,'OPEN')", (E,))
    c.commit()
LTPS["NIFTY26SEP22500CE"] = 152.30
LTPS["NIFTY26SEP22700PE"] = 95.00
o = feed()
v3 = row(o, "SCALP_V3")
check("Scalp V3 is a traded-today row, OPEN with 1 leg (the bought hedge)", v3 is not None and v3["state"] == "OPEN" and v3["open_legs"] == 1, v3 and v3["state"])
check("hedge marked at 152.30 vs 160.55 entry × 650 = −5,362.5 (the panel's ₹5,362)", v3 and abs(v3["unrealised"] + 5362.5) < 1e-6, v3 and v3["unrealised"])
check("today's CLOSED V3 trade still counted via the closed mapper: realised +1,300, 1 trade", v3 and abs(v3["realised"] - 1300) < 1e-6 and v3["closed_trades"] == 1, v3 and (v3["realised"], v3["closed_trades"]))
check("no longer in the idle list", "SCALP_V3" not in [x["id"] for x in o["idle"]])
v5 = row(o, "SCALP_V5")
check("Scalp V5 open SELL leg: short math (100−95)×650 = +3,250", v5 is not None and v5["state"] == "OPEN" and abs(v5["unrealised"] - 3250) < 1e-6, v5 and v5["unrealised"])
check("no duplicate legs (the open row is added once)", v3["open_legs"] == 1 and v5["open_legs"] == 1)

print("── 17. LIVE money of a strategy the licence no longer lists still counts (UNLISTED_LIVE_PNL_20261124, DEF-101)")
DENY.clear()
DENY.add("TSG_V1")
b = feed()["totals"]
_ent, _ext = DAY0 - 5 * 86400 + 36000, DAY0 - 5 * 86400 + 39600
live("TSG_V1", "NIFTY26SEP23300CE", "SHORT", 100.0, 80.0, "MTM_SL", _ent, _ext)            # +1,300 gross, 5 days ago
paper("TSG_V1", "NIFTY26SEP23300PE", "SHORT", 100.0, 50.0, "MTM_SL", _ent, _ext)          # paper: must not count
live("TSG_V1", "NIFTY26AUG23300CE", "SHORT", 100.0, 90.0, "MTM_SL", DAY0 - 45 * 86400, DAY0 - 45 * 86400 + 600)   # outside the month
_ch, _ok = CR._model_charges(True, 100.0, 80.0, 65)
o = feed()
a = o["totals"]
check("unlisted strategy's live leg adds its net to LIVE week", _ok and abs(a["LIVE"]["week_net"] - b["LIVE"]["week_net"] - (1300 - _ch)) < 0.011, (b["LIVE"]["week_net"], a["LIVE"]["week_net"], _ch))
check("… and to LIVE month, one more trade each", abs(a["LIVE"]["month_net"] - b["LIVE"]["month_net"] - (1300 - _ch)) < 0.011
      and a["LIVE"]["week_trades"] == b["LIVE"]["week_trades"] + 1 and a["LIVE"]["month_trades"] == b["LIVE"]["month_trades"] + 1)
check("its paper legs do not count", a["PAPER"]["week_net"] == b["PAPER"]["week_net"] and a["PAPER"]["month_trades"] == b["PAPER"]["month_trades"])
check("a live leg older than the month window does not count", a["LIVE"]["month_trades"] == b["LIVE"]["month_trades"] + 1)
check("not a tile, not idle, not in the fleet count", row(o, "TSG_V1", "LIVE") is None and row(o, "TSG_V1") is None
      and "TSG_V1" not in [x["id"] for x in o["idle"]] and o["fleet"] == len(F.FLEET_IDS) - 1)
check("today's LIVE figures unchanged (gross, rows)", a["LIVE"]["gross"] == b["LIVE"]["gross"] and a["LIVE"]["rows"] == b["LIVE"]["rows"])
_rows = F._compute(NOW, [])
check("never sampled into the MTM chart", "TSG_V1:LIVE" not in F._sample_values(_rows))
DENY.clear()
lic = feed()["totals"]
check("LIVE week/month are the same licensed or not", lic["LIVE"]["week_net"] == a["LIVE"]["week_net"] and lic["LIVE"]["month_net"] == a["LIVE"]["month_net"]
      and lic["LIVE"]["month_trades"] == a["LIVE"]["month_trades"], (lic["LIVE"], a["LIVE"]))
DENY.add("ORB_V1")
check("an unlisted strategy with no live leg in the window gets no row", not any(r.get("unlisted") for r in F._compute(NOW, [])))
DENY.add("TSG_V1")
_real = F._legs_for
F._legs_for = lambda sid, w: (_ for _ in ()).throw(RuntimeError("db gone")) if sid == "TSG_V1" else _real(sid, w)
o = feed()
check("an unlisted strategy that fails to read is a warning, the fleet still answers", o["ok"] and any("TSG_V1 (unlisted)" in w for w in o.get("warnings", [])))
F._legs_for = _real
DENY.clear()

# ── STILL_WORKING_20261224 ── the sentence of the still-working watcher travels with the feed the Dashboard already polls
print("still working")
import app.services.still_working as SW
o = feed()
check("TC-BEAT-0150 all is well: `trouble` is null, the rest of the feed is as before", "trouble" in o and o["trouble"] is None and o["ok"])
SW._problems = [{"text": "Velvet has not checked the market since 10:42.", "kind": "loop", "live": True, "since": 1}]
o = feed()
check("TC-BEAT-0151 Velvet has stopped: its sentence is in the feed", o.get("trouble") == "Velvet has not checked the market since 10:42.", o.get("trouble"))
_real_p, SW.problems = SW.problems, lambda: (_ for _ in ()).throw(RuntimeError("broken"))
o = feed()
check("TC-BEAT-0152 a broken watcher never breaks the feed", o["ok"] and o.get("trouble") is None and "error" not in o, o.get("error"))
SW.problems, SW._problems = _real_p, []

# ── UI_SAY_IT_20261225 ── (TD-356) TC-UIRUL-0040: what the page of a standard licence gets
print("the page's answer by licence")
_stop = F._stop_for
F._stop_for = lambda sid, book: -35000.0
F.CACHE.clear()
adm = F.fleet_today_answer()
license_state.ui_level = lambda: "standard"
F.CACHE.clear()
std, own = F.fleet_today_answer(), F.get_fleet_today()
_open = [r for r in own["strategies"] if r["open_legs"]]
check("TC-UIRUL-0040 the admin's page still gets the stops", any(r["stop"] == -35000.0 for r in adm["strategies"]) and "risk_to_stops" in adm["totals"]["PAPER"])
check("TC-UIRUL-0040 a standard licence gets no stop, not even the sum it can be worked out from",
      bool(std["strategies"]) and all(r["stop"] is None for r in std["strategies"]) and not any("risk_to_stops" in t or "stops_known" in t for t in std["totals"].values())
      and "35000" not in str(std))
check("TC-UIRUL-0040 its own figures are the same", [(r["key"], r["gross"], r["net"], r["open_legs"]) for r in std["strategies"]] == [(r["key"], r["gross"], r["net"], r["open_legs"]) for r in adm["strategies"]])
check("TC-UIRUL-0040 the Fleet Monitor's reader keeps the stop whatever the licence", bool(_open) and all(r["stop"] == -35000.0 for r in _open))
_legs = F._legs_for
F._legs_for = lambda sid, w: (_ for _ in ()).throw(RuntimeError("tma2_trades is locked"))
F.CACHE.clear()
check("TC-UIRUL-0040 a strategy that cannot be read: no engine text for a standard licence", "tma2_trades" not in str(F.fleet_today_answer()) and "tma2_trades" in str(F.get_fleet_today()))
F._legs_for, F._stop_for = _legs, _stop
license_state.ui_level = lambda: "admin"
F.CACHE.clear()

print()
if FAILS:
    print(f"FAILED {len(FAILS)}:")
    for x in FAILS:
        print("  -", x)
    sys.exit(1)
print("ALL FLEET_TODAY CHECKS PASSED")
