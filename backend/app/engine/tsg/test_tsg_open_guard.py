# backend/app/engine/tsg/test_tsg_open_guard.py
#
# ── OPEN_GUARD_20261217 ── (TD-266) TSG_V2 "Tigris 2" through the REAL manager,
# the REAL StrategyExecutor facade and ExecutionRouter, on ONE Kite-shaped fake
# broker shared with another book (Velvet / Icefield / Timberwolf stand-ins that
# hold real positions at the same broker). Every opening order is recorded with
# the broker's net on that contract just before it; none may reduce a position.
#   TC-TSG2-0045  noon buy: the dearest CE ≤ ₹120 is SHORT in another book → the next
#                 strike is bought; the other short stays whole at the broker
#   TC-TSG2-0046  adjustment buy after the basket SL: same, for the CE ≤ ₹100
#   TC-TSG2-0047  09:16 basket: a wing another book is short, and a short another book
#                 holds long, are both taken one strike further
#   TC-TSG2-0048  bank re-entry SELL: a contract another book holds long is skipped
#   TC-TSG2-0049  same minute: another strategy's pick (claimed, its order not yet
#                 filled) is avoided as if it were filled
#   TC-TSG2-0050  restart: the other strategy's manager not up yet — its open LIVE row
#                 still steers the noon buy
#   TC-TSG2-0051  who holds what cannot be read → no noon buy at all, alerted (never blind)
#   TC-TSG2-0052  EOD square-off on contracts shared with another book is never refused;
#                 books and broker agree at every step
#   TC-TSG2-0053  PAPER keeps the backtest's pick (the paper book places nothing)
# Run standalone:  python3 test_tsg_open_guard.py
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_tsg_v2_live as H                                      # noqa: E402
from app.engine.tsg.tsg_live_core import L_OPEN, L_CLOSED          # noqa: E402
from app.execution import broker_truth as BT                       # noqa: E402
from app.execution.execution_router import ExecutionRouter         # noqa: E402
from app.execution.strategy_executor import StrategyExecutor       # noqa: E402

check, minute = H.check, H.minute
ED2 = {"noon_buy": True, "noon_time": "12:00", "noon_move_pct": 0.25, "noon_cap": 120,
       "noon_stop_pct": 40, "noon_be_pct": 50, "noon_check": "13:30", "noon_min_mtm_per_lot": 2000,
       "wing_max_away": 3.5, "adj_sl_expiry_only": True}
SPOT = [24000.0]
CE25600 = "NIFTY26DEC25600CE"
OPENS = []                     # (strategy, method, symbol, broker net before)


class Rec(ExecutionRouter):
    def __init__(self, kite, sid):
        super().__init__(kite)
        self._k, self._sid = kite, sid

    def _note(self, name, symbol):
        OPENS.append((self._sid, name, symbol, int(self._k.net.get(symbol, 0))))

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
    """Another strategy on the same account: real orders at the shared broker,
    and the view its manager would register."""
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


def facade(kite, sid):
    return StrategyExecutor(sid, build=lambda b: Rec(kite, sid), resolve=lambda: "ZERODHA",
                            is_open=lambda: 0, pin_path=Path(tempfile.mkdtemp(prefix="og_pin_")) / "p.json")


def day(mode="LIVE", other=None, **over):
    """TSG_V2 Ed 2 on expiry day; `other(kite)` builds the other book first."""
    m, kite, _ = H.setup(cfg_over=dict(ED2, **over))
    # the fake's hedge-margin model refuses selling ANY long of a type while any
    # short of that type is open on the account — another book's short would
    # then block TSG's own wing exits. Margin is not what these tests are about.
    kite._covers_short = lambda sym: False
    BT.LEDGER.clear()
    BT._DB_BOOK.update(ts=1e18, who={}, bad=[], err="")
    getattr(BT, "_REFUSED_SEEN", set()).clear()
    BT.LEDGER.register("TSG_V2", m._ledger_view)        # setup() built the manager before the clear
    OPENS.clear()
    m.executor = facade(kite, "TSG_V2")
    SPOT[0] = 24000.0
    m.attach_spot_fn(lambda: SPOT[0])
    ob = other(kite) if other else None
    ch = H.chain()
    ok = m.enter_day(("2026-12-16", ch[1], ch[2]), mode=mode)
    return m, kite, ob, ok


