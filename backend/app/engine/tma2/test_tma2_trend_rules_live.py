# backend/app/engine/tma2/test_tma2_trend_rules_live.py
#
# ── TMA2_TREND_RULES_20261211 ── (TD-188) live Timberwolf trend rules through
# the manager's public API (signal → pending → fill → minute monitor), over
# the testkit's Kite-shaped fake broker: W weak-open put skip, E strikes
# further out on expiry day, XH hold past the crossover while in profit
# (Settings followed mid-session; entry value on a degraded read). Since
# TMA2_DEFAULTS_TR_20261211: the new default, and a saved config keeps its own.
# Run standalone:  python3 test_tma2_trend_rules_live.py
from __future__ import annotations

import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from app.config import strategy_loader as SL                     # noqa: E402
from app.engine.tma2 import tma2_trade_manager as TM             # noqa: E402
from app.engine.tma2.tma2_common import TMA2Repo                 # noqa: E402
from app.execution.execution_router import ExecutionRouter       # noqa: E402
from app.execution.testkit_fake_kite import FakeKite, isolate    # noqa: E402

FAILS = []
SELL, ONE_OUT, HEDGE = "NIFTY26OCT22400CE", "NIFTY26OCT22500CE", "NIFTY26OCT23200CE"
CE_CHAIN = {"NIFTY26OCT22300CE": 210.0, SELL: 160.0, ONE_OUT: 120.0,
            "NIFTY26OCT23000CE": 20.0, HEDGE: 4.5}
PE_SELL = "NIFTY26OCT22600PE"
PE_CHAIN = {PE_SELL: 150.0, "NIFTY26OCT21800PE": 4.0}
RULES = {"enabled": True, "weak_open_pct": 0.15, "xover_hold_pct": 20, "expiry_strike_step": 1}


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
_LOAD_UNCACHED = SL._load_strategy_config_ex_uncached   # setup() stubs the cached loader


# ── TMA2_DEFAULTS_TR_20261211 ── the Bible Ed 1 setup is the default; a saved
# config from before keeps its own values (rules OFF when it has no key)
def t_defaults():
    import json
    isolate()
    d = Path(tempfile.mkdtemp(prefix="tma2_defaults_"))
    path = d / "TMA_V2.json"
    orig_path = SL._get_strategy_path
    SL._get_strategy_path = lambda sid: path
    try:
        cfg, deg = _LOAD_UNCACHED("TMA_V2")
        tr, m = cfg["trend_rules"], cfg["s1"]["main"]
        check("TC-TMA2-0172 new setup: trend rules on (W 0.15 %, XH 20 %, E 1), TP ₹5, entry end 15:10, hedge ≤ ₹3",
              not deg and tr == RULES and m["tp_pct"] == 5 and m["tp_unit"] == "ABS"
              and cfg["session_end"] == "15:10" and cfg["s1"]["hedge"]["premium_max"] == 3, repr(cfg))
        cfg2, _ = _LOAD_UNCACHED("TMA_V2")
        check("TC-TMA2-0172b the seeded file reloads with the rules still on",
              path.exists() and cfg2["trend_rules"]["enabled"] is True)
        old = {"trade_execution_mode": "LIVE", "session_end": "15:00",
               "s1": {"main": {"premium_max": 200, "lots": 1, "sl_pct": 12, "tp_pct": 10,
                               "sl_unit": "PCT", "tp_unit": "ABS"},
                      "hedge": {"premium_max": 5, "lots": 1}, "max_trades_per_day": 0}}
        path.write_text(json.dumps(old))
        cfg3, _ = _LOAD_UNCACHED("TMA_V2")
        check("TC-TMA2-0173 a config saved before v12.0.61 (no trend_rules) keeps rules off and its own TP / end / hedge",
              cfg3["trend_rules"]["enabled"] is False and cfg3["s1"]["main"]["tp_pct"] == 10
              and cfg3["session_end"] == "15:00" and cfg3["s1"]["hedge"]["premium_max"] == 5
              and cfg3["trade_execution_mode"] == "LIVE", repr(cfg3))
        path.write_text(json.dumps({**old, "trend_rules": {**RULES, "enabled": False}}))
        cfg4, _ = _LOAD_UNCACHED("TMA_V2")
        path.write_text(json.dumps({**old, "trend_rules": dict(RULES)}))
        cfg5, _ = _LOAD_UNCACHED("TMA_V2")
        check("TC-TMA2-0174 a saved trend_rules switch is followed (off stays off, on stays on)",
              cfg4["trend_rules"]["enabled"] is False and cfg5["trend_rules"]["enabled"] is True)
    finally:
        SL._get_strategy_path = orig_path


