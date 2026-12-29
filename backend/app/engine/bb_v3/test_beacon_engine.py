#!/usr/bin/env python3
# backend/app/engine/bb_v3/test_beacon_engine.py — ── BB3_PAPER_20261226 ── TC-BB3-0080…0093
#
# ── BB3_LIVE_20261229 ── (TD-409) the manager is Sphinx's now (its real orders: test_beacon_orders.py, test_beacon_orders_chain.py).
#
# BB_V3 "Beacon" on PAPER: the real BeaconEngine and BeaconManager trade the made-up BankNifty market of
# fixture_bnf.py through a fake Kite at a simulated clock (one tick a second, prices moving inside each minute),
# and the paper rows are compared, trade by trade, with the backtest's walk in its live fill mode. Then: the stop,
# a restart in the middle of a trade, the weekend call over a weekend, LIVE and OFF, a short warm-up, the backstops,
# KILL, a late decision, the option pick and the state route for an admin and a standard licence.
# Throw-away HOME and paper book; no network; no broker.
#
#   python3 backend/app/engine/bb_v3/test_beacon_engine.py
import os
import sqlite3
import sys
import tempfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

TMP = Path(tempfile.mkdtemp(prefix="bb3_engine_test_"))
os.environ["HOME"] = os.environ["USERPROFILE"] = str(TMP / "home")
(TMP / "home").mkdir()
for _v in ("SCALP_APP_HOME", "DB_PATH", "SCALP_DATA_DIR"):
    os.environ.pop(_v, None)
REPO = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO / "backend"))

import pandas as pd                                                              # noqa: E402

from app.backtest.bb3 import beacon_sim as sim                                   # noqa: E402
from app.backtest.bb3.backtest_bb3_runner import Corpus, DEFAULTS as FLAT, _day_epoch, merge_cfg   # noqa: E402
from app.backtest.bb3.fixture_bnf import market                                  # noqa: E402
from app.engine.bb_v3 import beacon_core as core                                 # noqa: E402
from app.engine.bb_v3.beacon_core import NB, mm                                  # noqa: E402
import app.engine.bb_v3.beacon_manager as MG                                     # noqa: E402
import app.engine.bb_v3.beacon_engine as EN                                      # noqa: E402
from app.execution import broker_truth                                             # noqa: E402
import app.engine.snx_v1.sphinx_manager as SM                                    # noqa: E402  (what books the trades)

IST = 5 * 3600 + 30 * 60
TZ = timezone(timedelta(hours=5, minutes=30))
FAILS = []


def check(tc, name, ok, note=""):
    print(f"  {'ok  ' if ok else 'FAIL'} {tc} {name}" + (f"  — {str(note)[:900]}" if note and not ok else ""))
    if not ok:
        FAILS.append(tc)


# ── the market ──
PATH = str(TMP / "BANKNIFTY.db")
TRUTH, DAYS = market(PATH)
SRC = Corpus(Path(PATH))
SPOT = SRC.spot_days(DAYS[0], DAYS[-1])
SESS, SYM = [], {}
for d in sorted(SPOT):
    e = SRC.front_expiry(d)
    o, s = SRC.option_day(d, e)
    SESS.append({"date": d, "epoch": _day_epoch(d), "spot": SPOT[d], "expiry": e, "opt": o})
    SYM.update({(e, *k): v for k, v in s.items()})
SRC.close()
BY_DATE = {s["date"]: s for s in SESS}
TOK = {}                                   # tradingsymbol <-> token
for i, (key, sym) in enumerate(sorted(SYM.items())):
    TOK[sym] = 50000 + i
SYM_OF = {v: k for k, v in TOK.items()}
KEY_OF = {sym: key for key, sym in SYM.items()}           # sym -> (expiry, K, side)


def ds_of(ts):
    return int(ts) - (int(ts) + IST) % 86400


def date_of(ts):
    return datetime.utcfromtimestamp(int(ts) + IST).date()


