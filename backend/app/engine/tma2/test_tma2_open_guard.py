# backend/app/engine/tma2/test_tma2_open_guard.py
#
# ── OPEN_GUARD_20261217 ── (TD-266) Timberwolf (TMA_V2) never takes the other
# side of a contract this account holds. The REAL manager behind the REAL
# StrategyExecutor facade and ExecutionRouter, on ONE Kite-shaped fake broker
# shared with another book that holds real positions there (the kicker suite's
# harness). Every opening order is recorded with the broker's net just before it.
#   TC-TMA2-0201  the SELL another book holds long → the next strike under the cap
#   TC-TMA2-0202  who holds what cannot be read → the signal is skipped, nothing sent,
#                 alerted (never blind)
#   TC-TMA2-0203  the minute between the signal and its fill: other strategies see
#                 the chosen sell and hedge as Timberwolf's
#   TC-TMA2-0204  the other side taken during that minute anyway (a book that did
#                 not ask) → dropped at the fill, nothing sent, alerted
#   TC-TMA2-0205  the hedge another book is short → the next hedge under the cap
#   TC-TMA2-0206  weekend kicker: the PE another book is short → the next strike
#   TC-TMA2-0207  weekend kicker with holdings unreadable → not bought, alerted
#   TC-TMA2-0208  weekend kicker: its staged pick is Timberwolf's from 15:15 to the
#                 15:16 buy, and the claim is dropped once the kicker holds it
# Run standalone:  python3 test_tma2_open_guard.py
from __future__ import annotations

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_tma2_weekend_kicker_live as K                          # noqa: E402
from app.execution import broker_truth as BT                       # noqa: E402
from app.execution.execution_router import ExecutionRouter         # noqa: E402
from app.execution.strategy_executor import StrategyExecutor       # noqa: E402

check = K.check
OPENS = []                     # (strategy, side, symbol, broker net before)
OG = []                        # OPEN_GUARD alerts
NEXT_SELL = "NIFTY26NOV23000CE"
HEDGE2 = "NIFTY26NOV23300CE"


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


def held(sid, *legs):
    def mk(kite):
        b = Book(sid, kite)
        for side, sym in legs:
            (b.buy if side == "BUY" else b.sell)(sym)
        return b
    return mk


def setup(other=None):
    m, kite, ch = K.setup(mode="LIVE")                          # clears the ledger; TMA_V2 registers
    BT._DB_BOOK.update(ts=1e18, who={}, bad=[], err="")          # a readable trade DB, no rows
    getattr(BT, "_REFUSED_SEEN", set()).clear()
    OPENS.clear()
    OG.clear()
    kite._covers_short = lambda sym: False                       # margin is not under test here
    m.executor = StrategyExecutor("TMA_V2", build=lambda b: Rec(kite, "TMA_V2"), resolve=lambda: "ZERODHA",
                                  is_open=lambda: 0,
                                  pin_path=Path(tempfile.mkdtemp(prefix="og_pin_")) / "p.json")
    try:
        import app.event_bus.inapp_events as IE
        IE.record_alert = lambda code, msg="", **k: OG.append((code, msg))
        import app.api.telegram_api as TG
        TG.notify_critical = lambda d: OG.append(("CRIT", d.get("message")))
    except Exception:
        pass
    ob = other(kite) if other else None
    return m, kite, ch, ob


def sig(t):
    return {"ts": t, "side": "PE", "cond": "E1", "spot": 24100.0, "day_open": 24000.0}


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


def t_sell_held_long():
    m, k, ch, ob = setup(held("VET_V1", ("BUY", K.SELL)))
    K.enter(m, ch)
    g = m.group
    check("TC-TMA2-0201 the SELL Velvet holds long → the next strike under the cap",
          g is not None and g["sell"]["symbol"] == NEXT_SELL and g["hedge"]["symbol"] == K.HEDGE,
          g and (g["sell"]["symbol"], g["hedge"]["symbol"]))
    check("TC-TMA2-0201b …Velvet's long is whole at the broker", k.net.get(K.SELL) == 65)
    no_buyout("TC-TMA2-0201c")
    books_agree("TC-TMA2-0201d", m, k, ob)


def t_unknown():
    class Down:
        def view(self):
            raise RuntimeError("manager state unreadable")
    d = Down()
    m, k, ch, _ = setup()
    BT.LEDGER.register("IC_V4", d.view)
    K.enter(m, ch)
    check("TC-TMA2-0202 holdings unreadable → the signal is skipped, nothing sent (never blind)",
          m.group is None and m.pending is None and not k.orders, k.kinds())
    check("TC-TMA2-0202b …and it is alerted", any(c == "OPEN_GUARD_UNKNOWN" for c, _ in OG), OG)


