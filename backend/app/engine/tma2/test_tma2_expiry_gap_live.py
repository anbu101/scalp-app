# backend/app/engine/tma2/test_tma2_expiry_gap_live.py
#
# ── TMA2_EXPIRY_GAP_20261227 ── (TD-388) Timberwolf's expiry-day gap rule G live: the default (OFF) and a
# saved switch, the manager's gate through its public API (signal → pending) over the testkit's
# Kite-shaped fake broker, and the signal engine's previous-close stamp (the backtest's helper over the
# same warm-up sessions).
# Run standalone:  python3 test_tma2_expiry_gap_live.py
from __future__ import annotations

import json
import os
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

os.environ["HOME"] = tempfile.mkdtemp(prefix="tma2_eg_live_")   # throw-away HOME (DEF-113)
sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from app.backtest.tma import tma_v2_engine as V2                  # noqa: E402
from app.config import strategy_loader as SL                     # noqa: E402
from app.engine.tma2 import tma2_trade_manager as TM             # noqa: E402
from app.engine.tma2.tma2_common import TMA2Repo                 # noqa: E402
from app.engine.tma2.tma2_live_signal_engine import TMA2LiveSignalEngine   # noqa: E402
from app.execution.execution_router import ExecutionRouter       # noqa: E402
from app.execution.testkit_fake_kite import FakeKite, isolate    # noqa: E402

FAILS = []
SELL, HEDGE = "NIFTY26OCT22400CE", "NIFTY26OCT23200CE"
CE_CHAIN = {SELL: 160.0, "NIFTY26OCT23000CE": 20.0, HEDGE: 4.5}
PE_SELL = "NIFTY26OCT22600PE"
PE_CHAIN = {PE_SELL: 150.0, "NIFTY26OCT21800PE": 4.0}
ON = {"enabled": True, "gap_pct": 0.25}
AUDIT = []


