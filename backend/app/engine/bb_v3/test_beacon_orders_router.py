#!/usr/bin/env python3
# backend/app/engine/bb_v3/test_beacon_orders_router.py — ── LIVE_DAY1_20261229 ── (TD-409) TC-BB3-0154…0158
#
# Beacon's real orders through the app's own code, end to end: BeaconEngine -> BeaconManager -> StrategyExecutor -> ExecutionRouter ->
# ZerodhaOrderExecutor -> relay (its HTTP is a stand-in) -> a stand-in for Zerodha with a list of orders. What goes out for a BankNifty
# option (exchange, product, size, limit, tag), a lost answer, a refusal, a sale in part. The many ways an order can go wrong are
# Sphinx's suite (snx_v1/test_sphinx_orders_chain.py: the same order code). Throw-away HOME, no network, no broker.
#
#   python3 backend/app/engine/bb_v3/test_beacon_orders_router.py
import json
import shutil
import sys
import types
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

import app.engine.bb_v3.test_beacon_engine as T                                  # noqa: E402  (its market, clock, paper book, throw-away HOME)
from app.engine.bb_v3.test_beacon_engine import ALERTS, CLOCK, DAYS, FLAT, MG, SYM, TOK, FakeKite, at, build, check, rows  # noqa: E402
import app.execution.strategy_executor as SE                                     # noqa: E402
import app.execution.zerodha_executor as ZE                                      # noqa: E402
from app.execution import broker_truth as BT, instance_guard as IG, order_notes as ON      # noqa: E402
from app.execution.execution_router import ExecutionRouter                       # noqa: E402
from app.marketdata.ltp_store import LTPStore                                    # noqa: E402

IG.start_poll = lambda *a, **k: None                                             # the app's watch over late orders has its own thread: not on this clock
BT.DB_FALLBACK = False
D = DAYS[16]
CE = next(s for (e, K, side), s in SYM.items() if side == "CE" and e == T.BY_DATE[D]["expiry"])
NOTES = [MG.BeaconManager._note_file(w) for w in ("buy", "sale", "kill")]
CUR = {}
naive = lambda t: datetime(1970, 1, 1) + timedelta(seconds=int(t) + 19800)       # noqa: E731


class Zerodha:
    VARIETY_REGULAR, ORDER_TYPE_LIMIT, PRODUCT_NRML, TRANSACTION_TYPE_BUY, TRANSACTION_TYPE_SELL = "regular", "LIMIT", "NRML", "BUY", "SELL"
    api_key, access_token = "k", "t"

    def __init__(self):
        self.book, self.last, self.best = [], 100.0, 101.0

    def new(self, kw, n=None):
        n = kw["quantity"] if n is None else n
        o = dict(order_id=f"26122900{len(self.book) + 1:03d}", tradingsymbol=kw["tradingsymbol"], transaction_type=kw["transaction_type"], quantity=kw["quantity"], price=kw["price"],
                 tag=kw.get("tag"), status="COMPLETE" if n == kw["quantity"] else "OPEN", filled_quantity=n, pending_quantity=kw["quantity"] - n,
                 average_price=(self.best if kw["transaction_type"] == "BUY" else self.last - 1) if n else 0.0, status_message="", order_timestamp=naive(CLOCK.t))
        self.book.append(o)
        return Answer(200, {"order_id": o["order_id"]})

    def orders(self):
        return [dict(o) for o in self.book]

    def held(self):
        return sum(o["filled_quantity"] * (1 if o["transaction_type"] == "BUY" else -1) for o in self.book)

    def positions(self):
        return {"net": [{"tradingsymbol": CE, "exchange": "NFO", "product": "NRML", "quantity": self.held(), "average_price": 100.0, "day_buy_quantity": 0, "day_sell_quantity": 0}] if self.book else [], "day": []}

    def quote(self, k):
        CUR["asked"].append(k)
        return {k: {"last_price": self.last, "depth": {"buy": [{"price": self.last - 1}], "sell": [{"price": self.best}]}}}

    def ltp(self, k):
        return {k: {"last_price": self.last}}


class Answer:
    def __init__(self, code, body):
        self.status_code, self._b, self.ok, self.text = code, body, code < 400, json.dumps(body)

    def json(self):
        return self._b