def no_buyout(tag):
    bad = [o for o in OPENS if (o[1] == "BUY" and o[3] < 0) or (o[1] == "SELL" and o[3] > 0)]
    check(f"{tag}: no opening order reduced a position at the broker", not bad, bad)


def books_agree(tag, m, kite, ob):
    want = {}
    for l in m._core.legs.values():
        if l.state == L_OPEN:
            want[l.symbol] = want.get(l.symbol, 0) + (-l.qty if l.is_short else l.qty)
    for s, q in (ob.legs if ob else {}).items():
        want[s] = want.get(s, 0) + q
    have = {s: q for s, q in kite.net.items() if q}
    check(f"{tag}: the books add up to the broker, contract by contract",
          {s: q for s, q in want.items() if q} == have, (want, have))


def t_noon_buy():
    m, kite, ob, ok = day(other=lambda k: (lambda b: (b.sell(H.CE1), b)[1])(Book("VET_V1", k)))
    SPOT[0] = 24070.0
    minute(m, 12, 0)
    n = m._core.legs.get("NOON")
    check("TC-TSG2-0045 noon buy: Velvet is short the dearest CE ≤ ₹120 → the next strike is bought",
          ok and n is not None and n.state == L_OPEN and n.symbol == H.CE3, getattr(n, "symbol", None))
    check("TC-TSG2-0045b …and Velvet's short is still whole at the broker", kite.net.get(H.CE1) == -65,
          kite.net.get(H.CE1))
    no_buyout("TC-TSG2-0045c")
    books_agree("TC-TSG2-0045d", m, kite, ob)
    m.square_off_all("EOD")
    check("TC-TSG2-0052 EOD on contracts shared with another book is never refused",
          all(l.state != L_OPEN for l in m._core.legs.values()) and kite.net.get(H.CE1) == -65
          and all(q == 0 for s, q in kite.net.items() if s != H.CE1), kite.net)
    books_agree("TC-TSG2-0052b", m, kite, ob)


def t_adj_buy():
    m, kite, ob, ok = day(other=lambda k: (lambda b: (b.sell(H.CE3), b)[1])(Book("IC_V4", k)))
    kite.set_px(H.CE2, 134.0)                           # basket SL
    minute(m, 14, 0)
    minute(m, 14, 1)
    adj = [l for i, l in m._core.legs.items() if "ADJ" in i]
    check("TC-TSG2-0046 adjustment buy: Icefield is short the CE ≤ ₹100 → the next strike is bought",
          ok and adj and adj[0].state == L_OPEN and adj[0].symbol == H.CEW, [(a.symbol, a.state) for a in adj])
    check("TC-TSG2-0046b …Icefield's short untouched", kite.net.get(H.CE3) == -65)
    no_buyout("TC-TSG2-0046c")
    books_agree("TC-TSG2-0046d", m, kite, ob)
    m.square_off_all("EOD")


def t_basket():
    def other(k):
        b = Book("TMA_V2", k)
        b.sell(H.CEW)                                   # short the CE wing
        b.buy(H.CE2)                                    # long the CE short
        return b
    m, kite, ob, ok = day(other=other)
    L = m._core.legs
    check("TC-TSG2-0047 basket: the wing another book is short is taken one strike further",
          ok and L["L3"].symbol == CE25600 and L["L3"].state == L_OPEN, L["L3"].symbol if "L3" in L else None)
    check("TC-TSG2-0047b basket: the short another book holds long is taken one strike further",
          L["L1"].symbol == H.CE3 and L["L1"].state == L_OPEN, L["L1"].symbol)
    check("TC-TSG2-0047c …the other book's legs untouched", kite.net.get(H.CEW) == -65 and kite.net.get(H.CE2) == 65)
    no_buyout("TC-TSG2-0047d")
    books_agree("TC-TSG2-0047e", m, kite, ob)
    m.square_off_all("EOD")


