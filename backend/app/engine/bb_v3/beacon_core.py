# backend/app/engine/bb_v3/beacon_core.py
#
# ── BB3_CORE_20261226 ── (TD-370) BB_V3 "Beacon": the pure decision core (no app imports).
"""BB_V3 "Beacon" - the pure decision core.

The backtest runner and the live engine both run these same functions on the same candles, so a
signal, a strike, a stop and an exit are decided the same way in both (parity by construction).
Everything here is plain Python: no numpy, no app, no clock, no network.
The settings below are the study's L; FLAT_DEFAULTS is the same in the app's flat form.

Minutes are counted from 09:15 (minute 0 = the 09:15 candle, 374 = 15:29). "At minute m" means at
the CLOSE of that minute's candle. Candles of n minutes: bar b ends with minute (b + 1) * n - 1.

The rules (BB3 study, candidate L, 26 Dec 2026, TD-364):
  calls   a 2-minute candle closes above the upper Bollinger band (20, 1.5), above R1 (yesterday's
          pivot) with RSI(14) above 70, 09:15 to 15:10; out when a candle closes under
          SuperTrend(7, 2), or at 15:20; after two losing calls in a day no more calls that day.
  puts    the mirror: under the lower band (20, 2), under S1, RSI under 25, only on a day that opened
          at or below yesterday's close, not after 12:30; out when a candle closes above
          SuperTrend(10, 2), or at 15:20. Once the put's price has closed 20% above its buying
          price, out instead when a 10-minute candle closes above SuperTrend(10, 3), or at 15:20.
  guard   a call or put signal from 10:00 to 11:15 is watched, not traded; that lane takes no new
          signal until the watched one has ended.
  weekend on the last session before a break of 2+ days, if the index is up at least 0.4 of its
          usual day range since the open and rose no more than 0.2 of it in the last hour, buy a
          call at 15:21 and sell it at 09:20 of the next session. Not when the contract expires
          before then. Usual range = average high - low of the 14 sessions before.
  option  10 strikes in the money first, then outward 100 points at a time: the first option of
          the current monthly contract that costs at most Rs 800 (weekend call Rs 500) and traded
          at least 300 units in the signal minute.
  stops   a resting stop 15% (calls) or 10% (puts) under the buying price; the weekend call has none.
  one     never more than one trade open.
"""
import math

NB = 375                      # 09:15 .. 15:29
NAN = float("nan")


def mm(hm):
    """'HH:MM' -> minute index from 09:15."""
    return (int(hm[:2]) - 9) * 60 + int(hm[3:5]) - 15


def hm(m):
    t = 555 + int(m)
    return f"{t // 60:02d}:{t % 60:02d}"


DEFAULTS = {
    "calls": {"on": True, "n": 2, "bb_len": 20, "bb_k": 1.5, "rsi_len": 14, "rsi": 70.0,
              "st_len": 7, "st_mult": 2.0, "first": "09:15", "last": "15:10", "max_signals": 10,
              "cap": 800.0, "stop_pct": 15.0, "max_losing": 2},
    "puts": {"on": True, "n": 2, "bb_len": 20, "bb_k": 2.0, "rsi_len": 14, "rsi": 25.0,
             "st_len": 10, "st_mult": 2.0, "first": "09:15", "last": "12:30", "max_signals": 10,
             "cap": 800.0, "stop_pct": 10.0, "max_losing": 0, "gap_max": 0.0,
             "slow_arm_pct": 20.0, "slow_n": 10, "slow_st_len": 10, "slow_st_mult": 3.0},
    "guard": {"on": True, "start": "10:00", "end": "11:15"},
    "weekend": {"on": True, "up": 0.4, "quiet": 0.2, "cap": 500.0, "gap_days": 2,
                "buy": "15:21", "sell": "09:20"},
    "pick": {"itm_steps": 10, "step": 100, "min_volume": 300},
    "eod": "15:20",
    "lots": 10,
}


