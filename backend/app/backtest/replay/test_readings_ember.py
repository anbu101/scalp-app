#!/usr/bin/env python3
# backend/app/backtest/replay/test_readings_ember.py — ── EMBER_F_20270101 ── (TD-438) TC-EMF-0609…0625
#
# Entry readiness and exit pressure of EMC_V1 "Ember", Edition F, on the Dashboard: what engine_readings.py says of the five ways in and of an
# open trade, held against ember_core's own signals and sales on the made-up market of test_ember_live.py, and read from the real engine on
# NIFTY's and on Sensex's expiry day. Reading changes nothing. Throw-away HOME, no network, no broker.
#   python3 backend/app/backtest/replay/test_readings_ember.py
import copy
import json
import os
import statistics
import sys
import threading
import time
import types

import numpy as np

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..")))
from app.engine.emc import test_ember_engine as T                                # noqa: E402  (a throw-away HOME, the market, the fake Kite)
from app.engine.emc import ember_core as core                                    # noqa: E402
from app.engine.emc import ember_live as EV                                      # noqa: E402
from app.engine.emc.ember_core import NB, hm                                     # noqa: E402
from app.backtest.replay import engine_readings as ER                            # noqa: E402
from app.backtest.replay.readings_check import digest, is_dark, is_exit, leg_of, read   # noqa: E402
import app.marketdata.ltp_store as LS                                            # noqa: E402

SID, CLOCK, M, at = "EMC_V1", T.CLOCK, T.M, T.at
TUE, THU, FRI = M.live                                                           # NIFTY's expiry day, Sensex's expiry day, two sessions before NIFTY's next one
CFG, LAST = dict(core.FLAT_DEFAULTS), core.mm(core.FLAT_DEFAULTS["last_signal"])
NAME = {"N": "NIFTY", "S": "Sensex"}
LS.time = types.SimpleNamespace(time=lambda: float(CLOCK.t))                     # prices are dated by the simulated clock
FAILS = []


def check(tc, name, ok, note=""):
    print(f"  {'ok  ' if ok else 'FAIL'} {tc} {name}" + (f"  — {str(note)[:1500]}" if note and not ok else ""), flush=True)
    if not ok:
        FAILS.append(tc)


def a_day(ix, d, left=0):
    """One stored day of the market as the rules see it, as if its contract ended in `left` sessions."""
    avg = core.Averages()
    for x in M.prior(ix, d):
        avg.close(x[:, 3])
    day, t, u = core.Day(M.ix[(ix, d)], M.prior(ix, d), left, avg), core.Session(M.lines(ix, d)), core.Usual(M.past(ix, d))
    return day, u.quiet(t), u.loud(t), t.share


def met(alts):
    return [k for k, conds in alts.items() if all(c["ok"] for c in conds)]


def against_the_rules():
    """Every minute of 20 days of both indexes: are a way's conditions all in place exactly when ember_core gives its signal?"""
    n, wrong = {p: [0, 0] for p in core.PARTS}, []
    for ix in core.INDEXES:
        for d in M.days[15:]:
            day, q, l, s = a_day(ix, d)
            E = core.signals(day, q, l, s, CFG)
            sprung, traps = {}, set(core._traps(day, LAST))
            ask = lambda m, part, side: met(ER.ember_conds(core, NAME[ix], day, q, l, s, m, CFG, part, side))       # noqa: B023
            for side in (0, 1):
                for part, minutes in (("pause", range(core.PLACE_BACK, LAST + 1)), ("trend", range(core.TREND_FROM + 4, LAST + 1, 5))):
                    for m in minutes:
                        if not np.isfinite(q[m]) or not np.isfinite(l[m]):
                            continue
                        its, mine = (part, side) in E.get(m, []), bool(ask(m, part, side))
                        n[part][its] += 1
                        if its != mine:
                            wrong.append((ix, str(d), hm(m), part, side, its))
                first = next((m for m in range(core.TURN_FROM, core.TURN_UNTIL + 1) if ask(m, "turn", side)), None)
                its = next((m for m in sorted(E) if ("turn", side) in E[m]), None)
                n["turn"][its is not None] += 1
                if first != its:
                    wrong.append((ix, str(d), "turn", side, its, first))
            for m in range(LAST + 1):
                for k, conds in ER.ember_conds(core, NAME[ix], day, q, l, s, m, CFG, "trap", 1).items():
                    ends = {"gap": True, "level": m >= 8 and (m - 8) % 3 == 0, "r1": 14 <= m <= 195 and m % 5 == 4}[k]
                    if ends and k not in sprung and all(c["ok"] for c in conds[:-1]):
                        sprung[k] = m if k != "gap" or 5 <= m <= 135 else None          # (a gap that is bought back at another hour is none)
                        if sprung[k] is not None and conds[-1]["ok"] != (("trap", 1) in E.get(m, [])):
                            wrong.append((ix, str(d), "trap", k, hm(m)))
            n["trap"][1] += len(traps)
            n["trap"][0] += LAST + 1 - len(traps)
            if set(sprung.values()) - {None} != traps:
                wrong.append((ix, str(d), "traps", sorted(traps), sprung))
            early = next((m for m in core.MORNING_AT if ask(m, "morning", 1)), None) if ER.calm_before(core, day) else None
            its = next((m for m in sorted(E) if ("morning", 1) in E[m]), None)
            n["morning"][its is not None] += 1
            if early != its:
                wrong.append((ix, str(d), "morning", its, early))
    return n, wrong


