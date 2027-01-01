#!/usr/bin/env python3
# backend/app/engine/snx_v1/test_sphinx_engine.py — ── SNX_V1_20261228 ── TC-SPH-0150…0210, 0240…0266, 0291, 0311, 0334…0339 (0240 on: ── SNX_LIVE_SAFE_20261228 ──), 0350…0365 (── SNX_WEEKEND_20261229 ──), 0415, 0418 (── THIN_HISTORY_20261229 ──)
#
# SNX_V1 "Sphinx" live: the real SphinxEngine, SphinxManager and SphinxLines trade the made-up market of test_sphinx_live.py
# through a fake Kite at a simulated clock (one tick a second, prices moving inside each minute). Two whole sessions and the
# morning after are compared with sphinx_core on the same minutes: every signal, the strike, the stop, the target, the timed sales,
# the gauge. Then: a restart in the day, minutes without an answer, Kite away, a stop and a target, two losing trades, OFF, KILL, a late
# decision, the backstops, no open interest, real orders with a fake executor (never a real one), the 15:23 job and the state route.
# Throw-away HOME, paper book and history file; no network; no broker.
#
#   python3 backend/app/engine/snx_v1/test_sphinx_engine.py
import os
import sqlite3
import sys
import tempfile
import threading
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

TMP = Path(tempfile.mkdtemp(prefix="snx_engine_test_"))
os.environ["HOME"] = os.environ["USERPROFILE"] = str(TMP / "home")
(TMP / "home").mkdir()
for _v in ("SCALP_APP_HOME", "DB_PATH", "SCALP_DATA_DIR"):
    os.environ.pop(_v, None)
REPO = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO / "backend"))

import numpy as np                                                               # noqa: E402
import pandas as pd                                                              # noqa: E402

from app.engine.snx_v1 import sphinx_core as core                                # noqa: E402
from app.engine.snx_v1 import sphinx_lines as SL                                 # noqa: E402
from app.engine.snx_v1.sphinx_core import INDEXES, NB, SIDES, STEP, hm, mm       # noqa: E402
import app.engine.snx_v1.sphinx_engine as EN                                     # noqa: E402
import app.engine.snx_v1.sphinx_manager as MG                                    # noqa: E402
from app.engine.snx_v1.sphinx_feed import EXCH, KEY, TOKEN, SphinxFeed, naive_ist    # noqa: E402
from app.engine.snx_v1.test_sphinx_live import CFG, LOT, Market                  # noqa: E402
from app.execution import broker_truth as BT                                     # noqa: E402
from app.execution import instance_guard as IG                                   # noqa: E402
from app.execution import order_notes as ON                                      # noqa: E402
BT.DB_FALLBACK = False                                                           # other strategies' lots: only the views registered below

IST = 5 * 3600 + 30 * 60
TZ = timezone(timedelta(hours=5, minutes=30))
FAILS = []


def check(tc, name, ok, note=""):
    print(f"  {'ok  ' if ok else 'FAIL'} {tc} {name}" + (f"  — {str(note)[:1100]}" if note and not ok else ""), flush=True)
    if not ok:
        FAILS.append(tc)


# ───────────────────────────── the market behind a fake Kite ─────────────────────────────
M = Market()
D1, D2, D3 = M.live
SETTINGS = {"trade_execution_mode": "PAPER", "lots": 10, "lot_size": 0, "weekend_on": True, "evening_on": True, "morning_on": True, "break_on": True}


def day0(d):
    return int((datetime(d.year, d.month, d.day) - datetime(1970, 1, 1)).total_seconds()) - IST


def at(d, hhmm, s=0):
    h, m = hhmm.split(":")
    return day0(d) + (int(h) * 60 + int(m)) * 60 + s


def date_of(t):
    return (datetime(1970, 1, 1) + timedelta(seconds=int(t) + IST)).date()


KEY_OF, TOK = {}, {}                                           # symbol -> (index, expiry, strike, side) / token
for _ix in INDEXES:
    for _d in M.days[-9:] + [date(2027, 1, 4)]:
        for _k in M.strikes(_ix):
            for _s in (0, 1):
                KEY_OF.setdefault(M.sym(_ix, _d, _k, _s), (_ix, M.expiry(_ix, _d), float(_k), _s))
for _i, _sym in enumerate(sorted(KEY_OF)):
    TOK[_sym] = 700000 + _i
SYM_OF = {v: k for k, v in TOK.items()}
IX_OF = {v: k for k, v in TOKEN.items()}


def instruments():
    name = {"S": "SENSEX", "N": "NIFTY", "B": "BANKNIFTY"}
    rows = [{"name": name[ix], "exchange": EXCH[ix], "instrument_type": SIDES[s], "expiry": e, "strike": k, "tradingsymbol": sym,
             "instrument_token": TOK[sym], "lot_size": LOT[ix]} for sym, (ix, e, k, s) in KEY_OF.items()]
    rows += [{"name": "SENSEX50", "exchange": "BFO", "instrument_type": "CE", "expiry": D1, "strike": 85000.0, "tradingsymbol": "X",
              "instrument_token": 1, "lot_size": 60}]
    return pd.DataFrame(rows)


class Clock:
    def __init__(self, t=0):
        self.t = t

    def __call__(self):
        return self.t


CLOCK = Clock()


