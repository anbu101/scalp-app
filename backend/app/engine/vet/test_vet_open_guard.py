# backend/app/engine/vet/test_vet_open_guard.py
#
# ── OPEN_GUARD_20261217 ── (TD-266) Velvet (VET_V1) never takes the other side
# of a contract this account holds. The REAL manager, the REAL StrategyExecutor
# facade and ExecutionRouter, on ONE Kite-shaped fake broker shared with
# another book that holds real positions there. Every opening order is recorded
# with the broker's net on that contract just before it; none may reduce one.
#   TC-VET-0403  main SELL: the ATM contract another book holds LONG → one strike
#                further OTM; the other book's long stays whole at the broker
#   TC-VET-0404  hedge wing BUY: the wing another book is SHORT → the next real wing
#   TC-VET-0405  same instant: another strategy's claimed pick (its order not filled
#                yet) is avoided as if it were filled
#   TC-VET-0406  who holds what cannot be read → no entry at all, alerted (never blind)
#   TC-VET-0407  BUY mode: the main BUY on a contract another book is short → next strike
#   TC-VET-0408  far wing: a far wing another book is short is rejected (never bare)
#   TC-VET-0409  an entry given up part-way leaves no claim behind
# Run standalone:  python3 test_vet_open_guard.py
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_vet_e2e as E                                          # noqa: E402
from app.engine.vet.vet_live_core import ENTER                     # noqa: E402
from app.execution import broker_truth as BT                       # noqa: E402
from app.execution.execution_router import ExecutionRouter         # noqa: E402
from app.execution.strategy_executor import StrategyExecutor       # noqa: E402

check = E.check
OPENS = []                     # (strategy, side, symbol, broker net before)
ALERTS = []
ATM_PE, OTM_PE = "NIFTY26OCT24000PE", "NIFTY26OCT23900PE"
WING1, WING2 = "NIFTY26OCT23000PE", "NIFTY26OCT23100PE"
ATM_CE, OTM_CE = "NIFTY26OCT24000CE", "NIFTY26OCT24100CE"


class Rec(ExecutionRouter):
    def __init__(self, kite, sid):
        super().__init__(kite)
        self._k, self._sid = kite, sid

    def _note(self, side, symbol):
        OPENS.append((self._sid, side, symbol, int(self._k.net.get(symbol, 0))))

    def place_buy(self, symbol, token, qty):
        self._note("BUY", symbol)
        return super().place_buy(symbol, token, qty)

    def place_wing_buy(self, symbol, token, qty):
        self._note("BUY", symbol)
        return super().place_wing_buy(symbol, token, qty)

    def place_sell_entry(self, symbol, token, qty):
        self._note("SELL", symbol)
        return super().place_sell_entry(symbol, token, qty)


class Book:
    """Another strategy on the same account: real orders, its view registered."""
    def __init__(self, sid, kite):
        self.sid, self.k, self.legs = sid, kite, {}
        BT.LEDGER.register(sid, self.view)

    def view(self):
        return dict(self.legs)

    def sell(self, sym, qty=65):
        self.k.place_sell_entry(sym, 0, qty)
        self.legs[sym] = self.legs.get(sym, 0) - qty

    def buy(self, sym, qty=65):
        self.k.place_buy(sym, 0, qty)
        self.legs[sym] = self.legs.get(sym, 0) + qty


def setup(other=None, **cfg):
    BT.LEDGER.clear()
    BT._DB_BOOK.update(ts=1e18, who={}, bad=[], err="")          # a readable trade DB, no rows
    getattr(BT, "_REFUSED_SEEN", set()).clear()
    OPENS.clear()
    ALERTS.clear()
    m, kite, db = E.setup(**cfg)                                  # registers VET_V1's view
    kite._covers_short = lambda sym: False                        # margin is not under test here
    m.executor = StrategyExecutor("VET_V1", build=lambda b: Rec(kite, "VET_V1"), resolve=lambda: "ZERODHA",
                                  is_open=lambda: 0,
                                  pin_path=Path(tempfile.mkdtemp(prefix="og_pin_")) / "p.json")
    try:
        import app.event_bus.inapp_events as IE
        IE.record_alert = lambda code, msg, **k: ALERTS.append((code, msg))
    except Exception:
        pass
    ob = other(kite) if other else None
    return m, kite, ob


def no_buyout(tag):
    bad = [o for o in OPENS if (o[1] == "BUY" and o[3] < 0) or (o[1] == "SELL" and o[3] > 0)]
    check(f"{tag}: no opening order reduced a position at the broker", not bad, bad)


def books_agree(tag, m, kite, ob):
    want = {}
    for s, q in (m._ledger_view() or {}).items():
        want[s] = want.get(s, 0) + q
    for s, q in (ob.legs if ob else {}).items():
        want[s] = want.get(s, 0) + q
    have = {s: q for s, q in kite.net.items() if q}
    check(f"{tag}: the books add up to the broker, contract by contract",
          {s: q for s, q in want.items() if q} == have, (want, have))


def held(sid, *legs):
    def mk(kite):
        b = Book(sid, kite)
        for side, sym in legs:
            (b.buy if side == "BUY" else b.sell)(sym)
        return b
    return mk


def t_baseline():
    m, kite, _ = setup()
    m.on_decision(E.dec(ENTER), ts=1000)
    check("baseline: Velvet sells the ATM PE and buys the dearest wing ≤ ₹3",
          m.pos and m.pos["main"]["tradingsymbol"] == ATM_PE and m.pos["wing"]["tradingsymbol"] == WING1,
          m.pos and (m.pos["main"]["tradingsymbol"], m.pos["wing"]["tradingsymbol"]))


