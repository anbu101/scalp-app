# backend/app/backtest/ic/test_ic4_icefield_bt.py — fence IC4_ICEFIELD_20261211
#
# Icefield (IC_V4) backtest engine: simulate_session(second_condor=…, rsi_hold=…).
#   TC-IC4-0101  R: stop touched with the previous minute's RSI stretched → held;
#                closes at the backstop (entry +55%) when that is touched
#   TC-IC4-0102  R: RSI eases with the close still over the stop → late stop at that close
#   TC-IC4-0103  R: RSI eases with the close under the stop → stop restored, next touch stops
#   TC-IC4-0104  R: RSI not stretched, or before "hold from" → normal stop
#   TC-IC4-0105  H: both shorts out → L1N..L4N open at that minute's closes, no target,
#                partners L1N↔L2N (MTC_COST), no adjustment from their stops
#   TC-IC4-0106  H: a short still open at that minute → skipped (flag)
#   TC-IC4-0107  H: a modelled wing (no candles, a price) opens at that price
#   TC-IC4-0108  neither switch → the same rows as a call without them
#   ── IC4_ED2_20261213 ── T: trailing target on the adjustment buy
#   TC-IC4-0109  armed at +75 % of entry, closed (TP) at the first close 25 % under the best
#   TC-IC4-0110  never armed → no exit; the buy rides on (carried)
#   TC-IC4-0111  trail 0 / 0 → the leg behaves exactly as before (no trail flag, no exit)
# Synthetic data only; never touches backtest.db.
# Run: cd backend && python3 app/backtest/ic/test_ic4_icefield_bt.py
from __future__ import annotations

import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve()
BACKEND = str(HERE.parents[3])
if BACKEND not in sys.path:
    sys.path.insert(0, BACKEND)
os.environ.setdefault("SCALP_LOT_SIZE_OFFLINE", "1")

from app.backtest.ic.ic_v1_engine import simulate_session, norm_leg, norm_adjust   # noqa: E402

FAILS: list = []
OK = [0]


def check(name, ok, note=""):
    print(f"  {'PASS' if ok else 'FAIL'}  {name}{('  — ' + str(note)) if (note and not ok) else ''}")
    if ok:
        OK[0] += 1
    else:
        FAILS.append(name)


T0 = 1_800_000_000 - (1_800_000_000 % 60)
E = T0 + 60
N = 12


def C(ts, o, h=None, l=None, c=None):
    return {"ts": ts, "open": o, "high": o if h is None else h, "low": o if l is None else l,
            "close": o if c is None else c}


def flat(v, n=N):
    return [C(T0 + 60 * k, v) for k in range(n)]


LEGS = [norm_leg(x) for x in (
    {"id": "L1", "action": "SELL", "opt_type": "CE", "lots": 1, "premium_max": 85,
     "sl_val": 42, "sl_mode": "pct", "mtc_other_on_sl": True, "mtc_partner": "L2"},
    {"id": "L2", "action": "SELL", "opt_type": "PE", "lots": 1, "premium_max": 85,
     "sl_val": 42, "sl_mode": "pct", "mtc_other_on_sl": True, "mtc_partner": "L1"},
    {"id": "L3", "action": "BUY", "opt_type": "CE", "lots": 1, "premium_max": 4},
    {"id": "L4", "action": "BUY", "opt_type": "PE", "lots": 1, "premium_max": 4},
)]
SYMS = {"L1": "CE80", "L2": "PE80", "L3": "CE4", "L4": "PE4"}


def tod(ts):
    return (ts + 19800) % 86400


def rh(rsi, **kw):
    d = {"rsi": rsi, "level": 70, "backstop_pct": 55, "from_tod": 0, "restore": True}
    d.update(kw)
    return d


def run(cands, **kw):
    kw.setdefault("exit_mode", "NEXT_OPEN")
    return simulate_session([dict(l) for l in LEGS], {k: list(v) for k, v in cands.items()},
                            dict(SYMS), E, None, **kw)


def rows(r):
    return {t["leg"]: t for t in r["trades"]}