# The app's settings (flat keys, as saved, shown and swept). nested() turns them into the core's form.
FLAT_DEFAULTS = {
    "candle_min": 2, "bb_len": 20, "rsi_len": 14, "max_signals": 10,
    "call_on": True, "call_bb_k": 1.5, "call_rsi": 70.0, "call_st_len": 7, "call_st_mult": 2.0,
    "call_from": "09:15", "call_until": "15:10", "call_cap": 800.0, "call_stop_pct": 15.0, "call_max_losing": 2,
    "put_on": True, "put_bb_k": 2.0, "put_rsi": 25.0, "put_st_len": 10, "put_st_mult": 2.0,
    "put_from": "09:15", "put_until": "12:30", "put_cap": 800.0, "put_stop_pct": 10.0, "put_max_losing": 0,
    "put_gap_filter": True, "put_gap_max": 0.0,
    "put_slow_arm_pct": 20.0, "put_slow_min": 10, "put_slow_st_len": 10, "put_slow_st_mult": 3.0,
    "guard_on": True, "guard_from": "10:00", "guard_until": "11:15",
    "weekend_on": True, "weekend_up": 0.4, "weekend_quiet": 0.2, "weekend_cap": 500.0, "weekend_gap_days": 2,
    "weekend_buy": "15:21", "weekend_sell": "09:20",
    "itm_steps": 10, "min_volume": 300,
    "eod_square_off": "15:20",
    "lots": 10, "lot_size": 0,
}


def nested(flat):
    """Flat app settings (missing keys take FLAT_DEFAULTS) -> the core's settings."""
    f = {**FLAT_DEFAULTS, **(flat or {})}
    n = int(f["candle_min"])
    lane = lambda p: {"n": n, "bb_len": int(f["bb_len"]), "rsi_len": int(f["rsi_len"]),
                      "max_signals": int(f["max_signals"]), "on": bool(f[p + "_on"]),
                      "bb_k": float(f[p + "_bb_k"]), "rsi": float(f[p + "_rsi"]), "st_len": int(f[p + "_st_len"]),
                      "st_mult": float(f[p + "_st_mult"]), "first": f[p + "_from"], "last": f[p + "_until"],
                      "cap": float(f[p + "_cap"]), "stop_pct": float(f[p + "_stop_pct"]),
                      "max_losing": int(f[p + "_max_losing"])}
    puts = lane("put")
    puts.update(gap_max=float(f["put_gap_max"]) if f["put_gap_filter"] else None,
                slow_arm_pct=float(f["put_slow_arm_pct"]), slow_n=int(f["put_slow_min"]),
                slow_st_len=int(f["put_slow_st_len"]), slow_st_mult=float(f["put_slow_st_mult"]))
    return {"calls": lane("call"), "puts": puts,
            "guard": {"on": bool(f["guard_on"]), "start": f["guard_from"], "end": f["guard_until"]},
            "weekend": {"on": bool(f["weekend_on"]), "up": float(f["weekend_up"]), "quiet": float(f["weekend_quiet"]),
                        "cap": float(f["weekend_cap"]), "gap_days": int(f["weekend_gap_days"]),
                        "buy": f["weekend_buy"], "sell": f["weekend_sell"]},
            "pick": {"itm_steps": int(f["itm_steps"]), "step": 100, "min_volume": float(f["min_volume"])},
            "eod": f["eod_square_off"], "lots": int(f["lots"])}


def merged(cfg=None):
    """DEFAULTS with a (partial) saved config laid over it, one level deep."""
    out = {k: (dict(v) if isinstance(v, dict) else v) for k, v in DEFAULTS.items()}
    for k, v in (cfg or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k].update(v)
        elif k in out:
            out[k] = v
    return out


# ───────────────────────── one day of 1-minute candles ─────────────────────────

