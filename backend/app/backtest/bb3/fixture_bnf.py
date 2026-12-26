# backend/app/backtest/bb3/fixture_bnf.py — ── BB3_BACKTEST_20261226 ── a made-up BankNifty market for the tests of
# BB_V3 "Beacon": 1m index candles and the monthly options (CE and PE, 100-point strikes) in the layout of
# backtest/corpus/BANKNIFTY.db (bt_groups, bt_contracts, bt_c1m). Tests only.
#
# Like the real download, the index candles of most days are stored a minute early (09:14..15:28, DEF-310);
# EXACT_DAYS are stored at their own minute. truth[(day, minute)] is the real index candle.
import math
import random
import sqlite3
from datetime import date, datetime, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30))
EXPIRY = {(2024, 2): "2024-02-29", (2024, 3): "2024-03-27", (2024, 4): "2024-04-24"}


def t0(d):
    """00:00 IST of the day, seconds."""
    return int(datetime(d.year, d.month, d.day, tzinfo=IST).timestamp())


def sessions(d0=date(2024, 2, 19), d1=date(2024, 3, 28)):
    out, d = [], d0
    while d <= d1:
        if d.weekday() < 5:
            out.append(d)
        d += timedelta(days=1)
    return out


def front(d):
    e = EXPIRY[(d.year, d.month)]
    return e if d.isoformat() <= e else EXPIRY[(d.year, d.month + 1)]


def price(kind, k, s, d, exp):
    dte = (date.fromisoformat(exp) - d).days + 1
    tv = 260 * max(0.04, 1 - abs(s - k) / 2600) * (0.35 + 0.65 * min(dte, 30) / 30)
    return round(max(0.0, (s - k) if kind == "CE" else (k - s)) + tv, 2)


