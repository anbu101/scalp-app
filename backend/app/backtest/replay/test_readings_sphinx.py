#!/usr/bin/env python3
# backend/app/backtest/replay/test_readings_sphinx.py — ── READINESS_BB3_SNX_20261229 ── TC-RDNS-0040…
#
# Entry readiness and exit pressure of SNX_V1 "Sphinx", read from the real engine on the made-up market of
# test_sphinx_engine.py: the readings against sphinx_core's own signals, and proof that reading changes nothing.
#   python3 backend/app/backtest/replay/test_readings_sphinx.py
import copy
import os
import statistics
import sys
import time
import types

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..")))
from app.engine.snx_v1 import test_sphinx_engine as T                            # noqa: E402  (a throw-away HOME, the market, the fake Kite)
from app.engine.snx_v1 import sphinx_core as core                                # noqa: E402
from app.backtest.replay import engine_readings as ER                            # noqa: E402
from app.backtest.replay.readings_check import digest, is_dark, is_exit, read   # noqa: E402
import app.marketdata.ltp_store as LS                                            # noqa: E402

SID, CLOCK, check, at, mm = "SNX_V1", T.CLOCK, T.check, T.at, core.mm
D1, D2 = T.D1, T.D2
LS.time = types.SimpleNamespace(time=lambda: float(CLOCK.t))                     # prices are dated by the simulated clock


def result(mgr, eng, kite):
    strip = lambda s: {k: v for k, v in s.items() if k != "paper_trade_id"}
    return {"rows": [strip(r) for r in T.rows()], "alerts": list(T.ALERTS), "asked": list(kite.asked), "candles": list(kite.hist_calls),
            "seen": list(eng.live.seen), "signals": copy.deepcopy(eng.live.signals), "gauge": eng.live.X.tobytes(), "messages": [n for n, _ in mgr.notifier.sent]}


def whole(d, each=None, **cfg):
    """One session, one tick a second (as test_sphinx_engine.run). -> what the engine did, and the engine."""
    T.wipe()
    del T.JOBS[:]
    mgr, eng, kite = T.build(d, **cfg)
    CLOCK.t = at(d, "09:04", 30)

    while CLOCK.t < at(d, "15:31"):
        for j in [j for j in T.JOBS if j[1] is eng and j[0] <= CLOCK.t]:
            T.JOBS.remove(j)
            j[2]()
        eng.tick(CLOCK.t)
        if each:
            each(eng, mgr, CLOCK.t)
        CLOCK.t += 1
    return result(mgr, eng, kite), mgr, eng, kite