def t_pending_minute():
    m, k, ch, ob = setup(held("VET_V1"))
    t = K.ist(K.FRI, 14, 0)
    m.on_signal(sig(t), ch)
    hs = BT.LEDGER.holders(K.SELL, "VET_V1")
    hh = BT.LEDGER.holders(K.HEDGE, "VET_V1")
    check("TC-TMA2-0203 the minute before the fill: other strategies see the chosen sell and hedge as Timberwolf's",
          m.pending is not None and hs == {"TMA_V2": -65} and hh == {"TMA_V2": 65}, (hs, hh))
    m.on_minute(t, None, ch)
    check("TC-TMA2-0203b …filled at the boundary as before", m.group is not None and m.group["sell"]["symbol"] == K.SELL)
    no_buyout("TC-TMA2-0203c")
    books_agree("TC-TMA2-0203d", m, k, ob)


def t_boundary():
    m, k, ch, ob = setup(held("VET_V1"))
    t = K.ist(K.FRI, 14, 0)
    m.on_signal(sig(t), ch)
    ob.buy(K.SELL)                                                # a book that did not ask goes long
    n = len(OPENS)
    m.on_minute(t, None, ch)
    check("TC-TMA2-0204 the other side taken during the pending minute → dropped at the fill, nothing sent",
          m.group is None and len(OPENS) == n and k.net.get(K.SELL) == 65, (OPENS[n:], k.net.get(K.SELL)))
    check("TC-TMA2-0204b …and it is alerted", any(c == "OPEN_GUARD_BLOCKED" for c, _ in OG), OG)
    books_agree("TC-TMA2-0204c", m, k, ob)


def t_hedge_short():
    m, k, ch, ob = setup(held("IC_V4", ("SELL", K.HEDGE)))
    k.px[HEDGE2] = 3.0                                            # a second CE under the ₹5 hedge cap
    K.enter(m, ch)
    g = m.group
    check("TC-TMA2-0205 the hedge Icefield is short → the next hedge under the cap",
          g is not None and g["hedge"]["symbol"] == HEDGE2, g and g["hedge"]["symbol"])
    check("TC-TMA2-0205b …Icefield's short is whole at the broker", k.net.get(K.HEDGE) == -65)
    no_buyout("TC-TMA2-0205c")
    books_agree("TC-TMA2-0205d", m, k, ob)


def t_kicker_short():
    m, k, ch, ob = setup(held("VET_V1", ("SELL", K.KICK)))
    K.enter(m, ch)
    K.to_buy(m, ch)
    check("TC-TMA2-0206 weekend kicker: the PE Velvet is short → the next strike",
          m.kick is not None and m.kick["symbol"] == K.KICK_LOW, m.kick and m.kick["symbol"])
    check("TC-TMA2-0206b …Velvet's short is whole at the broker", k.net.get(K.KICK) == -65)
    no_buyout("TC-TMA2-0206c")
    books_agree("TC-TMA2-0206d", m, k, ob)


def t_kicker_unknown():
    class Down:
        def view(self):
            raise RuntimeError("manager state unreadable")
    d = Down()
    m, k, ch, _ = setup()
    K.enter(m, ch)
    BT.LEDGER.register("IC_V4", d.view)
    n = len(OPENS)
    K.to_buy(m, ch)
    check("TC-TMA2-0207 weekend kicker with holdings unreadable → not bought (never blind)",
          m.kick is None and m.kick_pending is None and len(OPENS) == n, OPENS[n:])
    check("TC-TMA2-0207b …and it is alerted", any(c == "OPEN_GUARD_UNKNOWN" for c, _ in OG), OG)


def t_kicker_claim():
    m, k, ch, ob = setup(held("VET_V1"))
    K.enter(m, ch)
    m.on_minute(K.ist(K.FRI, 15, 15), None, ch)
    h = BT.LEDGER.holders(K.KICK, "VET_V1")
    check("TC-TMA2-0208 weekend kicker: staged at 15:15, its pick is Timberwolf's until the buy",
          m.kick_pending is not None and h == {"TMA_V2": 65}, h)
    m.on_minute(K.ist(K.FRI, 15, 16), None, ch)
    c = (getattr(BT.LEDGER, "_claims", {}) or {}).get("TMA_V2") or {}
    check("TC-TMA2-0208b …bought at 15:16, the claim dropped, the kicker's own leg shows it",
          m.kick is not None and K.KICK not in c and BT.LEDGER.holders(K.KICK, "VET_V1") == {"TMA_V2": 65}, c)
    no_buyout("TC-TMA2-0208c")
    books_agree("TC-TMA2-0208d", m, k, ob)


ALL = [t_sell_held_long, t_unknown, t_pending_minute, t_boundary, t_hedge_short,
       t_kicker_short, t_kicker_unknown, t_kicker_claim]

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
    if K.FAILS:
        print(f"\n{len(K.FAILS)} FAILURES: {K.FAILS}")
        sys.exit(1)
    print(f"\nALL TMA2 OPEN-GUARD FLOWS PASSED ({len(ALL)} scenarios)")
