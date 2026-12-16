# backend/app/engine/vet/test_vet_fg_live_reload.py
#
# ── VET_FG_LIVE_20261209 ── the opening flip guard follows Settings
# mid-session (DEF-146), and its default is ON 09:25–11:00 (TD-178).
#
# Runs standalone:  python3 test_vet_fg_live_reload.py
#   TC-VET-0373  same keys again → no change, nothing replayed
#   TC-VET-0374  OFF → ON mid-session: from then on the engine == a restart with ON
#   TC-VET-0375  ON → OFF mid-session: from then on the engine == a restart with OFF
#   TC-VET-0376  an invalid window → guard OFF + error; a valid one afterwards applies
#   TC-VET-0377  a frozen engine stays frozen; the new window is recorded, not replayed
#   TC-VET-0378  sync_flip_guard: degraded / failed Settings reads never switch the guard
#   TC-VET-0379  defaults: ON 09:25–11:00 (live config, engine fallback); a saved
#                config keeps its own value, one without the keys gets the default
#   TC-VET-0380  Settings and the Backtest form open with the guard on 09:25–11:00

from __future__ import annotations

import json
import os
import random
import sys
import tempfile

os.environ["HOME"] = tempfile.mkdtemp(prefix="vet_fg_reload_home_")   # throw-away HOME (DEF-113)
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..')))

from app.backtest.engine.spot_resample import resample_spot  # noqa: E402
from app.backtest.vet.vet_v1_engine import (  # noqa: E402
    FLIP_GUARD_END_DEFAULT, FLIP_GUARD_START_DEFAULT, flip_guard_window_from_cfg, vet_states)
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


ON = {"trend_len": 12, "range_len": 0.618, "signal_tf": 5, "warmup_sessions": 10,
      "leg_action": "SELL", "flip_guard_enabled": True,
      "flip_guard_start": "09:25", "flip_guard_end": "11:00"}
OFF = dict(ON, flip_guard_enabled=False)
W_ON = (565, 660)


def bt_chain(sessions, window):
    bars = []
    for s in sessions:
        bars += resample_spot(s, 5, session_start_epoch(s[0]["ts"]))
    return {b.ts: st for b, st in zip(bars, vet_states(bars, trend_len=12, range_len=0.618,
                                                       flip_guard_window=window))}


def switch_run(cfg_from, cfg_to, window_to, switch_minute, seeds=range(10)):
    """Feed a day minute by minute, switch Settings at `switch_minute`, and compare
    every bar emitted after the switch with the backtest chain under the new window."""
    mismatch, after, frozen, held_after, replayed = [], 0, 0, 0, 0
    for seed in seeds:
        sessions, px = [], 24000.0
        for d in range(12):
            rows, px = make_session(d, px, 9100 + 100 * seed + d)
            sessions.append(rows)
        warmup = [r for s in sessions[:11] for r in s]
        today = sessions[11]
        bt = bt_chain(sessions, window_to)
        eng = VetLiveSignalEngine(cfg_from, warmup_1m=warmup)
        for i, r in enumerate(today):
            if i == switch_minute:
                ch = eng.set_flip_guard(cfg_to)
                replayed += int(bool(ch and ch["replayed"]))
                # the replayed last bar must already be the new chain's
                last = eng.latest_signal()
                if last and bt[last["bar_ts"]].condition != last["condition"]:
                    mismatch.append(("replay", seed, last["bar_ts"]))
            sig = eng.on_minute(r)
            if i < switch_minute or not sig:
                continue
            after += 1
            st = bt.get(sig["bar_ts"])
            if st is None or st.condition != sig["condition"] or st.guard_held != sig["guard_held"]:
                mismatch.append((seed, sig["bar_ts"], sig["condition"], st and st.condition))
            held_after += int(sig["guard_held"])
        frozen += int(eng.guard.frozen)
    return mismatch, after, frozen, held_after, replayed


