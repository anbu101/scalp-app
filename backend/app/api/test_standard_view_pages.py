# backend/app/api/test_standard_view_pages.py
# ── UI_SAY_IT_20261225 ── (TD-356) TC-UIRUL-0041, 0042: what KILL and the trades pages answer a licence that is not the admin's.
# Made-up rows in a throw-away database, read through the functions the real routes call. The strategies' own routes: test_standard_view_routes.py.
#   python3 scripts/run_suites.py backend/app/api/test_standard_view_pages.py
import json
import sqlite3
import sys
import tempfile
from pathlib import Path

import app.api.kill_routes as K
import app.api.paper_trades_routes as P
import app.api.trade_history_routes as H
from app.license import license_state

FAILS = []
CE, PE = "NIFTY26N1723500CE", "NIFTY26N1723300PE"


def check(name, cond, detail=""):
    print(f"  {'PASS' if cond else 'FAIL'}  {name}" + (f"  [{str(detail)[:600]}]" if detail != "" and not cond else ""))
    if not cond:
        FAILS.append(name)


def as_(level):
    license_state.ui_level = lambda: level


ROUTES = {(r.path, m): r for mod in (K, P, H) for r in mod.router.routes for m in r.methods}


def web(path, method="GET", **asked):
    """What the page gets: the function the route itself calls, its answer as JSON."""
    return json.loads(json.dumps(ROUTES[path, method].endpoint(**asked)))


def kill(sid):
    return web("/api/kill/{strategy_id}", "POST", strategy_id=sid)

print("KILL")
REPORT = {"ok": False, "strategy_id": "IC_V2", "closed": 1, "remaining": 1, "mode_flipped": False, "left": [f"650 {CE} still at the broker"], "checked": True, "detail": [
    "manager not running", "weekend kicker still open — sell it by hand", f"L2ADJ {PE} still open", f"GTT 445566 on {CE}: not deleted (timeout)",
    "watching: flips to PAPER when flat", f"engine id=140234 ERROR square_off {CE}: list index out of range"]}
K.kill_switch.kill = lambda sid: json.loads(json.dumps(REPORT)) if sid == "IC_V2" else {"ok": False, "strategy_id": sid, "error": "ADAPTER_ERROR: KeyError('legs')", "detail": []}
K.kill_switch.eligibility = lambda: {"IC_V2": {"eligible": True, "mode": "PAPER", "reason": "LIVE group open (mode PAPER)", "in_flight": False},
                                     "SNX_V1": {"eligible": True, "mode": "PAPER", "reason": "LIVE trade or order open (mode PAPER)", "in_flight": False},   # ── SNX_LIVE_SAFE_20261228 ──
                                     "VET_V1": {"eligible": True, "mode": "LIVE", "reason": "LIVE mode", "in_flight": False}}
as_("admin")
check("TC-UIRUL-0041 the admin's report and reasons are as they were", kill("IC_V2") == REPORT and web("/api/kill/eligibility") == {k: dict(v, last=None) for k, v in K.kill_switch.eligibility().items()}
      and "KeyError" in kill("VET_V1")["error"])
as_("standard")
got, broke, can = kill("IC_V2"), kill("VET_V1"), web("/api/kill/eligibility")
check("TC-UIRUL-0041 a standard licence gets the contracts still open and what the page words, no engine note and no rule",
      got["detail"] == [f"{PE} still open", f"GTT 445566 on {CE}: not deleted (timeout)", "watching: flips to PAPER when flat"], got["detail"])
check("TC-UIRUL-0041 the rest of the report is the same, also what is left at the broker", {k: v for k, v in got.items() if k != "detail"} == {k: v for k, v in REPORT.items() if k != "detail"}, got)
check("TC-UIRUL-0041 a KILL that broke off: no program text", broke["ok"] is False and broke["error"] == "ADAPTER_ERROR", broke)
check("TC-UIRUL-0041 the button still shows for a LIVE trade under PAPER mode", can["IC_V2"] == {"eligible": True, "mode": "PAPER", "reason": "a LIVE trade is still open", "in_flight": False, "last": None}
      and can["VET_V1"]["reason"] == "LIVE mode" and can["SNX_V1"]["reason"] == "a LIVE trade is still open", can)
K.kill_switch.last = lambda sid: dict(REPORT, id=7) if sid == "IC_V2" else None
last = {who: (as_(who), web("/api/kill/eligibility")["IC_V2"]["last"])[1] for who in ("admin", "standard")}
check("TC-UIRUL-0041 the result of a KILL that the page asks for later is worded for a standard licence too, and whole for the admin",
      last["admin"] == dict(REPORT, id=7) and last["standard"] == dict(got, id=7), last)

print("the trades pages")
DB = Path(tempfile.mkdtemp(prefix="standard_pages_")) / "app.db"
conn = sqlite3.connect(DB, check_same_thread=False)
conn.row_factory = sqlite3.Row
COLS = "sl_price REAL, tp_price REAL, qty INTEGER, exit_time INTEGER, exit_price REAL, exit_reason TEXT, state TEXT, created_at INTEGER, group_id TEXT, trade_class TEXT, trade_direction TEXT, entry_time INTEGER, entry_price REAL, symbol TEXT, token INTEGER"
conn.execute(f"CREATE TABLE paper_trades (paper_trade_id TEXT, strategy_name TEXT, trade_mode TEXT, side TEXT, candle_ts INTEGER, rr REAL, lots INTEGER, lot_size INTEGER, pnl_points REAL, pnl_value REAL, brokerage REAL, "
             f"stt REAL, exchange_charges REAL, sebi_charges REAL, stamp_duty REAL, gst REAL, total_charges REAL, net_pnl REAL, {COLS})")
