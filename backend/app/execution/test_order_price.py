# backend/app/execution/test_order_price.py
#
# ── HA_LIVE_ORDERS_20261217 ── (DEF-207, TD-268) place_buy / place_market_sell
# take an optional price=: the caller's own LIMIT (HA_V1 buys at its LTP × 1.03
# and exits at its LTP × 0.97). The REAL ZerodhaOrderExecutor and ExecutionRouter
# with a fake Kite that records every call.
#   TC-EXEC-0324  place_buy(price=P): LIMIT BUY at P on the 0.05 tick, NRML, NFO,
#                 tagged, no LTP read; no price → LTP × 1.01 exactly as before
#   TC-EXEC-0325  place_market_sell(price=P): the same for the exit; no price →
#                 LTP × 0.99 exactly as before
#   TC-EXEC-0326  a price that is not a number above zero (0, −5, NaN, ∞, text, one
#                 that rounds to 0) is refused before anything is sent; the
#                 lot check still applies with a price, and the Trading switch to the
#                 buy only (PAUSE_EXITS_20261224, DEF-243: OFF stops new trades, never exits)
#   TC-EXEC-0327  ExecutionRouter: no price → the exact call as before (an executor
#                 or fake without price= keeps working); a price reaches Zerodha; an
#                 executor without price= (Angel) still gets the order, the price
#                 dropped with an audit line
# Run:  cd backend && PYTHONPATH=$PWD python3 app/execution/test_order_price.py
import inspect
import os
import sys
import types
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
os.environ.setdefault("SCALP_TEST_MODE", "1")

import app.event_bus.audit_logger as AL                               # noqa: E402
LOG = []
AL.write_audit_log = lambda m: LOG.append(m)
import app.execution.zerodha_executor as ZE                           # noqa: E402
ZE.write_audit_log = lambda m: LOG.append(m)
from app.execution.execution_router import ExecutionRouter            # noqa: E402
from app.execution.angel_executor import AngelOneExecutor             # noqa: E402
from app.marketdata.ltp_store import LTPStore                         # noqa: E402

FAILS = []
S = "NIFTY26D2325900CE"


