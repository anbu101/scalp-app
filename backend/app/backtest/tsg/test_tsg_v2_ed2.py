# backend/app/backtest/tsg/test_tsg_v2_ed2.py
#
# ── TSG_V2_ED2_20261217 ── TSG_V2 "Tigris 2" Edition 2 in the pure backtest core
# simulate_tsg_day: the noon buy (its resting stop, break-even move, 13:30
# check, its MTM in the day SL but not in the bank, the basket SL closing it,
# no buy after the basket SL while it shows a P&L, the day-MTM skip, never a
# held symbol) and the Edition 2 defaults. No DB. TC-TSG2-0029 … TC-TSG2-0035.
#
# Run: python3 backend/app/backtest/tsg/test_tsg_v2_ed2.py

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "ic"))
sys.path.insert(0, os.path.dirname(__file__))

from backtest_tsg_runner import simulate_tsg_day, TSG_V2_BT_DEFAULTS  # noqa: E402

Q = 650
HEDGES = {"L1": "L3", "L2": "L4"}
MIN = list(range(0, 900, 60))          # minute 120 plays "12:00"


def _legs():
    return [
        {"id": "L1", "action": "SELL", "entry_price": 100.0, "qty": Q, "opt_type": "CE", "premium_max": 120, "symbol": "S_CE"},
        {"id": "L2", "action": "SELL", "entry_price": 100.0, "qty": Q, "opt_type": "PE", "premium_max": 120, "symbol": "S_PE"},
        {"id": "L3", "action": "BUY", "entry_price": 5.0, "qty": Q, "opt_type": "CE", "premium_max": 5, "symbol": "W_CE"},
        {"id": "L4", "action": "BUY", "entry_price": 5.0, "qty": Q, "opt_type": "PE", "premium_max": 5, "symbol": "W_PE"},
    ]


def _marks(over=None):
    base = {"L1": 100.0, "L2": 100.0, "L3": 5.0, "L4": 5.0}
    out = {m: dict(base) for m in MIN}
    for m, d in (over or {}).items():
        for mm in MIN:
            if mm >= m:
                out[mm].update(d)
    return out


def _noon(path, hl=None, check=None, min_mtm=0.0, sym="N_CE", seen=None):
    """noon argument: the pick returns `sym` priced by `path` {minute: close} unless it is held."""
    def pick(m, ot, cap, held):
        if seen is not None:
            seen.append(set(held))
        if sym in held:
            return None
        close = {mm: px for mm, px in path.items() if mm >= m}
        return {"symbol": sym, "price": close[m], "close": close, "hl": dict(hl or {}),
                "strike": 26000, "expiry": "2026-12-22"}
    return {"ts": 120, "dir": "CE", "cap": 120.0, "stop_pct": 40.0, "be_pct": 50.0, "qty": Q,
            "min_mtm": min_mtm, "pick_fn": pick, "check_ts": check}


def _path(**pts):
    """close path from minute 120: 100 until a change {minute: px} (carried forward)."""
    out, px = {}, 100.0
    pts = {int(k[1:]): v for k, v in pts.items()}
    for m in MIN:
        if m in pts:
            px = pts[m]
        if m >= 120:
            out[m] = px
    return out


def test_tc_tsg2_0029_ed2_defaults():
    """TC-TSG2-0029: the backtest default is Edition 2 — wings ≤ ₹3.5 away from expiry, the post-SL buy
    on expiry day only, the noon buy 12:00 ±0.25 % ≤ ₹120, stop 40 %, break-even +50 %, check 13:30,
    skip below −₹2,000/lot; Edition 1.1's bank, caps and 14:00 stay."""
    d = TSG_V2_BT_DEFAULTS
    assert (d["wing_max_away"], d["adj_sl_expiry_only"], d["noon_buy"]) == (3.5, True, True)
    assert (d["noon_time"], d["noon_move_pct"], d["noon_cap"], d["noon_stop_pct"], d["noon_be_pct"],
            d["noon_check"], d["noon_min_mtm_per_lot"]) == ("12:00", 0.25, 120, 40, 50, "13:30", 2000)
    # ── TSG2_BANK_PER_LOT_20261219 ── (DEF-225) the bank is ₹3,500 a lot (₹35,000 at the Edition's 10 lots)
    assert (d["mtm_bank_per_lot"], d["adj_buy_ce_max"], d["adj_sl_from"]) == (3500, 110, "14:00")
    assert "mtm_bank_target" not in d and d["legs"][0]["lots"] == 10
    assert [l["premium_max"] for l in d["legs"]] == [120, 120, 5, 5]


def test_tc_tsg2_0030_resting_stop_fills_at_stop_or_high():
    """TC-TSG2-0030: the stop rests at −40 %: a minute whose low reaches it fills at the stop (₹60);
    a minute wholly below it fills at that minute's high."""
    r = simulate_tsg_day(_legs(), MIN, _marks(), 0.0, noon=_noon(_path(m180=58.0), hl={180: (70.0, 55.0)}))
    n = r["noon"]
    assert (n["reason"], n["xts"], n["xp"], n["ep"], n["ets"]) == ("NOON_SL", 180, 60.0, 100.0, 120), n
    r = simulate_tsg_day(_legs(), MIN, _marks(), 0.0, noon=_noon(_path(m180=46.0), hl={180: (50.0, 45.0)}))
    assert (r["noon"]["reason"], r["noon"]["xp"]) == ("NOON_SL", 50.0), r["noon"]


