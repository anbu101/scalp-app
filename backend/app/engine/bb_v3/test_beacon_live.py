#!/usr/bin/env python3
# backend/app/engine/bb_v3/test_beacon_live.py — ── BB3_PAPER_20261226 ── TC-BB3-0060…0071
#
# BB_V3 "Beacon": the live session (beacon_live.LiveDay) decides what the backtest decides. The made-up BankNifty
# market of fixture_bnf.py is replayed minute by minute through LiveDay, buying and selling at the price of the
# moment, and every trade is compared with the backtest's own walk in its "live" fill mode (beacon_sim.run(live=True)):
# the same days, legs, strikes, entry and exit minutes, reasons and rupees.
# Throw-away folder; no network; no broker.
#
#   python3 backend/app/engine/bb_v3/test_beacon_live.py
import os
import sys
import tempfile
from datetime import timedelta
from pathlib import Path

TMP = Path(tempfile.mkdtemp(prefix="bb3_live_test_"))
os.environ["HOME"] = os.environ["USERPROFILE"] = str(TMP / "home")
(TMP / "home").mkdir()
for _v in ("SCALP_APP_HOME", "DB_PATH", "SCALP_DATA_DIR"):
    os.environ.pop(_v, None)
REPO = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO / "backend"))

from app.backtest.bb3 import beacon_sim as sim                                   # noqa: E402
from app.backtest.bb3.backtest_bb3_runner import Corpus, WRONG_CONTRACT_DAYS, _day_epoch   # noqa: E402
from app.backtest.bb3.fixture_bnf import market                                  # noqa: E402
from app.engine.bb_v3 import beacon_core as core                                 # noqa: E402
from app.engine.bb_v3.beacon_core import NB, mm                                  # noqa: E402
from app.engine.bb_v3.beacon_live import LiveDay, Track                          # noqa: E402

FAILS = []
SLIP, QTY = 2.0, 300


def check(tc, name, ok, note=""):
    print(f"  {'ok  ' if ok else 'FAIL'} {tc} {name}" + (f"  — {str(note)[:900]}" if note and not ok else ""))
    if not ok:
        FAILS.append(tc)


def fees(first, last, q):
    """The app's charges for a bought option, in and out (as in test_bb3_runner.py)."""
    t = (first + last) * q
    return round((40 + .0003553 * t + .000001 * t) * 1.18 + .0015 * last * q + .00003 * first * q, 2)


def load(path, d0, d1):
    """The sessions as the backtest runner builds them (the index with its warm-up, the day's monthly chain)."""
    src = Corpus(Path(path))
    spot = src.spot_days(d0 - timedelta(days=60), d1 + timedelta(days=6))
    out = []
    for d in sorted(spot):
        if sum(1 for v in spot[d].values() if v[3] is not None) < sim.MIN_CANDLES:
            continue
        e = src.front_expiry(d)
        o = {} if (e is None or d.isoformat() in WRONG_CONTRACT_DAYS) else src.option_day(d, e)[0]
        out.append({"date": d, "epoch": _day_epoch(d), "spot": spot[d], "expiry": e, "opt": o})
    src.close()
    return out


