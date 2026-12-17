# backend/app/engine/tsg/test_tsg_v2_ed2_live.py
#
# ── TSG_V2_ED2_20261217 ── TSG_V2 "Tigris 2" Edition 2 through the REAL manager +
# ExecutionRouter over the Kite-shaped fake broker (harness: test_tsg_v2_live):
#   TC-TSG2-0036  noon buy, PAPER: spot at entry from the index; at 12:00 a move
#                 ≥ 0.25 % buys the dearest CE ≤ ₹120 not held, the same minute;
#                 its resting stop fires on the ~4 s refresh
#   TC-TSG2-0037  no noon buy on a small move, or when the day is below −₹2,000/lot;
#                 decided once; LIVE places a real BUY at the broker
#   TC-TSG2-0038  break-even after a +50 % close; the 13:30 check sells below entry
#   TC-TSG2-0039  its MTM joins the day SL, which closes it; no SL buy while it shows
#                 a P&L; the bank ignores it
#   TC-TSG2-0040  away from expiry: wings ≤ ₹3.5 and no buy after the basket SL;
#                 on expiry day the legs' ₹5 cap
# Run standalone:  python3 test_tsg_v2_ed2_live.py
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_tsg_v2_live as H                                      # noqa: E402
from app.engine.tsg.tsg_live_core import L_OPEN, L_CLOSED, D_CLOSED  # noqa: E402

check, minute = H.check, H.minute
ED2 = {"noon_buy": True, "noon_time": "12:00", "noon_move_pct": 0.25, "noon_cap": 120,
       "noon_stop_pct": 40, "noon_be_pct": 50, "noon_check": "13:30", "noon_min_mtm_per_lot": 2000,
       "wing_max_away": 3.5, "adj_sl_expiry_only": True}
SPOT = [24000.0]


def day(mode="PAPER", spot0=24000.0, expiry="2026-12-16", **over):
    m, kite, d = H.setup(cfg_over=dict(ED2, **over))
    SPOT[0] = spot0
    m.attach_spot_fn(lambda: SPOT[0])
    ch = H.chain()
    ok = m.enter_day((expiry, ch[1], ch[2]), mode=mode)
    return m, kite, ok


def t_noon_paper():
    m, kite, ok = day()
    c = m._core
    check("NOON: entry records the index spot", ok and c.spot_ref == 24000.0 and c.spot_src == "index",
          f"{c.spot_ref} {c.spot_src}")
    check("NOON: config on the core (lots 1 → skip below −₹2,000, qty 65)",
          c.noon_on and c.noon_min_mtm == 2000 and c.noon_qty == 65 and c.is_expiry)
    minute(m, 11, 59)
    check("NOON: nothing before 12:00", "NOON" not in c.legs and c.noon_done == "")
    SPOT[0] = 24070.0                                   # +0.29 %
    minute(m, 12, 0)
    n = c.legs.get("NOON")
    check("NOON: 12:00 buys the dearest CE ≤ ₹120 not held, the same minute",
          n is not None and n.state == L_OPEN and n.action == "BUY" and n.symbol == H.CE1
          and n.entry_price == 120.0 and n.qty == 65 and n.noon and not n.adj, str(n))
    check("NOON: resting stop at −40 %, status TAKEN", n is not None and abs(n.stop_px - 72.0) < 1e-9
          and c.noon_done == "TAKEN", f"{getattr(n, 'stop_px', None)} {c.noon_done}")
    check("NOON: never the basket's hedge", c.hedge_of("L1") == "L3")
    kite.set_px(H.CE1, 71.0)
    m.refresh_display()
    check("NOON: stop fires on the ~4 s refresh (NOON_SL)", n.state == L_CLOSED and n.exit_reason == "NOON_SL",
          f"{n.state} {n.exit_reason}")
    check("NOON: basket untouched", c.legs["L1"].state == L_OPEN and c.legs["L2"].state == L_OPEN)
    m.square_off_all("EOD")


def t_noon_skips_and_live():
    m, kite, _ = day()
    SPOT[0] = 24024.0                                   # +0.10 %
    minute(m, 12, 0)
    check("NOON: a +0.10 % move buys nothing", "NOON" not in m._core.legs
          and m._core.noon_done == "move +0.10%", m._core.noon_done)
    SPOT[0] = 24200.0
    minute(m, 12, 1)
    check("NOON: decided once a day", "NOON" not in m._core.legs)
    m.square_off_all("EOD")
    m, kite, _ = day()
    kite.set_px(H.CE2, 120.0)                           # basket −₹2,340 at 1 lot
    SPOT[0] = 24100.0
    minute(m, 12, 0)
    check("NOON: no buy when the day is below −₹2,000/lot", "NOON" not in m._core.legs
          and m._core.noon_done.startswith("day MTM"), m._core.noon_done)
    m.square_off_all("EOD")
    m, kite, ok = day(mode="LIVE")
    n0 = len(kite.events)
    SPOT[0] = 23900.0                                   # −0.42 % → PE
    minute(m, 12, 0)
    n = m._core.legs.get("NOON")
    check("NOON LIVE: a real BUY of the dearest PE ≤ ₹120 not held", ok and n is not None
          and n.state == L_OPEN and n.symbol == H.PE1 and n.opt_type == "PE"
          and [e[0] for e in kite.kinds()[n0:]] == ["BUY"], f"{n} {kite.kinds()[n0:]}")
    m.square_off_all("EOD")
    check("NOON LIVE: EOD flattens it with the basket", kite.flat() and m._core.state == D_CLOSED)