def setup(rules=RULES, expiry="2026-10-27"):
    isolate()
    TM.record_alert = lambda code, msg="", **k: None
    TM.notify_critical = lambda d: None
    for fn in ("notify_trade_entry", "notify_tp_exit", "notify_sl_exit", "notify_manual_exit"):
        setattr(TM, fn, lambda d: None)
    TM.write_audit_log = lambda m: None
    CFG.clear()
    CFG.update({"s1": {"main": {"premium_max": 170, "lots": 1, "sl_pct": 30, "tp_pct": 5,
                                "sl_unit": "PCT", "tp_unit": "ABS"},
                       "hedge": {"premium_max": 5, "lots": 1}, "max_trades_per_day": 0},
                "trade_mode": "INTRADAY", "trade_execution_mode": "PAPER", "exit_time": "15:25",
                "trend_rules": dict(rules)})
    SL.load_strategy_config_ex = lambda sid: (CFG, False)
    kite = FakeKite({**CE_CHAIN, **PE_CHAIN})
    m = TM.TMA2TradeManager({}, TMA2Repo(db_path=tempfile.mktemp(suffix=".db")),
                            executor=ExecutionRouter(kite))
    m._sleep, m._clock = kite.clock.sleep, kite.clock
    return m, kite, Chain(kite, expiry)


def sig(side, spot, day_open=24000.0, at=(9, 30)):
    s = {"ts": ist(*at), "side": side, "cond": "E2" if side == "CE" else "E1", "spot": spot}
    if day_open is not None:
        s["day_open"] = day_open
    return s


# ── W ─────────────────────────────────────────────────────────────────
def t_weak_open():
    m, k, ch = setup(expiry="2026-10-29")
    m.on_signal(sig("CE", 23953.0), ch)
    check("TC-TMA2-0160 W: bullish signal 0.2 % under the 09:15 open is skipped",
          m.pending is None and m.diag.get("skipped_weak_open") == 1, str(m.diag.get("skipped_weak_open")))
    m, k, ch = setup(expiry="2026-10-29")   # not expiry day: E keeps the cap pick
    m.on_signal(sig("CE", 23980.0), ch)
    check("TC-TMA2-0161 W: 0.08 % under the open is taken (sells PE)",
          m.pending is not None and m.pending["sell_symbol"] == PE_SELL)
    m, k, ch = setup()
    m.on_signal(sig("PE", 23000.0), ch)
    check("TC-TMA2-0162 W: a bearish signal is never skipped", m.pending is not None)
    m, k, ch = setup()
    m.on_signal(sig("CE", 23000.0, day_open=None), ch)
    check("TC-TMA2-0163 W: no 09:15 open on the signal → taken", m.pending is not None)
    m, k, ch = setup(rules=dict(RULES, enabled=False))
    m.on_signal(sig("CE", 23000.0), ch)
    check("TC-TMA2-0164 W: rules off → taken", m.pending is not None)