# ── TC-VET-0373 ──
eng = VetLiveSignalEngine(ON, warmup_1m=[])
chk("TC-VET-0373 same keys → None", eng.set_flip_guard(dict(ON)) is None)
chk("TC-VET-0373 other keys changing alone → None", eng.set_flip_guard(dict(ON, trend_len=40, sl_pct=5)) is None)
chk("TC-VET-0373 OFF engine, OFF again (any times) → None",
    VetLiveSignalEngine(OFF, warmup_1m=[]).set_flip_guard(dict(OFF, flip_guard_start="10:00")) is None)

# ── TC-VET-0374 ── switched ON at 09:40 (minute 25), inside the window
mm, after, frozen, held, rep = switch_run(OFF, ON, W_ON, 25)
chk("TC-VET-0374 OFF → ON at 09:40: every later bar == the guarded backtest chain",
    after > 300 and not mm, (after, mm[:3]))
chk("TC-VET-0374 the engine never froze (prefix rebuilt by the replay)", frozen == 0, frozen)
chk("TC-VET-0374 replayed every time; held bars do occur after the switch", rep == 10 and held > 0, (rep, held))
e2 = VetLiveSignalEngine(OFF, warmup_1m=[])
ch = e2.set_flip_guard(ON)
chk("TC-VET-0374 change dict names old / new; status() shows the window",
    ch == {"old": None, "new": "09:25-11:00", "error": None, "replayed": False}
    and e2.status()["flip_guard"] == "09:25-11:00", (ch, e2.status()["flip_guard"]))

# ── TC-VET-0375 ── switched OFF at 10:10 (minute 55)
mm, after, frozen, held, rep = switch_run(ON, OFF, None, 55)
chk("TC-VET-0375 ON → OFF at 10:10: every later bar == the unguarded backtest chain",
    after > 300 and not mm, (after, mm[:3]))
chk("TC-VET-0375 never froze, no bar held after the switch", frozen == 0 and held == 0, (frozen, held))
mm, after, frozen, held, rep = switch_run(OFF, ON, W_ON, 200, seeds=range(4))
chk("TC-VET-0375 a switch after the window (12:35) is also clean", not mm and frozen == 0, mm[:3])

# ── TC-VET-0376 ──
e3 = VetLiveSignalEngine(ON, warmup_1m=[])
bad = e3.set_flip_guard(dict(ON, flip_guard_start="11:00", flip_guard_end="09:25"))
chk("TC-VET-0376 invalid window → guard OFF and the error is returned",
    bad["new"] is None and "flip guard" in (bad["error"] or "") and e3.flip_guard_window is None
    and e3.status()["flip_guard_error"], bad)
good = e3.set_flip_guard(ON)
chk("TC-VET-0376 a valid window afterwards applies and clears the error",
    good["new"] == "09:25-11:00" and good["error"] is None and e3.status()["flip_guard_error"] is None, good)

# ── TC-VET-0377 ──
sessions, px = [], 24000.0
for d in range(12):
    rows, px = make_session(d, px, 9900 + d)
    sessions.append(rows)
e4 = VetLiveSignalEngine(OFF, warmup_1m=[r for s in sessions[:11] for r in s])
for r in sessions[11][:60]:
    e4.on_minute(r)
e4.guard.frozen, e4.guard.reason = True, "test freeze"
n_before = len(e4.today_1m)
ch = e4.set_flip_guard(ON)
chk("TC-VET-0377 frozen: window recorded, not replayed, still frozen",
    ch["new"] == "09:25-11:00" and ch["replayed"] is False and e4.guard.frozen
    and e4.guard.reason == "test freeze" and len(e4.today_1m) == n_before, (ch, e4.guard.reason))

# ── TC-VET-0378 ── the selection loop's Settings re-read
from app.engine.vet import vet_selection_loop as L  # noqa: E402
e5 = VetLiveSignalEngine(OFF, warmup_1m=[])
chk("TC-VET-0378 degraded read (in-memory default) never switches the guard",
    L.sync_flip_guard(e5, lambda: (dict(ON), True)) is None and e5.flip_guard_window is None)


def _boom():
    raise OSError("disk gone")