class Clock:
    def __init__(self, t=0):
        self.t = t

    def __call__(self):
        return self.t


class FakeKite:
    """historical_data (minute) and quote over the fixture at the simulated time. A minute's price walks open (to
    4 s) -> low (at 24 s) -> high (at 44 s) -> close (from 58 s)."""

    def __init__(self, clock):
        self.clock = clock
        self.calls = {"hist": 0, "quote": 0, "opt_minute": 0}
        self.down = False
        self.old = {}                               # sym: (last price, seconds since that trade, best bid)

    def _candles(self, token, d):
        s = BY_DATE.get(d)
        if s is None:
            return {}
        if int(token) == EN.SPOT_TOKEN:
            return {m: (*v, 1000) for m, v in s["spot"].items()}
        e, K, side = KEY_OF[SYM_OF[int(token)]]
        if e != s["expiry"]:
            return {}
        return s["opt"].get((K, side), {})

    @staticmethod
    def _epoch(dt):
        if dt.tzinfo is None:
            return int((dt - datetime(1970, 1, 1)).total_seconds()) - IST
        return int(dt.timestamp())

    def historical_data(self, instrument_token, from_date, to_date, interval):
        if self.down:
            raise RuntimeError("kite down")
        self.calls["hist"] += 1
        fr, to, now = self._epoch(from_date), self._epoch(to_date), self.clock()
        if to - fr <= 60 and int(instrument_token) != EN.SPOT_TOKEN:
            self.calls["opt_minute"] += 1
        out, d = [], date_of(fr)
        while self._epoch(datetime(d.year, d.month, d.day)) <= to:
            base = _day_epoch(d)
            for m, c in sorted(self._candles(instrument_token, d).items()):
                ts = base + (555 + m) * 60
                if fr <= ts <= to and ts + 60 <= now and (int(instrument_token) == EN.SPOT_TOKEN or (c[4] or 0) > 0):
                    out.append({"date": datetime.fromtimestamp(ts, TZ), "open": c[0], "high": c[1], "low": c[2],
                                "close": c[3], "volume": c[4]})
            d += timedelta(days=1)
        return out

    def price(self, sym, t):
        d, ds = date_of(t), ds_of(t)
        bars = self._candles(TOK[sym], d)
        m = (t - ds) // 60 - 555
        c = bars.get(m)
        if c is None or not (c[4] or 0) > 0:
            prev = [bars[k] for k in sorted(bars) if k < m and (bars[k][4] or 0) > 0]
            return prev[-1][3] if prev else None
        o, h, l, cl = c[0], c[1], c[2], c[3]
        s = t % 60
        if s <= 4:
            return o
        if s <= 24:
            return round(o + (l - o) * (s - 4) / 20, 2)
        if s <= 44:
            return round(l + (h - l) * (s - 24) / 20, 2)
        if s < 58:
            return round(h + (cl - h) * (s - 44) / 14, 2)
        return cl

    def quote(self, keys):
        if self.down:
            raise RuntimeError("kite down")
        self.calls["quote"] += 1
        out = {}
        for k in keys:
            if k.split(":", 1)[1] in self.old:
                last, age, bid = self.old[k.split(":", 1)[1]]
                out[k] = {"last_price": last, "depth": {"buy": [{"price": bid, "quantity": 30}], "sell": []},
                          "last_trade_time": datetime(1970, 1, 1) + timedelta(seconds=int(self.clock()) - age + IST)}
                continue
            p = self.price(k.split(":", 1)[1], self.clock())
            if p is not None:
                out[k] = {"last_price": p}
        return out


def instruments():
    rows = [{"name": "BANKNIFTY", "exchange": "NFO", "instrument_type": side, "expiry": date.fromisoformat(e),
             "strike": float(K), "tradingsymbol": sym, "instrument_token": TOK[sym], "lot_size": 30}
            for (e, K, side), sym in SYM.items()]
    return pd.DataFrame(rows)