def l1_path(*highs_closes):
    """L1 candles: entry close 80 at T0, then (high, close) per minute from E."""
    c = [C(T0, 80)]
    for k, (h, cl) in enumerate(highs_closes, start=1):
        c.append(C(T0 + 60 * k, 80, h, 80, cl))
    while len(c) < N:
        c.append(C(T0 + 60 * len(c), 80))
    return c


def base(l1):
    return {"L1": l1, "L2": flat(80), "L3": flat(4.0), "L4": flat(4.0)}


def r_tests():
    print("── R: RSI hold")
    hot = {T0 + 60 * k: 75.0 for k in range(N)}
    # 0101 held, then backstop 124
    r = run(base(l1_path((120, 115), (118, 116), (126, 125))), rsi_hold=rh(hot))
    t = rows(r)
    check("TC-IC4-0101 held at the stop, closed at the backstop",
          t["L1"]["exit_reason"] == "SL" and t["L1"]["exit_ts"] == E + 120
          and abs(t["L1"]["exit_price"] - 124.0) < 1e-6 and r["flags"].get("rsi_held") == 1,
          (t["L1"]["exit_reason"], t["L1"]["exit_ts"] - T0, t["L1"]["exit_price"], r["flags"].get("rsi_held")))
    # 0102 late stop at the close
    eased = dict(hot)
    eased[E] = 60.0
    r = run(base(l1_path((120, 115), (119, 118))), rsi_hold=rh(eased))
    t = rows(r)
    check("TC-IC4-0102 RSI eased, close over the stop → late stop at that close",
          t["L1"]["exit_ts"] == E + 60 and t["L1"]["exit_price"] == 118 and r["flags"].get("rsi_late_stop") == 1,
          (t["L1"]["exit_ts"] - T0, t["L1"]["exit_price"], r["flags"]))
    # 0103 restore, then a normal stop at 113.6
    eased2 = dict(eased)
    eased2[E + 60] = 60.0                            # still eased at the next touch
    r = run(base(l1_path((120, 115), (112, 100), (115, 110))), rsi_hold=rh(eased2))
    t = rows(r)
    check("TC-IC4-0103 RSI eased, close under the stop → restored; next touch stops at 113.6",
          r["flags"].get("rsi_restored") == 1 and t["L1"]["exit_ts"] == E + 120
          and abs(t["L1"]["exit_price"] - 113.6) < 1e-6,
          (r["flags"], t["L1"]["exit_ts"] - T0, t["L1"]["exit_price"]))
    # 0104 not stretched / too early
    cool = {T0 + 60 * k: 55.0 for k in range(N)}
    r = run(base(l1_path((120, 115))), rsi_hold=rh(cool))
    t = rows(r)
    ok1 = t["L1"]["exit_ts"] == E and "rsi_held" not in r["flags"]
    r = run(base(l1_path((120, 115))), rsi_hold=rh(hot, from_tod=tod(E) + 3600))
    t = rows(r)
    check("TC-IC4-0104 not stretched / before 'hold from' → normal stop",
          ok1 and t["L1"]["exit_ts"] == E and "rsi_held" not in r["flags"])


def h_cands():
    """L1 stops at E; L2 re-pinned to cost and scratched at E+60 (hedge-flat test shape)."""
    c = base(l1_path((120, 115)))
    c["L2"] = [C(T0, 80), C(E, 75, 76, 70, 72), C(E + 60, 72, 85, 70, 84)] + \
              [C(T0 + 60 * k, 84) for k in range(3, N)]
    return c


H_TS = T0 + 240


def h_picks(wing_synth=False):
    l1n = [C(T0 + 60 * k, 70) for k in range(N)]
    l1n[6] = C(T0 + 360, 70, 100, 70, 95)            # 70*1.42 = 99.4 → stop at +6m
    l2n = [C(T0 + 60 * k, 60) for k in range(N)]
    l2n[8] = C(T0 + 480, 58, 61, 57, 59)              # at cost (60) after the re-pin
    p = {"L1": {"symbol": "CE70", "strike": 1, "expiry": "x", "candles": l1n},
         "L2": {"symbol": "PE60", "strike": 2, "expiry": "x", "candles": l2n},
         "L3": {"symbol": "CE3", "strike": 3, "expiry": "x", "candles": flat(3.0)},
         "L4": {"symbol": "PE3", "strike": 4, "expiry": "x", "candles": flat(3.0)}}
    if wing_synth:
        p["L4"] = {"symbol": "PE3S", "strike": 4, "expiry": "x", "price": 3.5,
                   "synthetic": True, "synth_kind": "wing", "candles": []}
    return p


