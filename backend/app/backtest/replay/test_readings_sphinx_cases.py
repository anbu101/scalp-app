#!/usr/bin/env python3
# backend/app/backtest/replay/test_readings_sphinx_cases.py — ── READINESS_BB3_SNX_20261229 ── TC-RDNS-0050…
#
# Entry readiness and exit pressure of SNX_V1 "Sphinx", read from the real engine on the made-up market of
# test_sphinx_engine.py: one case after the other (a second reader, locks, missing numbers, the open trade). Whole days: test_readings_sphinx.py.
#   python3 backend/app/backtest/replay/test_readings_sphinx_cases.py
import copy
import os
import sys
import threading
import time
import types

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..")))
from app.engine.snx_v1 import test_sphinx_engine as T                            # noqa: E402  (a throw-away HOME, the market, the fake Kite)
from app.engine.snx_v1 import sphinx_core as core                                # noqa: E402
from app.backtest.replay import engine_readings as ER                            # noqa: E402
from app.backtest.replay.readings_check import Hammer, is_dark, is_exit, leg_of, read   # noqa: E402
import app.marketdata.ltp_store as LS                                            # noqa: E402

SID, CLOCK, check, at = "SNX_V1", T.CLOCK, T.check, T.at
D1, D2 = T.D1, T.D2
LS.time = types.SimpleNamespace(time=lambda: float(CLOCK.t))                     # prices are dated by the simulated clock


def result(mgr, eng, kite):
    strip = lambda s: {k: v for k, v in s.items() if k != "paper_trade_id"}
    return {"rows": [strip(r) for r in T.rows()], "alerts": list(T.ALERTS), "asked": list(kite.asked), "candles": list(kite.hist_calls),
            "seen": list(eng.live.seen), "signals": copy.deepcopy(eng.live.signals), "gauge": eng.live.X.tobytes(), "messages": [n for n, _ in mgr.notifier.sent]}


