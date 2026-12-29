# backend/app/backtest/snx/fixture_snx.py — ── SNX_V1_20261228 ── a made-up market of three indexes for the tests of
# SNX_V1 "Sphinx": 1-minute candles of Sensex, NIFTY and BankNifty and their options, in the files and the layout the
# app has them in (backtest.db, corpus/SENSEX.db, corpus/BANKNIFTY.db, recorder/NIFTY.db). Tests only.
#
# It has the oddities of the real stores: prices as whole paise and as rupees inside one day, candles that are not there,
# candles with volume 0, candles with a broken low or high, NIFTY index days stamped a minute early (one of them with the
# 15:30 print at 15:29), NIFTY days that only the recorder has, a holiday, a full Saturday session and a short one.
import sqlite3
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import numpy as np

from app.backtest.util import compact_store as _cs

IST = timezone(timedelta(hours=5, minutes=30))
NAMES = {"S": "SENSEX", "N": "NIFTY", "B": "BANKNIFTY"}
LEVEL = {"S": 50000.0, "N": 15000.0, "B": 30000.0}
STEP = {"S": 100, "N": 50, "B": 100}
SIDE_STRIKES = {"S": 10, "N": 10, "B": 10}         # stored each side of the money, minute by minute (as Dhan has them; ── THIN_HISTORY_20261229 ── all three)
HOLIDAY, SATURDAY, SHORT = date(2024, 7, 17), date(2024, 7, 20), date(2024, 8, 3)
FIRST, LAST = date(2024, 7, 1), date(2024, 8, 23)
EARLY, EARLY_PRINT = date(2024, 7, 26), date(2024, 8, 9)       # NIFTY index a minute early; on the second the 15:30 print stands at 15:29
REC_FROM = date(2024, 8, 5)                         # the recorder's first day here
REC_ONLY_EXPIRY = "2024-08-22"                      # the NIFTY week backtest.db does not have at all
REC_ONLY_INDEX = date(2024, 8, 21)                  # from here on the NIFTY index is only in the recorder
SENSEX_WEEKDAY = 4                                  # its weekly contract ends on a Friday (the tests of the weekend trade set 1, a Tuesday)
SHIFT = 0                                           # which sessions run one way (the tests of the weekend trade move them)
BAD_MONTHLY = "2024-07-31"                          # stands for the BankNifty contracts that are not the monthly ones
PLAIN = """CREATE TABLE backtest_candles_1m (instrument_token INTEGER NOT NULL, ts INTEGER NOT NULL, underlying TEXT NOT NULL,
  tradingsymbol TEXT NOT NULL, instrument_type TEXT NOT NULL, strike REAL NOT NULL, expiry TEXT NOT NULL, open REAL NOT NULL, high REAL NOT NULL,
  low REAL NOT NULL, close REAL NOT NULL, volume INTEGER NOT NULL DEFAULT 0, oi INTEGER NOT NULL DEFAULT 0, PRIMARY KEY (instrument_token, ts));
CREATE INDEX idx_bt1m_under_exp_ts ON backtest_candles_1m (underlying, expiry, ts);
CREATE INDEX idx_bt1m_under_type_ts ON backtest_candles_1m (underlying, instrument_type, ts);"""


def t915(d):
    return int(datetime(d.year, d.month, d.day, 9, 15, tzinfo=IST).timestamp())


def sessions():
    """All days with candles, the short session included."""
    out, d = [], FIRST
    while d <= LAST:
        if (d.weekday() < 5 and d != HOLIDAY) or d in (SATURDAY, SHORT):
            out.append(d)
        d += timedelta(days=1)
    return out


def expiry(ix, d):
    """Sensex Fridays (SENSEX_WEEKDAY), NIFTY Thursdays, BankNifty the last Wednesday of the month."""
    if ix == "B":
        return "2024-07-31" if d <= date(2024, 7, 31) else "2024-08-28"
    wd = SENSEX_WEEKDAY if ix == "S" else 3
    return (d + timedelta(days=(wd - d.weekday()) % 7)).isoformat()


