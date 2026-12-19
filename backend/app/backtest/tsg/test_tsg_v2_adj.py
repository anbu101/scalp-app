# backend/app/backtest/tsg/test_tsg_v2_adj.py
#
# ── TSG_V2_20261216 ── TSG_V2 ("Tigris 2") backtest rules in the pure core
# simulate_tsg_day: the adjustment BUY after an IV stop and after the basket
# MTM SL, its trailing exit, the bank leaving it open, and TSG_V1 unchanged
# when the rule is off. No DB. TC-TSG2-0001 … TC-TSG2-0010.
# ── TSG_V2_ED11_20261216 ── TC-TSG2-0019 … 0021: the buy after the basket SL only from adj_sl_from.
#
# Run: python3 backend/app/backtest/tsg/test_tsg_v2_adj.py

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "ic"))
sys.path.insert(0, os.path.dirname(__file__))

from backtest_tsg_runner import simulate_tsg_day, TSG_V2_BT_DEFAULTS  # noqa: E402

HEDGES = {"L1": "L3", "L2": "L4"}
Q = 650


def _legs():
    return [
        {"id": "L1", "action": "SELL", "entry_price": 100.0, "qty": Q, "opt_type": "CE", "premium_max": 120},
        {"id": "L2", "action": "SELL", "entry_price": 100.0, "qty": Q, "opt_type": "PE", "premium_max": 120},
        {"id": "L3", "action": "BUY", "entry_price": 5.0, "qty": Q, "opt_type": "CE", "premium_max": 5},
        {"id": "L4", "action": "BUY", "entry_price": 5.0, "qty": Q, "opt_type": "PE", "premium_max": 5},
    ]


def _marks(minutes, over=None):
    base = {"L1": 100.0, "L2": 100.0, "L3": 5.0, "L4": 5.0}
    out = {m: dict(base) for m in minutes}
    for m, d in (over or {}).items():
        for mm in minutes:
            if mm >= m:
                out[mm].update(d)
    return out


class Restrike:
    """Ladder stub: buy candidate priced by `path` {minute: px}."""
    def __init__(self, path, symbol="NIFTYCE_BUY"):
        self.path, self.symbol, self.calls = path, symbol, []

    def __call__(self, m, opt_type, cap):
        self.calls.append((m, opt_type, cap))
        if cap <= 0:
            return None
        series = {mm: px for mm, px in self.path.items() if mm >= m}
        if m not in series or series[m] > cap:
            return None
        return {"symbol": f"{self.symbol}_{opt_type}", "entry_price": series[m],
                "marks": series, "strike": 26000, "expiry": "2026-12-22"}


ADJ = dict(adj_caps={"CE": 100.0, "PE": 0.0}, adj_after_iv=True, adj_after_sl=True,
           adj_trail_arm_pct=75.0, adj_trail_pct=25.0)


def _iv(minutes, l1=None):
    return {m: {"L1": (l1 or {}).get(m, 0.10), "L2": 0.10} for m in minutes}


def test_tc_tsg2_0001_rule_off_is_v1():
    """TC-TSG2-0001: with no adjustment caps the day is exactly TSG_V1's."""
    minutes = list(range(0, 600, 60))
    mk = _marks(minutes, {120: {"L1": 140.0}})
    ivs = _iv(minutes, {120: 0.20})
    thr = {"L1": 0.14, "L2": 0.14}
    a = simulate_tsg_day(_legs(), minutes, _marks(minutes, {120: {"L1": 140.0}}), 0.0,
                         iv_by_minute=ivs, hedge_map=dict(HEDGES), iv_thresholds=thr,
                         restrike_fn=Restrike({m: 50.0 for m in minutes}))
    b = simulate_tsg_day(_legs(), minutes, mk, 0.0, iv_by_minute=ivs,
                         hedge_map=dict(HEDGES), iv_thresholds=thr)
    assert a["exits"] == b["exits"] and a["mtm_final"] == b["mtm_final"]
    assert not a["reentries"]


