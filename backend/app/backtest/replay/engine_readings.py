# backend/app/backtest/replay/engine_readings.py
#
# ── READINESS_BB3_SNX_20261229 ── (TD-417, DEF-403) entry readiness and exit pressure of Beacon (BB_V3) and Sphinx (SNX_V1).
"""What the Dashboard's bars say about the two strategies whose engines decide minute by minute in this app.

The other explainers (waiting.py) work their strategy out again from stored candles. These two read what the running engine
already has: its candles, indicators, gauge, open trade and stop. Both send real orders, so the rules here are strict:
  * READ ONLY. Nothing of the engine is called that changes it, no lock of it is taken, Kite is never asked. What the engine's
    thread is writing meanwhile is copied first. A fault in here ends in "not known", never in the engine;
  * the rules stay in beacon_core and sphinx_core. What they answer (guarded, put_day_ok, morning_signals, gauge_agrees,
    evening_side ...) is asked there. The distances shown beside them are worked out here; test_readings_beacon.py and ..._sphinx.py hold
    them against the core's own signals;
  * a number that is missing makes the reading "not known" (no bar, the reason instead of it), never 0 % and never ready.

A way in ("path") is one kind of buy on one side. It is either impossible now (says why), not known (says what is missing), or a
list of conditions. Readiness is that of the nearest possible way: 60 % x share of its conditions in place + 40 % x how near the
FARTHEST missing one is (all of them are needed). It is about the next candle: a signal of the last one is bought already."""
from __future__ import annotations

import math
from typing import Dict, List, Optional, Tuple

from app.backtest.replay import waiting as WT
from app.backtest.replay.replay_core import ist_date, mod_of

OPEN_MIN, NB = 9 * 60 + 15, 375
FAR_PCT = WT.CLOSE_PCT_ENTRY       # % of the index: a price condition this far away counts as not near at all
FAR_RSI = 20.0                     # the same for RSI points
FAR_MIN = 60                       # ... and for the minutes to a trade that is decided at a fixed time
LAG_MIN = 3                        # the engine's last decided minute may be so old in the session
PRICE_AGE_S = 30                   # the open option's price may be so old (the engine asks every 2 seconds)
SOON_MIN = 10                      # a timed sale this near counts as near
NAME = {"BB_V3": "BankNifty", "SNX_V1": "Sensex"}


def _engine(sid: str):
    """(engine, manager) of this app, None while there is none."""
    if sid == "BB_V3":
        from app.engine.bb_v3 import beacon_runtime as R
        return R.get_bb3_engine(), R.get_bb3_manager()
    from app.engine.snx_v1 import sphinx_runtime as R
    return R.get_snx_engine(), R.get_snx_manager()


def _ok(*v) -> bool:
    return all(x is not None and math.isfinite(x) for x in v)


def _pts(v: float) -> str:
    return f"{v:+,.1f} pts"


def _hm(m: int) -> str:
    return f"{(OPEN_MIN + m) // 60:02d}:{(OPEN_MIN + m) % 60:02d}"


# ───────────────────────────── the ways in ─────────────────────────────
def _cond(text: str, ok: bool, value: str, far: float) -> dict:
    return {"text": text, "ok": bool(ok), "value": value, "far": 0.0 if ok else max(0.0, min(1.0, far))}


def _path(name: str, *, no: Optional[str] = None, unknown: Optional[str] = None, conds: Optional[List[dict]] = None) -> dict:
    return {"name": name, "no": no, "unknown": unknown, "conds": conds or []}


def _score(p: dict) -> float:
    miss = [c for c in p["conds"] if not c["ok"]]
    if not miss:
        return 95.0
    return 100.0 * (0.6 * (1 - len(miss) / len(p["conds"])) + 0.4 * (1 - max(c["far"] for c in miss)))


def _place(p: dict) -> str:
    return f"{sum(c['ok'] for c in p['conds'])}/{len(p['conds'])} in place"


