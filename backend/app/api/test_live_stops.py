# backend/app/api/test_live_stops.py — ── UI_CHECK_20261228 ── (TD-393; DEF-354, DEF-355)
# The pages show a condor's stop as the running strategy has it, and never say "no stop order" when nobody could be asked.
#   cd backend && PYTHONPATH=$PWD python3 app/api/test_live_stops.py
import os
import sqlite3
import sys
import tempfile
from types import SimpleNamespace as NS

os.environ["HOME"] = tempfile.mkdtemp(prefix="live_stops_")
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
import app.api.live_stops as LS   # noqa: E402
from app.engine.ic.ic_live_core import LegCore   # noqa: E402

OK, FAILS = [0], []


def check(n, c, d=""):
    if c:
        OK[0] += 1; print(f"  PASS  {n}")
    else:
        FAILS.append(n); print(f"  FAIL  {n}  [{str(d)[:400]}]")


class Manager:                       # what live_stops asks of the real ICGroupManager
    def __init__(self, legs, rt):
        self.legs, self.rt = legs, rt

    def current_group(self):
        return NS(open_legs=lambda: self.legs)

    def leg_runtime(self, leg_id):
        return self.rt[leg_id]


def leg(i, sl, repinned=False):
    x = LegCore(leg_id=i, action="SELL", opt_type="CE")
    x.sl, x.mtc_repinned = sl, repinned
    return x


RUNNING = {"IC_V2": Manager([leg("L1", 101.5), leg("L3", None), leg("L4", 90.0)],
                            {"L1": {"db_id": "a", "gtt_ids": [777001]}, "L3": {"db_id": "w", "gtt_ids": []}, "L4": {"db_id": "ph", "gtt_ids": [5], "phantom": True}})}
LS._manager = RUNNING.get
row = lambda i, sid="IC_V2", **k: {"trade_id": i, "strategy_id": sid, "state": "PROTECTED", "sl_price": 150.0, "entry_price": 101.5, "sl_order_id": None, **k}

print("── TC-UICHK-0021 an open condor leg")
a, w, ph, gone = LS.put_in([row("a"), row("w", sl_price=0), row("ph"), row("nobody")])
check("the stop and its order as they are now", (a["sl_price"], a["stop_now"], a["sl_order_id"], a["order_known"]) == (101.5, True, "777001", True), a)
check("a wing has no stop and keeps none", w["sl_price"] == 0 and w["order_known"] and "stop_now" not in w, w)
check("a leg the strategy does not hold at the broker, or does not know: nobody can say", ph["order_known"] is False and gone["order_known"] is False and ph["sl_price"] == 150.0, (ph, gone))
p = LS.put_in([{"paper_trade_id": "a", "strategy_name": "IC_V2", "state": "OPEN", "sl_price": 150.0}])[0]
check("a paper row is found by its own id", p["sl_price"] == 101.5 and p["stop_now"], p)

RUNNING["IC_V4"] = Manager([leg("L1", 130.0), leg("L2", 100.0, True), leg("L3", 130.0)], {
    "L1": {"db_id": "h", "gtt_ids": [8], "backstop": 155.0}, "L2": {"db_id": "m", "gtt_ids": [9], "backstop": 155.0}, "L3": {"db_id": "n", "gtt_ids": [], "backstop": 155.0}})
h, m, n = LS.put_in([row("h", "IC_V4"), row("m", "IC_V4"), row("n", "IC_V4")])
check("Icefield's order waits at a wider level than the stop: that level comes with it", (h["sl_price"], h.get("order_sl")) == (130.0, 155.0), h)
check("not once the stop has moved to the entry price, and not without an order", "order_sl" not in m and m["sl_price"] == 100.0 and "order_sl" not in n, (m, n))
del RUNNING["IC_V4"]

print("── TC-UICHK-0022 nobody can be asked")
off = LS.put_in([row("a", "IC_V4")])[0]
check("the strategy is not running: the stored stop stays, no claim about an order", off["sl_price"] == 150.0 and off["order_known"] is False and "stop_now" not in off, off)
RUNNING["IC_V1"] = Manager(None, {})
bad = LS.put_in([row("a", "IC_V1")])[0]
check("reading it fails: the same, and nothing is raised", bad["order_known"] is False and bad["sl_price"] == 150.0, bad)
other = row("x", "TMA_V2")
check("any other strategy's row stays exactly as it was", LS.put_in([dict(other)])[0] == other)

print("── TC-UICHK-0023 a closed leg")
c, s = LS.put_in([row("a", state="CLOSED", exit_time=5, exit_reason="MTC_COST"), row("a", state="CLOSED", exit_time=5, exit_reason="SL")])
check("closed by the stop that had moved to its entry price: that price", c["sl_price"] == 101.5 and c["stop_now"], c)
check("closed at its first stop: untouched", s["sl_price"] == 150.0 and "stop_now" not in s and "order_known" not in s, s)

print("── TC-UICHK-0024 the real readers")
import app.api.trade_history_routes as TH   # noqa: E402
TH._query_trades = lambda *a: [row("a")]
TH._query_trades_by_exit = lambda *a: [row("a")]
TH._with_charges = lambda rows: rows
check("Analytics, by entry, by exit and today", all(r[0]["sl_price"] == 101.5 and r[0]["sl_order_id"] == "777001" for r in (
    TH.get_trade_history(None, None, None), TH.get_trade_history(None, None, None, day_by="exit"), TH.get_today_trades())))
from app.backtest.replay import live_replay as LR   # noqa: E402
check("the trade's own chart", LR._rows_analytics()[0]["sl_price"] == 101.5)
import app.monitor.snapshot as SN   # noqa: E402
db = os.path.join(tempfile.mkdtemp(prefix="live_stops_"), "app.db")
with sqlite3.connect(db) as con:
    con.executescript("""CREATE TABLE trades (trade_id TEXT, strategy_id TEXT, sl_price REAL, tp_price REAL, exit_time INTEGER);
      INSERT INTO trades VALUES ('a','IC_V2',150.0,0,NULL), ('old','IC_V2',99.0,0,NULL);""")
lv = SN._levels(NS(_db_path=lambda: db), "IC_V2")
check("the Fleet Monitor; a row the strategy does not know keeps its stored stop", lv["LIVE:a"][0] == 101.5 and lv["LIVE:old"][0] == 99.0, lv)
from app.backtest.replay import waiting as WT   # noqa: E402
bar = WT._bar("X", "x", 100, None, 100, 95, short_option=True)
check("TC-UICHK-0025 a sold leg whose stop moved to its entry price keeps its bar, from the stop down to 0", (bar["sl"], bar["tp"], bar["ltp"]) == (100, 0, 95), bar)
check("TC-UICHK-0025 a bought leg with its stop at the entry still has none, any other sold leg the one it had", WT._bar("X", "x", 100, None, 100, 95) is None and WT._bar("X", "x", 130, None, 100, 95, short_option=True)["sl"] == 130)
from app.api.standard_view import plain_trade   # noqa: E402
check("a standard licence gets no word of it", not {"stop_now", "order_known", "order_sl", "sl_price"} & set(plain_trade(dict(LS.put_in([row("a")])[0], order_sl=155.0))))

print(f"\n{OK[0]} passed, {len(FAILS)} failed")
sys.exit(1 if FAILS else 0)