def test_tc_tsg2_0002_iv_stop_buys_ce_next_minute():
    """TC-TSG2-0002: an IV stop on the CE short buys one CE ≤ ₹100, same qty, at the next minute's close."""
    minutes = list(range(0, 600, 60))
    rs = Restrike({m: 60.0 for m in minutes})
    res = simulate_tsg_day(_legs(), minutes, _marks(minutes, {120: {"L1": 140.0}}), 0.0,
                           iv_by_minute=_iv(minutes, {120: 0.20}), hedge_map=dict(HEDGES),
                           iv_thresholds={"L1": 0.14, "L2": 0.14}, restrike_fn=rs, **ADJ)
    assert res["exits"]["L1"]["reason"] == "IV_SL" and res["exits"]["L3"]["reason"] == "IV_SL_HEDGE"
    adj = [k for k, v in res["reentries"].items() if v.get("action") == "BUY"]
    assert len(adj) == 1
    info = res["reentries"][adj[0]]
    assert adj[0].startswith("L1ADJ") and info["ts"] == 180 and info["qty"] == Q
    assert info["entry_price"] == 60.0 and rs.calls[0] == (180, "CE", 100.0)
    assert res["exits"][adj[0]]["reason"] == "EOD"


def test_tc_tsg2_0003_pe_stop_no_buy_when_pe_cap_off():
    """TC-TSG2-0003: an IV stop on the PE short buys nothing (PE cap 0)."""
    minutes = list(range(0, 600, 60))
    ivs = {m: {"L1": 0.10, "L2": 0.20 if m >= 120 else 0.10} for m in minutes}
    res = simulate_tsg_day(_legs(), minutes, _marks(minutes, {120: {"L2": 140.0}}), 0.0,
                           iv_by_minute=ivs, hedge_map=dict(HEDGES),
                           iv_thresholds={"L1": 0.14, "L2": 0.14},
                           restrike_fn=Restrike({m: 60.0 for m in minutes}), **ADJ)
    assert res["exits"]["L2"]["reason"] == "IV_SL"
    assert not any(v.get("action") == "BUY" for v in res["reentries"].values())


def test_tc_tsg2_0004_trailing_exit():
    """TC-TSG2-0004: the buy arms at +75 % and exits on the first close 25 % under its best close (ADJ_TRAIL)."""
    minutes = list(range(0, 900, 60))
    path = {m: 40.0 for m in minutes}
    path.update({300: 72.0, 360: 80.0, 420: 61.0, 480: 59.0})   # best 80 → exit ≤ 60
    res = simulate_tsg_day(_legs(), minutes, _marks(minutes, {120: {"L1": 140.0}}), 0.0,
                           iv_by_minute=_iv(minutes, {120: 0.20}), hedge_map=dict(HEDGES),
                           iv_thresholds={"L1": 0.14, "L2": 0.14},
                           restrike_fn=Restrike(path), **ADJ)
    adj = next(k for k, v in res["reentries"].items() if v.get("action") == "BUY")
    assert res["exits"][adj]["reason"] == "ADJ_TRAIL" and res["exits"][adj]["ts"] == 480
    assert res["exits"][adj]["price"] == 59.0


def test_tc_tsg2_0005_mtm_sl_then_buy_runs_alone():
    """TC-TSG2-0005: after the basket MTM SL the CE buy (CE short lost most) lands next minute and runs to EOD with no basket SL."""
    minutes = list(range(0, 600, 60))
    mk = _marks(minutes, {120: {"L1": 170.0, "L3": 9.0}})       # CE short −70 → SL 35k hit
    path = {m: 90.0 for m in minutes}
    path.update({240: 30.0})                                       # buy deep in loss: no SL on it
    res = simulate_tsg_day(_legs(), minutes, mk, 0.0, mtm_sl=35000.0,
                           restrike_fn=Restrike(path), **ADJ)
    assert res["day_exit_reason"] == "MTM_SL"
    assert all(res["exits"][i]["reason"] == "MTM_SL" for i in ("L1", "L2", "L3", "L4"))
    adj = next(k for k, v in res["reentries"].items() if v.get("action") == "BUY")
    assert res["reentries"][adj]["ts"] == 180 and res["reentries"][adj]["src_id"] == "L1"
    assert res["exits"][adj]["reason"] == "EOD" and res["exits"][adj]["ts"] == 540


