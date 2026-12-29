# backend/app/engine/bb_v3/beacon_live.py
#
# ── BB3_PAPER_20261226 ── (TD-370) BB_V3 "Beacon": one live session, decided minute by minute.
"""BB_V3 "Beacon" - one live session, decided minute by minute (pure: no broker, no clock, no app).

The engine feeds the BankNifty index's completed 1-minute candles of today in order, and after each
one asks what to do now. Every decision is taken by beacon_core's functions on the candles the
backtest uses (the sessions before today, then today so far), so a signal, its lane exit, the put's
slow exit, the square-off and the weekend call are the backtest's own.

Timing. step(m) is called when minute m has completed, i.e. at the START of minute m + 1, and its
actions are done at once. The backtest prices the same action at the OPEN of minute m + 1, the
price this engine meets (LIVE_FILL_20261229; its older way, still a setting there, at the close of m + 1):
  entry      a signal on the candle that ends with minute a       -> buy at the start of a + 1
  lane exit  the candle ending with m closes past its SuperTrend   -> sell at the start of m + 1
  slow exit  the 10-minute candle ending with m closes above ST    -> sell at the start of m + 1
  square-off 15:20: a put on its slow exit sells at 15:20, any other trade at 15:21
  weekend    decided on the 15:20 candle, bought at the start of 15:21, sold at the start of 09:20
             of the next session
  stop       the engine watches the option's price and sells at or under the stop
"""
import copy
import math

from app.engine.bb_v3 import beacon_core as core
from app.engine.bb_v3.beacon_core import NAN, NB, mm

MIN_CANDLES = 300              # a session with fewer index candles does not count (as in the backtest)
LEGS = ("call", "put", "weekend")


class _Wilder:
    """beacon_core.wilder() one value at a time: NaN until p values, then their mean, then (v (p - 1) + x) / p."""

    def __init__(self, p):
        self.p, self.buf, self.v = int(p), [], NAN

    def push(self, x):
        if self.v != self.v:
            self.buf.append(x)
            if len(self.buf) == self.p:
                self.v = sum(self.buf) / self.p
                self.buf = []
            return self.v
        self.v = (self.v * (self.p - 1) + x) / self.p
        return self.v


class Track:
    """A lane's indicators over a run of candles, one candle at a time, with beacon_core's own arithmetic in
    its own order (bit for bit the values of bollinger(), rsi() and supertrend() over the same run). bb_len
    None = SuperTrend only (the put's slow exit)."""

    def __init__(self, st_len, st_mult, bb_len=None, bb_k=None, rsi_len=None):
        self.k = 0
        self.last = None
        self.bb_len, self.bb_k = (int(bb_len), float(bb_k)) if bb_len else (None, None)
        self.win = []
        self.up = _Wilder(rsi_len) if rsi_len else None
        self.dn = _Wilder(rsi_len) if rsi_len else None
        self.atr = _Wilder(st_len)
        self.st_len, self.st_mult = int(st_len), float(st_mult)
        self.fu, self.fl, self.dr = math.inf, -math.inf, 1

    def push(self, h, l, c):
        """-> (ub, lb, rsi, st) of this candle (NaN while warming)."""
        k, pc = self.k, (c if self.k == 0 else self.last)
        ub = lb = r = st = NAN
        if self.bb_len:
            n = self.bb_len
            self.win.append(c)
            if len(self.win) > n:
                del self.win[0]
            if k >= n - 1:
                m = sum(self.win) / n
                sd = math.sqrt(max(sum((v - m) ** 2 for v in self.win) / n, 0.0))
                ub, lb = m + self.bb_k * sd, m - self.bb_k * sd
        if self.up is not None:
            ch = 0.0 if k == 0 else c - pc
            u, d = self.up.push(max(ch, 0.0)), self.dn.push(max(-ch, 0.0))
            r = NAN if (u != u or d != d) else 100.0 - 100.0 / (1.0 + u / max(d, 1e-9))
        a = self.atr.push(max(h - l, abs(h - pc), abs(l - pc)))
        if k >= self.st_len:
            mid = (h + l) / 2.0
            u_, l_ = mid + self.st_mult * a, mid - self.st_mult * a
            self.fu = u_ if (u_ < self.fu or pc > self.fu) else self.fu
            self.fl = l_ if (l_ > self.fl or pc < self.fl) else self.fl
            if c > self.fu and self.dr < 0:
                self.dr = 1
            elif c < self.fl and self.dr > 0:
                self.dr = -1
            st = self.fl if self.dr > 0 else self.fu
        self.last = c
        self.k += 1
        return ub, lb, r, st


