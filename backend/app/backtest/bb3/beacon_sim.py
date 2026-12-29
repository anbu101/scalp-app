# backend/app/backtest/bb3/beacon_sim.py
#
# ── BB3_BACKTEST_20261226 ── (TD-370) BB_V3 "Beacon": the day-by-day simulation over loaded data.
"""BB_V3 "Beacon" backtest simulation (no database, no app state).

Input: a list of sessions, each a dict
    date (datetime.date), epoch (00:00 IST of the day, seconds),
    spot  {minute: (o, h, l, c)}             BankNifty index, 09:15..15:29
    expiry 'YYYY-MM-DD'                       the current monthly contract of the day
    opt   {(strike, 'CE'|'PE'): {minute: (o, h, l, c, volume)}}   that contract's candles
Sessions with fewer than 300 index candles are left out by the caller (they do not count for the
day levels either). A session with no option candles still counts for the index levels.

Fills. A resting stop fills at the stop, or at the minute's open when it opened through it. The rest has two ways:

live=True (── LIVE_FILL_20261229 ── what the runner uses unless the settings say otherwise), the moment the live engine trades:
  * a decision at the close of minute m buys at the open of the first minute m + 1 .. m + 5 the option traded in
  * the stop counts from the buying minute on (its low comes after its open)
  * a planned exit at minute q sells at the open of the first minute q .. q + 15 the option traded in, before a stop met later
    in q; without one, at a value worked out from the opens of minute q, see modelled()
  * after a stop in minute q the next buy is minute q + 1's: the signal acted on at the start of q found the option still held
  * the weekend call the same way; one whose strike is not stored the next session is sold at the worked-out value
live=False, as the study priced them (runs from before 29 Dec 2026): the same decisions at the CLOSE of those minutes, up to a
minute after the live engine has traded; the stop counts from the minute after the buy.
"""
import math
from datetime import date
from statistics import median

from app.engine.bb_v3 import beacon_core as core
from app.engine.bb_v3.beacon_core import NB, mm

MIN_CANDLES = 300              # a session with fewer index candles is left out (and does not count for the levels)


def _traded(c, at=3):
    """Did the option trade in this candle? at: the price that must be there, 3 the close, 0 the open."""
    return c is not None and (c[4] or 0) > 0 and c[at] is not None and math.isfinite(c[at])


class Chain:
    def __init__(self, s):
        self.s = s; self.opt = s.get("opt") or {}

    def has(self, K, side):
        return (K, side) in self.opt

    def cell(self, K, side, q):
        a = self.opt.get((K, side))
        return a.get(q) if a else None

    def px(self, K, side, m, fwd=4):
        a = self.opt.get((K, side))
        if not a:
            return None
        for q in range(m, min(m + fwd + 1, NB)):
            c = a.get(q)
            if _traded(c):
                return float(c[3])
        return None

    def open_px(self, K, side, m, fwd=15):
        a = self.opt.get((K, side))
        if not a:
            return None, None
        for q in range(m, min(m + fwd + 1, NB)):
            c = a.get(q)
            if _traded(c, 0):
                return float(c[0]), (None if q == m else "late")
        return None, None

    def first_open(self, K, side, m, wait=4):
        """── LIVE_FILL_20261229 ── the first minute m .. m + wait the option traded in, or None."""
        return next((q for q in range(m, min(m + wait + 1, NB)) if _traded(self.cell(K, side, q), 0)), None)

    def seen_px(self, K, side, m):
        """── LIVE_FILL_20261229 ── the price known at the start of minute m: its open, else the last close of the two minutes before."""
        c = self.cell(K, side, m)
        if _traded(c, 0):
            return float(c[0])
        return next((float(c[3]) for c in (self.cell(K, side, q) for q in (m - 1, m - 2)) if _traded(c)), None)

    def quote(self, side, m):
        def f(K):
            c = self.cell(K, side, m)
            if not _traded(c):
                return None
            return float(c[3]), float(c[4] or 0)
        return f


