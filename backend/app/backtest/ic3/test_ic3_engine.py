# backend/app/backtest/ic3/test_ic3_engine.py — fence IC3_BACKTEST_20261205
#
# IC_V3 ("Ionic") pure engine, synthetic candles only.
#   TC-IC3-0001  Tuesday expiry: Wed/Thu/Fri are cycle days 1–3 (entries); Mon (day 4)
#                and the expiry Tuesday get no entry
#   TC-IC3-0002  Thursday-expiry era: Fri/Mon/Tue enter; Wed and the expiry Thursday do not
#   TC-IC3-0003  a holiday inside the cycle is not counted (Thu holiday → Wed, Fri, Mon enter)
#   TC-IC3-0004  short SL: +120% → 2.2 × entry; points mode; 0 = off
#   TC-IC3-0005  strike pick = highest premium ≤ cap; nothing ≤ cap → no pick
#   TC-IC3-0006  a touched SL fills AT the level the same day (reason SL)
#   TC-IC3-0007  a carried leg whose candle opens through its SL fills AT THE OPEN
#   TC-IC3-0008  check: in loss → closed at the mark (EOD_LOSS); equal or in profit → carried
#   TC-IC3-0009  a carried survivor's SL stays live after the check, same session
#   TC-IC3-0010  expiry day closes every open leg at the check, winners too (EXPIRY)
#   TC-IC3-0011  expiry day: a leg with no candle closes at the runner's dark mark
#   TC-IC3-0012  mid-week leg with no candle today: last close used, counted as stale
#   TC-IC3-0013  candles before the entry minute never trigger a new leg's SL
#   TC-IC3-0014  the expiry-day check uses expiry_exit_time when set
#   TC-IC3-0015  a holiday-stamped expiry (Tue 3 Mar 2026) closes on the session before it (Mon 2 Mar)
# ── IC3_HEDGED_20261213 ── Edition 1
#   TC-IC3-0016  cushion 20%: a leg 18% above entry carries at the check, one 22% above is closed
#   TC-IC3-0017  trail 80%: a low at 20% of entry moves the stop to the entry price, once; a later
#                touch of the entry fills there (SL); a low that stays above 20% leaves the stop alone
#   TC-IC3-0018  trail with the stop off (SL 0): the trail still creates a stop at the entry
# Run: cd backend && python3 app/backtest/ic3/test_ic3_engine.py
from __future__ import annotations

import os
import sys
from datetime import date, timedelta
from pathlib import Path

HERE = Path(__file__).resolve()
BACKEND = str(HERE.parents[3])
if BACKEND not in sys.path:
    sys.path.insert(0, BACKEND)

from app.backtest.ic3.ic3_engine import (   # noqa: E402
    cycle_position, expiry_session, is_entry_day, short_sl, select_strike, run_day,
)

FAILS: list = []
OK = [0]


def check(name, ok, note=""):
    print(f"  {'PASS' if ok else 'FAIL'}  {name}{('  — ' + str(note)) if (note and not ok) else ''}")
    if ok:
        OK[0] += 1
    else:
        FAILS.append(name)


def _next_wd(d, wd):
    return d + timedelta(days=(wd - d.weekday()) % 7)


def tue_expiry(d):
    return _next_wd(d, 1)


def thu_expiry(d):
    return _next_wd(d, 3)


def weekdays(d):
    return d.weekday() < 5


