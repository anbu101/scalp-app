# backend/app/engine/tsg/test_tsg_v2_landing_alerts.py
#
# ── FLEET_BOOK_GUARD_20261218 ── (DEF-222) TC-TSG2-0061…0065
# 18 Dec 2026, the VPS, Tigris 2 LIVE: the 09:16 basket reached the Fleet Monitor and Telegram, the
# 12:00 noon buy did not. A mid-day order (noon buy, bank re-entry, adjustment buy) rang only the
# in-app bell. Each one that fills is now a trade entry: Telegram, the in-app event and, when LIVE,
# the Fleet Monitor. Driven through the real ExecutionRouter over the Kite-shaped fake broker
# (test_tsg_v2_live.py's harness), the real telegram_api.notify_trade_entry and the real monitor tap.
# Run standalone:  python3 test_tsg_v2_landing_alerts.py
import os
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parents[3]))          # .../backend
sys.path.insert(0, str(HERE.parent))              # the harness beside this file
os.environ.setdefault("SCALP_TEST_MODE", "1")
os.environ["SCALP_MONITOR_OUTBOX"] = str(Path(tempfile.mkdtemp(prefix="tsg2_alerts_")) / "outbox.db")

import test_tsg_v2_live as H                      # noqa: E402
import app.api.telegram_api as TG                 # noqa: E402
from app.engine.tsg import tsg_manager as TM      # noqa: E402
from app.monitor import outbox                    # noqa: E402

FAILS, SENT, EVENTS = [], [], []
REAL_ENTRY = TG.notify_trade_entry                # the harness's isolate() swaps every notify_* for a recorder


def entered(**kw):
    """The harness's day, then the real notify_trade_entry back in place: its Telegram fan-out and its
    in-app event are captured here, its monitor tap is the real one (a temp outbox)."""
    out = H.entered(**kw)
    patch_notify()
    return out


def check(tc, name, cond, detail=""):
    print(f"[{'ok  ' if cond else 'MISS'}] {tc} {name}" + (f" — {str(detail)[:400]}" if detail and not cond else ""))
    if not cond:
        FAILS.append(f"{tc} {name}")


def fresh(name):
    os.environ["SCALP_MONITOR_OUTBOX"] = str(Path(tempfile.mkdtemp(prefix="tsg2_alerts_")) / f"{name}.db")
    outbox._reset_for_tests()
    SENT.clear()
    EVENTS.clear()


def entries():
    return [r for r in outbox.pending(100) if r["kind"] == "TRADE_ENTRY"]


def patch_notify():
    TG.notify_trade_entry = REAL_ENTRY
    TG._fanout = lambda kind, message, **k: SENT.append((message, k))
    TG.record_event = lambda etype, **k: EVENTS.append((etype, k))


def t_noon_buy_live():
    """The 18 Dec case itself: Edition 2's noon buy, LIVE."""
    fresh("noon")
    spot = [24000.0]
    m, kite, _ = H.setup(cfg_over={"noon_buy": True, "noon_time": "12:00", "noon_move_pct": 0.25, "noon_cap": 120,
                                   "noon_stop_pct": 40, "noon_be_pct": 50, "noon_check": "13:30",
                                   "noon_min_mtm_per_lot": 2000, "wing_max_away": 3.5, "adj_sl_expiry_only": True})
    patch_notify()
    m.attach_spot_fn(lambda: spot[0])
    ch = H.chain()
    ok = m.enter_day(("2026-12-16", ch[1], ch[2]), mode="LIVE")
    check("TC-TSG2-0065", "the 09:16 basket is not a landing: no single-leg entry yet", ok and not entries())
    spot[0] = 23900.0                               # −0.42 % → a PE
    H.minute(m, 12, 0)
    n = m._core.legs.get("NOON")
    e = [x["data"] for x in entries()]
    check("TC-TSG2-0065", "LIVE noon buy: one fleet event in the minute it fills, BUY of the PE it bought",
          n is not None and len(e) == 1 and e[0]["strategy_id"] == "TSG_V2" and e[0]["codename"] == "Tigris 2"
          and e[0]["symbol"] == n.symbol and e[0]["action"] == "BUY" and e[0]["entry_price"] == n.entry_price
          and e[0]["qty"] == n.qty, (n, e))
    check("TC-TSG2-0065", "it carries the buy's resting stop and says it is the noon buy",
          len(e) == 1 and n.stop_px > 0 and abs(e[0]["sl"] - n.stop_px) < 0.01 and "noon buy" in str(e[0]["note"]), e)
    check("TC-TSG2-0065", "Telegram's card names Tigris 2, never the raw id", len(SENT) == 1 and "Tigris 2" in SENT[0][0]
          and "TSG_V2" not in SENT[0][0], SENT)
    m.square_off_all("EOD")