def _out(sid: str, status: str, headline: str, **k) -> dict:
    return {"strategy_id": sid, "status": status, "headline": headline, "items": [], "events": [], "provisional": None,
            "action": None, "as_of_ts": None, **k}


def _unknown(sid: str, why: str, hold: bool = False, **k) -> dict:
    head = f"{'Exit pressure' if hold else 'Entry readiness'} not known: {why}"
    return _out(sid, "unknown", head, meter={"side": "none", "score": None, "level": None, "word": "—", "reason": head, "unknown": True}, **k)


def _blocked(sid: str, why: str, **k) -> dict:
    return _out(sid, "blocked", why[:1].upper() + why[1:], meter={"side": "entry", "score": 0, "level": 0, "word": "blocked", "reason": why,
                                                                 "in_place": 0, "of": 0}, **k)


def _entry(sid: str, paths: List[dict], **k) -> dict:
    no = [p for p in paths if p["no"]]
    may = [p for p in paths if not p["no"]]
    known = [p for p in may if not p["unknown"]]
    shut = [WT._item(f"{p['name']}: {p['no']}", False) for p in no]
    dark = [WT._item(f"{p['name']}: {p['unknown']}", None, "not known") for p in may if p["unknown"]]
    if not may:
        same: Dict[str, List[str]] = {}
        for p in no:
            same.setdefault(p["no"], []).append(p["name"] if p is no[0] else p["name"][:1].lower() + p["name"][1:])
        whys = " · ".join(f"{' and '.join(v)}: {w}" for w, v in same.items()) or "no kind of trade is switched on in Settings"
        out = _blocked(sid, whys, items=shut, **k)
        if len(same) > 2:
            out["headline"] = "No kind of trade is possible now, for these reasons"
            out["meter"]["reason"] = f"no kind of trade is possible now, open the bar for the {len(same)} reasons"
        return out
    if not known:
        return _unknown(sid, " · ".join(dict.fromkeys(p["unknown"] for p in may)), items=dark + shut, **k)
    best = max(known, key=_score)
    score = _score(best)
    lvl, word = WT._word(score, WT.ENTRY_WORDS)
    miss = [c for c in best["conds"] if not c["ok"]]
    far = max(miss, key=lambda c: c["far"]) if miss else None
    items = [WT._item(f"{best['name']} · {c['text']}", c["ok"], c["value"]) for c in best["conds"]]
    items += [WT._item(p["name"], None, _place(p)) for p in known if p is not best]
    reason = f"{best['name']}: {_place(best)}" + (f", missing: {far['text']} ({far['value']})" if far else "")
    n = sum(c["ok"] for c in best["conds"])
    return _out(sid, "waiting", f"Nearest to a buy: {best['name'][:1].lower() + best['name'][1:]}, {n} of {len(best['conds'])} conditions in place",
                items=items + dark + shut,
                meter={"side": "entry", "score": round(score), "level": lvl, "word": word, "reason": reason, "in_place": n,
                       "of": len(best["conds"])}, **k)


def _closed_door(sid: str, eng, mgr, now: int) -> Optional[dict]:
    """What stands before every rule of the strategy: is there anything to read, and may it buy at all?"""
    if eng is None or mgr is None:
        return _unknown(sid, "the strategy is not running in this app")
    if mgr.mode() == "OFF":
        return _blocked(sid, "switched off in Settings")
    at = mod_of(now) - OPEN_MIN
    if eng.day != ist_date(now) or at < 0:
        return _unknown(sid, "it is read from 09:15 on a trading day")
    if at >= NB:
        return _blocked(sid, "the market is closed for today")
    if eng.refused:
        return _blocked(sid, f"no buys today: {str(eng.refused).split(': ', 1)[-1]}")
    if mgr.pos is not None:
        return _blocked(sid, "a trade is open, one at a time")
    late = mgr.late
    if late is not None:
        return _blocked(sid, f"the order for {late['symbol']} is not settled at Zerodha yet")
    if getattr(mgr, "killed", None) is not None and mgr.mode() == "LIVE":
        return _blocked(sid, "KILL is not finished")
    if not eng.ready or eng.live is None:
        return _unknown(sid, "the days before today are still being read")
    m = eng.next_m - 1
    if m < 0:
        return _unknown(sid, "the first candles of the day are not in yet")
    if at - 1 - m > LAG_MIN:
        return _unknown(sid, f"no new {NAME[sid]} candle since {_hm(m)}")
    return None


