#!/usr/bin/env python3
# backend/app/engine/emc/test_ember_replay.py — ── EMBER_F_20270101 ── (TD-438) TC-EMF-0320…0326
#
# EMC_V1 "Ember" on real days of the past: the live engine trades six stored sessions, second by second from 09:04 to 15:31, through a broker that is
# made of the stored candles. What it reads and signals is compared with ember_core over the whole day at once, and its trades with those of the app's
# own backtest of that day.
# It needs the stored candles: EMBER_STORE names a folder with backtest.db, corpus/SENSEX.db and recorder/ (the app's backtest folder, or a copy).
# Without it the test says that it was skipped, and passes. The candles are only read. Throw-away HOME and trade book; no network; no broker.
#
#   EMBER_STORE=/a/copy/of/backtest python3 backend/app/engine/emc/test_ember_replay.py
import os
import shutil
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

REPO = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO / "backend"))
STORE = Path(os.environ.get("EMBER_STORE") or "/nowhere")

import numpy as np                                                               # noqa: E402

import app.engine.emc.test_ember_engine as E                                     # noqa: E402  (its clock, trade book and throw-away HOME)
from app.engine.emc.test_ember_engine import ALERTS, CLOCK, FAILS, SIDES, T, at, check, core, day0, rows, run      # noqa: E402
from app.backtest.emc import ember_data as ED, ember_runner as RUN, ember_sim as SIM      # noqa: E402
from app.backtest.tools import corpus_sanitizer                                  # noqa: E402
from app.engine.emc import ember_lines as EL                                     # noqa: E402
from app.engine.emc.ember_core import INDEXES, NB, STEP, hm, mm                  # noqa: E402
from app.engine.emc.ember_live import EmberDay                                   # noqa: E402
from app.engine.snx_v1.sphinx_feed import EXCH, KEY, NAME, SAY                   # noqa: E402

corpus_sanitizer.ensure_corpus_sane = lambda *a, **k: {}                         # (it would write into the stored candles; they are put right already)
DAYS = ("2024-07-02", "2024-08-16", "2025-04-23", "2025-05-27", "2026-04-28", "2026-12-31")      # three of NIFTY, three of Sensex: every way in, every reason of a sale
CLOSED = {"2024-08-16": ("10:20", "10:24"), "2026-04-28": ("10:20", "10:24")}     # the app is closed in between, with a trade open (a Sensex day, and a NIFTY day after a losing trade)


