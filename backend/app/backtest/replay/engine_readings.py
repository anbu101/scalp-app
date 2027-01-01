# backend/app/backtest/replay/engine_readings.py
#
# ── READINESS_BB3_SNX_20261229 ── (TD-417, DEF-403) entry readiness and exit pressure of Beacon (BB_V3) and Sphinx (SNX_V1).
# ── EMBER_F_20270101 ── (TD-438) and of Ember (EMC_V1), Edition F.
"""What the Dashboard's bars say about the strategies whose engines decide minute by minute in this app.

The other explainers (waiting.py) work their strategy out again from stored candles. These read what the running engine
already has: its candles, indicators, gauge, open trade and stop. All of them send real orders, so the rules here are strict:
  * READ ONLY. Nothing of the engine is called that changes it, no lock of it is taken, Kite is never asked. What the engine's
    thread is writing meanwhile is copied first. A fault in here ends in "not known", never in the engine;
  * the rules stay in beacon_core, sphinx_core and ember_core. What they answer (guarded, put_day_ok, morning_signals, gauge_agrees,
    evening_side ...) is asked there. The distances shown beside them are worked out here; test_readings_beacon.py, ..._sphinx.py and
    ..._ember.py hold them against the core's own signals;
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


def _name(sid: str, eng) -> str:
    """── EMBER_F_20270101 ── the index the strategy trades; Ember's changes with the day."""
    return NAME.get(sid) or {"N": "NIFTY", "S": "Sensex"}[eng.live.ix]


def _engine(sid: str):
    """(engine, manager) of this app, None while there is none."""
    if sid == "BB_V3":
        from app.engine.bb_v3 import beacon_runtime as R
        return R.get_bb3_engine(), R.get_bb3_manager()
    if sid == "EMC_V1":   # ── EMBER_F_20270101 ──
        from app.engine.emc import emc_runtime as R
        return R.get_emc_engine(), R.get_emc_manager()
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
    return {"text": text, "ok": bool(ok), "value": value, "far": 0.0 if ok else max(0.0, min(1.0, float(far)))}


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
        code, _, why = str(eng.refused).partition(": ")
        return _blocked(sid, f"no buys {'now' if code == 'EMC_NO_HISTORY' else 'today'}: {why or code}")   # ── EMBER_F_20270101 ── (that one ends by itself when the days are there)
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
        return _unknown(sid, f"no new {_name(sid, eng)} candle since {_hm(m)}")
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


# ───────────────────────────── Ember ─────────────────────────────
# ── EMBER_F_20270101 ── (TD-438) QUIET + = calls are the cheap side, LOUD + = the crowd leans to puts (ember_core). A value is shown from the view of the
# way in it stands beside: "+1.20" of a put says that puts are the cheap side by 1.20.
NEAR_READ = 0.2                    # a pause whose reading is so near to its end counts as near


def calm_before(core, d) -> bool:
    """The morning put's first condition, known before the day begins: yesterday was calm and did not close with a rise."""
    return bool(d.ready and (d.ph - d.pl) / d.u <= core.MORNING_RANGE + core.EPS and d.hour / d.u <= core.MORNING_HOUR + core.EPS)