def clean_day(rows):
    """rows: {minute: (o, h, l, c)} for minutes 0..374 (missing minutes left out).
    -> dict(o, h, l, c lists of 375 with gaps filled the study's way, n = candles present,
            open = the first candle's open, high, low, close = the day's own values)
    A missing minute takes the last close (before the first candle: the first close); its high and
    low are that close."""
    have = sorted(m for m in rows if 0 <= m < NB and rows[m] is not None and _fin(rows[m][3]))
    if not have:
        return None
    first_c = float(rows[have[0]][3])
    o, h, l, c = [0.0] * NB, [0.0] * NB, [0.0] * NB, [0.0] * NB
    last = first_c
    for m in range(NB):
        r = rows.get(m)
        if r is not None and _fin(r[3]):
            cl = float(r[3]); last = cl
            c[m] = cl
            h[m] = float(r[1]) if _fin(r[1]) else cl
            l[m] = float(r[2]) if _fin(r[2]) else cl
            o[m] = float(r[0]) if _fin(r[0]) else cl
        else:
            c[m] = h[m] = l[m] = o[m] = last
    raw_h = max(float(rows[m][1]) for m in have if _fin(rows[m][1]))
    raw_l = min(float(rows[m][2]) for m in have if _fin(rows[m][2]))
    r0 = rows.get(0)
    day_open = float(r0[0]) if (r0 is not None and _fin(r0[0]) and _fin(r0[3])) else first_c   # the study's D.open
    return {"o": o, "h": h, "l": l, "c": c, "n": len(have), "open": day_open,
            "high": raw_h, "low": raw_l, "close": float(rows[have[-1]][3])}


def _fin(x):
    return x is not None and isinstance(x, (int, float)) and math.isfinite(x)


def day_levels(days):
    """days: list of clean_day() results in date order (only the sessions that count).
    -> list of dicts per day: pc (yesterday's close), r1, s1 (classic pivots from yesterday),
       atr (average high - low of up to 14 sessions before; None on the first), gap."""
    out = []
    for k, d in enumerate(days):
        if k == 0:
            out.append({"pc": None, "r1": None, "s1": None, "atr": None, "gap": None}); continue
        p = days[k - 1]
        pp = (p["high"] + p["low"] + p["close"]) / 3.0
        rng = [days[j]["high"] - days[j]["low"] for j in range(max(0, k - 14), k)]
        atr = sum(rng) / len(rng)
        out.append({"pc": p["close"], "r1": 2 * pp - p["low"], "s1": 2 * pp - p["high"], "atr": atr,
                    "gap": (d["open"] - p["close"]) / atr if atr > 0 else None})
    return out


def bars_of(day, n):
    """n-minute candles of one cleaned day: lists h, l, c of 375 // n bars."""
    M = NB // n
    hh, ll, cc = [], [], []
    for b in range(M):
        a, z = b * n, (b + 1) * n
        hh.append(max(day["h"][a:z])); ll.append(min(day["l"][a:z])); cc.append(day["c"][z - 1])
    return hh, ll, cc


# ───────────────────────── indicators (run on across days) ─────────────────────────

def wilder(x, p):
    out = [NAN] * len(x)
    if len(x) < p:
        return out
    v = sum(x[:p]) / p
    out[p - 1] = v
    for k in range(p, len(x)):
        v = (v * (p - 1) + x[k]) / p
        out[k] = v
    return out


def bollinger(c, n, k):
    ub, lb, ma = [NAN] * len(c), [NAN] * len(c), [NAN] * len(c)
    for i in range(len(c)):
        if i >= n - 1:
            win = c[i - n + 1:i + 1]
            m = sum(win) / n
            var = max(sum((v - m) ** 2 for v in win) / n, 0.0)
            sd = math.sqrt(var)
            ma[i] = m; ub[i] = m + k * sd; lb[i] = m - k * sd
    return ub, lb, ma



def rsi(c, p):
    ch = [0.0] + [c[i] - c[i - 1] for i in range(1, len(c))]
    up = wilder([max(x, 0.0) for x in ch], p)
    dn = wilder([max(-x, 0.0) for x in ch], p)
    out = []
    for u, d in zip(up, dn):
        out.append(NAN if (u != u or d != d) else 100.0 - 100.0 / (1.0 + u / max(d, 1e-9)))
    return out