def t_noon_be_and_check():
    m, kite, _ = day()
    SPOT[0] = 24070.0
    minute(m, 12, 0)
    n = m._core.legs["NOON"]
    kite.set_px(H.CE1, 180.0)                           # +50 %
    minute(m, 12, 10)
    check("NOON: +50 % close moves the stop to entry", n.be_on and n.stop_px == 120.0, f"{n.stop_px}")
    kite.set_px(H.CE1, 119.0)
    minute(m, 12, 11)
    check("NOON: back at entry → NOON_BE", n.state == L_CLOSED and n.exit_reason == "NOON_BE", n.exit_reason)
    m.square_off_all("EOD")
    m, kite, _ = day()
    SPOT[0] = 24070.0
    minute(m, 12, 0)
    n = m._core.legs["NOON"]
    kite.set_px(H.CE1, 110.0)
    minute(m, 13, 29)
    check("NOON: no check before 13:30", n.state == L_OPEN)
    minute(m, 13, 30)
    check("NOON: 13:30 close below entry → NOON_TIME", n.state == L_CLOSED and n.exit_reason == "NOON_TIME",
          n.exit_reason)
    m.square_off_all("EOD")


def t_noon_day_sl_and_bank():
    m, kite, _ = day(mtm_bank_per_lot=1000)
    SPOT[0] = 24070.0
    minute(m, 12, 0)
    c, n = m._core, m._core.legs["NOON"]
    kite.set_px(H.CE1, 140.0)                           # noon +₹1,300
    kite.set_px(H.CE2, 83.0)
    kite.set_px(H.PE2, 82.0)                            # basket +₹65
    minute(m, 12, 5)
    check("BANK: the noon buy's profit does not bank the basket", c.banks == 0 and c.legs["L1"].state == L_OPEN)
    kite.set_px(H.CE1, 100.0)                           # noon −₹1,300 (stop ₹72 not hit)
    kite.set_px(H.CE2, 110.0)                           # basket −₹1,690 → day −₹2,990 > −₹3,000
    minute(m, 12, 6)
    check("SL: basket + noon −₹2,990 holds", c.legs["L1"].state == L_OPEN)
    kite.set_px(H.CE2, 111.0)                           # day −₹3,055 ≤ −₹3,000
    minute(m, 12, 7)
    check("SL: the noon buy's loss tips the day SL; it closes with the basket",
          c.legs["L1"].exit_reason == "MTM_SL" and n.state == L_CLOSED and n.exit_reason == "MTM_SL",
          f"{c.legs['L1'].exit_reason} {n.exit_reason}")
    check("SL: no call bought while the noon buy shows a P&L (expiry day)",
          not [p for p in c.pending if p["kind"] == "SL"] and not any(getattr(l, "kind", "") == "SL" for l in c.legs.values()),
          str(c.pending))
    m.square_off_all("EOD")


def t_away_from_expiry():
    m, kite, ok = day(expiry="2026-12-22")
    L = m._core.legs
    check("WINGS: away from expiry the wings cost ≤ ₹3.5", ok and not m._core.is_expiry
          and L["L3"].symbol == "NIFTY26DEC25600CE" and L["L4"].symbol == "NIFTY26DEC22400PE",
          f"{L['L3'].symbol} {L['L4'].symbol}")
    kite.set_px(H.CE2, 140.0)                           # basket −₹3,640 → SL
    minute(m, 14, 30)
    check("SL BUY: away from expiry nothing is bought after the basket SL",
          L["L1"].exit_reason == "MTM_SL" and not m._core.pending and not m._core.post_sl, str(m._core.pending))
    m.square_off_all("EOD")
    m, kite, ok = day(expiry="2026-12-16")
    check("WINGS: on expiry day the legs' ₹5 cap", ok and m._core.legs["L3"].symbol == H.CEW
          and m._core.legs["L4"].symbol == H.PEW)
    kite.set_px(H.CE2, 140.0)
    minute(m, 14, 30)
    check("SL BUY: on expiry day the call is queued after the basket SL (no noon buy)",
          [p["kind"] for p in m._core.pending] == ["SL"], str(m._core.pending))
    m.square_off_all("EOD")


ALL = [t_noon_paper, t_noon_skips_and_live, t_noon_be_and_check, t_noon_day_sl_and_bank, t_away_from_expiry]


def test_tsg_v2_ed2_live():
    for t in ALL:
        t()
    assert not H.FAILS, H.FAILS


if __name__ == "__main__":
    for t in ALL:
        try:
            t()
        except Exception as e:
            import traceback; traceback.print_exc()
            check(f"{t.__name__} raised {e!r}", False)
    if H.FAILS:
        print(f"\n{len(H.FAILS)} FAILURES: {H.FAILS}")
        sys.exit(1)
    print(f"\nALL TSG_V2 EDITION 2 LIVE FLOWS PASSED ({len(ALL)} scenarios)")