class _Store:
    """One file being written, in the smaller format or in the usual one."""

    def __init__(self, path, und, plain=False):
        self.und, self.plain, self.ids, self.gid, self.rows = und, plain, {}, {}, []
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.c = sqlite3.connect(path)
        if plain:
            self.c.executescript(PLAIN)
        else:
            _cs.create_compact(self.c)

    def contract(self, exp, typ, k):
        key = (exp, typ, float(k))
        if key not in self.ids:
            self.ids[key] = n = len(self.ids) + 1
            sym = f"{self.und}SPOT" if typ == "SPOT" else f"{self.und}{exp[2:].replace('-', '')}{int(k)}{typ}"
            if not self.plain:
                if (exp, typ) not in self.gid:
                    self.gid[(exp, typ)] = len(self.gid) + 1
                    self.c.execute("INSERT INTO bt_groups (grp_id, underlying, expiry, instrument_type) VALUES (?,?,?,?)", (self.gid[(exp, typ)], self.und, exp, typ))
                self.c.execute("INSERT INTO bt_contracts (contract_id, grp_id, instrument_token, tradingsymbol, strike) VALUES (?,?,?,?,?)",
                               (n, self.gid[(exp, typ)], 9_000_000_000 + n, sym, float(k)))
            self.ids[key] = (n, sym)
        return self.ids[key]

    def add(self, exp, typ, k, ts, ohlc, vol, oi, paise):
        """ts (n,), ohlc (n, 4) with two decimals, paise (n,): this row is stored as whole paise."""
        n, sym = self.contract(exp, typ, k)
        if self.plain:
            self.rows += [(9_000_000_000 + n, t, self.und, sym, typ, float(k), exp, *p, v, o) for t, p, v, o in zip(ts, ohlc.tolist(), vol, oi)]
        else:
            g = self.gid[(exp, typ)]
            whole = np.round(ohlc * 100).astype(int).tolist()
            self.rows += [(n, g, t, *(w if q else p), v, o) for t, p, w, v, o, q in zip(ts, ohlc.tolist(), whole, vol, oi, paise)]

    def close(self):
        sql = ("INSERT INTO backtest_candles_1m VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)" if self.plain
               else "INSERT INTO bt_c1m (contract_id, grp_id, ts, o, h, l, c, volume, oi) VALUES (?,?,?,?,?,?,?,?,?)")
        self.c.executemany(sql, self.rows)
        self.c.commit()
        self.c.close()


def market(folder, seed=1, recorder_plain=True):
    """Writes the four files into folder. -> {"db": path of backtest.db, "early": {day: close of the candle at 09:15}}."""
    folder, g = Path(folder), np.random.default_rng(seed)
    files = {"S": _Store(folder / "corpus" / "SENSEX.db", "SENSEX"), "N": _Store(folder / "backtest.db", "NIFTY"),
             "B": _Store(folder / "corpus" / "BANKNIFTY.db", "BANKNIFTY")}
    rec = _Store(folder / "recorder" / "NIFTY.db", "NIFTY", plain=recorder_plain)
    level, early, oi_level = dict(LEVEL), {}, {}
    for n, d in enumerate(sessions()):
        T = 100 if d == SHORT else 375
        # one common mover of the day and a little of its own for each index; some days run one way
        drift = {2: 1.0, 4: -1.0, 7: 2.4, 9: -2.2}.get((n + SHIFT) % 11, 0.0) * 5e-5
        common = g.normal(drift, 1.7e-4, (T, 4)) * 0.5
        gap = g.normal(0, 1.2e-3)
        t = t915(d) + 60 * np.arange(T)
        for ix in "SNB":
            sub = common + g.normal(0, 4e-5, (T, 4))          # four little steps a minute
            path = level[ix] * np.exp(gap + np.cumsum(sub.ravel()))
            q = path.reshape(T, 4)
            o = np.r_[level[ix] * np.exp(gap), q[:-1, 3]]
            I = np.round(np.column_stack([o, np.maximum(o, q.max(1)), np.minimum(o, q.min(1)), q[:, 3]]), 2)
            level[ix] = float(q[-1, 3])
            put_index(files, rec, ix, d, t, I, early)
            chain(files, rec, ix, d, t, I, oi_level, g)
    for f in (*files.values(), rec):
        f.close()
    return {"db": str(folder / "backtest.db"), "early": early}


