#!/usr/bin/env python3
# backend/app/engine/bb_v3/test_beacon_one_read.py — ── ONE_READ_20270101 ── (TD-451, DEF-463) TC-ONEREAD-0025…0029, 0061, 0062
#
# Beacon's engine and a settings file that cannot be read: in the second that decides a buy, at the start of the day, and while a trade is open. The file is a real one,
# read by the app's own loader (the faults: snx_v1/test_sphinx_one_read.py, which has the manager's part too). Throw-away HOME, no network, no broker, never a real order.
#
#   python3 backend/app/engine/bb_v3/test_beacon_one_read.py
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from app.engine.snx_v1.test_sphinx_one_read import LEFT, T, UNREAD, Exec, settings       # noqa: E402  (it sets the throw-away HOME first)
import app.engine.bb_v3.test_beacon_engine as E                                  # noqa: E402  (Beacon's market and its trade book)
from app.engine.bb_v3.test_beacon_engine import ALERTS, CLOCK, at, check, date_of, minute, rows      # noqa: E402

DAY, TWO = date(2024, 3, 27), date(2024, 3, 25)                                  # a put is bought at 09:59; two calls are bought, at 13:19 and at 14:01
DECIDED = at(DAY, "09:59", 3)
LOG = []
E.EN.write_audit_log = LOG.append


def day(bad=None, since="09:40", until=DECIDED + 30, mode="LIVE", d=DAY, ex=None, **cfg):
    """The app runs on d. bad(n, t) = does this reading fail? n counts from the second that decides. ex = it is started again, with the account and the trade book of before.
    -> manager, engine, readings in that second"""
    if ex is None:
        T.wipe()
        E.wipe()
    for x in (LEFT, ALERTS, LOG):
        x.clear()
    settings("BB_V3", **{"lots": 1, "trade_execution_mode": mode, **cfg})
    UNREAD.again()
    kite = E.FakeKite(CLOCK)
    m, eng, _ = E.build({}, kite)
    price = lambda sym: kite.price(sym, CLOCK())                                 # noqa: E731
    m.executor, m.cfg_fn = ex or Exec("BB_V3", price), None                      # (the real file, not the harness's dict)
    m.executor.price, m.sleep = price, lambda s: setattr(CLOCK, "t", CLOCK.t + s)
    n = [0, 0]

    def asked(_):
        n[0] += CLOCK.t >= DECIDED
        n[1] += DECIDED <= CLOCK.t < DECIDED + 1
        return bool(bad and bad(n[0], CLOCK.t))
    UNREAD.bad = asked
    CLOCK.t = at(d, since)
    while CLOCK.t < until:
        eng.tick(CLOCK.t)
        CLOCK.t += 1
    return m, eng, n[1]


def units(m):
    return [(s, q) for s, _, q in m.executor.sent]


armed = lambda: len([x for x in LOG if "[BB3][BOOT] armed" in x])                # noqa: E731


def main():
    print("Beacon's engine and a settings file that cannot be read")
    m, eng, n = day()
    check("TC-ONEREAD-0025", "Beacon, LIVE with 1 lot: the put of 09:59 is bought with 30 units, and the file is read once in the second that decides", units(m) == [("BUY", 30)] and rows()[0]["trade_class"] == "put" and n == 1, (units(m), n, rows()))
    wrong = []
    for k in range(1, n + 2):
        for many in (1, 2, 30):
            m, eng, _ = day(lambda i, t: k <= i < k + many if i else False, since="09:55")
            paper = [r for r in rows() if r["trade_mode"] != "LIVE"]
            if units(m) not in ([], [("BUY", 30)]) or paper or (not units(m) and (many < 30 or len(LEFT) != 1)) or ALERTS:
                wrong.append((k, many, units(m), paper, LEFT, ALERTS[:3]))
    check("TC-ONEREAD-0026", "…whichever reading of that second fails: bought with the user's size, or (the file stays away) not at all, and handed over to be said", not wrong, wrong[:3])
    early = at(DAY, "09:50")
    m, eng, _ = day(lambda i, t: t < early, until=early - 5)
    check("TC-ONEREAD-0027", "the file cannot be read when the day is to be set up: it is not set up yet, and that is handed over to be said", not eng.ready and armed() == 0 and {x[:2] for x in LEFT} == {("BB_V3", "")} and not ALERTS, (eng.ready, LEFT[:2], ALERTS))
    off = units(day(lambda i, t: t < early, put_on=False)[0]), rows(), armed()
    check("TC-ONEREAD-0027", "…then it says that puts are off: the put is not bought", off == ([], [], 1), off)
    on = units(day(lambda i, t: t < early, put_stop_pct=5.0)[0]), [round(1 - r["sl_price"] / r["entry_price"], 3) for r in rows()]
    check("TC-ONEREAD-0027", "…then it says that puts are on with a stop of 5%: bought with the user's size and that stop (the built-in one is 10%)", on == ([("BUY", 30)], [.05]), on)
    m, eng, _ = day(lambda i, t: t < DECIDED + 20, mode="OFF")
    check("TC-ONEREAD-0028", "Beacon is OFF, and the file cannot be read from the start until after the signal: nothing is bought", not units(m) and not rows(), (units(m), rows()))
    m, eng, _ = day(lambda i, t: t > DECIDED + 20, until=at(DAY, "15:25"))
    r = rows()
    check("TC-ONEREAD-0029", f"bought, then the file cannot be read for the rest of the day: the put is still sold by its own rule ({r[0]['exit_reason'] if r else None})",
          units(m)[:2] == [("BUY", 30), ("SELL", 30)] and r[0]["exit_reason"] in ("SLOW", "XOVER", "SL") and m.pos is None, (units(m), r))

    # started again at 13:30 with the call of 13:19 open
    trades = lambda: [(r["trade_class"], E.core.hm(minute(r["entry_time"])), r["exit_reason"], E.core.hm(minute(r["exit_time"])) if r["exit_time"] else None) for r in rows() if date_of(r["candle_ts"]) == TWO]      # noqa: E731
    got = {}
    for secs in (0, 5, 20, 9999):
        m, eng, _ = day(since="13:10", until=at(TWO, "13:30"), d=TWO)
        t0 = at(TWO, "13:30", 1)
        m, eng, _ = day(lambda i, t: t < t0 + secs, since="13:30", until=at(TWO, "14:03"), d=TWO, ex=m.executor)
        got[secs] = trades(), armed(), eng.refused and eng.refused[:11], [(a[0], a[2]) for a in ALERTS]
    first = got[0][0][:1]
    check("TC-ONEREAD-0061", f"started again with an open call, the file cannot be read for 5 seconds: as without it, the call is sold ({first}) and the next one bought", got[5] == got[0] and len(got[0][0]) == 2 and got[0][1:] == (1, None, []), got)
    check("TC-ONEREAD-0062", "…for 20 seconds, or for good: set up once, the call is sold by the same rule in the same minute; no new trade that day, and that is said at once",
          all(got[s] == (first, 1, "CFG_REFUSED", [("CFG_REFUSED", "critical")]) for s in (20, 9999)) and first[0][3] is not None, got)
    print("FAILED: " + ", ".join(E.FAILS) if E.FAILS else "ALL PASSED")
    return 1 if E.FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