def replay(sessions, cfg=None, start=None, end=None):
    """LiveDay, minute by minute, filled at the price of the moment as the backtest's live mode prices it:
    a buy at the open of the minute that starts, a sell at the open of the first traded minute from it, a stop at
    the stop (at the open when the minute opened through it), the weekend call at the closes the backtest uses.
    -> trades as dicts (day, leg, side, strike, m_in, m_out, why, net)."""
    cfg = core.merged(cfg)
    days = [core.clean_day(s["spot"]) for s in sessions]
    pick = cfg["pick"]
    trades, carry = [], None
    for i, s in enumerate(sessions):
        if (start and s["date"] < start) or (end and s["date"] > end):
            continue
        nxt = sessions[i + 1] if i + 1 < len(sessions) else None
        day = LiveDay(cfg, days[:i], next_gap_days=(nxt["date"] - s["date"]).days if nxt else None,
                      expires_before_next=bool(nxt) and s["expiry"] != nxt["expiry"])
        ch = sim.Chain(s)
        pos = None
        if carry is not None:
            pos, carry = carry, None
            day.adopt("weekend", "CE", pos["sig"], pos["raw_in"], pos["m_in"], carried=True)

        def close(m_out, raw_out, why):
            nonlocal pos
            bi, so = pos["raw_in"] + SLIP, max(.05, raw_out - SLIP)
            net = round((so - bi) * QTY - fees(bi, so, QTY), 2)
            trades.append(dict(pos, m_out=m_out, raw_out=raw_out, why=why, net=net, exit_day=s["date"]))
            day.sold(net)
            pos = None

        for m in range(NB):
            # the minute that runs: the resting stop
            if pos is not None and day.hold is not None and day.hold["stop"] is not None and pos["day"] == s["date"]:
                c = ch.cell(pos["K"], pos["side"], m)
                stop = day.hold["stop"]
                if sim._traded(c) and c[2] <= stop:
                    if m == pos["m_in"]:
                        if c[3] < pos["raw_in"]:
                            close(m, stop, "stop")
                    else:
                        close(m, c[0] if c[0] < stop else stop, "stop")
            day.add(m, s["spot"].get(m))
            if pos is not None and pos["day"] == s["date"]:
                c = ch.cell(pos["K"], pos["side"], m)
                if sim._traded(c):
                    day.option_minute(m, c[:4])
            if m + 1 >= NB:
                break
            for a in day.step(m):
                if a["do"] == "sell" and pos is not None:
                    if a["why"] == "weekend":
                        b, _ = sim.exit_px(ch, days[i]["c"], pos["K"], "CE", m + 1)
                        close(m + 1, b, "time")
                    else:
                        b, _ = sim._open_exit(ch, days[i]["c"], pos["K"], pos["side"], m + 1)
                        close(m + 1, b, "slow" if a["why"] == "slow" else "time")
                elif a["do"] == "buy" and pos is None:
                    k = core.pick_strike(a["spot"], a["side"], ch.quote(a["side"], a["sig"]), a["cap"], pick)
                    if k is None:
                        continue
                    K, off = k
                    mi = m + 1
                    if a["leg"] == "weekend":
                        px = ch.px(K, "CE", mi)
                        if px is None or nxt is None or not sim.Chain(nxt).has(K, "CE"):
                            continue
                    else:
                        c = ch.cell(K, a["side"], mi)
                        if c is None or not (c[4] or 0) > 0 or c[0] is None:
                            continue
                        px = float(c[0])
                    pos = {"day": s["date"], "leg": a["leg"], "side": a["side"], "K": K, "sig": a["sig"],
                           "m_in": mi, "raw_in": px}
                    day.bought(a["leg"], a["side"], a["sig"], px, mi)
        if pos is not None and pos["leg"] == "weekend" and pos["day"] == s["date"]:
            carry = pos
        elif pos is not None:
            check("TC-BB3-0060", f"{s['date']}: nothing left open at the end of the day", False, pos)
    return trades, day


def from_sim(t):
    mi = (t["entry_ts"] - _day_epoch(t["day"])) // 60 - 555
    mo = (t["exit_ts"] - _day_epoch(t["exit_day"])) // 60 - 555
    return (t["day"], t["leg"], t["side"], t["strike"], mi, mo, t["why"], round(t["net"], 2))


def from_live(t):
    return (t["day"], t["leg"], t["side"], t["K"], t["m_in"], t["m_out"], t["why"], t["net"])


def compare(tc, name, sessions, cfg=None, start=None, end=None, need=None):
    want = [from_sim(t) for t in sim.run(sessions, cfg, slip=SLIP, qty=QTY, charges=fees, live=True,
                                         start=start, end=end)["trades"]]
    got = [from_live(t) for t in replay(sessions, cfg, start, end)[0]]
    diff = [(w, g) for w, g in zip(want, got) if w != g]
    check(tc, f"{name}: {len(got)} trades, each the backtest's own (live fills)",
          len(want) == len(got) and not diff and (need is None or need(want)),
          f"backtest {len(want)}, live {len(got)}; first differences {diff[:3]}"
          + ("" if len(want) == len(got) else f"; backtest {want[-3:]}, live {got[-3:]}"))
    return want, got