def ember_conds(core, name: str, d, quiet, loud, share, m: int, cfg: dict, part: str, side: int) -> Dict[str, List[dict]]:
    """The conditions of one way in on one side as they stand at the close of minute m, for each kind of it (one kind is enough). All in place =
    ember_core.signals gives it for that minute, when it is a minute it looks at and the first time of a way in that has only a first time."""
    g, u, px, e, known = 1 - 2 * side, d.u, float(d.c[m]), core.EPS, _ok(quiet[m])
    q, q0 = float(quiet[m]) * g, (float(quiet[m]) if known else 0.0) * g                # (Turn, Trap and Morning put count a missing reading as 0)
    say0 = lambda v: f"{v:+.2f}" if known else "no reading, counts as 0"
    mine, other = ("calls", "puts")[::g]
    over, under = ("over", "under")[::g]
    pts = lambda v: abs(v) / (px * FAR_PCT / 100)
    share_of = lambda v: f"{100 * v:.0f}%"
    if part == "pause":
        need, lim = float(cfg["quiet_in"]), core.PLACE
        a = max(0, m - core.PLACE_BACK)
        lo, hi = float(d.l[a:m].min()), float(d.h[a:m].max())
        at = (px - lo) / max(hi - lo, 1e-9)
        ok = at < lim - e if g > 0 else at > 1 - lim + e
        return {"": [_cond(f"{mine} the cheap side by more than {need:g}", q > need + e, f"{q:+.2f}", (need - q) / need),
                     _cond(f"{name} {under} {share_of(lim if g > 0 else 1 - lim)} of its last {core.PLACE_BACK} minutes", ok, share_of(at), (at - lim if g > 0 else 1 - lim - at) / (1 - lim))]}
    if part == "trend":
        k = (m + 1) // 5 - 1                               # the last finished 5-minute candle
        gap, x, ld, need = float(d.up[k]) * g, (px - d.pc) * g / u, float(loud[m]) * g, float(cfg["loud_in"])
        age = next((5 * (k - j) for j in range(k, 0, -1) if not d.up[j - 1] * g > 0), 999) if gap > 0 else 0      # (a cross that comes next is a new one)
        lim, side_of = core.CROSS_ROOM if age <= core.CROSS_AGE else 0.0, ("above", "below")[side]
        return {"": [_cond(f"5-minute average 7 {over} the 20", gap > 0, _pts(gap * g), pts(gap)),
                     _cond(f"{name} at most {lim:g} usual day ranges {side_of} yesterday's close" if lim else f"{name} not {side_of} yesterday's close, the cross is over {core.CROSS_AGE} minutes old",
                           x <= lim + e, f"{x:+.2f}", x - lim),
                     _cond(f"the crowd leans to {other} by {need:g}", ld >= need - e, f"{ld:+.2f}", need - ld),
                     _cond(f"{mine} not the dear side", q >= -e, f"{q:+.2f}", -q / float(cfg["quiet_in"]))]}
    if part == "turn":
        h, l, c, o, pc = (d.h, d.l, d.c, d.o[0], d.pc) if g > 0 else (-d.l, -d.h, -d.c, -d.o[0], -d.pc)
        calm = _cond(f"{mine} not the dear side by more than {-core.TURN_QUIET:g}", q0 >= core.TURN_QUIET - e, say0(q0), (core.TURN_QUIET - q0) / float(cfg["quiet_in"]))
        edge, out, back = ("high", "low")[side], {}, core.TURN_BACK[1]

        def past(k):
            v = float(c[m] - h[m - k:m].max())
            return _cond(f"{name} closes {over} its {edge} of {k} minutes", v > e, _pts(v * g), pts(v))
        if m >= back:                                      # the day went far one way and comes back (the votes of three windows that lie in one another are the middle one's)
            low, moved = float(l[:m + 1].min()), float(h[m - back:m].max() - l[m - back:m].min()) / u
            far = float(max((o - low) / core.FALL_OPEN, (max(o, pc) - low) / core.FALL_CLOSE)) / u
            out["back"] = [_cond(f"{name} {('fell', 'rose')[side]} far enough before", far >= 1 - e / core.FALL_OPEN / u, f"{share_of(far)} of the way", 1 - far), past(back),
                           _cond(f"still {under} its open", c[m] < o - e, _pts(float(c[m] - o) * g), pts(c[m] - o)),
                           _cond(f"moved {core.TURN_SPAN:g} usual day ranges in {back} minutes", moved >= core.TURN_SPAN - e / u, f"{moved:.2f}", (core.TURN_SPAN - moved) / core.TURN_SPAN), calm]
        s = share[max(0, m - core.SHARE_MIN + 1):m + 1]
        s = s[[_ok(v) for v in s]]
        if len(s):
            most = float(max(s if g > 0 else 1 - s))
            out["money"] = [_cond(f"{other} took {share_of(core.MONEY_SHARE)} of the money of half an hour", most >= core.MONEY_SHARE - e, share_of(most), (core.MONEY_SHARE - most) / (core.MONEY_SHARE - .5)),
                            past(core.MONEY_HIGH), calm]
        return out
    if part == "trap":
        q0 = -q0                                           # calls' side of it
        calm = _cond(f"calls not the cheap side by more than {core.TRAP_QUIET:g}", q0 <= core.TRAP_QUIET + e, say0(q0), (q0 - core.TRAP_QUIET) / float(cfg["quiet_in"]))
        o, pc, r1, out = float(d.o[0]), d.pc, d.r1, {}
        if (o - pc) / u <= -0.1 + e:
            v = px - (pc + .125 * u)
            out["gap"] = [_cond(f"the lower opening is bought back: {name} closes over {pc + .125 * u:,.0f}", v / u >= -e, _pts(v), pts(v)), calm]
        if (o - pc) / u >= 0.2 - e:
            top = float(d.h[:m + 1].max())
            kinds = [[_cond(f"{name} was well over {w} {v:,.0f}", top >= v + .15 * u - e, _pts(top - v - .15 * u), pts(top - v - .15 * u)),
                      _cond("a 3-minute candle closes back under it", px < v - e, _pts(px - v), pts(px - v)), calm] for w, v in (("yesterday's high", d.ph), ("the high of three days", d.high3), ("R1", r1))]
            out["level"] = max(kinds, key=lambda x: _score({"conds": x}))
        top = float(d.h[m - m % 5:m + 1].max())            # of the 5-minute candle that is running
        out["r1"] = [_cond(f"a 5-minute candle reaches R1 {r1:,.0f}", top >= r1 - .03 * u - e, _pts(top - r1 + .03 * u), pts(top - r1 + .03 * u)),
                     _cond("a 5-minute candle closes back under R1", px <= r1 - .05 * u + e, _pts(px - r1 + .05 * u), pts(px - r1 + .05 * u)), calm]
        return out
    q0 = -q0
    return {"": [_cond(f"calls not the cheap side by more than {core.MORNING_QUIET:g}", q0 <= core.MORNING_QUIET + e, say0(q0), (q0 - core.MORNING_QUIET) / float(cfg["quiet_in"]))]}