def _bs(S, K, T, v, call):
    if T <= 0 or v <= 0:
        return max(0.0, (S - K) if call else (K - S))
    d1 = (math.log(S / K) + .5 * v * v * T) / (v * math.sqrt(T)); d2 = d1 - v * math.sqrt(T)
    n = lambda x: .5 * (1 + math.erf(x / math.sqrt(2)))
    return S * n(d1) - K * n(d2) if call else K * n(-d2) - S * n(-d1)


def _vol(S, k, T, call, price, lo=.02, hi=2.0):
    """The volatility at which a strike is worth this price."""
    v = (lo + hi) / 2
    for _ in range(50):
        v = (lo + hi) / 2
        if _bs(S, k, T, v, call) > price:
            hi = v
        else:
            lo = v
    return v


def future(ch, S, q, at=3):
    """── BB3_DEEP_EXIT_20261226 ── (DEF-323) What the options of this expiry are priced on: strike + call - put, the
    middle value of the strikes within 300 points of the index where both traded in minute q. None below three.
    at: 3 the closes of the minute, 0 its opens."""
    v = []
    for (k, sd) in ch.opt:
        if sd == "CE" and abs(k - S) <= 300:
            a, b = ch.cell(k, "CE", q), ch.cell(k, "PE", q)
            if _traded(a, at) and _traded(b, at):
                v.append(k + float(a[at]) - float(b[at]))
    return median(v) if len(v) >= 3 else None


def modelled(ch, spot_c, K, side, q, at=3):
    """Value of a strike that has no candle around minute q (a winner more than ten strikes in the money has left
    Dhan's history).
    ── BB3_DEEP_EXIT_20261226 ── (DEF-323) From the future, by put-call parity: a put is worth strike - future + the call at
    that strike (a call the mirror), and that far option takes the volatility of the nearest one of its side that
    traded. On 11,572 known prices this is closer than the study's rule, which priced the strike from the index and
    came out too high, most on puts. The study's rule (volatility of the nearest strike of the same side, on the index)
    stays for a minute without three call-and-put pairs near the money.
    ── LIVE_FILL_20261229 ── at=0: from the opens of minute q (spot_c = the index opens), so from nothing later than the sale."""
    s = ch.s; S = float(spot_c[q]); call = side == "CE"
    T = max((date.fromisoformat(s["expiry"]) - s["date"]).days + (NB - q) / NB, .02) / 365
    fut = future(ch, S, q, at)
    if fut is not None:
        far = [(abs(k - K), k, float(c[at])) for k, c in ((k, ch.cell(k, "PE" if call else "CE", q))
                                                         for (k, sd) in ch.opt if sd != side) if _traded(c, at)]
        _, k0, p0 = min(far)                              # never empty: future() found pairs
        v = _vol(fut, k0, T, not call, p0, .01, 3.0)
        return max(.05, ((fut - K) if call else (K - fut)) + _bs(fut, K, T, v, not call))
    near = []
    for (k, sd) in ch.opt:
        if sd != side:
            continue
        p0 = ch.px(k, side, q, fwd=2) if at == 3 else ch.seen_px(k, side, q)
        if p0 is not None and p0 > max(0.0, (S - k) if call else (k - S)) + 1:
            near.append((abs(k - K), k, p0))
    if not near:
        return max(.05, (S - K) if call else (K - S))
    _, k0, p0 = min(near)
    return max(.05, _bs(S, K, T, _vol(S, k0, T, call, p0), call))


def exit_px(ch, spot_c, K, side, q):
    b = ch.px(K, side, q)
    if b is not None:
        return b, None
    b = ch.px(K, side, q, fwd=15)
    if b is not None:
        return b, "late"
    return modelled(ch, spot_c, K, side, q), "modelled"


def _open_exit(ch, spot_o, K, side, q):
    """── LIVE_FILL_20261229 ── a sale at the start of minute q. spot_o: the index opens."""
    b, how = ch.open_px(K, side, q)
    if b is not None:
        return b, how
    return modelled(ch, spot_o, K, side, q, at=0), "modelled"