def sales_against_the_rules():
    """An option bought in every way at some minutes of three days: does the bar say "due" exactly when ember_core sells it by the index, the reading or the averages?"""
    n, wrong, word = {}, [], {}
    for ix, d in (("N", TUE), ("S", THU), ("N", FRI)):
        day, q, l, s = a_day(ix, d)
        live = EV.EmberDay(ix, CFG, M.prior(ix, d), 0)
        for m in range(NB):
            live.add(ix, m, M.ix[(ix, d)][m])
        for part in core.PARTS if ix == "N" else core.SENSEX_PARTS:
            for side in (1,) if part in ("trap", "morning") else (0, 1):
                for sig in (60, 120, 190):
                    live.hold = None
                    live.book.open = False
                    live.bought(part, side, sig, 100.0, sig + 1)
                    pos = types.SimpleNamespace(leg=part, side="PE" if side else "CE", carried=False)
                    for m in range(sig + 1, NB):
                        rows = {k: v for k, v in enumerate(M.ix[(ix, d)][:m + 1])}
                        live.rows[ix], live.d = rows, day
                        live.quiet, live.loud = np.where(np.arange(NB) <= m, q, np.nan), np.where(np.arange(NB) <= m, l, np.nan)
                        eng = types.SimpleNamespace(live=live, next_m=m + 1, read_m=m, waits_for=lambda: "x")
                        why = core.leaves(part, side, day, q, sig, sig + 1, m, CFG)
                        if part == "pause" and not np.isfinite(q[m]):
                            break
                        lines, gone, spot, near, say = ER._ember_lines(eng, live, pos)
                        its, mine = why in ("INDEX_SL", "READING", "XOVER"), any(i["ok"] is False for i in lines)
                        n.setdefault(part, [0, 0])[its] += 1
                        if its != mine or gone or spot != float(M.ix[(ix, d)][m, 3]):
                            wrong.append((ix, str(d), part, side, hm(sig), hm(m), why, lines, gone))
                        word.setdefault(part, (lines, say))
                        if why:
                            break
    return n, wrong, word


def result(mgr, eng, kite):
    strip = lambda s: {k: v for k, v in s.items() if k != "paper_trade_id"}      # noqa: E731
    return {"rows": [strip(r) for r in T.rows()], "alerts": list(T.ALERTS), "asked": list(kite.asked), "candles": list(kite.hist_calls), "seen": list(eng.live.seen),
            "signals": copy.deepcopy(eng.live.signals), "quiet": eng.live.quiet.tobytes(), "messages": [n for n, _ in mgr.notifier.sent]}


def whole(d, until, each=None, **cfg):
    """One session, one tick a second. -> what the engine did, and the engine."""
    T.wipe()
    mgr, eng, kite = T.build(d, **cfg)
    CLOCK.t = at(d, "09:04", 30)
    while CLOCK.t < at(d, until):
        for j in [j for j in T.T.JOBS if j[1] is eng and j[0] <= CLOCK.t]:
            T.T.JOBS.remove(j)
            j[2]()
        eng.tick(CLOCK.t)
        if each:
            each(eng, mgr, CLOCK.t)
        CLOCK.t += 1
    return result(mgr, eng, kite), mgr, eng, kite