def _ember_way(core, live, m: int, part: str, side: int, E: dict, dark: str) -> dict:
    """One way in on one side, for the next minute. E = today's signals so far, dark = why there is no reading."""
    from app.engine.emc.ember_engine import BUY_TRIES
    from app.engine.emc.ember_live import SAY_WAY
    d, q, l, book, cfg, hm, nxt, last = live.d, live.quiet, live.loud, live.book, live.cfg, core.hm, m + 1, core.mm(live.cfg["last_signal"])
    name = SAY_WAY[part] + ("" if part in ("trap", "morning") else (" call", " put")[side])
    gave = next((z for z in sorted(E) if (part, side) in E[z]), None)
    candle = lambda first, n, q: q + (first - q) % n       # (the next minute a candle of n minutes closes with)
    tried = live.standing(part, side)
    if tried is not None and tried["fails"] >= BUY_TRIES and tried["last"] >= m:
        no = f"its buy did not go through {BUY_TRIES} times, this signal is left alone"
    elif part == "pause":
        no = "had its trade of the day" if book.full(part, side) else f"from {hm(core.PLACE_BACK)} on" if nxt < core.PLACE_BACK else None
    elif part == "trend":
        n, lost = book.count.get((part, 0), 0) + book.count.get((part, 1), 0), book.losing.get(part, 0)
        no = f"no more today, {f'{lost} lost' if lost >= core.TREND_LOSERS else f'{n} trades'} already" if book.full(part, side) else \
            f"from {hm(core.TREND_FROM + 4)} on" if nxt < core.TREND_FROM + 4 else f"none after {cfg['last_signal']}" if candle(4, 5, nxt) > last else None
    elif part == "turn":
        no = f"its signal of the day was at {hm(gave)}" if gave is not None else f"from {hm(core.TURN_FROM)} on" if nxt < core.TURN_FROM else f"none after {hm(core.TURN_UNTIL)}" if nxt > core.TURN_UNTIL else None
    elif part == "trap":
        no = f"no more today, {core.TRAP_MAX} trades already" if book.full(part, side) else None
    else:
        ask = next((z for z in core.MORNING_AT if z >= nxt), None)
        no = "only on the day the contract ends" if d.left else "none today, yesterday was not a calm day" if not calm_before(core, d) else f"its signal was at {hm(gave)}" if gave is not None else \
            f"decided by {hm(core.MORNING_AT[-1])}" if ask is None else None
    if no:
        return _path(name, no=no)
    if (part in ("pause", "trend") and not _ok(q[m])) or (part == "trend" and not _ok(l[m])):
        return _path(name, unknown=dark)
    see = lambda z: ember_conds(core, {"N": "NIFTY", "S": "Sensex"}[live.ix], d, q, l, live.share, z, cfg, part, side)
    alts = see(m)
    if part == "trap":                                     # each of its three kinds has a first time only, and its own hours
        had = {k for z in core._traps(d, m) for k, x in see(z).items() if all(c["ok"] for c in x[:-1])}
        shut = {"gap": nxt > 135 or bool(((d.c[:m + 1] - d.pc) / d.u >= .125 - core.EPS).any()), "level": candle(8, 3, max(nxt, 8)) > last, "r1": candle(4, 5, max(nxt, 14)) > min(195, last)}
        alts = {k: x for k, x in alts.items() if k not in had and not shut[k]}
        if not alts:
            return _path(name, no="none of its three kinds can come any more today")
    if part == "turn" and not alts:
        return _path(name, unknown=dark)
    ways = [_path(name, conds=x + ([_cond(f"decided at {hm(ask)}", False, f"in {ask - m} min", (ask - m) / FAR_MIN)] if part == "morning" else [])) for x in alts.values()]
    return max(ways, key=_score)


