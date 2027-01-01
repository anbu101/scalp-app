#!/usr/bin/env python3
# backend/app/engine/emc/test_ember_shared.py — ── EMBER_F_20270101 ── (TD-438) TC-EMF-0200…0204
#
# Ember can hold Sensex options too since Edition F, and a real sale asks Zerodha how many units the ACCOUNT holds: in a shared contract it could
# sell the other strategy's units. So Sphinx passes over a strike whose contract another LIVE strategy holds and takes the next one that fits.
# Here is Sphinx's half of it, on the made-up market and the fake broker of its own engine suite (snx_v1/test_sphinx_engine.py); Ember's half is in
# test_ember_orders.py. Throw-away HOME, paper book and history file; no network; never a real order.
#
#   python3 backend/app/engine/emc/test_ember_shared.py
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO / "backend"))

from app.engine.snx_v1 import test_sphinx_engine as T                            # noqa: E402  (it sets the throw-away HOME first)
from app.engine.snx_v1.sphinx_manager import SphinxManager                        # noqa: E402

FAILS = []
D, BT, core = T.D1, T.BT, T.core


def check(tc, name, ok, note=""):
    print(f"  {'ok  ' if ok else 'FAIL'} {tc} {name}" + (f"  — {str(note)[:1100]}" if note and not ok else ""), flush=True)
    if not ok:
        FAILS.append(tc)


def day(mode, held=None, until="10:20", **legs):
    """One morning of Sphinx. held = the contracts Ember holds on the same account. -> its trades, the orders that were sent"""
    T.wipe()
    BT.LEDGER.clear()
    if held is not None:
        BT.LEDGER.register("EMC_V1", held if callable(held) else lambda: {s: 200 for s in held})
    kite = T.FakeKite()
    ex = T.FakeExec(kite)
    _, eng, _ = T.build(D, kite=kite, executor=ex, trade_execution_mode=mode, evening_on=False, weekend_on=False, **legs)
    T.run(eng, T.at(D, "09:05"), T.at(D, until))
    BT.LEDGER.clear()
    return T.rows(), ex.sent


def next_strike(r, *without):
    """The contract Sphinx's rule takes for the signal of row r when these contracts are not there."""
    K, O, H, L, C, V, OI = T.M.chain("S", D)
    m, side = (r["candle_ts"] - T.day0(D)) // 60 - 555, T.SIDES.index(r["side"])
    spot = float(T.M.ix[("S", D)][m, 3])

    def quote(k):
        i = int(round((k - K[0]) / 100))
        return None if T.M.sym("S", D, k, side) in without or V[i, side, m] <= 0 else (float(C[i, side, m]), float(V[i, side, m]))
    k = core.pick_strike(spot, side, core.leg_rules(T.CFG)[r["trade_class"]]["cap"] * spot, quote, T.CFG)
    return T.M.sym("S", D, k[0], side)


def main():
    check("TC-EMF-0200", "Sphinx does not share a contract any more: Ember buys Sensex options too", SphinxManager.ALONE is True, SphinxManager.ALONE)
    for tc, leg, legs, how in (("TC-EMF-0201", "morning", {"break_on": False}, "before the first quote of the chains"), ("TC-EMF-0202", "break", {"morning_on": False}, "out of the chain's answers")):
        r, sent = day("LIVE", **legs)
        own = r[0]["symbol"] if r else ""
        b = next_strike(r[0], own)
        r2, sent2 = day("LIVE", [own], **legs)
        c = next_strike(r[0], own, b)
        r3, sent3 = day("LIVE", [own, b], **legs)
        check(tc, f"a real {leg} trade, its strike chosen {how}: Ember holds {own}, so Sphinx takes {b}; it holds both, so {c}. One order each time, for the same signal",
              r and r[0]["trade_class"] == leg and [x[0]["symbol"] for x in (r2, r3)] == [b, c] and len({own, b, c}) == 3 and [s[0][:2] for s in (sent, sent2, sent3)] == [("BUY", x) for x in (own, b, c)]
              and len({x[0]["candle_ts"] for x in (r, r2, r3)}) == 1, (own, b, c, sent, sent2, sent3))
    r4, sent4 = day("PAPER", [own], morning_on=False)
    check("TC-EMF-0203", "on PAPER nothing changes: the same strike as before, whatever Ember holds", r4 and r4[0]["symbol"] == own and sent4 == [], (own, r4[:1]))
    said, real = [], BT.open_refused
    BT.open_refused = lambda *a, **k: said.append(a) or real(*a, **k)
    r5, sent5 = day("LIVE", lambda: 1 / 0, morning_on=False)
    BT.open_refused = real
    check("TC-EMF-0204", "what the others hold cannot be read: nothing is bought blind, and it is said", r5 == [] and sent5 == [] and said and said[0][:3] == ("SNX_V1", "BUY", own), (r5, sent5, said))

    print("\n" + ("ALL PASS" if not FAILS else f"{len(FAILS)} FAILED: {', '.join(FAILS)}"))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