# ── the paper book ──
BOOK = sqlite3.connect(":memory:", check_same_thread=False)
BOOK.execute("""CREATE TABLE paper_trades (paper_trade_id TEXT, strategy_name TEXT, trade_mode TEXT, symbol TEXT,
  token INTEGER, side TEXT, entry_price REAL, exit_price REAL, exit_reason TEXT, qty INTEGER, lots INTEGER,
  sl_price REAL, tp_price REAL, lot_size INTEGER, candle_ts INTEGER, entry_time INTEGER, exit_time INTEGER, state TEXT, trade_class TEXT,
  group_id TEXT, pnl_value REAL, net_pnl REAL)""")
CLOCK = Clock()


def fake_insert(**k):
    BOOK.execute("INSERT INTO paper_trades (paper_trade_id, strategy_name, trade_mode, symbol, token, side, entry_price, "
                 "qty, lots, lot_size, sl_price, tp_price, candle_ts, entry_time, state, trade_class, group_id) "
                 "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                 (k["paper_trade_id"], k["strategy_name"], k["trade_mode"], k["symbol"], k["token"], k["side"],
                  k["entry_price"], k["qty"], k["lots"], k["lot_size"], k["sl_price"], k["tp_price"], k["candle_ts"], int(CLOCK()), "OPEN",
                  k["trade_class"], k["group_id"]))


def fake_close(paper_trade_id, exit_price, exit_reason, **k):
    BOOK.execute("UPDATE paper_trades SET exit_price=?, exit_reason=?, exit_time=?, state='CLOSED' WHERE paper_trade_id=?",
                 (exit_price, exit_reason, int(CLOCK()), paper_trade_id))


def fake_grow(paper_trade_id, **k):
    BOOK.execute(f"UPDATE paper_trades SET {', '.join(c + '=?' for c in k)} WHERE paper_trade_id=?", (*k.values(), paper_trade_id))


SM.insert_paper_trade, SM.close_paper_trade, SM.grow_open_trade, SM.get_conn = fake_insert, fake_close, fake_grow, (lambda: BOOK)
SM._DEGRADED.clear()
ALERTS = []
SM.record_alert = lambda code, msg, **k: ALERTS.append((code, msg, k.get("severity")))
SESSION_DAYS = set(DAYS)


class Notif:
    def __init__(self):
        self.sent = []

    def __getattr__(self, n):
        return lambda payload: self.sent.append((n, payload))


def trading(d):
    return d in SESSION_DAYS or (d > DAYS[-1] and d.weekday() < 5)


def build(cfg, kite=None, clock=CLOCK):
    state = {"cfg": dict(cfg)}
    mgr = MG.BeaconManager(cfg_fn=lambda: dict(state["cfg"]), notifier=Notif(), clock=clock)
    mgr.state_cfg = state
    kite = kite or FakeKite(clock)
    eng = EN.BeaconEngine(mgr, feed=EN.BeaconFeed(lambda: kite, instruments_fn=instruments), clock=clock,
                          sleep=lambda s: setattr(clock, "t", clock.t + s), trading_day_fn=trading)
    return mgr, eng, kite


def at(d, hhmm, s=0):
    return _day_epoch(d) + (int(hhmm[:2]) * 60 + int(hhmm[3:5])) * 60 + s


def run(eng, d0, d1, start="09:05", stop_at="15:32", step=1):
    """Ticks every `step` seconds over each session from d0 to d1."""
    for d in [x for x in DAYS if d0 <= x <= d1]:
        t, end = at(d, start), at(d, stop_at)
        CLOCK.t = max(CLOCK.t, t)
        while CLOCK.t < end:
            eng.tick(CLOCK.t)
            CLOCK.t += step


def rows():
    cur = BOOK.execute("SELECT * FROM paper_trades ORDER BY candle_ts")
    return [dict(zip([c[0] for c in cur.description], r)) for r in cur.fetchall()]