def h_tests():
    print("── H: second condor")
    adj = {"L1": norm_adjust({"enabled": True, "lots": 1, "premium_max": 85, "sl_val": 30}),
           "L2": norm_adjust({"enabled": True, "lots": 1, "premium_max": 85, "sl_val": 30})}
    apk = {"L1": {"symbol": "CEA", "strike": 9, "expiry": "x", "candles": flat(60)},
           "L2": {"symbol": "PEA", "strike": 8, "expiry": "x", "candles": flat(60)},
           "L1N": {"symbol": "CEX", "strike": 7, "expiry": "x", "candles": flat(60)},
           "L2N": {"symbol": "PEX", "strike": 6, "expiry": "x", "candles": flat(60)}}
    r = run(h_cands(), adjust_on_sl=True, adjust_cfg=adj, adjust_picks=apk, adjust_fill="open",
            hedge_close_when_flat=True, second_condor={"ts": H_TS, "legs": h_picks()})
    t = rows(r)
    ok = all(k in t or k in r["carry_out"] for k in ("L1N", "L2N", "L3N", "L4N"))
    check("TC-IC4-0105 four legs L1N..L4N opened at that minute",
          ok and r["flags"].get("second_condor") == 1, (sorted(t), sorted(r["carry_out"]), r["flags"]))
    if ok and "L1N" in t and "L2N" in t:
        check("TC-IC4-0105 entries at that minute's closes; L1N stop 99.4",
              t["L1N"]["entry_ts"] == H_TS and t["L1N"]["entry_price"] == 70
              and t["L1N"]["exit_reason"] == "SL" and abs(t["L1N"]["exit_price"] - 99.4) < 1e-6,
              (t["L1N"]["entry_ts"] - T0, t["L1N"]["entry_price"], t["L1N"]["exit_reason"], t["L1N"]["exit_price"]))
        check("TC-IC4-0105 L2N moved to cost by its partner, scratched there (MTC_COST)",
              t["L2N"]["exit_reason"] == "MTC_COST" and abs(t["L2N"]["exit_price"] - 60) < 1e-6,
              (t["L2N"]["exit_reason"], t["L2N"]["exit_price"]))
    check("TC-IC4-0105 no adjustment from the second condor's stops",
          not any(str(x["leg"]).startswith(("L1NA", "L2NA")) or x.get("adjust_of") in ("L1N", "L2N")
                  for x in r["trades"]), [x["leg"] for x in r["trades"]])
    # 0106 a short still open at that minute
    r = run(h_cands(), second_condor={"ts": E, "legs": h_picks()})
    check("TC-IC4-0106 a short open at that minute → skipped",
          r["flags"].get("second_condor_skipped") == 1 and "second_condor" not in r["flags"]
          and not any(str(x["leg"]).endswith("N") for x in r["trades"]), r["flags"])
    # 0107 modelled wing
    r = run(h_cands(), hedge_close_when_flat=True, second_condor={"ts": H_TS, "legs": h_picks(wing_synth=True)})
    allrows = {**rows(r), **{k: v for k, v in r["carry_out"].items()}}
    l4n = allrows.get("L4N") or {}
    check("TC-IC4-0107 modelled wing opens at its price",
          r["flags"].get("second_condor") == 1 and float(l4n.get("entry_price") or 0) == 3.5,
          (r["flags"], l4n.get("entry_price") if l4n else None))


# ── IC4_ED2_20261213 ── T: trailing target on the adjustment buy
ADJ_TS = T0 + 120          # L1 stops at E (its high 120 ≥ 113.6); adjustment fills a minute later