def main():
    print("Sphinx: the bars, case by case")
    # ── a reader without a pause, on another thread ──
    def half_hour(reader):
        T.wipe()
        del T.JOBS[:]
        mgr, eng, kite = T.build(D1)
        h = Hammer(SID, eng, mgr, CLOCK, at(D1, "09:16") if reader else 9e12, 9e12)
        with h:
            T.run(eng, at(D1, "09:04", 30), at(D1, "09:46"))
        return result(mgr, eng, kite), h

    # ── WEEKLY_TESTS_20270101 ── (DEF-458) a busy Mac gives the second thread fewer turns: the half hour is repeated until there are over 100
    alone, n, bad, other = half_hour(False)[0], 0, [], []
    for _ in range(20):
        noisy, h = half_hour(True)
        n += h.n
        bad += h.bad
        other += [k for k in noisy if noisy[k] != alone[k]]
        if n > 100 or bad or other:
            break
    check("TC-RDNS-0050", f"the first half hour with {n} readings from another thread at any moment, a buy in it: the same result; every answer a number 0-100 or \"not known\"",
          n > 100 and not bad and not other and alone["rows"], (n, bad[:1], other))

    # ── one morning by hand ──
    T.wipe()
    del T.JOBS[:]
    mgr, eng, kite = T.build(D2)
    T.run(eng, at(D2, "09:04", 30), at(D2, "09:45", 20))
    none, live = read(SID, None, None, CLOCK.t), eng.live
    kite.no_quote = kite.no_hist = (0, CLOCK.t + 9999)
    asked = (len(kite.asked), len(kite.hist_calls))
    held = threading.Event()
    done = threading.Event()

    def hog():
        with eng.lock, mgr.lock:
            held.set()
            done.wait(10)
    th = threading.Thread(target=hog, daemon=True)
    th.start()
    held.wait(5)
    t0 = time.time()
    said = []
    r = threading.Thread(target=lambda: said.append(read(SID, eng, mgr, CLOCK.t)), daemon=True)
    r.start()
    r.join(5)
    took = time.time() - t0
    done.set()
    th.join()
    check("TC-RDNS-0051", "the reading never waits for the engine's or the manager's lock, and asks Kite for nothing", said and took < 2 and (len(kite.asked), len(kite.hist_calls)) == asked, (took, said))
    check("TC-RDNS-0052", "no engine: not known", is_dark(none) and "not running" in none["headline"], none)

    def with_(change, now=None):
        e2, g2 = copy.copy(eng), copy.copy(mgr)
        e2.live = copy.deepcopy(live)
        e2.live.hold = None
        g2.pos = None
        change(e2, g2)
        return read(SID, e2, g2, now or CLOCK.t)
    base = with_(lambda e, g: None)
    texts = lambda w: " | ".join([w["headline"]] + [i["text"] + " " + str(i.get("value")) for i in w["items"]])
    check("TC-RDNS-0053", "waiting in the morning: a number, the nearest way in with its conditions, the other ways", base["meter"]["side"] == "entry" and 0 < base["meter"]["score"] < 100
          and "conditions in place" in base["headline"] and len(base["items"]) >= 4, base)
    X = with_(lambda e, g: e.live.X.__setitem__(e.next_m - 1, float("nan")))
    check("TC-RDNS-0054", "the gauge cannot be read: a range break is \"not known\", not 0", "Range break up: the gauge of the option prices cannot be read now not known" in texts(X), X)

    def only_break(e, g):
        e.live.legs = copy.deepcopy(e.live.legs)
        for k in ("morning", "evening", "weekend"):
            e.live.legs[k]["on"] = False
        e.live.X[e.next_m - 1] = float("nan")
    check("TC-RDNS-0055", "…and when nothing else can come, the whole bar is", is_dark(with_(only_break)), with_(only_break))

    def lost(e, g):
        e.live.no_side = None
        e.live.losing.update(morning=2, **{"break": 2})
    two = with_(lost)
    check("TC-RDNS-0056", "two morning and two break trades lost: both said, only the evening is left", texts(two).count("2 lost already") == 4 and two["meter"]["reason"].startswith("Evening trade"), two)

    def yday(e, g):
        e.live.no_side, e.live.moved = 1, 1.4
    y = with_(yday)
    check("TC-RDNS-0057", "the yesterday rule: no morning put and no break down after a strong day up, and why", "Morning put: none today, Sensex closed 1.4 usual day ranges up yesterday" in texts(y)
          and "Range break down: none today, Sensex closed 1.4" in texts(y) and "Morning call: none today, Sensex" not in texts(y), y)

    def shaky(e, g):
        e.live.shaky = {e.next_m - 1}
    check("TC-RDNS-0058", "option prices of the last minutes incomplete: no range break, said", "the option prices of the last minutes are incomplete" in texts(with_(shaky)), with_(shaky))
    late = {x: with_(lambda e, g: None, CLOCK.t + x) for x in (400, 6 * 3600)}
    check("TC-RDNS-0059", "the last candle too old: not known; after 15:30: closed for today", is_dark(late[400]) and "closed for today" in late[6 * 3600]["headline"], late)
    bad = with_(lambda e, g: setattr(e.live, "lv", {"r1": None}))
    check("TC-RDNS-0060", "a fault in the reading gives \"not known\" and nothing else", is_dark(bad) and bad.get("fault"), bad)

    def wk(e, g):
        e.live.ahead(4, (True, ""))
    later = with_(wk)
    d = core.index_day(dict(live.rows["S"]), eng.next_m - 1)
    x = copy.deepcopy(live)
    x.ahead(4, (True, ""))
    p = ER._sphinx_night(core, eng, x, d, eng.next_m - 1)
    trend = core.hourly_trend(live.prior["S"] + [core.seen_until(d, eng.next_m - 1)], live.cfg)
    check("TC-RDNS-0061", "before a break of three days or more the weekend trade stands in the evening trade's place, with the hourly trend of sphinx_core", p["name"] == "Weekend trade"
          and p["conds"][0]["ok"] == (trend != 0) and p["conds"][-1]["text"] == "decided at 15:14" and not p["conds"][-1]["ok"] and "Evening trade" not in texts(later), (p, trend))
    x.ahead(1, (False, "the option would expire"))
    check("TC-RDNS-0062", "a day without an evening trade says why", "the option would expire" in (ER._sphinx_night(core, eng, x, d, eng.next_m - 1)["no"] or ""), "")

    # ── the open trade ──
    T.wipe()
    mgr, eng, kite = T.build(D1)
    T.run(eng, at(D1, "09:04", 30), at(D1, "09:18", 8))
    pos = mgr.pos
    assert pos is not None and pos.leg == "morning", pos

    def held_(px, change=lambda e, g: None, now=None):
        if px is not None:
            LS.LTPStore.update(pos.symbol, px)
        e2, g2 = copy.copy(eng), copy.copy(mgr)
        g2.pos = copy.copy(pos)
        change(e2, g2)
        return read(SID, e2, g2, now or CLOCK.t)
    ep, sl, tp = pos.entry_px, pos.sl, pos.tp
    a, b, c, up = held_(ep), held_(ep - .6 * (ep - sl)), held_(sl - .05), held_(ep + .7 * (tp - ep))
    sc = [z["meter"]["score"] for z in (a, b, c, up)]
    check("TC-RDNS-0063", f"the bar follows the 12 % stop: entry price, 60 % of the way, through it, well up = {sc}", sc[0] < 25 < sc[1] < sc[2] == 100 and sc[3] < 25 and "60% of the way" in b["meter"]["reason"], (a, b, c, up))
    LS.LTPStore._prices.pop(pos.symbol, None)
    gone = held_(None)
    LS.LTPStore.update(pos.symbol, ep)
    CLOCK.t += 45
    stale = held_(None)
    CLOCK.t -= 45
    check("TC-RDNS-0064", "no option price, or one older than 30 seconds: not known, never calm", is_dark(gone) and is_dark(stale), (gone, stale))

    def near(e, g):
        g.pos.leg = "break"
    LS.LTPStore.update(pos.symbol, ep)
    CLOCK.t, keep = at(D1, "15:04"), CLOCK.t
    soon = held_(ep, near)
    CLOCK.t = at(D1, "15:11", 1)
    due_ = held_(ep, near)
    CLOCK.t = keep
    check("TC-RDNS-0065", "a break trade at 15:04 is near its timed sale, at 15:11 it is due", soon["meter"]["score"] > sc[0] and due_["meter"]["score"] == 100, (soon, due_))

    def tuesday(e, g):
        g.pos.leg, g.pos.sl, g.pos.tp, g.pos.carried = "evening", 0.0, 0.0, True
        g.pos.entry_ts -= 86400
    car = held_(None, tuesday)
    check("TC-RDNS-0066", "an evening trade on the morning it is sold: no stop, the time of the sale, without the option's price", is_exit(car) and "no stop" in car["meter"]["reason"]
          and f"sold at {core.hm(eng.rules['evening']['out'])}" in texts(car), car)
    other = read(SID, eng, mgr, CLOCK.t, [dict(leg_of(pos), tradingsymbol="SENSEX1CE")])
    check("TC-RDNS-0067", "an open row the engine has not taken up: not known", is_dark(other), other)
    print(f"\n{'FAILED: ' + ', '.join(T.FAILS) if T.FAILS else 'all passed'}")
    return 1 if T.FAILS else 0


if __name__ == "__main__":
    try:
        rc = main()
    finally:
        import shutil
        shutil.rmtree(T.TMP, ignore_errors=True)
    sys.exit(rc)