def relay(url, json=None, headers=None, timeout=None):
    K = CUR["z"]
    if url.endswith("/relay/cancel_order"):
        for o in K.book:
            if o["order_id"] == json["order_id"] and o["status"] == "OPEN":
                o["status"] = "CANCELLED"
        return Answer(200, {"ok": True})
    kw = {k: v for k, v in json.items() if k not in ("api_key", "access_token")}
    CUR["sent"].append(kw)
    how = CUR["how"].pop(0) if CUR["how"] else "fill"
    if how == "refuse":
        return Answer(400, {"error": "Insufficient funds", "kite_exception": "InputException", "code": 400})
    got = K.new(kw, {"fill": None, "third": kw["quantity"] // 3, "lost": None}[how])
    if how == "lost":
        raise ZE.requests.exceptions.ReadTimeout("read timed out")
    return got


def app(*how, lots=3, best=101.0):
    for f in NOTES:
        f.unlink(missing_ok=True)
    BT.reset_app_orders()
    ON._reset_for_tests()
    T.wipe()
    K = Zerodha()
    K.best = best
    CUR.update(z=K, sent=[], how=list(how), asked=[])
    ZE._load_relay_config = lambda: {"relays": [{"url": "http://relay-1", "host": "relay-1", "secret": "s", "is_primary": True}]}
    ze = ZE.ZerodhaOrderExecutor(types.SimpleNamespace(is_trade_ready=lambda: True, refresh=lambda: None, get_trade_kite=lambda: K, get_data_kite=lambda: K))
    ze._ensure_trading_enabled, ze._get_lot_size, ze.EXIT_TICK_FRESH_S = lambda: None, lambda kite, symbol, qty: 30, 1e18
    ex = SE.StrategyExecutor("BB_V3", build=lambda b: ExecutionRouter(ze), resolve=lambda: "ZERODHA", is_open=lambda: 0, pin_path=T.TMP / "pin.json")
    fk = FakeKite(CLOCK)
    fk.old = {CE: (100.0, 5, 99.0)}
    m, e, _ = build(dict(FLAT, trade_execution_mode="LIVE", lots=lots, call_on=False, put_on=False, weekend_on=False), kite=fk)
    m.attach_executor(ex)
    m.sleep = lambda s: setattr(CLOCK, "t", CLOCK.t + s)
    SE._is_live = lambda sid: True
    CLOCK.t = at(D, "11:28")
    for _ in range(90):
        e.tick(CLOCK.t)
        CLOCK.t += 1
    LTPStore.update(CE, 100.0)
    sig = (int(CLOCK.t) // 60 - 1) * 60
    px = m.open_trade(symbol=CE, token=TOK[CE], side="CE", leg="call", ltp=100.0, sig_ts=sig, stop_frac=.15, lot=30)
    return K, m, e, px


def main():
    ZE.requests.post = relay
    print("BB_V3 Beacon: a real order from the engine down to Zerodha")
    K, m, e, px = app()
    s = CUR["sent"][0]
    check("TC-BB3-0154", "the buy that goes out: a limit order on NFO, NRML, 3 lots = 90 units, 1% over the best offer on a price step of 5 paise, with a tag of its own; the best offer was asked for that contract",
          px == 101.0 and (s["exchange"], s["product"], s["transaction_type"], s["quantity"], s["order_type"], s["tradingsymbol"]) == ("NFO", "NRML", "BUY", 90, "LIMIT", CE) and 102.0 <= s["price"] <= 102.05 and
          abs(s["price"] * 20 - round(s["price"] * 20)) < 1e-6 and s.get("tag") and CUR["asked"] == [f"NFO:{CE}"] and m.pos.qty == 90 and abs(m.pos.sl - 101 * .85) < 1e-6 and K.held() == 90, (px, s, CUR["asked"], m.pos))
    m.close_trade(reason="SL")
    check("TC-BB3-0155", "its sale: one order of the same size on NFO; the account ends empty, the row has the real price", len(CUR["sent"]) == 2 and (CUR["sent"][1]["exchange"], CUR["sent"][1]["transaction_type"], CUR["sent"][1]["quantity"]) == ("NFO", "SELL", 90)
          and K.held() == 0 and m.pos is None and rows()[0]["exit_price"] == 99.0, (CUR["sent"], rows()))
    K, m, e, px = app(best=130.0)
    check("TC-BB3-0156", "a best offer far over the last trade is not paid: the limit stays 3% over the last trade", CUR["sent"][0]["price"] == 103.0, CUR["sent"][0])
    K, m, e, px = app("lost")
    for _ in range(60):
        e.tick(CLOCK.t)
        CLOCK.t += 1
    check("TC-BB3-0157", "the answer to the buy is lost: it is found by its tag, bought once, and is the trade with its stop", len(CUR["sent"]) == 1 and K.held() == 90 and m.pos is not None and m.pos.qty == 90 and m.late is None, (CUR["sent"], m.pos, m.late, ALERTS))
    K, m, e, px = app("refuse")
    check("TC-BB3-0158", "Zerodha refuses the buy: no trade, no second order, and it is said with Zerodha's words", px is None and m.pos is None and m.late is None and len(CUR["sent"]) == 1 and K.held() == 0 and rows() == [] and any("Insufficient funds" in str(a) for a in ALERTS), (px, CUR["sent"], ALERTS))

    print(f"\n{'FAILED: ' + ', '.join(T.FAILS) if T.FAILS else 'all passed'}")
    return 1 if T.FAILS else 0


if __name__ == "__main__":
    try:
        rc = main()
    finally:
        shutil.rmtree(T.TMP, ignore_errors=True)
    sys.exit(rc)
