# backend/app/backtest/vet/test_vet_flip_guard.py
#
# ── VET_FLIP_GUARD_20261207 ── opening flip guard (TD-163, Anbu 7 Dec).
# A flip signal on a bar that STARTS inside the guard window (default
# 09:30–10:00 IST) is ignored: the position held before it carries on. On the
# first bar after the window the chain follows the engine's own condition
# again (it may flip right there). A close-to-flat edge is never held.
# Off by default; off = the engine chain bit for bit.
#
# Runs standalone:  python3 test_vet_flip_guard.py
#   TC-VET-0349…0356  pure engine (apply_flip_guard / vet_states / parser)
#   TC-VET-0357…0359  backtest runner on a synthetic chop corpus

from __future__ import annotations

import math
import os
import sqlite3
import sys
import tempfile
from dataclasses import dataclass
from datetime import date, datetime

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..")))
from app.backtest.vet.vet_v1_engine import (  # noqa: E402
    apply_flip_guard, flip_guard_window_from_cfg, vet_states)
from app.backtest.vet.backtest_vet_runner import run_vet_backtest  # noqa: E402

FAIL = 0


def chk(name: str, cond: bool, detail="") -> None:
    global FAIL
    print(("  PASS  " if cond else "  FAIL  ") + name + ("" if cond else f"  {detail}"))
    FAIL += 0 if cond else 1


W = (570, 600)                      # 09:30–10:00 IST, minutes of the day
# 5-minute bar START minutes 09:15 … 10:15
M = [555, 560, 565, 570, 575, 580, 585, 590, 595, 600, 605, 610, 615]
#     0    1    2    3    4    5    6    7    8    9   10   11   12

# ── TC-VET-0349 ── no window → the chain is untouched
raw = [1, 1, 1, -1, -1, -1, -1, -1, -1, -1, -1, -1, -1]
g, held = apply_flip_guard(raw, M, None)
chk("TC-VET-0349 guard off: chain unchanged, nothing held", g == raw and not any(held), (g, held))

# ── TC-VET-0350 ── a flip on a bar starting in the window is held ──
g, held = apply_flip_guard(raw, M, W)
chk("TC-VET-0350 flip at 09:30 bar held: old side (+1) kept through 09:55",
    g[3:9] == [1] * 6, g)
chk("TC-VET-0350 ...those bars are marked held", held[3:9] == [True] * 6 and not any(held[:3]), held)

# ── TC-VET-0351 ── the first bar after the window follows the engine ──
chk("TC-VET-0351 10:00 bar syncs to the engine (−1): the flip lands at 10:00",
    g[9:] == [-1] * 4 and not any(held[9:]), (g, held))

# ── TC-VET-0352 ── a close-to-flat edge in the window is never held ──
raw2 = [1, 1, 1, 1, 0, 0, 0, 0, 0, 0, 0, 0, 0]
g2, held2 = apply_flip_guard(raw2, M, W)
chk("TC-VET-0352 exit to flat at 09:35 passes through", g2 == raw2 and not any(held2), (g2, held2))
# …and a fresh entry from flat inside the window IS held (it is a new side)
raw3 = [0, 0, 0, 0, 1, 1, 1, 1, 1, 1, 1, 1, 1]
g3, held3 = apply_flip_guard(raw3, M, W)
chk("TC-VET-0352 entry from flat at 09:35 waits for 10:00", g3[4:9] == [0] * 5 and g3[9] == 1, g3)

# ── TC-VET-0353 ── a whipsaw that reverts inside the window never trades ──
raw4 = [1, 1, 1, 1, 1, -1, -1, 1, 1, 1, 1, 1, 1]
g4, _ = apply_flip_guard(raw4, M, W)
chk("TC-VET-0353 −1 at 09:40, back to +1 at 09:50: position never flips", g4 == [1] * 13, g4)
# edges outside the window are untouched
raw5 = [1, -1, -1, -1, -1, -1, -1, -1, -1, -1, 1, 1, 1]
g5, held5 = apply_flip_guard(raw5, M, W)
chk("TC-VET-0353 flips at 09:20 and 10:05 pass through", g5 == raw5 and not any(held5), g5)

# ── TC-VET-0354 ── prefix stability (live re-runs the chain every bar) ──
import random  # noqa: E402
random.seed(7)
mins, rawr = [], []
for d in range(3):
    for k in range(75):
        mins.append(555 + 5 * k)
        rawr.append(random.choice([-1, 0, 1]) if random.random() < 0.2 else (rawr[-1] if rawr else 0))