def test_tc_tsg2_0006_sl_buy_follows_worst_short():
    """TC-TSG2-0006: when the PE short lost most at the SL, no buy (PE cap 0) — the CE is not bought instead."""
    minutes = list(range(0, 600, 60))
    mk = _marks(minutes, {120: {"L1": 120.0, "L2": 160.0}})
    rs = Restrike({m: 60.0 for m in minutes})
    res = simulate_tsg_day(_legs(), minutes, mk, 0.0, mtm_sl=35000.0, restrike_fn=rs, **ADJ)
    assert res["day_exit_reason"] == "MTM_SL"
    assert not any(v.get("action") == "BUY" for v in res["reentries"].values())
    assert rs.calls == []


def test_tc_tsg2_0007_no_buy_on_eod_minute():
    """TC-TSG2-0007: a stop on the minute before EOD buys nothing (it would land on the EOD minute)."""
    minutes = list(range(0, 600, 60))
    res = simulate_tsg_day(_legs(), minutes, _marks(minutes, {480: {"L1": 140.0}}), 0.0,
                           iv_by_minute=_iv(minutes, {480: 0.20}), hedge_map=dict(HEDGES),
                           iv_thresholds={"L1": 0.14, "L2": 0.14},
                           restrike_fn=Restrike({m: 60.0 for m in minutes}), **ADJ)
    assert res["exits"]["L1"]["reason"] == "IV_SL"
    assert not res["reentries"]


def test_tc_tsg2_0008_bank_leaves_buy_open():
    """TC-TSG2-0008: the bank closes the open shorts only; the adjustment buy stays open."""
    minutes = list(range(0, 900, 60))
    mk = _marks(minutes, {120: {"L1": 140.0}, 360: {"L2": 20.0}})
    path = {m: 60.0 for m in minutes}
    path.update({m: 120.0 for m in minutes if m >= 360})
    res = simulate_tsg_day(_legs(), minutes, mk, 0.0,
                           iv_by_minute=_iv(minutes, {120: 0.20}), hedge_map=dict(HEDGES),
                           iv_thresholds={"L1": 0.14, "L2": 0.14},
                           mtm_bank_target=45000.0, bank_mode="RESTRIKE",
                           restrike_fn=Restrike(path), **dict(ADJ, adj_trail_arm_pct=0.0))
    assert res["exits"]["L2"]["reason"] == "MTM_BANK"
    adj = next(k for k, v in res["reentries"].items() if v.get("action") == "BUY")
    assert res["exits"][adj]["reason"] == "EOD"


def test_tc_tsg2_0009_buy_counts_in_day_mtm():
    """TC-TSG2-0009: the buy is part of day MTM — its loss can trip the basket MTM SL."""
    minutes = list(range(0, 600, 60))
    mk = _marks(minutes, {120: {"L1": 120.0}})          # CE short −20 × 650 = −13k after IV stop
    path = {m: 100.0 for m in minutes}
    path.update({300: 40.0})                              # buy −60 × 650 = −39k
    res = simulate_tsg_day(_legs(), minutes, mk, 0.0, mtm_sl=35000.0,
                           iv_by_minute=_iv(minutes, {120: 0.20}), hedge_map=dict(HEDGES),
                           iv_thresholds={"L1": 0.14, "L2": 0.14},
                           restrike_fn=Restrike(path), **dict(ADJ, adj_after_sl=False))
    adj = next(k for k, v in res["reentries"].items() if v.get("action") == "BUY")
    assert res["exits"][adj]["reason"] == "MTM_SL" and res["exits"][adj]["ts"] == 300


