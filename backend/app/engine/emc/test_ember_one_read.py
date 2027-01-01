#!/usr/bin/env python3
# backend/app/engine/emc/test_ember_one_read.py — ── ONE_READ_20270101 ── (TD-451, DEF-463) TC-ONEREAD-0030…0039, 0060, 0064, 0065, 0067
#
# Ember's engine and a settings file that cannot be read: in the second that decides a buy, around 09:15 when the day is fixed, at a start in the middle of the day, and
# while a trade is open. The file is a real one, read by the app's own loader (the faults: snx_v1/test_sphinx_one_read.py, which has the manager's part too).
# Throw-away HOME, no network, no broker, never a real order.
#
#   python3 backend/app/engine/emc/test_ember_one_read.py
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

import app.engine.emc.test_ember_engine as E                                     # noqa: E402  (Ember's market; it sets the throw-away HOME first)
from app.engine.emc.test_ember_engine import ALERTS, CLOCK, FRI, LOG, THU, TUE, at, build, check, hhmm, rows, run      # noqa: E402
import app.engine.snx_v1.test_sphinx_engine as T                                 # noqa: E402
from app.engine.snx_v1.test_sphinx_one_read import LEFT, UNREAD, Exec, settings  # noqa: E402

BOUGHT = at(FRI, "10:10", 4)                                                     # the trend signal of 10:09, on a day two sessions before the end of its contract
N65 = T.LOT["N"]


def day(d, since, until, bad=None, mode="LIVE", ex=None, mute=(), **cfg):
    """The app runs on day d. bad(n, t) = does this reading fail? n counts from the second that decides. ex = it is started again, with the account and the trade book of before.
    mute = the indexes whose options get no prices. -> manager, engine, readings in that second"""
    if ex is None:
        E.wipe()
    LEFT.clear()
    ALERTS.clear()
    LOG.clear()
    settings("EMC_V1", **{"lots": 1, "trade_execution_mode": mode, **cfg})
    UNREAD.again()
    kite = T.FakeKite()
    kite.mute = mute
    price = lambda sym: kite.price(sym, CLOCK())[0]                              # noqa: E731
    m, eng, _ = build(d, kite, executor=ex or Exec("EMC_V1", price))
    m.executor.price, m.cfg_fn = price, None                                     # (the real file, not the harness's dict)
    n = [0, 0]

    def asked(_):
        n[0] += CLOCK.t >= BOUGHT
        n[1] += BOUGHT <= CLOCK.t < BOUGHT + 1
        return bool(bad and bad(n[0], CLOCK.t))
    UNREAD.bad = asked
    run(eng, at(d, *since.split("+")[:1], *map(int, since.split("+")[1:])), at(d, until))
    return m, eng, n[1]


def units(m):
    return [(s, q) for s, _, q in m.executor.sent]


def sold():
    return [(r["trade_class"], hhmm(r["entry_time"]), r["exit_reason"], hhmm(r["exit_time"])) for r in rows() if r["exit_time"]]


armed = lambda: len([x for x in LOG if "[EMC][BOOT] armed" in x])                # noqa: E731
only = lambda way: {f"{p}_on": p == way for p in E.core.PARTS}                   # noqa: E731