def walk(ch, spot_c, K, side, mi, mo, stop_frac, slow, slow_dir, eod, live=False, worst=False):
    """Hold strike K bought at minute mi until the planned exit mo, the stop, or the slow exit.
    spot_c: the index closes, with live the index opens (only a worked-out price reads them).
    slow_dir(q) -> True / False / None: the n-minute spot candle completed at minute q closed above
    its SuperTrend. -> (entry, exit, exit minute, reason, how, entry minute) or None."""
    if live:
        mi = ch.first_open(K, side, mi)                   # ── LIVE_FILL_20261229 ── as long as the study's fill waits
        if mi is None or mi >= mo:
            return None
        px = float(ch.cell(K, side, mi)[0])
    else:
        px = ch.px(K, side, mi)
    if px is None:
        return None
    XP = _open_exit if live else exit_px
    h = core.Hold(px, stop_frac, slow, plan_exit=mo, eod=eod)
    res = None
    for q in range(mi + (0 if live else 1), NB):
        c = ch.cell(K, side, q)
        cnd = (c[0], c[1], c[2], c[3]) if _traded(c) else None
        if live and q == mi:
            if cnd is not None and h.stop is not None and cnd[2] <= h.stop:
                res = (h.stop, q, "stop", None); break
            continue
        r = None
        if live:   # ── BB3_PAPER_20261226 ── a sale at the open of q comes before a stop met later in q (the live engine's order)
            if not h.armed and h.plan_exit is not None and q >= h.plan_exit:
                r = ("time", None, h.plan_exit)
            elif h.armed and h.eod is not None and q >= h.eod:
                r = ("time", None, h.eod)
        if r is None:
            r = h.step(q, cnd)
        if r is None and slow and (q + 1) % slow[1] == 0:
            r = h.slow_bar(q, slow_dir(q))
        if r is not None:
            why, price, qx = r
            if price is not None:
                res = (price, qx, why, None)
            else:
                b, fb = XP(ch, spot_c, K, side, qx); res = (b, qx, why, fb)
            break
    if res is None:
        b, fb = XP(ch, spot_c, K, side, mo); res = (b, mo, "time", fb)
    b, qx, why, fb = res
    if worst:
        c = ch.cell(K, side, mi)
        if c is not None and (c[4] or 0) > 0:
            px = float(c[1])
        c = ch.cell(K, side, qx)
        if why != "stop" and c is not None and (c[4] or 0) > 0:
            b = float(c[2])
    return px, b, qx, why, fb, mi


