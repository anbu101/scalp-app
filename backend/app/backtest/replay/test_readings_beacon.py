#!/usr/bin/env python3
# backend/app/backtest/replay/test_readings_beacon.py — ── READINESS_BB3_SNX_20261229 ── TC-RDNS-0001…
#
# Entry readiness and exit pressure of BB_V3 "Beacon", read from the real engine on the made-up BankNifty market of
# test_beacon_engine.py: the readings against beacon_core's own signals, and proof that reading changes nothing.
#   python3 backend/app/backtest/replay/test_readings_beacon.py
import copy
import os
import statistics
import sys
import threading
import time
import types

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..")))
from app.engine.bb_v3 import test_beacon_engine as T                             # noqa: E402  (a throw-away HOME, the market, the fake Kite)
from app.engine.bb_v3 import beacon_core as core                                 # noqa: E402
from app.backtest.replay import engine_readings as ER                            # noqa: E402
from app.backtest.replay.readings_check import Hammer, digest, is_dark, is_exit, leg_of, read   # noqa: E402
import app.marketdata.ltp_store as LS                                            # noqa: E402

SID, CLOCK, check, at, DAYS = "BB_V3", T.CLOCK, T.check, T.at, T.DAYS
LS.time = types.SimpleNamespace(time=lambda: float(CLOCK.t))                     # prices are dated by the simulated clock
CFG = dict(T.FLAT, trade_execution_mode="PAPER")


def plain(rs):
    return [{k: v for k, v in r.items() if k != "paper_trade_id"} for r in rs]


def whole(cfg, d0, d1, each=None):
    """The sessions d0 to d1, one tick a second. -> everything the engine did."""
    T.wipe()
    mgr, eng, kite = T.build(cfg)
    CLOCK.t, seen = at(d0, "09:00"), []
    for d in [x for x in DAYS if d0 <= x <= d1]:
        CLOCK.t = max(CLOCK.t, at(d, "09:05"))
        while CLOCK.t < at(d, "15:32"):
            eng.tick(CLOCK.t)
            if each:
                each(eng, mgr, CLOCK.t)
            CLOCK.t += 1
        seen.append(list(eng.live.seen) if eng.live else None)
    return {"rows": plain(T.rows()), "alerts": list(T.ALERTS), "kite": dict(kite.calls), "seen": seen,
            "told": [n for n, _ in mgr.notifier.sent] if hasattr(mgr, "notifier") else None}


def shut_out(w):
    """The ways in the reading calls impossible: {"Calls", ...}."""
    if w["meter"]["side"] == "entry" and not w["items"]:
        return {"*"}
    return {i["text"].split(":")[0] for i in w["items"] if i["ok"] is False and " · " not in i["text"].split(":")[0]}


