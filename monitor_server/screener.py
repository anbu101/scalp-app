"""
monitor_server/screener.py — ── STOCK_SCREENER_20261231 ── (TD-434) the Stock screener

Two stock screens over the whole NSE cash list, so nobody has to pay for a screener:

  EMA20  the price crosses above its 20-hour average, in a stock that is already strong on the daily chart
  HIGH   the price is above every price of the last 10 years (which makes it a 52-week high as well)

WHERE THE PRICES COME FROM. NSE's own free MCP servers, no key:
  LIVE     cm_get_equity_stocks: every stock, by the first letter of its symbol (36 calls a sweep, 1 to 3 minutes behind)
  HISTORY  get_stock_history / get_bulk_quote: the official day of each stock, about 5 years back, NOT adjusted for splits
  NSE gives no hourly candles, so the closes of the hours are written down here, sweep by sweep. The 10-year high is not in
  NSE's 5 years: the admin's VPS (or Mac) reads it from Kite in the evening and sends that one number (POST /api/v1/screener/highs).

ONE ANSWER PER STOCK. build() turns a stock's days into its State once (running sums, Wilder averages, highs); check() adds
today's price to it, so a scan costs next to nothing. This machine has 1 CPU and also runs the licence server.

SAFE SIDE. A stock whose data is not enough is left out, never guessed. When the last day is missing for the whole market
nothing is matched and the page says so. Own database (screener.db), own threads: a fault here cannot stop the monitor.
Every match is written down before its message goes out, so a restart never sends it twice.
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import string
import threading
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime, timedelta
from html import escape
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

import relay
import store

LIVE_URL = os.environ.get("MONSRV_NSE_LIVE", "https://mcp.nseindia.in/cmmkt/mcp")
EOD_URL = os.environ.get("MONSRV_NSE_EOD", "https://mcp.nseindia.in/bhavcopy/cm/mcp")
PORTAL = "https://139-59-8-202.sslip.io"
SCREENS = ("EMA20", "HIGH")
NAMES = {"EMA20": "20 EMA crossover", "HIGH": "All-time high breakout"}
RULES = {
    "EMA20": "The last finished hour closed above its 20-hour average, the hour before did not. On the daily chart the price is above "
             "its 50 and 200-day averages and above the highest price of the last 20 days, RSI is between 55 and 70, ADX is above 20 "
             "and the volume is more than 1.5 times its 20-day average.",
    "HIGH": "The price is above every price of the last 10 years, and above its 20, 50 and 200-day averages. RSI is above 60 and the "
            "volume is more than 1.5 times its 20-day average.",
}
SERIES = ("EQ", "BE", "BZ")
SWEEP_EVERY_S, WORKERS, LIMIT = 180, 3, 500
OPEN_MIN, CLOSE_MIN, LAST_SWEEP_MIN = 9 * 60 + 15, 15 * 60 + 30, 16 * 60
BARS = (615, 675, 735, 795, 855, 915, 930)          # the minute each hourly candle ends: 10:15 … 15:15, and 15:30
NEAR_S, FAR_S = 120, 600                             # a price up to 2 min after the hour still counts for it; 10 min away is no reading
KEEP_DAYS, KEEP_HOURS, KEEP_HITS = 460, 45, 400
NEED_ROWS = 200                                      # a 200-day average needs them
NEAR_HIGH, HIGH_FRESH_DAYS = 0.80, 120               # whose 10-year high is asked for, and how long an answer is good for
MOVE = 0.02                                          # NSE's own "previous close" this far from ours = a split, a bonus …
FUND = re.compile(r"ETF|BEES|LIQUID|INAV$")
MSG_MAX = 15

SCHEMA = """
CREATE TABLE IF NOT EXISTS daily (symbol TEXT NOT NULL, day TEXT NOT NULL, o REAL, h REAL, l REAL, c REAL, pc REAL, v REAL,
  src INTEGER NOT NULL DEFAULT 1, PRIMARY KEY (symbol, day)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS hourly (symbol TEXT NOT NULL, day TEXT NOT NULL, bar INTEGER NOT NULL, c REAL NOT NULL, off REAL NOT NULL,
  PRIMARY KEY (symbol, day, bar)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS stocks (symbol TEXT PRIMARY KEY, name TEXT, turnover REAL, filled TEXT, high REAL, high_day TEXT, high_from TEXT, high_asof TEXT);
CREATE TABLE IF NOT EXISTS hits (day TEXT NOT NULL, screen TEXT NOT NULL, symbol TEXT NOT NULL, any_ts REAL NOT NULL, any_px REAL,
  ts REAL, px REAL, last_ts REAL, on_now INTEGER NOT NULL DEFAULT 1,   -- 2 the exact rule passes, 1 only "any time today", 0 no longer
  sent INTEGER NOT NULL DEFAULT 0, data TEXT NOT NULL,
  PRIMARY KEY (day, screen, symbol));
CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v TEXT);
"""

STATE: Dict[str, Dict[str, Any]] = {}
STATUS: Dict[str, Any] = {"scan": None, "stocks": 0, "why": "", "error": ""}
_started = [False]
_lock = threading.Lock()


def db_path() -> Path:
    return Path(os.environ.get("MONSRV_SCREENER_DB") or store.DB_PATH.with_name("screener.db"))


@contextmanager
def conn():
    c = sqlite3.connect(db_path(), timeout=20)
    c.row_factory = sqlite3.Row
    try:
        yield c
        c.commit()
    finally:
        c.close()


def init() -> None:
    db_path().parent.mkdir(parents=True, exist_ok=True)
    with conn() as c:
        c.execute("PRAGMA journal_mode=WAL")
        c.executescript(SCHEMA)


def meta(k: str, v: Optional[str] = None) -> Optional[str]:
    with conn() as c:
        if v is not None:
            c.execute("INSERT OR REPLACE INTO meta VALUES (?,?)", (k, v))
            return v
        r = c.execute("SELECT v FROM meta WHERE k=?", (k,)).fetchone()
        return r["v"] if r else None


def _ist(ts: float) -> datetime:
    return datetime.fromtimestamp(ts, store.IST)


def _minute(ts: float) -> int:
    d = _ist(ts)
    return d.hour * 60 + d.minute


# ── NSE's servers ────────────────────────────────────────────────────────────────────────────────────────────────
class NoAnswer(Exception):
    """The server spoke, but in words and not in data (a symbol it does not know)."""


class Mcp:
    """One session with an MCP server (Streamable HTTP, JSON-RPC). Raises on any failure; the callers retry."""

    def __init__(self, url: str, timeout: float = 40):
        self.url, self.timeout, self.sid, self.n = url, timeout, None, 0
        self._rpc("initialize", {"protocolVersion": "2025-03-26", "capabilities": {},
                                 "clientInfo": {"name": "mcp-client", "version": "1.0"}})
        self._rpc("notifications/initialized", None, note=True)

    def _rpc(self, method: str, params: Any, note: bool = False) -> Any:
        b: Dict[str, Any] = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            b["params"] = params
        if not note:
            self.n += 1
            b["id"] = self.n
        h = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream", "User-Agent": "mcp-client/1.0"}
        if self.sid:
            h["Mcp-Session-Id"] = self.sid
        with urllib.request.urlopen(urllib.request.Request(self.url, json.dumps(b).encode(), h), timeout=self.timeout) as r:
            self.sid = r.headers.get("Mcp-Session-Id") or self.sid
            t = r.read().decode()
        if note or not t.strip():
            return None
        d = json.loads(t) if t.lstrip().startswith("{") else \
            [json.loads(x[5:]) for x in t.splitlines() if x.startswith("data:") and x[5:].strip()][-1]
        if "error" in d:
            raise RuntimeError(str(d["error"])[:200])
        return d["result"]

    def tool(self, name: str, args: Dict[str, Any]) -> Dict[str, Any]:
        r = self._rpc("tools/call", {"name": name, "arguments": args})
        try:
            out = json.loads("".join(x.get("text", "") for x in r.get("content") or []))
        except ValueError:
            out = None
        if not isinstance(out, dict):
            raise NoAnswer(name)
        return out


_tl = threading.local()


def call(url: str, name: str, args: Dict[str, Any], tries: int = 4) -> Dict[str, Any]:
    """One tool call on this thread's session, tried again with a new session when it fails."""
    for i in range(tries):
        try:
            ses = _tl.__dict__.setdefault("ses", {})
            if url not in ses:
                ses[url] = Mcp(url)
            return ses[url].tool(name, args)
        except Exception:
            _tl.__dict__.get("ses", {}).pop(url, None)
            if i == tries - 1:
                raise
            time.sleep(1 + 2 * i)
    raise RuntimeError("unreachable")


def _f(v: Any) -> Optional[float]:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and v == v and v > 0 else None


def _stamp(s: Any) -> Optional[float]:
    try:
        return datetime.strptime(str(s)[:19], "%Y-%m-%d %H:%M:%S").replace(tzinfo=store.IST).timestamp()
    except ValueError:
        return None


def _quote(x: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """A row of the live list as this module uses it; None when it is not a stock that traded."""
    q = {"symbol": str(x.get("symbol") or ""), "o": _f(x.get("openPrice")), "h": _f(x.get("highPrice")), "l": _f(x.get("lowPrice")),
         "c": _f(x.get("lastTradedPrice")), "pc": _f(x.get("preClosePrice")), "v": _f(x.get("volume")),
         "ts": _stamp(x.get("latestTimestamp"))}
    return q if x.get("series") in SERIES and all(q.values()) else None


def _prefix(p: str) -> List[Dict[str, Any]]:
    rows = call(LIVE_URL, "cm_get_equity_stocks", {"limit": LIMIT, "symbolFilter": p}).get("stocks") or []
    if len(rows) >= LIMIT:                                      # the list was cut: ask for its parts
        return [r for ch in string.ascii_uppercase + string.digits + "&-" for r in _prefix(p + ch)] + [r for r in rows if r.get("symbol") == p]
    return rows


def sweep_live() -> Tuple[List[Dict[str, Any]], int]:
    """(every stock that traded, how many letters could not be read)"""
    out: Dict[str, Dict[str, Any]] = {}
    bad = 0

    def one(p):
        try:
            return _prefix(p)
        except Exception:
            return None
    with ThreadPoolExecutor(WORKERS) as ex:
        for rows in ex.map(one, string.ascii_uppercase + string.digits):
            if rows is None:
                bad += 1
                continue
            for x in rows:
                q = _quote(x)
                if q:
                    out[q["symbol"]] = q
    return list(out.values()), bad


# ── the hours, written down sweep by sweep ───────────────────────────────────────────────────────────────────────
def bar_of(minute: float) -> int:
    """Which hourly candle a minute of the day is in (0 = 09:15 to 10:15). After the close: the last one."""
    return next((i for i, end in enumerate(BARS) if minute < end), len(BARS) - 1)


def readings(ts: float) -> List[Tuple[int, float]]:
    """[(candle, seconds from its end)] a price of that moment is a reading for: its own candle, and the one just finished."""
    d = _ist(ts)
    sec = d.hour * 3600 + d.minute * 60 + d.second
    k = bar_of(sec / 60)
    out = [(k, float(max(0, BARS[k] * 60 - sec)))]
    if k and sec - BARS[k - 1] * 60 <= NEAR_S:
        out.append((k - 1, float(sec - BARS[k - 1] * 60)))
    return out


def note_hours(quotes: Iterable[Dict[str, Any]], day: str) -> None:
    """The price nearest to the end of an hour is that hour's close."""
    rows = [(q["symbol"], day, b, q["c"], off) for q in quotes for b, off in readings(q["ts"])]
    with conn() as c:
        c.executemany("INSERT INTO hourly VALUES (?,?,?,?,?) ON CONFLICT(symbol,day,bar) DO UPDATE SET c=excluded.c, off=excluded.off"
                      " WHERE excluded.off<=hourly.off", rows)


# ── a stock's days → its state ───────────────────────────────────────────────────────────────────────────────────
def wilder(prev: float, x: float, n: int = 14) -> float:
    return (prev * (n - 1) + x) / n


def market_gaps(c: sqlite3.Connection) -> set:
    """The days before which NSE's history lacks a session (the special weekend ones): on them the "previous close" of most
    stocks is not our last close, and that is no split."""
    n: Dict[str, List[int]] = {}
    for r in c.execute("SELECT day, SUM(ABS(pc/prev-1)>0.005) bad, COUNT(*) n FROM (SELECT day, pc, LAG(c) OVER (PARTITION BY symbol"
                       " ORDER BY day) prev FROM daily) WHERE prev>0 AND pc>0 GROUP BY day"):
        n[r["day"]] = [r["bad"], r["n"]]
    return {d for d, (bad, k) in n.items() if k >= 20 and bad >= 0.25 * k}


def adjust(rows: List[Tuple], gaps: set) -> List[List[float]]:
    """[(day, o, h, l, c, pc, v)] oldest first → [day, h, l, c, v, o] with splits and bonuses taken out, in today's prices."""
    k, out = 1.0, []
    for i in range(len(rows) - 1, -1, -1):
        d, o, h, lo, cl, pc, v = rows[i]
        out.append([d, h * k, lo * k, cl * k, v / k, o * k])
        if i and pc and rows[i - 1][4] and d not in gaps:
            q = pc / rows[i - 1][4]
            if abs(q - 1) > MOVE:
                k *= q
    return out[::-1]


def hour_average(days: List[List[float]], hours: Dict[Tuple[str, int], Tuple[float, float]], raw: Dict[str, float]) -> Dict[str, Any]:
    """The 20-hour average up to the last candle of the last day. An hour nobody wrote down is put on the line from the day's
    open to its close; what that is off by halves with every day, so after a week it is gone."""
    e = p = None
    n = est = 0
    last: List[Tuple[Optional[float], float]] = []
    seed: List[float] = []
    days = days[-40:]
    for i, d in enumerate(days):
        k = d[3] / raw[d[0]] if raw.get(d[0]) else 1.0
        for b in range(len(BARS)):
            got = hours.get((d[0], b))
            real = got is not None and got[1] <= FAR_S
            c = got[0] * k if real else d[5] + (d[3] - d[5]) * (b + 1) / len(BARS)
            real = real or b == len(BARS) - 1                   # the day's own close
            n += 1
            if e is None:
                seed.append(c)
                e = sum(seed) / 20 if len(seed) == 20 else None
            else:
                e += (c - e) * 2 / 21
            last = (last + [(c if real else None, e)])[-2:]
            if i >= len(days) - 5:
                est += not real
    p = last
    return {"ema": e, "h1": p[-1][0], "e1": p[-1][1], "h2": p[-2][0], "e2": p[-2][1], "est": est}


def build(symbol: str, rows: List[Tuple], hours: Dict[Tuple[str, int], Tuple[float, float]], gaps: set,
          high: Optional[Tuple] = None) -> Optional[Dict[str, Any]]:
    """Everything today's price is compared with. None when the stock has too few days."""
    rows = [r for r in rows if all(r[1:5])]
    if len(rows) < NEED_ROWS:
        return None
    a = adjust(rows, gaps)
    H, L, C, V = ([x[i] for x in a] for i in (1, 2, 3, 4))
    g = d = tr = up = dn = ax = 0.0
    dxs: List[float] = []
    acc = [[], [], [], [], []]
    for i in range(1, len(a)):
        mv, u, w = C[i] - C[i - 1], H[i] - H[i - 1], L[i - 1] - L[i]
        now = (max(mv, 0), max(-mv, 0), max(H[i] - L[i], abs(H[i] - C[i - 1]), abs(L[i] - C[i - 1])),
               u if u > w and u > 0 else 0, w if w > u and w > 0 else 0)
        if i <= 14:
            for s_, x in zip(acc, now):
                s_.append(x)
            if i == 14:
                g, d, tr, up, dn = (sum(s_) / 14 for s_ in acc)
        else:
            g, d, tr, up, dn = (wilder(p, x) for p, x in zip((g, d, tr, up, dn), now))
        if i >= 14:
            dx = 100 * abs(up - dn) / (up + dn) if up + dn else 0.0
            if len(dxs) < 14:
                dxs.append(dx)
                ax = sum(dxs) / len(dxs)
            else:
                ax = wilder(ax, dx)
    top, top_day, since, whole = max(H[-252:]), None, a[0][0], False
    if high:                                                    # (high, its day, first day looked at, the day it was read)
        k = 1.0
        for i in range(1, len(rows)):                           # a split after that day changes the old high too
            q = rows[i][5] / rows[i - 1][4] if rows[i][5] and rows[i][0] not in gaps else 1
            if rows[i][0] > high[3] and abs(q - 1) > MOVE:
                k *= q
        old, whole = high[0] * k, True
        new = [(x[1], x[0]) for x in a if x[0] > high[3]]
        m = max(new) if new else (0, None)
        top10, top_day = (m if m[0] > old else (old, high[1]))
        since = high[2]
    else:
        top10 = max(H)
    return {"symbol": symbol, "day": a[-1][0], "c": C[-1], "raw_c": rows[-1][4], "h": H[-1], "l": L[-1], "s19": sum(C[-19:]),
            "s49": sum(C[-49:]), "s199": sum(C[-199:]), "v19": sum(V[-19:]), "h20": max(H[-20:]), "y": top, "g": g, "d": d, "tr": tr,
            "up": up, "dn": dn, "adx": ax, "top": top10, "top_day": top_day, "since": since, "whole": whole,
            **hour_average(a, hours, {r[0]: r[4] for r in rows})}


PRICE_KEYS = ("c", "h", "l", "s19", "s49", "s199", "h20", "y", "g", "d", "tr", "up", "dn", "top", "ema", "h1", "e1", "h2", "e2")


def scaled(s: Dict[str, Any], k: float) -> Dict[str, Any]:
    """The state in today's prices, on the morning of a split or a bonus."""
    return {**s, **{x: s[x] * k for x in PRICE_KEYS if s[x] is not None}, "v19": s["v19"] / k}


def check(s: Dict[str, Any], q: Dict[str, Any], hours: Dict[int, Tuple[float, float]]) -> Dict[str, Any]:
    """Today's price against a stock's state. hours = today's candles so far {candle: (price, seconds from its end)}.
    → the figures, and "EMA20" / "HIGH": now (the exact rule), "EMA20_any": the first hour that crossed today, or None."""
    k = q["pc"] / s["raw_c"]
    if abs(k - 1) > MOVE:
        s = scaled(s, k)
    c, h, lo, v = q["c"], q["h"], q["l"], q["v"]
    mv, u, w = c - s["c"], h - s["h"], s["l"] - lo
    g, d = wilder(s["g"], max(mv, 0)), wilder(s["d"], max(-mv, 0))
    up, dn = wilder(s["up"], u if u > w and u > 0 else 0), wilder(s["dn"], w if w > u and w > 0 else 0)
    rsi = 100 - 100 / (1 + g / d) if d else 100.0
    adx = wilder(s["adx"], 100 * abs(up - dn) / (up + dn) if up + dn else 0)
    volx = v / ((s["v19"] + v) / 20)
    a20, a50, a200 = (s["s19"] + c) / 20, (s["s49"] + c) / 50, (s["s199"] + c) / 200
    strong = c > a50 and c > a200 and volx > 1.5
    # the hours: k0 is the one that is running (or the last one after the close)
    k0 = bar_of(_minute(q["ts"]))
    e, prev = s["ema"], (s["h1"], s["e1"])
    line = [(s["h2"], s["e2"]), prev]                           # [-2], [-1] when the first hour of the day is running
    crossed = None
    for b in range(k0):
        got = hours.get(b)
        px = got[0] if got and got[1] <= FAR_S else None
        base = px if px is not None else next((x[0] for x in reversed(line) if x[0] is not None), s["c"])
        e = e + (base - e) * 2 / 21 if e is not None else None
        now = (px, e)
        if crossed is None and _cross(line[-1], now):
            crossed = b
        line.append(now)
    ema_day = strong and c > s["h20"] and 55 < rsi < 70 and adx > 20
    exact = ema_day and _cross(line[-2], line[-1])
    high = strong and c > a20 and rsi > 60 and c > s["top"] and c > s["y"]
    return {"EMA20": bool(exact), "EMA20_any": crossed if ema_day and crossed is not None else (0 if exact else None),
            "HIGH": bool(high), "rsi": round(rsi, 1), "adx": round(adx, 1), "volx": round(volx, 1), "pct": round((c / q["pc"] - 1) * 100, 2),
            "top": round(s["top"], 2), "top_day": s["top_day"], "since": s["since"], "whole": s["whole"]}


def _cross(before: Tuple, now: Tuple) -> bool:
    return None not in (*before, *now) and now[0] > now[1] and before[0] <= before[1]


# ── the store ────────────────────────────────────────────────────────────────────────────────────────────────────
def load(symbols: Optional[Iterable[str]] = None) -> int:
    """(Re)build the states, all of them or these. A breath between two stocks: the portal shares this CPU."""
    with conn() as c:
        gaps = market_gaps(c)
        syms = list(symbols) if symbols is not None else [r[0] for r in c.execute("SELECT DISTINCT symbol FROM daily")]
        n = 0
        for s in syms:
            rows = [tuple(r) for r in c.execute("SELECT day,o,h,l,c,pc,v FROM daily WHERE symbol=? ORDER BY day", (s,))]
            hours = {(r["day"], r["bar"]): (r["c"], r["off"]) for r in c.execute("SELECT day,bar,c,off FROM hourly WHERE symbol=?", (s,))}
            m = c.execute("SELECT high,high_day,high_from,high_asof FROM stocks WHERE symbol=? AND high IS NOT NULL", (s,)).fetchone()
            try:
                st = build(s, rows, hours, gaps, tuple(m) if m else None)
            except (ValueError, ZeroDivisionError, TypeError):
                st = None
            with _lock:
                if st:
                    STATE[s] = st
                    n += 1
                else:
                    STATE.pop(s, None)
            time.sleep(0.002)
    return n


def put_days(rows: Iterable[Tuple], src: int = 1) -> int:
    """(symbol, day, o, h, l, c, pc, v); an official day replaces our own end-of-day one, never the other way."""
    with conn() as c:
        return c.executemany("INSERT INTO daily (symbol,day,o,h,l,c,pc,v,src) VALUES (?,?,?,?,?,?,?,?,?) ON CONFLICT(symbol,day) DO UPDATE"
                             " SET o=excluded.o,h=excluded.h,l=excluded.l,c=excluded.c,pc=excluded.pc,v=excluded.v,src=excluded.src"
                             " WHERE excluded.src>=daily.src", [(*r, src) for r in rows]).rowcount


def _hist_rows(symbol: str, x: Dict[str, Any]) -> List[Tuple]:
    out = []
    for r in x.get("data") or []:
        t = tuple(_f(r.get(k)) for k in ("open", "high", "low", "close", "prevClose"))
        if r.get("series") in SERIES and all(t[:4]):
            out.append((symbol, str(r["date"])[:10], *t, _f(r.get("volume")) or 0.0))
    return out


def fetch_history(symbol: str, chunks: int = 5) -> List[Tuple]:
    """Up to `chunks` times three months of one stock, newest first; stops where its history begins."""
    out: List[Tuple] = []
    end = None
    for _ in range(chunks):
        x = call(EOD_URL, "get_stock_history", {"symbol": symbol, "months": 3, **({"endDate": end} if end else {})})
        rows = _hist_rows(symbol, x)
        out += rows
        end = x.get("next_end_date")
        if not rows or not end:
            break
    return out


# ── evening and morning: the official days ───────────────────────────────────────────────────────────────────────
def known_symbols() -> List[str]:
    with conn() as c:
        return [r[0] for r in c.execute("SELECT symbol FROM stocks ORDER BY symbol")]


def fill(now: float, budget_s: float = 240) -> Tuple[int, int]:
    """The stocks whose history is not here yet, for at most budget_s; the most traded first. → (read now, still missing).
    One NSE knows nothing about is marked "?" and asked for again the next day."""
    t0, today = time.time(), store.ist_day(now)
    with conn() as c:
        todo = [r[0] for r in c.execute("SELECT symbol FROM stocks WHERE filled IS NULL OR (filled LIKE '?%' AND filled<?)"
                                        " ORDER BY filled IS NULL DESC, turnover DESC", ("?" + today,))]

    def one(sym):
        if time.time() - t0 > budget_s:
            return sym, None
        try:
            return sym, fetch_history(sym)
        except NoAnswer:
            return sym, []
        except Exception:
            return sym, None
    done: List[str] = []
    with ThreadPoolExecutor(2) as ex:
        for i in range(0, len(todo), 40):
            if time.time() - t0 > budget_s:
                break
            got = [(s, r) for s, r in ex.map(one, todo[i:i + 40]) if r is not None]
            put_days(x for _, r in got for x in r)
            with conn() as c:
                c.executemany("UPDATE stocks SET filled=? WHERE symbol=?", [(today if r else "?" + today, s) for s, r in got])
            done += [s for s, _ in got]
    if done:
        load(done)
    return len(done), len(todo) - len(done)


def sessions() -> List[str]:
    """The trading days of the last three months, as NSE's history has them (a stock that always trades)."""
    return [r[1] for r in _hist_rows("RELIANCE", call(EOD_URL, "get_stock_history", {"symbol": "RELIANCE", "months": 3}))]


def update_days(now: float) -> Optional[str]:
    """The official day(s) NSE has and we do not. → the newest official day, None when nothing could be read."""
    days = sessions()
    if not days:
        return None
    have = meta("official") or ""
    new = [d for d in days if d > have] if have else days[-1:]
    if not new:
        return have
    syms = known_symbols()
    if len(new) == 1:
        def bulk(part):
            x = call(EOD_URL, "get_bulk_quote", {"symbols": part})
            return [(q["symbol"], q["date"], _f(q.get("open")), _f(q.get("high")), _f(q.get("low")), _f(q.get("close")),
                     _f(q.get("prev_close")), _f(q.get("volume")) or 0.0) for q in x.get("quotes") or [] if q.get("date") == new[0] and _f(q.get("close"))]
        with ThreadPoolExecutor(2) as ex:
            rows = [r for part in ex.map(bulk, [syms[i:i + 50] for i in range(0, len(syms), 50)]) for r in part]
        if syms and len(rows) < 0.5 * len(syms):
            return have or None                                  # half a list is not the day: the next try reads it again
        put_days(rows)
    else:
        with ThreadPoolExecutor(2) as ex:                       # this server was off for some days
            for rows in ex.map(lambda s: fetch_history(s, 1), syms):
                put_days(rows)
    meta("official", new[-1])
    return new[-1]


def own_day(quotes: List[Dict[str, Any]], day: str) -> None:
    """After the close: our own copy of the day, until NSE's official one is there."""
    put_days([(q["symbol"], day, q["o"], q["h"], q["l"], q["c"], q["pc"], q["v"]) for q in quotes], src=0)


def housekeeping(now: float) -> None:
    def ago(n):
        return store.ist_day(now - n * 86400)
    with conn() as c:
        c.execute("DELETE FROM daily WHERE day<?", (ago(KEEP_DAYS),))
        c.execute("DELETE FROM hourly WHERE day<?", (ago(KEEP_HOURS),))
        c.execute("DELETE FROM hits WHERE day<?", (ago(KEEP_HITS),))


# ── the 10-year highs, from the admin's VPS or Mac ──────────────────────────────────────────────────────────────────────
def is_fund(symbol: str, name: Optional[str]) -> bool:
    # ── SCREENER_FUNDS_20261231 ── (DEF-419) Kite names many funds "KOTAKMAMC - PVTBANK", without the word ETF; "HDFC AMC" is a company
    return bool(FUND.search(symbol) or re.search(r"\bETF\b|^\w+AMC ?- ?\w", (name or "").upper()))


def need_highs(now: float) -> List[str]:
    """The stocks whose 10-year high is not known, or was read too long ago: all of them, those near their 52-week high first
    (── SCREENER_VPS_20261231 ── (TD-435))."""
    old = store.ist_day(now - HIGH_FRESH_DAYS * 86400)
    with conn() as c:
        known = {r["symbol"]: r for r in c.execute("SELECT symbol,name,high_asof FROM stocks")}
    with _lock:
        near = [(s["c"] / s["y"], k) for k, s in STATE.items() if s["y"]]
    return [k for _, k in sorted(near, reverse=True)
            if k in known and not is_fund(k, known[k]["name"]) and (known[k]["high_asof"] or "") < old]


def take_highs(highs: Any, names: Any) -> int:
    """What the Mac read: [{symbol, high, day, from, asof}] and {symbol: name}. Anything that is not whole is left out."""
    ok = []
    for x in highs if isinstance(highs, list) else []:
        if isinstance(x, dict) and _f(x.get("high")) and all(re.fullmatch(r"20\d\d-\d\d-\d\d", str(x.get(k))) for k in ("day", "from", "asof")):
            ok.append((float(x["high"]), x["day"], x["from"], x["asof"], str(x.get("symbol"))[:30]))
    nm = [(str(v)[:80], str(k)[:30]) for k, v in names.items()] if isinstance(names, dict) else []
    with conn() as c:
        c.executemany("UPDATE stocks SET high=?,high_day=?,high_from=?,high_asof=? WHERE symbol=?", ok)
        c.executemany("UPDATE stocks SET name=? WHERE symbol=?", nm)
    if ok:
        load([x[4] for x in ok])
    return len(ok)


# ── a scan ───────────────────────────────────────────────────────────────────────────────────────────────────────
def scan(quotes: List[Dict[str, Any]], now: float) -> List[Dict[str, Any]]:
    """One look at the whole list → the matches that are new and go out on Telegram."""
    day = store.ist_day(now)
    quotes = [q for q in quotes if store.ist_day(q["ts"]) == day]
    with _lock:
        states = dict(STATE)
    pairs = [(states[q["symbol"]], q) for q in quotes if q["symbol"] in states and states[q["symbol"]]["day"] < day]
    off = sum(1 for s, q in pairs if abs(q["pc"] / s["raw_c"] - 1) > 0.005)
    if len(pairs) >= 20 and off > 0.3 * len(pairs):             # not splits: a day is missing in our history
        STATUS.update(why="Yesterday's prices are not here yet, so nothing is matched for now.")
        return []
    STATUS.update(why="" if pairs else "The price history is still being read. The first matches come when it is here.")
    with conn() as c:
        names = {r["symbol"]: r["name"] for r in c.execute("SELECT symbol,name FROM stocks")}
        hours: Dict[str, Dict[int, Tuple[float, float]]] = {}
        for r in c.execute("SELECT symbol,bar,c,off FROM hourly WHERE day=?", (day,)):
            hours.setdefault(r["symbol"], {})[r["bar"]] = (r["c"], r["off"])
        before = {(r["screen"], r["symbol"]): r for r in c.execute("SELECT * FROM hits WHERE day=?", (day,))}
        out = []
        for s, q in pairs:
            r = check(s, q, hours.get(q["symbol"], {}))
            for sc in SCREENS:
                exact, wide = r[sc], (r["EMA20_any"] is not None if sc == "EMA20" else r["HIGH"])
                old = before.get((sc, q["symbol"]))
                if not wide and not old:
                    continue
                data = {**{k: r[k] for k in ("rsi", "adx", "volx", "pct", "top", "top_day", "since", "whole")}, "last": q["c"]}
                if old:
                    if not (exact or wide):                     # it no longer passes: keep the figures it matched with, and its price
                        data = {**json.loads(old["data"]), "last": q["c"], "pct": r["pct"]}
                    c.execute("UPDATE hits SET last_ts=?, on_now=?, data=?, ts=COALESCE(ts,?), px=COALESCE(px,?) WHERE day=? AND screen=?"
                              " AND symbol=?", (q["ts"], 2 if exact else int(wide), json.dumps(data), q["ts"] if exact else None, q["c"] if exact else None,
                                                day, sc, q["symbol"]))
                else:
                    c.execute("INSERT INTO hits (day,screen,symbol,any_ts,any_px,ts,px,last_ts,on_now,data) VALUES (?,?,?,?,?,?,?,?,?,?)",
                              (day, sc, q["symbol"], q["ts"], q["c"], q["ts"] if exact else None, q["c"] if exact else None, q["ts"],
                               2 if exact else 1, json.dumps(data)))
                if exact and not (old and old["sent"]) and not is_fund(q["symbol"], names.get(q["symbol"])) and (sc != "HIGH" or r["whole"]):
                    c.execute("UPDATE hits SET sent=1 WHERE day=? AND screen=? AND symbol=?", (day, sc, q["symbol"]))
                    out.append({"screen": sc, "symbol": q["symbol"], "name": names.get(q["symbol"]), "px": q["c"], "ts": q["ts"], **data})
    STATUS.update(scan=max((q["ts"] for q in quotes), default=None), stocks=len(pairs))
    return out


def price(v: Any) -> str:
    """₹1,23,456.70, in India's grouping."""
    if v is None:
        return "—"
    whole, frac = f"{abs(float(v)):.2f}".split(".")
    head, tail = whole[:-3], whole[-3:]
    while len(head) > 2:
        head, tail = head[:-2], head[-2:] + "," + tail
    return f"₹{head + ',' if head else ''}{tail}.{frac}"   # ui-ok: a share price to the paisa, also for Telegram; money() gives coloured whole rupees


def day_words(d: Optional[str]) -> str:
    return datetime.strptime(d, "%Y-%m-%d").strftime("%d %b %Y") if d else ""


def message(new: List[Dict[str, Any]]) -> Optional[str]:
    if not new:
        return None
    out = ["🔎 <b>Stock screener</b>"]
    left = MSG_MAX
    for sc in SCREENS:
        rows = sorted((x for x in new if x["screen"] == sc), key=lambda x: -x["volx"])
        if not rows or left <= 0:
            continue
        out.append(f"\n<b>{NAMES[sc]}</b>")
        for x in rows[:left]:
            pct = f"{'+' if x['pct'] >= 0 else '−'}{abs(x['pct']):.1f}%"
            tail = f"old high {price(x['top'])}" + (f" of {day_words(x['top_day'])}" if x["top_day"] else "") if sc == "HIGH" else f"ADX {x['adx']:.0f}"
            out.append(f"<b>{escape(x['symbol'])}</b> {price(x['px'])} ({pct}) · volume {x['volx']:.1f}× · RSI {x['rsi']:.0f} · {tail}")
        left -= len(rows)
    if left < 0:
        out.append(f"… and {-left} more")
    out.append(f"\n{_ist(max(x['ts'] for x in new)).strftime('%H:%M')} IST · {PORTAL}/screener")
    return "\n".join(out)


def tell(new: List[Dict[str, Any]]) -> int:
    """To the chats in monitor.json "screener_targets" with a sound; without them to the fleet's channel, silently.
    "screener_telegram": false sends nothing."""
    text = message(new)
    cfg = relay._read(relay.SECRETS_DIR / "monitor.json")
    if not text or cfg.get("screener_telegram") is False:
        return 0
    own = [t for t in cfg.get("screener_targets") or [] if isinstance(t, dict) and t.get("chat_id")]
    return relay.broadcast_to(own, text) if own else relay.broadcast_silent(text)


# ── what the page shows (the website and the app read the same) ──────────────────────────────────────────────────
def view(day: str = "", wide: bool = False, now: Optional[float] = None) -> Dict[str, Any]:
    now = time.time() if now is None else now
    today = store.ist_day(now)
    with conn() as c:
        days = [r[0] for r in c.execute("SELECT DISTINCT day FROM hits ORDER BY day DESC LIMIT 60")]
        if today not in days:
            days.insert(0, today)
        day = day if day in days else today
        rows = [dict(r) for r in c.execute("SELECT h.*, s.name FROM hits h LEFT JOIN stocks s ON s.symbol=h.symbol WHERE h.day=?", (day,))]
        left, total, official = (c.execute(q).fetchone()[0] for q in (
            "SELECT COUNT(*) FROM stocks WHERE filled IS NULL", "SELECT COUNT(*) FROM stocks", "SELECT MAX(v) FROM meta WHERE k='official'"))
    with _lock:
        est = sorted(s["est"] for s in STATE.values())
        waiting = [k for k, s in STATE.items() if s["y"] and s["c"] >= NEAR_HIGH * s["y"] and not s["whole"]]
    screens = []
    for sc in SCREENS:
        got = []
        for r in rows:
            exact = r["ts"] is not None
            if r["screen"] != sc or not (exact or wide):
                continue
            d = json.loads(r["data"])
            ts, px = (r["ts"], r["px"]) if exact and not wide else (r["any_ts"], r["any_px"])
            got.append({"symbol": r["symbol"], "name": r["name"] or "", "fund": is_fund(r["symbol"], r["name"]), "ts": ts, "px": px,
                        "last": d["last"], "pct": d["pct"], "since": round((d["last"] / px - 1) * 100, 2) if px else None, "rsi": d["rsi"],
                        "adx": d["adx"], "volx": d["volx"], "top": d["top"], "top_day": d["top_day"], "whole": d["whole"], "from": d["since"],
                        "on_now": r["on_now"] == 2 or (wide and r["on_now"] == 1), "exact": exact, "sent": bool(r["sent"]),
                        "chart": "https://www.tradingview.com/chart/?symbol=NSE%3A" + re.sub(r"[^A-Z0-9]", "_", r["symbol"])})
        got.sort(key=lambda x: (-x["ts"], x["symbol"]))
        screens.append({"id": sc, "name": NAMES[sc], "rule": RULES[sc], "rows": got})
    notes = []
    if day == today:
        if STATUS["why"]:
            notes.append(STATUS["why"])
        if STATUS["error"]:
            notes.append(STATUS["error"])
        if left:
            notes.append(f"Reading the price history: {total - left:,} of {total:,} stocks are ready.")
        if est and est[len(est) // 2] > 12:
            notes.append("The 20-hour average is still settling: NSE gives no hourly prices, so this server writes them down from its first day. "
                         "Give the 20 EMA crossover a week.")
        with conn() as c:                                       # ── SCREENER_VPS_20261231 ── (TD-435) funds never get one; a few stocks Kite does not know
            names = {r["symbol"]: r["name"] for r in c.execute("SELECT symbol,name FROM stocks")}
        waiting = sum(1 for k in waiting if not is_fund(k, names.get(k)))
        if waiting > 20:
            notes.append(f"{waiting:,} stocks near a high wait for their 10-year high, which is read from Kite in the evening. Until then "
                         "they are compared with the last 15 months and are not sent to Telegram.")
    return {"day": day, "today": today, "days": days, "wide": bool(wide), "screens": screens, "notes": notes,
            "scan": STATUS["scan"], "stocks": STATUS["stocks"], "official": official}


# ── the two threads ──────────────────────────────────────────────────────────────────────────────────────────────
def market_tick(now: float) -> float:
    """One step of the market's thread → seconds to wait. Asks one letter first on a day it does not know yet: NSE's own
    stamps say whether the market is open today, so no list of holidays is needed."""
    m, day = _minute(now), store.ist_day(now)
    if not OPEN_MIN + 1 <= m <= LAST_SWEEP_MIN:
        return 60
    if meta("open_day") != day:
        fresh = any(q and store.ist_day(q["ts"]) == day and _minute(q["ts"]) >= OPEN_MIN for q in map(_quote, _prefix("R")))
        if not fresh:
            return 300 if m < 11 * 60 else 1800
        meta("open_day", day)
    if m > CLOSE_MIN + 15 and meta("closed_day") == day:
        return 600
    t0 = time.time()
    quotes, bad = sweep_live()
    quotes = [q for q in quotes if store.ist_day(q["ts"]) == day]
    STATUS["error"] = "" if bad < 6 else f"NSE did not answer for {bad} of 36 parts of the list at {_ist(now).strftime('%H:%M')}. The next scan tries again."
    if quotes:
        with conn() as c:
            c.executemany("INSERT INTO stocks (symbol, turnover) VALUES (?,?) ON CONFLICT(symbol) DO UPDATE SET turnover=excluded.turnover",
                          [(q["symbol"], q["c"] * q["v"]) for q in quotes])
        note_hours(quotes, day)
        tell(scan(quotes, now))
        if m > CLOSE_MIN + 15 and not bad:
            own_day(quotes, day)
            meta("closed_day", day)
            load()                                               # tomorrow starts from it if NSE's own day is late
    return max(20.0, SWEEP_EVERY_S - (time.time() - t0))


def history_tick(now: float) -> float:
    """One step of the history's thread: the missing histories first, then NSE's official day, evening and morning."""
    m, day = _minute(now), store.ist_day(now)
    done, _left = fill(now)
    if done:
        return 5
    if meta("official") == day or OPEN_MIN <= m < 16 * 60 + 30:
        return 600
    had = meta("official")
    got = update_days(now)
    if got and got != had:
        load()
        housekeeping(now)
    return 1200


def _loop(step) -> None:
    while True:
        try:
            wait = step(time.time())
        except Exception as e:
            print(f"[SCREEN] {step.__name__} failed: {type(e).__name__}: {str(e)[:200]}")
            if step is market_tick:
                STATUS["error"] = "NSE's prices could not be read just now. The next scan tries again."
            wait = 60
        time.sleep(wait)


def start() -> None:
    if _started[0]:
        return
    _started[0] = True

    def history():
        try:
            load()
        except Exception as e:
            print(f"[SCREEN] load failed: {e!r}")
        _loop(history_tick)
    threading.Thread(target=history, name="screener-history", daemon=True).start()
    threading.Thread(target=_loop, args=(market_tick,), name="screener-market", daemon=True).start()