def put_index(files, rec, ix, d, t, I, early):
    yes = np.ones(len(t), bool)
    zero = [0] * len(t)
    if ix == "N" and d in (EARLY, EARLY_PRINT):
        # the 09:15 candle is not there, every other stands a minute early; on one day the 15:30 print fills 15:29
        J, s = I[1:], t[1:] - 60
        if d == EARLY_PRINT:
            J, s = np.vstack([J, np.full((1, 4), I[-1, 3])]), np.r_[s, t[-1]]
        files["N"].add("", "SPOT", 0.0, s.tolist(), J, zero, zero, np.ones(len(s), bool))
        early[d.isoformat()] = float(J[0, 3])
        return
    if ix == "N" and d >= REC_FROM:
        rec.add("", "SPOT", 0.0, t.tolist(), I, zero, zero, yes)
        if d >= REC_ONLY_INDEX:
            return
    keep = np.ones(len(t), bool)
    if ix == "S" and d == date(2024, 8, 12):
        keep[[50, 51, 200]] = False                           # index minutes that never came
    files[ix].add("", "SPOT", 0.0, t[keep].tolist(), I[keep], zero, zero, yes)


def chain(files, rec, ix, d, t, I, oi_level, g):
    e, step, T = expiry(ix, d), STEP[ix], len(t)
    c = I[:, 3]
    left = (date.fromisoformat(e) - d).days
    # what the options are priced on: the index, a distance that shrinks towards the expiry, and a slow wave of its own
    wave = np.convolve(np.r_[np.zeros(20), g.normal(0, 1, T)], np.ones(21) / 21, "valid") * c[0] * 7e-4
    fut = c + c[0] * 2.5e-4 * (left + 1) + wave + c[0] * g.normal(0, 1.5e-4)
    atm = step * np.round(c / step)
    tilt = np.clip(np.cumsum(g.normal(0, 0.05, T)), -1.2, 1.2)      # calls or puts in favour
    m = np.arange(T)
    for k in np.arange(atm.min() - step * SIDE_STRIKES[ix], atm.max() + step * SIDE_STRIKES[ix] + 1, step):
        on = np.abs(k - atm) <= step * SIDE_STRIKES[ix]
        for s, typ in enumerate(("CE", "PE")):
            tv = c[0] * (1.1e-3 + 1.1e-3 * left) * np.exp(-np.abs(fut - k) / (c[0] * 0.012)) + 1.5
            p = np.maximum(fut - k if s == 0 else k - fut, 0) + tv
            o = np.r_[p[0], p[:-1]]
            wob = np.abs(g.normal(0, 0.012, (2, T))) * p
            X = np.column_stack([o, np.maximum(o, p) + wob[0], np.maximum(np.minimum(o, p) - wob[1], 0.05), p])
            vol = (g.lognormal(6.2, 0.9, T) * np.exp((1 if s == 0 else -1) * tilt * 0.5)).astype(int)
            stale = g.random(T) < 0.04
            vol[stale] = 0
            key = (ix, e, k, s)
            oi = np.maximum(oi_level.get(key, 40000.0) + np.cumsum(g.normal(20, 220, T) * (1 + 0.6 * (tilt if s else -tilt))), 500.0)
            oi_level[key] = float(oi[-1])
            oi = oi.astype(int)
            oi[g.random(T) < 0.03] = 0
            if ix == "S":                                     # broken candles, as Dhan has them now and then
                bad = g.random(T) < 0.002
                X[bad, 2] = np.minimum(X[bad, 2], X[bad, 3] * 0.2)
                bad = g.random(T) < 0.002
                X[bad, 1] = X[bad, 3] * 4
            X = np.round(X, 2)
            keep = on & (g.random(T) > 0.06)
            paise = g.random(T) < 0.8
            row = lambda f, w: f.add(e, typ, k, t[w].tolist(), X[w], vol[w].tolist(), oi[w].tolist(), paise[w])   # noqa: E731
            if ix == "N" and d >= REC_FROM:
                if e != REC_ONLY_EXPIRY:
                    row(files["N"], keep & (m % 7 != 3))      # the download has gaps ...
                row(rec, keep)                                # ... the recorder has them
            else:
                row(files[ix], keep)