def ember_wait(eng, mgr, now: int) -> dict:
    from app.engine.emc import ember_core as core
    shut = _closed_door("EMC_V1", eng, mgr, now)
    if shut:
        return shut
    live, m = eng.live, eng.next_m - 1
    d, cfg, lost = live.d, live.cfg, sum(live.book.losing.values())
    if m + 1 > core.mm(cfg["last_signal"]):
        return _blocked("EMC_V1", f"no new trades after {cfg['last_signal']}")
    if live.book.done:
        return _blocked("EMC_V1", f"nothing more is bought today, {lost} trades lost already")
    if not d.ready or not _ok(d.c[m]):
        return _unknown("EMC_V1", "the first minutes of the day are being read")
    E, dark = core.signals(d, live.quiet, live.loud, live.share, cfg, live.parts, upto=m), eng.waits_for() or "the reading of the option prices is missing"
    puts = d.left <= int(cfg["put_left"])
    paths = [_ember_way(core, live, m, p, s, E, dark) for p in live.parts for s in ((1,) if p in ("trap", "morning") else (0, 1)) if s == 0 or puts]
    if not puts and live.parts:
        paths.append(_path("Puts", no=f"only with at most {cfg['put_left']} sessions left to the expiry, today {d.left}"))
    return _entry("EMC_V1", paths, **_told(eng, live, m))