def check(name, cond, detail=""):
    print(f"[{'ok  ' if cond else 'MISS'}] {name}" + (f"\n         -> {detail}" if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


class Kite:
    VARIETY_REGULAR, EXCHANGE_NFO, ORDER_TYPE_LIMIT = "regular", "NFO", "LIMIT"
    TRANSACTION_TYPE_BUY, TRANSACTION_TYPE_SELL, PRODUCT_NRML = "BUY", "SELL", "NRML"
    api_key, access_token = "k", "t"

    def __init__(self):
        self.book, self.ltp_calls, self.px = [], 0, {}

    def place_order(self, **kw):
        self.book.append(dict(kw))
        return f"O{len(self.book)}"

    def orders(self):
        return [dict(o, order_id=f"O{i + 1}", status="OPEN") for i, o in enumerate(self.book)]

    def ltp(self, *keys):
        self.ltp_calls += 1
        return {k: {"last_price": self.px[k.split(":", 1)[1]]}
                for k in keys if k.split(":", 1)[1] in self.px}


def executor(on=True, lot=65):
    k = Kite()
    ZE._load_relay_config = lambda: None
    bm = types.SimpleNamespace(is_trade_ready=lambda: True, refresh=lambda: None,
                               get_trade_kite=lambda: k, get_data_kite=lambda: k)
    ex = ZE.ZerodhaOrderExecutor(bm)

    def gate():
        if not on:
            raise ZE.TradingDisabledError("TRADING_DISABLED (executor gate)")
    ex._ensure_trading_enabled = gate
    ex._instrument_cache[S] = lot
    return ex, k


def fresh_store():
    """No stored tick for S: a price the executor needs comes from REST (counted)."""
    LTPStore._prices.pop(S, None)


# ── TC-EXEC-0324 ──────────────────────────────────────────────────────────────
def t_buy_price():
    fresh_store()
    ex, k = executor()
    LOG.clear()
    res = ex.place_buy(S, 0, 65, price=89.97)
    o = k.book[-1] if k.book else {}
    check("TC-EXEC-0324 place_buy(price=89.97): one LIMIT BUY at 89.95 (on the tick), NRML, NFO",
          len(k.book) == 1 and (o.get("transaction_type"), o.get("order_type"), o.get("product"),
                                o.get("exchange"), o.get("quantity"), o.get("price"))
          == ("BUY", "LIMIT", "NRML", "NFO", 65, 89.95), k.book)
    check("TC-EXEC-0324b …tagged (ORDER_ONCE), answered (order id, 0.0, qty) as before",
          bool(o.get("tag")) and res == ("O1", 0.0, 65), (o, res))
    check("TC-EXEC-0324c …no LTP read: the caller priced it (the audit line says so)",
          k.ltp_calls == 0 and any("caller_limit=89.97" in m and "limit=89.95" in m for m in LOG),
          (k.ltp_calls, LOG))
    fresh_store()
    ex, k = executor()
    k.px[S] = 87.35
    LOG.clear()
    ex.place_buy(S, 0, 65)
    check("TC-EXEC-0324d no price → LTP × 1.01 exactly as before (87.35 → 88.20), same audit line",
          k.book[-1]["price"] == 88.2 and any(m.startswith(f"[ZERODHA-BUY] {S} qty=65 ltp=87.35 limit=88.2")
                                              for m in LOG), (k.book, LOG))


# ── TC-EXEC-0325 ──────────────────────────────────────────────────────────────
def t_sell_price():
    fresh_store()
    ex, k = executor()
    LOG.clear()
    res = ex.place_market_sell(S, 65, price=81.58)
    o = k.book[-1] if k.book else {}
    check("TC-EXEC-0325 place_market_sell(price=81.58): one LIMIT SELL at 81.60, NRML, NFO",
          len(k.book) == 1 and (o.get("transaction_type"), o.get("order_type"), o.get("product"),
                                o.get("exchange"), o.get("quantity"), o.get("price"))
          == ("SELL", "LIMIT", "NRML", "NFO", 65, 81.6), k.book)
    check("TC-EXEC-0325b …tagged, the order id answered as before, no LTP read",
          bool(o.get("tag")) and res == "O1" and k.ltp_calls == 0
          and any("caller_limit=81.58" in m for m in LOG), (o, res, k.ltp_calls))
    fresh_store()
    ex, k = executor()
    k.px[S] = 84.10
    LOG.clear()
    ex.place_market_sell(S, 65)
    check("TC-EXEC-0325c no price → LTP × 0.99 exactly as before (84.10 → 83.25), same audit line",
          k.book[-1]["price"] == 83.25 and any(m.startswith(f"[ZERODHA-SELL] {S} qty=65 ltp=84.1 limit=83.25")
                                               for m in LOG), (k.book, LOG))


# ── TC-EXEC-0326 ──────────────────────────────────────────────────────────────
def t_bad_price():
    bad = []
    for p in (0, -5, float("nan"), float("inf"), "abc", 0.01):
        for name, call, code in (("place_buy", lambda ex: ex.place_buy(S, 0, 65, price=p), "INVALID_PRICE "),
                                 ("place_market_sell", lambda ex: ex.place_market_sell(S, 65, price=p),
                                  "INVALID_PRICE_FOR_SELL ")):
            ex, k = executor()
            try:
                call(ex)
                bad.append((name, p, "sent"))
            except RuntimeError as e:
                if not str(e).startswith(code) or k.book:
                    bad.append((name, p, str(e), k.book))
    check("TC-EXEC-0326 a price of 0, −5, NaN, ∞, text or one that rounds to 0 is refused "
          "(INVALID_PRICE…) and nothing is sent", not bad, bad)
    # ── PAUSE_EXITS_20261224 ── (DEF-243) OFF used to refuse the exit as well
    ex, k = executor(on=False)
    refused = []
    for call in (lambda: ex.place_buy(S, 0, 65, price=90), lambda: ex.place_market_sell(S, 65, price=80)):
        try:
            call()
        except ZE.TradingDisabledError:
            refused.append(True)
    check("TC-EXEC-0326b …the Trading switch OFF, with a price: the buy is refused, the exit sell is sent",
          len(refused) == 1 and [(o["transaction_type"], o["price"]) for o in k.book] == [("SELL", 80.0)],
          (refused, k.book))
    ex, k = executor()
    msgs = []
    for call in (lambda: ex.place_buy(S, 0, 60, price=90), lambda: ex.place_market_sell(S, 60, price=80)):
        try:
            call()
        except RuntimeError as e:
            msgs.append(str(e))
    check("TC-EXEC-0326c …and so does the lot check (60 is not a lot of 65): refused, nothing sent",
          len(msgs) == 2 and all("INVALID_QTY" in m for m in msgs) and not k.book, (msgs, k.book))


# ── TC-EXEC-0327 ──────────────────────────────────────────────────────────────
class OldShape:
    """An executor (or a test fake) written before price= existed."""
    def __init__(self):
        self.calls = []

    def place_buy(self, symbol, token, qty):
        self.calls.append(("place_buy", symbol, token, qty))
        return ("F1", 0.0, qty)

    def place_market_sell(self, symbol, qty):
        self.calls.append(("place_market_sell", symbol, qty))
        return "F2"


def t_router():
    f = OldShape()
    r = ExecutionRouter(f)
    a, b = r.place_buy(S, 0, 65), r.place_market_sell(S, 65)
    check("TC-EXEC-0327 router, no price → the exact call as before (an executor without price= works)",
          f.calls == [("place_buy", S, 0, 65), ("place_market_sell", S, 65)]
          and a == ("F1", 0.0, 65) and b == "F2", f.calls)
    ex, k = executor()
    r = ExecutionRouter(ex)
    r.place_buy(symbol=S, token=0, qty=65, price=89.95)
    r.place_market_sell(symbol=S, qty=65, price=81.6)
    check("TC-EXEC-0327b router, a price → it reaches Zerodha: BUY at 89.95, SELL at 81.60",
          [(o["transaction_type"], o["price"]) for o in k.book] == [("BUY", 89.95), ("SELL", 81.6)], k.book)
    LOG.clear()
    f = OldShape()
    r = ExecutionRouter(f)
    a, b = r.place_buy(symbol=S, token=0, qty=65, price=89.95), r.place_market_sell(symbol=S, qty=65, price=81.6)
    check("TC-EXEC-0327c router, a price to an executor without price= → the order still goes "
          "(at that broker's own limit), the price dropped with an audit line",
          f.calls == [("place_buy", S, 0, 65), ("place_market_sell", S, 65)] and a == ("F1", 0.0, 65)
          and b == "F2" and sum("does not accept ['price']" in m for m in LOG) == 2, (f.calls, LOG))
    pa = inspect.signature(AngelOneExecutor.place_buy).parameters
    ps = inspect.signature(AngelOneExecutor.place_market_sell).parameters
    check("TC-EXEC-0327d …which is Angel One's case today (its place_buy / place_market_sell take no price)",
          "price" not in pa and "price" not in ps, (list(pa), list(ps)))


if __name__ == "__main__":
    for fn in (t_buy_price, t_sell_price, t_bad_price, t_router):
        try:
            fn()
        except Exception as e:                       # a crash is a failure, never a pass
            import traceback
            traceback.print_exc()
            check(f"{fn.__name__} ran without raising", False, repr(e))
    print(f"\n{'FAIL' if FAILS else 'PASS'}: order price — {len(FAILS)} failing")
    sys.exit(1 if FAILS else 0)