def market(path, days=None, seed=7, exact=None, thin=None):
    """Writes the market to path. -> (truth {(day, minute): (o, h, l, c)}, days).
    exact: days whose index candles are stored at their own minute (default: every fifth day).
    thin: {(day, strike, kind): volume} for candles that traded less."""
    days = days or sessions()
    exact = set(days[::5] if exact is None else exact)
    rnd, spot, truth = random.Random(seed), 45000.0, {}
    c = sqlite3.connect(path)
    c.executescript("""
CREATE TABLE bt_groups (grp_id INTEGER PRIMARY KEY, underlying TEXT NOT NULL, expiry TEXT NOT NULL,
  instrument_type TEXT NOT NULL, UNIQUE (underlying, expiry, instrument_type));
CREATE TABLE bt_contracts (contract_id INTEGER PRIMARY KEY, grp_id INTEGER NOT NULL, instrument_token INTEGER NOT NULL,
  tradingsymbol TEXT NOT NULL, strike REAL NOT NULL, UNIQUE (instrument_token, tradingsymbol, strike, grp_id));
CREATE TABLE bt_c1m (contract_id INTEGER NOT NULL, grp_id INTEGER NOT NULL, ts INTEGER NOT NULL, o, h, l, c,
  volume INTEGER DEFAULT 0, oi INTEGER DEFAULT 0, UNIQUE (contract_id, ts));
CREATE INDEX idx_btc1m_grp_ts ON bt_c1m (grp_id, ts);
CREATE VIEW backtest_candles_1m AS
  SELECT k.instrument_token AS instrument_token, c.ts AS ts, g.underlying AS underlying,
         k.tradingsymbol AS tradingsymbol, g.instrument_type AS instrument_type,
         k.strike AS strike, g.expiry AS expiry,
         CASE typeof(c.o) WHEN 'integer' THEN c.o/100.0 ELSE c.o END AS open, CASE typeof(c.h) WHEN 'integer' THEN c.h/100.0 ELSE c.h END AS high,
         CASE typeof(c.l) WHEN 'integer' THEN c.l/100.0 ELSE c.l END AS low, CASE typeof(c.c) WHEN 'integer' THEN c.c/100.0 ELSE c.c END AS close,
         c.volume AS volume, c.oi AS oi, c.rowid AS rowid
  FROM bt_c1m c JOIN bt_contracts k ON k.contract_id = c.contract_id JOIN bt_groups g ON g.grp_id = c.grp_id;
INSERT INTO bt_groups VALUES (1, 'BANKNIFTY', '', 'SPOT');
INSERT INTO bt_contracts VALUES (1, 1, 260105, 'BANKNIFTYSPOT', 0.0);""")
    gid, cid, groups, contracts, rows = 1, 1, {}, {}, []

    def group(exp, kind):
        nonlocal gid
        if (exp, kind) not in groups:
            gid += 1
            groups[(exp, kind)] = gid
            c.execute("INSERT INTO bt_groups VALUES (?,?,?,?)", (gid, "BANKNIFTY", exp, kind))
        return groups[(exp, kind)]

    def contract(exp, kind, k):
        nonlocal cid
        key = (exp, kind, k)
        if key not in contracts:
            cid += 1
            contracts[key] = cid
            ym = date.fromisoformat(exp).strftime("%y%b").upper()
            c.execute("INSERT INTO bt_contracts VALUES (?,?,?,?,?)", (cid, group(exp, kind), 1000 + cid, f"BANKNIFTY{ym}{k}{kind}", float(k)))
        return contracts[key]

    prev_close = spot
    for n, d in enumerate(days):
        # a few days with a known shape: a Friday that rises all day and stays flat in the last hour (the weekend
        # call), and a day that opens under yesterday's close and falls in the morning (puts)
        friday_rise = d.weekday() == 4 and n % 2 == 1
        fall = n % 6 == 3 and d.weekday() < 4
        spot = prev_close - (60 if fall else 0) + rnd.gauss(0, 25)
        drift, bars = 0.0, []
        for m in range(375):
            if friday_rise:
                drift, sd = (1.6 if m < 305 else 0.0), (6 if m < 305 else 2)
            elif fall:
                drift, sd = (-2.4 if m < 150 else 0.3), 9
            else:
                drift = rnd.gauss(0, 2.2) if m % 25 == 0 else drift
                sd = 11
            cl = spot + drift + rnd.gauss(0, sd)
            o = spot
            bars.append((m, round(o, 2), round(max(o, cl) + abs(rnd.gauss(0, 4)), 2), round(min(o, cl) - abs(rnd.gauss(0, 4)), 2), round(cl, 2)))
            spot = cl
        prev_close = bars[-1][4]
        shift = 0 if d in exact else -60
        for m, o, h, l, cl in bars:
            truth[(d, m)] = (o, h, l, cl)
            rows.append((1, 1, t0(d) + (555 + m) * 60 + shift, int(round(o * 100)), int(round(h * 100)), int(round(l * 100)), int(round(cl * 100)), 0, 0))
        exp = front(d)
        mid = int(round(bars[0][1] / 100) * 100)
        for k in range(mid - 1300, mid + 1301, 100):
            for kind in ("CE", "PE"):
                ct = contract(exp, kind, k)
                g = groups[(exp, kind)]
                for m, o, h, l, cl in bars:
                    p = [price(kind, k, v, d, exp) for v in (o, h, l, cl)]
                    vol = (thin or {}).get((d, k, kind), 500)
                    rows.append((ct, g, t0(d) + (555 + m) * 60, p[0], max(p), min(p), p[3], vol, 1000))
    c.executemany("INSERT INTO bt_c1m (contract_id, grp_id, ts, o, h, l, c, volume, oi) VALUES (?,?,?,?,?,?,?,?,?)", rows)
    c.commit()
    c.close()
    return truth, days


def spot_close(truth, d, m):
    return truth[(d, m)][3]


def epoch_minute(ts, d):
    return (ts - t0(d)) // 60 - 555


def isnan(x):
    return x is None or (isinstance(x, float) and math.isnan(x))