def check(name, cond, detail=""):
    print(f"[{'ok  ' if cond else 'MISS'}] {name}" + (f" — {detail}" if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


def ist(hh, mm):
    return int(datetime(2026, 10, 27, hh, mm, tzinfo=timezone.utc).timestamp()) - 19800


class Chain:
    def __init__(self, kite, expiry="2026-10-27"):
        self.k, self.expiry = kite, expiry

    def symbols(self, side):
        return [s for s in self.k.px if s.endswith(side)]

    def candle(self, sym, ts):
        p = self.k.px.get(sym)
        return None if p is None else {"ts": ts, "open": p, "high": p, "low": p, "close": p}

    def meta(self, sym):
        return {"token": hash(sym) % 100000, "strike": int(sym[10:15]), "expiry": self.expiry}

    def last_close_at_or_before(self, sym, ts, *a):
        return self.k.px.get(sym)


CFG = {}
_LOAD_UNCACHED = SL._load_strategy_config_ex_uncached


def t_defaults():
    isolate()
    d = Path(tempfile.mkdtemp(prefix="tma2_eg_defaults_"))
    path = d / "TMA_V2.json"
    orig = SL._get_strategy_path
    SL._get_strategy_path = lambda sid: path
    try:
        cfg, deg = _LOAD_UNCACHED("TMA_V2")
        check("TC-TMA2-0214 a new setup: the gap rule is OFF, at 0.25 % when switched on", not deg and cfg["expiry_gap"] == {**ON, "enabled": False}, cfg.get("expiry_gap"))
        rules = {"enabled": True, "weak_open_pct": 0.15, "xover_hold_pct": 20, "expiry_strike_step": 1}
        old = {"trade_execution_mode": "LIVE", "trend_rules": rules, "weekend_kicker": {"enabled": True, "premium_max": 120},
               "s1": {"main": {"premium_max": 200, "lots": 1, "sl_pct": 12, "tp_pct": 5, "sl_unit": "PCT", "tp_unit": "ABS"},
                      "hedge": {"premium_max": 3, "lots": 1}, "max_trades_per_day": 0}}
        path.write_text(json.dumps(old))
        c1, _ = _LOAD_UNCACHED("TMA_V2")
        check("TC-TMA2-0214b a file saved before it, trend rules on: OFF, its own lots and mode kept",
              c1["expiry_gap"]["enabled"] is False and c1["s1"]["main"]["lots"] == 1 and c1["trade_execution_mode"] == "LIVE", c1.get("expiry_gap"))
        check("TC-TMA2-0214c …and the file itself is not changed", "expiry_gap" not in json.loads(path.read_text()))
        path.write_text(json.dumps({**old, "trend_rules": {**rules, "enabled": False}}))
        c2, _ = _LOAD_UNCACHED("TMA_V2")
        o3 = {k: v for k, v in old.items() if k != "trend_rules"}
        path.write_text(json.dumps(o3))
        c3, _ = _LOAD_UNCACHED("TMA_V2")
        check("TC-TMA2-0214d a file saved before it with the trend rules off (or none): OFF",
              c2["expiry_gap"]["enabled"] is False and c3["expiry_gap"]["enabled"] is False, (c2.get("expiry_gap"), c3.get("expiry_gap")))
        path.write_text(json.dumps({**old, "trend_rules": {**rules, "enabled": False}, "expiry_gap": {"enabled": True, "gap_pct": 0.4}}))
        c4, _ = _LOAD_UNCACHED("TMA_V2")
        path.write_text(json.dumps({**old, "expiry_gap": {"enabled": False, "gap_pct": 0.25}}))
        c5, _ = _LOAD_UNCACHED("TMA_V2")
        check("TC-TMA2-0214e a saved switch is followed (on stays on with its own %, off stays off)",
              c4["expiry_gap"] == {"enabled": True, "gap_pct": 0.4} and c5["expiry_gap"]["enabled"] is False)
    finally:
        SL._get_strategy_path = orig


def setup(gap=ON, expiry="2026-10-27"):
    isolate()
    TM.record_alert = lambda code, msg="", **k: None
    TM.notify_critical = lambda d: None
    for fn in ("notify_trade_entry", "notify_tp_exit", "notify_sl_exit", "notify_manual_exit"):
        setattr(TM, fn, lambda d: None)
    AUDIT.clear()
    TM.write_audit_log = lambda m: AUDIT.append(str(m))
    CFG.clear()
    CFG.update({"s1": {"main": {"premium_max": 170, "lots": 1, "sl_pct": 30, "tp_pct": 5, "sl_unit": "PCT", "tp_unit": "ABS"},
                       "hedge": {"premium_max": 5, "lots": 1}, "max_trades_per_day": 0},
                "trade_mode": "INTRADAY", "trade_execution_mode": "PAPER", "exit_time": "15:25"})
    if gap is not None:
        CFG["expiry_gap"] = dict(gap)
    SL.load_strategy_config_ex = lambda sid: (CFG, False)
    kite = FakeKite({**CE_CHAIN, **PE_CHAIN})
    m = TM.TMA2TradeManager({}, TMA2Repo(db_path=tempfile.mktemp(suffix=".db")), executor=ExecutionRouter(kite))
    m._sleep, m._clock = kite.clock.sleep, kite.clock
    return m, kite, Chain(kite, expiry)


def sig(side="PE", day_open=24072.0, prev_close=24000.0, at=(9, 30)):
    s = {"ts": ist(*at), "side": side, "cond": "E1" if side == "PE" else "E2", "spot": 24050.0}
    if day_open is not None:
        s["day_open"] = day_open
    if prev_close is not None:
        s["prev_close"] = prev_close
    return s


def t_gate():
    m, k, ch = setup()
    m.on_signal(sig(day_open=24072.0), ch)
    check("TC-TMA2-0215 expiry day, open 0.30 % above the close: skipped, counted, logged",
          m.pending is None and m.diag.get("skipped_expiry_gap") == 1
          and any("skipped_expiry_gap" in a and "+0.30%" in a for a in AUDIT), (m.diag.get("skipped_expiry_gap"), AUDIT[-2:]))
    m, k, ch = setup()
    m.on_signal(sig("CE", day_open=23928.0), ch)
    check("TC-TMA2-0215b expiry day, open 0.30 % below: skipped (either way)", m.pending is None and m.diag.get("skipped_expiry_gap") == 1)
    m, k, ch = setup()
    m.on_signal(sig(day_open=24048.0), ch)
    check("TC-TMA2-0215c expiry day, open 0.20 % away: taken", m.pending is not None and not m.diag.get("skipped_expiry_gap"))
    m, k, ch = setup()
    m.on_signal(sig(day_open=24060.0), ch)
    check("TC-TMA2-0215d exactly 0.25 %: taken (more than the limit blocks)", m.pending is not None)
    m, k, ch = setup(expiry="2026-10-29")
    m.on_signal(sig(day_open=24240.0), ch)
    check("TC-TMA2-0216 not the expiry day: a 1 % gap is taken", m.pending is not None and not m.diag.get("skipped_expiry_gap"))
    for g, why in ((None, "no key"), ({"enabled": False, "gap_pct": 0.25}, "switched off")):
        m, k, ch = setup(gap=g)
        m.on_signal(sig(day_open=24240.0), ch)
        check(f"TC-TMA2-0216b rule {why}: taken", m.pending is not None)
    m, k, ch = setup()
    m.on_signal(sig(prev_close=None, day_open=24240.0), ch)
    check("TC-TMA2-0216c no previous close: taken, and the log says the check was skipped",
          m.pending is not None and any("[EXPIRY_GAP] check skipped" in a for a in AUDIT))
    m, k, ch = setup()
    m.on_signal(sig(day_open=None), ch)
    check("TC-TMA2-0216d no 09:15 open: taken", m.pending is not None)
    CFG["expiry_gap"] = {"enabled": True, "gap_pct": 0.5}
    m2, k2, ch2 = setup(gap={"enabled": True, "gap_pct": 0.5})
    m2.on_signal(sig(day_open=24072.0), ch2)
    check("TC-TMA2-0216e the % comes from Settings: 0.30 % passes a 0.5 % limit", m2.pending is not None)
    # an entry already pending (the position on its way) is never touched by a blocked signal
    m, k, ch = setup()
    m.on_signal(sig(day_open=24048.0), ch)
    pend = m.pending
    m.on_signal(sig(day_open=24240.0, at=(9, 35)), ch)
    check("TC-TMA2-0217 a blocked signal leaves the open / pending position as it was",
          pend is not None and m.pending is pend and m.diag.get("skipped_expiry_gap") == 1)


def session_candles(day_start, closes):
    t0 = day_start + (9 * 60 + 15) * 60
    return [{"ts": t0 + i * 60, "open": c, "high": c, "low": c, "close": c} for i, c in enumerate(closes)]


def t_engine_stamp():
    DAY = 1_764_000_000 - (1_764_000_000 % 86400)
    warm = [(session_candles(DAY - d * 86400, [25000.0] * 375), DAY - d * 86400) for d in range(5, 0, -1)]
    warm[-1] = (warm[-1][0][:-1] + [dict(warm[-1][0][-1], close=24990.0)], warm[-1][1])   # 15:29 close 24,990
    warm[-1][0].append({"ts": warm[-1][1] + 935 * 60, "open": 1.0, "high": 1.0, "low": 1.0, "close": 1.0})   # stray 15:35 row
    e = TMA2LiveSignalEngine(max_extension_pct=0.0, slope_gate=False)
    assert e.seed_warmup(warm)
    e.start_day(DAY, sess_start_min=9 * 60 + 15, sess_end_min=15 * 60)
    got = []
    for c in session_candles(DAY, [25000.0] * 60 + [25000.0 - 2 * i for i in range(1, 201)]):
        got.extend(e.on_spot_candle(c))
    want = V2.prev_close_of(warm, DAY)
    check("TC-TMA2-0218 every signal carries the previous close: the 15:29 close, the backtest helper's value",
          got and want == 24990.0 and all(s.get("prev_close") == want for s in got), (len(got), want, [s.get("prev_close") for s in got][:3]))
    warm2 = warm[:-1] + [(session_candles(warm[-1][1], [25000.0] * 200), warm[-1][1])]   # ends 12:34
    e2 = TMA2LiveSignalEngine(max_extension_pct=0.0, slope_gate=False)
    assert e2.seed_warmup(warm2)
    e2.start_day(DAY, sess_start_min=9 * 60 + 15, sess_end_min=15 * 60)
    got2 = []
    for c in session_candles(DAY, [25000.0] * 60 + [25000.0 - 2 * i for i in range(1, 201)]):
        got2.extend(e2.on_spot_candle(c))
    check("TC-TMA2-0218b a partial previous session: no close stamped (the rule then takes the signal)",
          got2 and all("prev_close" not in s for s in got2), len(got2))


if __name__ == "__main__":
    t_defaults()
    t_gate()
    t_engine_stamp()
    print(f"\n{len(FAILS)} failed" if FAILS else "\nall passed")
    sys.exit(1 if FAILS else 0)