def calendar_tests():
    print("── cycle calendar")
    # Tue 3 Feb 2026 expiry → next expiry Tue 10 Feb
    days = [date(2026, 2, 4) + timedelta(days=i) for i in range(7)]   # Wed..Tue
    got = {}
    for d in days:
        if not weekdays(d):
            continue
        k, exp = cycle_position(d, tue_expiry, weekdays)
        got[d.strftime("%a")] = (k, is_entry_day(d, k, exp, 3))
    check("TC-IC3-0001 Tue expiry: Wed/Thu/Fri = days 1-3 and enter",
          [got[x] for x in ("Wed", "Thu", "Fri")] == [(1, True), (2, True), (3, True)], got)
    check("TC-IC3-0001 Mon = day 4, Tue (expiry) = day 5, neither enters",
          got["Mon"] == (4, False) and got["Tue"] == (5, False), got)

    got = {}
    for d in [date(2025, 1, 3) + timedelta(days=i) for i in range(7)]:   # Fri..Thu
        if not weekdays(d):
            continue
        k, exp = cycle_position(d, thu_expiry, weekdays)
        got[d.strftime("%a")] = (k, is_entry_day(d, k, exp, 3))
    check("TC-IC3-0002 Thu era: Fri/Mon/Tue enter; Wed and Thu (expiry) do not",
          [got[x][1] for x in ("Fri", "Mon", "Tue", "Wed", "Thu")] == [True, True, True, False, False]
          and got["Tue"][0] == 3, got)

    hol = date(2026, 2, 5)                                             # pretend Thu is a holiday
    trading = lambda d: weekdays(d) and d != hol
    got = {}
    for d in days:
        if not trading(d):
            continue
        k, exp = cycle_position(d, tue_expiry, trading)
        got[d.strftime("%a")] = (k, is_entry_day(d, k, exp, 3))
    check("TC-IC3-0003 holiday not counted: Wed=1, Fri=2, Mon=3 enter; Tue expiry no",
          got == {"Wed": (1, True), "Fri": (2, True), "Mon": (3, True), "Tue": (4, False)}, got)

    holi = date(2026, 3, 3)
    tr = lambda d: weekdays(d) and d != holi
    check("TC-IC3-0015 holiday-stamped expiry Tue 3 Mar → expiry session Mon 2 Mar",
          expiry_session(holi, tr) == date(2026, 3, 2) and expiry_session(date(2026, 3, 10), tr) == date(2026, 3, 10))


def level_tests():
    print("── levels and selection")
    check("TC-IC3-0004 120% → 2.2 × entry", abs(short_sl(80, 120, "pct") - 176.0) < 1e-9)
    check("TC-IC3-0004 points mode", short_sl(80, 30, "pts") == 110)
    check("TC-IC3-0004 0 = off", short_sl(80, 0, "pct") is None)
    pool = [("A", 120.0), ("B", 84.0), ("C", 85.0), ("D", 40.0), ("E", 0.0)]
    check("TC-IC3-0005 highest ≤ cap", select_strike(pool, 85) == ("C", 85.0))
    check("TC-IC3-0005 nothing ≤ cap → None", select_strike([("A", 120.0)], 85) is None)


# ── run_day fixtures ───────────────────────────────────────────────────
D0 = 1_800_000_000 - (1_800_000_000 % 86400)       # a day start (UTC-aligned is fine here)
M = lambda h, m: D0 + ((h * 60 + m) - (9 * 60 + 15)) * 60 + 0   # minute → ts, day opens 09:15
ENTRY, CHECK, END = M(9, 18), M(15, 15), M(15, 30)
DAY_START = M(9, 15) - 0


def flat(sym_px, lo=M(9, 15), hi=M(15, 30), over=None):
    """1m candles at a flat price; over={ts: (o, h, l, c)} overrides."""
    over = over or {}
    out = []
    t = lo
    while t < hi:
        o = h = l_ = c = sym_px
        if t in over:
            o, h, l_, c = over[t]
        out.append({"ts": t, "open": o, "high": h, "low": l_, "close": c})
        t += 60
    return out


def leg(key, sym, entry, sl_pct=120, last_ts=None, last_close=None):
    return {"key": key, "symbol": sym, "opt_type": "CE", "entry_price": entry,
            "entry_ts": ENTRY, "sl": short_sl(entry, sl_pct),
            "last_close": entry if last_close is None else last_close,
            "last_ts": (ENTRY - 60) if last_ts is None else last_ts}


def rd(open_legs=(), new_legs=(), cbs=None, is_expiry=False, **kw):
    return run_day(open_legs=list(open_legs), new_legs=list(new_legs), candles_by_sym=cbs or {},
                   day_start=DAY_START, entry_ts=ENTRY, check_ts=CHECK, day_end=END,
                   is_expiry=is_expiry, **kw)