def _ember_lines(eng, live, pos) -> Tuple[List[dict], Optional[str], Optional[float], bool, List[str]]:
    """Ember's sales that the index, the reading and the averages decide: (what has to hold, what is missing, the index now, is one of them near, the same in short)."""
    from app.engine.emc import ember_core as core
    h, m, name = live.hold, eng.next_m - 1, {"N": "NIFTY", "S": "Sensex"}[live.ix]
    if h is None:
        return [], "the day's rules have not taken the trade up yet", None, False, []
    part, g, lv = h["leg"], 1 - 2 * h["side"], live.levels()
    spot, stop, goal, items, near, say = lv["index_now"], lv["index_stop"], lv["index_target"], [], False, []
    if part in ("pause", "trend", "trap"):
        if stop is None or not _ok(stop, spot):
            return items, f"the {name} price at its signal is missing", spot, near, say
        gap = spot - stop
        items.append(WT._item(f"{name} must stay {('above', 'below')[h['side']]} {stop:,.0f}", bool(gap * g > core.EPS * live.u), WT._pts(gap)))
        near = bool(abs(gap) <= spot * WT.NEAR_PCT / 100)
        say.append(f"{name} {abs(gap):,.1f} pts from its mark" if gap * g > 0 else f"{name} is at its mark")
    if goal is not None:
        items.append(WT._item(f"{name} closes at {goal:,.0f} or {('higher', 'lower')[h['side']]}: sold, far enough", None, f"{abs(goal - spot):,.1f} pts to go"))
    if part == "pause":
        v, need = float(live.quiet[m]) * g, float(live.cfg["quiet_out"])
        if not _ok(v):
            return items, eng.waits_for() or "the reading of the option prices is missing", spot, near, say
        items.append(WT._item(f"{('calls', 'puts')[h['side']]} must stay the cheap side by {need:g}", v >= need - core.EPS, f"now {v:+.2f}"))      # ("now": a reading is no distance)
        near = near or v - need <= NEAR_READ
        say.append(f"cheap side {v:+.2f}, sold under {need:g}")
    k = (m + 1) // 5 - 1
    if part == "trend" and k >= 0:
        gap = float(live.d.up[k])
        if not _ok(gap):
            return items, "the 5-minute averages are missing", spot, near, say
        items.append(WT._item(f"5-minute average 7 must stay {('over', 'under')[h['side']]} average 20", not gap * g < 0, WT._pts(gap)))
        near = near or abs(gap) <= spot * WT.NEAR_PCT / 100
        say.append(f"averages {abs(gap):,.1f} pts apart" if not gap * g < 0 else "averages crossed back")
    return items, None, spot, near, say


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
    lines, close_by, say = [line] if line else [], False, []
    if sid == "EMC_V1" and not pos.carried:   # ── EMBER_F_20270101 ── Ember: the index, the reading of the option prices, the averages
        lines, gone, spot, close_by, say = _ember_lines(eng, live, pos) if live is not None else ([], "the days before today are still being read", None, False, [])
        missing = missing or gone
        items[:0] = lines

    # the clock
    if sid == "EMC_V1":
        out_m = eng._out_by(pos)
    elif sid == "BB_V3":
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

    flip = any(i["ok"] is False for i in lines)
    gap = WT._num_of(line["value"]) if line is not None and line.get("value") else None
    near = used >= WT.NEAR_USED or close_by or (left is not None and left <= SOON_MIN) or \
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
    bits = [f"SuperTrend {abs(gap):,.1f} pts away" if not flip else "SuperTrend passed"] if gap is not None else say
    bits += [f"{used * 100:.0f}% of the way to the stop"] if pos.sl else [] if pos.tp else ["no stop"]
    m["reason"] = " · ".join(bits + [sale])
    return out


# ───────────────────────────── for waiting.py ─────────────────────────────
WAIT = {"BB_V3": beacon_wait, "SNX_V1": sphinx_wait, "EMC_V1": ember_wait}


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