def run(sessions, cfg=None, slip=2.0, qty=300, charges=None, late=0, live=False, worst=False,
        start=None, end=None, progress=None, cancelled=None, held_into=None):
    """-> dict(trades=[...], skipped={reason: count}, days=n, cancelled=bool).
    cfg: the core's (nested) settings. charges(entry, exit, qty) -> rupees. Trades open on sessions
    from start to end; sessions before start only warm the indicators up, and the session after end
    only closes a weekend call.
    ── VPS_PARITY_20261229 ── held_into = the session after the last one given: a weekend call bought on that last
    day comes back as why "open", with no sale. None (every normal run) = it is left out, as before."""
    cfg = core.merged(cfg)
    days = [core.clean_day(s["spot"]) for s in sessions]
    keep = [i for i, d in enumerate(days) if d is not None and d["n"] >= MIN_CANDLES]
    sessions = [sessions[i] for i in keep]; days = [days[i] for i in keep]
    lv = core.day_levels(days)
    eod = mm(cfg["eod"])
    N = len(sessions)
    skipped = {}

    def skip(why):
        skipped[why] = skipped.get(why, 0) + 1

    def ts(i, m):
        return sessions[i]["epoch"] + (555 + m) * 60

    def mk(i, j, K, off, a, b, fb, m_in, m_out, leg, side, why, first):
        """first: the minute the order goes in; m_in: the one it was filled in."""
        ii = days[i]["o" if live else "c"]; io = days[j]["o" if live and why != "stop" else "c"]
        bi, so = a + slip, max(.05, b - slip)
        chg = float(charges(bi, so, qty)) if charges else 0.0
        return {"day": sessions[i]["date"], "exit_day": sessions[j]["date"], "entry_ts": ts(i, m_in),
                "exit_ts": ts(j, m_out), "raw_in": a, "raw_out": b, "entry_price": bi, "exit_price": so,
                "strike": K, "off": off, "charges": chg, "gross": (so - bi) * qty,
                "net": (so - bi) * qty - chg, "fallback": fb, "leg": leg, "side": side, "why": why,
                "expiry": sessions[i]["expiry"], "qty": qty,
                "from_ts": ts(i, first), "free_ts": ts(j, m_out) + (60 if live and why == "stop" else 0),
                "idx_in": ii[min(m_in, NB - 1)], "idx_out": io[min(m_out, NB - 1)]}

    # indicators first (index only), then the sessions one by one, so at most two option chains are in memory
    lanes = []
    for lane, side, leg in (("calls", "CE", "call"), ("puts", "PE", "put")):
        p = cfg[lane]
        if not p.get("on"):
            continue
        n = int(p["n"])
        ser = core.Series(n)
        for d in days:
            ser.add_day(d)
        ind = ser.lane(int(p["bb_len"]), float(p["bb_k"]), int(p["rsi_len"]), int(p["st_len"]), float(p["st_mult"]))
        slow = sser = sst = None
        if side == "PE" and p.get("slow_arm_pct"):
            sn = int(p["slow_n"]); slow = (float(p["slow_arm_pct"]) / 100.0, sn)
            sser = core.Series(sn)
            for d in days:
                sser.add_day(d)
            sst = sser.st_only(int(p["slow_st_len"]), float(p["slow_st_mult"]))
        stop_frac = (float(p["stop_pct"]) / 100.0) if p.get("stop_pct") else None
        lanes.append((p, side, leg, n, ser, ind, slow, sser, sst, stop_frac))
    w = cfg["weekend"]
    em = mm(cfg["eod"]); bm = mm(w["buy"]); sm = mm(w["sell"])
    cache = {}

    def chain(i):
        if i not in cache:
            for k in [k for k in cache if k < i - 1]:
                del cache[k]
            o = sessions[i].get("opt")
            cache[i] = Chain(dict(sessions[i], opt=(o() if callable(o) else o) or {}))
        return cache[i]

    cand, unsold = [], []
    stopped = False
    for i in range(N):
        if cancelled and cancelled():
            stopped = True
            break
        if progress:
            progress(i, N)
        if (start and sessions[i]["date"] < start) or (end and sessions[i]["date"] > end):
            continue
        for p, side, leg, n, ser, ind, slow, sser, sst, stop_frac in lanes:
            sigs = core.lane_day(ind, ser.start[i], NB // n, n, side, lv[i], p, eod)
            if not sigs:
                continue
            if side == "PE" and not core.put_day_ok(cfg, lv[i]):
                continue
            ch = chain(i)
            if not ch.opt:
                skip("no option candles"); continue
            sdir = None
            if slow:
                k0 = sser.start[i]

                def sdir(q, k0=k0, sst=sst, sn=slow[1]):
                    bb = (q + 1) // sn - 1
                    if bb < 0:
                        return None
                    st = sst["st"][k0 + bb]; c = sst["c"][k0 + bb]
                    return None if st != st else c > st
            for sg in sigs:
                a, b = sg["sig"], sg["exit"]
                k = core.pick_strike(days[i]["c"][a], side, ch.quote(side, a), float(p["cap"]), cfg["pick"])
                if k is None:
                    skip("no option under the price ceiling with volume"); continue
                K, off = k
                mi = a + 1 + late; mo = min(b + 1 + late, NB - 1)
                wk = walk(ch, days[i]["o" if live else "c"], K, side, mi, mo, stop_frac, slow, sdir, eod, live=live, worst=worst)
                if wk is None:
                    skip("option not traded after the signal"); continue
                px, bx, qx, why, fb, m_in = wk
                t = mk(i, i, K, off, px, bx, fb, m_in, qx, leg, side, why, mi)
                t["shadow"] = core.guarded(cfg, a); t["sigm"] = a
                cand.append(t)
        to = sessions[i].get("sold_in")                   # ── INDEX_RECORDER_20261229 ── the next trading day, when it is not stored
        if to is not None:
            if core.weekend_ok(cfg, days[i], lv[i], (to - sessions[i]["date"]).days, str(sessions[i].get("expiry") or "") < to.isoformat()):
                unsold.append(sessions[i]["date"])
                if i + 1 < N:
                    skip("weekend call: the next session is not stored")
            if i + 1 < N:                                 # never sold on a later day
                continue
        still = held_into is not None and i + 1 == N and held_into > sessions[i]["date"]      # ── VPS_PARITY_20261229 ──
        if w.get("on") and (i + 1 < N or still):
            gap = ((held_into if still else sessions[i + 1]["date"]) - sessions[i]["date"]).days
            exp_change = (str(sessions[i].get("expiry") or "") < held_into.isoformat() if still
                          else sessions[i].get("expiry") != sessions[i + 1].get("expiry"))
            if core.weekend_ok(cfg, days[i], lv[i], gap, exp_change):
                ch, ch2 = chain(i), None if still else chain(i + 1)
                if not ch.opt or not (still or ch2.opt):
                    unsold += [sessions[i]["date"]] if ch.opt else []
                    skip("weekend call: no option candles"); continue
                k = core.pick_strike(days[i]["c"][em], "CE", ch.quote("CE", em), float(w["cap"]), cfg["pick"])
                if k is None:
                    skip("weekend call: no option under the price ceiling"); continue
                K, off = k
                mi = m_in = bm + late
                if live:                                  # ── LIVE_FILL_20261229 ── the opens, and no look at what is stored tomorrow
                    m_in = ch.first_open(K, "CE", mi)
                    px = None if m_in is None else float(ch.cell(K, "CE", m_in)[0])
                else:
                    px = ch.px(K, "CE", mi)
                if px is None or not (live or still or ch2.has(K, "CE")):
                    skip("weekend call: not traded"); continue
                if still:                                 # ── VPS_PARITY_20261229 ── bought, not sold yet
                    cand.append({"day": sessions[i]["date"], "exit_day": None, "entry_ts": ts(i, m_in), "exit_ts": None, "raw_in": px,
                                 "raw_out": None, "entry_price": px + slip, "exit_price": None, "strike": K, "off": off, "charges": 0.0,
                                 "gross": 0.0, "net": 0.0, "fallback": None, "leg": "weekend", "side": "CE", "why": "open",
                                 "expiry": sessions[i]["expiry"], "qty": qty, "from_ts": ts(i, mi), "free_ts": ts(i, NB),
                                 "idx_in": days[i]["o" if live else "c"][min(m_in, NB - 1)], "idx_out": None, "shadow": False, "sigm": em})
                    continue
                if live:
                    q, fb = _open_exit(ch2, days[i + 1]["o"], K, "CE", sm + late)
                else:
                    q, fb = exit_px(ch2, days[i + 1]["c"], K, "CE", sm + late)
                if worst:
                    c = ch.cell(K, "CE", m_in)
                    if c is not None and (c[4] or 0) > 0:
                        px = float(c[1])
                    c = ch2.cell(K, "CE", sm + late)
                    if c is not None and (c[4] or 0) > 0:
                        q = float(c[2])
                t = mk(i, i + 1, K, off, px, q, fb, m_in, sm + late, "weekend", "CE", "time", mi)
                t["shadow"] = False; t["sigm"] = em
                cand.append(t)
    cand.sort(key=lambda t: t["from_ts"])
    book = core.Book(cfg); res = []
    for t in cand:
        if t["shadow"]:
            continue
        if not book.free(t["from_ts"]):
            continue
        if not book.allowed(t["leg"], t["day"]):
            continue
        res.append(t); book.opened(t["free_ts"]); book.closed(t["leg"], t["day"], t["net"])
    return {"trades": res, "skipped": skipped, "days": N, "cancelled": stopped,
            "watched": sum(1 for t in cand if t["shadow"]), "unsold": unsold}