# ── E ─────────────────────────────────────────────────────────────────
def t_expiry_step():
    m, k, ch = setup()
    m.on_signal(sig("PE", 24100.0), ch)
    check("TC-TMA2-0165 E: expiry day sells one strike further out (₹120, not ₹160)",
          m.pending and m.pending["sell_symbol"] == ONE_OUT and m.diag.get("expiry_step_picks") == 1,
          str(m.pending and m.pending["sell_symbol"]))
    m, k, ch = setup(expiry="2026-10-29")
    m.on_signal(sig("PE", 24100.0), ch)
    check("TC-TMA2-0166 E: not expiry day → the cap pick", m.pending and m.pending["sell_symbol"] == SELL)
    m, k, ch = setup()
    m.on_signal(sig("CE", 23980.0), ch)                    # PE chain: ₹150, then only the ₹4 hedge
    check("TC-TMA2-0166c E: never steps the sold leg down to hedge prices",
          m.pending and m.pending["sell_symbol"] == PE_SELL, str(m.pending and m.pending["sell_symbol"]))
    m, k, ch = setup(rules=dict(RULES, enabled=False))
    m.on_signal(sig("PE", 24100.0), ch)
    check("TC-TMA2-0166b E: rules off → the cap pick on expiry day too",
          m.pending and m.pending["sell_symbol"] == SELL)


# ── XH ────────────────────────────────────────────────────────────────
def entered(rules=RULES):
    m, k, ch = setup(rules=rules, expiry="2026-10-29")
    s = sig("PE", 24100.0)
    m.on_signal(s, ch)
    m.on_minute(s["ts"], None, ch)
    return m, k, ch, s["ts"]


def xfn_for(xs, seen):
    def f(side, after):
        seen.append(after)
        return next((x for x in xs if x > after), None)
    return f


def t_xover_hold():
    m, k, ch, t0 = entered()
    check("XH setup: PAPER group open at ₹160", m.group is not None and m.group["sell"]["entry"] == 160.0)
    xs, seen = [t0 + 300, t0 + 600], []
    k.px[SELL] = 120.0                                      # 25 % in profit
    m.on_minute(t0 + 300, None, ch, xover_fn=xfn_for(xs, seen))
    check("TC-TMA2-0167 XH: crossover at 25 % profit is held",
          m.group is not None and m.group.get("xh_after") == t0 + 300 and m.diag.get("xover_holds") == 1)
    m.on_minute(t0 + 360, None, ch, xover_fn=xfn_for(xs, seen))
    check("TC-TMA2-0167b XH: the next minute watches the NEXT crossover bar",
          m.group is not None and seen[-1] == t0 + 300, str(seen[-3:]))
    k.px[SELL] = 140.0                                      # 12.5 % — under the hold
    m.on_minute(t0 + 600, None, ch, xover_fn=xfn_for(xs, seen))
    check("TC-TMA2-0167c XH: exits at the next crossover once under 20 %", m.group is None)

    m, k, ch, t0 = entered()
    k.px[SELL] = 140.0
    m.on_minute(t0 + 300, None, ch, xover_fn=xfn_for([t0 + 300], []))
    check("TC-TMA2-0168 XH: 12.5 % in profit exits at the crossover", m.group is None)

    m, k, ch, t0 = entered(rules=dict(RULES, enabled=False))
    k.px[SELL] = 120.0
    m.on_minute(t0 + 300, None, ch, xover_fn=xfn_for([t0 + 300], []))
    check("TC-TMA2-0169 XH: rules off → exits at the crossover", m.group is None)

    m, k, ch, t0 = entered()
    k.px[SELL] = 120.0
    CFG["trend_rules"] = dict(RULES, xover_hold_pct=0)      # Settings changed mid-session
    m.on_minute(t0 + 300, None, ch, xover_fn=xfn_for([t0 + 300], []))
    check("TC-TMA2-0170 XH follows Settings mid-session (hold 0 → exits)", m.group is None)

    m, k, ch, t0 = entered()
    k.px[SELL] = 120.0
    SL.load_strategy_config_ex = lambda sid: (None, True)   # degraded read
    m.on_minute(t0 + 300, None, ch, xover_fn=xfn_for([t0 + 300], []))
    check("TC-TMA2-0171 XH: degraded config read uses the value stamped at entry (held)",
          m.group is not None and m.group.get("xh_after") == t0 + 300)


if __name__ == "__main__":
    t_defaults()
    t_weak_open()
    t_expiry_step()
    t_xover_hold()
    print(f"\n{len(FAILS)} failed" if FAILS else "\nall passed")
    sys.exit(1 if FAILS else 0)