class FakeKite:
    """A minute's price stands at its open for 4 s (the close of the minute before), goes to the low at 24 s, to the high at 44 s
    and to the close at 58 s. The day's units grow with it; open interest is that of the last finished minute."""

    def __init__(self):
        self.asked, self.hist_calls = [], []                   # (epoch, names) / (epoch, token)
        self.no_quote, self.no_hist = (0, 0), (0, 0)           # from .. to (epoch): Kite does not answer
        self.no_oi, self.no_ix, self.ix_last = False, set(), NB      # ix_last: the last minute the index has a candle for
        self.old = {}                                          # symbol: (last price, seconds since that trade, best bid)
        self.shut = set()                                      # days without a session: they have no candles
        self.refuse, self.mute = {}, set()                     # token: so many refused candle calls / indexes whose options get no answer
        self._cum = {}

    def _bar(self, sym, d):
        ix, e, k, s = KEY_OF[sym]
        if d not in M.live or M.expiry(ix, d) != e:
            return None
        K, *A = M.chain(ix, d)
        i = int(round((k - K[0]) / STEP[ix]))
        return [a[i, s] for a in A]

    @staticmethod
    def _path(o, h, lo, c, s):
        if s <= 4:
            return o
        if s <= 24:
            return o + (lo - o) * (s - 4) / 20
        if s <= 44:
            return lo + (h - lo) * (s - 24) / 20
        return h + (c - h) * (s - 44) / 14 if s < 58 else c

    def index(self, ix, t):
        d = date_of(t)
        m, s = (int(t) - day0(d)) // 60 - 555, int(t) % 60
        if d not in M.days or m < 0:
            return float(M.ix[(ix, max(x for x in M.days if x < d))][-1, 3])
        A = M.ix[(ix, d)]
        return round(float(self._path(*A[m], s)), 2) if m < NB else float(A[-1, 3])

    def price(self, sym, t):
        """(last price, day's units, open interest, epoch of the last trade) or None."""
        d = date_of(t)
        b = self._bar(sym, d)
        if b is None:
            return None
        O, H, L, C, V, OI = b
        m, s = min(NB, (int(t) - day0(d)) // 60 - 555), int(t) % 60
        if m < 0:
            return None
        cum = self._cum.setdefault((sym, d), np.cumsum(V))
        done = int(cum[m - 1]) if m > 0 else 0
        real = np.flatnonzero(V[:m] > 0)
        if m < NB and V[m] > 0 and s > 4:
            p = round(round(self._path(O[m], H[m], L[m], C[m], s) / .05) * .05, 2)
            return p, done + int(V[m] * min(1, (s - 4) / 54)), float(OI[real[-1]] if len(real) else 0), int(t)
        if not len(real):
            return None
        q = int(real[-1])
        return round(float(C[q]), 2), done, float(OI[q]), day0(d) + (556 + q) * 60 - 1

    def quote(self, names):
        t = int(CLOCK())
        self.asked.append((t, len(names)))
        if self.no_quote[0] <= t < self.no_quote[1]:
            raise RuntimeError("Too many requests")
        out = {}
        for n in names:
            sym = n.split(":", 1)[1]
            ix = next((k for k, v in KEY.items() if v == n), None)
            if ix is not None:
                if ix not in self.no_ix:
                    out[n] = {"last_price": self.index(ix, t)}
                continue
            if sym in self.old:
                last, age, bid = self.old[sym]
                out[n] = {"last_price": last, "volume": 5, "oi": 0, "depth": {"buy": [{"price": bid, "quantity": 20}], "sell": []},
                          "last_trade_time": datetime(1970, 1, 1) + timedelta(seconds=t - age + IST)}
                continue
            assert n.split(":", 1)[0] == EXCH[KEY_OF[sym][0]], n
            if KEY_OF[sym][0] in self.mute:
                continue
            p = self.price(sym, t)
            if p is None:
                b = KEY_OF[sym]
                if date_of(t) in M.live and M.expiry(b[0], date_of(t)) == b[1]:      # listed, no trade today: yesterday's price
                    out[n] = {"last_price": 111.0, "volume": 0, "oi": 777, "last_trade_time": datetime(2026, 12, 24, 15, 29)}
                continue
            out[n] = {"last_price": p[0], "volume": p[1], "oi": 0 if self.no_oi else p[2],
                      "last_trade_time": datetime(1970, 1, 1) + timedelta(seconds=p[3] + IST),
                      "depth": {"buy": [{"price": round(p[0] - .05, 2), "quantity": 20}], "sell": []}}
        return out

    def historical_data(self, instrument_token, from_date, to_date, interval, oi=False):
        t = int(CLOCK())
        self.hist_calls.append((t, int(instrument_token)))
        assert interval == "minute" and from_date.tzinfo is None
        if self.no_hist[0] <= t < self.no_hist[1]:
            raise RuntimeError("Gateway timeout")
        if self.refuse.get(int(instrument_token), 0) > 0:
            self.refuse[int(instrument_token)] -= 1
            raise RuntimeError("Too many requests")
        fr, to = (int((x - datetime(1970, 1, 1)).total_seconds()) - IST for x in (from_date, to_date))
        assert fr <= to and to - fr <= 60 * 86400
        out, ix = [], IX_OF.get(int(instrument_token))
        for d in M.days:
            if day0(d) + 86400 <= fr or day0(d) > to or d in self.shut:
                continue
            b = None if ix else self._bar(SYM_OF[int(instrument_token)], d)
            for m in range(max(0, (fr - day0(d)) // 60 - 555), NB):
                ts = day0(d) + (555 + m) * 60
                if ts > to or ts + 60 > t:
                    break
                if ts < fr or (not ix and (b is None or b[4][m] <= 0)) or (ix and d == date_of(t) and m > self.ix_last):
                    continue
                o, h, lo, c = M.ix[(ix, d)][m] if ix else (b[k][m] for k in range(4))
                r = {"date": datetime.fromtimestamp(ts, TZ), "open": o, "high": h, "low": lo, "close": c, "volume": 0 if ix else int(b[4][m])}
                if oi:
                    r["oi"] = 0 if ix or self.no_oi else int(b[5][m])
                out.append(r)
        return out


# ───────────────────────────── the paper book ─────────────────────────────
BOOK = sqlite3.connect(":memory:", check_same_thread=False)
BOOK.execute("""CREATE TABLE paper_trades (paper_trade_id TEXT, strategy_name TEXT, trade_mode TEXT, symbol TEXT, token INTEGER, side TEXT,
  entry_price REAL, exit_price REAL, exit_reason TEXT, qty INTEGER, lots INTEGER, lot_size INTEGER, sl_price REAL, tp_price REAL, rr REAL,
  candle_ts INTEGER, entry_time INTEGER, exit_time INTEGER, state TEXT, trade_class TEXT, group_id TEXT, trade_direction TEXT, pnl_value REAL,
  net_pnl REAL)""")


def fake_insert(**k):
    k = {**k, "entry_time": int(CLOCK()), "state": "OPEN"}
    BOOK.execute(f"INSERT INTO paper_trades ({','.join(k)}) VALUES ({','.join('?' * len(k))})", list(k.values()))


def fake_close(paper_trade_id, exit_price, exit_reason, **k):
    BOOK.execute("UPDATE paper_trades SET exit_price=?, exit_reason=?, exit_time=?, state='CLOSED' WHERE paper_trade_id=? AND state='OPEN'",
                 (exit_price, exit_reason, int(k.get("exit_time") or CLOCK()), paper_trade_id))      # ── ORDER_FAULTS_20270101 ──


MG.insert_paper_trade, MG.close_paper_trade, MG.get_conn = fake_insert, fake_close, (lambda: BOOK)
import app.db.paper_trades_repo as REPO                                          # noqa: E402


def grow_in_book(*a, **k):                                     # the app's own statement, on this book
    keep = REPO.get_conn, REPO._shadow
    REPO.get_conn, REPO._shadow = (lambda: BOOK), None
    try:
        REPO.grow_open_trade(*a, **k)
    finally:
        REPO.get_conn, REPO._shadow = keep


MG.grow_open_trade = grow_in_book
NOTE, SOLD = MG.SphinxManager._note_file(), MG.SphinxManager._note_file("sale")
assert str(NOTE).startswith(str(TMP)) and str(SOLD).startswith(str(TMP)), (NOTE, SOLD)
MG._DEGRADED.clear()
ALERTS, LOG = [], []
MG.record_alert = lambda code, msg, **k: ALERTS.append((code, msg, k.get("severity"), k.get("mode")))
import app.engine.snx_v1.sphinx_orders as OR                                     # noqa: E402
MG.write_audit_log = EN.write_audit_log = OR.write_audit_log = LOG.append


class Notif:
    def __init__(self):
        self.sent = []

    def __getattr__(self, n):
        return lambda payload: self.sent.append((n, payload))


def rows(where="1=1"):
    cur = BOOK.execute(f"SELECT * FROM paper_trades WHERE {where} ORDER BY entry_time")
    return [dict(zip([c[0] for c in cur.description], r)) for r in cur.fetchall()]


def wipe():
    for f in (NOTE, SOLD):
        f.unlink(missing_ok=True)
    for f in [*NOTE.parent.glob("*_stop.json"), *BT._kill_dir().glob("*_gtt_kill.json")]:      # ── SNX_BROKER_STOP_20261229 ──
        f.unlink()
    BT.reset_app_orders()
    ON._reset_for_tests()
    BOOK.execute("DELETE FROM paper_trades")
    ALERTS.clear()
    LOG.clear()


PAST = {}                                                      # the lines of the quiet sessions, worked out once
for _d in M.days[core.RANGE_DAYS:-3]:
    for _ix in INDEXES:
        PAST[(_ix, _d)] = M.lines(_ix, _d)
_N = [0]


def codes_of(code):
    return [a for a in ALERTS if a[0] == code]


def trading(d):
    return d.weekday() < 5 and d != date(2026, 12, 25)


STORES = []


def new_store(until, name=None):
    # ── WEEKLY_TESTS_20270101 ── (DEF-457) the earlier days' files are closed: launchd allows a program 256 open files.
    # A store that is read once more opens itself again (LinesStore._q).
    for s in STORES:
        s.close()
    _N[0] += 1
    st = SL.LinesStore(TMP / (name or f"lines{_N[0]}.db"))
    STORES.append(st)
    for (ix, d), x in PAST.items():
        if d < until:
            st.put(ix, d, x, expiry=M.expiry(ix, d).isoformat(), src=SL.HISTORY, sig="t")
    return st


JOBS = []                                                      # (when it is done, engine, what): the candles come one contract a second


def build(day, kite=None, store=None, executor=None, history=None, open_on=trading, **cfg):
    kite = kite or FakeKite()
    flat = dict(SETTINGS, **cfg)
    mgr = MG.SphinxManager(executor, cfg_fn=lambda: flat, notifier=Notif(), clock=CLOCK, sleep=lambda s: setattr(CLOCK, "t", CLOCK.t + s))
    store = store or new_store(day)
    eng = EN.SphinxEngine(mgr, feed=SphinxFeed(lambda: kite, instruments), store=store, history_fn=history or (lambda s, u: {"sessions": 16, "last": str(u)}),
                          clock=CLOCK, sleep=lambda s: setattr(CLOCK, "t", CLOCK.t + s), trading_day_fn=open_on, threads=False)
    eng.flat = flat
    real = eng._fill_job

    def read(*a):                                              # (its own thread: its pauses do not hold the ticks up)
        keep, eng.sleep = eng.sleep, lambda s: None
        real(*a)
        eng.sleep = keep
    eng._fill_job = lambda *a: JOBS.append((CLOCK.t + len(a[1]) + 2, eng, lambda: read(*a)))
    return mgr, eng, kite


def run(eng, t0, t1, step=1):
    CLOCK.t = t0
    while CLOCK.t < t1:
        for j in [j for j in JOBS if j[1] is eng and j[0] <= CLOCK.t]:
            JOBS.remove(j)
            j[2]()
        eng.tick(CLOCK.t)
        CLOCK.t += step


# ───────────────────────────── what sphinx_core says of a whole day ─────────────────────────────
def readings(got, X):
    """got = {minute: gauge as the engine read it}. -> (the first minute it had one, the minutes from there on where it was not X)."""
    first = min((m for m, x in got.items() if np.isfinite(x)), default=999)
    return first, [(hm(m), round(x, 5), round(float(X[m]), 5)) for m, x in sorted(got.items()) if m >= first and not abs(x - X[m]) < 1e-9]


def gauge_of(d):
    return core.gauge({ix: M.lines(ix, d) for ix in INDEXES}, M.past(d))


ORDER = {leg: n for n, leg in enumerate(core.LEGS)}


def signals_of(d, X, legs=core.LEGS, gap=1, cfg=CFG):
    """gap = calendar days to the next session: two and more, and the weekend trade is asked in the evening trade's place."""
    pr, A = M.prior(d), M.ix[("S", d)]
    no = core.blocked_side(core.yesterday_move(pr["S"][-1][NB - 1, 3], pr["S"][-2][NB - 1, 3], M.ur[("S", d)]), cfg)
    lv, out = core.day_levels(pr["S"][-1]), []
    up, dn = core.morning_marks(pr["S"] + [A], [None] * len(pr["S"]) + [lv], CFG)[-1]
    if "morning" in legs:
        out += [(m, ORDER["morning"], "morning", s) for m, s in core.morning_signals(up, dn, lv, M.ur[("S", d)], CFG) if s != no]
    if "break" in legs:
        out += [(m, ORDER["break"], "break", s) for m, s in core.break_signals(A, X, CFG) if s != no]
    side, _ = core.evening_side([core.evening_move(M.ix[(ix, d)], M.ur[(ix, d)], CFG) for ix in INDEXES], CFG)
    now, usual = core.price_now(M.lines("S", d, upto=359)["p"]), core.price_usual(M.before(d), M.left(d, M.expiry("S", d)))
    side = side if side is not None and core.price_ok(side, now, usual) else None
    if gap >= 2 and "weekend" in legs:
        w, _ = core.weekend_side(core.hourly_trend(pr["S"] + [A[:360]], CFG), side)
        out += [(359, ORDER["weekend"], "weekend", w)] if w is not None else []
    elif "evening" in legs and side is not None:
        out.append((359, ORDER["evening"], "evening", side))
    return sorted(out)


def strike_of(d, m, leg, side):
    K, O, H, L, C, V, OI = M.chain("S", d)
    spot = float(M.ix[("S", d)][m, 3])
    j = lambda k: int(round((k - K[0]) / 100))
    return core.pick_strike(spot, side, core.leg_rules(CFG)[leg]["cap"] * spot,
                            lambda k: (float(C[j(k), side, m]), float(V[j(k), side, m])) if V[j(k), side, m] > 0 else None, CFG)


def book(d, X, got, free=-1, legs=core.LEGS, gap=1, cfg=CFG):
    """The trades core wants on day d with the sales of `got` (one position, two losing trades). -> [(minute, leg, side, symbol)]"""
    want, lost, i = [], dict.fromkeys(core.LEGS, 0), 0
    for m, _, leg, side in signals_of(d, X, legs, gap, cfg):
        if m <= free or (leg not in core.NIGHTS and lost[leg] >= 2):
            continue
        k = strike_of(d, m, leg, side)
        if k is None:
            continue
        want.append((m, leg, side, M.sym("S", d, k[0], side)))
        r = got[i] if i < len(got) else None
        i += 1
        if r is None or r["exit_time"] is None or date_of(r["exit_time"]) != d:
            break
        free = (r["exit_time"] - day0(d)) // 60 - 555
        lost[leg] += MG.SphinxManager().net_of(r["entry_price"], r["exit_price"], r["qty"], r["symbol"]) < 0
    return want


def as_trades(d, rs):
    return [((r["candle_ts"] - day0(d)) // 60 - 555, r["trade_class"], SIDES.index(r["side"]), r["symbol"]) for r in rs]


def exit_wrong(kite, r):
    """Was the option sold in the first two seconds it had to go, for the right reason, at the price of that moment? -> what is wrong"""
    d, out = date_of(r["entry_time"]), mm({"morning": "15:01", "break": "15:11", "evening": "23:59", "weekend": "23:59"}[r["trade_class"]])
    for t in range(r["entry_time"] + 1, r["exit_time"] + 5):
        p = kite.price(r["symbol"], t)
        why = "TIME" if t >= day0(d) + (555 + out) * 60 else None
        if why is None and p and r["sl_price"] and p[0] <= r["sl_price"]:
            why = "SL"
        if why is None and p and r["tp_price"] and p[0] >= r["tp_price"]:
            why = "TP"
        if why:
            ok = 0 <= r["exit_time"] - t <= 2 and why == r["exit_reason"] and abs(r["exit_price"] - kite.price(r["symbol"], r["exit_time"])[0]) < .011
            return None if ok else (hm((t - day0(d)) // 60 - 555), t % 60, why, r)
    return ("never", r)


# ───────────────────────────── real orders, a fake broker ─────────────────────────────
class FakeExec:
    """how = what the next orders do, in turn: fill, part, dead, never (stays open, cannot be cancelled), half (as part, but its rest cannot be
    cancelled), refuse, unclear (no answer, but it arrived), gone (no answer and it never arrived). As on the real order path an order carries
    its tag, whose it is is noted for the day, and Zerodha lists the orders of today."""

    dies = False                                               # the app is closed right after the next order has left

    def __init__(self, kite, how=()):
        self.kite, self.how, self.orders, self.held, self.blind = kite, list(how), {}, {}, False
        self.sent, self.needs_ltp, self.hides = [], False, set()

    def _place(self, side, symbol, qty):
        tag, how = IG.take_tag_hint(), self.how.pop(0) if self.how else "fill"
        assert tag and IG.followed(tag), "a real order goes out under its own tag, once"
        if how == "refuse":
            raise RuntimeError("INVALID_QTY refused by the test")
        if how == "gone":
            raise TimeoutError("read timed out")
        n = {"fill": qty, "unclear": qty, "part": qty // 40 * 20, "half": qty // 40 * 20, "dead": 0, "never": 0}[how]
        oid = f"T{len(self.orders) + 1}"
        p = self.kite.old.get(symbol) or self.kite.price(symbol, CLOCK())
        px = p[0] if p else 100.0
        self.sent.append((side, symbol, qty, how))
        self.held[symbol] = self.held.get(symbol, 0) + (n if side == "BUY" else -n)
        self.orders[oid] = {"status": "COMPLETE" if n == qty else "OPEN", "avg_price": px if n else 0.0, "filled_qty": n, "pending_qty": qty - n, "found": True, "status_message": "", "how": how,
                            "order_id": oid, "tradingsymbol": symbol, "transaction_type": side, "tag": tag, "quantity": qty, "at": CLOCK()}
        if how == "unclear":
            raise TimeoutError("read timed out")
        BT.note_order_owner(oid, "SNX_V1", side == "BUY")      # (as the router: only an order whose number came back)
        if self.dies:
            self.dies = False
            raise SystemExit("the app is closed")
        return oid

    def place_buy(self, symbol, token, qty):
        assert TOK[symbol] == token and symbol.startswith("SENSEX") and qty > 0
        if self.needs_ltp:
            from app.marketdata.ltp_store import LTPStore
            assert abs((LTPStore.get(symbol) or 0) - self.kite.price(symbol, CLOCK())[0]) < 1e-9, "the order has no price to go by"
        return self._place("BUY", symbol, qty), 0.0, qty

    def place_market_sell(self, symbol, qty):
        assert self.held.get(symbol, 0) >= qty > 0, f"sells {qty} of {self.held.get(symbol, 0)}"
        return self._place("SELL", symbol, qty)

    def get_orders(self):
        if self.blind:
            return []
        return [{**o, "filled_quantity": o["filled_qty"], "average_price": o["avg_price"], "order_timestamp": naive_ist(o.get("at") or CLOCK.t)} for i, o in self.orders.items() if i not in self.hides]

    def get_order_fill(self, oid):
        return {"found": False, "status": None, "filled_qty": 0, "avg_price": 0.0} if self.blind or oid not in self.orders else dict(self.orders[oid])

    def cancel_order(self, oid, symbol=None):
        o = self.orders[oid]
        o["cancels"] = o.get("cancels", 0) + 1
        if o["how"] not in ("never", "half") and o["status"] == "OPEN":
            o["status"] = "CANCELLED"

    def get_open_positions_or_none(self):
        if self.blind:
            return None
        return [{"tradingsymbol": s, "quantity": q, "average_price": 100.0} for s, q in self.held.items() if q]


# ───────────────────────────── the checks ─────────────────────────────
def main():
    X1, X2, X3 = (None, None, None)

    print("two whole sessions and the morning after, on paper")
    wipe()
    store = new_store(D1)
    mgr, eng, kite = build(D1, store=store)
    seen = {}
    real_gauge = eng._gauge

    def spy(m):
        seen[(eng.day, m)] = real_gauge(m)
        return seen[(eng.day, m)]
    eng._gauge = spy
    run(eng, at(D1, "09:04", 30), at(D1, "15:31"))
    r1 = rows()
    X1 = gauge_of(D1)
    want = book(D1, X1, r1)
    check("TC-SPH-0150", f"28 Dec: the trades of the day are core's own, signal by signal: {[(hm(m), leg) for m, leg, _, _ in want]}",
          as_trades(D1, r1) == want and len(want) >= 3 and {"morning", "break", "evening"} <= {w[1] for w in want}, (as_trades(D1, r1), want))
    bad = [exit_wrong(kite, r) for r in r1 if r["trade_class"] != "evening"]
    check("TC-SPH-0151", f"every sale of the day in the 2 seconds it is due, at the price of that moment: {[r['exit_reason'] for r in r1]}", bad == [None] * len(bad)
          and len(bad) >= 2, bad)
    m1, miss = readings({m: x for (d, m), x in seen.items() if d == D1}, X1)
    check("TC-SPH-0152", f"from {hm(m1)} on (the candles of the first minutes take three minutes) the gauge of every minute is the one of the whole day's candles",
          miss == [] and m1 <= mm("09:25") and sum(1 for (d, m) in seen if d == D1) == 370, (m1, miss[:5]))
    r = r1[0]
    check("TC-SPH-0153", "a breakout at 09:17 is bought at 09:18, before the first quote of the chains, for the strike of that minute's candles",
          hm(want[0][0]) == "09:17" and r["entry_time"] - at(D1, "09:18") in range(3, 6) and kite.price(r["symbol"], r["entry_time"])[0] == r["entry_price"],
          (r, eng.picks))
    ev = r1[-1]
    check("TC-SPH-0154", "bought at 15:15, 10 lots of the contract's own 20, group SNX, no stop, no target; held after the close",
          ev["trade_class"] == "evening" and ev["entry_time"] - at(D1, "15:15") in range(3, 8) and ev["exit_price"] is None and ev["qty"] == 200
          and ev["lot_size"] == 20 and ev["group_id"] == "SNX" and ev["sl_price"] == ev["tp_price"] == 0 and mgr.pos is not None and eng.phase() == "HOLDING_OVERNIGHT", ev)
    sl = r1[0]
    check("TC-SPH-0155", "the stop and target of a morning trade are in the row, a break has only a stop", abs(sl["sl_price"] - .88 * sl["entry_price"]) < .006
          and abs(sl["tp_price"] - 2 * sl["entry_price"]) < .006 and r1[1]["tp_price"] == 0 and abs(r1[1]["sl_price"] - .75 * r1[1]["entry_price"]) < .006, r1[:2])
    q = kite.asked
    early = [t for t, n in q if t < at(D1, "09:21")]
    burst = max(sum(1 for t, _ in q if a <= t < a + 1) for a in {t for t, _ in q})
    wide = [t for t, n in q if n > 21]
    check("TC-SPH-0156", f"Kite is asked once a minute for the chains ({len(wide)} calls for 370 minutes, at most {max(n for _, n in q)} names), never twice in a second, "
          "and before 09:21 only for the option bought", len(wide) == 370 and all((t - at(D1, "09:15")) % 60 <= 3 for t in wide) and burst == 1
          and all(t >= at(D1, "09:18", 3) for t in early), (len(wide), burst, [hm((t - at(D1, "09:15")) // 60) for t in early][:4]))
    fast = [t for t, tok in kite.hist_calls if t >= at(D1, "09:15") and tok == 265]
    check("TC-SPH-0157", f"one candle call a minute for the Sensex ({len(fast)} in the day), none before 09:18", len(fast) <= 380 and min(fast) >= at(D1, "09:18", 3), (len(fast), min(fast)))
    kept = {ix: store.get(ix, D1) for ix in INDEXES}
    from app.engine.snx_v1.test_sphinx_live import same
    bad = [(ix, same(kept[ix], M.lines(ix, D1), keys=("c", "g", "h", "p"))) for ix in INDEXES if kept[ix] and same(kept[ix], M.lines(ix, D1), keys=("c", "g", "h", "p"))]
    check("TC-SPH-0158", "after 15:30 the day's lines of all three chains are kept, the same as from the stored candles",
          all(kept.values()) and not bad and {k["src"] for k in kept.values()} == {"live"} and kept["S"]["expiry"] == "2026-12-31", bad or kept.keys())
    said = eng.live.evening
    check("TC-SPH-0159", "the evening reading keeps its numbers: three moves, the mean, the option prices now and usually", said["said"] == "call"
          and set(said["moves"]) == set(INDEXES) and all(v > 0 for v in said["moves"].values()) and said["now"] <= said["usual"], said)
    log = "\n".join(LOG)
    first = next((x for x in LOG if "[SNX][CHAIN] 09:20" in x), "")
    check("TC-SPH-0160", "the first answers and the fill say how many contracts came with a price, units and open interest", "Sensex" in first and "NIFTY" in first and "BankNifty" in first
          and first.count("with open interest") == 3 and "[SNX][FILL]" in log and "[ERR]" not in log, first or log[:600])

    n = len(ALERTS)
    run(eng, at(D2, "08:59"), at(D2, "09:15", 58))
    before = [t for t, _ in kite.asked if t >= day0(D2)]
    held = mgr.pos is not None and mgr.pos.carried
    run(eng, at(D2, "09:15", 58), at(D2, "09:16", 6))
    e2 = rows()[len(r1) - 1]
    check("TC-SPH-0161", "the evening option is sold at 09:16 of the next session; not one quote is asked for it before", held and before == []
          and e2["exit_reason"] == "NEXT_MORNING" and 0 <= e2["exit_time"] - at(D2, "09:16") <= 2 and mgr.pos is None, (before, e2))
    run(eng, at(D2, "09:16", 6), at(D2, "15:31"))
    X2 = core.gauge({ix: M.lines(ix, D2) for ix in INDEXES}, M.past(D2))
    r2 = rows()[len(r1):]
    free = (e2["exit_time"] - day0(D2)) // 60 - 555
    want = book(D2, X2, r2, free)
    lost = [r["exit_reason"] for r in r2]
    check("TC-SPH-0162", f"29 Dec (NIFTY's and BankNifty's expiry day): again core's trades: {[(hm(m), leg) for m, leg, _, _ in want]}, ended {lost}",
          as_trades(D2, r2) == want and len(want) >= 2 and [exit_wrong(kite, r) for r in r2] == [None] * len(r2), (as_trades(D2, r2), want, [exit_wrong(kite, r) for r in r2]))
    third = [s for s in signals_of(D2, X2, ("break",)) if s[0] > max((w[0] for w in want), default=0)]
    check("TC-SPH-0163", "after two losing range breaks the third break of the day is seen and not bought", len([r for r in r2 if r["trade_class"] == "break"]) == 2
          and third and any("after 2 losing trades" in t for _, t in eng.live.seen) and eng.live.losing["break"] == 2, (third, eng.live.seen, eng.live.losing))
    m1, miss = readings({m: x for (d, m), x in seen.items() if d == D2}, X2)
    check("TC-SPH-0164", "the second day's gauge reads the first day from the lines the engine kept itself", miss == [] and m1 <= mm("09:25") and len(eng.past["S"]) == 17,
          (m1, miss[:4], len(eng.past["S"])))
    check("TC-SPH-0165", "two whole days without an alert of any kind", ALERTS == [], ALERTS[:5])
    run(eng, at(D3, "09:05"), at(D3, "15:31"))
    X3 = core.gauge({ix: M.lines(ix, D3) for ix in INDEXES}, M.past(D3))
    r3 = rows()[len(r1) + len(r2):]
    want = book(D3, X3, r3)
    check("TC-SPH-0166", f"30 Dec, a day down on new NIFTY and BankNifty contracts: core's trades, puts: {[(hm(m), leg) for m, leg, _, _ in want]}",
          as_trades(D3, r3) == want and want and all(w[2] == 1 for w in want), (as_trades(D3, r3), want))

    # ── a restart in the day ──
    print("a restart in the middle of a trade")
    b = next(r for r in r1 if r["trade_class"] == "break")
    wipe()
    k2 = FakeKite()
    mgr, eng, _ = build(D1, kite=k2, morning_on=False)
    run(eng, at(D1, "09:05"), b["entry_time"] + 40)
    rid = mgr.pos and mgr.pos.row_id
    mgr2, eng2, k3 = build(D1, morning_on=False)
    seen2 = {}
    g2 = eng2._gauge
    eng2._gauge = lambda m: seen2.setdefault(m, g2(m))
    t0 = b["entry_time"] - b["entry_time"] % 60 + 40 * 60 + 30     # half a minute in: that minute has no answer of its own, its candle counts
    run(eng2, t0, at(D1, "15:16"))
    rr = rows()
    check("TC-SPH-0167", "the open trade is taken up with its stop, nothing is bought twice, and it leaves at 15:11", rid and mgr2 is not mgr and rr[0]["paper_trade_id"] == rid
          and rr[0]["exit_reason"] == "TIME" and 0 <= rr[0]["exit_time"] - at(D1, "15:11") <= 2 and [r["trade_class"] for r in rr] == ["break", "evening"], rr)
    m0 = (t0 - day0(D1)) // 60 - 555
    m1, miss = readings(seen2, X1)
    check("TC-SPH-0168", f"after the restart at {hm(m0)} the gauge is back at {hm(m1)}, the same as without it", miss == [] and m0 < m1 <= m0 + 5 and len(seen2) > 200, (m1, miss[:4]))

    wipe()
    mgr, eng, k = build(D1)
    CLOCK.t = at(D1, "10:30")
    lo = next(r for r in r1 if r["exit_reason"] == "SL") if any(r["exit_reason"] == "SL" for r in r1) else None
    sym = r1[0]["symbol"]
    fake_insert(paper_trade_id="gone-through", strategy_name="SNX_V1", trade_mode="PAPER", symbol=sym, token=TOK[sym], side="CE", entry_price=r1[0]["entry_price"],
                candle_ts=r1[0]["candle_ts"], sl_price=r1[0]["sl_price"], tp_price=r1[0]["tp_price"], qty=200, lots=10, lot_size=20, trade_class="morning", group_id="SNX")
    BOOK.execute("UPDATE paper_trades SET entry_time=?", (r1[0]["entry_time"],))
    t = at(D1, "11:30") if lo is not None else at(D1, "11:30")
    run(eng, t, t + 8)
    x = rows()[0]
    check("TC-SPH-0169", "an option that went through its stop while the app was closed is sold right after the start, at today's price, with a word",
          lo is not None and x["exit_reason"] == "SL" and x["exit_time"] - t <= 3 and x["exit_price"] == k.price(sym, x["exit_time"])[0]
          and any(a[0] == "LATE_EXIT" for a in ALERTS), (x, ALERTS))

    wipe()
    mgr, eng, k = build(D2)
    CLOCK.t = at(D1, "15:15", 4)
    esym = ev["symbol"]
    for pid, leg, mode in (("e", "evening", "PAPER"), ("m", "morning", "PAPER")):
        fake_insert(paper_trade_id=pid, strategy_name="SNX_V1", trade_mode=mode, symbol=esym, token=TOK[esym], side="CE", entry_price=100.0, candle_ts=at(D1, "15:14"),
                    sl_price=0, tp_price=0, qty=200, lots=10, lot_size=20, trade_class=leg, group_id="SNX")
    k.no_hist = (at(D2, "09:00"), at(D2, "09:58"))             # no warm-up, no candles: the sale must work all the same
    run(eng, at(D2, "09:41"), at(D2, "09:41", 20))
    x = {r["paper_trade_id"]: r for r in rows()}
    check("TC-SPH-0170", "the app was closed at 09:16: the evening option is sold on the first look at 09:41, even on a day that is not ready, and says so; an old day "
          "trade is closed as STALE", x["e"]["exit_reason"] == "NEXT_MORNING" and x["e"]["exit_time"] <= at(D2, "09:41", 3) and x["m"]["exit_reason"] == "STALE"
          and x["m"]["exit_price"] == 100.0 and {"LATE_EXIT", "STALE_ROW"} <= {a[0] for a in ALERTS} and not eng.ready, (x, ALERTS))
    run(eng, at(D2, "09:58"), at(D2, "09:59", 2))
    check("TC-SPH-0171", "…and once Kite gives the days before, the day goes on; nothing is bought for minutes that are gone", eng.ready and mgr.pos is None and eng.next_m >= 42,
          (eng.ready, eng.next_m))

    print("minutes without an answer")
    wipe()
    mgr, eng, k = build(D1, morning_on=False, evening_on=False)
    k.no_quote = (at(D1, "10:04"), at(D1, "10:08"))            # the breaks of 10:04 on (minute 49) come in this time
    run(eng, at(D1, "09:05"), at(D1, "10:20"))
    X = X1
    got = as_trades(D1, rows())
    sig = [m for m, *_ in signals_of(D1, X1, ("break",))]
    gone = {48, 49, 50, 51}
    want = next(m for m in sig if not ({m, m - 1, m - 2} & gone))
    check("TC-SPH-0172", f"Kite silent for four minutes: no range break in them nor in the two after ({[hm(m) for m in sig if m < want]} are left out), the next one is bought",
          eng.missed == 4 and got and got[0][0] == want and any("incomplete" in t for _, t in eng.live.seen), (eng.missed, got, want, eng.live.seen))
    check("TC-SPH-0173", "a silent Kite is asked again every 2 seconds for 15 seconds, not more", max(sum(1 for t, _ in k.asked if a <= t < a + 60) for a in
          range(at(D1, "10:04"), at(D1, "10:08"), 60)) <= 8 and len([x for x in LOG if "a missed minute" in x]) == 4, [x for x in LOG if "missed" in x][:5])
    n0 = sum(1 for t, tok in k.hist_calls if t >= at(D1, "10:07") and tok >= 700000)
    check("TC-SPH-0174", f"the candles of the missed minutes are read as soon as three are missing ({n0} contracts), and the minutes count again",
          [c.missed(60) for c in eng.chains.values()] == [[]] * 3 and n0 > 150, ([c.missed(60) for c in eng.chains.values()], n0))
    wipe()
    mgr, eng, k = build(D1, evening_on=False)
    k.no_quote = (at(D1, "09:21"), at(D1, "09:22", 30))
    seen3, g3 = {}, eng._gauge
    eng._gauge = lambda m: seen3.setdefault(m, g3(m))
    run(eng, at(D1, "09:05"), at(D1, "09:50"))
    m1, miss = readings(seen3, X1)
    check("TC-SPH-0202", f"Kite's first answer comes two minutes late: the candles are read after it, the gauge is there from {hm(m1)}, and right", miss == [] and m1 <= mm("09:27")
          and eng.chains["S"].missed(30) == [], (m1, miss[:4], eng.chains["S"].missed(30)))

    wipe()
    mgr, eng, k = build(D1)
    k.no_hist = (at(D1, "09:40"), at(D1, "09:50"))
    run(eng, at(D1, "09:05"), at(D1, "09:51"))
    check("TC-SPH-0175", "no Sensex candles for ten minutes: the decisions wait, one alert, then they go on in order", eng.next_m >= 35 and [a[0] for a in ALERTS].count("SPOT_MISSING") <= 1
          and any(a[0] == "SPOT_MISSING" for a in ALERTS), (eng.next_m, ALERTS))

    print("no gauge")
    wipe()
    k = FakeKite()
    k.no_oi = True
    mgr, eng, _ = build(D1, kite=k)
    run(eng, at(D1, "09:05"), at(D1, "11:00"))
    a = [x for x in ALERTS if x[0] == "SNX_GAUGE_OFF"]
    check("TC-SPH-0176", "Kite sends no open interest: said once, in words, no range break, the morning trade goes on", len(a) == 1 and "open interest" in a[0][1]
          and [r["trade_class"] for r in rows()][:1] == ["morning"] and "break" not in {r["trade_class"] for r in rows()} and "open interest" in (eng.gauge_note() or ""), (ALERTS, rows()))
    wipe()
    mgr, eng, k = build(D1, store=SL.LinesStore(TMP / "none.db"), morning_on=False)
    run(eng, at(D1, "09:05"), at(D1, "09:45"))
    a = [x for x in ALERTS if x[0] == "SNX_GAUGE_OFF"]
    check("TC-SPH-0177", "no option history on this machine: the same, with that reason", len(a) == 1 and "0 of the 8 sessions" in a[0][1] and rows() == [], ALERTS)
    st = SL.LinesStore(TMP / "later.db")
    calls = []

    def history(s, upto):
        calls.append(upto)
        for (ix, d), x in PAST.items():
            s.put(ix, d, x, expiry=M.expiry(ix, d).isoformat(), src=SL.HISTORY, sig="t")
        return {"sessions": 16, "built": 48, "kept": 0, "last": "2026-12-24", "missing": {"S": [], "N": [], "B": []}, "why": None}
    mgr, eng, k = build(D1, store=st, history=history, morning_on=False)
    run(eng, at(D1, "08:10"), at(D1, "08:10", 3))
    check("TC-SPH-0178", "the history is worked out from 08:00 on, once, up to yesterday", calls == [D1 - timedelta(days=1)] and len(st.days("S")) == 16, calls)

    print("the start of the day")
    wipe()
    mgr, eng, k = build(D1)
    k.no_hist, k.refuse = (at(D1, "09:00"), at(D1, "09:12")), {TOKEN["B"]: 1}     # logged in at 09:12; everybody asks then, one call is refused
    run(eng, at(D1, "09:05"), at(D1, "09:12", 30))
    first = eng.ready
    run(eng, at(D1, "09:12", 30), at(D1, "09:14"))
    check("TC-SPH-0204", "Kite is logged in at 09:12 and refuses one of the first calls: the day waits a minute for that index, it does not go on without it",
          not first and eng.ready and set(eng.chains) == set(INDEXES) and ALERTS == [], (first, eng.ready, list(eng.chains), ALERTS))
    mgr, eng, k = build(D1)
    k.refuse = {TOKEN["B"]: 999}
    run(eng, at(D1, "09:05"), at(D1, "09:12"))
    check("TC-SPH-0205", "BankNifty never gives its days before: after five tries the day goes on with the two other chains, and there is no evening trade",
          eng.ready and set(eng.chains) == {"S", "N"} and eng.live.ur["B"] is None and eng.live.moves(300)["B"] is None, (eng.ready, list(eng.chains)))
    wipe()
    mgr, eng, k = build(D1)
    good, mgr.open_rows_any_day = mgr.open_rows_any_day, lambda: 1 / 0
    run(eng, at(D1, "09:05"), at(D1, "09:08"))
    a = (eng.ready, [x[0] for x in ALERTS])
    mgr.open_rows_any_day = good
    run(eng, at(D1, "09:08"), at(D1, "09:09", 5))
    check("TC-SPH-0206", "the trade book cannot be read at the start: one alert, nothing is bought, and it is tried again until it can", a == (False, ["RESUME_FAIL"]) and eng.ready, (a, eng.ready))
    wipe()
    mgr, eng, k = build(D1, morning_on=False, evening_on=False)
    k.mute = {"B"}
    run(eng, at(D1, "09:05"), at(D1, "10:12"))
    X2c = core.gauge({"S": M.lines("S", D1), "N": M.lines("N", D1), "B": None}, M.past(D1))
    sig = [m for m, s in core.break_signals(M.ix[("S", D1)], X2c, CFG)]
    check("TC-SPH-0207", "Kite gives no price for one chain the whole day: the gauge reads the two others, and the range break goes on", sig and as_trades(D1, rows())[0][0] == sig[0]
          and abs(eng.gauge_x - X2c[eng.gauge_at]) < 1e-9 and any("BankNifty NOTHING" in x for x in LOG), (sig[:2], rows()[:1], eng.gauge_x))

    got = {}
    for mode in ("LIVE", "PAPER"):
        wipe()
        mgr, eng, k = build(D1, trade_execution_mode=mode)
        good, mgr.open_rows_any_day = mgr.open_rows_any_day, lambda: 1 / 0
        run(eng, at(D1, "09:05"), at(D1, "09:05", 40))
        first = [d["message"] for n, d in mgr.notifier.sent if n == "notify_critical"]
        run(eng, at(D1, "09:05", 40), at(D1, "09:10"))
        pages, state = [d["message"] for n, d in mgr.notifier.sent if n == "notify_critical"], eng.phase()
        mgr.open_rows_any_day = good
        run(eng, at(D1, "09:10"), at(D1, "09:12"))
        got[mode] = (first, len(pages), "cannot read its trade book" in "".join(pages), "ZeroDivision" in "".join(pages), state, eng.ready, eng.phase() == "NO_BOOK")
    check("TC-SPH-0334", "the trade book cannot be read for minutes after a start: on LIVE the phone hears it once, from the second try on, in plain words, for a trade may be open that nobody watches; on PAPER only the bell. "
          "The panel is told why nothing goes on, until the book can be read", got == {"LIVE": ([], 1, True, False, "NO_BOOK", True, False), "PAPER": ([], 0, False, False, "NO_BOOK", True, False)}, got)

    print("the option prices of one index stop")
    wipe()
    mgr, eng, k = build(D1, morning_on=False, evening_on=False)
    run(eng, at(D1, "09:05"), at(D1, "10:31"))                 # (the answer for 10:29 came at 10:30:01)
    quiet0 = codes_of("SNX_GAUGE_OFF")
    k.mute = {"B"}
    run(eng, at(D1, "10:31"), at(D1, "10:35"))
    early = codes_of("SNX_GAUGE_OFF")
    run(eng, at(D1, "10:35"), at(D1, "11:10"))
    a, note = codes_of("SNX_GAUGE_OFF"), eng.gauge_note()
    bought = [hm(r["candle_ts"] // 60 - day0(D1) // 60 - 555) for r in rows() if r["candle_ts"] >= at(D1, "10:30")]
    k.mute = set()
    run(eng, at(D1, "11:10"), at(D1, "11:13"))
    check("TC-SPH-0258", "BankNifty's option prices stop at 10:30: five minutes later one alert that names it and the time, the panel says the same, no range break meanwhile; when they are back the note goes",
          quiet0 == [] and early == [] and len(a) == 1 and "BankNifty since 10:30" in a[0][1] and note == "no option prices of BankNifty since 10:30" and bought == [] and eng.gauge_note() is None, (quiet0, early, a, note, bought, eng.gauge_note()))
    wipe()
    mgr, eng, k = build(D1, morning_on=False, evening_on=False)
    k.no_quote = (at(D1, "10:31"), at(D1, "10:41"))
    run(eng, at(D1, "09:05"), at(D1, "10:45"))
    a = codes_of("SNX_NO_PRICES")
    check("TC-SPH-0259", "Kite gives no option price at all for ten minutes: one alert for the three together. It says that the range break waits, and that the two other trades are still tried, not that nothing is bought", len(a) == 1
          and "Sensex, NIFTY and BankNifty since 10:30: the range break waits for them" in a[0][1] and "still tried, option by option" in a[0][1] and "buys nothing" not in a[0][1] and a[0][2] == "error"
          and codes_of("SNX_GAUGE_OFF") == [], ALERTS)
    got = []
    wipe()
    mgr, eng, k = build(D1, morning_on=False, evening_on=False)
    run(eng, at(D1, "11:00", 20), at(D1, "11:08"))             # started late in a minute: the first question goes out with the next one
    got.append((codes_of("SNX_GAUGE_OFF") + codes_of("SNX_NO_PRICES"), eng.gauge_at is not None))
    wipe()
    mgr, eng, k = build(D1, morning_on=False, evening_on=False)
    run(eng, at(D1, "09:05"), at(D1, "10:00"))
    for t in range(3, 27, 3):
        run(eng, at(D1, f"10:{t:02d}", 20), at(D1, f"10:{t:02d}", 35))      # the Mac sleeps and is awake for a few seconds now and then
    run(eng, at(D1, "10:30", 20), at(D1, "10:36"))
    got.append((codes_of("SNX_GAUGE_OFF") + codes_of("SNX_NO_PRICES"), eng.gauge_at is not None))
    wipe()
    mgr, eng, k = build(D1, trade_execution_mode="OFF", morning_on=False, evening_on=False)
    run(eng, at(D1, "09:05"), at(D1, "10:20", 20))
    eng.flat["trade_execution_mode"] = "PAPER"
    run(eng, at(D1, "10:20", 20), at(D1, "10:28"))
    got.append((codes_of("SNX_GAUGE_OFF") + codes_of("SNX_NO_PRICES"), eng.gauge_at is not None))
    check("TC-SPH-0311", "the app is started at 11:00:20, the Mac sleeps and wakes for a few seconds now and then, or Sphinx is switched from Off to Paper at 10:20:20: no alert that the range break is off or that "
          "Kite gives no prices, only because nobody had asked yet; a few minutes later the gauge is there", got == [([], True)] * 3, got)
    got = []
    for off in (2, 12):                                        # started at 11:00:20, and Kite does not answer for so many minutes
        wipe()
        mgr, eng, k = build(D1, morning_on=False, evening_on=False)
        k.no_quote = (at(D1, "11:00"), at(D1, "11:00") + 60 * off)
        run(eng, at(D1, "11:00", 20), at(D1, "11:20"))
        got.append(([a[1] for a in ALERTS], eng.gauge_at is not None))
    check("TC-SPH-0336", "after a start in the middle of the day Kite's first answers fail: for one or two minutes nothing is said, after five the bell says since when there are no option prices", got[0] == ([], True)
          and got[1][1] and len(got[1][0]) == 1 and "Kite gives no option prices since 11:0" in got[1][0][0], got)

    wipe()
    mgr, eng, k = build(D1, morning_on=False, evening_on=False)
    run(eng, at(D1, "09:05"), at(D1, "10:31"))
    ALERTS.clear()
    k.mute = {"S"}
    run(eng, at(D1, "10:31"), at(D1, "10:40"))
    k.mute = {"S", "N"}
    run(eng, at(D1, "10:40"), at(D1, "10:55"))
    a = [x[0] for x in ALERTS]
    k.mute = {"N"}
    run(eng, at(D1, "10:55"), at(D1, "10:58"))
    b2 = [x for x in ALERTS if x[0] == "SNX_GAUGE_OFF"]
    check("TC-SPH-0338", "the option prices of Sensex stop, and nine minutes later those of NIFTY: one alert, for the range break waits already; when only NIFTY's stay away the bell says that", a == ["SNX_NO_PRICES"]
          and len(b2) == 1 and "no option prices of NIFTY since 10:39" in b2[0][1], (a, b2, ALERTS))

    wipe()
    mgr, eng, k = build(D1, morning_on=False, evening_on=False)
    answer, slow = k.quote, at(D1, "10:20")

    def slowly(names):
        x = answer(names)
        if len(names) > 50 and slow <= CLOCK.t < slow + 30:    # Kite takes 40 seconds for this one
            CLOCK.t += 40
        return x
    k.quote = slowly
    seen4, g4, held, say4 = {}, eng._gauge, set(), eng._say_gauge
    eng._gauge = lambda m: seen4.setdefault(m, g4(m))
    eng._say_gauge = lambda m, x: (held.add(hm(m)) if eng.live.shaky else None, say4(m, x))      # (the minutes in which no range break is taken)
    run(eng, at(D1, "09:05"), at(D1, "10:45"))
    s, m = eng.chains["S"].snap, mm("10:19")
    off = {hm(q): round(abs(x - X1[q]), 3) for q, x in seen4.items() if np.isfinite(x) and abs(x - X1[q]) > 1e-9}
    check("TC-SPH-0335", "Kite's answer for 10:19 comes at 10:20:41: it is not used, for these prices may be of a later moment. The minute counts as missed, no range break is bought on it or on the next two, and from then "
          "on the gauge is right again to within a tenth", bool(s[m - 1]) and not s[m] and bool(s[m + 1]) and eng.missed == 1 and {x for x in held if x > "09:35"} == {"10:19", "10:20", "10:21"} and off and max([v for q, v in off.items() if q > "10:21"], default=0) < .1
          and min(off) >= "10:19", (bool(s[m]), eng.missed, held, off))

    print("no price at the moment of a buy")
    wipe()
    mgr, eng, k = build(D1, morning_on=False, break_on=False, min_units=10 ** 9)
    run(eng, at(D1, "15:00"), at(D1, "15:13", 30))
    k.no_quote = (at(D1, "15:13", 30), at(D1, "15:18"))
    run(eng, at(D1, "15:13", 30), at(D1, "15:17"))
    say = [x for _, x in eng.live.seen]
    check("TC-SPH-0337", "Kite's quotes fail at the evening buy, its candles come, and none of the ten options the app looks at traded enough: the panel says just that, and there is no alert that Kite gave no prices", rows() == []
          and codes_of("NO_QUOTE") == [] and any("none of the 10 options looked at traded" in x for x in say) and not any("Kite did not give" in x for x in say), (say, ALERTS))
    wipe()
    mgr, eng, k = build(D1, morning_on=False, break_on=False)
    run(eng, at(D1, "15:00"), at(D1, "15:13", 30))
    k.no_quote, real_hist = (at(D1, "15:13", 30), at(D1, "15:18")), k.historical_data

    def no_options(*p, **q):
        if int(q.get("instrument_token", p[0] if p else 0)) >= 700000:
            raise RuntimeError("Too many requests")
        return real_hist(*p, **q)
    k.historical_data = no_options
    run(eng, at(D1, "15:13", 30), at(D1, "15:17"))
    a = codes_of("NO_QUOTE")
    check("TC-SPH-0260", "Kite gives no option prices at the evening buy: the panel and one alert say so (not that no option was cheap enough)", rows() == [] and len(a) == 1 and a[0][2] == "error"
          and "Kite did not give the option prices" in a[0][1] and any("Kite did not give the option prices" in x for _, x in eng.live.seen) and not any("no option up to" in x for _, x in eng.live.seen), (a, eng.live.seen, ALERTS))

    print("the phone")
    from app.api import telegram_api as TA
    wipe()
    mgr, eng, k = build(D1, trade_execution_mode="LIVE")
    mgr.notifier, was, gate, told = None, TA.notify_critical, threading.Event(), []
    TA.notify_critical = lambda d: (gate.wait(20), told.append(d["message"]))
    try:
        t0 = time.monotonic()
        for i in range(3):
            with mgr._busy():
                mgr._alert(f"X{i}", f"message {i}", "critical")
        try:
            with mgr._busy():
                mgr._alert("X3", "message 3", "critical")
                raise RuntimeError("something went wrong in the middle of a sale")
        except RuntimeError:
            pass
        mgr._alert("X4", "message 4", "critical", raw="RuntimeError('x')")
        took, waiting, one = time.monotonic() - t0, list(told), sum(t.name == "snx_v1_phone" for t in threading.enumerate())
        gate.set()
        for _ in range(200):
            if len(told) == 5 and not mgr._mailing:
                break
            time.sleep(.01)
        with mgr._busy():
            mgr._alert("X5", "message 5", "critical")          # (and a later one starts the thread again)
        for _ in range(200):
            if len(told) == 6:
                break
            time.sleep(.01)
    finally:
        TA.notify_critical = was
        gate.set()
    check("TC-SPH-0339", "Telegram hangs for a while: buying, watching and selling go on, nothing waits for it. The messages come afterwards, all of them and in order, also the one from a sale in which something went wrong",
          took < 2 and waiting == [] and one == 1 and told == [f"message {i}" for i in range(6)], (round(took, 2), waiting, one, told))

    print("OFF, KILL, a late decision, the backstops")
    wipe()
    mgr, eng, k = build(D1, trade_execution_mode="OFF")
    run(eng, at(D1, "09:05"), at(D1, "10:20"))
    check("TC-SPH-0179", "OFF: nothing is bought, no chain is asked for, no alert", rows() == [] and k.asked == [] and ALERTS == [] and eng.diag.get("off", 0) >= 1, (k.asked[:3], ALERTS, eng.diag))
    eng.flat["trade_execution_mode"] = "PAPER"
    run(eng, at(D1, "10:20"), at(D1, "10:22"))
    check("TC-SPH-0180", "set to PAPER in the day: the chains are read from the next minute on", len(k.asked) >= 1 and eng.chains["S"].K, k.asked[:3])
    wipe()
    mgr, eng, k = build(D1, morning_on=False)
    run(eng, at(D1, "09:05"), b["entry_time"] + 8)
    p = mgr.pos
    res = mgr.kill_adapter()
    CLOCK.t += 1
    eng.tick(CLOCK.t)
    x = rows()[-1]
    check("TC-SPH-0181", "KILL sells the open trade at what it fetches now, in the kill switch's own words, and the day knows it is flat", p is not None and res["closed"] == 1
          and res["remaining"] == 0 and x["exit_reason"] == "KILL" and x["exit_price"] == k.price(x["symbol"], x["exit_time"])[0] and mgr.pos is None and eng.live.hold is None, (res, x))

    wipe()
    mgr, eng, k = build(D1)
    run(eng, at(D1, "09:05"), at(D1, "09:18"))
    run(eng, at(D1, "09:19", 10), at(D1, "09:19", 12))         # the Mac slept for 70 seconds
    check("TC-SPH-0182", "a breakout decided more than 60 s after its minute buys nothing, and says so", rows() == [] and any(a[0] == "LATE_DECISION" for a in ALERTS), (rows(), ALERTS))

    wipe()
    mgr, eng, k = build(D1, evening_on=False, morning_on=False)
    run(eng, at(D1, "15:18"), at(D1, "15:20"))
    psym = r1[1]["symbol"]
    mgr.open_trade(symbol=psym, token=TOK[psym], side="CE", leg="break", ltp=k.price(psym, CLOCK())[0], sig_ts=at(D1, "15:18"), stop_frac=.25)
    keep = eng.rules
    eng.rules = {**keep, "break": {**keep["break"], "out": 400}}    # its own sale at 15:11 is broken
    run(eng, at(D1, "15:20"), at(D1, "15:22", 4))
    x = rows()[-1]
    check("TC-SPH-0183", "the backstop sells a day trade from 15:22 and says that something is wrong", x["exit_reason"] == "EOD" and 0 <= x["exit_time"] - at(D1, "15:22") <= 2
          and any(a[0] == "EOD_BACKSTOP" for a in ALERTS), (x, ALERTS))
    eng.rules = keep
    import app.engine.snx_v1.sphinx_runtime as RT
    import app.utils.market_hours as MH
    from app.jobs.snx_live_eod import snx_live_eod_job
    RT._MANAGER, keep_day = mgr, MH.is_trading_day
    MH.is_trading_day = lambda d=None: True
    try:
        got = []
        for leg in ("break", "evening", "weekend"):
            CLOCK.t = at(D1, "15:23")
            mgr.open_trade(symbol=psym, token=TOK[psym], side="CE", leg=leg, ltp=200.0, sig_ts=at(D1, "15:18"))
            snx_live_eod_job()
            got.append((leg, mgr.pos is None, rows()[-1]["exit_reason"]))
            if mgr.pos is not None:
                mgr.close_trade(reason="MANUAL")
    finally:
        MH.is_trading_day = keep_day
    check("TC-SPH-0184", "the 15:23 job sells a day trade that is left, never the evening or the weekend trade", got == [("break", True, "EOD"), ("evening", False, None), ("weekend", False, None)], got)

    wipe()
    st = new_store(D1)
    mgr, eng, k = build(D1, store=st, evening_on=False, break_on=False, morning_on=False)
    k.ix_last = 359
    run(eng, at(D1, "15:02"), at(D1, "15:31"))
    got, bad = {ix: st.get(ix, D1) for ix in INDEXES}, []
    bad = [ix for ix in INDEXES if got[ix] is None or same(got[ix], M.lines(ix, D1), keys=("c", "g", "h", "p"))]
    check("TC-SPH-0203", "the index has no candles after 15:14: no alert, and the day's lines are kept all the same", bad == [] and ALERTS == [], (bad, ALERTS))

    print("an option that has stopped trading")
    wipe()
    mgr, eng, k = build(D1, evening_on=False, morning_on=False)
    run(eng, at(D1, "11:58"), at(D1, "12:00"))
    f, now, q4 = eng.feed, int(CLOCK.t), []
    for old in ((525.0, 5, 858.0), (525.0, 3600, 858.0), (525.0, 3600, 0.0), (0.0, 3600, 858.0), (525.0, 86400 * 4, 0.0)):
        k.old = {psym: old}
        q4.append(f.sale_quote(psym, now))
    check("TC-SPH-0185", "a sale's price: the last trade while it is fresh, the best bid once it is over a minute old, the old trade when nobody bids, nothing at all from "
          "another day", q4 == [(525.0, 525.0), (525.0, 858.0), (525.0, 525.0), (None, 858.0), (None, None)], q4)
    k.old = {psym: (100.0, 3600, 70.0)}
    mgr.open_trade(symbol=psym, token=TOK[psym], side="CE", leg="break", ltp=100.0, sig_ts=at(D1, "11:57"), stop_frac=.25)
    run(eng, at(D1, "12:00", 10), at(D1, "12:00", 14))
    held = mgr.pos is not None and mgr.pos.mark == 70.0
    k.old = {psym: (74.0, 5, 73.0)}
    run(eng, at(D1, "12:00", 14), at(D1, "12:00", 18))
    x = rows()[-1]
    check("TC-SPH-0186", "a bid under the stop does not sell, a trade under it does", held and x["exit_reason"] == "SL" and x["exit_price"] == 74.0, (held, x))
    mgr.open_trade(symbol=psym, token=TOK[psym], side="CE", leg="break", ltp=100.0, sig_ts=at(D1, "11:58"), stop_frac=.25)
    k.no_quote = (at(D1, "15:10"), at(D1, "15:12"))
    k.old = {}
    run(eng, at(D1, "15:10", 50), at(D1, "15:12", 4))
    x = rows()[-1]
    check("TC-SPH-0187", "no price at 15:11: the sale waits for one and says so, it is never booked at a made-up price", x["exit_reason"] == "TIME" and at(D1, "15:12") <= x["exit_time"] <= at(D1, "15:12", 3)
          and x["exit_price"] == k.price(psym, x["exit_time"])[0] and [a[0] for a in ALERTS].count("BROKER_UNREADABLE") == 1, (x, ALERTS))

    # ── real orders ──
    print("real orders (a fake broker)")
    wipe()
    k = FakeKite()
    ex = FakeExec(k)
    ex.needs_ltp = True
    mgr, eng, _ = build(D1, kite=k, executor=ex, trade_execution_mode="LIVE")
    run(eng, at(D1, "09:05"), at(D1, "15:31"))
    rl = rows()
    pair = lambda rs: [(r["candle_ts"], r["trade_class"], r["symbol"], r["exit_reason"]) for r in rs]
    buys, sells = ([o for o in ex.sent if o[0] == s] for s in ("BUY", "SELL"))
    check("TC-SPH-0188", "LIVE takes the same trades as PAPER, one order to buy and one to sell each, and only the evening option is left at the broker",
          pair(rl) == pair(r1) and len(buys) == len(rl) and len(sells) == len(rl) - 1 and {r["trade_mode"] for r in rl} == {"LIVE"} and
          {s: q for s, q in ex.held.items() if q} == {ev["symbol"]: 200} and ALERTS == [], (pair(rl), pair(r1), ex.sent, ex.held, ALERTS[:4]))
    lsym = psym

    def live(*how, held=None, blind=False):
        wipe()
        ex = FakeExec(k, how)
        ex.held.update(held or {})
        ex.blind = blind
        m, e, _ = build(D1, kite=k, executor=ex, trade_execution_mode="LIVE")
        CLOCK.t = at(D1, "12:00")
        return m, ex, lambda leg="break": m.open_trade(symbol=lsym, token=TOK[lsym], side="CE", leg=leg, ltp=100.0, sig_ts=at(D1, "11:59"), stop_frac=.25, lot=20)
    codes = lambda: [a[0] for a in ALERTS]
    m, ex, buy = live("part")
    px = buy()
    x = rows()
    check("TC-SPH-0189", "a buy that fills half: the rest is cancelled, the half is the position, with its real price", px == k.price(lsym, at(D1, "12:00"))[0] and m.pos.qty == 100 and x[0]["qty"] == 100
          and x[0]["lots"] == 5 and ex.orders["T1"]["status"] == "CANCELLED" and codes() == ["SNX_PART_FILL"], (px, x, ex.orders, ALERTS))
    m, ex, buy = live("dead")
    px = buy()
    check("TC-SPH-0190", "a buy that does not fill in 20 s is cancelled: no trade", px is None and m.pos is None and rows() == [] and ex.orders["T1"]["status"] == "CANCELLED" and codes() == ["BUY_DEAD"], ALERTS)
    m, ex, buy = live("refuse", "fill")
    a, b2 = buy(), buy()
    check("TC-SPH-0191", "an order that never left: no trade, the next signal may buy", a is None and b2 and codes() == ["BUY_FAIL"], (a, b2, ALERTS))
    m, ex, buy = live("never")
    a, b2 = buy(), buy()
    check("TC-SPH-0192", "a buy nobody can confirm: loud, no position is made up, and no second real buy that day", a is None and b2 is None and len(ex.sent) == 1 and m.pos is None
          and codes() == ["FILL_TIMEOUT", "NO_NEW_TRADES"] and ALERTS[0][2] == "critical", (ALERTS, ex.sent))
    print("the app is restarted while a real order is not settled")
    def start(ex):
        m, _, _ = build(D1, kite=k, executor=ex, trade_execution_mode="LIVE")
        CLOCK.t = max(CLOCK.t, at(D1, "12:00")) + 60
        m.new_day()                                            # (the first thing the engine does)
        for r in m.open_rows_any_day()[:1]:
            m.resume_row(r)
        return m, lambda: m.open_trade(symbol=lsym, token=TOK[lsym], side="CE", leg="break", ltp=100.0, sig_ts=at(D1, "11:59"), stop_frac=.25, lot=20)

    def kept(*how):
        wipe()
        BT.reset_app_orders()
        CLOCK.t = at(D1, "11:59")
        ex = FakeExec(k, how)
        return (ex,) + start(ex)
    ex, m, buy = kept("fill", "never")
    buy()
    s1 = m.close_trade(reason="TIME")
    m, buy = start(ex)
    s2, n2 = m.close_trade(reason="TIME"), len(ex.sent)
    ex.orders["T2"].update(status="COMPLETE", filled_qty=200, pending_qty=0, avg_price=111.0)
    ex.held[lsym] -= 200
    CLOCK.t += 60
    s3 = m.close_trade(reason="TIME")
    check("TC-SPH-0240", "a real sale still works at Zerodha when the app is restarted: the new run follows it and sends no second one (the account would end short)",
          s1 is None and s2 is None and n2 == 2 and s3 == 111.0 and len(ex.sent) == 2 and ex.held[lsym] == 0 and m.pos is None, (s1, s2, s3, ex.sent, ex.held))
    ex, m, buy = kept("never")
    a = buy()
    NOTE.unlink()                                              # (not written down, as before SNX_LIVE_SAFE_20261228: what is left is Zerodha's list)
    m, buy = start(ex)
    b2 = buy()
    ex.orders["T1"].update(status="COMPLETE", filled_qty=200, pending_qty=0, avg_price=100.0)
    m, buy = start(ex)
    c3 = buy()
    check("TC-SPH-0241", "a real buy nobody could confirm and nothing wrote down: no second one after a restart either, while it works and when it has filled into no trade of the app",
          a is None and b2 is None and c3 is None and len(ex.sent) == 1 and codes() == ["FILL_TIMEOUT", "NO_NEW_TRADES", "NO_NEW_TRADES"], (a, b2, c3, ex.sent, ALERTS))
    ex, m, buy = kept()
    buy()
    m.close_trade(reason="TIME")
    m, buy = start(ex)
    a = buy()
    check("TC-SPH-0242", "after a restart with a finished real trade behind it the next buy goes out as always", bool(a) and len(ex.sent) == 3 and codes() == [], (a, ex.sent, ALERTS))
    ex, m, buy = kept()
    buy()
    m, buy = start(ex)
    ex.blind = True
    a, n2 = m.close_trade(reason="SL"), len(ex.sent)
    ex.blind = False
    CLOCK.t += 60
    b2 = m.close_trade(reason="SL")
    check("TC-SPH-0243", "after a restart Zerodha cannot be read at the sale: no order, one alert, and it sells once as soon as it can", a is None and n2 == 1 and b2 and len(ex.sent) == 2
          and ex.held[lsym] == 0 and codes() == ["BROKER_UNREADABLE"], (a, b2, ex.sent, ALERTS))
    ex, m, buy = kept("half")
    a = buy()
    check("TC-SPH-0244", "a real buy fills half and its rest still works: the half is the position, and the message says that the order is asked about until it is settled (not that it was cancelled)",
          bool(a) and m.pos.qty == 100 and codes() == ["FILL_TIMEOUT"] and "until it is settled" in ALERTS[0][1] and m.late is not None, (a, ALERTS))

    print("a real buy that is settled late (the engine follows it)")

    def day(*how, d=D1, t0="11:58", t1="12:00", ex=None, **cfg):
        """A running engine with real orders; buy() is an order of that moment."""
        if ex is None:
            wipe()
            BT.reset_app_orders()
            ex = FakeExec(FakeKite(), how)
        ex.kite.old = {x: (100.0, 5, 100.0) for x in (lsym, esym)}      # these two trade at ₹100
        m, e, kk = build(d, kite=ex.kite, executor=ex, trade_execution_mode="LIVE", **{**dict(evening_on=False, morning_on=False, break_on=False), **cfg})
        run(e, at(d, t0), at(d, t1))

        def buy(leg="break", sym=lsym):
            sig = (int(CLOCK.t) // 60 - 1) * 60
            px = m.open_trade(symbol=sym, token=TOK[sym], side="CE", leg=leg, ltp=100.0, sig_ts=sig, stop_frac=None if leg == "evening" else .25, lot=20)
            if px is not None:
                e._took(leg, 0, e._m(sig), px, e._m(int(CLOCK.t)))       # (as the engine's own buy does)
            return px
        return ex, m, e, buy

    def later(ex, oid="T1", units=200, px=100.0, status="COMPLETE"):
        """What Zerodha says of the order now: so many units in all."""
        o = ex.orders[oid]
        ex.held[o["tradingsymbol"]] = ex.held.get(o["tradingsymbol"], 0) + units - o["filled_qty"]
        o.update(status=status, filled_qty=units, pending_qty=200 - units, avg_price=px)

    def goes_on(e, s, px=None, sym=lsym):
        if px is not None:
            e.feed.kite_fn().old[sym] = (px, 5, px)
        run(e, CLOCK.t, CLOCK.t + s)
    sent = lambda ex: [o[:3] for o in ex.sent]

    ex, m, e, buy = day("half")
    a = buy()
    goes_on(e, 20, a)
    q1, n1 = m.pos.qty, ex.orders["T1"]["cancels"]
    later(ex, px=102.0)
    goes_on(e, 31, 102.0)
    x = rows()
    check("TC-SPH-0246", "a buy fills half, its rest cannot be cancelled and fills later: it joins the trade (units, average price, stop, the stored row), its cancel is asked for again meanwhile, "
          "and when it is settled the app says so", q1 == 100 and n1 >= 3 and (m.pos.qty, m.pos.lots, m.pos.entry_px, m.pos.sl) == (200, 10, 102.0, 76.5) and len(x) == 1
          and (x[0]["qty"], x[0]["lots"], x[0]["entry_price"], x[0]["sl_price"], x[0]["state"]) == (200, 10, 102.0, 76.5, "OPEN") and e.live.hold["entry"] == 102.0 and e.live.hold["stop"] == 76.5
          and m.late is None and not NOTE.exists() and codes() == ["FILL_TIMEOUT", "SNX_ORDER_SETTLED"] and sent(ex) == [("BUY", lsym, 200)], (a, q1, n1, vars(m.pos), x, ALERTS))
    m.close_trade(reason="TIME", ltp=100.0)
    check("TC-SPH-0247", "…and its sale is one order of all its units", sent(ex)[1:] == [("SELL", lsym, 200)] and ex.held[lsym] == 0 and m.pos is None and rows()[0]["state"] == "CLOSED", ex.sent)

    ex, m, e, buy = day("never")
    a, none, b2 = buy(), m.pos is None, buy()
    later(ex, px=100.0)
    goes_on(e, 31, 100.0)
    held = m.pos is not None and (m.pos.qty, m.pos.entry_px, m.pos.sl, m.pos.leg, rows()[0]["trade_mode"], e.live.hold is not None, [n for n, _ in m.notifier.sent])
    goes_on(e, 3, 74.0)
    x = rows()
    c3 = buy()
    check("TC-SPH-0248", "a buy of which nothing had filled fills later: it is the trade then, with its stop and its message to the phone; meanwhile no second buy goes out, afterwards the next one does",
          a is None and none and b2 is None and held == (200, 100.0, 75.0, "break", "LIVE", True, ["notify_critical", "notify_trade_entry", "notify_critical"]) and x[0]["exit_reason"] == "SL" and bool(c3)
          and sent(ex) == [("BUY", lsym, 200), ("SELL", lsym, 200), ("BUY", lsym, 200)] and codes() == ["FILL_TIMEOUT", "NO_NEW_TRADES", "SNX_ORDER_SETTLED"], (a, b2, held, x, c3, ex.sent, ALERTS))

    ex, m, e, buy = day("never")
    a = buy()
    later(ex, units=0, px=0.0, status="CANCELLED")
    goes_on(e, 31)
    b2 = buy()
    check("TC-SPH-0249", "a buy that ends cancelled with nothing filled: said, and the next signal buys", a is None and bool(b2) and codes() == ["FILL_TIMEOUT", "SNX_ORDER_SETTLED"]
          and "nothing was bought" in ALERTS[1][1] and ALERTS[1][2] == "info" and len(ex.sent) == 2 and len(rows()) == 1, (a, b2, ALERTS, ex.sent))

    ex, m, e, buy = day("half")
    buy()
    goes_on(e, 3, 70.0)
    mid = rows()[0]["state"], ex.held[lsym], sent(ex)[1:], m.pos is None, e.live.losing["break"]
    b2 = buy()
    later(ex, px=100.0)
    n1 = next(s for s in range(1, 40) if (goes_on(e, 1), m.late is None and m.pos is None)[1])       # its next question comes within 30 s, the sale right after it
    x = rows()
    check("TC-SPH-0250", "the stop is hit while the rest of the buy still works: the half is sold and its trade is closed; the late half is a trade of its own and sold at once, never more than the "
          "account holds; no other buy before that; the two count as one losing trade", mid == ("CLOSED", 0, [("SELL", lsym, 100)], True, 1) and b2 is None and sent(ex)[2:] == [("SELL", lsym, 100)]
          and ex.held[lsym] == 0 and [(r["qty"], r["state"], r["exit_reason"]) for r in x] == [(100, "CLOSED", "SL")] * 2 and e.live.losing["break"] == 1 and e.live.hold is None and n1 <= 32
          and not NOTE.exists() and not SOLD.exists() and codes() == ["FILL_TIMEOUT", "NO_NEW_TRADES", "SNX_ORDER_SETTLED"], (mid, b2, n1, ex.sent, x, e.live.losing, ALERTS))

    import app.engine.snx_v1.sphinx_runtime as RT2
    from app.execution import kill_switch as KS
    keep_left, KS._book_left, keep_mgr = KS._book_left, (lambda sid: 0), RT2._MANAGER
    ex, m, e, buy = day("never")
    RT2._MANAGER = m
    buy()
    k1, v1, c1 = m.kill_adapter(), KS._VERIFIERS["SNX_V1"](), ex.orders["T1"]["cancels"]
    later(ex, px=100.0)
    goes_on(e, 40, 100.0)
    x, v2 = rows(), KS._VERIFIERS["SNX_V1"]()
    RT2._MANAGER, KS._book_left = keep_mgr, keep_left
    check("TC-SPH-0251", "KILL while a buy is not settled: it is cancelled once more and KILL says it is not done; what still fills is sold at once, then it is flat", k1["closed"] == 0 and k1["remaining"] == 1 and v1 == 1
          and c1 >= 2 and sent(ex) == [("BUY", lsym, 200), ("SELL", lsym, 200)] and ex.held[lsym] == 0 and [r["exit_reason"] for r in x] == ["KILL"] and v2 == 0 and m.pos is None, (k1, v1, c1, ex.sent, x, v2, ALERTS))

    ex, m, e, buy = day("fill")
    down = RuntimeError("all 2 relay(s) failed")
    down.unclear = False                                       # (the executor's word: nothing can have left)
    real_sell, ex.place_market_sell = ex.place_market_sell, lambda s, q: (_ for _ in ()).throw(down)
    buy()
    a = m.kill_adapter()["remaining"]
    ex.place_market_sell = real_sell
    goes_on(e, 10, 100.0)
    check("TC-SPH-0252", "KILL whose sale did not go out: the engine tries again by itself until it is sold, as the message says", a == 1 and m.pos is None and rows()[0]["exit_reason"] == "KILL"
          and ex.held[lsym] == 0, (a, rows(), ALERTS))

    wipe()
    BT.reset_app_orders()
    ex = FakeExec(FakeKite(), ["half"])
    m, e, _ = build(D1, kite=ex.kite, executor=ex, trade_execution_mode="LIVE")
    run(e, at(D1, "09:05"), at(D1, "09:19"))
    q1 = [(r["qty"], r["trade_class"]) for r in rows()]
    later(ex, px=ex.orders["T1"]["avg_price"])
    run(e, at(D1, "09:19"), at(D1, "15:31"))
    rl = rows()
    check("TC-SPH-0262", "a whole live day whose first buy fills half and the rest a minute later: the same trades as on paper, all of 200 units, two messages in the bell, only the evening option left",
          q1 == [(100, "morning")] and pair(rl) == pair(r1) and {r["qty"] for r in rl} == {200} and codes() == ["FILL_TIMEOUT", "SNX_ORDER_SETTLED"]
          and {s: q for s, q in ex.held.items() if q} == {esym: 200} and [o[2] for o in ex.sent] == [200] * len(ex.sent), (q1, pair(rl), pair(r1), ex.sent, ex.held, ALERTS))

    ex, m, e, buy = day("half")
    a = buy()
    later(ex, px=100.0)
    good, MG.grow_open_trade = MG.grow_open_trade, lambda *p, **q: 1 / 0
    goes_on(e, 31, 100.0)
    mid = m.pos.qty, rows()[0]["qty"], NOTE.exists(), codes()
    MG.grow_open_trade = good
    ex, m, e, buy = day(ex=ex, t0="12:05", t1="12:05")
    goes_on(e, 5, 100.0)
    x = rows()
    check("TC-SPH-0263", "the trade book cannot take the late units: said, the app watches all of them and the note stays, so that a restart still finds them and stores them", mid[:3] == (200, 100, True)
          and mid[3] == ["FILL_TIMEOUT", "LIVE_ROW_FAIL", "SNX_ORDER_SETTLED"] and m.pos.qty == 200 and x[0]["qty"] == 200 and not NOTE.exists(), (mid, x, ALERTS))
    BT.reset_app_orders()
    m, ex, buy = live("dead")
    real_drive, m._drive = m._drive, lambda *p: (real_drive(*p), ex.orders["T1"].update(status="CANCELLED", filled_qty=100, avg_price=0.0), ex.held.update({lsym: 100}),
                                                 type("R", (), dict(outcome="DEAD", filled_qty=100, avg_price=0.0, status="CANCELLED", message=""))())[-1]
    a = buy()
    check("TC-SPH-0264", "a cancelled buy of which Zerodha shows units but no price yet: the units are the trade, at the price of the position", bool(a) and m.pos.qty == 100 and m.late is None
          and codes() == ["FILL_TIMEOUT", "SNX_ORDER_SETTLED"], (a, ALERTS))

    print("the app is closed in the middle of a real buy")
    ex, m, e, buy = day("fill")
    ex.dies = True
    try:
        buy()
        a = "went on"
    except SystemExit:
        a = rows()
    ex, m, e, buy = day(ex=ex, t0="12:05", t1="12:05", d=D1)
    goes_on(e, 5, 100.0)
    x = rows()
    check("TC-SPH-0253", "closed right after the order had left, before its number was known: the new run finds it by its tag, it is the trade, and nothing is bought twice", a == [] and m.pos is not None
          and (m.pos.qty, m.pos.leg, m.pos.mode) == (200, "break", "LIVE") and m.pos.entry_px == ex.orders["T1"]["avg_price"] and len(x) == 1 and x[0]["state"] == "OPEN" and e.live.hold is not None
          and m.late is None and not NOTE.exists() and len(ex.sent) == 1 and "T1" in BT.order_owners(), (a, x, ALERTS, LOG[-6:]))
    ex, m, e, buy = day("half")
    a = buy()
    later(ex, px=101.0)
    ex, m, e, buy = day(ex=ex, t0="12:05", t1="12:05")
    goes_on(e, 5, 101.0)
    x = rows()
    check("TC-SPH-0254", "closed with half of it in the book, the rest fills meanwhile: the new run joins the two, no unit is counted twice", len(x) == 1 and (x[0]["qty"], x[0]["entry_price"], x[0]["state"]) == (200, 101.0, "OPEN")
          and m.pos.qty == 200 and e.live.hold["entry"] == 101.0 and len(ex.sent) == 1, (x, ALERTS))
    ex, m, e, buy = day("never", t0="15:12", t1="15:15")
    buy("evening", esym)
    later(ex, px=100.0)
    ex.orders.clear()                                          # Zerodha lists the orders of today only
    BT.reset_app_orders()
    ALERTS.clear()
    ex, m, e, buy = day(ex=ex, d=D2, t0="09:05", t1="09:16", evening_on=True)
    held = m.pos is not None and (m.pos.qty, m.pos.leg, m.pos.carried, m.pos.entry_px, e.phase())
    run(e, at(D2, "09:16"), at(D2, "09:17"))
    x = rows()
    check("TC-SPH-0255", "an evening buy fills after the app was closed: next morning the holdings show it, it is taken up and sold at 09:16 like any evening trade", held == (200, "evening", True, 100.0, "HOLDING_OVERNIGHT")
          and len(x) == 1 and x[0]["exit_reason"] == "NEXT_MORNING" and x[0]["exit_time"] - at(D2, "09:16") in range(0, 3) and ex.held[esym] == 0 and codes() == ["SNX_ORDER_SETTLED"], (held, x, ex.sent, ALERTS, LOG[-5:]))

    ex, m, e, buy = day("never", t0="15:12", t1="15:15")
    buy("evening", esym)
    later(ex, px=100.0)
    ex.orders.clear()
    BT.reset_app_orders()
    ALERTS.clear()
    units, ex.held[esym] = ex.held[esym], 0
    ex, m, e, buy = day(ex=ex, d=D2, t0="09:05", t1="09:16", evening_on=True)
    p1 = (m.late is not None, m.pos)
    ex.held[esym] = units
    run(e, at(D2, "09:16"), at(D2, "09:18"))
    x = rows()
    check("TC-SPH-0291", "the same morning, but Zerodha's positions are still empty in the first minute: one empty answer is not taken for \"nothing was bought\"; when they show the units, these are taken up and sold",
          p1 == (True, None) and len(x) == 1 and (x[0]["qty"], x[0]["state"], x[0]["exit_reason"]) == (200, "CLOSED", "NEXT_MORNING") and ex.held[esym] == 0 and m.late is None, (p1, x, ex.sent, ALERTS, LOG[-5:]))

    ex, m, e, buy = day("gone")
    a = buy()
    goes_on(e, 200)
    b2, n1 = buy(), codes()
    goes_on(e, 130)
    c3 = buy()
    check("TC-SPH-0256", "an order without an answer that Zerodha does not list: after five minutes it counts as never arrived, and the next signal buys", a is None and b2 is None
          and n1 == ["FILL_TIMEOUT", "NO_NEW_TRADES"] and bool(c3) and codes()[2:] == ["SNX_ORDER_SETTLED"], (a, b2, c3, ALERTS))
    ex, m, e, buy = day("never")
    ex.blind = False
    buy()
    ex.blind = True
    goes_on(e, 700)
    n = codes()
    ex.blind = False
    later(ex, units=0, px=0.0, status="CANCELLED")
    goes_on(e, 31)
    check("TC-SPH-0257", "Zerodha cannot be read for ten minutes after an unconfirmed buy: one more loud alert after five, asked at most every 30 seconds, and settled as soon as it answers",
          n == ["FILL_TIMEOUT", "SNX_ORDER_OPEN"] and "the buy order of 28 Dec, 12:00 is still not settled" in ALERTS[1][1] and ALERTS[1][2] == "critical" and codes()[2:] == ["SNX_ORDER_SETTLED"]
          and 20 <= sum(1 for x in LOG if "[LATE_BUY]" in x and "asked again in" in x) <= 32, (ALERTS, sum(1 for x in LOG if "[LATE_BUY]" in x)))
    ex, m, e, buy = day("never")                           # the phone: what needs a look into Kite
    phone = lambda: [(d["severity"], d["message"].split(": ")[1][:35], d["mode"]) for n, d in m.notifier.sent if n == "notify_critical"]   # noqa: E731
    free = []
    class Phone(Notif):                                    # noqa: E306
        def __getattr__(self, n):
            free.append(m._who)
            return super().__getattr__(n)
    m.notifier = Phone()
    buy()
    p1 = phone()
    goes_on(e, 280)
    p2 = phone()
    later(ex, units=0, px=0.0, status="CANCELLED")
    goes_on(e, 31)
    p3 = phone()
    for _ in range(3):
        m._alert("SNX_EXIT_STUCK", f"{lsym}: the sale did not go through", "critical")
        CLOCK.t += 200
    p4 = phone()
    CLOCK.t += 500
    m._alert("SNX_EXIT_STUCK", f"{lsym}: the sale did not go through", "critical")
    p5 = phone()
    m._alert("SNX_NO_PRICES", f"{lsym}: only an error", "error")
    m.cfg_fn = lambda: dict(core.FLAT_DEFAULTS, trade_execution_mode="PAPER")
    CLOCK.t += 700
    m._alert("EOD_BACKSTOP", f"{lsym}: a paper trade", "critical")
    check("TC-SPH-0266", "with real orders the phone hears what needs a look into Kite: that an order is not settled, and how it ended; the same kind of trouble at most every ten minutes, always "
          "after the buy or sale is through; nothing for a paper trade, and nothing that is no more than an error in the bell",
          [x[0] for x in p1] == ["error"] and "is not settled" in p1[0][1] and p2 == p1 and len(p3) == 2 and p3[1][0] == "info" and "is settled at Zerodha" in p3[1][1]
          and len(p4) == 3 and len(p5) == 4 and phone() == p5 and {x[2] for x in p5} == {"LIVE"} and set(free) == {None}, (p1, p2, p3, p4, p5, phone(), free))
    BT.reset_app_orders()

    print("the candles of NIFTY and BankNifty come late at 15:14")
    wipe()
    CLOCK.t = at(D1, "15:12")
    _, e, kl = build(D1)
    real_hist, late_ix = kl.historical_data, (256265, 260105)

    def hist(*p, **q):
        got = real_hist(*p, **q) or []
        if int(q.get("instrument_token", p[0] if p else 0)) not in late_ix:
            return got
        return [r for r in got if CLOCK.t >= (r["date"].replace(tzinfo=None) - datetime(1970, 1, 1)).total_seconds() - IST + 60 + 30]
    kl.historical_data = hist
    run(e, at(D1, "15:12"), at(D1, "15:14", 50))
    n0 = len(kl.hist_calls)
    run(e, at(D1, "15:14", 50), at(D1, "15:15", 40))
    asked = {t: [int(c) for c, x in kl.hist_calls[n0:] if x == t] for t in late_ix}
    check("TC-SPH-0245", "each of them is asked for every 2 seconds until it is there, half a minute here, and once more by the reading of the missed minutes (Kite answers 3 candle "
          "requests a second for the whole app)", all(4 < len(v) <= 17 for v in asked.values()), {t: len(v) for t, v in asked.items()})

    m, ex, buy = live("unclear")
    a = buy()
    check("TC-SPH-0193", "no answer to the order, but Zerodha lists it with all its units: taken as this trade, and settled", a and m.pos.qty == 200 and len(ex.sent) == 1 and m.late is None
          and codes() == ["FILL_TIMEOUT", "SNX_ORDER_SETTLED"], (a, ALERTS))
    m, ex, buy = live("gone", held={lsym: 60})
    a = buy()
    check("TC-SPH-0194", "…what the account held before is not taken for it", a is None and m.pos is None and codes() == ["FILL_TIMEOUT"], ALERTS)
    m, ex, buy = live(blind=True)
    a = buy()
    m2, ex2, buy2 = live()
    m2.executor = None
    b2 = buy2()
    m2.executor = object()
    c2 = buy2()
    check("TC-SPH-0195", "positions that cannot be read, no order connection, a broken one: no order is sent", a is None and ex.sent == [] and b2 is None and c2 is None
          and codes() == ["NO_EXECUTOR", "EXEC_CONTRACT"], ALERTS)

    BT.LEDGER.register("IC_V4", lambda: {lsym: -LOT})
    m, ex, buy = live()
    a = buy()
    BT.LEDGER.register("IC_V4", lambda: 1 / 0)
    b2 = buy()
    BT.LEDGER.clear()
    c2 = buy()
    check("TC-SPH-0210", "an option another strategy on the account has sold is not bought (Zerodha would close that sale), nor any while its positions cannot be read; a free one is",
          a is None and b2 is None and c2 and [o[:3] for o in ex.sent] == [("BUY", lsym, 200)], (a, b2, c2, ex.sent, ALERTS))

    m, ex, buy = live("fill", "part", "fill")
    buy()
    CLOCK.t += 60
    a = m.close_trade(reason="SL", ltp=70.0)
    left, st = m.pos.qty - m.pos.sold_units, rows()[0]["state"]
    b2 = m.close_trade(reason="SL", ltp=70.0)
    CLOCK.t += 61
    c2 = m.close_trade(reason="SL", ltp=70.0)
    check("TC-SPH-0196", "a sale that fills half: the trade stays open with the rest, waits, sells the rest once; nothing is sold twice", a is None and left == 100 and st == "OPEN" and b2 is None
          and c2 and [o[:3] for o in ex.sent] == [("BUY", lsym, 200), ("SELL", lsym, 200), ("SELL", lsym, 100)] and not any(ex.held.values()) and rows()[0]["exit_reason"] == "SL", (a, b2, c2, ex.sent, ALERTS))
    m, ex, buy = live("fill", "never")
    buy()
    a = m.close_trade(reason="TIME", ltp=70.0)
    CLOCK.t += 61
    b2 = m.close_trade(reason="TIME", ltp=70.0)
    n1 = len(ex.sent)
    ex.orders["T2"].update(status="COMPLETE", avg_price=71.5, filled_qty=200)
    ex.held[lsym] = 0
    CLOCK.t += 61
    c2 = m.close_trade(reason="TIME", ltp=70.0)
    check("TC-SPH-0197", "a sale that is not confirmed: no second order, it is asked about again, and booked at its own price when it is settled", a is None and b2 is None and n1 == 2
          and c2 == 71.5 and len(ex.sent) == 2 and rows()[0]["exit_price"] == 71.5 and set(codes()) == {"SNX_SALE_OUT"}, (a, b2, c2, ex.sent, ALERTS))
    m, ex, buy = live()
    buy()
    m.pos.carried = True                                                          # (of an earlier day: the orders of today do not tell what is left of it)
    ex.blind = True
    a = m.close_trade(reason="SL", ltp=70.0)
    k1 = m.kill_adapter()
    ex.blind = False
    ex.held[lsym] = 0
    got = []
    for _ in range(4):
        CLOCK.t += 61
        got.append(m.close_trade(reason="KILL", ltp=70.0, again=True))
    x = rows()[0]
    check("TC-SPH-0198", "an option of an earlier day, and holdings that cannot be read: no sale is sent and KILL says it is not done; then they show nothing of it, and no sale explains that: believed after two minutes, only the "
          "row is closed", a is None and k1["remaining"] == 1 and got == [None, None, 70.0, None] and len(ex.sent) == 1 and (x["exit_reason"], x["exit_price"]) == ("KILL", 70.0)
          and codes() == ["BROKER_UNREADABLE", "SNX_NOT_THERE", "BROKER_FLAT"], (a, k1, got, ex.sent, ALERTS))
    m, ex, buy = live()
    buy()
    CLOCK.t += 300
    ex.held[lsym] = 0
    ex.orders["K9"] = {**ex.orders["T1"], "order_id": "K9", "transaction_type": "SELL", "tag": None, "at": CLOCK.t - 60, "avg_price": 72.5}
    a = m.close_trade(reason="SL", ltp=70.0)
    check("TC-SPH-0265", "sold in Kite by hand: Zerodha's list shows that sale, so the row is closed at once, at the price got in Kite, and no order is sent", a == rows()[0]["exit_price"] == 72.5 and len(ex.sent) == 1 and rows()[0]["exit_reason"] == "BROKER_FLAT"
          and codes() == ["BROKER_FLAT"], (a, ex.sent, ALERTS))

    # ── SNX_WEEKEND_20261229 ── BEGIN
    print("the weekend trade: 29 Dec has no session, so 28 Dec is the last one before a break of two days")
    away = lambda d: trading(d) and d != D2                       # noqa: E731

    def closed_29(executor=None, **cfg):
        wipe()
        BT.reset_app_orders()
        kk = FakeKite()
        kk.shut = {D2}
        ex = FakeExec(kk, executor) if executor is not None else None
        return kk, ex, lambda d, st=None, **more: build(d, kite=kk, executor=ex, store=st, open_on=away, **{**cfg, **more})[:2]
    kk, _, start_ = closed_29()
    st = new_store(D1)
    mgr, eng = start_(D1, st)
    run(eng, at(D1, "09:04", 30), at(D1, "15:31"))
    w1 = rows()
    want = book(D1, X1, w1, gap=2)
    we = w1[-1]
    check("TC-SPH-0350", f"28 Dec: core's trades again, with the weekend trade in the evening trade's place: {[(hm(m), leg) for m, leg, _, _ in want]}", as_trades(D1, w1) == want and want[-1][1] == "weekend"
          and [r["trade_class"] for r in w1].count("evening") == 0 and as_trades(D1, w1)[:-1] == as_trades(D1, r1)[:-1], (as_trades(D1, w1), want))
    spot_ = float(M.ix[("S", D1)][359, 3])
    check("TC-SPH-0351", "bought at 15:15 for at most 0.6 % of the index, 200 units, no stop, no target; the backstop of 15:22 leaves it, and the panel says over the night", we["entry_time"] - at(D1, "15:15") in range(3, 8)
          and we["exit_price"] is None and we["qty"] == 200 and we["entry_price"] <= .006 * spot_ * 1.1 and we["sl_price"] == we["tp_price"] == 0 and eng.phase() == "HOLDING_OVERNIGHT"
          and eng.live.weekend["said"] == "call" and eng.live.weekend["days"] == 2 and ALERTS == [], (we, eng.live.weekend, ALERTS))
    run(eng, at(D3, "09:04", 30), at(D3, "09:19", 58))
    mid = (mgr.pos is not None and mgr.pos.carried, eng.phase(), [t for t, _ in kk.asked if day0(D3) <= t < at(D3, "09:19", 55)], len(rows()))
    run(eng, at(D3, "09:19", 58), at(D3, "15:31"))
    x, r3w = rows()[len(w1) - 1], rows()[len(w1):]
    check("TC-SPH-0352", "the next session is 30 Dec: it is not sold at 09:16 and nothing else is bought, it is sold at 09:20", mid[0] is True and mid[1] == "HOLDING_OVERNIGHT" and mid[3] == len(w1)
          and x["exit_reason"] == "NEXT_MORNING" and 0 <= x["exit_time"] - at(D3, "09:20") <= 2 and x["exit_price"] == kk.price(x["symbol"], x["exit_time"])[0] and ALERTS == [], (mid, x, ALERTS))
    check("TC-SPH-0353", "…after it the day goes on, and before New Year's Eve without a break the evening trade is asked again, not the weekend trade",
          all(r["entry_time"] >= x["exit_time"] for r in r3w) and not eng.live.night and eng.live.weekend["said"] is None and eng.live.evening["said"] is not None, (as_trades(D3, r3w), eng.live.weekend, eng.live.evening))

    kk, ex, start_ = closed_29(executor=[], trade_execution_mode="LIVE")
    mgr, eng = start_(D1)
    run(eng, at(D1, "09:05"), at(D1, "15:31"))
    wl = rows()
    left_ = {s: q for s, q in ex.held.items() if q}
    CLOCK.t = at(D3, "09:10")
    mgr, eng = start_(D3)                                      # the app is started new on 30 Dec
    run(eng, at(D3, "09:10"), at(D3, "09:19", 58))
    mid = mgr.pos is not None and (mgr.pos.leg, mgr.pos.carried, mgr.pos.mode, eng.phase()), len(ex.sent)
    run(eng, at(D3, "09:19", 58), at(D3, "09:21"))
    x = rows()[len(wl) - 1]
    check("TC-SPH-0354", "real orders: the same trades as on paper; only the weekend option is left at the broker; after a restart on 30 Dec it is taken up and sold at 09:20, one order",
          pair(wl) == pair(w1) and left_ == {we["symbol"]: 200} and mid == (("weekend", True, "LIVE", "HOLDING_OVERNIGHT"), 2 * len(wl) - 1) and ex.sent[-1][:3] == ("SELL", we["symbol"], 200)
          and len(ex.sent) == 2 * len(wl) and x["exit_reason"] == "NEXT_MORNING" and 0 <= x["exit_time"] - at(D3, "09:20") <= 2 and not any(ex.held.values()) and ALERTS == [], (pair(wl), pair(w1), left_, mid, ex.sent, x, ALERTS))

    def row_of(leg, sym, mode="PAPER"):
        CLOCK.t = at(D1, "15:15", 4)
        fake_insert(paper_trade_id=leg, strategy_name="SNX_V1", trade_mode=mode, symbol=sym, token=TOK[sym], side="CE", entry_price=100.0, candle_ts=at(D1, "15:14"), sl_price=0, tp_price=0,
                    qty=200, lots=10, lot_size=20, trade_class=leg, group_id="SNX")
    got = {}
    for leg, t0 in (("weekend", "09:18"), ("evening", "09:18"), ("weekend", "09:41")):
        kk, _, start_ = closed_29()
        row_of(leg, we["symbol"])
        mgr, eng = start_(D3)
        run(eng, at(D3, t0), at(D3, t0) + 180)
        got[(leg, t0)] = (rows()[0]["exit_reason"], rows()[0]["exit_time"], codes_of("LATE_EXIT") != [])
    ok = [got[("weekend", "09:18")][:2] == ("NEXT_MORNING", got[("weekend", "09:18")][1]) and 0 <= got[("weekend", "09:18")][1] - at(D3, "09:20") <= 2 and not got[("weekend", "09:18")][2],
          0 <= got[("evening", "09:18")][1] - at(D3, "09:18") <= 3, 0 <= got[("weekend", "09:41")][1] - at(D3, "09:41") <= 3 and got[("weekend", "09:41")][2]]
    check("TC-SPH-0355", "the app is started at 09:18: a weekend option waits for 09:20, an evening option goes at once; started at 09:41 the weekend option goes on the first look, and the app says it is late", ok == [True] * 3, (ok, got))

    kk, _, start_ = closed_29()
    row_of("weekend", we["symbol"])
    kk.no_hist = (at(D3, "09:00"), at(D3, "09:58"))
    mgr, eng = start_(D3, trade_execution_mode="OFF")
    run(eng, at(D3, "09:05"), at(D3, "09:21"))
    x = rows()[0]
    check("TC-SPH-0356", "Sphinx is switched to Off over the break and Kite gives no candles that morning: the weekend option is sold at 09:20 all the same", x["exit_reason"] == "NEXT_MORNING"
          and 0 <= x["exit_time"] - at(D3, "09:20") <= 2 and len(rows()) == 1, (x, ALERTS))

    kk, _, start_ = closed_29(weekend_on=False)
    mgr, eng = start_(D1)
    run(eng, at(D1, "09:05"), at(D1, "15:31"))
    y = rows()
    want = book(D1, X1, y, gap=2, legs=("evening", "morning", "break"))
    run(eng, at(D3, "09:05"), at(D3, "09:17"))
    x = rows()[len(y) - 1]
    check("TC-SPH-0357", "the weekend trade is switched off: before a break the evening trade is taken as on any other night, and sold at 09:16 of the next session", as_trades(D1, y) == want and want[-1][1] == "evening"
          and x["exit_reason"] == "NEXT_MORNING" and 0 <= x["exit_time"] - at(D3, "09:16") <= 2, (as_trades(D1, y), want, x))

    kk, _, start_ = closed_29(morning_on=False, break_on=False)
    mgr, eng = start_(D1)
    run(eng, at(D1, "15:00"), at(D1, "15:14", 20))
    eng.flat["weekend_on"] = False
    run(eng, at(D1, "15:14", 20), at(D1, "15:16"))
    a = [r["trade_class"] for r in rows()]
    kk, _, start_ = closed_29(morning_on=False, break_on=False, weekend_on=False)
    mgr, eng = start_(D1)
    run(eng, at(D1, "15:00"), at(D1, "15:14", 20))
    eng.flat["weekend_on"] = True
    run(eng, at(D1, "15:14", 20), at(D1, "15:16"))
    check("TC-SPH-0358", "its switch in Settings counts at once: off a minute before, the evening trade is taken; on a minute before, the weekend trade", (a, [r["trade_class"] for r in rows()]) == (["evening"], ["weekend"]), (a, rows()))

    last = lambda d: trading(d) and d != date(2026, 12, 31)      # noqa: E731
    wipe()
    mgr, eng, k = build(D3, open_on=last, morning_on=False, break_on=False)
    run(eng, at(D3, "15:00"), at(D3, "15:17"))
    check("TC-SPH-0359", "30 Dec before a holiday on the 31st, the day this week's contract ends: neither trade is taken, for nothing could be sold after the break, and the panel says why", rows() == [] and eng.live.night
          and eng.next_day == date(2027, 1, 1) and "contract ends" in (eng.live.weekend["why"] or "") and any("Weekend trade: no" in t for _, t in eng.live.seen), (rows(), eng.next_day, eng.live.weekend, eng.live.seen))

    ex, m, e, buy = day("never", t0="15:12", t1="15:15", open_on=away)
    buy("weekend", esym)
    later(ex, px=100.0)
    ex.orders.clear()                                          # Zerodha lists the orders of today only
    BT.reset_app_orders()
    ALERTS.clear()
    ex, m, e, buy = day(ex=ex, d=D3, t0="09:05", t1="09:19", 
                        weekend_on=True, open_on=away)
    held = m.pos is not None and (m.pos.qty, m.pos.leg, m.pos.carried, m.pos.entry_px, e.phase()), len(ex.sent)
    run(e, at(D3, "09:19"), at(D3, "09:21"))
    x = rows()
    check("TC-SPH-0360", "a real weekend buy fills after the app was closed: on 30 Dec the holdings show it, it is taken up, kept past 09:16 and sold at 09:20 with one order", held == ((200, "weekend", True, 100.0, "HOLDING_OVERNIGHT"), 1)
          and len(x) == 1 and x[0]["exit_reason"] == "NEXT_MORNING" and x[0]["exit_time"] - at(D3, "09:20") in range(0, 3) and ex.held[esym] == 0 and codes() == ["SNX_ORDER_SETTLED"], (held, x, ex.sent, ALERTS, LOG[-5:]))

    for why in ("KILL", "MANUAL"):
        kk, ex, start_ = closed_29(executor=[], trade_execution_mode="LIVE", morning_on=False, break_on=False)
        mgr, eng = start_(D1)
        run(eng, at(D1, "15:10"), at(D1, "15:31"))
        ex.how[:] = ["refuse"] * 60
        CLOCK.t = at(D2, "11:00")                              # the exchange is shut: Zerodha refuses the sale
        a = mgr.close_trade(reason=why)
        CLOCK.t += 60
        ex.how.clear()
        ex.orders.clear()
        BT.reset_app_orders()
        run(eng, at(D3, "09:05"), at(D3, "09:21"))
        x = rows()
        got[why] = a is None and len(x) == 1 and x[0]["exit_reason"] == why and at(D3, "09:15") <= x[0]["exit_time"] < at(D3, "09:16") and [o[0] for o in ex.sent] == ["BUY", "SELL"]
        got[why, 0] = (a, x[0], ex.sent)
    check("TC-SPH-0362", "KILL or a sale by hand over the break is refused by the closed exchange: the weekend option goes in the first minute of the next session, it does not wait for 09:20", got["KILL"] and got["MANUAL"], got)

    kk, ex, start_ = closed_29(executor=[], trade_execution_mode="LIVE", morning_on=False, break_on=False)
    mgr, eng = start_(D1)
    run(eng, at(D1, "15:10"), at(D1, "15:31"))
    ex.how[:] = ["refuse"] * 9999
    D4 = date(2026, 12, 31)
    run(eng, at(D3, "09:05"), at(D3, "09:30"))
    mid = mgr.pos is not None and mgr.pos.carried
    ex.how.clear()
    ex.orders.clear()
    BT.reset_app_orders()
    kk.old = {rows()[0]["symbol"]: (100.0, 5, 100.0)}           # (31 Dec is not in the made-up market)
    run(eng, at(D4, "09:05"), at(D4, "09:21"))
    x = rows()
    check("TC-SPH-0363", "a weekend option that could not be sold on its day is sold at 09:20 of the day after, not at the evening trade's 09:16", mid and len(x) == 1 and 0 <= x[0]["exit_time"] - at(D4, "09:20") <= 3
          and ex.sent[-1][:3] == ("SELL", x[0]["symbol"], 200) and [o[0] for o in ex.sent] == ["BUY", "SELL"], (mid, x, ex.sent[-3:], ALERTS[-3:]))

    ex, m, e, buy = day("half", t0="15:12", t1="15:15", open_on=away)
    a = buy("weekend", esym)
    later(ex, px=100.0)
    ex.orders.clear()
    BT.reset_app_orders()
    ALERTS.clear()
    ex, m, e, buy = day(ex=ex, d=D3, t0="09:05", t1="09:19", weekend_on=True, open_on=away)
    say = [z for z in ALERTS if z[0] == "SNX_ORDER_SETTLED"]
    check("TC-SPH-0364", "a real weekend buy that was settled over the break: the message names 09:20 for its sale", a is not None and len(say) == 1 and "sells them at 09:20" in say[0][1], (a, ALERTS))

    kk, _, _ = closed_29(morning_on=False, break_on=False)
    shut = {D2}
    mgr, eng, _ = build(D1, kite=kk, morning_on=False, break_on=False, open_on=lambda d: trading(d) and d not in shut)
    run(eng, at(D1, "11:55"), at(D1, "12:00"))
    shut.clear()                                               # the file with the holiday cannot be read any more
    run(eng, at(D1, "15:10"), at(D1, "15:16"))
    lost = eng.next_day, eng.live.night, [r["trade_class"] for r in rows()]
    kk, _, _ = closed_29(morning_on=False, break_on=False)
    mgr, eng, _ = build(D1, kite=kk, morning_on=False, break_on=False, open_on=lambda d: trading(d) and d not in shut)
    run(eng, at(D1, "11:55"), at(D1, "12:00"))
    was = eng.next_day, eng.live.night
    shut.add(D2)
    run(eng, at(D1, "15:10"), at(D1, "15:16"))
    x = rows()
    check("TC-SPH-0365", "a holiday that is entered at noon counts the same day: 15:14 sees the break and takes the weekend trade in the evening trade's place; one that is gone at 15:14 still counts", lost == (D3, True, ["weekend"]) and was == (D2, False)
          and (eng.next_day, eng.live.night, eng.live.weekend["days"]) == (D3, True, 2) and [r["trade_class"] for r in x] == ["weekend"], (lost, was, eng.next_day, eng.live.weekend, x))

    print("the yesterday rule")
    lim = round(abs(core.yesterday_move(M.ix[("S", D2)][NB - 1, 3], M.ix[("S", D1)][NB - 1, 3], M.ur[("S", D3)])) - .01, 3)
    tight = dict(CFG, yesterday_max=lim)
    wipe()
    st = new_store(D1)
    for d in (D1, D2):
        for ix in INDEXES:
            st.put(ix, d, M.lines(ix, d), expiry=M.expiry(ix, d).isoformat(), src=SL.HISTORY, sig="t")
    keep_flat = core.FLAT_DEFAULTS["yesterday_max"]
    core.FLAT_DEFAULTS["yesterday_max"] = lim                  # (no field of Settings: a limit that the day before D3 is just over)
    try:
        mgr, eng, k = build(D3, store=st)
        run(eng, at(D3, "09:05"), at(D3, "15:16"))
    finally:
        core.FLAT_DEFAULTS["yesterday_max"] = keep_flat
    y, want = rows(), None
    want = book(D3, X3, y, cfg=tight)
    free_ = [w[:3] for w in book(D3, X3, r3)]
    say = [t for _, t in eng.live.seen if "yesterday" in t]
    check("TC-SPH-0361", f"30 Dec with a limit just under the move of 29 Dec ({eng.live.moved:+.2f} usual ranges): the {('puts', 'calls')[eng.live.no_side == 0]} of the morning and break trade are left out, as core says, and the panel says why",
          eng.live.no_side is not None and as_trades(D3, y) == want and len(say) >= 1 and all(w[2] != eng.live.no_side or w[1] in core.NIGHTS for w in as_trades(D3, y)), (as_trades(D3, y), want, free_, eng.live.seen))
    # ── SNX_WEEKEND_20261229 ── END

    # ── the app's own files ──
    print("the app's own files (in the throw-away HOME)")
    import csv
    p = TMP / "home" / ".scalp-app" / "state" / "instruments.csv"
    p.parent.mkdir(parents=True, exist_ok=True)
    cols = ["instrument_token", "exchange_token", "tradingsymbol", "name", "last_price", "expiry", "strike", "tick_size", "lot_size", "instrument_type", "segment", "exchange"]
    with open(p, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(cols)
        w.writerows([[265, 1, "SENSEX", "SENSEX", 0, "", 0, 0, 0, "EQ", "INDICES", "BSE"], [408065, 1594, "INFY", "INFOSYS", 0, "", 0, .05, 1, "EQ", "NSE", "NSE"]])
        for name, ex, days, lot in (("SENSEX", "BFO", ("2026-12-24", "2026-12-31", "2027-01-07", ""), 20), ("NIFTY", "NFO", ("2026-12-29", "2027-01-05"), 65),
                                    ("BANKNIFTY", "NFO", ("2026-12-29", "2027-01-26"), 30), ("BANKEX", "BFO", ("2026-12-28",), 30), ("SENSEX50", "BFO", ("2026-12-28",), 60)):
            for e in days:
                for s in ("CE", "PE", "FUT"):
                    w.writerow([hash((name, e, s)) % 10 ** 7, 5, f"{name}{e}{s}", name, 0, e, 85000 if s != "FUT" else 0, .05, lot, s, ex + "-OPT", ex])
    import app.fetcher.zerodha_instruments as ZI                # ── THIN_HISTORY_20261229 ── the list leaves out expired contracts by the clock:
    real_now, ZI._now = ZI._now, lambda: datetime(D1.year, D1.month, D1.day, 9, 5, tzinfo=ZI.IST)     # hold it at D1, or this fails from 30 Dec 2026 on
    try:
        ch = SphinxFeed(lambda: None).chains(D1)
    finally:
        ZI._now = real_now
    check("TC-SPH-0208", "the contracts out of the instrument file as the app keeps it: Sensex 31 Dec (lot 20), NIFTY 29 Dec, BankNifty 29 Dec, calls and puts only",
          {ix: (str(e), sorted(v), {x["lot"] for x in v.values()}) for ix, (e, v) in ch.items()} == {ix: (e, [(85000.0, 0), (85000.0, 1)], {lot}) for ix, e, lot in
           (("S", "2026-12-31", 20), ("N", "2026-12-29", 65), ("B", "2026-12-29", 30))}, ch)
    from app.config.strategy_loader import load_strategy_config
    from app.db.migrations.runner import run_migrations
    from app.db.sqlite import DB_PATH, get_conn as app_conn
    import app.db.paper_trades_repo as PR
    assert str(DB_PATH).startswith(str(TMP)), DB_PATH
    run_migrations(app_conn())
    keep = MG.insert_paper_trade, MG.close_paper_trade, MG.get_conn
    MG.insert_paper_trade, MG.close_paper_trade, MG.get_conn = PR.insert_paper_trade, PR.close_paper_trade, PR.get_conn
    try:
        m = MG.SphinxManager(notifier=Notif(), clock=CLOCK, sleep=lambda s: None)
        cfg = m.cfg()
        CLOCK.t = at(D1, "15:15", 4)
        a = m.open_trade(symbol=esym, token=TOK[esym], side="CE", leg="evening", ltp=400.0, sig_ts=at(D1, "15:14"), lot=20)
        day, op = m.today_rows(day0(D1)), m.open_rows_any_day()
        m2 = MG.SphinxManager(notifier=Notif(), clock=CLOCK, sleep=lambda s: None)
        m2.resume_row(op[0], carried=True)
        CLOCK.t = at(D2, "09:16", 1)
        b2 = m2.close_trade(reason="NEXT_MORNING", ltp=460.0)
        r = dict(app_conn().execute("SELECT * FROM paper_trades WHERE strategy_name='SNX_V1'").fetchone())
        left = m2.open_rows_any_day()
    finally:
        MG.insert_paper_trade, MG.close_paper_trade, MG.get_conn = keep
    check("TC-SPH-0209", "with the app's own settings and paper book: PAPER, 10 lots, a buy, the restart, the sale, its result after charges", cfg == load_strategy_config("SNX_V1") and cfg["lots"] == 10
          and m.mode() == "PAPER" and a == 400.0 and len(day) == len(op) == 1 and op[0]["trade_class"] == "evening" and b2 == 460.0 and left == [] and r["exit_reason"] == "NEXT_MORNING"
          and r["qty"] == 200 and r["pnl_value"] == 12000.0 and 11500 < r["net_pnl"] < 12000 and abs(r["net_pnl"] - m2.last_net) < 1, (cfg, r, m2.last_net))

    from app.risk import execution_modes as XM
    keep_active, XM.shadow_active = XM.shadow_active, lambda sid: True
    try:
        for q, tid in ((100, "L1"), (100, "L2")):
            PR.insert_paper_trade(paper_trade_id=tid, strategy_name="SNX_V1", trade_mode="LIVE", symbol=esym, token=1, side="CE", entry_price=100.0, candle_ts=at(D3, "10:00"), sl_price=75.0,
                                  tp_price=0.0, rr=0.0, lots=5, lot_size=20, qty=q, group_id="SNX", trade_class="break")
        twin = [PR._shadow.link_for(t) for t in ("L1", "L2")]
        app_conn().execute("UPDATE paper_trades SET qty=40, lots=2 WHERE paper_trade_id=?", (twin[1],))      # a twin with a size of its own
        app_conn().commit()
        for tid in ("L1", "L2"):
            PR.grow_open_trade(tid, qty=200, lots=10, entry_price=102.0, sl_price=76.5, tp_price=0.0)
        PR.close_paper_trade(paper_trade_id="L1", exit_price=110.0, exit_reason="TIME")
        try:
            PR.grow_open_trade("L1", qty=400, lots=20, entry_price=1.0, sl_price=0.0, tp_price=0.0)
            shut = "grew"
        except RuntimeError:
            shut = "refused"
        got = {r["paper_trade_id"]: (r["qty"], r["lots"], r["entry_price"], r["sl_price"], r["pnl_value"]) for r in map(dict, app_conn().execute("SELECT * FROM trade_book WHERE candle_ts=?", (at(D3, "10:00"),)))}
    finally:
        XM.shadow_active = keep_active
    check("TC-SPH-0261", "in the app's own trade book: a real trade that grows takes its paper twin along when they had the same size, a twin of its own size stays, the result is that of all units, and a closed "
          "trade does not grow", got["L1"] == (200, 10, 102.0, 76.5, 1600.0) and got[twin[0]][:4] == (200, 10, 102.0, 76.5) and got["L2"][:3] == (200, 10, 102.0) and got[twin[1]][:3] == (40, 2, 100.0) and shut == "refused", (got, twin, shut))

    # ── the state route ──
    print("the state route")
    wipe()
    mgr, eng, k = build(D1)
    run(eng, at(D1, "09:05"), at(D1, "10:08"))
    import app.api.snx_state_routes as SR
    from app.license import license_state
    import app.db.sqlite as DBS
    RT._MANAGER, RT._ENGINE = mgr, eng
    DBS.get_conn = lambda: BOOK
    BOOK.row_factory = sqlite3.Row
    real = license_state.ui_level

    def as_(level):
        license_state.ui_level = lambda: level
        try:
            return SR.snx_state()
        finally:
            license_state.ui_level = real
    adm, std = as_("admin"), as_("standard")
    BOOK.row_factory = None
    pos, g = adm.get("position") or {}, adm.get("gauge") or {}
    import json
    json.dumps(adm, allow_nan=False)
    check("TC-SPH-0199", "the state route: position with leg, stop and target, the gauge with its history, the evening reading, the switches, the levels, the rules; it is plain JSON",
          adm.get("running") and adm["mode"] == "PAPER" and pos.get("leg") in core.LEGS and pos.get("sl") and g["value"] is not None and g["need"] == 1.25 and g["history"] == {"S": 16, "N": 16, "B": 16}
          and g["at"] == "10:06" and adm["switches"] == {"weekend": True, "evening": True, "morning": True, "break": True}
          and adm["weekend"] == {"night": False, "days": 1, "trend": None, "said": None, "why": None} and adm["yesterday"]["need"] == 1.2 and adm["yesterday"]["blocks"] is None
          and abs(adm["yesterday"]["move"] - eng.live.moved) < .006 and adm["cfg"]["weekend_sell"] == "09:20" and adm["cfg"]["morning_target_pct"] == 100 and adm["evening"]["moves"] is None and adm["levels"]["r1"] and adm["cfg"]["break_gauge"] == 1.25
          and adm["signals"] and adm["seen"] and adm["expiry"] == "2026-12-31" and adm["next_session"]["date"] == "2026-12-29", adm)
    leak = [x for x in ("signals", "seen", "levels", "picks", "refused", "next_session", "gauge", "evening", "weekend", "yesterday", "switches") if std.get(x)] + \
           [x for x in (std.get("cfg") or {}) if x not in ("lots", "lot_size")] + [x for x in ("leg", "sl", "tp") if (std.get("position") or {}).get(x) is not None]
    check("TC-SPH-0200", "…a standard licence keeps its position and trades, and no rule, reading, signal, level or leg", not leak and (std.get("position") or {}).get("symbol") == pos.get("symbol")
          and std.get("trades"), (leak, std))
    RT._MANAGER = RT._ENGINE = None
    e = as_("admin")
    check("TC-SPH-0201", "before the engine is up the route answers with the same fields, all empty", e["ok"] and not e["running"] and set(adm) == set(e), set(adm) ^ set(e))

    # ── THIN_HISTORY_20261229 ── (TD-422, DEF-409)
    d = date(2026, 12, 29)
    thin = {"sessions": 60, "last": "2026-12-28", "built": 1, "kept": 150, "missing": {"S": [], "N": ["2026-12-24", "2026-12-28"], "B": ["2026-12-28"]},
            "thin": {"S": [], "N": ["2026-12-24", "2026-12-28"], "B": []}, "why": None}
    said = []
    for r in (thin, {**thin, "thin": {"S": [], "N": [], "B": []}}):
        _, eng, _ = build(d, history=lambda s, u, r=r: r)
        del LOG[:]
        eng._history_start(d)
        said.append(next((x for x in LOG if x.startswith("[SNX][HISTORY]")), ""))
    check("TC-SPH-0415", "the log line of the option history says how many days of which index the store holds too little of; with none of them it is the line it was",
          "missing {'NIFTY': 2, 'BankNifty': 1}; too little of the option chain stored for {'NIFTY': 2}, any lines the app kept itself stay; complete;" in said[0]
          and "too little" not in said[1] and "missing {'NIFTY': 2, 'BankNifty': 1}; complete;" in said[1], said)
    got = {}
    for n in (0, 8):
        wipe()
        st = new_store(D1)
        for d_ in st.days("N")[:-n or None]:
            st.drop("N", d_)
        mgr, eng, k = build(D1, store=st, morning_on=False, evening_on=False)
        run(eng, at(D1, "09:05"), at(D1, "10:10"))
        got[n] = (len(eng.past["N"]), eng.gauge_at is not None, [a[1] for a in ALERTS if a[0] == "SNX_GAUGE_SHORT"], codes_of("SNX_GAUGE_OFF"))
    check("TC-SPH-0418", "NIFTY has no earlier days while Sensex and BankNifty have theirs: the gauge reads without it, and that is said once, in words; with 8 days nothing is said",
          got[0][:2] == (0, True) and len(got[0][2]) == 1 and "without NIFTY today: of the 8 earlier days needed, 0 are stored" in got[0][2][0] and got[0][3] == []
          and got[8] == (8, True, [], []), got)

    print(f"\n{'FAILED: ' + ', '.join(FAILS) if FAILS else 'all passed'}")
    return 1 if FAILS else 0


if __name__ == "__main__":
    try:
        rc = main()
    finally:
        import shutil
        shutil.rmtree(TMP, ignore_errors=True)
    sys.exit(rc)
