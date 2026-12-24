# backend/app/backtest/fib/fixture_market.py — ── FIB_V1_20261224 ── a made-up NIFTY market for the tests of
# FIB_V1: 1m spot and one front weekly (41 strikes, CE and PE) in the layout of backtest.db. Tests only.
import random
import sqlite3
from datetime import datetime, timedelta

from app.backtest.engine.expiry_calendar import expected_expiry_for_day
from app.utils.market_hours import is_trading_day


def sessions(d, n):
    out = []
    while len(out) < n:
        if is_trading_day(d):
            out.append(d)
        d += timedelta(days=1)
    return out


def t0(d):
    return int((datetime(d.year, d.month, d.day) - datetime(1970, 1, 1)).total_seconds()) - 19800


def market(path, days, seed):
    rnd, spot, rows = random.Random(seed), 24000.0, []
    for d in days:
        exp, drift, bars = expected_expiry_for_day(d).isoformat(), 0.0, []
        for m in range(555, 930):
            drift = rnd.gauss(0, 1.8) if m % 30 == 0 else drift
            c = spot + drift + rnd.gauss(0, 5)
            bars.append((m, spot, max(spot, c) + abs(rnd.gauss(0, 2)), min(spot, c) - abs(rnd.gauss(0, 2)), c))
            spot = c
        rows += [(1, t0(d) + m * 60, "NIFTY", "NIFTY", "SPOT", None, None, o, h, l, c, 0, 0) for m, o, h, l, c in bars]
        mid = round(bars[0][1] / 50) * 50
        for k in range(mid - 1000, mid + 1001, 50):
            for ty in ("CE", "PE"):
                for m, o, h, l, c in bars:
                    tv = 70 * max(0.02, 1 - abs(o - k) / 900) * (1 - (m - 555) / 700)
                    p = [round(max(0, (v - k) if ty == "CE" else (k - v)) + tv, 2) for v in (o, h, l, c)]
                    rows.append((2, t0(d) + m * 60, "NIFTY", f"NIFTY{exp[2:].replace('-', '')}{k}{ty}", ty, float(k), exp, p[0], max(p), min(p), p[3], 100, 100))
    c = sqlite3.connect(path)
    c.executescript("""CREATE TABLE backtest_candles_1m(instrument_token INTEGER,ts INTEGER,underlying TEXT,tradingsymbol TEXT,instrument_type TEXT,
      strike REAL,expiry TEXT,open REAL,high REAL,low REAL,close REAL,volume INTEGER,oi INTEGER);""")
    c.executemany("INSERT INTO backtest_candles_1m VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)", rows)
    c.executescript("""CREATE INDEX i1 ON backtest_candles_1m(tradingsymbol,ts); CREATE INDEX i2 ON backtest_candles_1m(underlying,expiry,ts);
      CREATE INDEX i3 ON backtest_candles_1m(underlying,instrument_type,ts);""")
    c.commit()
    return c