texts = lambda w: " | ".join([w["headline"]] + [i["text"] + " " + str(i.get("value")) for i in w["items"]])      # noqa: E731


def main():
    print("the conditions and the sales against the rules")
    n, wrong = against_the_rules()
    check("TC-EMF-0609", f"a way's conditions are all in place exactly when ember_core gives its signal, minute by minute on 20 days of NIFTY and Sensex (with, without): "
          f"{ {k: (v[1], v[0]) for k, v in n.items()} }", not wrong and all(min(v) > 0 for v in n.values()), wrong[:4])
    n, wrong, word = sales_against_the_rules()
    check("TC-EMF-0610", f"an open trade: the index, the reading and the averages say \"has to be sold\" exactly when ember_core sells it (sold, held): { {k: (v[1], v[0]) for k, v in n.items()} }; "
          "turn and morning put have none of these", not wrong and all(v[1] > 0 for k, v in n.items() if k in ("pause", "trend", "trap")) and word["turn"] == word["morning"] == ([], []), wrong[:2])

    print("read from the running engine")
    got = {"n": 0, "ms": [], "state": [], "fault": [], "hold": [], "before": {}, "door": {}}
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
        json.dumps(w)                                      # (it goes to the page as it is)
        if heavy and was != digest(vars(eng)) + digest(vars(mgr)):
            got["state"].append(t)
        if w.get("fault"):
            got["fault"].append((t, w))
        if mgr.pos is not None:
            got["hold"].append((t, mgr.pos.leg, w))
        elif s == 57:
            got["before"][t // 60] = w
        got["door"].setdefault(w["headline"].split(":")[0], (t, w))

    runs = []
    for d, until in ((TUE, "13:30"), (THU, "13:30")):
        quiet = whole(d, until)[0]
        noisy, mgr, eng, kite = whole(d, until, look)
        runs.append((d, quiet, noisy, eng))
    check("TC-EMF-0611", f"{[len(q['rows']) for _, q, _, _ in runs]} trades on NIFTY's and on Sensex's expiry day with {got['n']} readings in between are the trades without: signals, times, prices, "
          "readings, alerts, messages, and every question to Kite in the same second", all(q == n for _, q, n, _ in runs) and all(q["rows"] for _, q, _, _ in runs),
          [(k, str(q[k])[:300], str(n[k])[:300]) for _, q, n, _ in runs for k in q if q[k] != n[k]][:2])
    check("TC-EMF-0612", "nothing the engine or the manager holds is different after a reading, and no reading of those days failed", not got["state"] and not got["fault"], (got["state"][:3], got["fault"][:1]))
    wrong, k = [], 0
    for d, _, noisy, eng in runs:
        for r in noisy["rows"]:
            w = got["before"].get(r["candle_ts"] // 60)
            if w is None:
                continue
            k += 1
            name = f"{EV.SAY_WAY[r['trade_class']]}" + ("" if r["trade_class"] in ("trap", "morning") else (" call", " put")[r["side"] == "PE"])
            shut = [i for i in w["items"] if i["ok"] is False and i["text"].startswith(name + ":")]
            if not is_dark(w) and (w["meter"]["side"] != "entry" or shut or w["meter"]["score"] <= 0):
                wrong.append((r["trade_class"], r["side"], r["candle_ts"], w))
    check("TC-EMF-0613", f"in the last seconds before each of {k} buys the bar did not call that trade impossible", not wrong and k >= 2, wrong[:1])
    held = [(leg, w) for _, leg, w in got["hold"]]
    check("TC-EMF-0615", f"in a trade ({len(held)} readings) the bar is exit pressure with the stop and the latest sale", len(held) > 20 and all(is_exit(w) and any(i["text"].startswith("SL ") for i in w["items"])
          and any(i["text"].startswith("sold at ") for i in w["items"]) for _, w in held), [w for _, w in held if not is_exit(w)][:1] or held[:1])
    fast = statistics.median(got["ms"])
    check("TC-EMF-0616", f"a reading takes {fast:.1f} ms (the slowest {max(got['ms']):.0f} ms)", fast < 25, fast)

    print("case by case")
    T.wipe()
    mgr, eng, kite = T.build(THU)
    T.run(eng, at(THU, "09:04", 30), at(THU, "10:40", 20))
    live, none = eng.live, read(SID, None, None, CLOCK.t)
    kite.no_quote = kite.no_hist = (0, CLOCK.t + 9999)
    asked = (len(kite.asked), len(kite.hist_calls))
    inside, done, said = threading.Event(), threading.Event(), []

    def hog():
        with eng.lock, mgr.lock:
            inside.set()
            done.wait(10)
    th = threading.Thread(target=hog, daemon=True)
    th.start()
    inside.wait(5)
    r = threading.Thread(target=lambda: said.append(read(SID, eng, mgr, CLOCK.t)), daemon=True)
    r.start()
    r.join(5)
    done.set()
    th.join()
    check("TC-EMF-0617", "the reading never waits for the engine's or the manager's lock and asks Kite for nothing; without an engine it is not known", said and is_dark(none) and "not running" in none["headline"]
          and (len(kite.asked), len(kite.hist_calls)) == asked, (said, none))

    def with_(change, now=None, pos=None):
        e2, g2 = copy.copy(eng), copy.copy(mgr)
        e2.live, g2.pos = copy.deepcopy(live), pos
        if pos is None:
            e2.live.hold, e2.live.book.open = None, False
        change(e2, g2)
        return read(SID, e2, g2, now or CLOCK.t)

    def fresh(e, g):
        e.live.book.count, e.live.book.losing, e.live.signals = {}, {}, []
    base = with_(fresh)
    check("TC-EMF-0618", "Sensex's expiry day at 10:40: a number, Pause and Trend on both sides, the morning put is over; no Turn and no Trap, which do not exist on Sensex", base["meter"]["side"] == "entry"
          and "conditions in place" in base["headline"] and all(x in texts(base) for x in ("Pause call", "Pause put", "Trend call", "Trend put", "Morning put: ")) and "Turn" not in texts(base) and "Trap" not in texts(base)
          and "Sensex" in texts(base) and "NIFTY" not in texts(base), base)

    def noon(e, g):
        fresh(e, g)
        e.next_m = LAST + 1
    late = with_(noon, at(THU, "13:01", 20))
    check("TC-EMF-0614", "after the 13:00 candle the bar says that nothing new is bought", late["meter"]["word"] == "blocked" and "no new trades after 13:00" in late["headline"].lower(), late)

    def blind(e, g):
        fresh(e, g)
        e.live.quiet = np.full(NB, np.nan)
        e.live.loud = np.full(NB, np.nan)
    dark = with_(blind)
    check("TC-EMF-0619", "without a reading of the option prices Pause and Trend are \"not known\" with the reason, never 0 % and never ready", is_dark(dark) and dark["meter"]["score"] is None, dark)

    def far(e, g):
        fresh(e, g)
        e.live.left = e.live.d.left = 3
    puts = with_(far)
    check("TC-EMF-0620", "three sessions to the expiry: no puts, said once, and the calls go on", texts(puts).count("Puts: only with at most 2 sessions left to the expiry, today 3") == 1
          and "Pause put" not in texts(puts) and "Pause call" in texts(puts), puts)

    def lost(e, g):
        fresh(e, g)
        e.live.book.losing = {"pause": 1, "trend": 1}

    def had(e, g):
        fresh(e, g)
        e.live.book.count = {("pause", 0): 1, ("trend", 1): 3}

    def refused(e, g):
        e.refused = "EMC_NO_HISTORY: Sensex: the option prices of only 5 of its last 14 sessions are stored on this computer, Ember needs 9"

    def off(e, g):
        g.mode = lambda: "OFF"
    two, full, short, sw = with_(lost), with_(had), with_(refused), with_(off)
    check("TC-EMF-0621", "two losing trades end the day; a way that had its trades of the day says so; too little history and OFF are said", "2 trades lost" in two["headline"] and two["meter"]["word"] == "blocked"
          and "Pause call: had its trade of the day" in texts(full) and "Trend call: no more today" in texts(full) and "only 5 of its last 14 sessions" in short["headline"] and "no buys now" in short["headline"].lower()
          and "switched off" in sw["headline"].lower(), (two, full, short, sw))
    stale = with_(fresh, CLOCK.t + 400)
    bad = with_(lambda e, g: setattr(e.live, "cfg", {}))
    check("TC-EMF-0622", "no new Sensex candle for minutes: not known, with the index's name; a fault in the reading gives \"not known\" and nothing else", is_dark(stale) and "no new Sensex candle" in stale["headline"]
          and is_dark(bad) and bad.get("fault"), (stale, bad))

    # ── the open trade ──
    sig = eng.next_m - 5
    pos = types.SimpleNamespace(symbol="SENSEX26D3185000CE", token=1, leg="pause", side="CE", entry_px=300.0, sl=210.0, tp=None, sig_ts=eng.ds + (555 + sig) * 60, entry_ts=eng.ds + (556 + sig) * 60,
                                qty=200, mode="PAPER", carried=False, leaving=None, mark=300.0, row_id=1)

    def held_(px, leg="pause", change=lambda e, g: None, now=None, q=3.0, **k):
        LS.LTPStore.update(pos.symbol, px)
        p = types.SimpleNamespace(**dict(vars(pos), leg=leg, **k))

        def put(e, g):
            e.live.bought(leg, 0 if p.side == "CE" else 1, sig, 300.0, sig + 1, carried=p.carried)
            e.live.quiet = np.where(np.arange(NB) < e.next_m, q, np.nan)
            change(e, g)
        return with_(put, now, p)
    a, b, c = held_(300.0), held_(246.0), held_(209.0)
    sc = [z["meter"]["score"] for z in (a, b, c)]
    check("TC-EMF-0623", f"the bar follows the 30 % stop (entry price, 60 % of the way, through it = {sc}); it names the index level, the reading and 15:01", sc[1] > sc[0] and sc[1] >= 60 and sc[2] == 100
          and "Sensex must stay above" in texts(a) and "calls must stay the cheap side by 0.6 now +3.00" in texts(a) and "sold at 15:01" in texts(a) and "60% of the way" in b["meter"]["reason"], (a, b, c))
    gone, less, old = held_(300.0, q=.55), held_(300.0, q=float("nan")), held_(300.0, now=CLOCK.t + 45)
    mark = live.d.c[sig] - .3 * live.u
    down = held_(300.0, change=lambda e, g: e.live.rows["S"].__setitem__(e.next_m - 1, (mark, mark, mark - 1, mark - 1)))
    check("TC-EMF-0624", "the reading under 0.6 or the index at its mark: due; without a reading or with an old option price: not known, never calm", gone["meter"]["score"] == 100 and down["meter"]["score"] == 100
          and is_dark(less) and is_dark(old), (gone, down, less, old))
    trap = held_(300.0, "trap", side="PE", symbol=pos.symbol)
    trend = held_(300.0, "trend")
    turn = held_(300.0, "turn", tp=600.0)
    car = held_(300.0, "trend", carried=True)
    other = read(SID, eng, mgr, CLOCK.t, [dict(leg_of(pos), tradingsymbol="SENSEX1CE")])
    check("TC-EMF-0625", "a trap names both marks of the index and its 90 minutes; a trend the averages; a turn its target; an option of an earlier session is sold at 09:16; a row the engine has not taken up is not known",
          "Sensex must stay below" in texts(trap) and "or lower" in texts(trap) and f"sold at {hm(sig + 92)}" in texts(trap) and "average 7 must stay over average 20" in texts(trend) and any(i["text"].startswith("TP ") for i in turn["items"])
          and "must stay" not in texts(turn) and "sold at 09:16" in texts(car) and "must stay" not in texts(car) and is_dark(other), (trap, trend, turn, car, other))

    print("\n" + ("ALL PASS" if not FAILS else f"{len(FAILS)} FAILED: {', '.join(FAILS)}"))
    return 1 if FAILS else 0


if __name__ == "__main__":
    try:
        rc = main()
    finally:
        import shutil
        shutil.rmtree(T.T.TMP, ignore_errors=True)
    sys.exit(rc)