def supertrend(h, l, c, p, m):
    n = len(c)
    pc = [c[0]] + c[:-1]
    tr = [max(h[i] - l[i], abs(h[i] - pc[i]), abs(l[i] - pc[i])) for i in range(n)]
    at = wilder(tr, p)
    st = [NAN] * n
    fu, fl, dr = math.inf, -math.inf, 1
    for k in range(p, n):
        mid = (h[k] + l[k]) / 2.0
        ub, lb = mid + m * at[k], mid - m * at[k]
        fu = ub if (ub < fu or c[k - 1] > fu) else fu
        fl = lb if (lb > fl or c[k - 1] < fl) else fl
        if c[k] > fu and dr < 0:
            dr = 1
        elif c[k] < fl and dr > 0:
            dr = -1
        st[k] = fl if dr > 0 else fu
    return st


class Series:
    """n-minute candles of many sessions, one after the other, with their indicators.
    add_day() appends a whole session; the live engine rebuilds it over the growing day."""

    def __init__(self, n):
        self.n = n; self.h, self.l, self.c = [], [], []; self.start = []

    def add_day(self, day, upto_bar=None):
        hh, ll, cc = bars_of(day, self.n)
        if upto_bar is not None:
            hh, ll, cc = hh[:upto_bar + 1], ll[:upto_bar + 1], cc[:upto_bar + 1]
        self.start.append(len(self.c))
        self.h += hh; self.l += ll; self.c += cc

    def lane(self, bb_len, bb_k, rsi_len, st_len, st_mult):
        ub, lb, ma = bollinger(self.c, bb_len, bb_k)
        return {"ub": ub, "lb": lb, "ma": ma, "rsi": rsi(self.c, rsi_len),
                "st": supertrend(self.h, self.l, self.c, st_len, st_mult), "c": self.c}

    def st_only(self, st_len, st_mult):
        return {"st": supertrend(self.h, self.l, self.c, st_len, st_mult), "c": self.c}


# ───────────────────────── one lane's signals over one day ─────────────────────────

def lane_day(ind, k0, nbars, n, side, lv, p, eod):
    """Signals of one lane (calls or puts) over one session.
    ind: the lane's indicators over the whole series; k0: index of this session's first bar;
    nbars: bars of this session seen so far; lv: day_levels() of the session; p: the lane's settings.
    -> list of dicts(sig = signal minute, exit = exit minute or None while still open)
    A signal holds the lane until its own exit, taken or not (the study's lane rule)."""
    out = []
    if lv["r1"] is None or lv["atr"] is None:
        return out
    f, la = mm(p["first"]), mm(p["last"])
    pos = None; cnt = 0
    for b in range(nbars):
        m = (b + 1) * n - 1
        k = k0 + b
        cl = ind["c"][k]
        if pos is not None:
            st = ind["st"][k]
            flip = (cl < st) if side == "CE" else (cl > st)
            if m >= eod or flip:
                pos["exit"] = min(m, eod); out.append(pos); pos = None
            continue
        if m >= eod or m < f or m > la or cnt >= p["max_signals"]:
            continue
        if side == "CE":
            go = cl > ind["ub"][k] and cl > lv["r1"] and ind["rsi"][k] > p["rsi"]
        else:
            go = cl < ind["lb"][k] and cl < lv["s1"] and ind["rsi"][k] < p["rsi"]
        if go:
            pos = {"sig": m, "exit": None}; cnt += 1
    if pos is not None:
        if nbars >= NB // n:
            pos["exit"] = eod
        out.append(pos)
    return out


def guarded(cfg, m):
    g = cfg["guard"]
    return bool(g.get("on")) and mm(g["start"]) < m <= mm(g["end"])


def put_day_ok(cfg, lv):
    g = cfg["puts"].get("gap_max")
    return g is None or (lv["gap"] is not None and lv["gap"] <= g)


# ───────────────────────── which option ─────────────────────────

