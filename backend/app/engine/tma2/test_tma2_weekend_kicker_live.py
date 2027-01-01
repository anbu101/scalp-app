# backend/app/engine/tma2/test_tma2_weekend_kicker_live.py
#
# ── TMA2_WEEKEND_KICKER_20261214 ── (TD-216) Timberwolf's weekend kicker live,
# through the manager's public API (signal → fill → minute by minute) over the
# testkit's Kite-shaped fake broker: staged on the Friday 15:15 candle, bought
# on the 15:16 candle, sold on the next session's 09:20 candle; when it is NOT
# bought; LIVE orders, a refused buy, a sell that does not fill; restart
# adoption; KILL; and the default (on in a new setup, off beside trend rules
# that are off).
# Run standalone:  python3 test_tma2_weekend_kicker_live.py
from __future__ import annotations

import json
import sqlite3
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from app.config import strategy_loader as SL                     # noqa: E402
from app.engine.tma2 import tma2_trade_manager as TM             # noqa: E402
from app.engine.tma2.tma2_common import TMA2Repo                 # noqa: E402
from app.execution import broker_truth as BT                     # noqa: E402
from app.execution.execution_router import ExecutionRouter       # noqa: E402
from app.execution.testkit_fake_kite import FakeKite, isolate    # noqa: E402

FAILS = []
SELL, HEDGE = "NIFTY26NOV22400CE", "NIFTY26NOV23200CE"
CE_CHAIN = {"NIFTY26NOV22300CE": 210.0, SELL: 160.0, "NIFTY26NOV23000CE": 20.0, HEDGE: 4.5}
KICK, KICK_LOW = "NIFTY26NOV22000PE", "NIFTY26NOV21900PE"
PE_CHAIN = {"NIFTY26NOV22600PE": 150.0, KICK: 110.0, KICK_LOW: 90.0, "NIFTY26NOV21800PE": 4.0}
WK = {"enabled": True, "premium_max": 120, "buy_time": "15:16", "sell_time": "09:20"}
THU, FRI, MON = (10, 29), (10, 30), (11, 2)          # 2026: Thu 29 Oct, Fri 30 Oct, Mon 2 Nov
EXPIRY = "2026-11-03"
ALERTS = []