full, _ = apply_flip_guard(rawr, mins, W)
ok = all(apply_flip_guard(rawr[:n], mins[:n], W)[0] == full[:n] for n in range(1, len(rawr) + 1))
chk("TC-VET-0354 guarded chain is prefix-stable over 3 sessions of random edges", ok)


@dataclass
class Bar:
    ts: int
    open: float
    high: float
    low: float
    close: float


IST = 19800


def day_start(d: date) -> int:
    return int((datetime(d.year, d.month, d.day) - datetime(1970, 1, 1)).total_seconds()) - IST


def mk_bars(days, price):
    out = []
    for d in days:
        for k in range(75):
            mi = 9 * 60 + 15 + 5 * k
            p = price(d, k)
            out.append(Bar(day_start(d) + mi * 60, p - 1, p + 2, p - 2, p + 1))
    return out


# ── TC-VET-0355 ── vet_states(flip_guard_window=…) applies the same guard ──
bars = mk_bars([date(2026, 6, 1), date(2026, 6, 2), date(2026, 6, 3)],
               lambda d, k: 24000 + 250 * math.sin(2 * math.pi * (k + 75 * d.day) / 14.0))
plain = vet_states(bars, trend_len=12)
guarded = vet_states(bars, trend_len=12, flip_guard_window=W)
bm = [((b.ts + IST) % 86400) // 60 for b in bars]
exp, exp_held = apply_flip_guard([s.condition for s in plain], bm, W)
chk("TC-VET-0355 vet_states with a window == apply_flip_guard over its own chain",
    [s.condition for s in guarded] == exp)
chk("TC-VET-0355 ...raw_condition keeps the engine's chain, guard_held marks the held bars",
    [s.raw_condition for s in guarded] == [s.condition for s in plain]
    and [s.guard_held for s in guarded] == exp_held and any(exp_held))
chk("TC-VET-0355 without a window: condition == raw_condition, nothing held",
    all(s.raw_condition == s.condition and not s.guard_held for s in plain))
try:
    vet_states([Bar(0, 1, 1, 1, 1)][:0] + [type("B", (), {"open": 1, "high": 1, "low": 1, "close": 1})()],
               flip_guard_window=W)
    chk("TC-VET-0355 bars without ts + a window → ValueError", False, "no error")
except ValueError:
    chk("TC-VET-0355 bars without ts + a window → ValueError", True)

# ── TC-VET-0356 ── config parser ──
chk("TC-VET-0356 off / missing → (None, None)",
    flip_guard_window_from_cfg({}) == (None, None)
    and flip_guard_window_from_cfg({"flip_guard_enabled": False, "flip_guard_start": "x"}) == (None, None))
chk("TC-VET-0356 on, defaults → 09:25–11:00",   # ── VET_FG_LIVE_20261209 ── (was 09:30–10:00)
    flip_guard_window_from_cfg({"flip_guard_enabled": True}) == ((565, 660), None))
chk("TC-VET-0356 on, 09:25 / 10:15 → (565, 615)",
    flip_guard_window_from_cfg({"flip_guard_enabled": True, "flip_guard_start": "09:25",
                                "flip_guard_end": "10:15"}) == ((565, 615), None))
for bad in (("10:00", "09:30"), ("09:30", "09:30"), ("9:3x", "10:00"), ("08:00", "09:00"), ("15:00", "16:00")):
    w, err = flip_guard_window_from_cfg({"flip_guard_enabled": True,
                                         "flip_guard_start": bad[0], "flip_guard_end": bad[1]})
    chk(f"TC-VET-0356 bad window {bad} → error, no window", w is None and bool(err), (w, err))

# ── runner, synthetic chop corpus ──────────────────────────────────────
DDL = """CREATE TABLE backtest_candles_1m(instrument_token INTEGER,ts INTEGER,underlying TEXT,
tradingsymbol TEXT,instrument_type TEXT,strike REAL,expiry TEXT,open REAL,high REAL,low REAL,
close REAL,volume INTEGER,oi INTEGER,PRIMARY KEY(instrument_token,ts));
CREATE INDEX i1 ON backtest_candles_1m(tradingsymbol,ts);
CREATE INDEX i2 ON backtest_candles_1m(underlying,expiry,ts);
CREATE INDEX i3 ON backtest_candles_1m(underlying,instrument_type,ts);"""
DAYS = [date(2026, 6, 1), date(2026, 6, 2), date(2026, 6, 3), date(2026, 6, 4), date(2026, 6, 5), date(2026, 6, 8)]
CHOP = {date(2026, 6, 4), date(2026, 6, 5), date(2026, 6, 8)}
EXPS = ("2026-06-09", "2026-06-16")


def spot(d, mi):
    if d in CHOP:
        return 24000 + 220 * math.sin(2 * math.pi * mi / 50.0)
    return 24000 + 400 * mi / 374.0


tmpdir = tempfile.mkdtemp(prefix="vet_flip_guard_")
DB = os.path.join(tmpdir, "chop.db")
c = sqlite3.connect(DB)
c.executescript(DDL)
rows, tok = [], {}


def T(s):
    tok.setdefault(s, 100000 + len(tok))
    return tok[s]


for d in DAYS:
    base = day_start(d)
    for mi in range(375):
        ts = base + (9 * 60 + 15 + mi) * 60
        sp = spot(d, mi)
        rows.append((T("SPOT"), ts, "NIFTY", "NIFTY_SPOT", "SPOT", 0.0, "", sp - 2, sp + 3, sp - 3, sp, 0, 0))
        for EXP in EXPS:
            dte = (date.fromisoformat(EXP) - d).days
            tag = EXP.replace("-", "")[2:]
            for k in range(23400, 24700, 50):
                if abs(k - sp) > 400:
                    continue
                for side in ("CE", "PE"):
                    intr = max(sp - k, 0) if side == "CE" else max(k - sp, 0)
                    px = round(intr + 15 + 6 * dte, 1)
                    sym = f"NIFTY{tag}{k}{side}"
                    rows.append((T(sym), ts, "NIFTY", sym, side, float(k), EXP, px, px + 1, px - 1, px, 100, 0))
c.executemany("INSERT INTO backtest_candles_1m VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)", rows)
c.commit()
c.close()


def go(**kw):
    return run_vet_backtest(db_path=DB, strategy_id="VET_V1", underlying="NIFTY",
                            date_from=date(2026, 6, 4), date_to=date(2026, 6, 8),
                            config_override=dict({"warmup_sessions": 3, "strike_selection": "atm",
                                                  "trend_len": 12, "entry_cutoff_time": "15:00"}, **kw))


def ist_min(ts):
    return ((int(ts) + IST) % 86400) // 60


base = go()
off = go(flip_guard_enabled=False, flip_guard_start="09:30", flip_guard_end="10:00")
bs, os_ = base["summary"], off["summary"]
chk("TC-VET-0357 guard off == no guard keys (same trades, same net)",
    bs["net_pnl"] == os_["net_pnl"] and bs["total_trades"] == os_["total_trades"]
    and [(t.entry_ts, t.exit_ts) for t in base["trades"]] == [(t.entry_ts, t.exit_ts) for t in off["trades"]],
    (bs["net_pnl"], os_["net_pnl"]))
chk("TC-VET-0357 guard off: no flip_guard keys in diag",
    not any(k.startswith("flip_guard") for k in os_["diag_vet"]))
chk("TC-VET-0357 guard off: echoed config identical to a run without the keys",
    base["config"] == off["config"], set(off["config"]) ^ set(base["config"]))
in_window_base = [t for t in base["trades"] if 570 + 4 <= ist_min(t.entry_ts) < 600 + 4]
chk("TC-VET-0357 (fixture) the chop corpus does flip inside 09:30–10:00 without the guard",
    len(in_window_base) > 0, len(in_window_base))

on = go(flip_guard_enabled=True, flip_guard_start="09:30", flip_guard_end="10:00")   # ── VET_FG_LIVE_20261209 ── explicit: the default is now 09:25–11:00
ons = on["summary"]
dg = ons["diag_vet"]
in_window_on = [t for t in on["trades"] if 570 + 4 <= ist_min(t.entry_ts) < 600 + 4]
chk("TC-VET-0358 guard on: no position is opened by a bar starting 09:30–09:55",
    not in_window_on, [(ist_min(t.entry_ts), t.tradingsymbol) for t in in_window_on])
chk("TC-VET-0358 guard on: diag counts the held flips and echoes the window",
    dg.get("flip_guard_held_edges", 0) > 0 and dg.get("flip_guard_window") == "09:30-10:00", dg)
chk("TC-VET-0358 guard on: the echoed config carries the keys",
    on["config"].get("flip_guard_enabled") is True and on["config"].get("flip_guard_start") == "09:30")

bad = go(flip_guard_enabled=True, flip_guard_start="10:00", flip_guard_end="09:30")
chk("TC-VET-0359 guard on with a bad window → run aborted with the reason",
    bad.get("aborted") is True and "flip guard" in str(bad.get("reason", "")).lower(), bad.get("reason"))

print("\n" + ("ALL TESTS PASSED" if FAIL == 0 else f"{FAIL} FAILURES"))
sys.exit(1 if FAIL else 0)
