# backend/app/engine/emc/ember_manager.py
#
# ── EMBER_F_20270101 ── (TD-438) EMC_V1 "Ember", Edition F: fills, rows, alerts and the KILL path, PAPER and LIVE.
#
# The decisions are EmberDay's (ember_live.py, the backtest's own functions) and the engine's; this class books them. It is Sphinx's
# manager (snx_v1/sphinx_manager.py) with Ember's own names, ways in and lots, and so are its real orders (snx_v1/sphinx_orders.py) and
# the stop of a real trade as an order at Zerodha (snx_v1/sphinx_stop.py): one option is bought and sold again, one trade at a time, and
# what those files say of a real order holds here word for word. LIVE has no lock and no limit of its own.
#   * rows: group_id "EMC", trade_class = the way in (pause, trend, turn, trap, morning), candle_ts = the signal minute's candle,
#     sl_price = the stop, tp_price = the target (0 = none);
#   * its notes about real orders: state/emc_v1_buy.json, emc_v1_sale.json, emc_v1_kill.json, emc_v1_stop.json;
#   * which exchange an order, a price or the charges belong to is read from the option's symbol everywhere: NIFTY is NSE's (NFO), Sensex
#     BSE's (BFO).
from __future__ import annotations

from typing import Optional, Tuple

from app.backtest.engine.dte_lots import lots_for_day, parse_dte_lot_mult
from app.engine.snx_v1.sphinx_manager import SphinxManager

STRATEGY_ID = "EMC_V1"
GROUP = "EMC"
INDEX_LOT = {"N": 65, "S": 25}     # units a lot, only when neither Settings nor the contract says it (Sensex: 25 from the contract of 7 Jan 2027 on)
LEG_WORDS = {"pause": "Pause", "trend": "Trend", "turn": "Turn", "trap": "Trap", "morning": "Morning put"}
EXIT_WORDS = {"SL": "stop", "TP": "target", "READING": "signal gone", "XOVER": "averages crossed back", "INDEX_SL": "index went against it",
              "INDEX_TP": "index went far enough", "TIME": "90 minutes over", "EOD": "end of day", "KILL": "KILL", "MANUAL": "closed by hand",
              "STALE": "stale row", "BROKER_FLAT": "closed at Zerodha already", "EXPIRED": "settled by the exchange"}      # ── ORDER_FAULTS_20270101 ──
LATE_OUT_M = 1                     # 09:16: an option of an earlier session that could not be sold then


class EmberManager(SphinxManager):
    """One instance per process. The engine calls open_trade / close_trade; the state route reads pos and day_stats;
    kill_switch calls kill_adapter()."""

    SID, TAG, NAME = STRATEGY_ID, "EMC", "Ember"
    GROUP, LEG_WORDS, EXIT_WORDS, INDEX_LOT = GROUP, LEG_WORDS, EXIT_WORDS, INDEX_LOT["N"]
    ALONE = True                   # the NIFTY sellers hold bought options in the same weekly contracts, and Sphinx buys Sensex options
    left: Optional[int] = None     # sessions left to the end of the contract traded today; the engine sets it when the day starts

    @staticmethod
    def _carried_at(leg: str) -> int:
        return LATE_OUT_M

    @staticmethod
    def _leg_of(r: dict) -> str:
        """A row of the editions before, which had one way in: it went by the same averages as the trend."""
        return "trend"

    def lots_now(self, cfg: Optional[dict] = None) -> Tuple[int, str]:
        """(lots, what made them: dte_lots.lots_for_day) of a buy made now. Settings are read at every buy, as the question before LIVE says. 0 = no trades on this day."""
        c = self.cfg() if cfg is None else cfg
        return lots_for_day(max(1, int(c.get("lots") or 1)), parse_dte_lot_mult(c.get("dte_lot_mult")), self.left)

    def qty(self, lot: Optional[int] = None, cfg: Optional[dict] = None) -> Tuple[int, int, int]:
        lots, size = self.lots_now(cfg)[0], int(lot or 0) or self.INDEX_LOT      # ── ONE_READ_20270101 ── 0 lots: open_trade buys nothing. WAS: 1 lot
        return lots, size, lots * size