def check(name, cond, detail=""):
    print(f"[{'ok  ' if cond else 'MISS'}] {name}" + (f" — {detail}" if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


def ist(day, hh, mm):
    return int(datetime(2026, day[0], day[1], hh, mm, tzinfo=timezone.utc).timestamp()) - 19800


class Chain:
    def __init__(self, kite, expiry=EXPIRY):
        self.k, self.expiry, self.gone = kite, expiry, set()

    def symbols(self, side):
        return [s for s in self.k.px if s.endswith(side)]

    def candle(self, sym, ts):
        p = None if sym in self.gone else self.k.px.get(sym)
        return None if p is None else {"ts": ts, "open": p, "high": p, "low": p, "close": p}

    def meta(self, sym):
        return {"token": hash(sym) % 100000, "strike": int(sym[10:15]), "expiry": self.expiry}

    def last_close_at_or_before(self, sym, ts, *a):
        return None if sym in self.gone else self.k.px.get(sym)


CFG = {}
_LOAD_UNCACHED = SL._load_strategy_config_ex_uncached   # setup() stubs the cached loader


def setup(mode="PAPER", wk=WK, trade_mode="POSITIONAL", repo=None):
    isolate()
    ALERTS.clear()
    TM.record_alert = lambda code, msg="", **k: ALERTS.append((code, msg))
    TM.notify_critical = lambda d: ALERTS.append(("CRIT", d.get("message")))
    for fn in ("notify_trade_entry", "notify_tp_exit", "notify_sl_exit", "notify_manual_exit"):
        setattr(TM, fn, lambda d: None)
    TM.write_audit_log = lambda m: None
    BT.LEDGER.clear()
    CFG.clear()
    CFG.update({"s1": {"main": {"premium_max": 170, "lots": 1, "sl_pct": 30, "tp_pct": 5,
                                "sl_unit": "PCT", "tp_unit": "ABS"},
                       "hedge": {"premium_max": 5, "lots": 1}, "max_trades_per_day": 0},
                "trade_mode": trade_mode, "trade_execution_mode": mode, "exit_time": "15:15",
                "session_end": "15:10", "margin_guard": False,
                "trend_rules": {"enabled": False}})
    if wk is not None:
        CFG["weekend_kicker"] = dict(wk)
    SL.load_strategy_config_ex = lambda sid: (CFG if sid == "TMA_V2" else {}, False)   # the others are OFF
    kite = FakeKite({**CE_CHAIN, **PE_CHAIN})
    m = TM.TMA2TradeManager({}, repo or TMA2Repo(db_path=tempfile.mktemp(suffix=".db")),
                            executor=ExecutionRouter(kite))
    m._sleep, m._clock = kite.clock.sleep, kite.clock
    return m, kite, Chain(kite)


def enter(m, ch, day=FRI, at=(14, 0)):
    """A bearish signal: sells the CE (₹160) + its hedge; the kicker side is PE."""
    t = ist(day, *at)
    m.on_signal({"ts": t, "side": "PE", "cond": "E1", "spot": 24100.0, "day_open": 24000.0}, ch)
    m.on_minute(t, None, ch)
    return t


def rows(m, where="1=1"):
    with sqlite3.connect(m.repo.db_path) as c:
        c.row_factory = sqlite3.Row
        return [dict(r) for r in c.execute(f"SELECT * FROM tma2_trades WHERE {where} ORDER BY id")]


def to_buy(m, ch, day=FRI):
    m.on_minute(ist(day, 15, 15), None, ch)
    m.on_minute(ist(day, 15, 16), None, ch)


# ── PAPER: stage 15:15, buy 15:16, sell Monday 09:20 ───────────────────
def t_paper_flow():
    m, k, ch = setup()
    enter(m, ch)
    check("setup: PAPER spread open at ₹160 (sold CE)", m.group is not None and m.group["sell"]["symbol"] == SELL)
    m.on_minute(ist(FRI, 15, 14), None, ch)
    check("TC-TMA2-0182 nothing is staged before the 15:15 candle", m.kick_pending is None and m.kick is None)
    m.on_minute(ist(FRI, 15, 15), None, ch)
    p = m.kick_pending
    check("TC-TMA2-0182b 15:15 candle: the other side's highest option ≤ ₹120 is staged (PE ₹110, not ₹150 / ₹90)",
          p is not None and p["symbol"] == KICK and p["side"] == "PE" and p["qty"] == 65 and m.kick is None, repr(p))
    k.px[KICK] = 112.0
    m.on_minute(ist(FRI, 15, 16), None, ch)
    kk = m.kick
    r = rows(m, "condition='WK'")
    check("TC-TMA2-0183 15:16 candle: bought at that candle's close, same quantity as the sold leg",
          kk is not None and kk["symbol"] == KICK and kk["entry"] == 112.0 and kk["qty"] == 65
          and m.kick_pending is None, repr(kk))
    check("TC-TMA2-0183b its own row: BUY, condition WK, PAPER, own group id, the spread's expiry, no stop / target",
          len(r) == 1 and r[0]["direction"] == "BUY" and r[0]["mode"] == "PAPER" and r[0]["status"] == "OPEN"
          and r[0]["group_id"].startswith("TMAK-") and r[0]["group_id"] != m.group["group_id"]
          and r[0]["expiry"] == EXPIRY and r[0]["sl"] is None and r[0]["tp"] is None
          and r[0]["entry_ts"] == ist(FRI, 15, 16), repr(r))
    check("TC-TMA2-0183c the spread is untouched", m.group is not None and len(rows(m, "status='OPEN'")) == 3)
    m.on_minute(ist(FRI, 15, 20), None, ch)
    m.on_minute(ist(MON, 9, 15), None, ch)
    m.on_minute(ist(MON, 9, 19), None, ch)
    check("TC-TMA2-0184 held over the weekend and through Monday 09:19", m.kick is not None)
    k.px[KICK] = 140.0
    m.on_minute(ist(MON, 9, 20), None, ch)
    r = rows(m, "condition='WK'")[0]
    check("TC-TMA2-0184b Monday 09:20 candle: sold at its close, reason KICK_TIME, P&L booked",
          m.kick is None and r["status"] == "CLOSED" and r["exit_price"] == 140.0 and r["exit_reason"] == "KICK_TIME"
          and r["exit_ts"] == ist(MON, 9, 20) and abs(r["pnl"] - (140.0 - 112.0) * 65) < 0.01 and r["net_pnl"] < r["pnl"],
          repr(r))
    check("TC-TMA2-0184c the spread is still open — the kicker's sale does not close it",
          m.group is not None and len(rows(m, "status='OPEN'")) == 2)
    m.on_minute(ist(MON, 9, 21), None, ch)
    check("TC-TMA2-0184d sold once", len(rows(m, "condition='WK'")) == 1 and m.kick is None)


def t_spread_exit_does_not_take_kicker():
    m, k, ch = setup()
    enter(m, ch)
    m.on_minute(ist(FRI, 15, 15), None, ch)
    k.px[SELL] = 230.0                                   # the stop (30 %) fires on the 15:16 candle
    m.on_minute(ist(FRI, 15, 16), None, ch)
    check("TC-TMA2-0185 spread stops out on the 15:16 candle: the staged kicker is still bought (as the backtest)",
          m.group is None and m.kick is not None and m.kick["symbol"] == KICK)
    m.on_minute(ist(MON, 9, 20), None, ch)
    check("TC-TMA2-0185b …and is sold on Monday 09:20 with no spread open", m.kick is None
          and rows(m, "condition='WK'")[0]["status"] == "CLOSED")


# ── when it is NOT bought ─────────────────────────────────────────────
def _none(name, **kw):
    day = kw.pop("day", FRI)
    pre = kw.pop("pre", None)
    m, k, ch = setup(**kw)
    enter(m, ch, day=day)
    if pre:
        pre(m, k, ch)
    to_buy(m, ch, day=day)
    check(name, m.kick is None and m.kick_pending is None and not rows(m, "condition='WK'"), repr(m.kick))
    return m


def t_not_bought():
    _none("TC-TMA2-0186 Thursday: no kicker", day=THU)
    _none("TC-TMA2-0186b switched off: no kicker", wk=dict(WK, enabled=False))
    _none("TC-TMA2-0186c no weekend_kicker key in the config: no kicker", wk=None)
    m = _none("TC-TMA2-0187 the spread is at a loss before 15:15 (₹165 > entry ₹160): no kicker",
              pre=lambda m, k, ch: k.px.__setitem__(SELL, 165.0))
    check("TC-TMA2-0187b …and it is counted", m.diag.get("kick_skipped_loss") == 1, str(m.diag))
    m = _none("TC-TMA2-0188 nothing on the other side at or under the cap (cap ₹3): no kicker", wk=dict(WK, premium_max=3))
    check("TC-TMA2-0188b …and it is counted", m.diag.get("kick_no_strike") == 1, str(m.diag))
    _none("TC-TMA2-0189 mode switched to OFF before 15:15: no new entry, no kicker",
          pre=lambda m, k, ch: CFG.__setitem__("trade_execution_mode", "OFF"))
    _none("TC-TMA2-0189b intraday: the spread closes at 15:15, no kicker", trade_mode="INTRADAY")
    _none("TC-TMA2-0189c a cap that cannot be used (0) leaves it off", wk=dict(WK, premium_max=0))

    m, k, ch = setup()
    enter(m, ch, day=THU)                                 # carried into Friday
    m.on_minute(ist(FRI, 9, 16), None, ch)
    to_buy(m, ch)
    check("TC-TMA2-0190 a spread carried in from Thursday gets no kicker on Friday",
          m.group is not None and m.kick is None and m.kick_pending is None)

    m, k, ch = setup()
    enter(m, ch)
    m.on_minute(ist(FRI, 15, 15), None, ch)
    ch.gone.add(KICK)                                     # no 15:16 candle for the staged contract
    m.on_minute(ist(FRI, 15, 16), None, ch)
    check("TC-TMA2-0190b no fill candle at 15:16: not bought (as the backtest)",
          m.kick is None and m.kick_pending is None and m.diag.get("kick_nofill") == 1)

    m, k, ch = setup()
    SL.load_strategy_config_ex = lambda sid: (CFG if sid == "TMA_V2" else {}, False)   # the others are OFF
    enter(m, ch)
    SL.load_strategy_config_ex = lambda sid: (None, True)  # degraded read at 15:15
    to_buy(m, ch)
    check("TC-TMA2-0190c a degraded config read at 15:15: nothing new is bought", m.kick is None and m.kick_pending is None)


# ── LIVE ──────────────────────────────────────────────────────────────
def t_live_flow():
    m, k, ch = setup(mode="LIVE")
    enter(m, ch)
    check("setup: LIVE spread open (short CE, long hedge)",
          m.group is not None and m.group["mode"] == "LIVE" and k.net.get(SELL) == -65 and k.net.get(HEDGE) == 65)
    to_buy(m, ch)
    kk = m.kick
    check("TC-TMA2-0191 LIVE: one real BUY order, the fill tracked, a LIVE row",
          kk is not None and kk["mode"] == "LIVE" and k.net.get(KICK) == 65 and kk["order_id"]
          and k.kinds(KICK) == [("BUY", KICK)] and rows(m, "condition='WK'")[0]["mode"] == "LIVE", repr(kk))
    check("TC-TMA2-0191b the ledger shows the kicker's long beside the spread",
          m._ledger_view() == {KICK: 65, SELL: -65, HEDGE: 65}, repr(m._ledger_view()))
    m.on_minute(ist(MON, 9, 19), None, ch)
    k.px[KICK] = 131.0
    m.on_minute(ist(MON, 9, 20), None, ch)
    r = rows(m, "condition='WK'")[0]
    check("TC-TMA2-0192 LIVE: Monday 09:20 one SELL order, flat at the broker, booked at the broker fill",
          m.kick is None and k.net.get(KICK) == 0 and k.kinds(KICK) == [("BUY", KICK), ("SELL", KICK)]
          and r["status"] == "CLOSED" and r["exit_reason"] == "KICK_TIME" and r["exit_price"] == 131.0, repr(r))
    check("TC-TMA2-0192b the spread's legs are untouched by the kicker's sale",
          m.group is not None and k.net.get(SELL) == -65 and k.net.get(HEDGE) == 65)


def t_live_buy_refused():
    m, k, ch = setup(mode="LIVE")
    enter(m, ch)
    m.on_minute(ist(FRI, 15, 15), None, ch)
    k.reject[KICK] = "Insufficient funds"
    m.on_minute(ist(FRI, 15, 16), None, ch)
    check("TC-TMA2-0193 LIVE: a refused buy leaves nothing open, no row, and says so",
          m.kick is None and not k.net.get(KICK) and not rows(m, "condition='WK'")
          and any(c == "TMA2_KICKER_FAIL" for c, _ in ALERTS), repr(ALERTS))
    check("TC-TMA2-0193b …and the spread is unaffected", m.group is not None and k.net.get(SELL) == -65)
    m, k, ch = setup(mode="LIVE")
    enter(m, ch)
    m.on_minute(ist(FRI, 15, 15), None, ch)
    k.place_raises[KICK] = "relay down"
    m.on_minute(ist(FRI, 15, 16), None, ch)
    check("TC-TMA2-0193c LIVE: a buy the broker call throws on is not tracked and never reaches the spread's minute",
          m.kick is None and m.group is not None and not rows(m, "condition='WK'"))


def t_live_sell_stuck():
    m, k, ch = setup(mode="LIVE")
    enter(m, ch)
    to_buy(m, ch)
    k.reject[KICK] = "RMS: blocked"
    m.on_minute(ist(MON, 9, 20), None, ch)
    check("TC-TMA2-0194 LIVE: a sell that does not fill books nothing, keeps the long, pages once",
          m.kick is not None and k.net.get(KICK) == 65 and rows(m, "condition='WK'")[0]["status"] == "OPEN"
          and sum(1 for c, _ in ALERTS if c == "TMA2_KICKER_STUCK") == 1, repr(ALERTS))
    k.reject.pop(KICK)
    m.on_minute(ist(MON, 9, 21), None, ch)
    r = rows(m, "condition='WK'")[0]
    check("TC-TMA2-0194b …retried the next minute and sold",
          m.kick is None and k.net.get(KICK) == 0 and r["status"] == "CLOSED" and r["exit_ts"] == ist(MON, 9, 21), repr(r))


def t_live_already_flat():
    m, k, ch = setup(mode="LIVE")
    enter(m, ch)
    to_buy(m, ch)
    k.place_market_sell(KICK, 65)                         # sold by hand in Kite before 09:20
    n = len(k.orders)
    m.on_minute(ist(MON, 9, 20), None, ch)
    check("TC-TMA2-0195 LIVE: already sold by hand — no second sell, the row is closed",
          m.kick is None and len(k.orders) == n and k.net.get(KICK) == 0
          and rows(m, "condition='WK'")[0]["status"] == "CLOSED")


def t_same_contract_block():
    m, k, ch = setup(mode="LIVE")
    m.kick = {"group_id": "TMAK-X", "mode": "LIVE", "symbol": SELL, "qty": 65, "entry": 100.0,
              "entry_ts": ist(FRI, 15, 16), "entry_day": TM.ist_day_start(ist(FRI, 15, 16)),
              "side": "CE", "db_id": None, "exit_state": {"working": {}}, "sell_min": 15 * 60 + 29}
    t = ist(MON, 9, 25)
    m.on_signal({"ts": t, "side": "PE", "cond": "E1", "spot": 24100.0, "day_open": 24000.0}, ch)
    m._complete_pending(ch)
    check("TC-TMA2-0196 LIVE: a signal that would sell the contract a stuck kicker still holds is dropped and alerted",
          m.group is None and not k.orders and any(c == "TMA2_KICKER_BLOCK" for c, _ in ALERTS), repr(ALERTS))


# ── restart, KILL ─────────────────────────────────────────────────────
def t_adopt_and_kill():
    m, k, ch = setup()
    enter(m, ch)
    to_buy(m, ch)
    repo = m.repo
    m2, k2, ch2 = setup(repo=repo)
    m2.adopt_rows(repo.open_legs())
    check("TC-TMA2-0197 restart: the kicker's row is held again and the spread is adopted beside it",
          m2.kick is not None and m2.kick["symbol"] == KICK and m2.kick["qty"] == 65
          and m2.group is not None and m2.group["sell"]["symbol"] == SELL, repr(m2.kick))
    k2.px[KICK] = 95.0
    m2.on_minute(ist(MON, 9, 20), None, ch2)
    r = rows(m2, "condition='WK'")[0]
    check("TC-TMA2-0197b …and sold on Monday 09:20 after the restart",
          m2.kick is None and r["status"] == "CLOSED" and r["exit_price"] == 95.0 and r["pnl"] < 0, repr(r))

    m3, k3, ch3 = setup(repo=TMA2Repo(db_path=tempfile.mktemp(suffix=".db")))
    enter(m3, ch3)
    to_buy(m3, ch3)
    only = [r for r in m3.repo.open_legs() if r["condition"] == "WK"]
    m4, k4, ch4 = setup(repo=m3.repo)
    m4.adopt_rows(only)
    check("TC-TMA2-0197c a kicker row alone (the spread already closed) is held with no spread",
          m4.kick is not None and m4.group is None)

    m, k, ch = setup()
    enter(m, ch)
    to_buy(m, ch)
    m.kill_close(ist(FRI, 15, 20))
    r = rows(m, "condition='WK'")[0]
    check("TC-TMA2-0198 KILL closes the kicker with the spread (reason KILL)",
          m.kick is None and m.group is None and r["status"] == "CLOSED" and r["exit_reason"] == "KILL", repr(r))
    m, k, ch = setup(mode="LIVE")
    enter(m, ch)
    to_buy(m, ch)
    m.kill_close(ist(FRI, 15, 20))
    check("TC-TMA2-0198b KILL, LIVE: the kicker's long is sold at the broker too",
          m.kick is None and k.net.get(KICK) == 0 and k.net.get(SELL) == 0 and k.net.get(HEDGE) == 0, repr(k.net))


# ── defaults ──────────────────────────────────────────────────────────
def t_defaults():
    isolate()
    d = Path(tempfile.mkdtemp(prefix="tma2_wk_defaults_"))
    path = d / "TMA_V2.json"
    orig_path = SL._get_strategy_path
    SL._get_strategy_path = lambda sid: path
    try:
        cfg, deg = _LOAD_UNCACHED("TMA_V2")
        check("TC-TMA2-0199 new setup: weekend kicker on, Prem ≤ ₹120, buy 15:16, sell 09:20",
              not deg and cfg["weekend_kicker"] == WK, repr(cfg.get("weekend_kicker")))
        own = {"trade_execution_mode": "LIVE", "trade_mode": "POSITIONAL",
               "trend_rules": {"enabled": True, "weak_open_pct": 0.15, "xover_hold_pct": 20, "expiry_strike_step": 1},
               "s1": {"main": {"premium_max": 200, "lots": 1, "sl_pct": 12, "tp_pct": 5, "sl_unit": "PCT", "tp_unit": "ABS"},
                      "hedge": {"premium_max": 3, "lots": 1}, "max_trades_per_day": 0}}
        path.write_text(json.dumps(own))
        c2, _ = _LOAD_UNCACHED("TMA_V2")
        check("TC-TMA2-0199b a setup saved with the trend rules on gets the kicker on (its own lots and mode kept)",
              c2["weekend_kicker"]["enabled"] is True and c2["weekend_kicker"]["premium_max"] == 120
              and c2["s1"]["main"]["lots"] == 1 and c2["trade_execution_mode"] == "LIVE", repr(c2.get("weekend_kicker")))
        path.write_text(json.dumps({**own, "trend_rules": {**own["trend_rules"], "enabled": False}}))
        c3, _ = _LOAD_UNCACHED("TMA_V2")
        no_rules = dict(own)
        no_rules.pop("trend_rules")
        path.write_text(json.dumps(no_rules))
        c4, _ = _LOAD_UNCACHED("TMA_V2")
        check("TC-TMA2-0200 a setup saved with the trend rules off (or from before them) keeps the kicker off",
              c3["weekend_kicker"]["enabled"] is False and c4["weekend_kicker"]["enabled"] is False,
              repr((c3.get("weekend_kicker"), c4.get("weekend_kicker"))))
        path.write_text(json.dumps({**own, "weekend_kicker": {"enabled": False, "premium_max": 80}}))
        c5, _ = _LOAD_UNCACHED("TMA_V2")
        path.write_text(json.dumps({**no_rules, "weekend_kicker": {"enabled": True, "premium_max": 80}}))
        c6, _ = _LOAD_UNCACHED("TMA_V2")
        check("TC-TMA2-0200b a saved kicker switch is followed either way, with its own cap",
              c5["weekend_kicker"]["enabled"] is False and c5["weekend_kicker"]["premium_max"] == 80
              and c6["weekend_kicker"]["enabled"] is True and c6["weekend_kicker"]["premium_max"] == 80
              and c6["weekend_kicker"]["sell_time"] == "09:20")
    finally:
        SL._get_strategy_path = orig_path


if __name__ == "__main__":
    t_defaults()
    t_paper_flow()
    t_spread_exit_does_not_take_kicker()
    t_not_bought()
    t_live_flow()
    t_live_buy_refused()
    t_live_sell_stuck()
    t_live_already_flat()
    t_same_contract_block()
    t_adopt_and_kill()
    print(f"\n{len(FAILS)} failed" if FAILS else "\nall passed")
    sys.exit(1 if FAILS else 0)