def pick_strike(spot_close, side, quote, cap, pick):
    """quote(K) -> (price, volume) of strike K at the signal minute, or None when it did not trade.
    -> (K, offset) of the first option from itm_steps in the money outward that costs <= cap and
    traded at least min_volume units; None when none does."""
    step = int(pick["step"])
    a0 = int(round(spot_close / step) * step)
    sg = 1 if side == "CE" else -1
    for off in range(-int(pick["itm_steps"]), 11):
        K = a0 + sg * off * step
        q = quote(K)
        if q is None:
            continue
        px, vol = q
        if px is not None and px <= cap and (vol or 0) >= pick["min_volume"]:
            return K, off
    return None


def weekend_ok(cfg, day, lv, next_gap_days, expires_before_next):
    """The weekend call's rule at 15:20 of a session. day: clean_day(); lv: day_levels()."""
    w = cfg["weekend"]
    if not w.get("on") or lv["atr"] is None or lv["pc"] is None or not lv["atr"] > 0:
        return False
    if next_gap_days is None or next_gap_days < w["gap_days"] or expires_before_next:
        return False
    em = mm(cfg["eod"])
    px = day["c"][em]
    up = (px - day["open"]) / lv["atr"]
    last60 = (px - day["c"][em - 60]) / lv["atr"]
    return up >= w["up"] and last60 <= w["quiet"]


# ───────────────────────── holding the option ─────────────────────────

class Hold:
    """One bought option, minute by minute: the resting stop, the slow exit for a winning put and
    the planned exit. step() is called for every minute after the entry minute with that minute's
    option candle (or None when it did not trade); slow_bar() when an n-minute spot candle completes.
    The caller sells when a step returns a reason."""

    def __init__(self, entry, stop_frac=None, slow=None, plan_exit=None, eod=None):
        self.entry = float(entry)
        self.stop = self.entry * (1 - stop_frac) if stop_frac else None
        self.slow = slow                     # (arm_frac, n) or None
        self.armed = False
        self.plan_exit = plan_exit           # minute of the planned exit (None while the lane's exit is unknown)
        self.eod = eod

    def step(self, q, candle):
        """candle: (o, h, l, c) of the option at minute q, or None. -> (reason, price or None, minute) or None.
        price None = sell at the market price of that minute (the caller prices it)."""
        ok = candle is not None and _fin(candle[3])
        if ok and self.stop is not None and candle[2] <= self.stop:
            o = candle[0]
            return ("stop", o if (_fin(o) and o < self.stop) else self.stop, q)
        if ok and self.slow and not self.armed and candle[3] >= self.entry * (1 + self.slow[0]):
            self.armed = True
        if not self.armed and self.plan_exit is not None and q >= self.plan_exit:
            return ("time", None, self.plan_exit)
        if self.armed and self.eod is not None and q >= self.eod:
            return ("time", None, self.eod)
        return None

    def slow_bar(self, q, above):
        """q: the minute that completed an n-minute spot candle; above: True when that candle closed
        above its SuperTrend (False below, None unknown). A put sells the minute after a close above."""
        if self.armed and above is True:
            return ("slow", None, min(q + 1, self.eod))
        return None


# ───────────────────────── one trade at a time ─────────────────────────

class Book:
    """Who may trade next: one trade open at most; calls (and puts, when set) stop for the day after
    max_losing losing trades."""

    def __init__(self, cfg):
        self.cfg = cfg; self.busy_until = None; self.losing = {}

    def free(self, ts):
        return self.busy_until is None or ts >= self.busy_until

    def allowed(self, leg, day):
        lim = {"call": self.cfg["calls"].get("max_losing") or 0,
               "put": self.cfg["puts"].get("max_losing") or 0}.get(leg, 0)
        return not lim or self.losing.get((day, leg), 0) < lim

    def opened(self, ts_exit):
        self.busy_until = ts_exit

    def closed(self, leg, day, net):
        if net < 0:
            self.losing[(day, leg)] = self.losing.get((day, leg), 0) + 1