def _told(eng, live, m: int) -> dict:
    """What the engine itself noted today, and up to which candle this reading goes."""
    from app.engine.bb_v3.beacon_core import hm
    return {"events": [f"{hm(q)} {t}" for q, t in list(live.seen)[-3:]], "as_of_ts": eng.ds + (OPEN_MIN + m + 1) * 60,
            "action": "buys one option at a time"}


# ───────────────────────────── Beacon ─────────────────────────────
def _last(ind: dict) -> int:
    """Index of the newest candle all lines have (the engine adds to them one after the other)."""
    return min(len(v) for v in ind.values()) - 1


def lane_conds(L: dict, lv: dict, k: int) -> Optional[List[dict]]:
    """The three conditions of Beacon's lane L on today's candle k; None = one of the numbers is missing."""
    p, ind, call = L["p"], L["today"].ind, L["side"] == "CE"
    c, band, r, lvl = ind["c"][k], ind["ub" if call else "lb"][k], ind["rsi"][k], lv["r1" if call else "s1"]
    if not _ok(c, band, r, lvl):
        return None
    return _three(f"{L['n']}-minute", 0 if call else 1, c, band, r, lvl, float(p["rsi"]), f" on {'calls' if call else 'puts'}")


def _three(candle: str, s: int, c: float, band: float, r: float, lvl: float, need: float, on: str = "") -> List[dict]:
    """Close beyond the band, beyond the pivot, RSI beyond its limit: side 0 = up (call), 1 = down (put)."""
    sg, word, edge, piv = ((1, "over", "upper", "R1"), (-1, "under", "lower", "S1"))[s]
    scale = c * FAR_PCT / 100
    return [_cond(f"{candle} close {word} the {edge} band {band:,.0f}", sg * (c - band) > 0, _pts(c - band), abs(c - band) / scale),
            _cond(f"{word} {piv} {lvl:,.0f}", sg * (c - lvl) > 0, _pts(c - lvl), abs(c - lvl) / scale),
            _cond(f"RSI {word} {need:g}{on}", sg * (r - need) > 0, f"{r:.1f}", abs(r - need) / FAR_RSI)]


def _beacon_lane(core, live, L: dict, lv: dict, m: int) -> dict:
    p, n, call = L["p"], L["n"], L["side"] == "CE"
    name = "Call" if call else "Put"
    ind, sigs = L["today"].ind, list(L["sigs"])
    k = _last(ind)
    nxt = (k + 2) * n - 1                                  # the minute the next candle closes with
    lim, lost = int(p.get("max_losing") or 0), live.losing.get(L["leg"], 0)
    run = next((s for s in sigs if s["exit"] is None), None)
    g = live.cfg["guard"]
    no = None
    if not call and not core.put_day_ok(live.cfg, lv):
        no = "none today, BankNifty opened " + ("above yesterday's close" if not live.cfg["puts"].get("gap_max") else "too high against yesterday's close")
    elif lim and lost >= lim:
        no = f"no more today, {lost} lost already"
    elif nxt > min(core.mm(p["last"]), live.eod - 1):
        no = f"none after {p['last']}"
    elif nxt < core.mm(p["first"]):
        no = f"from {p['first']} on"
    elif len(sigs) >= int(p["max_signals"]) and run is None:
        no = f"no more today, {len(sigs)} signals already"
    elif run is not None:
        no = f"the signal of {core.hm(run['sig'])} still runs, the next one counts when SuperTrend has ended it"
    elif core.guarded(live.cfg, nxt):
        no = f"signals from {g['start']} to {g['end']} are watched, not traded"
    if no:
        return _path("Calls" if call else "Puts", no=no)
    if k < 0:
        return _path(name, unknown="the first candle has not closed yet")
    conds = lane_conds(L, lv, k)
    if m - ((k + 1) * n - 1) > n or conds is None:
        return _path(name, unknown="the band, the pivot or RSI is missing")
    return _path(name, conds=conds)