def day_tests():
    print("── one session")
    # 0006 new leg, intrabar touch of 176 at 11:00 → SL at 176
    r = rd(new_legs=[leg("n", "X", 80)], cbs={"X": flat(80, over={M(11, 0): (90, 180, 85, 100)})})
    c = r["closed"]
    check("TC-IC3-0006 intrabar touch → SL at the level",
          len(c) == 1 and c[0]["exit_reason"] == "SL" and abs(c[0]["exit_price"] - 176) < 1e-9
          and c[0]["exit_ts"] == M(11, 0) and not c[0]["gap_fill"], c)

    # 0007 carried leg, 09:15 candle opens at 200 ≥ 176 → fills at 200
    r = rd(open_legs=[leg("o", "X", 80, last_ts=DAY_START - 3600, last_close=70)],
           cbs={"X": flat(80, over={M(9, 15): (200, 210, 190, 195)})})
    c = r["closed"]
    check("TC-IC3-0007 carried leg gapped through SL → fills at the open",
          len(c) == 1 and c[0]["exit_price"] == 200 and c[0]["gap_fill"] and r["flags"]["gap_fills"] == 1, c)

    # 0008 loss / equal / profit at the 15:14 close
    cbs = {"L": flat(80, over={M(15, 14): (80, 92, 80, 90)}),
           "E": flat(80), "P": flat(80, over={M(15, 14): (80, 80, 60, 60)})}
    r = rd(new_legs=[leg("l", "L", 80), leg("e", "E", 80), leg("p", "P", 80)], cbs=cbs)
    closed = {x["key"]: x for x in r["closed"]}
    still = {x["key"] for x in r["open"]}
    check("TC-IC3-0008 in loss → EOD_LOSS at the 15:14 close (90), at 15:15",
          "l" in closed and closed["l"]["exit_reason"] == "EOD_LOSS" and closed["l"]["exit_price"] == 90
          and closed["l"]["exit_ts"] == CHECK, closed.get("l"))
    check("TC-IC3-0008 equal and profit legs carry", still == {"e", "p"} and r["flags"]["carried"] == 2, still)

    # 0009 survivor at the check, spikes through SL at 15:20
    r = rd(new_legs=[leg("s", "S", 80)], cbs={"S": flat(70, over={M(15, 20): (70, 180, 70, 150)})})
    c = r["closed"]
    check("TC-IC3-0009 SL after the check, same session (late SL)",
          len(c) == 1 and c[0]["exit_reason"] == "SL" and c[0]["exit_ts"] == M(15, 20)
          and r["flags"]["late_sl_exits"] == 1, c)

    # 0010 expiry: winner and loser both close
    r = rd(open_legs=[leg("w", "W", 80, last_ts=DAY_START - 3600), leg("x", "X", 80, last_ts=DAY_START - 3600)],
           cbs={"W": flat(10), "X": flat(95)}, is_expiry=True)
    reasons = sorted((x["key"], x["exit_reason"], x["exit_price"]) for x in r["closed"])
    check("TC-IC3-0010 expiry day closes every leg (EXPIRY), winners too",
          reasons == [("w", "EXPIRY", 10.0), ("x", "EXPIRY", 95.0)] and not r["open"], reasons)

    # 0011 expiry, dark leg → runner's mark
    r = rd(open_legs=[leg("d", "D", 80, last_ts=DAY_START - 3600, last_close=30)], cbs={},
           is_expiry=True, dark_marks={"d": (CHECK, 0.05)})
    c = r["closed"]
    check("TC-IC3-0011 expiry dark leg closes at the dark mark",
          len(c) == 1 and c[0]["exit_price"] == 0.05 and c[0]["dark_mark"] and r["flags"]["dark_marks"] == 1, c)

    # 0012 mid-week, no candle today: stale last close decides
    r = rd(open_legs=[leg("z", "Z", 80, last_ts=DAY_START - 3600, last_close=60)], cbs={})
    check("TC-IC3-0012 no candle today: last close (60 < 80) → carried, counted stale",
          len(r["open"]) == 1 and r["flags"]["stale_marks"] == 1, r["flags"])
    r = rd(open_legs=[leg("z", "Z", 80, last_ts=DAY_START - 3600, last_close=95)], cbs={})
    check("TC-IC3-0012 stale mark above entry → EOD_LOSS at it, flagged stale",
          len(r["closed"]) == 1 and r["closed"][0]["exit_price"] == 95 and r["closed"][0]["stale_mark"], r["closed"])

    # 0013 a 09:16 spike before the 09:18 entry is not the new leg's problem
    r = rd(new_legs=[leg("n", "N", 80)], cbs={"N": flat(70, over={M(9, 16): (80, 300, 80, 82)})})
    check("TC-IC3-0013 pre-entry candles ignored", len(r["open"]) == 1 and not r["closed"], r["closed"])

    # 0014 expiry check at 15:00 when expiry_exit_time is earlier
    r = rd(open_legs=[leg("q", "Q", 80, last_ts=DAY_START - 3600)],
           cbs={"Q": flat(50, over={M(14, 59): (50, 50, 40, 40)})}, is_expiry=True,
           expiry_check_ts=M(15, 0))
    c = r["closed"]
    check("TC-IC3-0014 expiry_exit_time 15:00 → closed at the 14:59 close",
          len(c) == 1 and c[0]["exit_ts"] == M(15, 0) and c[0]["exit_price"] == 40, c)

    # ── IC3_HEDGED_20261213 ── Edition 1 rules
    # 0016 cushion 20%: 94.4 (+18%) carries, 97.6 (+22%) closes
    cbs = {"A": flat(80, over={M(15, 14): (80, 95, 80, 94.4)}), "B": flat(80, over={M(15, 14): (80, 98, 80, 97.6)})}
    r = rd(new_legs=[leg("a", "A", 80), leg("b", "B", 80)], cbs=cbs, loss_buf_pct=20)
    closed = {x["key"]: x for x in r["closed"]}
    check("TC-IC3-0016 cushion 20%: +18% carries, +22% closed EOD_LOSS at 97.6",
          list(closed) == ["b"] and closed["b"]["exit_reason"] == "EOD_LOSS" and closed["b"]["exit_price"] == 97.6
          and [x["key"] for x in r["open"]] == ["a"], (closed, r["open"]))
    r = rd(new_legs=[leg("a", "A", 80)], cbs=cbs)
    check("TC-IC3-0016 cushion off: +18% is closed as before", len(r["closed"]) == 1 and r["closed"][0]["exit_price"] == 94.4)

    # 0017 trail 80: 11:00 low 15 (≤ 16) → stop 80; 13:00 high 85 → SL at 80
    lg = dict(leg("t", "T", 80), trail_pct=80)
    r = rd(new_legs=[lg], cbs={"T": flat(30, over={M(11, 0): (30, 30, 15, 20), M(13, 0): (60, 85, 60, 70)})})
    c = r["closed"]
    check("TC-IC3-0017 trail 80%: low 15 moves the stop to 80, the 13:00 touch fills at 80 (SL)",
          len(c) == 1 and c[0]["exit_reason"] == "SL" and c[0]["exit_price"] == 80 and c[0]["exit_ts"] == M(13, 0)
          and c[0].get("trailed") is True, c)
    lg = dict(leg("u", "U", 80), trail_pct=80)
    r = rd(new_legs=[lg], cbs={"U": flat(30, over={M(11, 0): (30, 30, 17, 20), M(13, 0): (60, 85, 60, 70)})})
    check("TC-IC3-0017 low 17 (> 16): no trail, stop stays 176, leg carries at 70 < 80",
          not r["closed"] and len(r["open"]) == 1 and abs(r["open"][0]["sl"] - 176) < 1e-9 and not r["open"][0].get("trailed"), r)
    # 0018 SL off + trail: the trail creates the stop
    lg = dict(leg("v", "V", 80, sl_pct=0), trail_pct=80)
    r = rd(new_legs=[lg], cbs={"V": flat(30, over={M(11, 0): (30, 30, 15, 20), M(14, 0): (60, 300, 60, 70)})})
    c = r["closed"]
    check("TC-IC3-0018 SL 0 + trail: stop appears at the entry (80) and fills there",
          len(c) == 1 and c[0]["exit_price"] == 80 and c[0]["exit_reason"] == "SL", c)


def main():
    calendar_tests()
    level_tests()
    day_tests()
    print(f"\n{OK[0]} passed, {len(FAILS)} failed")
    if FAILS:
        for f in FAILS:
            print("  FAILED:", f)
        sys.exit(1)


if __name__ == "__main__":
    os.environ.setdefault("SCALP_TEST_MODE", "1")
    main()