def t_bank_reentry_live():
    fresh("bank")
    m, kite, _ = entered(mtm_bank_per_lot=1000)
    kite.set_px(H.CE2, 74.0); kite.set_px(H.PE2, 72.0)
    H.minute(m, 10, 0)                              # the bank closes both shorts
    check("TC-TSG2-0061", "nothing is announced before the re-sale lands", not entries())
    H.minute(m, 10, 1)                              # both are re-sold
    e = [x["data"] for x in entries()]
    check("TC-TSG2-0061", "LIVE bank re-entry: one fleet event per short re-sold",
          [(x["strategy_id"], x["codename"], x["symbol"], x["action"]) for x in e]
          == [("TSG_V2", "Tigris 2", H.CE2, "SELL"), ("TSG_V2", "Tigris 2", H.PE2, "SELL")], e)
    check("TC-TSG2-0061", "with the fill price, the quantity and why", len(e) == 2 and e[0]["entry_price"] == 74.0
          and e[0]["qty"] == 65 and "bank re-entry" in str(e[0]["note"]), e[:1])
    check("TC-TSG2-0061", "Telegram and the in-app event got each one too", len(SENT) == 2 and len(EVENTS) == 2
          and "Tigris 2" in SENT[0][0] and SENT[0][1].get("mode") == "live", (SENT[:1], EVENTS[:1]))
    m.square_off_all("EOD")


def t_adjustment_buy_live():
    fresh("adj")
    m, kite, _ = entered(mtm_sl_per_lot=1000)
    kite.set_px(H.CE2, 104.0)                       # −₹1,300: the basket SL
    H.minute(m, 11, 0)
    H.minute(m, 11, 1)                              # the CE buy lands
    e = [x["data"] for x in entries()]
    check("TC-TSG2-0062", "LIVE adjustment buy after the basket SL: one fleet event, a BUY of a CE",
          len(e) == 1 and e[0]["strategy_id"] == "TSG_V2" and e[0]["action"] == "BUY" and str(e[0]["symbol"]).endswith("CE")
          and "adjustment after SL" in str(e[0]["note"]) and e[0]["entry_price"], e)
    m.square_off_all("EOD")


def t_paper_stays_home():
    fresh("paper")
    m, kite, _ = entered(mode="PAPER", mtm_bank_per_lot=1000)
    kite.set_px(H.CE2, 74.0); kite.set_px(H.PE2, 72.0)
    H.minute(m, 10, 0)
    H.minute(m, 10, 1)
    check("TC-TSG2-0063", "PAPER: Telegram and the in-app event say paper, nothing goes to the fleet",
          len(SENT) == 2 and SENT[0][1].get("mode") == "paper" and len(EVENTS) == 2 and not entries(), (SENT[:1], entries()))
    m.square_off_all("EOD")


def t_failure_never_breaks_a_landing():
    fresh("fail")
    try:
        m, kite, _ = entered(mtm_bank_per_lot=1000)
        TG.notify_trade_entry = lambda d: 1 / 0
        kite.set_px(H.CE2, 74.0); kite.set_px(H.PE2, 72.0)
        H.minute(m, 10, 0)
        H.minute(m, 10, 1)
        L = m._core.legs
        check("TC-TSG2-0064", "a notify that raises: both shorts are still re-sold and the day goes on",
              L.get("L1#1") is not None and L["L1#1"].state == H.L_OPEN and L.get("L2#1") is not None
              and L["L2#1"].state == H.L_OPEN and m._core.state == H.D_OPEN, sorted(L))
        m.square_off_all("EOD")
    finally:
        TG.notify_trade_entry = REAL_ENTRY
    src = (HERE.parent / "tsg_v2_manager.py").read_text(encoding="utf-8")
    land = src[src.index("    def _land("):src.index("    def _notify_landing(")]
    check("TC-TSG2-0064", "_land announces every order that fills (source)", "self._notify_landing(leg, what)" in land)


ALL = [t_noon_buy_live, t_bank_reentry_live, t_adjustment_buy_live, t_paper_stays_home, t_failure_never_breaks_a_landing]

if __name__ == "__main__":
    for t in ALL:
        try:
            t()
        except Exception as e:
            import traceback; traceback.print_exc()
            check("TC-TSG2-006x", f"{t.__name__} raised {e!r}", False)
    bad = FAILS + H.FAILS
    if bad:
        print(f"\n{len(bad)} FAILURES: {bad}")
        sys.exit(1)
    print(f"\nALL TSG_V2 LANDING ALERTS PASSED ({len(ALL)} scenarios)")