class StoredKite:
    """One stored day as Kite would have shown it. In the first two seconds of a minute every price is the close of the minute before; then the minute goes from its
    open to its low, its high and its close. Units and open interest as they are stored. A question for a whole option chain (the engine asks 2 to 15 seconds after the
    minute) is always answered with the end of the minute before, so that its readings can be held against the stored candles to the last digit."""

    def __init__(self, src, d):
        self.src, self.d, self.asked, self.opts, self.bars, self.of, self.sym = src, d, [], {}, {}, {}, {}
        for ix in INDEXES:
            how = src.chain_of(ix, d)
            if isinstance(how, str):
                continue
            K, C, V, OI = src.chain(ix, d, how[0])
            real = np.isfinite(C) & (np.nan_to_num(V) > 0)
            q = np.maximum.accumulate(np.where(real, np.arange(NB), -1), axis=2)  # the last minute up to this one in which it traded
            pick = lambda a: np.where(q >= 0, np.take_along_axis(np.nan_to_num(a), np.maximum(q, 0), 2), 0.0)      # noqa: E731,B023
            self.of[ix] = (how[0], K, pick(C), np.cumsum(np.where(real, V, 0.0), axis=2), pick(OI), q, src.trade(ix, d, how[0], False), OI)
            for i, k in enumerate(K):
                for s in (0, 1):
                    self.opts[f"{NAME[ix]}{date.fromisoformat(how[0]):%y%b%d}{int(k)}{SIDES[s]}".upper()] = (ix, i, s)
        self.tok = {x: 800000 + n for n, x in enumerate(sorted(self.opts))}
        self.sym = {v: k for k, v in self.tok.items()}

    def instruments(self):
        return T.pd.DataFrame([{"name": NAME[ix], "exchange": EXCH[ix], "instrument_type": SIDES[s], "expiry": date.fromisoformat(self.of[ix][0]), "strike": self.of[ix][1][i],
                                "tradingsymbol": x, "instrument_token": self.tok[x], "lot_size": {"N": RUN.LOT_N, "S": RUN.LOT_S}[ix]} for x, (ix, i, s) in self.opts.items()])

    @staticmethod
    def path(o, h, lo, c, s):
        return o if s < 20 else lo if s < 40 else h if s < 56 else c

    def price(self, sym, t, old=2):
        """(last price, units of the day, open interest, epoch of the last trade) or None: no trade today yet."""
        ix, i, s = self.opts[sym]
        _, K, last, cum, oi, q, trade, _ = self.of[ix]
        m, sec = min(NB, (int(t) - day0(self.d)) // 60 - 555), int(t) % 60
        x = trade.option(K[i], s)
        if sec > old and 0 <= m < NB and x.real[m]:
            return round(float(self.path(x.o[m], x.h[m], x.l[m], x.c[m], sec)), 2), int(cum[i, s, m - 1] if m else 0) + int(x.v[m]), float(oi[i, s, m - 1] if m else 0), int(t)
        if m < 1 or q[i, s, m - 1] < 0:
            return None
        return round(float(last[i, s, m - 1]), 2), int(cum[i, s, m - 1]), float(oi[i, s, m - 1]), day0(self.d) + (556 + int(q[i, s, m - 1])) * 60 - 1

    def quote(self, names):
        t, out = int(CLOCK()), {}
        self.asked.append((t, len(names)))
        m, sec, old = (t - day0(self.d)) // 60 - 555, t % 60, 15 if len(names) > 20 else 2
        for n in names:
            ix = next((k for k, v in KEY.items() if v == n), None)
            if ix is not None:
                A = self.src.index_day(ix, self.d)
                out[n] = {"last_price": round(float(A[min(m, NB) - 1, 3] if m >= NB or (sec <= old and m > 0) else self.path(*A[max(m, 0)], sec)), 2)}
                continue
            p = self.price(n.split(":", 1)[1], t, old)
            if p is None:                                      # no trade yet today: Kite shows the price of the session before, without units
                out[n] = {"last_price": 111.0, "volume": 0, "oi": 0, "last_trade_time": datetime(self.d.year, self.d.month, self.d.day) - timedelta(hours=9)}
            else:
                out[n] = {"last_price": p[0], "volume": p[1], "oi": p[2], "last_trade_time": datetime(1970, 1, 1) + timedelta(seconds=p[3] + T.IST),
                          "depth": {"buy": [{"price": round(p[0] - .05, 2), "quantity": 20}], "sell": []}}
        return out

    def historical_data(self, instrument_token, from_date, to_date, interval, oi=False):
        ix, out = T.IX_OF.get(int(instrument_token)), []
        fr, to = (int((x - datetime(1970, 1, 1)).total_seconds()) - T.IST for x in (from_date, to_date))
        for d in self.src.days[ix] if ix else [self.d]:
            if day0(d) + 86400 <= fr or day0(d) > to or d > self.d:
                continue
            if ix:
                A, real = self.src.index_day(ix, d), None
            else:
                a, i, s = self.opts[self.sym[int(instrument_token)]]
                x = self.of[a][6].option(self.of[a][1][i], s)
                A, real = np.column_stack([x.o, x.h, x.l, x.c]), x.real
            for m in range(NB):
                ts = day0(d) + (555 + m) * 60
                if ts > to or ts + 60 > CLOCK():
                    break
                if ts >= fr and (real is None or real[m]):
                    r = {"date": datetime.fromtimestamp(ts, T.TZ), **dict(zip(("open", "high", "low", "close"), map(float, A[m]))), "volume": 0 if ix else int(x.v[m])}
                    if oi:
                        r["oi"] = 0 if ix else int(np.nan_to_num(self.of[a][7][i, s, m]))
                    out.append(r)
        return out


class Past:
    """The stored candles around one day, and what the backtest makes of them."""

    def __init__(self, d, lines):
        self.d, self.lines = d, lines
        self.src = ED.open_stores(STORE / "backtest.db")
        self.src.load(d - timedelta(days=RUN.BACK_DAYS), d + timedelta(days=RUN.AFTER_DAYS))
        self.hist, self.avg, self.left = SIM.History(self.src, lines), {ix: SIM.averages_before(self.src, ix) for ix in INDEXES}, RUN.left_of(self.src.days)

    def index(self):
        how = {ix: self.src.chain_of(ix, self.d) if self.d in self.src.at[ix] else "nothing" for ix in INDEXES}
        left = {ix: None if isinstance(v, str) else self.left(ix, self.d, v[0]) for ix, v in how.items()}
        ix = core.index_of(left["N"], left["S"], core.FLAT_DEFAULTS)
        return ix, left[ix]

    def at_once(self, ix, left):
        """The signals of ember_core over the whole day in one go, as the backtest has them. -> {minute: signals}"""
        src, d, i = self.src, self.d, self.src.at[ix][self.d]
        day = core.Day(src.index_day(ix, d), [src.index_day(ix, x) for x in src.days[ix][max(0, i - core.RANGE_DAYS):i]], left, self.avg[ix][d])
        t, u = self.hist.get(ix, d), self.hist.usual(ix, d)
        return core.signals(day, u.quiet(t), u.loud(t), t.share, core.FLAT_DEFAULTS, core.parts_of(ix, core.FLAT_DEFAULTS))

    def shown(self, ix):
        """The day's lines out of what Kite would have shown: an option without units in a minute did not trade in it. (Some stored Sensex days have a candle there all
        the same, with the price of before; the backtest reads it.)"""
        how = self.src.chain_of(ix, self.d)
        if isinstance(how, str):
            return None
        K, C, V, OI = self.src.chain(ix, self.d, how[0])
        still = ~(np.nan_to_num(V) > 0)
        return core.day_lines(K, np.where(still, np.nan, C), V, np.where(still, np.nan, OI), self.src.index_day(ix, self.d)[:, 3], STEP[ix])

    def empty(self, ix, kept):
        """The minutes in which not one option of the chain was traded and of which the app knows nothing: Kite's answer was the one before once more (28 Apr 2026, Sensex,
        15:29). In the middle of the day such a minute comes in with the candles asked for afterwards; after the last one nothing is asked for."""
        V = self.src.chain(ix, self.d, self.src.chain_of(ix, self.d)[0])[2]
        return {hm(m) for m in np.flatnonzero(~(np.nan_to_num(V) > 0).any((0, 1)) & ~np.isfinite(kept).any(0))}

    def engine_store(self):
        """The history file of a computer that knows the sessions before the day, and nothing of the day itself."""
        st = EL.LinesStore(T.TMP / f"replay_{self.d}.db")
        for ix in INDEXES:
            for x in self.src.days[ix][:self.src.at[ix].get(self.d, len(self.src.days[ix]))][-core.BACK:]:
                if self.hist.get(ix, x) is not None:
                    r = self.lines.get(ix, x)
                    st.put(ix, x, r["lines"], expiry=r["expiry"], src=EL.HISTORY, sig="t")
        return st

    def is_open(self, x):
        from app.utils.market_hours import is_trading_day
        known = {*self.src.days["N"], *self.src.days["S"]}
        return x in known if x <= max(known) else is_trading_day(x)


def replay(d, lines, closed=None):
    """One stored day, live; closed = (the app is closed at, and started again at). -> what the engine saw and did, beside ember_core at once and the backtest"""
    p = Past(d, lines)
    ix, left = p.index()
    kite, found, real = StoredKite(p.src, d), {}, EmberDay.read

    def read(self, m, a, ok):
        found[m] = real(self, m, a, ok)
        return found[m]
    EmberDay.read = read
    E.wipe()
    try:
        how = dict(kite=kite, store=p.engine_store(), instruments=kite.instruments, open_on=p.is_open)
        mgr, eng, _ = E.build(d, **how)
        run(eng, at(d, "09:04", 30), at(d, closed[0] if closed else "15:31"))
        if closed:
            mgr, eng, _ = E.build(d, **how)
            run(eng, at(d, closed[1]), at(d, "15:31"))
    finally:
        EmberDay.read = real
    minute = lambda ts: (int(ts) - day0(d)) // 60 - 555                          # noqa: E731
    live = [(r["trade_class"], r["side"], float(kite.of[ix][1][kite.opts[r["symbol"]][1]]), minute(r["candle_ts"]), minute(r["entry_time"]), minute(r["exit_time"] or 0), r["exit_reason"],
             r["entry_price"], r["exit_price"], r["qty"]) for r in rows()]
    b = RUN.run_ember_backtest(db_path=str(STORE / "backtest.db"), strategy_id="EMC_V1", underlying="NIFTY", date_from=d, date_to=d, lines_path=str(lines.path))
    test = [(t.leg, t.instrument_type, t.strike, mm(t.condition.split("signal ")[1][:5]), minute(t.entry_ts), minute(t.exit_ts), t.exit_reason, t.entry_price, t.exit_price, t.qty) for t in b["trades"]]
    shown, u, kept = {i: p.shown(i) for i in INDEXES}, p.hist.usual(ix, d), {i: eng.store().get(i, d) for i in INDEXES}
    t = core.Session(shown[ix])
    out = dict(ix=ix, left=left, eng=eng, live=live, test=test, found={m: v for m, v in found.items() if v}, want=p.at_once(ix, left), alerts=list(ALERTS),
               readings=[off_by(a, b, eng.read_m + 1) for a, b in ((eng.live.quiet, u.quiet(t)), (eng.live.loud, u.loud(t)), (eng.live.share, t.share))],
               evening={i: [m for m in E.differ(kept[i]["lines"], x) if m not in p.empty(i, kept[i]["lines"])] if kept[i] else "nothing kept" for i, x in shown.items() if x is not None})
    p.src.close()
    return out


def off_by(a, b, upto=NB):
    """The largest difference of two lines, and the minutes at which only one of them has a value."""
    a, b = np.asarray(a, float)[:upto], np.asarray(b, float)[:upto]
    both = np.isfinite(a) & np.isfinite(b)
    return (float(np.max(np.abs(a - b)[both])) if both.any() else 0.0), [hm(m) for m in np.flatnonzero(np.isfinite(a) != np.isfinite(b))]


def there(d, lines):
    """Are the candles of both indexes and their options stored for this day?"""
    p = Past(d, lines)
    ok = all(d in p.src.at[ix] and not isinstance(p.src.chain_of(ix, d), str) for ix in INDEXES)
    p.src.close()
    return ok


def same(live, test):
    """The backtest's trades: way in, side, strike, signal minute and reason; bought and sold in the backtest's minute or in the one after it, never before."""
    return len(live) == len(test) and all(a[:4] == b[:4] and a[6] == b[6] and 0 <= a[4] - b[4] <= 1 and 0 <= a[5] - b[5] <= 1 for a, b in zip(live, test))


def words(trades):
    return [f"{v[0]} {v[1]} {v[2]:.0f}, signal {hm(v[3])}, {hm(v[4])} to {hm(v[5])} {v[6]}" for v in trades]


def main():
    if not (STORE / "backtest.db").exists():
        print("skipped: this test reads real days of the past. EMBER_STORE names the folder with their candles (backtest.db, corpus/SENSEX.db, recorder/)")
        return 0
    if (STORE / EL.FILE_NAME).exists():
        shutil.copy(STORE / EL.FILE_NAME, T.TMP / "lines.db")                     # (the option chains it has worked out already; without it this takes some minutes)
    lines, last = EL.LinesStore(T.TMP / "lines.db"), mm("13:00") + 1
    for ds in DAYS:
        d = date.fromisoformat(ds)
        if not there(d, lines):
            print(f"{ds} skipped: its candles are not stored there")
            continue
        x = replay(d, lines)
        eng, test = x["eng"], x["test"]
        print(f"{ds} {SAY[x['ix']]}, sessions left {x['left']}: {'; '.join(words(x['live']))}")
        check("TC-EMF-0320", "the index of the day and the sessions left are the backtest's", (eng.ix, eng.left) == (x["ix"], x["left"]), (eng.ix, eng.left))
        found, want = ({m: v for m, v in q.items() if m < last} for q in (x["found"], x["want"]))
        check("TC-EMF-0321", "minute by minute it finds the signals that ember_core finds over the whole day at once", found == want and want != {},
              [(hm(m), found.get(m), want.get(m)) for m in sorted({*found, *want}) if found.get(m) != want.get(m)])
        check("TC-EMF-0322", "and what the option chains said to it is what they say over the whole day", all(r[0] < 1e-9 and r[1] == [] for r in x["readings"]), x["readings"])
        check("TC-EMF-0323", "its trades are the backtest's: way in, side, strike, signal and reason; bought and sold in the same minute or the one after, never before", same(x["live"], test) and test != [],
              (words(x["live"]), words(test)))
        check("TC-EMF-0324", "in the evening the lines of both indexes are kept, as they come out of the stored candles", x["evening"] == {ix: [] for ix in INDEXES}, x["evening"])
        check("TC-EMF-0325", "nothing had to be said", x["alerts"] == [], x["alerts"])
        if ds in CLOSED:
            y = replay(d, lines, CLOSED[ds])
            check("TC-EMF-0326", f"the app is closed at {CLOSED[ds][0]} with a trade open and started again at {CLOSED[ds][1]}: the same trades, and the same readings out of the candles",
                  same(y["live"], test) and all(r[0] < 1e-9 and r[1] == [] for r in y["readings"]) and y["alerts"] == [], (words(y["live"]), words(test), y["readings"], y["alerts"]))
    lines.close()
    print("\n" + ("ALL PASS" if not FAILS else f"{len(FAILS)} FAILED: {', '.join(FAILS)}"))
    return 1 if FAILS else 0


if __name__ == "__main__":
    try:
        rc = main()
    finally:
        shutil.rmtree(T.TMP, ignore_errors=True)
    sys.exit(rc)
