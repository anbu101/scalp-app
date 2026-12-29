# backend/app/engine/bb_v3/beacon_manager.py
#
# ── BB3_PAPER_20261226 ── (TD-370) BB_V3 "Beacon": fills, rows, alerts and the KILL path. ── BB3_LIVE_20261229 ── (TD-409) PAPER and LIVE.
#
# The decisions are LiveDay's (beacon_live.py, the backtest's own functions) and the engine's; this class books them. It is Sphinx's
# manager (snx_v1/sphinx_manager.py) with Beacon's own names, legs, lot and buying price, and so are its real orders
# (snx_v1/sphinx_orders.py): one option is bought and sold again, one trade at a time, and what those two files say of a real order
# holds here word for word. Until 29 Dec 2026 Beacon had a manager of its own that refused LIVE.
#   * rows: group_id "BB3", trade_class = the leg (call, put, weekend), candle_ts = the signal minute's candle, sl_price = the stop
#     (0 for the weekend call), no target;
#   * its notes about real orders: state/bb_v3_buy.json, bb_v3_sale.json, bb_v3_kill.json.
# Against the backtest: (1) the paper fill is the price of the moment (the backtest pays the next minute's close + Rs 2; its "live"
# mode the next minute's open), a real buy is a limit order at the best offer (_buy_kw); (2) the stop sells at the first price seen
# at or under it, looked at every 2 seconds (the backtest: at the stop); (3) while the app is closed nothing watches a paper trade.
# ── SNX_BROKER_STOP_20261229 ── A real one has its stop as an order at Zerodha too (snx_v1/sphinx_stop.py).
from __future__ import annotations

from app.engine.bb_v3 import beacon_core as core
from app.engine.bb_v3.beacon_core import mm
from app.engine.snx_v1 import sphinx_manager as _base
from app.engine.snx_v1.sphinx_manager import SphinxManager

STRATEGY_ID = "BB_V3"
GROUP = "BB3"
INDEX_LOT = 30                     # BankNifty units a lot, only when neither Settings nor the contract says it
LEG_WORDS = {"call": "Call", "put": "Put", "weekend": "Weekend call"}
EXIT_WORDS = {"SL": "stop", "XOVER": "SuperTrend exit", "SLOW": "slow exit", "EOD": "15:20 square-off",
              "WEEKEND": "09:20 sale of the weekend call", "KILL": "KILL", "MANUAL": "closed by hand", "STALE": "stale row",
              "BROKER_FLAT": "closed at Zerodha already"}
LATE_OUT_M = 1                     # 09:16: a call or put of an earlier session that could not be sold then
PAY_UP = 0.03                      # a real buy pays at most so much over the last trade


class BeaconManager(SphinxManager):
    """One instance per process. The engine calls open_trade / close_trade; the state route reads pos and day_stats;
    kill_switch calls kill_adapter()."""

    SID, TAG, NAME = STRATEGY_ID, "BB3", "Beacon"
    GROUP, LEG_WORDS, EXIT_WORDS, INDEX_LOT = GROUP, LEG_WORDS, EXIT_WORDS, INDEX_LOT
    ALONE = True                       # ── LIVE_DAY1_20261229 ── Bobbin and Baobab buy BankNifty options too: a sale asks Zerodha how many units the
                                       # account holds, and in a shared contract it could sell theirs, so a contract they hold is not bought

    def _carried_at(self, leg: str) -> int:
        """The minute an option of an earlier session is sold at: the weekend call 09:20 (Settings), a call or put that should not be there 09:16."""
        if leg != "weekend":
            return LATE_OUT_M
        try:
            return mm(str(self.cfg().get("weekend_sell") or core.DEFAULTS["weekend"]["sell"]))
        except Exception:
            return mm(core.DEFAULTS["weekend"]["sell"])

    @staticmethod
    def _leg_of(r: dict) -> str:
        return "call" if r.get("side") == "CE" else "put"

    def _buy_kw(self, b: dict) -> dict:
        """The limit of a real buy. Its options are 5 to 10 strikes in the money and trade a few times a minute: the last trade + 1%
        (place_buy's own price) can stand under the best offer and buy nothing. So: 1% over the best offer, at most PAY_UP over the
        last trade. Without a price of its own place_buy prices it as before."""
        f = getattr(self.executor, "fresh_buy_entry_limit", None)
        try:
            got = f(b["symbol"]) if callable(f) else None              # (its limit, what it is worked out from, "ask" = the best offer)
            ask, last = float(got[1]) if got and got[2] == "ask" else 0.0, float(b.get("ltp") or 0)
        except Exception as e:
            _base.write_audit_log(f"[BB3][BUY_PRICE] {b['symbol']}: {e!r}")
            return {}
        if ask <= 0 or last <= 0:
            return {}
        px = min(ask * 1.01, last * (1 + PAY_UP))
        _base.write_audit_log(f"[BB3][BUY_PRICE] {b['symbol']}: best offer {ask}, last trade {last}, limit {px:.2f}")
        return {"price": round(px, 2)}