def t_main_sell():
    m, kite, ob = setup(held("TSG_V2", ("BUY", ATM_PE)))
    m.on_decision(E.dec(ENTER), ts=1000)
    check("TC-VET-0403 main SELL: the ATM PE Tigris 2 holds long → one strike further OTM",
          m.pos and m.pos["main"]["tradingsymbol"] == OTM_PE, m.pos and m.pos["main"]["tradingsymbol"])
    check("TC-VET-0403b …Tigris 2's long is whole at the broker", kite.net.get(ATM_PE) == 65, kite.net.get(ATM_PE))
    no_buyout("TC-VET-0403c")
    books_agree("TC-VET-0403d", m, kite, ob)


def t_wing():
    m, kite, ob = setup(held("TMA_V2", ("SELL", WING1)))
    m.on_decision(E.dec(ENTER), ts=1000)
    check("TC-VET-0404 wing BUY: the wing Timberwolf is short → the next real wing",
          m.pos and m.pos["wing"]["tradingsymbol"] == WING2, m.pos and m.pos["wing"]["tradingsymbol"])
    check("TC-VET-0404b …Timberwolf's short is whole at the broker", kite.net.get(WING1) == -65, kite.net.get(WING1))
    no_buyout("TC-VET-0404c")
    books_agree("TC-VET-0404d", m, kite, ob)


def t_same_instant():
    m, kite, ob = setup(held("TSG_V2"))
    if hasattr(BT, "open_claim"):
        BT.open_claim(ATM_PE, "TSG_V2", "BUY", 65)               # chosen this instant, not filled yet
    else:
        BT.LEDGER.reserve("TSG_V2", {ATM_PE: 65})
    m.on_decision(E.dec(ENTER), ts=1000)
    check("TC-VET-0405 same instant: another strategy's claimed pick is avoided",
          m.pos and m.pos["main"]["tradingsymbol"] == OTM_PE, m.pos and m.pos["main"]["tradingsymbol"])
    ob.buy(ATM_PE)                                                # …its order fills after ours
    no_buyout("TC-VET-0405b")
    books_agree("TC-VET-0405c", m, kite, ob)


def t_unknown():
    class Down:
        def view(self):
            raise RuntimeError("manager state unreadable")
    d = Down()
    m, kite, _ = setup()
    BT.LEDGER.register("IC_V4", d.view)
    m.on_decision(E.dec(ENTER), ts=1000)
    check("TC-VET-0406 holdings unreadable → no entry, nothing sent (never blind)",
          m.pos is None and not kite.events, kite.kinds())
    check("TC-VET-0406b …and it is alerted", any(c == "OPEN_GUARD_UNKNOWN" for c, _ in ALERTS), ALERTS)


def t_buy_mode():
    m, kite, ob = setup(held("IC_V4", ("SELL", ATM_CE)), leg_action="BUY", hedge_enabled=False)
    m.on_decision(E.dec(ENTER, "CE"), ts=1000)
    check("TC-VET-0407 BUY mode: the CE Icefield is short → the next strike is bought",
          m.pos and m.pos["main"]["tradingsymbol"] == OTM_CE, m.pos and m.pos["main"]["tradingsymbol"])
    check("TC-VET-0407b …Icefield's short is whole at the broker", kite.net.get(ATM_CE) == -65)
    no_buyout("TC-VET-0407c")
    books_agree("TC-VET-0407d", m, kite, ob)


def t_far_wing():
    m, kite, ob = setup(held("TMA_V2", ("SELL", WING1)), wing_search_max_strikes=30)
    m.wing_search_fn = lambda side, ts, main, exp, cap, maxk: {
        "tradingsymbol": WING1, "instrument_type": "PE", "strike": 23000.0, "expiry": "2026-10-27",
        "ltp": 1.0, "token": 1, "_far": {"in_band": True}}
    main = {"tradingsymbol": ATM_PE, "strike": 24000.0, "expiry": "2026-10-27"}
    check("TC-VET-0408 far wing: a far wing Timberwolf is short is rejected (never bare)",
          m._search_far_wing("PE", 1000, main) is None)


def t_claims_dropped():
    m, kite, _ = setup(hedge_max_premium=0.5)                     # no wing ≤ ₹0.5 → entry given up
    m.on_decision(E.dec(ENTER), ts=1000)
    check("TC-VET-0409 an entry given up part-way leaves no claim behind",
          m.pos is None and "VET_V1" not in getattr(BT.LEDGER, "_claims", {"VET_V1": "no claims at all"}),
          getattr(BT.LEDGER, "_claims", None))


ALL = [t_baseline, t_main_sell, t_wing, t_same_instant, t_unknown, t_buy_mode, t_far_wing, t_claims_dropped]

if __name__ == "__main__":
    for t in ALL:
        try:
            t()
        except Exception as e:
            import traceback
            traceback.print_exc()
            check(f"{t.__name__} raised {e!r}", False)
    BT.LEDGER.clear()
    BT._DB_BOOK.update(ts=0.0, who={}, bad=[], err="")
    if E.FAILS:
        print(f"\n{len(E.FAILS)} FAILURES: {E.FAILS}")
        sys.exit(1)
    print(f"\nALL VET OPEN-GUARD FLOWS PASSED ({len(ALL)} scenarios)")