def main():
    print("Ember's engine and a settings file that cannot be read")
    want = [("BUY", 3 * N65)]
    m, eng, n = day(FRI, "09:55", "10:11", dte_lot_mult={"2": 3})
    check("TC-ONEREAD-0030", f"Ember, LIVE, 1 lot times 3 on this day: the trend signal of 10:09 is bought with {3 * N65} units ({n} readings in the second that decides)", units(m) == want and n >= 4, (units(m), n))
    wrong = []
    for k in range(1, n + 2):
        for many in (1, 2, 30):
            m, eng, _ = day(FRI, "10:05", "10:11", lambda i, t: k <= i < k + many if i else False, dte_lot_mult={"2": 3})
            paper = [r for r in rows() if r["trade_mode"] != "LIVE"]
            if units(m) not in ([], want) or paper or (not units(m) and (many < 30 or len(LEFT) != 1)) or ALERTS:
                wrong.append((k, many, units(m), paper, LEFT, ALERTS[:3]))
    check("TC-ONEREAD-0031", "…whichever reading of that second fails: bought with the user's size, or (the file stays away) not at all, and handed over to be said", not wrong, wrong[:3])
    wrong = []
    for k in range(1, n + 2):
        m, eng, _ = day(FRI, "10:05", "10:11", lambda i, t: i == k, dte_lot_mult={"2": 0})
        other = [x for x in LOG if "[EMC][LOTS]" in x]                           # ("Settings were changed: 1 lots from the next trade on")
        if units(m) or rows() or eng.phase() != "REFUSED" or not str(eng.refused).startswith("DTE_SKIP") or len([x for x in ALERTS if x[0] == "DTE_SKIP"]) != 1 or other:
            wrong.append((k, units(m), eng.phase(), eng.refused, ALERTS, other))
    check("TC-ONEREAD-0032", "DTE × lots is 0 for this day: no trade, and the day stays refused without a break, whichever reading fails (the built-in settings have no DTE × lots)", not wrong, wrong[:3])

    again = lambda: [x for x in LOG if "the day is set up again" in x]           # noqa: E731
    m, eng, _ = day(FRI, "09:04+30", "09:16", lambda i, t: t % 60 in (10, 11, 40), trend_on=False, lots=2)
    check("TC-ONEREAD-0033", "before 09:15 the file cannot be read for a second now and then: the day is not set up again with the built-in settings", not again() and armed() == 1 and eng.fixed and eng.cfg["trend_on"] is False
          and eng.size["lots"] == 2 and not ALERTS, (again(), eng.cfg["trend_on"], eng.size, ALERTS))
    m, eng, _ = day(FRI, "09:10", "10:12", lambda i, t: at(FRI, "09:14", 50) <= t <= at(FRI, "09:15", 10), trend_on=False)
    check("TC-ONEREAD-0034", "the file cannot be read from 09:14:50 to 09:15:10, just when the day is fixed: it is fixed on the user's settings. Trend, which is switched off, is not bought at 10:10",
          eng.fixed and armed() == 1 and eng.cfg["trend_on"] is False and not units(m) and not rows(), (eng.cfg["trend_on"], units(m)))

    until = at(FRI, "09:58", 30)
    m, eng, _ = day(FRI, "09:50", "09:58", lambda i, t: t < until)
    check("TC-ONEREAD-0035", "the app starts at 09:50 and cannot read the file before 09:58:30: until then the day is not set up (it would be one with the built-in settings), and that is handed over to be said",
          not eng.ready and armed() == 0 and {x[:2] for x in LEFT} == {("EMC_V1", "")} and not ALERTS, (eng.ready, LEFT[:2], ALERTS))
    m, eng, _ = day(FRI, "09:50", "10:12", lambda i, t: t < until, trend_on=False)
    quiet = E.whole_day(E.M, "N", FRI, E.core.FLAT_DEFAULTS)[1]
    off = [(x, float(eng.live.quiet[x]), float(quiet[x])) for x in range(E.mm("10:02"), E.mm("10:11")) if not abs(eng.live.quiet[x] - quiet[x]) < 1e-9]
    check("TC-ONEREAD-0035", "…then it is set up once, with the user's settings, and every reading is right. Trend, switched off, is not bought at 10:10", not units(m) and not rows() and eng.cfg["trend_on"] is False and eng.fixed
          and armed() == 1 and not off, (units(m), eng.cfg["trend_on"], armed(), off[:3]))
    m, eng, _ = day(FRI, "09:50", "10:11", lambda i, t: t < until)
    check("TC-ONEREAD-0035", "…Trend is on: bought at 10:10, 1 lot as set", units(m) == [("BUY", N65)], units(m))
    m, eng, _ = day(FRI, "10:05", "10:14", lambda i, t: t < BOUGHT + 60)
    check("TC-ONEREAD-0036", "the file can be read for the first time a minute after the signal: nothing is bought, neither for real nor on paper", not units(m) and not rows(), (units(m), rows()))

    # what is open is sold as before: the trap of Tuesday, 09:35, leaves at 10:47 because the index went far enough (a rule, not a price of the option)
    m, eng, _ = day(TUE, "09:30", "10:49", lambda i, t: t > at(TUE, "09:36"), **only("trap"))
    check("TC-ONEREAD-0037", "bought at 09:35, then the file cannot be read any more: the trade is sold by its own rule at 10:47", sold() == [("trap", "09:35", "INDEX_TP", "10:47")] and units(m) == [("BUY", N65), ("SELL", N65)], (sold(), units(m)))
    m, eng, _ = day(TUE, "09:30", "09:40", **only("trap"))
    m, eng, _ = day(TUE, "10:00", "10:49", lambda i, t: True, ex=m.executor, **only("trap"))
    check("TC-ONEREAD-0038", "the app is started again at 10:00 with that trade open, and the file can never be read: the trade is still sold by its rule. The day takes no new trade, and that is said at once (a real trade is open)",
          sold() == [("trap", "09:35", "INDEX_TP", "10:47")] and units(m) == [("BUY", N65), ("SELL", N65)] and len(rows()) == 1 and armed() == 1 and str(eng.refused).startswith("CFG_REFUSED")
          and [(a[0], a[2], a[3]) for a in ALERTS] == [("CFG_REFUSED", "critical", "live")], (sold(), units(m), armed(), eng.refused, ALERTS))
    m, eng, _ = day(TUE, "10:55", "10:56", ex=m.executor, **only("trap"))
    check("TC-ONEREAD-0038", "…started once more with a file that can be read: the day takes trades again", eng.ready and eng.refused is None, eng.refused)

    # a reading sells it: the two readings of the option chain have to be right after the start. Bought at 10:18, sold at 10:31 because the signal is gone
    with E.limits(quiet_in=.6, quiet_out=.4):
        for secs, new in ((0, True), (5, True), (20, False)):
            m, eng, _ = day(TUE, "10:10", "10:20", **only("pause"))
            t0 = at(TUE, "10:20", 30)
            m, eng, _ = day(TUE, "10:20+30", "10:33", lambda i, t: t < t0 + secs, ex=m.executor, **only("pause"))
            ok = sold() == [("pause", "10:18", "READING", "10:31")] and armed() == 1 and (eng.refused is None) == new
            check("TC-ONEREAD-0039" if new else "TC-ONEREAD-0060", f"started again with an open trade, the file cannot be read for {secs} seconds: set up once, the trade is sold for the same reason in the same minute as without it; "
                  + ("new trades go on" if new else "no new trade that day"), ok, (sold(), armed(), eng.refused))

    # Sensex's prices stop on its expiry day: Ember gives the day up, and no start undoes that. The put of 09:20 is open and goes at its stop, 10:50; without the silence the signal of 11:54 is bought
    no_sensex = lambda a, b: type("Quiet", (), {"__contains__": lambda _, ix: ix == "S" and at(THU, a) <= CLOCK.t < at(THU, b)})()      # noqa: E731
    said = lambda: str(eng.refused).split(":")[0]                                # noqa: E731
    m, eng, _ = day(THU, "09:10", "09:50", mute=no_sensex("09:30", "09:45"))
    got = [said()]
    m, eng, _ = day(THU, "09:50", "09:55", lambda i, t: t < at(THU, "09:50", 30), ex=m.executor)
    got += [said(), *ALERTS]
    m, eng, _ = day(THU, "09:55", "12:00", ex=m.executor)
    check("TC-ONEREAD-0064", "Ember has given the day up (no prices of Sensex). Started again with its trade open and a file that cannot be read for 30 seconds, then once more with one that can: nothing new that day, the trade is sold at its stop",
          got + [said()] == ["DAY_REFUSED"] * 3 and sold() == [("morning", "09:20", "SL", "10:50")] and len(rows()) == 1, (got, said(), sold(), units(m)))
    m, eng, _ = day(THU, "09:10", "09:25")
    m, eng, _ = day(THU, "09:25", "09:28", lambda i, t: t < at(THU, "09:25", 30), ex=m.executor, mute=no_sensex("09:30", "09:45"))
    got = [said()]
    run(eng, at(THU, "09:28"), at(THU, "09:50"))
    got += [said()]
    m, eng, _ = day(THU, "09:50", "12:00", ex=m.executor)
    check("TC-ONEREAD-0065", "the other way round: started with an open trade and a file that cannot be read, then the prices of Sensex stop: the day is given up, and the next start does not undo it",
          got + [said()] == ["CFG_REFUSED", "DAY_REFUSED", "DAY_REFUSED"] and sold() == [("morning", "09:20", "SL", "10:50")] and len(rows()) == 1, (got, said(), sold(), units(m)))

    # how long the day waits for the file when there is something to be sold
    m, eng, _ = day(FRI, "09:04", "09:05")
    got = []
    for late, pos, since in (({"symbol": "X"}, None, "09:05"), (None, SimpleNamespace(carried=False), "10:30"), (None, SimpleNamespace(carried=True), "09:05"), (None, None, "09:05")):
        m.late, m.pos, m._unread_since = late, pos, None
        t0 = at(FRI, since)
        got.append(next((s for s in range(0, 1800) if not m.day_waits(t0 + s)), None))
    check("TC-ONEREAD-0067", "the file cannot be read: with a real order of the day before whose end nobody knows the day waits until ten seconds after 09:15, with a trade of today ten seconds from the start, else as long as it takes",
          got == [610, 10, None, None], got)
    print("FAILED: " + ", ".join(E.FAILS) if E.FAILS else "ALL PASSED")
    return 1 if E.FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