def t_bank_resale():
    m, kite, ob, ok = day(mtm_bank_per_lot=1000,
                          other=lambda k: (lambda b: (b.buy(H.CE1), b)[1])(Book("IC_V4", k)))
    kite.set_px(H.CE1, 80.0)                            # the other book's long, now ≤ ₹85
    kite.set_px(H.CE2, 74.0); kite.set_px(H.PE2, 72.0)  # +₹1,300 → bank
    minute(m, 10, 0)
    minute(m, 10, 1)
    r = m._core.legs.get("L1#1")
    check("TC-TSG2-0048 bank re-entry SELL: the CE another book holds long is skipped",
          ok and r is not None and r.state == L_OPEN and r.symbol == H.CE2, getattr(r, "symbol", None))
    check("TC-TSG2-0048b …the other book's long untouched", kite.net.get(H.CE1) == 65)
    no_buyout("TC-TSG2-0048c")
    books_agree("TC-TSG2-0048d", m, kite, ob)
    m.square_off_all("EOD")


def t_same_minute():
    m, kite, ob, ok = day(other=lambda k: Book("VET_V1", k))
    if hasattr(BT, "open_claim"):                       # chosen this instant, order not filled yet
        BT.open_claim(H.CE1, "VET_V1", "SELL", 65)
    else:                                               # (before OPEN_GUARD: the closest thing it had)
        BT.LEDGER.reserve("VET_V1", {H.CE1: -65})
    SPOT[0] = 24070.0
    minute(m, 12, 0)
    n = m._core.legs.get("NOON")
    check("TC-TSG2-0049 same minute: another strategy's claimed pick is avoided",
          n is not None and n.symbol == H.CE3, getattr(n, "symbol", None))
    ob.sell(H.CE1)                                      # …its order fills after ours
    check("TC-TSG2-0049b …and its sale then lands on a contract no one is long", kite.net.get(H.CE1) == -65)
    no_buyout("TC-TSG2-0049c")
    books_agree("TC-TSG2-0049d", m, kite, ob)
    m.square_off_all("EOD")


def t_restart_rows():
    m, kite, _, ok = day()
    kite.place_sell_entry(H.CE1, 0, 65)                 # IC_V4's short, from before the restart
    BT._DB_BOOK.update(ts=1e18, who={H.CE1: {"IC_V4": -65}}, bad=[], err="")
    SPOT[0] = 24070.0
    minute(m, 12, 0)
    n = m._core.legs.get("NOON")
    check("TC-TSG2-0050 restart: an open LIVE row of a strategy not up yet steers the noon buy",
          n is not None and n.symbol == H.CE3 and kite.net.get(H.CE1) == -65, getattr(n, "symbol", None))
    no_buyout("TC-TSG2-0050b")
    m.square_off_all("EOD")


def t_unknown():
    class Down:
        def view(self):
            raise RuntimeError("manager state unreadable")
    d = Down()
    m, kite, _, ok = day()
    BT.LEDGER.register("VET_V1", d.view)
    n0 = len(kite.events)
    SPOT[0] = 24070.0
    minute(m, 12, 0)
    check("TC-TSG2-0051 holdings unreadable → no noon buy at all (never blind)",
          "NOON" not in m._core.legs and len(kite.events) == n0 and m._core.noon_done == "not filled",
          (m._core.noon_done, kite.kinds()[n0:]))
    m.square_off_all("EOD")


def t_paper():
    m, kite, ob, ok = day(mode="PAPER", other=lambda k: (lambda b: (b.sell(H.CE1), b)[1])(Book("VET_V1", k)))
    SPOT[0] = 24070.0
    minute(m, 12, 0)
    n = m._core.legs.get("NOON")
    check("TC-TSG2-0053 PAPER keeps the backtest's pick and places nothing",
          n is not None and n.symbol == H.CE1 and not OPENS, (getattr(n, "symbol", None), OPENS))
    m.square_off_all("EOD")


ALL = [t_noon_buy, t_adj_buy, t_basket, t_bank_resale, t_same_minute, t_restart_rows, t_unknown, t_paper]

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
    if H.FAILS:
        print(f"\n{len(H.FAILS)} FAILURES: {H.FAILS}")
        sys.exit(1)
    print(f"\nALL TSG OPEN-GUARD FLOWS PASSED ({len(ALL)} scenarios)")