def t_cands(*closes):
    """L1 stops at E; L1A fills at ADJ_TS (close 50), then one candle per close."""
    cands = base(l1_path((120, 115)))
    adj = [C(ADJ_TS, 50)] + [C(ADJ_TS + 60 * (k + 1), c) for k, c in enumerate(closes)]
    while len(adj) < N - 2:
        adj.append(C(ADJ_TS + 60 * len(adj), closes[-1]))
    return cands, {"L1": {"symbol": "CEA", "strike": 1, "expiry": "2026-01-01", "candles": adj}}


def t_run(closes, **adj_kw):
    cands, picks = t_cands(*closes)
    acfg = {"L1": norm_adjust({"enabled": True, "lots": 1, "premium_max": 100, "sl_val": 30, "sl_mode": "pct",
                               "tp_val": 0, "tp_mode": "pct", **adj_kw})}
    return run(cands, adjust_on_sl=True, adjust_cfg=acfg, adjust_delay_s=60, adjust_picks=picks)


def t_tests():
    print("── T: trailing target")
    # 0109: 50 → 70 → 90 (best 90 ≥ 87.5 armed) → 66 ≤ 67.5 → TP at 66
    r = t_run((70, 90, 66, 66), trail_arm=75, trail_pct=25)
    t = rows(r).get("L1A") or {}
    check("TC-IC4-0109 armed at +75%, closed at the first close 25% under the best",
          t.get("exit_reason") == "TP" and float(t.get("exit_price") or 0) == 66.0
          and t.get("exit_ts") == ADJ_TS + 180 and r["flags"].get("adj_trail_exits") == 1,
          (t.get("exit_reason"), t.get("exit_price"), t.get("exit_ts"), r["flags"].get("adj_trail_exits")))
    check("TC-IC4-0109 entry at the activation minute's close (50)", float(t.get("entry_price") or 0) == 50.0, t.get("entry_price"))
    # 0110: 50 → 70 → 85 (best 85 < 87.5) → 60: never armed, no exit → carried
    r = t_run((70, 85, 60, 60), trail_arm=75, trail_pct=25)
    check("TC-IC4-0110 never armed → rides on (carried), no trail flag",
          "L1A" in r["carry_out"] and "L1A" not in rows(r) and "adj_trail_exits" not in r["flags"],
          (list(r["carry_out"]), r["flags"]))
    # 0111: trail off → same path, no exit, no flag
    a = t_run((70, 90, 66, 66))
    check("TC-IC4-0111 trail 0 / 0 → the buy behaves as before (carried, no flag)",
          "L1A" in a["carry_out"] and "adj_trail_exits" not in a["flags"], (list(a["carry_out"]), a["flags"]))
    # the stop still outranks the trail: 50 → 70 → 90 → low 30 (SL 35)
    cands, picks = t_cands(70, 90, 66)
    picks["L1"]["candles"][3] = C(ADJ_TS + 180, 60, 60, 30, 40)
    acfg = {"L1": norm_adjust({"enabled": True, "lots": 1, "premium_max": 100, "sl_val": 30, "sl_mode": "pct",
                               "tp_val": 0, "tp_mode": "pct", "trail_arm": 75, "trail_pct": 25})}
    r = run(cands, adjust_on_sl=True, adjust_cfg=acfg, adjust_delay_s=60, adjust_picks=picks)
    t = rows(r).get("L1A") or {}
    check("TC-IC4-0109 a stop in the same candle outranks the trail",
          t.get("exit_reason") == "SL" and float(t.get("exit_price") or 0) == 35.0, (t.get("exit_reason"), t.get("exit_price")))


def off_test():
    print("── off")
    a = run(h_cands())
    b = run(h_cands(), second_condor=None, rsi_hold=None)
    check("TC-IC4-0108 neither switch → identical rows", a["trades"] == b["trades"] and a["carry_out"] == b["carry_out"])


if __name__ == "__main__":
    r_tests()
    h_tests()
    t_tests()          # ── IC4_ED2_20261213 ──
    off_test()
    print(f"\n{OK[0]} passed, {len(FAILS)} failed")
    sys.exit(1 if FAILS else 0)