class _Today:
    """A Track over the sessions before today, carried on over today's bars as they complete. When an earlier
    bar of today comes out different (a candle that arrived late), today is worked out again from the start."""

    def __init__(self, base, n):
        self.base, self.n = base, n
        self.bars, self.track, self.ind = [], copy.deepcopy(base), {"ub": [], "lb": [], "rsi": [], "st": [], "c": []}

    def upto(self, day, nb):
        hh, ll, cc = core.bars_of(day, self.n)
        want = list(zip(hh[:nb], ll[:nb], cc[:nb]))
        if want[:len(self.bars)] != self.bars:
            self.bars, self.track = [], copy.deepcopy(self.base)
            self.ind = {"ub": [], "lb": [], "rsi": [], "st": [], "c": []}
        for b in want[len(self.bars):]:
            ub, lb, r, st = self.track.push(*b)
            for key, v in (("ub", ub), ("lb", lb), ("rsi", r), ("st", st), ("c", b[2])):
                self.ind[key].append(v)
            self.bars.append(b)
        return self.ind


class LiveDay:
    """One session. add() each completed index minute, then step() it; bought() / sold() report fills;
    option_minute() feeds the held option's completed candles (the put's slow exit arms on them)."""

    def __init__(self, cfg=None, prior=(), *, next_gap_days=None, expires_before_next=False):
        self.cfg = c = core.merged(cfg)
        self.prior = [d for d in prior if d is not None and d["n"] >= MIN_CANDLES]
        self.eod = mm(c["eod"])
        w = c["weekend"]
        self.bm, self.sm = mm(w["buy"]), mm(w["sell"])
        self.next_gap_days = next_gap_days
        self.expires_before_next = bool(expires_before_next)
        self.rows = {}
        self.last = -1
        self.hold = None
        self.losing = {leg: 0 for leg in LEGS}
        self.weekend = None               # the weekend call's decision: None / {"sig", "spot"} / "done"
        self.seen = []                    # (minute, what) the engine shows and logs
        self.lanes = []
        for key, side, leg in (("calls", "CE", "call"), ("puts", "PE", "put")):
            p = c[key]
            if not p.get("on"):
                continue
            n = int(p["n"])
            base = Track(int(p["st_len"]), float(p["st_mult"]), int(p["bb_len"]), float(p["bb_k"]), int(p["rsi_len"]))
            for d in self.prior:
                for b in zip(*core.bars_of(d, n)):
                    base.push(*b)
            slow = None
            if side == "PE" and p.get("slow_arm_pct"):
                sn = int(p["slow_n"])
                sb = Track(int(p["slow_st_len"]), float(p["slow_st_mult"]))
                for d in self.prior:
                    for b in zip(*core.bars_of(d, sn)):
                        sb.push(*b)
                slow = {"arm": float(p["slow_arm_pct"]) / 100.0, "n": sn, "today": _Today(sb, sn)}
            self.lanes.append({"p": p, "side": side, "leg": leg, "n": n, "today": _Today(base, n), "slow": slow,
                               "stop": (float(p["stop_pct"]) / 100.0) if p.get("stop_pct") else None,
                               "sigs": []})

    # ── input ──
    def add(self, m, ohlc):
        if 0 <= m < NB and ohlc is not None:
            self.rows[int(m)] = tuple(ohlc)

    def today(self):
        return core.clean_day(self.rows)

    def levels(self):
        d = self.today()
        return None if d is None else core.day_levels(self.prior + [d])[-1]

    def lane_of(self, leg):
        return next((L for L in self.lanes if L["leg"] == leg), None)

    # ── fills ──
    def bought(self, leg, side, sig, price, minute, carried=False):
        """A position was opened at minute `minute` (the backtest's entry minute) for the signal of minute sig."""
        L = self.lane_of(leg)
        stop = L["stop"] if (L is not None and leg != "weekend") else None
        slow = L["slow"] if (L is not None and leg == "put") else None
        px = float(price)
        self.hold = {"leg": leg, "side": side, "sig": int(sig), "entry": px, "minute": int(minute),
                     "stop": px * (1 - stop) if stop else None,            # the backtest's own arithmetic (no rounding)
                     "arm": px * (1 + slow["arm"]) if slow else None,
                     "armed": False, "carried": bool(carried)}
        return self.hold

    def adopt(self, leg, side, sig, price, minute, carried=False, armed=False):
        """Restart: a position opened earlier (carried = bought on an earlier session: the weekend call)."""
        h = self.bought(leg, side, sig, price, minute, carried=carried)
        h["armed"] = bool(armed) and h["arm"] is not None
        return h

    def sold(self, net):
        h, self.hold = self.hold, None
        if h is not None and net is not None and float(net) < 0:
            self.losing[h["leg"]] = self.losing.get(h["leg"], 0) + 1

    def option_minute(self, q, candle):
        """The held option's completed candle of minute q (o, h, l, c). A put arms its slow exit when a
        candle after the entry minute closes at or above 1 + arm times its buying price."""
        h = self.hold
        if h is None or h["arm"] is None or h["armed"] or candle is None or q <= h["minute"]:
            return False
        c = candle[3]
        if c is not None and c >= h["arm"]:
            h["armed"] = True
            self.seen.append((q, f"put {core.hm(q)}: price {c:g} is {h['arm'] / h['entry'] - 1:.0%} over the buy — "
                                 "slow exit armed"))
            return True
        return False

    def stop_price(self):
        return None if self.hold is None else self.hold["stop"]

    # ── the decision ──
    def step(self, m):
        """Minute m has completed and was add()ed; the clock is at the start of minute m + 1.
        -> actions for now, sells first:
           {"do": "sell", "why": "lane" | "slow" | "eod" | "weekend"}
           {"do": "buy", "leg", "side", "sig", "spot", "cap"}   pick an option on minute sig's candle, buy it
        Buys are meant for when nothing is held once the sells are done: try them in order, stop at the
        first that fills."""
        self.last = m
        acts = []
        day = self.today()
        if day is None:
            return acts
        lv = core.day_levels(self.prior + [day])[-1]
        h = self.hold
        for L in self.lanes:
            n = L["n"]
            if (m + 1) % n:
                continue
            nb = (m + 1) // n
            ind = L["today"].upto(day, nb)
            L["sigs"] = core.lane_day(ind, 0, nb, n, L["side"], lv, L["p"], self.eod)
        why = self._sell_now(m, h, day)
        if why:
            acts.append({"do": "sell", "why": why})
        busy = h is not None and not why
        # new signals (calls first, as the backtest orders a tie)
        for L in self.lanes:
            if (m + 1) % L["n"]:
                continue
            for sg in L["sigs"]:
                if sg["sig"] != m:
                    continue
                leg, p = L["leg"], L["p"]
                if L["side"] == "PE" and not core.put_day_ok(self.cfg, lv):
                    self.seen.append((m, f"put {core.hm(m)}: signal on a day that opened above yesterday's close "
                                         "- puts not taken today"))
                    continue
                if core.guarded(self.cfg, m):
                    self.seen.append((m, f"{leg} {core.hm(m)}: signal in the watch-only window - watched, not traded"))
                    continue
                if busy:
                    self.seen.append((m, f"{leg} {core.hm(m)}: signal while a trade is open - one trade at a time"))
                    continue
                lim = int(p.get("max_losing") or 0)
                if lim and self.losing.get(leg, 0) >= lim:
                    self.seen.append((m, f"{leg} {core.hm(m)}: signal after {lim} losing {leg}s today - no more {leg}s"))
                    continue
                acts.append({"do": "buy", "leg": leg, "side": L["side"], "sig": m, "spot": day["c"][m],
                             "cap": float(p["cap"])})
        # the weekend call
        w = self.cfg["weekend"]
        if w.get("on") and self.weekend is None and m >= self.eod:
            self.weekend = "done"
            ok = core.weekend_ok(self.cfg, day, lv, self.next_gap_days, self.expires_before_next)
            if ok:
                self.weekend = {"sig": self.eod, "spot": day["c"][self.eod]}
                self.seen.append((m, f"weekend call: up {(day['c'][self.eod] - day['open']) / lv['atr']:.2f} day ranges "
                                     f"since the open, a {self.next_gap_days}-day break next - buying at {w['buy']}"))
        if isinstance(self.weekend, dict) and m + 1 >= self.bm:
            wk, self.weekend = self.weekend, "done"
            if busy:
                self.seen.append((m, "weekend call: a trade is still open - not bought"))
            else:
                acts.append({"do": "buy", "leg": "weekend", "side": "CE", "sig": wk["sig"], "spot": wk["spot"],
                             "cap": float(w["cap"])})
        return acts

    def _sell_now(self, m, h, day):
        if h is None:
            return None
        if h["leg"] == "weekend":
            if h["carried"] and m + 1 >= self.sm:
                return "weekend"
            return None
        if not h["carried"] and m < h["minute"]:      # a restart deciding the minutes before the buy again
            return None
        if h["armed"]:
            if m + 1 >= self.eod:
                return "eod"
            L = self.lane_of("put")
            sl = L["slow"] if L else None
            if sl and (m + 1) % sl["n"] == 0:
                ind = sl["today"].upto(day, (m + 1) // sl["n"])
                v, c = ind["st"][-1], ind["c"][-1]
                if v == v and c > v:
                    return "slow"
            return None
        if m >= self.eod:
            return "eod"
        L = self.lane_of(h["leg"])
        if L is None or (m + 1) % L["n"]:
            return None
        mine = [sg for sg in L["sigs"] if sg["sig"] <= h["sig"]]
        sg = next((x for x in mine if x["sig"] == h["sig"]), mine[-1] if mine else None)
        if sg is None or sg["exit"] is not None:
            return "lane"
        return None
