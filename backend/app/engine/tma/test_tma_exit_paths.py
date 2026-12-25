# backend/app/engine/tma/test_tma_exit_paths.py
#
# ── EXIT_STATE_MACHINE_20261026 ── TMA_V1 shares TMA_V2's exit path line for
# line, so it runs the SAME 2026-10-26 incident replay (see
# tma2/test_tma2_exit_paths.py for the scenarios). Only identity, table and
# config shape (c1.sell / c1.buy) differ.
# Run standalone:  python3 test_tma_exit_paths.py
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from app.engine.tma import tma_trade_manager as TM               # noqa: E402
from app.engine.tma import tma_gtt_monitor as GM                 # noqa: E402
# ── STRICT_READS_ALL_20261115 ── the monitor infers nothing outside the
# derivatives session; these scenarios are in-session ones whatever the
# wall clock says when the suite runs.
from app.execution import broker_truth as _BT_SESSION            # noqa: E402
_BT_SESSION.session_open = lambda: True
from app.engine.tma.tma_common import TMARepo                    # noqa: E402
from app.engine.tma2 import test_tma2_exit_paths as T            # noqa: E402

T.configure(TM=TM, GM=GM, Manager=TM.TMATradeManager, Repo=TMARepo,
            Monitor=GM.TMAGTTMonitor, table="tma_trades",
            cfg=lambda main, hedge: {"c1": {"sell": main, "buy": hedge,
                                            "max_trades_per_day": 0}})


# ── ACCOUNT_GUARD_20261224 ── what Tomahawk does and Timberwolf does not (DEF-302)
def test_closed_by_hand_beside_another():
    m, br, clock, db = T._setup()
    undo = T._beside(br, T.SHORT, T.HEDGE)
    br.net = {T.SHORT: 0, T.HEDGE: 0}                        # the user has closed everything in Kite
    try:
        m._exit_group(dict(T.SL_RES), forced=True)
        m.on_minute(T.session_ts(9, 31), None, None)
    finally:
        undo()
    T.check("TC-ACCG-0296 everything was closed by hand in Kite, another strategy still has the same contracts in its book: no order goes out",
            not br.orders and m.group is None, (br.net, br.orders))


def test_stop_of_an_earlier_day():
    m, br, clock, db = T._setup()
    _BT_SESSION.reset_app_orders()
    m.group["sell"].update(gtt_id="77", sl=179.03)
    br.gtt_last_state = lambda gid: "triggered"
    br.gtts = [{"id": "77", "status": "triggered", "orders": [{"result": {"order_result": {"order_id": "YESTERDAY"}}}]}]
    m._exit_group(dict(T.SL_RES), forced=True)
    T.check("TC-ACCG-0297 its stop fired on an earlier day and that order came to nothing: the exit goes out at once",
            br.net == {T.SHORT: 0, T.HEDGE: 0} and T._lots(br, T.SHORT) == [65] and m.group is None, (br.net, br.orders))


T.ALL_TESTS += (test_closed_by_hand_beside_another, test_stop_of_an_earlier_day)

if __name__ == "__main__":
    T.run_all("TMA_V1")
