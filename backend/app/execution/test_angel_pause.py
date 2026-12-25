# backend/app/execution/test_angel_pause.py
#
# ── UI_SAY_IT_20261225 ── (DEF-258, TD-356) TRADING PAUSED, WITH A STRATEGY ON ANGEL ONE.
#
# The Trading switch stops NEW live positions. Only Zerodha's executor checked it, so
# a strategy bound to Angel One that leaves the check to the executor (Timberwolf,
# Velvet, Tigris) opened LIVE trades while the whole app said "Trading is paused".
# The REAL AngelOneExecutor behind the REAL ExecutionRouter; only the HTTP call is fake.
#   TC-PAUSE-0039  paused: no new position goes to Angel One (buy, sell, hedge)
#   TC-PAUSE-0040  paused: exits, stops, targets and cancels still go (DEF-243)
#   TC-PAUSE-0041  trading on: the new positions go out exactly as before
# Run:  cd backend && PYTHONPATH=$PWD python3 app/execution/test_angel_pause.py
import os
import sys
import types
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
os.environ.setdefault("SCALP_TEST_MODE", "1")

import app.config.global_loader as GL                                 # noqa: E402
import app.execution.angel_executor as AE                             # noqa: E402
import app.execution.zerodha_executor as ZE                           # noqa: E402
from app.execution.execution_router import ExecutionRouter            # noqa: E402
from app.marketdata.ltp_store import LTPStore                         # noqa: E402

SWITCH = {"trade_on": True}
GL.load_global_config = lambda: dict(SWITCH)                          # never the real config file
AE.write_audit_log = lambda m: None
S = "NIFTY26D2925900PE"
FAILS = []


def check(name, cond, detail=""):
    print(f"[{'ok  ' if cond else 'MISS'}] {name}" + (f"\n         -> {detail}" if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


def angel(on):
    """(the router every strategy trades through, what Angel One was sent)"""
    SWITCH["trade_on"] = on
    LTPStore.update(S, 100.0)
    sent = []
    ex = AE.AngelOneExecutor(types.SimpleNamespace(), resolver=types.SimpleNamespace())
    ex._resolve_symbol_token = lambda symbol: ("NIFTY29DEC2625900PE", "41234")

    def post(url, payload, op):
        sent.append((url.rsplit("/", 1)[1], payload.get("transactiontype"), payload.get("price")))
        return {"status": True, "data": {"orderid": f"A{len(sent)}", "id": f"G{len(sent)}"}}
    ex._post = post
    return ExecutionRouter(ex), sent


ENTRIES = {"buy": lambda r: r.place_buy(S, 41234, 65),
           "sell": lambda r: r.place_sell_entry(S, 41234, 65),
           "hedge": lambda r: r.place_wing_buy(S, 41234, 65)}


def t_paused_entries():
    bad = {}
    for name, call in ENTRIES.items():
        r, sent = angel(on=False)
        try:
            bad[name] = f"accepted: {call(r)!r}, sent {sent}"
        except ZE.TradingDisabledError:
            if sent:
                bad[name] = f"refused, but {sent} had already gone out"
    check("TC-PAUSE-0039 Trading paused, a strategy on Angel One: a new buy, a new sell and a new hedge are "
          "refused before anything is sent", not bad, bad)


def t_paused_exits():
    r, sent = angel(on=False)
    ex = r._executor
    r.place_buy_exit(S, 65, "SL")
    r.place_market_sell(S, 65)
    r.place_limit_buy(S, 65, 12.5, product="NRML")
    ex.place_gtt_sl_only_short(S, 65, 130.0)
    ex.place_gtt_sl_only_long(S, 65, 70.0)
    ex.cancel_order("A1")
    check("TC-PAUSE-0040 Trading paused, a strategy on Angel One: closing a short, closing a long, a waiting "
          "target, both kinds of stop and a cancel still go out",
          [(u, t) for u, t, _ in sent] == [("placeOrder", "BUY"), ("placeOrder", "SELL"), ("placeOrder", "BUY"),
                                           ("createRule", "BUY"), ("createRule", "SELL"), ("cancelOrder", None)],
          sent)


def t_trading_on():
    out = {}
    for name, call in ENTRIES.items():
        r, sent = angel(on=True)
        out[name] = (call(r), sent)
    check("TC-PAUSE-0041 Trading on, a strategy on Angel One: the same three go out at the same prices as before",
          out == {"buy": (("A1", 0.0, 65), [("placeOrder", "BUY", 105.0)]),
                  "sell": (("A1", 0.0, 65), [("placeOrder", "SELL", 95.0)]),
                  "hedge": (("A1", 0.0, 65), [("placeOrder", "BUY", 105.0)])}, out)


if __name__ == "__main__":
    for fn in (t_paused_entries, t_paused_exits, t_trading_on):
        try:
            fn()
        except Exception as e:                       # a crash is a failure, never a pass
            import traceback
            traceback.print_exc()
            check(f"{fn.__name__} ran without raising", False, repr(e))
    print(f"\n{'FAIL' if FAILS else 'PASS'}: Angel One while trading is paused — {len(FAILS)} failing")
    sys.exit(1 if FAILS else 0)