chk("TC-VET-0378 a failing read → None, no exception, window unchanged",
    L.sync_flip_guard(e5, _boom) is None and e5.flip_guard_window is None)
chk("TC-VET-0378 a non-dict read is ignored", L.sync_flip_guard(e5, lambda: (None, False)) is None)
r = L.sync_flip_guard(e5, lambda: (dict(ON), False))
chk("TC-VET-0378 a good read applies the change", r and r["new"] == "09:25-11:00"
    and e5.flip_guard_window == W_ON, r)
chk("TC-VET-0378 and the same read again changes nothing", L.sync_flip_guard(e5, lambda: (dict(ON), False)) is None)

# ── TC-VET-0379 ── defaults
from app.config import strategy_loader as S  # noqa: E402
d = S.DEFAULT_STRATEGY_CONFIGS["VET_V1"]
chk("TC-VET-0379 live default: guard ON 09:25–11:00",
    (d["flip_guard_enabled"], d["flip_guard_start"], d["flip_guard_end"]) == (True, "09:25", "11:00"), d)
chk("TC-VET-0379 engine fallback for a blank start / end is 09:25 / 11:00",
    (FLIP_GUARD_START_DEFAULT, FLIP_GUARD_END_DEFAULT) == ("09:25", "11:00")
    and flip_guard_window_from_cfg({"flip_guard_enabled": True}) == (W_ON, None))
path = S._get_strategy_path("VET_V1")
chk("TC-VET-0379 (fixture) the config lives under the throw-away HOME",
    str(path).startswith(os.environ["HOME"]), str(path))
path.write_text(json.dumps({"trade_execution_mode": "LIVE", "flip_guard_enabled": False,
                            "flip_guard_start": "09:30", "flip_guard_end": "10:00"}), encoding="utf-8")
c, deg = S.load_strategy_config_ex("VET_V1")
chk("TC-VET-0379 a saved OFF keeps OFF (an update never switches it on)",
    not deg and c["flip_guard_enabled"] is False and c["flip_guard_start"] == "09:30", c.get("flip_guard_enabled"))
path.write_text(json.dumps({"trade_execution_mode": "PAPER", "trend_len": 36}), encoding="utf-8")
c, deg = S.load_strategy_config_ex("VET_V1")
chk("TC-VET-0379 a saved config without the keys gets ON 09:25–11:00",
    not deg and (c["flip_guard_enabled"], c["flip_guard_start"], c["flip_guard_end"]) == (True, "09:25", "11:00"), c)
path.unlink()

# ── TC-VET-0380 ── the two forms (source check; the sweep helper defaults run under node in test_vet_fg_sweep)
root = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..', '..'))
st = open(os.path.join(root, "frontend", "src", "pages", "Settings.jsx"), encoding="utf-8").read()
bt = open(os.path.join(root, "frontend", "src", "pages", "Backtest.jsx"), encoding="utf-8").read()
chk("TC-VET-0380 Settings VET defaults: on, 09:25, 11:00",
    'flip_guard_enabled: true,\n  flip_guard_start: "09:25",\n  flip_guard_end: "11:00",' in st
    and 'flip_guard_start ?? "09:25"' in st and 'flip_guard_end ?? "11:00"' in st)
chk("TC-VET-0380 Backtest form: on 09:25–11:00 unless the form saved another choice",
    'useState(vetSaved.flipGuard ?? true)' in bt and 'useState(vetSaved.flipStart ?? "09:25")' in bt
    and 'useState(vetSaved.flipEnd ?? "11:00")' in bt
    and 'String(vetFlipStart || "09:25")' in bt and 'String(vetFlipEnd || "11:00")' in bt)
chk("TC-VET-0380 no old 09:30 / 10:00 flip-guard default left in either form",
    'flip_guard_start ?? "09:30"' not in st and 'flipStart ?? "09:30"' not in bt
    and 'flipEnd ?? "10:00"' not in bt)

print("\n" + ("ALL TESTS PASSED" if F == 0 else f"{F} FAILURES"))
sys.exit(1 if F else 0)