def test_tc_tsg2_0010_edition_defaults():
    """TC-TSG2-0010: the TSG_V2 backtest defaults are the study pick, Edition 1.1 (wings ₹5, IV Δ4.5, bank ₹35k RESTRIKE ≤14:30, CE buy ₹110 after IV + SL, the SL buy from 14:00, trail 75/25)."""
    d = TSG_V2_BT_DEFAULTS
    assert [l["premium_max"] for l in d["legs"]] == [120, 120, 5, 5]
    assert all(l["lots"] == 10 for l in d["legs"])
    # ── TSG_V2_ED11_20261216 ── Edition 1.1: bank 45,000 → 35,000, cap 100 → 110, adj_sl_from 14:00
    # ── TSG2_BANK_PER_LOT_20261219 ── (DEF-225) ₹3,500 a lot, was a ₹35,000 run total
    assert (d["iv_sl_delta_pts"], d["mtm_bank_per_lot"], d["bank_mode"], d["bank_reentry_cutoff"]) == (4.5, 3500, "RESTRIKE", "14:30")
    assert (d["adj_buy_ce_max"], d["adj_buy_pe_max"], d["adj_after_iv_sl"], d["adj_after_mtm_sl"]) == (110, 0, True, True)
    assert d["adj_sl_from"] == "14:00"
    assert (d["adj_trail_arm_pct"], d["adj_trail_giveback_pct"], d["adj_sl_pct"], d["mtm_sl_per_lot"]) == (75, 25, 0, 3500)


# ── TSG_V2_ED11_20261216 BEGIN ── Edition 1.1: the buy after the basket SL only from adj_sl_from
def _sl_day(**kw):
    minutes = list(range(0, 600, 60))
    mk = _marks(minutes, {120: {"L1": 170.0, "L3": 9.0}})       # CE short −70 → SL 35k hit at 120
    rs = Restrike({m: 90.0 for m in minutes})
    res = simulate_tsg_day(_legs(), minutes, mk, 0.0, mtm_sl=35000.0, restrike_fn=rs, **ADJ, **kw)
    return res, rs


def test_tc_tsg2_0019_sl_buy_before_from_skipped():
    """TC-TSG2-0019: a basket SL whose buy would land before adj_sl_from buys nothing — the day ends as TSG_V1's."""
    res, rs = _sl_day(adj_sl_from_ts=181)                           # buy would land at 180 < 181
    assert res["day_exit_reason"] == "MTM_SL"
    assert all(res["exits"][i]["reason"] == "MTM_SL" for i in ("L1", "L2", "L3", "L4"))
    assert not [k for k, v in res["reentries"].items() if v.get("action") == "BUY"]
    assert not rs.calls                                             # no ladder search at all


def test_tc_tsg2_0020_sl_buy_at_from_placed():
    """TC-TSG2-0020: a basket SL whose buy lands at or after adj_sl_from buys the CE as before (the boundary minute counts)."""
    for frm in (180, 0, None):
        res, _ = _sl_day(adj_sl_from_ts=frm)
        adj = [k for k, v in res["reentries"].items() if v.get("action") == "BUY"]
        assert len(adj) == 1 and res["reentries"][adj[0]]["ts"] == 180, frm
        assert res["exits"][adj[0]]["reason"] == "EOD"


def test_tc_tsg2_0021_iv_buy_ignores_sl_from():
    """TC-TSG2-0021: adj_sl_from never holds back the buy after an IV stop."""
    minutes = list(range(0, 600, 60))
    rs = Restrike({m: 60.0 for m in minutes})
    res = simulate_tsg_day(_legs(), minutes, _marks(minutes, {120: {"L1": 140.0}}), 0.0,
                           iv_by_minute=_iv(minutes, {120: 0.20}), hedge_map=dict(HEDGES),
                           iv_thresholds={"L1": 0.14, "L2": 0.14}, restrike_fn=rs,
                           adj_sl_from_ts=10 ** 9, **ADJ)
    assert res["exits"]["L1"]["reason"] == "IV_SL"
    adj = [k for k, v in res["reentries"].items() if v.get("action") == "BUY"]
    assert len(adj) == 1 and res["reentries"][adj[0]]["ts"] == 180
# ── TSG_V2_ED11_20261216 END ──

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