def by_id(rid):
    return next(r for r in rows() if r["paper_trade_id"] == rid)


def wipe():
    for f in [*MG.BeaconManager._note_file("stop").parent.glob("*_stop.json"), *broker_truth._kill_dir().glob("*_gtt_kill.json")]:      # ── SNX_BROKER_STOP_20261229 ──
        f.unlink()
    BOOK.execute("DELETE FROM paper_trades")
    ALERTS.clear()


def minute(ts):
    return (int(ts) - ds_of(ts)) // 60 - 555


WHY = {"SL": "stop", "XOVER": "time", "EOD": "time", "WEEKEND": "time", "SLOW": "slow"}


def main():
    A, B = DAYS[16], DAYS[-2]                   # 16 sessions before A warm the engine up (it needs 15)
    print("BB_V3 Beacon on PAPER: the engine against the backtest")

    # ── 1. no stops: every price the backtest's live fill ──
    flat = dict(FLAT, trade_execution_mode="PAPER", call_stop_pct=0.0, put_stop_pct=0.0, weekend_up=0.0,
                weekend_quiet=5.0, weekend_cap=2000.0, put_slow_arm_pct=5.0, put_gap_filter=False, guard_on=False)
    assert merge_cfg(flat)[1] in (None, ""), merge_cfg(flat)[1]
    want = sim.run(SESS, core.nested(flat), slip=0.0, qty=300, live=True, start=A, end=B)["trades"]
    wipe()
    mgr, eng, kite = build(flat)
    CLOCK.t = at(A, "09:00")
    run(eng, A, DAYS[-1])
    got = rows()
    w = [(t["day"], t["leg"], t["strike"], (t["entry_ts"] - _day_epoch(t["day"])) // 60 - 555,
          (t["exit_ts"] - _day_epoch(t["exit_day"])) // 60 - 555, t["why"]) for t in want]
    g = [(date_of(r["candle_ts"]), r["trade_class"], KEY_OF[r["symbol"]][1], minute(r["entry_time"]),
          minute(r["exit_time"]) if r["exit_time"] else None, WHY.get(r["exit_reason"], r["exit_reason"])) for r in got]
    check("TC-BB3-0080", f"{len(g)} paper trades over {len(set(x[0] for x in g))} days: the backtest's own days, legs, "
          "strikes, entry and exit minutes and exits", g == w and len(w) >= 7 and {"call", "put", "weekend"} <= {x[1] for x in w}
          and "slow" in {x[5] for x in w}, (len(w), len(g), [x for x in zip(w, g) if x[0] != x[1]][:3], ALERTS[:3])
          if g != w else ({x[1] for x in w}, {x[5] for x in w}))
    px_bad = []
    for t, r in zip(want, got):                             # ── LIVE_FILL_20261229 ── the weekend call too: the backtest takes opens there now
        if abs(t["raw_in"] - r["entry_price"]) > 1e-6 or abs(t["raw_out"] - r["exit_price"]) > 1e-6:
            px_bad.append((t["day"], t["leg"], t["raw_in"], r["entry_price"], t["raw_out"], r["exit_price"]))
    check("TC-BB3-0081", "each call, put and weekend call was bought and sold at the backtest's price of the moment (the minute's open)",
          not px_bad and len(want) == len(got) > 0, px_bad[:4])
    one = rows()[0]
    check("TC-BB3-0082", "a paper row: BB_V3, PAPER, group BB3, its leg, 10 lots of 30 = 300, the signal minute's candle",
          one["strategy_name"] == "BB_V3" and one["trade_mode"] == "PAPER" and one["group_id"] == "BB3" and one["qty"] == 300
          and one["lots"] == 10 and one["trade_class"] in ("call", "put", "weekend")
          and minute(one["candle_ts"]) + 1 == minute(one["entry_time"]), one)
    wk = [r for r in got if r["trade_class"] == "weekend"]
    check("TC-BB3-0083", "the weekend call is bought at 15:21 and sold at 09:20 of the next session, after the break",
          wk and all(minute(r["entry_time"]) == mm("15:21") and minute(r["exit_time"]) == mm("09:20")
                     and (date_of(r["exit_time"]) - date_of(r["entry_time"])).days >= 2 for r in wk), wk[:2])

    # ── 2. the study's L, stops on: the same trades; a stop sells at the price seen at or under it ──
    L = dict(FLAT, trade_execution_mode="PAPER")
    assert merge_cfg(L)[1] in (None, ""), merge_cfg(L)[1]
    want = sim.run(SESS, core.nested(L), slip=0.0, qty=300, live=True, start=A, end=B)["trades"]
    wipe()
    mgr, eng, kite = build(L)
    CLOCK.t = at(A, "09:00") + 86400 * 0
    run(eng, A, DAYS[-1])
    got = rows()
    w = [(t["day"], t["leg"], t["strike"], (t["entry_ts"] - _day_epoch(t["day"])) // 60 - 555, t["why"]) for t in want]
    g = [(date_of(r["candle_ts"]), r["trade_class"], KEY_OF[r["symbol"]][1], minute(r["entry_time"]),
          WHY.get(r["exit_reason"], r["exit_reason"])) for r in got]
    stops = [r for r in got if r["exit_reason"] == "SL"]
    ok_stop = all(r["exit_price"] <= r["sl_price"] + 1e-6 for r in stops)
    check("TC-BB3-0084", f"the study's L: {len(g)} paper trades, the backtest's; {len(stops)} stops, each sold at or "
          "under its stop", g == w and len(w) >= 5 and ok_stop, (len(w), len(g), [x for x in zip(w, g) if x[0] != x[1]][:3])
          if g != w else stops[:2])

    # ── 3. restart in the middle of a trade ──
    held = next((t for t in want if t["leg"] in ("call", "put") and t["exit_ts"] - t["entry_ts"] >= 600), None)
    if held is None:
        check("TC-BB3-0085", "a trade long enough to restart in", False)
    else:
        d = held["day"]
        wipe()
        mgr, eng, kite = build(L)
        CLOCK.t = at(d, "09:00")
        stop_t = held["entry_ts"] + 240
        while CLOCK.t < stop_t:
            eng.tick(CLOCK.t)
            CLOCK.t += 1
        before = rows()
        mgr2, eng2, kite2 = build(L)                       # the app restarts with the trade open
        CLOCK.t += 30
        while CLOCK.t < at(d, "15:32"):
            eng2.tick(CLOCK.t)
            CLOCK.t += 1
        after = [r for r in rows() if date_of(r["candle_ts"]) == d]
        mine = [r for r in after if r["paper_trade_id"] == before[-1]["paper_trade_id"]] if before else []
        wday = [t for t in want if t["day"] == d]
        check("TC-BB3-0085", "after a restart the open trade is taken up again (its stop too) and leaves when the "
              "backtest's does; the day's trades are the backtest's",
              len(before) >= 1 and before[-1]["exit_price"] is None and mine and mine[0]["exit_price"] is not None
              and abs(minute(mine[0]["exit_time"]) - ((held["exit_ts"] - _day_epoch(d)) // 60 - 555)) <= 0
              and len(after) == len(wday),
              (before[-1:], mine, [(t["leg"], t["why"]) for t in wday]))
        wipe()
        mgr, eng, kite = build(L)
        CLOCK.t = at(d, "09:00")
        while CLOCK.t < held["entry_ts"] + 60:
            eng.tick(CLOCK.t)
            CLOCK.t += 1
        kite.down = True                                   # the app is "closed" past the exit
        CLOCK.t = held["exit_ts"] + 600
        mgr3, eng3, kite3 = build(L)
        eng3.tick(CLOCK.t)
        r = [x for x in rows() if x["paper_trade_id"] == rows()[-1]["paper_trade_id"]][0]
        check("TC-BB3-0086", "an exit (or a stop) that came while the app was closed is sold at the start, and said",
              r["exit_price"] is not None and any(a[0] == "LATE_EXIT" for a in ALERTS), (r, ALERTS[-3:]))

    # ── 4. rows from an earlier session ──
    wipe()
    fri = next(x for x in DAYS if x.weekday() == 4 and x >= A)
    mon = DAYS[DAYS.index(fri) + 1]
    sym = next(s for (e, K, side), s in SYM.items() if side == "CE" and e == BY_DATE[fri]["expiry"])
    put = next(s for (e, K, side), s in SYM.items() if side == "PE" and e == BY_DATE[fri]["expiry"])
    for pid, s, leg in (("wk1", sym, "weekend"), ("old1", put, "put")):
        BOOK.execute("INSERT INTO paper_trades (paper_trade_id, strategy_name, trade_mode, symbol, token, side, entry_price,"
                     " qty, lots, sl_price, candle_ts, entry_time, state, trade_class, group_id) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                     (pid, "BB_V3", "PAPER", s, TOK[s], s[-2:], 100.0, 300, 10, 0.0 if leg == "weekend" else 90.0,
                      at(fri, "15:20"), at(fri, "15:21", 4), "OPEN", leg, "BB3"))
    mgr, eng, kite = build(dict(L, weekend_on=False))
    kite.old = {sym: (120.0, 5, 119.0)}                 # (the made-up market has no price for these strikes)
    CLOCK.t = at(mon, "09:05")
    while CLOCK.t < at(mon, "09:19", 50):
        eng.tick(CLOCK.t)
        CLOCK.t += 1
    mid = {r["paper_trade_id"]: r for r in rows()}
    while CLOCK.t < at(mon, "09:21"):
        eng.tick(CLOCK.t)
        CLOCK.t += 1
    end = {r["paper_trade_id"]: r for r in rows()}
    check("TC-BB3-0087", "Monday: Friday's weekend call is taken up and sold at the start of 09:20; Friday's put is "
          "closed as STALE at its entry price and said",
          mid["wk1"]["exit_price"] is None and end["wk1"]["exit_reason"] == "WEEKEND"
          and minute(end["wk1"]["exit_time"]) == mm("09:20") and end["old1"]["exit_reason"] == "STALE"
          and end["old1"]["exit_price"] == 100.0 and any(a[0] == "STALE_ROW" for a in ALERTS), (mid, end))

    # ── 5. LIVE without an order connection, and OFF, buy nothing ──
    for tc, m, code in (("TC-BB3-0088", "LIVE", "NO_EXECUTOR"), ("TC-BB3-0088", "PAPER_LIVE", "NO_EXECUTOR"),
                        ("TC-BB3-0089", "OFF", None)):
        wipe()
        mgr, eng, kite = build(dict(L, trade_execution_mode=m))
        CLOCK.t = at(A, "09:00")
        run(eng, A, DAYS[DAYS.index(A) + 3])
        said = [a for a in ALERTS if a[0] == code] if code else []
        check(tc, f"mode {m}: nothing bought" + (", said once a day" if code else ", nothing said"),
              rows() == [] and (len(said) >= 1 if code else not ALERTS), (rows()[:1], ALERTS[:3]))

    # ── 6. a short warm-up refuses the day ──
    wipe()
    mgr, eng, kite = build(L)
    CLOCK.t = at(DAYS[5], "09:05")
    while CLOCK.t < at(DAYS[5], "15:05"):
        eng.tick(CLOCK.t)
        CLOCK.t += 30
    check("TC-BB3-0090", "5 sessions of history: the day is refused (said at 09:20, refused at 15:00), nothing bought",
          eng.refused and eng.refused.startswith("NO_WARMUP") and any(a[0] == "WARMUP" for a in ALERTS)
          and rows() == [] and eng.phase() == "REFUSED", (eng.refused, ALERTS[:3]))

    # ── 7. the backstops; KILL ──
    wipe()
    mgr, eng, kite = build(L)
    kite.old = {put: (100.0, 5, 99.0), sym: (50.0, 5, 49.0)}
    d = A
    CLOCK.t = at(d, "15:21", 30)
    eng.tick(CLOCK.t)                                   # boots: today's minutes decided, nothing bought late
    mgr.open_trade(symbol=put, token=TOK[put], side="PE", leg="put", ltp=100.0, sig_ts=at(d, "15:00"), stop_frac=0.10)
    CLOCK.t = at(d, "15:22", 1)
    eng.tick(CLOCK.t)
    r = rows()[-1]
    check("TC-BB3-0091", "a trade still open at 15:22 (not the weekend call) is sold by the engine, said as critical",
          r["exit_reason"] == "EOD" and any(a[0] == "EOD_BACKSTOP" and a[2] == "critical" for a in ALERTS), (r, ALERTS[-2:]))
    import app.engine.bb_v3.beacon_runtime as RT
    from app.jobs.bb3_live_eod import bb3_live_eod_job
    RT._MANAGER = mgr
    import app.utils.market_hours as MH
    keep = MH.is_trading_day
    MH.is_trading_day = lambda d: True
    try:
        mgr.open_trade(symbol=sym, token=TOK[sym], side="CE", leg="weekend", ltp=50.0, sig_ts=at(d, "15:20"))
        bb3_live_eod_job()
        kept = mgr.pos is not None
        mgr.close_trade(reason="MANUAL")
        mgr.open_trade(symbol=put, token=TOK[put], side="PE", leg="put", ltp=100.0, sig_ts=at(d, "15:00"), stop_frac=0.10)
        rid = mgr.pos.row_id
        bb3_live_eod_job()
        gone = mgr.pos is None and by_id(rid)["exit_reason"] == "EOD"
    finally:
        MH.is_trading_day = keep
    check("TC-BB3-0091", "the 15:23 job keeps the weekend call and sells any other trade", kept and gone, (kept, rows()))
    mgr.open_trade(symbol=put, token=TOK[put], side="PE", leg="put", ltp=100.0, sig_ts=at(d, "15:00"), stop_frac=0.10)
    rid = mgr.pos.row_id
    eng.live.bought("put", "PE", 345, 100.0, 346)
    k = mgr.kill_adapter()
    CLOCK.t = at(DAYS[DAYS.index(d) + 1], "09:00")
    check("TC-BB3-0092", "KILL closes the open trade and says so in the kill switch's own words",
          k["closed"] == 1 and k["remaining"] == 0 and by_id(rid)["exit_reason"] == "KILL" and mgr.pos is None, (k, by_id(rid)))

    # ── 7b. an option that has stopped trading is worth its best bid, not its old last trade ──
    wipe()
    mgr, eng, kite = build(L)
    CLOCK.t = at(d, "15:21", 30)
    eng.tick(CLOCK.t)
    f, now = eng.feed, int(CLOCK.t)
    got_q = []
    for old in ((1025.0, 5, 1858.0), (1025.0, 3600, 1858.0), (1025.0, 3600, 0.0), (0.0, 3600, 1858.0)):
        kite.old = {put: old}
        got_q.append(f.sale_quote(put, now))
    check("TC-BB3-0097", "a sale's price: the last trade while it is fresh, the best bid once that trade is over a minute "
          "old, the old trade when there is no bid",
          got_q == [(1025.0, 1025.0), (1025.0, 1858.0), (1025.0, 1025.0), (None, 1858.0)], got_q)
    kite.old = {put: (100.0, 3600, 85.0)}
    mgr.open_trade(symbol=put, token=TOK[put], side="PE", leg="put", ltp=100.0, sig_ts=at(d, "15:00"), stop_frac=0.10)
    CLOCK.t = at(d, "15:21", 40)
    eng.tick(CLOCK.t)
    held = mgr.pos is not None and mgr.pos.mark == 85.0
    kite.old = {put: (100.0, 3600, 185.0)}
    CLOCK.t = at(d, "15:22", 1)
    eng.tick(CLOCK.t)
    r = rows()[-1]
    check("TC-BB3-0097", "a bid under the stop does not sell (the stop reads trades, as the backtest does); the panel shows "
          "the bid; the 15:22 sale is booked at the bid, not at the trade of an hour ago",
          held and mgr.pos is None and r["exit_price"] == 185.0 and eng.diag.get("sold_at_bid") == 1, (held, r, eng.diag))

    # ── 8. a late decision buys nothing; the pick asks for few candles ──
    wipe()
    mgr, eng, kite = build(L)
    first = next(t for t in want if t["leg"] in ("call", "put"))
    d, a0 = first["day"], (first["entry_ts"] - _day_epoch(first["day"])) // 60 - 556
    CLOCK.t = at(d, "09:00")
    while CLOCK.t < at(d, "09:15") + (a0 + 1) * 60 - 30:
        eng.tick(CLOCK.t)
        CLOCK.t += 1
    CLOCK.t = at(d, "09:15") + (a0 + 1) * 60 + 75             # the signal minute is decided 75 s late
    eng.tick(CLOCK.t)
    check("TC-BB3-0093", "a signal decided more than 60 s after its minute closed buys nothing, and says so",
          [r for r in rows() if date_of(r["candle_ts"]) == d] == [] and any(x[0] == "LATE_DECISION" for x in ALERTS),
          (rows()[:1], ALERTS[-2:]))
    wipe()
    mgr, eng, kite = build(L)
    CLOCK.t = at(d, "09:00")
    while CLOCK.t < first["entry_ts"] + 10:
        eng.tick(CLOCK.t)
        CLOCK.t += 1
    p = eng.picks[-1] if eng.picks else {}
    check("TC-BB3-0094", f"the pick: the backtest's strike {first['strike']}, asking Kite for {p.get('asked')} option "
          f"candles (at most {EN.PICK_FETCHES}; strikes far over the ceiling are not asked for)",
          p.get("strike") == first["strike"] and 1 <= (p.get("asked") or 0) <= EN.PICK_FETCHES, p)

    # ── 9. the state route ──
    import app.api.bb3_state_routes as SR
    from app.license import license_state
    RT._MANAGER, RT._ENGINE = mgr, eng
    import app.db.sqlite as DBS
    DBS.get_conn = lambda: BOOK
    BOOK.row_factory = sqlite3.Row

    real = license_state.ui_level

    def as_(level):
        license_state.ui_level = lambda: level
        try:
            return SR.bb3_state()
        finally:
            license_state.ui_level = real
    adm = as_("admin")
    std = as_("standard")
    BOOK.row_factory = None
    pos = adm.get("position") or {}
    check("TC-BB3-0095", "the state route: an admin gets the position (leg, stop), the rules, the signals and the day",
          adm.get("running") and adm.get("mode") == "PAPER" and pos.get("leg") in ("call", "put") and pos.get("sl")
          and adm["cfg"].get("call_cap") == 800.0 and "signals" in adm and adm.get("trades"), adm)
    leak = [k for k in ("signals", "seen", "levels", "picks", "refused", "next_session") if std.get(k)] + \
           [k for k in (std.get("cfg") or {}) if k != "lots"] + \
           [k for k in ("leg", "sl") if (std.get("position") or {}).get(k) is not None]
    check("TC-BB3-0096", "…a standard licence keeps its position and trades but no rule, signal, level or leg",
          not leak and (std.get("position") or {}).get("symbol") == pos.get("symbol") and std.get("trades"), (leak, std))
    print(f"\n{'FAILED: ' + ', '.join(FAILS) if FAILS else 'all passed'}")
    return 1 if FAILS else 0


if __name__ == "__main__":
    try:
        rc = main()
    finally:
        import shutil
        shutil.rmtree(TMP, ignore_errors=True)
    sys.exit(rc)
