#!/usr/bin/env python3
# backend/app/engine/emc/test_ember_engine.py — ── EMBER_F_20270101 ── (TD-438) TC-EMF-0210…
#
# EMC_V1 "Ember", Edition F, on paper: the real EmberEngine, EmberManager and ember_lines trade the made-up market of test_ember_live.py through the
# fake Kite of Sphinx's engine suite, at a simulated clock (one tick a second, prices moving inside each minute).
# Throw-away HOME, trade book and history file; no network; no broker; never a real order.
#
#   python3 backend/app/engine/emc/test_ember_engine.py
import sys
from contextlib import contextmanager
from datetime import date
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO / "backend"))

from app.engine.snx_v1 import test_sphinx_engine as T                            # noqa: E402  (it sets the throw-away HOME first)
from app.engine.snx_v1.test_sphinx_engine import CLOCK, ALERTS, LOG, Notif, at, day0, rows, run      # noqa: E402,F401
import app.engine.snx_v1.sphinx_stop as ST                                       # noqa: E402
from app.engine.emc import ember_core as core                                    # noqa: E402
from app.engine.emc import ember_engine as EN                                    # noqa: E402
from app.engine.emc import ember_lines as EL                                     # noqa: E402
from app.engine.emc.ember_core import INDEXES, NB, SIDES, STEP, hm, mm           # noqa: E402
from app.engine.emc.ember_live import way                                        # noqa: E402
from app.engine.emc.ember_manager import EmberManager                            # noqa: E402
from app.engine.emc.test_ember_live import EmberMarket, answers, off, whole_day  # noqa: E402

FAILS = []


def check(tc, name, ok, note=""):
    print(f"  {'ok  ' if ok else 'FAIL'} {tc} {name}" + (f"  — {str(note)[:1300]}" if note and not ok else ""), flush=True)
    if not ok:
        FAILS.append(tc)


# ───────────────────────────── Ember's market behind the fake Kite ─────────────────────────────
M = T.M = EmberMarket()
TUE, THU, FRI = M.live                                         # NIFTY's expiry day, Sensex's expiry day, two sessions before NIFTY's next one
for _x in (T.KEY_OF, T.TOK, T.SYM_OF):
    _x.clear()
for _ix in INDEXES:
    for _d in M.days[-9:]:
        for _k in M.strikes(_ix):
            for _s in (0, 1):
                T.KEY_OF.setdefault(M.sym(_ix, _d, _k, _s), (_ix, M.expiry(_ix, _d), float(_k), _s))
T.TOK.update({sym: 700000 + i for i, sym in enumerate(sorted(T.KEY_OF))})
T.SYM_OF.update({v: k for k, v in T.TOK.items()})
EN.write_audit_log = ST.write_audit_log = LOG.append
SETTINGS = {"edition": "F", "trade_execution_mode": "PAPER", "lots": 10, "lot_size_n": 0, "lot_size_s": 0, "dte_lot_mult": {}, "sensex_expiry_on": True,
            **{f"{p}_on": True for p in core.PARTS}}
STATE = EmberManager._note_file().parent
_N = [0]


def wipe():
    T.wipe()
    T.JOBS.clear()
    for f in STATE.glob("emc_v1_*"):
        f.unlink()


def new_store(until, skip=lambda ix, n: False):
    """The history file with the lines of the sessions before `until`. skip(index, how many sessions back) = that one is missing."""
    _N[0] += 1
    st = EL.LinesStore(T.TMP / f"ember{_N[0]}.db")
    back = [d for d in M.days if d < until][-core.BACK:]
    for i, d in enumerate(back):
        for ix in INDEXES:
            if not skip(ix, len(back) - i):
                st.put(ix, d, M.lines(ix, d), expiry=M.expiry(ix, d).isoformat(), src=EL.HISTORY, sig="t")
    return st


def trading(d):
    return d.weekday() < 5 and d != date(2026, 12, 25)


def build(day, kite=None, store=None, executor=None, history=None, instruments=None, open_on=trading, **cfg):
    kite = kite or T.FakeKite()
    flat = dict(SETTINGS, **cfg)
    pause = lambda s: setattr(CLOCK, "t", CLOCK.t + s)
    mgr = EmberManager(executor, cfg_fn=lambda: flat, notifier=Notif(), clock=CLOCK, sleep=pause)
    store = store if store is not None else new_store(day)
    eng = EN.EmberEngine(mgr, feed=EN.EmberFeed(lambda: kite, instruments or T.instruments), store=store, clock=CLOCK, sleep=pause, trading_day_fn=open_on, threads=False,
                         history_fn=history or (lambda s, u: {"sessions": {"N": 35, "S": 35}, "last": {"N": str(u), "S": str(u)}}))
    eng.flat = flat
    real = eng._fill_job

    def read(*a):                                              # (its own thread: its pauses do not hold the ticks up)
        keep, eng.sleep = eng.sleep, lambda s: None
        real(*a)
        eng.sleep = keep
    eng._fill_job = lambda *a: T.JOBS.append((CLOCK.t + len(a[1]) + 2, eng, lambda: read(*a)))
    return mgr, eng, kite


# ───────────────────────────── what ember_core wants of a whole day ─────────────────────────────
def units(d, ix):
    return T.LOT[ix]


def strike(ix, d, m, side, cfg=core.FLAT_DEFAULTS, without=()):
    K, O, H, L, C, V, OI = M.chain(ix, d)
    spot = float(M.ix[(ix, d)][m, 3])

    def quote(k):
        i = int(round((k - K[0]) / STEP[ix]))
        return (float(C[i, side, m]), float(V[i, side, m])) if 0 <= i < len(K) and V[i, side, m] > 0 and M.sym(ix, d, k, side) not in without else None
    return core.pick_strike(ix, spot, side, core.dearest(spot, T.LOT[ix], cfg), cfg[f"min_units_{ix.lower()}"], quote, cfg)