def main():
    path = str(TMP / "BANKNIFTY.db")
    truth, DAYS = market(path)
    S = load(path, DAYS[2], DAYS[-1])
    a, b = DAYS[2], DAYS[-2]
    legs = lambda w: {t[1] for t in w}
    print("BB_V3 Beacon: the live session against the backtest")
    every = []
    every += compare("TC-BB3-0060", "the study's L", S, None, a, b,
                     need=lambda w: len(w) >= 8 and {"call", "put"} <= legs(w))[0]
    every += compare("TC-BB3-0062", "no watch-only window", S, {"guard": {"on": False}}, a, b)[0]
    every += compare("TC-BB3-0063", "the put's slow exit armed at 5%", S, {"puts": {"slow_arm_pct": 5.0, "gap_max": None}},
                     a, b, need=lambda w: any(t[6] == "slow" for t in w))[0]
    every += compare("TC-BB3-0064", "the weekend call on every break", S, {"weekend": {"up": -5.0, "quiet": 5.0, "cap": 2000.0}},
                     a, b, need=lambda w: any(t[1] == "weekend" and t[4] == mm("15:21") and t[5] == mm("09:20") for t in w))[0]
    every += compare("TC-BB3-0065", "one losing call stops the calls for the day", S,
                     {"calls": {"max_losing": 1, "stop_pct": 5.0}}, a, b)[0]
    every += compare("TC-BB3-0066", "calls only, 3-minute candles", S, {"puts": {"on": False}, "calls": {"n": 3}}, a, b)[0]
    check("TC-BB3-0061", "together the runs hold stops, lane and time exits, slow exits, calls, puts and weekend calls",
          {"stop", "time", "slow"} <= {t[6] for t in every} and {"call", "put", "weekend"} <= legs(every),
          ({t[6] for t in every}, legs(every)))

    # ── the pieces, one by one ──
    cfg = core.merged(None)
    days = [core.clean_day(s["spot"]) for s in S]
    same = lambda x, y: len(x) == len(y) and all((a != a and b != b) or a == b for a, b in zip(x, y))
    for tc, n, args in (("TC-BB3-0070", 2, (7, 2.0, 20, 1.5, 14)), ("TC-BB3-0071", 10, (10, 3.0))):
        ser = core.Series(n)
        for dd in days:
            ser.add_day(dd)
        tr = Track(*args)
        got = [tr.push(h, l, c) for h, l, c in zip(ser.h, ser.l, ser.c)]
        if len(args) > 2:
            ub, lb, _ = core.bollinger(ser.c, 20, 1.5)
            ok = (same([g[0] for g in got], ub) and same([g[1] for g in got], lb)
                  and same([g[2] for g in got], core.rsi(ser.c, 14))
                  and same([g[3] for g in got], core.supertrend(ser.h, ser.l, ser.c, 7, 2.0)))
            what = "Bollinger, RSI and SuperTrend"
        else:
            ok = same([g[3] for g in got], core.supertrend(ser.h, ser.l, ser.c, 10, 3.0))
            what = "SuperTrend"
        check(tc, f"{what} one candle at a time are the backtest's to the last bit ({len(got)} {n}-minute candles)",
              ok and len(got) > 1000)
    i = next(k for k, s in enumerate(S) if s["date"] == a)
    d = LiveDay(cfg, days[:i], next_gap_days=3, expires_before_next=False)
    d.bought("put", "PE", 30, 100.0, 31)
    check("TC-BB3-0067", "a put's stop is 10% under the buy, a call's 15%, the weekend call has none",
          d.stop_price() == 90.0 and d.bought("call", "CE", 30, 100.0, 31)["stop"] == 85.0
          and d.bought("weekend", "CE", 365, 100.0, 366)["stop"] is None, d.hold)
    d.bought("put", "PE", 30, 100.0, 31)
    armed_early = d.option_minute(31, (0, 130, 0, 125.0))
    armed = d.option_minute(32, (0, 130, 0, 120.0))
    check("TC-BB3-0068", "the slow exit arms on a close 20% over the buy, after the entry minute only",
          not armed_early and armed and d.hold["armed"], d.hold)
    d2 = LiveDay(cfg, days[:i])
    d2.adopt("weekend", "CE", 365, 50.0, 366, carried=True)
    for m in range(4):
        d2.add(m, S[i]["spot"].get(m))
    early = [x["why"] for x in d2.step(3) if x["do"] == "sell"]
    d2.add(4, S[i]["spot"].get(4))
    at = [x["why"] for x in d2.step(4) if x["do"] == "sell"]
    check("TC-BB3-0069", "a weekend call held from the session before sells at the start of 09:20, not before",
          early == [] and at == ["weekend"] and mm("09:20") == 5, (early, at))
    print(f"\n{'FAILED: ' + ', '.join(FAILS) if FAILS else 'all passed'}")
    return 1 if FAILS else 0


if __name__ == "__main__":
    try:
        rc = main()
    finally:
        import shutil
        shutil.rmtree(TMP, ignore_errors=True)
    sys.exit(rc)