def _beacon_weekend(live, day: dict, lv: dict, m: int) -> Optional[dict]:
    """The weekend call as it stands now; None on a day without one. It is decided on the 15:20 candle."""
    w = live.cfg["weekend"]
    if not w.get("on") or live.next_gap_days is None or live.next_gap_days < w["gap_days"] or live.expires_before_next:
        return None
    if m >= live.eod:
        return _path("Weekend call", no=f"decided at {live.cfg['eod']}")
    if not _ok(lv["atr"]) or lv["atr"] <= 0 or m < 60:
        return _path("Weekend call", unknown="too early in the day to say")
    px, need, quiet = day["c"][m], float(w["up"]), float(w["quiet"])
    up, last60 = (px - day["open"]) / lv["atr"], (px - day["c"][m - 60]) / lv["atr"]
    return _path("Weekend call", conds=[
        _cond(f"up {need:g} usual day ranges since the open", up >= need, f"{up:+.2f}", (need - up) / need if need > 0 else 1.0),
        _cond(f"up no more than {quiet:g} in the last hour", last60 <= quiet, f"{last60:+.2f}", (last60 - quiet) / (need or 1.0)),
        _cond(f"decided at {live.cfg['eod']}", False, f"in {live.eod - m} min", (live.eod - m) / FAR_MIN)])


def _with_night(paths: List[dict], night: Optional[dict], left: int) -> List[dict]:
    """The trade that is held overnight is decided at one fixed time: it is the nearest way in only during the last hour, or
    when nothing else can come any more."""
    if night is None:
        return paths
    if night["no"] or left <= FAR_MIN or all(p["no"] for p in paths):
        return paths + [night]
    return paths


def beacon_wait(eng, mgr, now: int) -> dict:
    from app.engine.bb_v3 import beacon_core as core
    shut = _closed_door("BB_V3", eng, mgr, now)
    if shut:
        return shut
    live, m = eng.live, eng.next_m - 1
    day = core.clean_day(dict(live.rows))
    if day is None:
        return _unknown("BB_V3", "the first candle of the day has not closed yet")
    lv = core.day_levels(live.prior + [day])[-1]
    paths = [_beacon_lane(core, live, L, lv, m) for L in live.lanes]
    return _entry("BB_V3", _with_night(paths, _beacon_weekend(live, day, lv, m), live.eod - m), **_told(eng, live, m))


# ───────────────────────────── Sphinx ─────────────────────────────
_SPH: dict = {"key": None, "val": None}                    # the four charts of one minute: worked out once, asked for every few seconds