conn.execute(f"CREATE TABLE trades (trade_id TEXT, strategy_id TEXT, slot TEXT, tp_mode TEXT, sl_order_id TEXT, {COLS})")


def row(table, **r):
    conn.execute(f"INSERT INTO {table} ({','.join(r)}) VALUES ({','.join('?' * len(r))})", tuple(r.values()))


T0 = 1766640000
leg = dict(sl_price=112.0, tp_price=16.0, qty=650, symbol=CE, entry_time=T0, entry_price=80.0, group_id="g1", trade_class="L1", created_at=T0)
for i, (why, d) in enumerate((("NEXT_OPEN", "SHORT"), ("L2ADJ_TRAIL", "LONG"), ("KILL", "SHORT"), ("BROKER_EXIT", "SHORT"), (None, "SHORT"))):
    shut = {} if why is None else dict(exit_time=T0 + 600, exit_price=40.0, exit_reason=why)
    row("paper_trades", paper_trade_id=f"p{i}", strategy_name="IC_V2", trade_mode="PAPER", side="CE", lots=10, lot_size=65, pnl_value=26000.0, total_charges=50.0, net_pnl=25950.0,
        state="OPEN" if why is None else "CLOSED", trade_direction=d, **{**leg, **shut})
    row("trades", trade_id=f"t{i}", strategy_id="IC_V2", slot="L1", tp_mode="MANUAL", sl_order_id="998877", state="PROTECTED" if why is None else "CLOSED", trade_direction=d, **{**leg, **shut})
row("paper_trades", paper_trade_id="old", strategy_name="SCALP_V1", trade_mode="PAPER", side="CE", lots=1, lot_size=65, pnl_value=-2080.0, total_charges=50.0, net_pnl=-2130.0, state="CLOSED",
    trade_direction="LONG", **{**leg, "exit_time": T0 + 60, "exit_price": 112.0, "exit_reason": "SL"})          # sold, but stored without its side
conn.commit()
P.get_conn = lambda: conn
P.write_audit_log = lambda *a: None
H.DB_PATH = DB
ASKED = [("/paper_trades", {}), ("/trades/history", dict(from_ts=T0 - 60, to_ts=T0 + 9999, strategy_id="IC_V2")), ("/trades/history", dict(from_ts=T0 - 60, to_ts=None, strategy_id=None, day_by="exit"))]
as_("admin")
adm = [web(u, **q) for u, q in ASKED]
as_("standard")
std = [web(u, **q) for u, q in ASKED]
flat = lambda a: a["open"] + a["closed"] if isinstance(a, dict) else a   # noqa: E731
key = lambda t: t.get("paper_trade_id") or t.get("trade_id")   # noqa: E731
check("TC-UIRUL-0042 the admin's pages get what the functions below them give, stops and reasons included",
      adm[0] == json.loads(json.dumps(P.get_paper_trades())) and all(len(flat(a)) >= 5 and "NEXT_OPEN" in str(a) and all(t["sl_price"] == 112.0 for t in flat(a)) for a in adm), [len(flat(a)) for a in adm])
check("TC-UIRUL-0042 a standard licence gets no stop, no target and no leg role", not any(k in t for a in std for t in flat(a) for k in ("sl_price", "tp_price", "rr", "tp_mode", "trade_class", "slot")), flat(std[0])[:1])
check("TC-UIRUL-0042 ... and only the endings that name no rule", {t["exit_reason"] for a in std for t in flat(a)} == {None, "CLOSED", "KILL", "BROKER_EXIT"}, {t["exit_reason"] for a in std for t in flat(a)})
OWN = ("symbol", "qty", "entry_time", "entry_price", "exit_time", "exit_price", "pnl_value", "total_charges", "net_pnl", "state", "group_id", "sl_order_id", "lots", "side")
check("TC-UIRUL-0042 the user's own figures are the same, row by row",
      all([[t.get(k) for k in OWN] for t in flat(a)] == [[t.get(k) for k in OWN] for t in flat(s)] and [key(t) for t in flat(a)] == [key(t) for t in flat(s)] for a, s in zip(adm, std)))
old = next(t for t in std[0]["closed"] if t["paper_trade_id"] == "old")
check("TC-UIRUL-0042 an old sold leg that was stored as bought is still a sold one without its stop", old["trade_direction"] == "SHORT" and next(t for t in adm[0]["closed"] if t["paper_trade_id"] == "old")["trade_direction"] == "LONG", old)
check("TC-UIRUL-0042 the Statement and the trade replay still read the stops", all(t["sl_price"] == 112.0 for t in flat(P.get_paper_trades())))
check("TC-UIRUL-0042 the route still takes its questions (days, strategy), and /trades/today answers", {"from_ts", "to_ts", "strategy_id", "day_by"} <= {q.name for q in ROUTES["/trades/history", "GET"].dependant.query_params}
      and web("/trades/history", from_ts=T0 + 9999, to_ts=None, strategy_id=None) == [] and isinstance(web("/trades/today"), list))

print()
print(f"FAILED {len(FAILS)}:" if FAILS else "ALL PASSED", *FAILS, sep="\n  " if FAILS else " ")
sys.exit(1 if FAILS else 0)