def main():
    A = DAYS[16]
    B = DAYS[24]
    print("Beacon: the bars against the engine")
    got = {"n": 0, "lane": [], "both": [0, 0], "wk": [], "wkn": [0, 0], "before": {}, "ms": [], "hold": [], "dark": [], "state": []}

    last = [0]

    def look(eng, mgr, t):
        t = int(t)
        s = t % 60
        if t == last[0]:
            return
        last[0] = t
        if s not in (3, 30, 57):
            return
        heavy = s == 3 and (t // 60) % 30 == 0
        was = digest(vars(eng)) + digest(vars(mgr)) if heavy else None
        t0 = time.perf_counter()
        w = read(SID, eng, mgr, t)
        got["ms"].append((time.perf_counter() - t0) * 1000)
        got["n"] += 1
        if heavy and was != digest(vars(eng)) + digest(vars(mgr)):
            got["state"].append(t)
        if w.get("fault"):
            got["dark"].append((t, w))
        if mgr.pos is not None:
            got["hold"].append((t, mgr.pos.leg, w))
        elif s == 57:
            got["before"][t // 60] = w
        live = eng.live
        if s != 3 or live is None or eng.next_m < 1 or eng.day != T.date_of(t):
            return
        m = eng.next_m - 1
        day = core.clean_day(dict(live.rows))
        lv = core.day_levels(live.prior + [day])[-1]
        for L in live.lanes:
            if (m + 1) % L["n"] or m >= live.eod:
                continue
            k = (m + 1) // L["n"] - 1
            ind = {x: [v[k]] for x, v in L["today"].ind.items()}
            p = dict(L["p"], first="09:15", last="15:29", max_signals=9)
            mine, its = ER.lane_conds(L, lv, k), bool(core.lane_day(ind, 0, 1, L["n"], L["side"], lv, p, 999))
            ok = bool(mine) and all(c["ok"] for c in mine)
            got["both"][its] += 1
            if ok != its:
                got["lane"].append((t, L["leg"], mine, its))
        if m >= 61:
            cfg = dict(live.cfg, eod=core.hm(m))
            fake = types.SimpleNamespace(cfg=dict(live.cfg), eod=375, next_gap_days=3, expires_before_next=False)
            p = ER._beacon_weekend(fake, day, lv, m)
            its = bool(core.weekend_ok(cfg, day, lv, 3, False))
            got["wkn"][its] += 1
            if all(c["ok"] for c in p["conds"][:2]) != its:
                got["wk"].append((t, p, its))

    quiet, read_too = whole(CFG, A, B), whole(CFG, A, B, look)
    check("TC-RDNS-0001", f"{len(quiet['rows'])} trades over {A} to {B} with {got['n']} readings in between are the trades without: signals, times, prices, alerts, "
          "messages and the number of Kite calls", quiet == read_too and len(quiet["rows"]) >= 4,
          [(k, quiet[k], read_too[k]) for k in quiet if quiet[k] != read_too[k]][:1])
    check("TC-RDNS-0002", "nothing the engine or the manager holds is different after a reading", not got["state"], got["state"][:3])
    check("TC-RDNS-0003", f"the three conditions of a candle are all in place exactly when beacon_core gives a signal ({got['both'][1]} with, {got['both'][0]} without)",
          not got["lane"] and got["both"][1] >= 5 and got["both"][0] > 500, got["lane"][:2])
    check("TC-RDNS-0004", f"the weekend call's numbers agree with beacon_core at every minute ({got['wkn'][1]} yes, {got['wkn'][0]} no)",
          not got["wk"] and min(got["wkn"]) > 0, got["wk"][:2])
    wrong, n = [], 0
    word = {"call": {"Call", "Calls"}, "put": {"Put", "Puts"}, "weekend": {"Weekend call"}}
    for r in read_too["rows"]:
        w = got["before"].get(r["candle_ts"] // 60)
        n += w is not None
        if w is None or w["meter"]["side"] != "entry" or shut_out(w) & (word[r["trade_class"]] | {"*"}) or w["meter"]["score"] <= 0:
            if w is not None:                              # (None: another trade was open until that minute)
                wrong.append((r["trade_class"], r["candle_ts"], w))
    check("TC-RDNS-0005", f"in the last seconds before each of the {n} buys the bar did not call that side blocked", not wrong and n >= 3, wrong[:1])
    check("TC-RDNS-0006", "no reading of those days failed", not got["dark"], got["dark"][:2])
    hold = [w for _, leg, w in got["hold"] if leg != "weekend"]
    check("TC-RDNS-0007", f"in a call or put ({len(hold)} readings) the bar is exit pressure with SuperTrend, the stop and the sale at 15:21 (15:20 on the slow exit)",
          len(hold) > 100 and all(is_exit(w) and any("SuperTrend" in i["text"] for i in w["items"]) and any(i["text"].startswith("SL ") for i in w["items"])
                                  and any(i["text"] in ("sold at 15:21", "sold at 15:20") for i in w["items"]) for w in hold), [w for w in hold if not is_exit(w)][:2] or hold[:1])
    fast = statistics.median(got["ms"])
    check("TC-RDNS-0008", f"a reading takes {fast:.1f} ms (the slowest {max(got['ms']):.0f} ms)", fast < 25, fast)

    # ── a reader without a pause, on another thread ──
    first = quiet["rows"][0]
    d = T.date_of(first["candle_ts"])
    one = whole(CFG, d, d)
    n, bad, same = 0, [], True
    for _ in range(20):                                    # ── WEEKLY_TESTS_20270101 ── (DEF-458) repeated until there are over 100 readings
        T.wipe()
        mgr, eng, kite = T.build(CFG)
        CLOCK.t = at(d, "09:05")
        with Hammer(SID, eng, mgr, CLOCK, at(d, "09:15"), at(d, "15:32")) as h:
            while CLOCK.t < at(d, "15:32"):
                eng.tick(CLOCK.t)
                CLOCK.t += 1
        n += h.n
        bad += h.bad
        same = {"rows": plain(T.rows()), "alerts": list(T.ALERTS), "kite": dict(kite.calls)} == {k: one[k] for k in ("rows", "alerts", "kite")}
        if n > 100 or bad or not same:
            break
    check("TC-RDNS-0009", f"the same day with {n} readings from another thread at any moment: the same trades, alerts and Kite calls; every answer a number 0-100 or \"not known\"",
          n > 100 and not bad and same and one["rows"], (n, bad[:1], one["rows"], plain(T.rows())))

    # ── one day by hand ──
    T.wipe()
    mgr, eng, kite = T.build(CFG)
    before = read(SID, None, None, at(d, "10:00"))
    CLOCK.t = at(d, "09:05")
    early = read(SID, eng, mgr, CLOCK.t)
    buy = first["entry_time"]
    while CLOCK.t < buy - 40:
        eng.tick(CLOCK.t)
        CLOCK.t += 1
    kite.down = True
    calls = dict(kite.calls)
    live = eng.live
    w = read(SID, eng, mgr, CLOCK.t)
    check("TC-RDNS-0010", "Kite away: the reading still stands and asks Kite for nothing", w["meter"]["side"] == "entry" and kite.calls == calls, w)
    check("TC-RDNS-0011", "no engine, or before 09:15: \"not known\" with the reason, no number", is_dark(before) and is_dark(early) and "not running" in before["headline"]
          and "09:15" in early["headline"], (before, early))
    check("TC-RDNS-0012", "the last candle is more than 3 minutes old: not known", is_dark(read(SID, eng, mgr, CLOCK.t + 400)), read(SID, eng, mgr, CLOCK.t + 400))

    def with_(change):
        """A reading of this engine with one thing in it changed, on a copy."""
        e = copy.copy(eng)
        e.live = copy.deepcopy(live)
        mg = copy.copy(mgr)
        change(e, mg)
        return read(SID, e, mg, CLOCK.t)
    nan = float("nan")
    broke = with_(lambda e, g: [L["today"].ind["rsi"].__setitem__(-1, nan) for L in e.live.lanes])
    check("TC-RDNS-0013", "RSI is missing: not known, never 0 % and never ready", is_dark(broke) and "RSI is missing" in broke["headline"], broke)
    fault = with_(lambda e, g: setattr(e.live, "lanes", None))
    check("TC-RDNS-0014", "a fault in the reading gives \"not known\" and nothing else", is_dark(fault) and fault.get("fault"), fault)
    off = with_(lambda e, g: setattr(g, "mode", lambda: "OFF"))
    ref = with_(lambda e, g: setattr(e, "refused", "NO_WARMUP: 5 sessions of history, 15 needed"))
    check("TC-RDNS-0015", "switched off, or the day refused: blocked, 0 %, with the reason", all(x["meter"]["word"] == "blocked" and x["meter"]["score"] == 0 for x in (off, ref))
          and "Settings" in off["headline"] and "15 needed" in ref["headline"], (off, ref))

    def lanes_say(change, m=None):
        x = copy.deepcopy(live)
        change(x)
        day = core.clean_day(dict(x.rows))
        lv = core.day_levels(x.prior + [day])[-1]
        return {L["leg"]: ER._beacon_lane(core, x, L, lv, (max(x.rows) if m is None else m)) for L in x.lanes}

    def losing(x):
        x.losing["call"] = 2
        for L in x.lanes:
            L["sigs"] = []
    two = lanes_say(losing)
    check("TC-RDNS-0016", "two calls lost: no more calls today", "2 lost" in (two["call"]["no"] or ""), two)

    def high(x):
        x.rows = {m: tuple(v + 5000 for v in r[:4]) + tuple(r[4:]) for m, r in x.rows.items()}
        for L in x.lanes:
            L["sigs"] = []
    up = lanes_say(high)
    check("TC-RDNS-0017", "opened above yesterday's close: no puts today", "opened above" in (up["put"]["no"] or ""), up)

    def clear(x):
        for L in x.lanes:
            L["sigs"] = []
            for k in L["today"].ind:
                L["today"].ind[k] = [L["today"].ind[k][-1]] * 187
    say = {hhmm: lanes_say(clear, core.mm(hhmm)) for hhmm in ("10:30", "12:45", "15:12")}

    def upto(leg, hhmm):
        x = copy.deepcopy(live)
        clear(x)
        m = core.mm(hhmm)
        for L in x.lanes:
            for k in L["today"].ind:
                L["today"].ind[k] = L["today"].ind[k][:(m + 1) // L["n"]]
        lv = dict(core.day_levels(x.prior + [core.clean_day(dict(x.rows))])[-1], gap=-1.0)
        return ER._beacon_lane(core, x, next(L for L in x.lanes if L["leg"] == leg), lv, m)
    check("TC-RDNS-0018", "10:00 to 11:15 is said to be watched, not traded; puts end at 12:30, calls at 15:10",
          "watched, not traded" in (upto("call", "10:30")["no"] or "") and upto("put", "12:45")["no"] == "none after 12:30" and upto("call", "12:45")["no"] is None
          and upto("call", "15:12")["no"] == "none after 15:10", [upto("call", x) for x in ("10:30", "15:12")] + [upto("put", "12:45"), bool(say)])
    kite.down = False

    # ── the open trade ──
    while mgr.pos is None and CLOCK.t < buy + 30:
        eng.tick(CLOCK.t)
        CLOCK.t += 1
    for _ in range(4):
        eng.tick(CLOCK.t)
        CLOCK.t += 1
    pos, live = mgr.pos, eng.live
    sym = pos.symbol

    def priced(px, change=lambda e, g: None):
        LS.LTPStore.update(sym, px)
        return with_(change)

    def calm(e, g):                                        # SuperTrend far away on the right side
        L = e.live.lane_of(pos.leg)
        for x in [L["today"].ind] + ([L["slow"]["today"].ind] if L.get("slow") else []):
            if x["c"]:
                x["st"][-1] = x["c"][-1] * (0.97 if pos.side == "CE" else 1.03)
    ep, sl = pos.entry_px, pos.sl
    a, b, c_ = priced(ep, calm), priced(ep - 0.6 * (ep - sl), calm), priced(sl - 0.05, calm)
    sc = [x["meter"]["score"] for x in (a, b, c_)]
    check("TC-RDNS-0019", f"the bar follows the stop: at the entry price, 60 % of the way, through it = {sc}", sc[0] < 25 < sc[1] < sc[2] == 100 and "60% of the way" in b["meter"]["reason"], (a, b, c_))

    def flip(e, g):
        L = e.live.lane_of(pos.leg)["today"].ind
        L["st"][-1] = L["c"][-1] * (1.001 if pos.side == "CE" else 0.999)

    def close(e, g):
        L = e.live.lane_of(pos.leg)["today"].ind
        L["st"][-1] = L["c"][-1] * (0.9999 if pos.side == "CE" else 1.0001)
    f, c2 = priced(ep, flip), priced(ep, close)
    check("TC-RDNS-0020", "SuperTrend close by: near; passed: 100 %", f["meter"]["score"] == 100 and "passed" in f["meter"]["reason"] and c2["meter"]["score"] > sc[0], (f, c2))
    LS.LTPStore._prices.pop(sym, None)
    gone = with_(calm)
    LS.LTPStore.update(sym, ep)
    old = copy.copy(CLOCK)
    CLOCK.t += 45
    stale = read(SID, eng, mgr, CLOCK.t)
    CLOCK.t = old.t
    check("TC-RDNS-0021", "no option price, or one older than 30 seconds: exit pressure not known, never calm", is_dark(gone) and is_dark(stale) and "price is missing or old" in gone["headline"], (gone, stale))
    nost = priced(ep, lambda e, g: e.live.lane_of(pos.leg)["today"].ind["st"].__setitem__(-1, nan))
    check("TC-RDNS-0022", "SuperTrend is missing: not known", is_dark(nost) and "SuperTrend" in nost["headline"], nost)

    def leave(e, g):
        g.pos = copy.copy(g.pos)
        g.pos.leaving = "SL"
    lv_ = priced(ep, leave)
    check("TC-RDNS-0023", "while the option is being sold: 100 %, and why", lv_["meter"]["score"] == 100 and lv_["headline"].startswith("Being sold now (stop)"), lv_)
    other = read(SID, eng, mgr, CLOCK.t, [dict(leg_of(pos), tradingsymbol="BANKNIFTY99999CE")])
    check("TC-RDNS-0024", "an open row the engine has not taken up: not known", is_dark(other), other)

    def night(e, g):
        g.pos = copy.copy(g.pos)
        g.pos.leg, g.pos.sl, g.pos.tp = "weekend", 0.0, 0.0
        g.pos.carried = False
    wk = priced(ep, night)
    check("TC-RDNS-0025", "the weekend call: no stop, sold at 09:20 on the next trading day, calm", is_exit(wk) and wk["meter"]["score"] == 0 and "no stop" in wk["meter"]["reason"]
          and "09:20 on " in wk["headline"], wk)

    def armed(e, g):
        h = e.live.hold
        h["arm"], h["armed"] = 123.0, True
        L = e.live.lane_of("put")
        e.live.hold["leg"] = "put"
        g.pos = copy.copy(g.pos)
        g.pos.leg, g.pos.side = "put", "PE"
        n = L["slow"]["n"]
        L["slow"]["today"].ind.update({"c": [50000.0], "st": [50400.0], "ub": [nan], "lb": [nan], "rsi": [nan]})
        assert n == 10
    ar = priced(ep, armed)
    check("TC-RDNS-0026", "the put's slow exit is armed: the 10-minute SuperTrend decides, sold at 15:20 at the latest", is_exit(ar) and any("10-minute SuperTrend 50,400" in i["text"] for i in ar["items"])
          and any(i["text"] == "sold at 15:20" for i in ar["items"]), ar)

    # ── a lock held elsewhere does not hold the reading, and the other way round ──
    locks = [v for o in (eng, mgr) for v in vars(o).values() if type(v).__module__ == "_thread"]
    for x in locks:
        x.acquire()
    out = []
    th = threading.Thread(target=lambda: out.append(read(SID, eng, mgr, CLOCK.t)), daemon=True)
    th.start()
    th.join(3)
    for x in locks:
        x.release()
    check("TC-RDNS-0027", f"the reading does not wait for the engine's {len(locks)} lock(s)", len(out) == 1, out)

    print(f"\n{'FAILED: ' + ', '.join(T.FAILS) if T.FAILS else 'all passed'}")
    return 1 if T.FAILS else 0


if __name__ == "__main__":
    try:
        rc = main()
    finally:
        import shutil
        shutil.rmtree(T.TMP, ignore_errors=True)
    sys.exit(rc)
