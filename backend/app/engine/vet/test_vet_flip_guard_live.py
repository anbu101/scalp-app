# backend/app/engine/vet/test_vet_flip_guard_live.py
#
# ── VET_FLIP_GUARD_20261207 ── live parity for the opening flip guard (TD-163).
# The live engine feeds 1m candles one at a time and re-runs vet_states at
# every completed bar; with the guard on, every emitted condition must equal
# the backtest's guarded chain for that bar (same window, whole day at once).
#
# Runs standalone:  python3 test_vet_flip_guard_live.py
#   TC-VET-0360  live == backtest, guard on, over many random sessions
#   TC-VET-0361  no new side is ever emitted on a bar starting 09:30–09:55
#   TC-VET-0362  status() reports the window; a bad window → guard off + error

from __future__ import annotations

import os
import random
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..')))

from app.backtest.engine.spot_resample import resample_spot  # noqa: E402
from app.backtest.vet.vet_v1_engine import vet_states  # noqa: E402
from app.engine.vet.vet_live_signal_engine import (  # noqa: E402
    IST_OFFSET, VetLiveSignalEngine, session_start_epoch)

F = 0


def chk(name, cond, detail=""):
    global F
    print(("  PASS  " if cond else "  FAIL  ") + name + ("" if cond else f"  {detail}"))
    F += 0 if cond else 1


def make_session(day_index, px, seed):
    rnd = random.Random(seed)
    base = 1780000000 // 86400 * 86400 - IST_OFFSET + day_index * 86400
    start = base + (9 * 60 + 15) * 60
    rows = []
    for i in range(375):
        o = px
        c = px + rnd.gauss(0, 9)
        rows.append({"ts": start + i * 60, "open": o, "high": max(o, c) + abs(rnd.gauss(0, 3)),
                     "low": min(o, c) - abs(rnd.gauss(0, 3)), "close": c})
        px = c
    return rows, px


W = (570, 600)
CFG = {"trend_len": 12, "range_len": 0.618, "signal_tf": 5, "warmup_sessions": 10,
       "leg_action": "SELL", "flip_guard_enabled": True,
       "flip_guard_start": "09:30", "flip_guard_end": "10:00"}


def bar_min(ts):
    return ((int(ts) + IST_OFFSET) % 86400) // 60


mismatch, emitted_n, held_n, new_side_in_window = [], 0, 0, []
for seed in range(12):
    sessions, px = [], 24000.0
    for d in range(12):
        rows, px = make_session(d, px, 7000 + 100 * seed + d)
        sessions.append(rows)
    warmup = [r for s in sessions[:11] for r in s]
    today = sessions[11]
    bt_bars = []
    for s in sessions:
        bt_bars += resample_spot(s, 5, session_start_epoch(s[0]["ts"]))
    bt = {b.ts: st for b, st in zip(bt_bars, vet_states(bt_bars, trend_len=12, range_len=0.618,
                                                         flip_guard_window=W))}
    eng = VetLiveSignalEngine(CFG, warmup_1m=warmup)
    prev = None
    for r in today:
        sig = eng.on_minute(r)
        if not sig:
            continue
        emitted_n += 1
        st = bt.get(sig["bar_ts"])
        if (st is None or st.condition != sig["condition"] or st.raw_condition != sig["raw_condition"]
                or st.guard_held != sig["guard_held"]):
            mismatch.append((seed, sig["bar_ts"], sig["condition"], st and st.condition))
        held_n += int(sig["guard_held"])
        if (prev is not None and sig["condition"] not in (0, prev)
                and W[0] <= bar_min(sig["bar_ts"]) < W[1]):
            new_side_in_window.append((seed, bar_min(sig["bar_ts"])))
        prev = sig["condition"]

chk("TC-VET-0360 live (minute by minute) == backtest guarded chain on every emitted bar",
    emitted_n > 500 and not mismatch, (emitted_n, mismatch[:3]))
chk("TC-VET-0360 (fixture) the random sessions do have held bars", held_n > 0, held_n)
chk("TC-VET-0361 no new side is emitted on a bar starting 09:30–09:55",
    not new_side_in_window, new_side_in_window[:5])

eng = VetLiveSignalEngine(CFG, warmup_1m=[])
st = eng.status()
chk("TC-VET-0362 status() names the window", st["flip_guard"] == "09:30-10:00" and st["flip_guard_error"] is None, st)
bad = VetLiveSignalEngine(dict(CFG, flip_guard_start="10:00", flip_guard_end="09:30"), warmup_1m=[])
bs = bad.status()
chk("TC-VET-0362 bad window → guard off and the error is reported",
    bad.flip_guard_window is None and bs["flip_guard"] is None and "flip guard" in (bs["flip_guard_error"] or ""), bs)
off = VetLiveSignalEngine(dict(CFG, flip_guard_enabled=False), warmup_1m=[])
chk("TC-VET-0362 guard off → no window, no error",
    off.flip_guard_window is None and off.status()["flip_guard_error"] is None)

# ── TC-VET-0363 ── the parity replay hands the live keys to the runner unchanged
from datetime import date  # noqa: E402
from app.parity.parity_core import to_runner_config  # noqa: E402
rc, _notes = to_runner_config("VET_V1", dict(CFG, quantity={"lots": 10}), date(2026, 12, 7))
chk("TC-VET-0363 parity replay config carries flip_guard_enabled / start / end",
    rc.get("flip_guard_enabled") is True and rc.get("flip_guard_start") == "09:30"
    and rc.get("flip_guard_end") == "10:00", {k: v for k, v in rc.items() if "flip" in k})

print("\n" + ("ALL TESTS PASSED" if F == 0 else f"{F} FAILURES"))
sys.exit(1 if F else 0)