def wanted(ix, d, got, cfg=core.FLAT_DEFAULTS):
    """The trades ember_core wants on day d, with the sales of `got`. -> [(minute, way in, side, symbol)]"""
    E, b, out = whole_day(M, ix, d, cfg)[4], core.Book(cfg), []
    for m in sorted(E):
        for part, side in b.may(m, E[m]):
            k = strike(ix, d, m, side, cfg)
            if k is None:
                continue
            r = got[len(out)] if len(out) < len(got) else None
            out.append((m, part, side, M.sym(ix, d, k[0], side)))
            b.bought(part, side)
            if r is None or r["exit_time"] is None:
                return out
            b.sold(part, EmberManager().net_of(r["entry_price"], r["exit_price"], r["qty"], r["symbol"]), (r["exit_time"] - day0(d)) // 60 - 555)
            break
    return out


def as_trades(d, rs):
    return [((r["candle_ts"] - day0(d)) // 60 - 555, r["trade_class"], SIDES.index(r["side"]), r["symbol"]) for r in rs]


def exit_wrong(kite, ix, d, r, cfg=core.FLAT_DEFAULTS):
    """Was the option sold when it had to go, for the right reason, at the price of that moment? -> what is wrong, None = nothing"""
    day, quiet = whole_day(M, ix, d, cfg)[:2]
    part, side = r["trade_class"], SIDES.index(r["side"])
    sig, b = ((t - day0(d)) // 60 - 555 for t in (r["candle_ts"], r["entry_time"]))
    for t in range(r["entry_time"] + 1, (r["exit_time"] or 0) + 5):
        m, p = (t - day0(d)) // 60 - 555, kite.price(r["symbol"], t)
        why = "SL" if p and p[0] <= r["sl_price"] else "TP" if p and r["tp_price"] and p[0] >= r["tp_price"] else None
        if why is None and m >= core.out_by(part, b, cfg):
            why = "TIME" if part == "trap" else "EOD"
        if why is None and t % 60 == EN.SETTLE_S and m - 1 >= b:
            why = core.leaves(part, side, day, quiet, sig, b, m - 1, cfg)
        if why:
            ok = 0 <= r["exit_time"] - t <= 2 and why == r["exit_reason"] and abs(r["exit_price"] - kite.price(r["symbol"], r["exit_time"])[0]) < .011
            return None if ok else (hm(m), t % 60, why, r)
    return ("never", r)


# ───────────────────────────── the runs ─────────────────────────────
@contextmanager
def limits(**k):
    """Other limits for one run, so that the made-up days show every way in and out. Settings cannot change these; the rules read them from ember_core."""
    keep, const = dict(core.FLAT_DEFAULTS), {x: getattr(core, x) for x in k if x.isupper()}
    core.FLAT_DEFAULTS.update({x: v for x, v in k.items() if x not in const})
    for x in const:
        setattr(core, x, k[x])
    try:
        yield
    finally:
        core.FLAT_DEFAULTS.clear()
        core.FLAT_DEFAULTS.update(keep)
        for x, v in const.items():
            setattr(core, x, v)


def one_day(d, until="15:31", since="09:04", keep=False, **kw):
    """The app runs on day d. keep = it is started again: the trade book and its own notes are those of before."""
    if not keep:
        wipe()
    mgr, eng, kite = build(d, **kw)
    run(eng, at(d, since, 30), at(d, until))
    return mgr, eng, kite


def only(*parts):
    return {f"{p}_on": p in parts for p in core.PARTS}


def without(exch):
    """The broker's list of contracts without those of one exchange."""
    return lambda: T.instruments()[lambda x: x["exchange"] != exch]


def differ(a, b):
    """The minutes at which two sets of the seven lines differ (rupees run to billions: compared by their size)."""
    size = np.maximum(1.0, np.nan_to_num(np.abs(b)))
    return off(a / size, b / size)


def hhmm(t):
    return f"{int(t - day0(T.date_of(t))) // 3600:02d}:{int(t - day0(T.date_of(t))) // 60 % 60:02d}"


def closed(rs):
    return [(r["trade_class"], hhmm(r["entry_time"]), r["exit_reason"], hhmm(r["exit_time"]) if r["exit_time"] else None) for r in rs]


codes = lambda: [a[0] for a in ALERTS]                                           # noqa: E731
FULL = {}                                                      # the three whole days, once: day -> (its trades, the engine)


def whole_days():
    print("three whole days, minute by minute, on paper")
    for d, ix in zip(M.live, "NSN"):
        mgr, eng, kite = one_day(d)
        r, e = rows(), eng
        FULL[d] = (r, e)
        lot, unit = T.LOT[ix], "NFO" if ix == "N" else "BFO"
        check("TC-EMF-0210", f"{d:%a %d %b}, a {EN.SAY[ix]} day: its {len(r)} trades are those the rules want over the whole day at once (way in, side, strike, signal minute): {closed(r)}",
              eng.ix == ix and as_trades(d, r) == wanted(ix, d, r) and len(r) == (2 if ix == "S" else 1), (eng.ix, as_trades(d, r), wanted(ix, d, r)))
        bad = [exit_wrong(kite, ix, d, x) for x in r]
        late = [x["entry_time"] - (x["candle_ts"] + 60) for x in r]
        check("TC-EMF-0211", "every option is bought in the first seconds of the minute after its signal at the price of that moment, and sold in the two seconds it has to go, for the right reason, at the price of that moment",
              bad == [None] * len(r) and all(EN.SETTLE_S <= x <= 8 for x in late) and all(abs(x["entry_price"] - kite.price(x["symbol"], x["entry_time"])[0]) < .011 for x in r), (bad, late))
        check("TC-EMF-0212", f"10 lots of {lot} units of a contract of {unit}, group EMC, the way in and a stop 30% under the price in the row, a target of 100% for a morning put only", all(
              (x["qty"], x["lots"], x["lot_size"], x["group_id"], x["trade_mode"], T.KEY_OF[x["symbol"]][0]) == (10 * lot, 10, lot, "EMC", "PAPER", ix) and abs(x["sl_price"] - .7 * x["entry_price"]) < .006
              and abs(x["tp_price"] - (2 * x["entry_price"] if x["trade_class"] == "morning" else 0)) < .006 for x in r), r)
        wide = [t for t, n in kite.asked if n > 21]
        burst = max(sum(1 for t, _ in kite.asked if t == a) for a in {t for t, _ in kite.asked})
        check("TC-EMF-0213", f"one quote call a minute for both option chains ({len(wide)} calls, at most {max(n for _, n in kite.asked)} names), two seconds after the minute, when neither Sphinx (1, 3, 5) nor Beacon (3) asks; "
              "never two calls in one second", len(wide) >= 374 and {t % 60 for t in wide} <= {2, 20, 25} and burst == 1, (len(wide), sorted({t % 60 for t in wide}), burst))
        kept = {i: eng.store().get(i, d) for i in INDEXES}
        bad = {i: differ(kept[i]["lines"], M.lines(i, d)) if kept[i] else "nothing" for i in INDEXES}
        check("TC-EMF-0214", "after 15:30 what both option chains said is kept for the days to come, also of the index that was not traded: the same as from the stored candles", not any(bad.values())
              and {k["src"] for k in kept.values()} == {EL.LIVE} and {i: k["expiry"] for i, k in kept.items()} == {i: M.expiry(i, d).isoformat() for i in INDEXES}, bad)
        check("TC-EMF-0215", "no alert, no fault in the log, and the day is over", ALERTS == [] and not [x for x in LOG if "[ERR]" in x] and eng.phase() == "DONE" and not eng.diag.get("faults"), (ALERTS, [x for x in LOG if "[ERR]" in x][:3], eng.phase()))


def history():
    print("the days before")
    asked = []

    def again(st, upto):
        asked.append((CLOCK.t, upto))
        return {"again": True, "fetched": {"got": {}, "why": "ConnectionError"}}
    wipe()
    _, eng, _ = build(FRI, history=again)
    run(eng, at(FRI, "07:50"), at(FRI, "09:45"))
    t = [hhmm(x) for x, _ in asked]
    check("TC-EMF-0216", f"days are missing: the history is asked for at 08:00 and again every ten minutes, never after 09:14 (it is work for this computer, and the morning put is looked at from 09:19 on): {t}",
          t[:2] == ["08:00", "08:10"] and len(t) == 8 and t[-1] == "09:10" and {u for _, u in asked} == {THU}, t)

    real = EN.chain_lines
    for name, spoil in (("a number that cannot be one", lambda x: np.where(np.arange(NB) == 100, 1e6, x)), ("nothing of the index", lambda x: np.full_like(x, np.nan))):
        wipe()
        _, eng, _ = build(FRI)
        run(eng, at(FRI, "09:04", 30), at(FRI, "09:07"))
        EN.chain_lines = lambda c, upto, first=None: spoil(real(c, upto, first)) if c.ix == "S" and upto == NB - 1 else real(c, upto, first)
        feed_day(eng, FRI)
        eng.next_m, eng.kept = NB, False
        eng._keep_lines(at(FRI, "15:31"))
        EN.chain_lines = real
        there = {i: eng.store().get(i, FRI) is not None for i in INDEXES}
        check("TC-EMF-0217", f"a day whose lines hold {name} is not kept: a kept day is never replaced from the licence server. The other index's day is", there == {"N": True, "S": False}
              and any("LINES" in x and "Sensex not kept" in x for x in LOG), (there, [x for x in LOG if "LINES" in x]))


def choice():
    print("which index the day is")
    lazy = lambda d: trading(d) and d not in (date(2026, 12, 30), THU)           # the exchange is shut on Wednesday and Thursday: Sensex's last session is Tuesday too
    got = []
    for d, kw in ((THU, {"sensex_expiry_on": False}), (TUE, {"open_on": lazy}), (FRI, {})):
        _, eng, _ = one_day(d, "09:16", **kw)
        got.append((eng.ix, eng.left, eng.why, str(eng.expiry)))
    check("TC-EMF-0218", "Sensex's contract ends today but the switch is off: NIFTY. Both contracts end today: NIFTY. Neither does: NIFTY, with the sessions left of its own contract",
          got == [("N", 3, None, "2027-01-05"), ("N", 0, None, "2026-12-29"), ("N", 2, None, "2027-01-05")] and codes() == [], (got, ALERTS))

    def dead():                                                # the broker has no candles of the Sensex index
        k = T.FakeKite()
        k.refuse[T.TOKEN["S"]] = 10 ** 6
        return k
    few = lambda ix, n: ix == "S" and 8 < n <= 14              # of the last 14 sessions of Sensex eight are stored
    for name, kw, said in (("the broker's list has no Sensex options", {"instruments": without("BFO")}, "not in the broker's list of contracts"),
                           ("the broker does not give the Sensex index", {"kite": dead}, "does not give its sessions"),
                           ("option prices of only 8 of the last 14 Sensex sessions are stored", {"store": lambda: new_store(THU, few)}, "of only 8 of its last 14 sessions")):
        wipe()
        kw = {k: v() if k in ("kite", "store") else v for k, v in kw.items()}
        mgr, eng, kite = build(THU, **kw)
        run(eng, at(THU, "09:04", 30), at(THU, "09:13", 30))
        early = (eng.ready, list(ALERTS))
        run(eng, at(THU, "09:13", 30), at(THU, "10:12"))
        r, a = rows(), list(ALERTS)
        check("TC-EMF-0219", f"Sensex's expiry day, but {name}: it is waited for until 09:14, then the day is a NIFTY day, said once in plain words; NIFTY's own signal is bought",
              early == (False, []) and eng.ix == "N" and [(x[0], x[2]) for x in a] == [("EMC_NIFTY_DAY", "warning")] and said in a[0][1] and "trades NIFTY today instead" in a[0][1]
              and eng.why.endswith("but the app cannot read Sensex") and [(x["trade_class"], T.KEY_OF[x["symbol"]][0]) for x in r] == [("trend", "N")], (early, eng.ix, eng.why, a, r, LOG[:4]))
    note = eng._day_note()
    mgr, eng, kite = one_day(THU, "10:20", "10:14", keep=True, store=new_store(THU))
    check("TC-EMF-0220", "the app is started again at 10:14, and Sensex can be read by now: the day stays the NIFTY day it was, with its reason and its open trade", note.get("index") == eng.ix == "N"
          and eng.why.endswith("cannot read Sensex") and mgr.pos is not None and mgr.pos.symbol == r[0]["symbol"] and len(rows()) == 1 and codes() == ["EMC_NIFTY_DAY"], (note, eng.ix, eng.why, rows(), ALERTS))

    wipe()
    listed = {"is": without("NFO")}
    mgr, eng, kite = build(FRI, instruments=lambda: listed["is"]())
    run(eng, at(FRI, "09:04", 30), at(FRI, "10:02"))
    a = list(ALERTS)
    before = (eng.phase(), eng.ready)
    listed["is"] = T.instruments
    run(eng, at(FRI, "10:02"), at(FRI, "10:12"))
    check("TC-EMF-0221", "a NIFTY day without NIFTY's contracts in the broker's list: nothing is bought, said once at 09:20; Sensex is not taken instead; when the list has them at 10:02 the day goes on and the signal of 10:09 is bought",
          before == ("BOOTING", False) and [(x[0], x[2]) for x in a] == [("NO_CHAIN", "error")] and "Ember buys nothing until it is there" in a[0][1] and eng.ix == "N" and closed(rows()) == [("trend", "10:10", None, None)], (before, a, rows(), eng.missed))

    # ── Sensex stops in the middle of its day ──
    wipe()
    mgr, eng, kite = build(THU)
    run(eng, at(THU, "09:04", 30), at(THU, "10:20"))
    kite.no_ix.add("S")
    run(eng, at(THU, "10:20"), at(THU, "10:30"))
    mid, a = (eng.phase(), rows()[0]["exit_reason"]), list(ALERTS)
    run(eng, at(THU, "10:30"), at(THU, "12:10"))
    r = rows()
    check("TC-EMF-0222", "the Sensex prices stop at 10:20 on its expiry day: said once, nothing new is bought that day (the signal of 11:54 is left), the open put is still watched on its own price and sold by its stop",
          mid == ("IN_POSITION", None) and [x[0] for x in a] == ["DAY_REFUSED"] and "still sold by its rules" in a[0][1] and closed(r) == [("morning", "09:20", "SL", "10:50")] and eng.phase() == "REFUSED"
          and eng.refused.startswith("DAY_REFUSED") and codes() == ["DAY_REFUSED"], (mid, a, closed(r), eng.phase(), eng.refused, codes()))
    mgr, eng, kite = one_day(THU, "12:20", "12:11", keep=True)
    check("TC-EMF-0223", "started again after that: still nothing new today, also not on NIFTY", eng.ix == "S" and eng.phase() == "REFUSED" and eng.refused == mgr.day_stats["refused"] and len(rows()) == 1 and codes() == ["DAY_REFUSED"],
          (eng.ix, eng.phase(), eng.refused, codes()))
    wipe()
    mgr, eng, kite = build(THU)
    run(eng, at(THU, "09:04", 30), at(THU, "09:40"))
    kite.ix_last = 24                                          # (the broker's index candles end with 09:39)
    run(eng, at(THU, "09:40"), at(THU, "09:50"))
    on_s = [(x[0], x[2]) for x in ALERTS]
    wipe()
    mgr, eng, kite = build(FRI)
    run(eng, at(FRI, "09:04", 30), at(FRI, "10:20"))
    kite.ix_last, kite.old[rows()[0]["symbol"]] = 64, (1.0, 5, 1.0)              # 10:19, and the held put falls to nothing
    run(eng, at(FRI, "10:20"), at(FRI, "10:30"))
    r, on_n = rows(), [(x[0], x[2]) for x in ALERTS]
    kite.ix_last = NB
    run(eng, at(FRI, "10:30"), at(FRI, "10:42"))
    check("TC-EMF-0224", "the index candles stop: the decisions wait and it is said once; on a Sensex day five minutes of that end the day for new trades, on a NIFTY day it goes on when they are back; the stop of an open option works all the time",
          on_s == [("SPOT_MISSING", "error"), ("DAY_REFUSED", "error")] and on_n == [("SPOT_MISSING", "error")] and [(x["exit_reason"], hhmm(x["exit_time"])) for x in r] == [("SL", "10:20")] and eng.refused is None
          and eng.read_m == 85, (on_s, on_n, r, eng.refused, eng.read_m))

    wipe()
    mgr, eng, kite = build(THU)
    run(eng, at(THU, "09:04", 30), at(THU, "09:10"))
    first = eng.ix
    eng.flat.update(sensex_expiry_on=False, lots=3)
    run(eng, at(THU, "09:10"), at(THU, "09:20"))
    second = (eng.ix, eng.size["lots"], eng.phase())
    eng.flat.update(sensex_expiry_on=True, trend_on=False)
    run(eng, at(THU, "09:20"), at(THU, "10:12"))
    r = rows()
    check("TC-EMF-0225", "Settings changed at 09:10 count for the day; the ways in and Sensex's switch changed at 09:20 count for the next one", first == "S" and second == ("N", 3, "WAITING") and eng.ix == "N"
          and [(x["trade_class"], x["qty"], x["lots"]) for x in r] == [("trend", 195, 3)], (first, second, eng.ix, r))
    wipe()
    mgr, eng, kite = build(FRI)
    run(eng, at(FRI, "09:04", 30), at(FRI, "10:05"))
    a = eng.size["lots"]
    eng.flat.update(lots=1, dte_lot_mult={"2": 3})
    run(eng, at(FRI, "10:05"), at(FRI, "10:12"))
    r1, b = rows(), eng.size
    mgr.close_by_hand()
    eng.flat.update(dte_lot_mult={"2": 0})
    run(eng, CLOCK.t, at(FRI, "10:16"))
    r2, c = rows(), (eng.phase(), str(eng.refused))
    eng.flat.update(dte_lot_mult={}, lots=2)
    run(eng, CLOCK.t, at(FRI, "10:21"))
    r3 = rows()
    check("TC-EMF-0247", "the lots and DTE x lots count from the next trade on, as the question before LIVE says: 10 lots are changed to 1 x 3 at 10:05, the buy at 10:10 has 3; then to 0: the signal of 10:14 is left; then to 2: the one of 10:19 is bought with 2",
          a == 10 and [(x["lots"], x["qty"]) for x in r1] == [(3, 195)] and b == {"lots": 3, "lot": 65, "tag": "scaled"} and len(r2) == 1 and c[0] == "REFUSED" and c[1].startswith("DTE_SKIP") and [(hhmm(x["entry_time"]), x["lots"]) for x in r3] == [("10:10", 3), ("10:20", 2)]
          and eng.refused is None, (a, r1, b, r2, c, r3))


def ways():
    print("every way in, and every reason to sell")
    for d, until, lim, part, want in (
            (TUE, "10:35", dict(quiet_in=.6, quiet_out=.4), "pause", [("pause", "10:18", "READING", "10:31")]),
            (FRI, "11:25", dict(quiet_in=1.0, quiet_out=.9), "pause", [("pause", "10:56", "INDEX_SL", "11:21")]),
            (THU, "10:06", dict(quiet_in=1.0, quiet_out=.9, index_stop=.05), "pause", [("pause", "09:56", "INDEX_SL", "10:03")]),
            (TUE, "12:28", dict(target_pct=10.0), "turn", [("turn", "12:21", "TP", "12:26")]),
            (TUE, "15:03", {}, "turn", [("turn", "12:21", "EOD", "15:01")]),
            (TUE, "10:50", {}, "trap", [("trap", "09:35", "INDEX_TP", "10:47")]),
            (TUE, "09:42", dict(TRAP_LOSS=.02), "trap", [("trap", "09:35", "INDEX_SL", "09:38")]),
            (TUE, "09:55", dict(TRAP_HOLD=15), "trap", [("trap", "09:35", "TIME", "09:51")]),
            (THU, "09:36", dict(target_pct=8.0), "morning", [("morning", "09:20", "TP", "09:34")]),
            (TUE, "09:32", dict(stop_pct=4.0), "morning", [("morning", "09:20", "SL", "09:29")])):
        with limits(**lim):
            cfg = dict(core.FLAT_DEFAULTS, **only(part))
            mgr, eng, kite = one_day(d, until, **only(part))
            r = rows()
            check("TC-EMF-0226", f"{EN.SAY[eng.ix]}, {way(part, SIDES.index(r[0]['side'])) if r else part}: {closed(r)}, as the rules want it, at the price of that moment", closed(r) == want
                  and as_trades(d, r) == wanted(eng.ix, d, r, cfg) and [exit_wrong(kite, eng.ix, d, x, cfg) for x in r] == [None] and codes() == [] and mgr.day_stats["exits"] == {want[0][2]: 1}, (closed(r), codes()))

    print("the book of the day, and its size")
    with limits(index_stop=.04):
        mgr, eng, kite = one_day(THU, "12:10", **only("trend"))
        r = rows()
        said = [t for _, t in eng.live.seen]
        check("TC-EMF-0227", "two losing trades end the day: the signals that still come are seen and left, and the panel says that nothing new is bought", closed(r) == [("trend", "10:05", "INDEX_SL", "10:08"), ("trend", "10:10", "INDEX_SL", "10:15")]
              and all(mgr.net_of(x["entry_price"], x["exit_price"], x["qty"], x["symbol"]) < 0 for x in r) and eng.live.book.losing == {"trend": 2} and eng.phase() == "NO_NEW_ENTRIES"
              and "Trend, a put: signal after two losing trades, nothing more today" in said and max(s["m"] for s in eng.live.signals) == mm("12:04"), (closed(r), eng.live.book.losing, eng.phase(), said[-4:]))
        mgr, eng, kite = one_day(THU, "12:20", "12:12", keep=True, **only("trend"))
        check("TC-EMF-0228", "started again after two losing trades: the day stays over", len(rows()) == 2 and eng.live.book.done and eng.live.book.losing == {"trend": 2} and eng.phase() == "NO_NEW_ENTRIES" and mgr.day_stats["entries"] == 2,
              (eng.live.book.__dict__, eng.phase(), mgr.day_stats))
    for d, mult, lots in ((FRI, {"2": 2}, 20), (THU, {"0": 2, "2": 0}, 20), (FRI, {"0": 2}, 10)):
        mgr, eng, kite = one_day(d, "10:12", dte_lot_mult=mult)
        r = rows()
        check("TC-EMF-0229", f"DTE x lots {mult} on a day with {eng.left} sessions left to the end of the contract traded today: {lots} lots", eng.size["lots"] == lots and eng.size["tag"] == ("base" if lots == 10 else "scaled")
              and [(x["lots"], x["qty"]) for x in r] == [(lots, lots * T.LOT[eng.ix])], (eng.size, r))
    mgr, eng, kite = one_day(FRI, "15:31", dte_lot_mult={"2": 0})
    check("TC-EMF-0230", "DTE x lots 0 for this day: no trades, said once as information, the panel knows it as planned; what the option chains said is kept all the same", rows() == [] and eng.phase() == "REFUSED"
          and eng.refused.startswith("DTE_SKIP") and [(a[0], a[2]) for a in ALERTS] == [("DTE_SKIP", "info")] and all(eng.store().get(i, FRI) for i in INDEXES), (rows(), eng.phase(), eng.refused, ALERTS))
    mgr, eng, kite = one_day(FRI, "10:12", lot_size_n=130, lots=2)
    check("TC-EMF-0231", "units a lot set in Settings count instead of the contract's own when they are a multiple of it", [(x["lots"], x["lot_size"], x["qty"]) for x in rows()] == [(2, 130, 260)], rows())


def late():
    print("late, or without the days before")
    wipe()
    mgr, eng, kite = build(FRI)
    kite.no_quote = at(FRI, "10:10"), at(FRI, "10:10", 40)
    run(eng, at(FRI, "09:04", 30), at(FRI, "10:16"))
    r = rows()
    check("TC-EMF-0246", "Kite gives no option prices for one minute: that minute has no reading, so no signal either; the next signal, at 10:14, is bought", closed(r) == [("trend", "10:15", None, None)] and eng.missed == 1 and codes() == []
          and not np.isfinite(eng.live.quiet[mm("10:09")]) and np.isfinite(eng.live.quiet[mm("10:10")]) and hm(eng.live.signals[0]["m"]) == "10:14", (closed(r), eng.missed, eng.live.signals, ALERTS))
    wipe()
    mgr, eng, kite = build(FRI)
    kite.no_hist = at(FRI, "10:10"), at(FRI, "10:11", 2)
    run(eng, at(FRI, "09:04", 30), at(FRI, "10:16"))
    r = rows()
    check("TC-EMF-0232", "the index candle of 10:09 comes over a minute late: its signal is not bought any more, said once; the next signal, at 10:14, is bought", closed(r) == [("trend", "10:15", None, None)]
          and hhmm(r[0]["candle_ts"]) == "10:14" and [a[0] for a in ALERTS if a[2] != "info"] == ["LATE_DECISION"] and "not bought" in ALERTS[0][1] and any("seen too late" in t for _, t in eng.live.seen), (closed(r), ALERTS, eng.live.seen))
    few = lambda ix, n: ix == "N" and 8 < n <= 14

    def comes(eng, st):
        for n in range(9, 15):
            x = M.days[M.days.index(FRI) - n]
            st.put("N", x, M.lines("N", x), expiry=M.expiry("N", x).isoformat(), src=EL.LIVE)
        eng._hist_new = True                                   # (the reading of the morning is through)
    st = new_store(FRI, few)
    mgr, eng, kite = one_day(FRI, "10:30", store=st)
    a = list(ALERTS)
    before = (eng.phase(), rows())
    comes(eng, st)
    run(eng, at(FRI, "10:30"), at(FRI, "11:21"))
    check("TC-EMF-0233", "the option prices of only 8 of the last 14 sessions are stored: no new trades, said once at 09:20; when the others are there the next signal is bought", before == ("REFUSED", [])
          and [(x[0], x[2]) for x in a] == [("EMC_NO_HISTORY", "error")] and "of only 8 of its last 14 sessions" in a[0][1] and "Ember needs 9" in a[0][1]
          and eng.refused is None and closed(rows()) == [("trend", "11:20", None, None)] and codes() == ["EMC_NO_HISTORY"], (before, a, closed(rows()), eng.refused))
    mgr, eng, kite = one_day(FRI, "10:12", store=new_store(FRI, lambda ix, n: ix == "N" and 9 < n <= 14))
    check("TC-EMF-0234", "with 9 of the last 14 it trades", closed(rows()) == [("trend", "10:10", None, None)] and codes() == [], (closed(rows()), ALERTS))
    st = new_store(FRI, few)
    mgr, eng, kite = one_day(FRI, "10:20", store=st)
    eng.flat.update(dte_lot_mult={"2": 0})
    run(eng, at(FRI, "10:20"), at(FRI, "10:30"))
    comes(eng, st)
    run(eng, at(FRI, "10:30"), at(FRI, "11:21"))
    a = (rows(), str(eng.refused), codes())
    mgr, eng, kite = one_day(FRI, "10:09", dte_lot_mult={"2": 1})
    real = kite.quote

    def turned(keys):                                          # Settings are saved in the second in which the option's price is asked for
        if CLOCK.t >= at(FRI, "10:10") and len(keys) == 1:
            eng.flat.update(dte_lot_mult={"2": 0})
        return real(keys)
    kite.quote = turned
    run(eng, at(FRI, "10:09"), at(FRI, "10:16"))
    check("TC-EMF-0248", "0 lots for this day are 0 lots: nothing is bought when the days before come in later, nor when Settings say 0 only in the seconds of the buy", a[0] == [] and a[1].startswith("DTE_SKIP") and a[2] == ["EMC_NO_HISTORY", "DTE_SKIP"]
          and rows() == [] and str(eng.refused).startswith("DTE_SKIP"), (a, rows(), eng.refused, ALERTS))


def restarts():
    print("the app is started again in the middle of the day")
    if not FULL:
        for d in (THU, FRI):
            _, e, _ = one_day(d)
            FULL[d] = (rows(), e)
    whole_r = FULL[FRI][0]
    mgr, eng, kite = one_day(FRI, "10:40")
    old = dict(sl=mgr.pos.sl, sig=mgr.pos.sig_ts, lv=eng.live.levels())
    mgr, eng, kite = one_day(FRI, "10:44", "10:41", keep=True)
    p, lv = mgr.pos, eng.live.levels()
    took = (p.leg, p.sig_ts, p.symbol, lv["index_in"], lv["index_stop"], eng._out_by(p), eng.live.book.count, eng.phase())
    dark = np.isfinite(eng.live.quiet[:mm("10:42")]).any()
    run(eng, at(FRI, "10:44"), at(FRI, "11:30"))
    r = rows()
    check("TC-EMF-0235", "with a trade open: it is taken up with its way in, its signal minute, its stop and its levels of the index, and sold at the minute at which it would have been sold anyhow; one row, nothing bought twice",
          abs(p.sl - old["sl"]) < .006 and took == ("trend", old["sig"], whole_r[0]["symbol"], old["lv"]["index_in"], old["lv"]["index_stop"], mm("15:01"), {("trend", 1): 1}, "IN_POSITION") and closed(r) == closed(whole_r) and codes() == [], (took, old, closed(r), codes()))
    q = [(round(float(a), 6), round(float(b), 6)) for a, b in zip(eng.live.quiet, FULL[FRI][1].live.quiet)]
    first = next((m for m in range(NB) if np.isfinite(eng.live.quiet[m]) and np.isfinite(eng.live.loud[m])), 999)
    wrong = [hm(m) for m in range(first, mm("11:29")) if q[m][0] != q[m][1] or abs(eng.live.loud[m] - FULL[FRI][1].live.loud[m]) > 1e-9]
    check("TC-EMF-0236", f"until the candles of the morning are read there is no reading; then every minute has the reading of a day without a restart (the first one: {hm(first)})", not dark and first < mm("10:00") and wrong == [], (dark, hm(first), wrong[:9]))

    mgr, eng, kite = one_day(THU, "12:20", "11:30")
    check("TC-EMF-0237", "started at 11:30 for the first time: the signals of the morning are past and not bought, those from now on are, with the strike the rules want", as_trades(THU, rows()) == as_trades(THU, FULL[THU][0])[1:] and codes() == []
          and eng.ix == "S" and mgr.day_stats["entries"] == 1, (as_trades(THU, rows()), as_trades(THU, FULL[THU][0]), ALERTS))
    mgr, eng, kite = one_day(THU, "15:31", "10:55")
    n = len(rows())
    one_day(THU, "11:20")
    mgr, eng, kite = one_day(THU, "15:02", "11:22", keep=True)
    check("TC-EMF-0238", "started again after the first trade, which lost: its loss counts, and the day goes on with the trade it would have made anyhow", closed(rows()) == closed(FULL[THU][0]) and eng.live.book.losing == {"morning": 1}
          and eng.live.book.count == {("morning", 1): 1, ("trend", 1): 1}, (n, closed(rows()), eng.live.book.__dict__))

    with limits(stop_pct=6.0):
        mgr, eng, kite = one_day(FRI, "10:12", **only("trend"))
        r0 = rows()[0]
        _, _, L, _, _ = kite._bar(r0["symbol"], FRI)[:5]
        gone = next(m for m in range(mm("10:12"), NB) if kite._bar(r0["symbol"], FRI)[2][m] <= r0["sl_price"])
        mgr, eng, kite = one_day(FRI, hm(gone + 4), hm(gone + 2), keep=True, **only("trend"))
        r = rows()
        check("TC-EMF-0239", f"the option went through its stop at {hm(gone)} while the app was closed: it is sold as soon as the app is up, and that it was late is said", [(x["exit_reason"], hhmm(x["exit_time"])) for x in r] == [("SL", hm(gone + 2))]
              and codes() == ["LATE_EXIT"] and hm(gone) in ALERTS[0][1], (r, ALERTS, hm(gone)))
    mgr, eng, kite = one_day(FRI, "10:40")
    mgr, eng, kite = one_day(FRI, "15:10", "15:05", keep=True)
    r = rows()
    check("TC-EMF-0240", "the app was closed from 10:40 to 15:05 with a trade open: sold at once, for the reason and the minute it was due", [(x["exit_reason"], hhmm(x["exit_time"])) for x in r] == [("XOVER", "15:05")] and codes() == ["LATE_EXIT"]
          and "11:2" in ALERTS[0][1], (r, ALERTS))
    mgr, eng, kite = one_day(THU, "09:40")
    mgr, eng, kite = one_day(FRI, "10:12", keep=True)
    r = rows()
    check("TC-EMF-0241", "a paper trade of yesterday the app was closed through is closed as STALE at its buying price, said, and today goes on", (r[0]["exit_reason"], r[0]["exit_price"]) == ("STALE", r[0]["entry_price"]) and codes() == ["STALE_ROW"]
          and [x["trade_class"] for x in r[1:]] == ["trend"] and eng.live.book.count == {("trend", 1): 1}, (r, ALERTS))


def modes():
    print("OFF, PAPER, and closing by hand")
    wipe()
    mgr, eng, kite = build(FRI, trade_execution_mode="OFF")
    run(eng, at(FRI, "09:04", 30), at(FRI, "10:20"))
    asked, r0, ph = len(kite.asked), rows(), eng.phase()
    eng.flat["trade_execution_mode"] = "PAPER"
    run(eng, at(FRI, "10:20"), at(FRI, "11:30"))
    r = rows()
    ref = [m for m, v in sorted(whole_day(M, "N", FRI, core.FLAT_DEFAULTS)[4].items())]
    check("TC-EMF-0242", f"OFF: nothing is asked of Kite and nothing is bought; set to PAPER at 10:20 the morning's candles are read and the next signal is bought ({closed(r)}; signals at {[hm(m) for m in ref]})", asked == 0 and r0 == [] and ph == "WAITING"
          and len(r) >= 1 and all((x["candle_ts"] - day0(FRI)) // 60 - 555 in ref for x in r) and codes() == [], (asked, r0, ph, closed(r), ALERTS))
    wipe()
    mgr, eng, kite = build(FRI)
    run(eng, at(FRI, "09:04", 30), at(FRI, "10:30"))
    eng.flat["trade_execution_mode"] = "OFF"
    run(eng, at(FRI, "10:30"), at(FRI, "11:30"))
    r = rows()
    check("TC-EMF-0243", "set to OFF with a trade open: nothing new is bought, the open one is still sold at the minute the rules say", closed(r) == [("trend", "10:10", "XOVER", "11:25")], closed(r))
    wipe()
    mgr, eng, kite = build(FRI)
    run(eng, at(FRI, "09:04", 30), at(FRI, "10:12"))
    n = mgr.close_by_hand()
    px = kite.price(rows()[0]["symbol"], CLOCK.t)[0]
    run(eng, at(FRI, "10:12"), at(FRI, "10:14", 50))
    mid = (eng.live.hold, eng.live.book.open, eng.phase(), eng.live.book.sold_m)
    run(eng, at(FRI, "10:14", 50), at(FRI, "10:16"))
    r = rows()
    check("TC-EMF-0244", "closed by hand from the panel: sold at the price of the last seconds, the day goes on and the next signal is bought", n == 1 and r[0]["exit_reason"] == "MANUAL" and abs(r[0]["exit_price"] - px) < 3
          and mid == (None, False, "WAITING", mm("10:12")) and closed(r)[1:] == [("trend", "10:15", None, None)] and mgr.close_by_hand() == 1 and mgr.close_by_hand() == 0, (n, r, mid))
    wipe()
    mgr, eng, kite = build(FRI)
    ph = {}
    for a, b in (("09:04", "09:04"), ("09:05", "09:05"), ("09:16", "09:16"), ("10:11", "10:11"), ("13:01", "13:01"), ("15:02", "15:02")):
        run(eng, at(FRI, a, 0) if a == "09:04" else CLOCK.t, at(FRI, b, 10))
        ph[a] = eng.phase()
    check("TC-EMF-0245", "what the panel says over the day: before 09:05 PRE_OPEN, then WAITING, IN_POSITION with a trade, NO_NEW_ENTRIES from 13:01 on, DONE from 15:02 on", ph == {"09:04": "PRE_OPEN", "09:05": "WAITING", "09:16": "WAITING",
          "10:11": "IN_POSITION", "13:01": "NO_NEW_ENTRIES", "15:02": "DONE"}, ph)


def awkward():
    print("a computer that slept, a late start, an update in the day, an answer that stands still")
    got = []
    for fails, name in ((1, "one"), (10 ** 6, "all")):
        wipe()
        mgr, eng, kite = build(THU, **only("pause", "trend"))
        run(eng, at(THU, "09:04", 30), at(THU, "09:50"))
        kite.refuse[T.TOKEN["S"]] = fails                      # (asleep for half an hour; then the first call, or every one, is refused)
        run(eng, at(THU, "10:20"), at(THU, "10:23") if fails == 1 else at(THU, "10:30"))
        got.append((eng.refused, [(x[0], x[2]) for x in ALERTS]))
        if fails == 1:
            run(eng, at(THU, "10:23"), at(THU, "11:57"))
            got.append(closed(rows()))
    check("TC-EMF-0284", "Sensex's day, the computer slept from 09:50 to 10:20: one candle call that is refused on waking is no outage, nothing is said and the signal of 11:54 is bought; five minutes of refusals from then on are, and end the day",
          got[0] == (None, []) and got[1] == [("trend", "11:55", None, None)] and str(got[2][0]).startswith("DAY_REFUSED") and got[2][1] == [("SPOT_MISSING", "error"), ("DAY_REFUSED", "error")], got)

    def server(st, d, first):
        """A computer without days of its own: the licence server does not answer before `first`, then it has them all."""
        full, asked = new_store(d), []

        def fetch(store, upto):
            asked.append(hhmm(CLOCK.t))
            if CLOCK.t < first:
                return {"again": True, "fetched": {"got": {}, "why": "ConnectionError"}}
            for ix in INDEXES:
                for x in full.days(ix):
                    store.put(ix, x, M.lines(ix, x), expiry=M.expiry(ix, x).isoformat(), src=EL.LIVE)
            return {"fetched": {"got": {"N": full.days("N")}, "why": None}}
        return fetch, asked
    got = []
    for d, until in ((FRI, "10:12"), (THU, "11:57")):
        wipe()
        st = new_store(d, lambda ix, n: True)
        fetch, asked = server(st, d, at(d, "09:25"))
        mgr, eng, kite = build(d, store=st, history=fetch)
        run(eng, at(d, "09:05"), at(d, "09:24"))
        before = (eng.ix, eng.phase())
        run(eng, at(d, "09:24"), at(d, until))
        got.append((asked, before, eng.ix, eng.refused, closed(rows()), codes()))
    check("TC-EMF-0285", "a computer without option days of its own, started at 09:05 while the licence server does not answer: it goes on asking every ten minutes, and when the days come at 09:25 Ember trades",
          got[0] == (["09:05", "09:15", "09:25"], ("N", "REFUSED"), "N", None, [("trend", "10:10", None, None)], ["EMC_NO_HISTORY"]), got[0])
    check("TC-EMF-0286", "the same on Sensex's day, where NIFTY's days are missing too: it stays Sensex's day, and Sensex is traded when the days come",
          got[1][:4] == (["09:05", "09:15", "09:25"], ("S", "REFUSED"), "S", None) and got[1][4] == [("trend", "10:05", "XOVER", "10:20"), ("trend", "11:55", None, None)] and got[1][5] == ["EMC_NO_HISTORY"], got[1])
    wipe()
    st = new_store(FRI, lambda ix, n: True)
    fetch, asked = server(st, FRI, at(FRI, "15:00"))
    mgr, eng, kite = build(FRI, store=st, history=fetch)
    run(eng, at(FRI, "12:30"), at(FRI, "13:31"))
    check("TC-EMF-0287", "after 13:00, when nothing is bought any more, it is not asked for again", asked and asked[-1] < "13:00" and eng.refused.startswith("EMC_NO_HISTORY"), (asked, eng.refused))

    wipe()
    mgr, eng, kite = build(THU)
    kite.refuse[T.TOKEN["S"]] = 1
    run(eng, at(THU, "09:14", 20), at(THU, "09:21"))
    check("TC-EMF-0288", "started within the minute 09:14 on Sensex's day, and one candle call of Sensex is refused: it is asked again as on any late start, the day is Sensex's and the morning put is bought", eng.ix == "S" and codes() == []
          and closed(rows()) == [("morning", "09:20", None, None)], (eng.ix, eng.why, ALERTS, rows()))

    wipe()
    mgr, eng, kite = build(THU)
    K = strike("N", THU, 10, 1)[0]
    row = {"symbol": M.sym("N", THU, K, 1), "token": T.TOK[M.sym("N", THU, K, 1)], "side": "PE", "leg": "turn", "ltp": 100.0, "sig_ts": at(THU, "09:31"), "stop_frac": .3, "target_frac": None, "lot": 65, "note": "x"}
    CLOCK.t = at(THU, "09:32")
    mgr.open_trade(**row)
    mgr, eng, kite = build(THU)
    run(eng, at(THU, "09:40"), at(THU, "09:44"))
    check("TC-EMF-0289", "Sensex's day, no note of the day, but a NIFTY option bought today is open (an update in the middle of the day): the day is NIFTY's, and the option is watched against NIFTY", eng.ix == "N" and eng.live.hold is not None
          and eng._day_note().get("index") == "N" and abs(eng.live.levels()["index_in"] - float(M.ix[("N", THU)][16, 3])) < .01, (eng.ix, eng.live and eng.live.hold, eng._day_note(), ALERTS))

    got = []
    for n, lots in ((70, 2), (130, 1)):
        mgr, eng, kite = one_day(FRI, "10:12", lots=lots, lot_size_n=n)
        got.append(([(x["lots"], x["lot_size"], x["qty"]) for x in rows()], eng.size["lot"], [(x[0], x[2]) for x in ALERTS], " ".join(x[1] for x in ALERTS)))
    check("TC-EMF-0290", "units a lot in Settings that no order can have (70; a contract has 65): the contract's own are used, said once, on paper as with real orders; 130 is two contracts and counts", got[0][:3] == ([(2, 65, 130)], 65, [("EMC_LOT_SIZE", "warning")])
          and "70" in got[0][3] and "65" in got[0][3] and got[1][:3] == ([(1, 130, 130)], 130, []), got)

    wipe()
    mgr, eng, kite = build(FRI, **only("pause", "trend"))
    run(eng, at(FRI, "09:04", 30), at(FRI, "09:50"))
    real, kept = kite.quote, {}

    def still(names):                                          # Kite answers, but with what it said at 09:50
        now = real(names)
        for k, v in now.items():
            kept.setdefault(k, v)
        return {k: kept[k] for k in now if k in kept}
    kite.quote = still
    run(eng, at(FRI, "09:50"), at(FRI, "10:12"))
    a = (eng.read_m, bool(np.isfinite(eng.live.quiet[eng.read_m])), eng.waits_for(), [(x[0], x[2]) for x in ALERTS], rows())
    kite.quote = real
    run(eng, at(FRI, "10:12"), at(FRI, "11:25"))
    check("TC-EMF-0291", "Kite goes on answering, but its option prices stand still (no option of the chain has a unit more than a minute before): that is no answer. There is no reading, it is said after five minutes, nothing is bought on it, and it goes on when they move",
          a[0] == 55 and a[1] is False and "no option prices of NIFTY since 09:5" in a[2] and a[3] == [("SPOT_MISSING", "error")] and a[4] == [] and closed(rows()) == [("trend", "10:15", None, None)], (a, closed(rows()), ALERTS))

    got = []
    for d, nap, back, until in ((THU, "10:05", "10:20", "11:57"), (THU, "09:55", "10:01", "11:57"), (FRI, "09:55", "10:02", "10:12")):
        wipe()
        mgr, eng, kite = build(d, **only("pause", "trend"))
        run(eng, at(d, "09:04", 30), at(d, "09:50", 30))                 # asleep from here on, but for these twenty seconds without a network; then it stays awake
        for t0, t1, gone in ((at(d, nap, 10), at(d, nap, 30), 20), (at(d, back, 10), at(d, until), 6)):
            kite.no_quote = kite.no_hist = (t0, t0 + gone)
            run(eng, t0, t1)
        got.append((eng.refused, codes(), closed(rows())))
    check("TC-EMF-0303", "the computer wakes for twenty seconds without a network, sleeps on, and wakes for good: the minutes nobody looked are no outage. Nothing is said, Sensex's day goes on and its signals are bought",
          [g[:2] for g in got] == [(None, [])] * 3 and got[0][2][-1] == got[1][2][-1] == ("trend", "11:55", None, None), got)

    got = []
    for d, a0, a1, until in ((FRI, "10:10", "10:11", "10:12"), (THU, "10:53", "10:59", "11:57")):
        wipe()
        mgr, eng, kite = build(d, **only("pause", "trend"))
        real, t0, t1 = kite.quote, at(d, a0), at(d, a1)

        def quote(names, real=real, t0=t0, t1=t1, kite=kite, own="N" if d == FRI else "S"):
            out = real(names)
            if t0 <= CLOCK.t < t1 and int(CLOCK.t) % 60 < 5:             # in the first seconds of these minutes today's own options are missing in the answer, the other index's are there
                out = {n: v for n, v in out.items() if T.KEY_OF.get(n.split(":", 1)[1], ("",))[0] != own}
            return out
        kite.quote = quote
        run(eng, at(d, "09:04", 30), at(d, until))
        got.append((eng.refused, codes(), eng.missed, closed(rows())))
    check("TC-EMF-0304", "today's own options are missing in the first answer of a minute while the other index's are there: they are asked for again within its 15 seconds as when both are missing; no minute is lost and no day is given up",
          got == [(None, [], 0, [("trend", "10:10", None, None)]), (None, [], 0, [("trend", "10:05", "XOVER", "10:20"), ("trend", "11:55", None, None)])], got)

    wipe()
    st, full = new_store(THU, lambda ix, n: True), new_store(THU)
    mgr, eng, kite = build(THU, store=st)
    real = eng._job
    eng._job = lambda fn, name: None if name == "emc_v1_history" else real(fn, name)      # the very first start: NIFTY's days are worked out after one minute, Sensex's after three and a half

    def put(ix):
        for x in full.days(ix):
            st.put(ix, x, M.lines(ix, x), expiry=M.expiry(ix, x).isoformat(), src=EL.HISTORY, sig="t")
    run(eng, at(THU, "09:12"), at(THU, "09:13"))
    put("N")
    run(eng, at(THU, "09:13"), at(THU, "09:15", 30))
    put("S")
    eng._hist_busy, eng._hist_new = False, True
    run(eng, at(THU, "09:15", 30), at(THU, "09:21"))
    check("TC-EMF-0305", "the very first start, at 09:12 on Sensex's day, and its days are still being worked out at 09:15: that is waited for, the day is Sensex's and the morning put is bought",
          (eng.ix, codes(), closed(rows())) == ("S", [], [("morning", "09:20", None, None)]), (eng.ix, eng.why, ALERTS, rows()))


def feed_day(eng, d):
    """The whole day's answers and candles into the engine's chains in one go."""
    for ix, c in eng.chains.items():
        answers(M, ix, d, range(NB), c)
        for m in range(NB):
            eng.live.add(ix, m, M.ix[(ix, d)][m])


def main():
    for part in (whole_days, history, choice, ways, late, restarts, modes, awkward):
        part()
    print("\n" + ("ALL PASS" if not FAILS else f"{len(FAILS)} FAILED: {', '.join(FAILS)}"))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