def _charts(core, live, d, m: int) -> Tuple[Dict[int, tuple], tuple]:
    """{candle length: (minute it closed with, close, upper band, lower band, RSI)} of today's last finished candle, and the
    minutes with a burst (up, down): sphinx_core's own numbers."""
    import numpy as np
    key = (id(live), m)
    if _SPH["key"] == key:
        return _SPH["val"]
    out = {}
    for n in core.CHARTS:
        ends = np.arange(1, NB // n + 1) * n - 1
        k = (m + 1) // n                                   # finished candles of today
        if not k:
            continue
        x = np.concatenate([p[ends, 3] for p in live.prior["S"]] + [d[ends[:k], 3]])
        up, lo, rsi = core._band_rsi(x, live.cfg)
        out[n] = (int(ends[k - 1]), float(x[-1]), float(up[-1]), float(lo[-1]), float(rsi[-1]))
    marks = core.morning_marks(live.prior["S"] + [d], [None] * len(live.prior["S"]) + [live.lv], live.cfg)[-1]
    _SPH["key"], _SPH["val"] = key, (out, marks)
    return out, marks


def chart_conds(n: int, z: tuple, s: int, lv: dict, cfg: dict) -> Optional[List[dict]]:
    """The three conditions of Sphinx's morning trade on the n-minute candle z of _charts; None = one of the numbers is missing."""
    _, c, up, lo, r = z
    band, lvl, need = ((up, lv["r1"], cfg["rsi_high"]), (lo, lv["s1"], cfg["rsi_low"]))[s]
    return _three(f"{n}-minute", s, c, band, r, lvl, float(need)) if _ok(c, band, r, lvl) else None


def _sphinx_day_no(live, leg: str, s: int, say: str) -> Optional[str]:
    """What rules a morning or break trade of side s out for the whole day."""
    if s == live.no_side:
        return f"none today, Sensex closed {abs(live.moved):.1f} usual day ranges {'up' if live.moved > 0 else 'down'} yesterday"
    lim, lost = int(live.cfg["max_losing"]), live.losing.get(leg, 0)
    return f"no more {say} trades today, {lost} lost already" if 0 < lim <= lost else None


def _sphinx_morning(core, live, d, m: int, s: int) -> dict:
    cfg, lv, ur = live.cfg, live.lv, live.ur["S"]
    name, until = f"Morning {('call', 'put')[s]}", core.mm(cfg["morning_until"])
    no = _sphinx_day_no(live, "morning", s, "morning")
    if no is None and m + 1 > until:
        no = f"none after {cfg['morning_until']}"
    if no is None and s not in {z for _, z in core.morning_signals({0}, {0}, lv, ur, cfg)}:
        no = f"none today, {('R1', 'S1')[s]} is too far from yesterday's close"
    if no:
        return _path(name, no=no)
    charts, marks = _charts(core, live, d, m)
    q = m + 1                                              # would a burst that comes next count?
    if (q, s) not in core.morning_signals(marks[0] | {q}, marks[1] | {q}, lv, ur, cfg):
        last = max(z for z in marks[s] if z < q)
        return _path(name, no=f"the last burst was at {core.hm(last)}, a new one counts after {cfg['morning_quiet']} quiet minutes")
    ways = [_path(name, conds=x) for n, z in charts.items() if z[0] + n <= until for x in [chart_conds(n, z, s, lv, cfg)] if x]
    if ways:
        return max(ways, key=_score)
    if any(end + n <= until for n, (end, *_) in charts.items()):
        return _path(name, unknown="the band, the pivot or RSI is missing")
    return _path(name, no=f"no candle closes any more before {cfg['morning_until']}") if charts else \
        _path(name, unknown="the first candle has not closed yet")


def break_room(core, d, m: int, s: int, cfg: dict) -> Optional[float]:
    """How many points the next close has to pass so that sphinx_core.break_events sees a break on side s in minute m + 1; None =
    the index is outside both ranges already and has to come back first."""
    first, back, sg = core.mm(cfg["break_from"]), int(cfg["break_lookback"]), 1 if s == 0 else -1
    c, X = d[:, 3], d[:, 1 if s == 0 else 2]
    top = (lambda v: float(v.max())) if s == 0 else (lambda v: float(v.min()))
    day_edge = top(X[:first])
    out = []
    if m < first or not sg * (c[m] - day_edge) > 0:
        out.append(sg * (day_edge - float(c[m])))
    if m < first or not sg * (c[m] - top(X[max(0, m - back):m])) > 0:
        out.append(sg * (top(X[max(0, m + 1 - back):m + 1]) - float(c[m])))
    return max(0.0, min(out)) if out else None


def _sphinx_break(core, live, d, m: int, s: int) -> dict:
    cfg, name = live.cfg, f"Range break {('up', 'down')[s]}"
    no = _sphinx_day_no(live, "break", s, "break")
    if no is None and m + 1 > core.mm(cfg["break_until"]):
        no = f"none after {cfg['break_until']}"
    if no is None and m + 1 < core.mm(cfg["break_from"]):
        no = f"from {cfg['break_from']} on"
    if no is None and {m, m - 1} & set(live.shaky):
        no = "the option prices of the last minutes are incomplete"
    if no:
        return _path(name, no=no)
    x, need, sg = float(live.X[m]), float(cfg["break_gauge"]), (1, -1)[s]
    if not _ok(x):
        return _path(name, unknown="the gauge of the option prices cannot be read now")
    room = break_room(core, d, m, s, cfg)
    side = ("above", "below")[s]
    way = _cond(f"Sensex closes {side} its range", False, "outside already, has to come back first" if room is None else f"{room:,.1f} pts to go",
                1.0 if room is None else room / (float(d[m, 3]) * FAR_PCT / 100))
    return _path(name, conds=[way, _cond(f"gauge at {sg * need:+g} or {('more', 'less')[s]}", core.gauge_agrees(x, s, cfg), f"{x:+.2f}",
                                         (need - sg * x) / need)])


def _sphinx_moves(core, eng, live, m: int) -> Dict[str, Optional[float]]:
    """Each index's move of the day as evening_move reads it at 15:14, for now: the candles the engine has, and for the minutes it did
    not ask candles for the index price out of its minute's answer."""
    out, cfg = {}, dict(live.cfg, evening_read=core.hm(m))
    for ix in core.INDEXES:
        rows, ch = dict(live.rows[ix]), eng.chains.get(ix)
        px = float(ch.ixc[m]) if ch is not None else float("nan")
        if not rows or (max(rows) < m - 3 and not _ok(px)):
            out[ix] = None
            continue
        if m not in rows and _ok(px):
            rows[m] = (px, px, px, px)
        out[ix] = core.evening_move(core.index_day(rows, m), live.ur[ix], cfg)
    return out


def _sphinx_night(core, eng, live, d, m: int) -> dict:
    """The evening trade, or in its place the weekend trade on the last session before a break. Both are read once, at 15:14."""
    cfg, read = live.cfg, core.mm(live.cfg["evening_read"])
    wk = live.night and live.legs["weekend"]["on"]
    name, on = ("Weekend trade", True) if wk else ("Evening trade", live.legs["evening"]["on"])
    if not on:
        return _path(name, no="switched off in Settings")
    if m >= read:
        return _path(name, no=(live.weekend if wk else live.evening).get("why") or f"decided at {cfg['evening_read']}")
    if not live.evening_day:
        return _path(name, no=f"none today, {live.evening_why}")
    mv = _sphinx_moves(core, eng, live, m)
    kn = [v for v in mv.values() if v is not None]
    gone = " and ".join({"S": "Sensex", "N": "NIFTY", "B": "BankNifty"}[k] for k, v in mv.items() if v is None)
    if not kn or (gone and not wk):
        return _path(name, unknown=f"the move of {gone} is missing")
    side, av = core.evening_side(list(mv.values()), cfg)
    clock = _cond(f"decided at {cfg['evening_read']}", False, f"in {read - m} min", (read - m) / FAR_MIN)
    if wk:
        trend = core.hourly_trend(live.prior["S"] + [core.seen_until(d, m)], cfg)
        got, why = core.weekend_side(trend, side)
        return _path(name, conds=[
            _cond("last hourly candle off its average", trend != 0, {1: "over: a call", -1: "under: a put"}.get(trend, "on it"), 1.0),
            _cond("the three indexes do not ask for the other side", got is not None or trend == 0, why or "fine", 1.0), clock])
    need = float(cfg["evening_move"])
    same, odd = min(kn) > 0 or max(kn) < 0, min(max(0.0, max(kn)), max(0.0, -min(kn)))
    say = " / ".join(f"{v:+.2f}" for v in kn)
    return _path(name, conds=[_cond("Sensex, NIFTY and BankNifty moved the same way", same, say, odd / need if need else 1.0),
                              _cond(f"by {need:g} usual day ranges on average", abs(av) >= need, f"{av:+.2f}", (need - abs(av)) / need if need else 1.0),
                              clock])


def sphinx_wait(eng, mgr, now: int) -> dict:
    from app.engine.snx_v1 import sphinx_core as core
    shut = _closed_door("SNX_V1", eng, mgr, now)
    if shut:
        return shut
    live, m = eng.live, eng.next_m - 1
    d = core.index_day(dict(live.rows["S"]), m)
    if d is None or live.lv is None or not live.ur.get("S"):
        return _unknown("SNX_V1", "the Sensex candles are missing")
    paths = []
    if live.legs["morning"]["on"]:
        paths += [_sphinx_morning(core, live, d, m, s) for s in (0, 1)]
    if live.legs["break"]["on"]:
        paths += [_sphinx_break(core, live, d, m, s) for s in (0, 1)]
    night = _sphinx_night(core, eng, live, d, m)
    out = _entry("SNX_V1", _with_night(paths, night, core.mm(live.cfg["evening_read"]) - m), **_told(eng, live, m))
    if live.cfg["evening_price_check"] and not night["no"] and night["name"] == "Evening trade":
        out["items"].append(WT._item("Evening trade: the option prices are compared with their usual level at 15:14", None))
    return out


# ───────────────────────────── the open trade ─────────────────────────────
def _price(sym: str, now: int) -> Optional[float]:
    """The price the engine wrote down when it last looked (every 2 seconds while there is a stop); None when that is old."""
    from app.marketdata.ltp_store import LTPStore
    got = LTPStore.get_with_timestamp(sym)
    return float(got[0]) if got and got[0] and now - got[1] <= PRICE_AGE_S else None


def _supertrend(live, pos) -> Tuple[Optional[dict], Optional[str], Optional[float]]:
    """Beacon's exit on the index: (item, what is missing, index)."""
    L, h = live.lane_of(pos.leg), live.hold
    if L is None or h is None:
        return None, "the day's rules have not taken the trade up yet", None
    slow = bool(h["armed"])
    n, ind = (L["slow"]["n"], L["slow"]["today"].ind) if slow else (L["n"], L["today"].ind)
    c0 = L["today"].ind["c"]
    spot = c0[-1] if c0 else None
    k = _last(ind)
    if k < 0:
        if slow:                                           # (the slow line is first worked out when its next candle closes; nothing is sold on it before)
            return WT._item(f"{n}-minute SuperTrend: read when the next candle closes", None), None, spot
        return None, "SuperTrend is not there yet", spot
    c, st = ind["c"][k], ind["st"][k]
    if not _ok(c, st):
        return None, "SuperTrend is not there yet", spot
    call = pos.side == "CE"
    gone = c < st if call else c > st
    return WT._item(f"BankNifty must stay {'above' if call else 'below'} its {n}-minute SuperTrend {st:,.0f}", not gone, WT._pts(c - st)), None, spot


def hold(sid: str, eng, mgr, legs: List[dict], now: int) -> dict:
    pos = getattr(mgr, "pos", None)
    mine = [t for t in legs if t.get("exit_ts") is None and pos is not None and t["tradingsymbol"] == pos.symbol.replace(" ", "").upper()]
    if eng is None or not mine:
        return _unknown(sid, "the strategy has not taken this trade up in this app (it does from 09:05 on a trading day)", True)
    night = pos.leg in ("weekend", "evening")
    today, at, live = ist_date(now), mod_of(now) - OPEN_MIN, eng.live
    items: List[dict] = []
    missing, used, broke, spot = None, 0.0, False, None

    # the stop and the target
    if pos.sl or pos.tp:
        px = _price(pos.symbol, now)
        if px is None:
            items.append(WT._item(f"SL {pos.sl:,.2f}" if pos.sl else f"TP {pos.tp:,.2f}", None, "price not known"))
            missing = "the option's price is missing or old"
        else:
            got, used, broke = WT._sltp(None, [dict(mine[0], sl=pos.sl, tp=pos.tp, entry_price=pos.entry_px)], {mine[0]["tradingsymbol"]: px})
            items += got
    else:
        items.append(WT._item("no stop: this trade is held until its time", None))

    # Beacon: SuperTrend, and the put's slow exit
    line = None
    if sid == "BB_V3" and not night:
        line, gone, spot = _supertrend(live, pos) if live is not None else (None, "the days before today are still being read", None)
        missing = missing or gone
        if line:
            items.insert(0, line)
        h = live.hold if live is not None else None
        if h is not None and h.get("arm"):
            items.append(WT._item("slow exit armed: the 10-minute SuperTrend decides now" if h["armed"] else
                                  f"slow exit from a close at ₹{h['arm']:,.2f} on", None))

    # the clock
    if sid == "BB_V3":
        armed = bool(live is not None and live.hold and live.hold.get("armed"))      # (15:20 on the slow exit, else on the 15:20 candle's close)
        out_m = mgr._carried_at(pos.leg) if night or pos.carried else (live.eod if live is not None else 365) + (0 if armed else 1)
    else:
        out_m = eng.rules[pos.leg if pos.leg in eng.rules else "evening"]["out"]
    day = eng.next_day if (night and not pos.carried) else eng.day if pos.carried else today
    sale = f"sold at {_hm(out_m)}" + ("" if day == today else f" on {day.strftime('%a')} {day.day} {day.strftime('%b')}" if day else " of the next session")
    items.append(WT._item(sale, None))
    left = out_m - at if day == today else None
    due = left is not None and left <= 0
    if missing and not (pos.leaving or due):
        return _unknown(sid, missing, True, mode="hold", items=items)

    flip = line is not None and line["ok"] is False
    gap = WT._num_of(line["value"]) if line is not None and line.get("value") else None
    near = used >= WT.NEAR_USED or (left is not None and left <= SOON_MIN) or \
        (gap is not None and spot and abs(gap) <= spot * WT.NEAR_PCT / 100)
    status = WT._status("holding", bool(near), bool(pos.leaving or due or broke or flip))
    word = mgr.LEG_WORDS.get(pos.leg, pos.leg)
    head = f"{word} since {WT._since(pos.entry_ts, today)}, {sale}" + (" at the latest" if not night else "")
    if pos.leaving:
        head = f"Being sold now ({mgr.EXIT_WORDS.get(pos.leaving, pos.leaving)}) · {head}"
    out = _out(sid, status, head, mode="hold", items=items, action=", ".join(WT._leg_name(t) for t in mine))
    if live is not None and eng.next_m > 0 and eng.day == today:
        out["as_of_ts"] = eng.ds + (OPEN_MIN + min(eng.next_m, NB)) * 60
    out["meter"] = m = WT.meter_for(out, spot)
    bits = [f"SuperTrend {abs(gap):,.1f} pts away" if not flip else "SuperTrend passed"] if gap is not None else []
    bits += [f"{used * 100:.0f}% of the way to the stop"] if pos.sl else [] if pos.tp else ["no stop"]
    m["reason"] = " · ".join(bits + [sale])
    return out


# ───────────────────────────── for waiting.py ─────────────────────────────
WAIT = {"BB_V3": beacon_wait, "SNX_V1": sphinx_wait}


def explain_wait(sid: str):
    def fn(ctx, now: int, forming_ts: Optional[int]) -> dict:
        try:
            return WAIT[sid](*_engine(sid), now)
        except Exception as e:                             # the engine moved on while it was read, or a fault here: no reading
            return _unknown(sid, "it could not be read just now", fault=f"{type(e).__name__}: {e}"[:200])
    return fn


def explain_open(sid: str):
    def fn(ctx, legs: List[dict], now: int, forming_ts: Optional[int], ltp: Dict[str, float]) -> dict:
        try:
            return hold(sid, *_engine(sid), legs, now)
        except Exception as e:
            return _unknown(sid, "it could not be read just now", True, mode="hold", fault=f"{type(e).__name__}: {e}"[:200])
    return fn