def test_tc_tsg2_0031_break_even_after_plus_50():
    """TC-TSG2-0031: a 1m close at exactly +50 % moves the stop to entry; a later low through it exits at
    entry (NOON_BE, P&L 0). Below +50 % the stop stays at −40 %."""
    r = simulate_tsg_day(_legs(), MIN, _marks(), 0.0,
                         noon=_noon(_path(m180=150.0, m240=98.0), hl={240: (151.0, 97.0)}))
    assert (r["noon"]["reason"], r["noon"]["xts"], r["noon"]["xp"]) == ("NOON_BE", 240, 100.0), r["noon"]
    r = simulate_tsg_day(_legs(), MIN, _marks(), 0.0,
                         noon=_noon(_path(m180=149.0, m240=98.0), hl={240: (151.0, 97.0)}))
    assert r["noon"]["reason"] == "EOD" and r["noon"]["xp"] == 98.0, r["noon"]


def test_tc_tsg2_0032_check_time_sells_below_entry():
    """TC-TSG2-0032: at the check minute (13:30) the buy is sold on the close when below entry;
    at or above entry it runs on to EOD."""
    r = simulate_tsg_day(_legs(), MIN, _marks(), 0.0, noon=_noon(_path(m240=95.0), check=240))
    assert (r["noon"]["reason"], r["noon"]["xts"], r["noon"]["xp"]) == ("NOON_TIME", 240, 95.0), r["noon"]
    r = simulate_tsg_day(_legs(), MIN, _marks(), 0.0, noon=_noon(_path(m240=100.0, m300=130.0), check=240))
    assert (r["noon"]["reason"], r["noon"]["xts"], r["noon"]["xp"]) == ("EOD", 840, 130.0), r["noon"]


def test_tc_tsg2_0033_day_sl_counts_noon_and_closes_it():
    """TC-TSG2-0033: the noon buy's loss joins the day SL (basket −₹26,000 + noon −₹26,000 ≤ −₹35,000):
    the basket stops and the noon buy closes on that minute's close (MTM_SL). The basket alone does not stop."""
    mk = _marks({300: {"L1": 140.0}})
    r = simulate_tsg_day(_legs(), MIN, mk, 0.0, 35000.0, hedge_map=dict(HEDGES), noon=_noon(_path(m300=60.0)))
    assert r["day_exit_reason"] == "MTM_SL" and r["exits"]["L1"]["ts"] == 300, r["day_exit_reason"]
    assert (r["noon"]["reason"], r["noon"]["xts"], r["noon"]["xp"]) == ("MTM_SL", 300, 60.0), r["noon"]
    r0 = simulate_tsg_day(_legs(), MIN, _marks({300: {"L1": 140.0}}), 0.0, 35000.0, hedge_map=dict(HEDGES))
    assert r0["day_exit_reason"] == "EOD"


class _Rs:
    def __call__(self, m, ot, cap):
        series = {mm: 60.0 for mm in MIN if mm >= m}
        return {"symbol": "ADJ_CE", "entry_price": 60.0, "marks": series, "strike": 26100, "expiry": "2026-12-22"}


def test_tc_tsg2_0034_no_sl_buy_while_noon_shows_pnl():
    """TC-TSG2-0034: after the basket SL no call is bought while the noon buy shows a profit or loss;
    with the noon buy flat at the stop (or none) the call is bought as before."""
    adj = dict(adj_caps={"CE": 110.0, "PE": 0.0}, adj_after_sl=True, restrike_fn=_Rs())
    mk = {"L1": 160.0}                                      # basket −₹39,000 → SL on its own
    r = simulate_tsg_day(_legs(), MIN, _marks({300: mk}), 0.0, 35000.0, hedge_map=dict(HEDGES),
                         noon=_noon(_path(m300=90.0)), **adj)
    assert r["day_exit_reason"] == "MTM_SL" and r["noon"]["reason"] == "MTM_SL"
    assert not any(v.get("action") == "BUY" for v in r["reentries"].values()), r["reentries"]
    r = simulate_tsg_day(_legs(), MIN, _marks({300: mk}), 0.0, 35000.0, hedge_map=dict(HEDGES),
                         noon=_noon(_path(m300=100.0)), **adj)
    assert any(v.get("action") == "BUY" for v in r["reentries"].values()), "flat noon buy: call bought"


def test_tc_tsg2_0035_skip_rules_and_bank():
    """TC-TSG2-0035: no noon buy when the day MTM at noon is below −min (noon_skip "day MTM"), nor on a
    symbol the basket holds (the pick never sees it; "no strike"); the bank ignores the noon buy's MTM."""
    r = simulate_tsg_day(_legs(), MIN, _marks({120: {"L1": 140.0}}), 0.0,
                         noon=_noon(_path(), min_mtm=20000.0))
    assert r["noon"] is None and r["noon_skip"] == "day MTM", (r["noon"], r["noon_skip"])
    seen = []
    r = simulate_tsg_day(_legs(), MIN, _marks(), 0.0, noon=_noon(_path(), sym="S_CE", seen=seen))
    assert r["noon"] is None and r["noon_skip"] == "no strike" and {"S_CE", "S_PE", "W_CE", "W_PE"} <= seen[0]
    # basket +₹19,500 and noon +₹13,000 at minute 240: a ₹20,000 bank stays shut (basket only)
    mk = _marks({240: {"L1": 85.0, "L2": 85.0}})
    r = simulate_tsg_day(_legs(), MIN, mk, 0.0, mtm_bank_target=20000.0, bank_mode="RESTRIKE",
                         restrike_fn=_Rs(), noon=_noon(_path(m240=120.0)))
    assert r["banks"] == 0 and r["noon"]["reason"] == "EOD", (r["banks"], r["noon"])


if __name__ == "__main__":
    fails = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print("  PASS ", name)
            except AssertionError as e:
                fails += 1
                print("  FAIL ", name, e)
    print(f"\n{'ALL PASS' if not fails else f'{fails} FAILED'}")
    sys.exit(1 if fails else 0)