def main():
    print("Sphinx: the bars against the engine")
    got = {"n": 0, "ms": [], "state": [], "fault": [], "chart": [], "both": [0, 0], "brk": [], "brn": [0, 0], "eve": [], "evn": 0, "before": {}, "hold": [], "at": {}}

    last = [0]

    def look(eng, mgr, t):
        t = int(t)
        s = t % 60
        if t == last[0]:
            return
        last[0] = t
        if s not in (6, 30, 57):
            return
        heavy = s == 6 and (t // 60) % 30 == 0
        was = digest(vars(eng)) + digest(vars(mgr)) if heavy else None
        t0 = time.perf_counter()
        w = read(SID, eng, mgr, t)
        got["ms"].append((time.perf_counter() - t0) * 1000)
        got["n"] += 1
        if heavy and was != digest(vars(eng)) + digest(vars(mgr)):
            got["state"].append(t)
        if w.get("fault"):
            got["fault"].append((t, w))
        if mgr.pos is not None:
            got["hold"].append((t, mgr.pos.leg, w))
        elif s == 57:
            got["before"][t // 60] = w
        live, m = eng.live, eng.next_m - 1
        if s != 6 or live is None or m < 0 or eng.day != T.date_of(t):
            return
        d = core.index_day(dict(live.rows["S"]), m)
        # the morning's candles
        charts, marks = ER._charts(core, live, d, m)
        for side in (0, 1):
            its = m in marks[side]
            mine = any(all(c["ok"] for c in x) for n, z in charts.items() if z[0] == m for x in [ER.chart_conds(n, z, side, live.lv, live.cfg)] if x)
            got["both"][its] += 1
            if its != mine:
                got["chart"].append((t, side, its, charts))
        # the range: the room said a minute ago against the break of this minute
        ev = {z for q, z in core.break_events(d, live.cfg, upto=m) if q == m}
        for side in (0, 1):
            said = got["at"].get((eng.day, m - 1, side), "none")
            if said == "none" or not mm(live.cfg["break_from"]) <= m <= mm(live.cfg["break_until"]):
                continue
            went = (1 if side == 0 else -1) * float(d[m, 3] - d[m - 1, 3])
            mine = said is not None and went > said
            got["brn"][side in ev] += 1
            if mine != (side in ev):
                got["brk"].append((core.hm(m), side, said, went, ev))
        for side in (0, 1):
            got["at"][(eng.day, m, side)] = ER.break_room(core, d, m, side, live.cfg)
        # the day's moves
        if m == mm(live.cfg["evening_read"]) - 1:
            got["evn"] += 1
            got["eve"].append(ER._sphinx_moves(core, eng, live, m))

    runs = []
    for d in (D1, D2):
        quiet = whole(d)[0]
        noisy, _, eng, _ = whole(d, look)
        runs.append((d, quiet, noisy, eng))
    check("TC-RDNS-0040", f"{[len(q['rows']) for _, q, _, _ in runs]} trades on two sessions with {got['n']} readings in between are the trades without: signals, times, prices, gauge, alerts, "
          "messages, and every question to Kite in the same second", all(q == n for _, q, n, _ in runs) and all(q["rows"] for _, q, _, _ in runs),
          [(k, q[k], n[k]) for _, q, n, _ in runs for k in q if q[k] != n[k]][:1])
    check("TC-RDNS-0041", "nothing the engine or the manager holds is different after a reading", not got["state"], got["state"][:3])
    check("TC-RDNS-0042", f"a morning candle's three conditions are all in place exactly when sphinx_core marks a burst ({got['both'][1]} with, {got['both'][0]} without)",
          not got["chart"] and got["both"][1] >= 3 and got["both"][0] > 500, got["chart"][:1])
    check("TC-RDNS-0043", f"the points to go to a range break: the next close passes them exactly when sphinx_core sees the break ({got['brn'][1]} breaks, {got['brn'][0]} minutes without)",
          not got["brk"] and got["brn"][1] >= 2 and got["brn"][0] > 300, got["brk"][:3])
    e = runs[0][3].live.evening["moves"]
    near = got["eve"][0]
    check("TC-RDNS-0044", "the day's move of the three indexes one minute before 15:14 is what the engine then reads (within 0.05)", all(near[k] is not None and abs(near[k] - e[k]) < .05 for k in e), (near, e))
    word = {"morning": "Morning", "break": "Range break", "evening": "Evening trade", "weekend": "Weekend trade"}
    wrong, n = [], 0
    for _, _, noisy, _ in runs:
        for r in noisy["rows"]:
            w = got["before"].get(r["candle_ts"] // 60)
            if w is None:
                continue
            n += 1
            side = {"morning": (" call", " put"), "break": (" up", " down")}.get(r["trade_class"], ("", ""))[r["side"] == "PE"]
            name = word[r["trade_class"]] + side
            shut = [i for i in w["items"] if i["ok"] is False and i["text"].startswith(name + ":")]
            if not is_dark(w) and (w["meter"]["side"] != "entry" or shut or w["meter"]["score"] <= 0):
                wrong.append((r["trade_class"], r["side"], r["candle_ts"], w))
    check("TC-RDNS-0045", f"in the last seconds before each of {n} buys the bar did not call that trade impossible", not wrong and n >= 3, wrong[:1])
    check("TC-RDNS-0046", "no reading of those days failed", not got["fault"], got["fault"][:2])
    out = {"morning": "sold at 15:01", "break": "sold at 15:11"}
    day = [(leg, w) for _, leg, w in got["hold"] if leg in out]
    check("TC-RDNS-0047", f"in a morning or break trade ({len(day)} readings) the bar is exit pressure with the stop, the sale at 15:01 / 15:11, and the target of a morning trade",
          len(day) > 50 and all(is_exit(w) and {out[leg]} <= {i["text"] for i in w["items"]} and any(i["text"].startswith("SL ") for i in w["items"])
                                and any(i["text"].startswith("TP ") for i in w["items"]) == (leg == "morning") for leg, w in day), [w for leg, w in day if not is_exit(w)][:2] or day[:1])
    eve = [w for _, leg, w in got["hold"] if leg == "evening"]
    check("TC-RDNS-0048", f"the evening trade ({len(eve)} readings): no stop, sold on the next session, 0 %, calm", len(eve) > 5 and all(is_exit(w) and w["meter"]["score"] == 0
          and "no stop" in w["meter"]["reason"] and " on " in w["headline"] for w in eve), eve[:1])
    fast = statistics.median(got["ms"])
    check("TC-RDNS-0049", f"a reading takes {fast:.1f} ms (the slowest {max(got['ms']):.0f} ms)", fast < 25, fast)

    print(f"\n{'FAILED: ' + ', '.join(T.FAILS) if T.FAILS else 'all passed'}")
    return 1 if T.FAILS else 0


if __name__ == "__main__":
    try:
        rc = main()
    finally:
        import shutil
        shutil.rmtree(T.TMP, ignore_errors=True)
    sys.exit(rc)
