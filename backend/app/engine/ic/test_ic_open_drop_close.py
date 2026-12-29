# backend/app/engine/ic/test_ic_open_drop_close.py — fence CONTRACT_LIST_20261229 (TD-416, DEF-402)
#
# Icefield's opening-drop rule goes by the close of the last 1-minute candle before the entry time (Anbu, 29 Dec 2026: "09:17 candle
# close"), like the backtest, and no longer by the price at the second in which a machine happens to enter.
#   TC-IC4-0220  29 Dec, the VPS: -0.17% at the entry, -0.26% at the 09:17 close → no adjustment buy, no second condor, one alert
#   TC-IC4-0221  the other way round: -0.30% at the entry, -0.10% at the close → adjustments as usual; a stop before the candle is read is not lost
#   TC-IC4-0222  the same day entered at 09:18:03 and at 09:18:16: the same verdict
#   TC-IC4-0223  the condor does not wait: no candle is asked for before the entry; it is read from 3 s after 09:18
#   TC-IC4-0224  the candle comes late: asked every 10 s; never: after 5 minutes the price at entry decides, told once
#   TC-IC4-0225  a restart before the candle was read: it is read after the restart, and then stays settled
#   TC-IC4-0226  an adjustment (and a second condor) armed before the verdict do not open after it
#   TC-IC4-0228  an adjustment falls due while the candle is still missing: it waits, the wings with it, and then follows the final verdict,
#                both ways round; the candle never comes: the price at entry decides after 5 minutes
#   TC-IC4-0229  through the engine's own loop, in paper and LIVE: the stop fires, and no order for the adjustment goes to the broker
#   TC-IC4-0230  the check itself breaks (a note that cannot be read, a disk that cannot be written): the loop goes on, nothing waits for good
#   TC-IC4-0227  the rule off, or adjustments off: no candle is asked for
# Run: python3 scripts/run_suites.py backend/app/engine/ic/test_ic_open_drop_close.py
import importlib
import re
import sys
import types
from datetime import date, datetime

import pytest

from test_ic_group_manager import (       # noqa: F401  (clean = autouse fixture)
    clean, ALERTS, GM, make_mgr, _Cfg,
)
from test_ic4_icefield import clock, _ic4_cfg, _chain, H_ON      # noqa: F401
from ic_live_core import L_OPEN, L_CLOSED
import ic_carry_store

OPEN = 25401.3
DAY = datetime(2026, 7, 29, tzinfo=GM.IST)
ENTRY = int(DAY.replace(hour=9, minute=18).timestamp())


class Kite:
    def __init__(self, ltp, close):
        self.ltp, self.close, self.asked, self.broken = ltp, close, 0, False

    def quote(self, keys):
        return {k: {"last_price": self.ltp, "ohlc": {"open": OPEN}} for k in keys}

    def historical_data(self, token, a, b, interval):
        self.asked += 1
        assert (token, interval) == (256265, "minute")
        if self.broken:
            raise RuntimeError("read timed out")
        out = [{"date": DAY.replace(hour=9, minute=m), "open": o, "high": o + 9, "low": o - 90, "close": c}
               for m, o, c in ((15, OPEN, 25380.0), (16, 25380.0, 25360.0), (17, 25360.0, self.close), (18, 25335.0, 25399.0)) if c]
        lo, hi = (datetime.strptime(x, "%Y-%m-%d %H:%M:%S").replace(tzinfo=GM.IST) for x in (a, b))
        return [r for r in out if lo <= r["date"] <= hi]


@pytest.fixture
def ENG(monkeypatch):
    """ic_engine beside the stubs of the group-manager suite (as in TC-IC4-0213)."""
    E = None
    for _ in range(25):
        try:
            E = importlib.import_module("ic_engine")
            break
        except ImportError as e:
            nf = re.search(r"No module named '([\w.]+)'", str(e))
            if nf:
                monkeypatch.setitem(sys.modules, nf.group(1), importlib.import_module(nf.group(1).rsplit(".", 1)[-1]))
                continue
            mm = re.search(r"cannot import name '(\w+)' from '([\w.]+)'", str(e))
            if not mm or mm.group(2) not in sys.modules:
                raise
            monkeypatch.setattr(sys.modules[mm.group(2)], mm.group(1), lambda *a, **k: None, raising=False)
    from pathlib import Path
    src = (Path(__file__).resolve().parents[2] / "marketdata" / "kite_minutes.py").read_text(encoding="utf-8")
    KM = types.ModuleType("app.marketdata.kite_minutes")          # the real reader, without the app package around it
    exec(compile(src, "kite_minutes.py", "exec"), KM.__dict__)
    monkeypatch.setitem(sys.modules, "app.marketdata.kite_minutes", KM)
    monkeypatch.setitem(sys.modules, "app.utils.market_hours", types.SimpleNamespace(is_market_open=lambda: True))
    monkeypatch.setattr(E, "record_alert", lambda code, msg, **k: ALERTS.append(code))
    return E


def start(E, monkeypatch, clock, kite, at, cfg=None, gm=None, mode="PAPER"):
    """The REAL entry of the engine at 09:18:<at>, with the REAL group manager."""
    cfg = cfg or _ic4_cfg(adjust_open_drop_pct=0.2, entry_time="09:18", second_condor=H_ON)
    _Cfg.strategy = cfg
    clock[0] = ENTRY + at
    monkeypatch.setattr(E, "now_ist", lambda: datetime.fromtimestamp(clock[0], tz=GM.IST))
    ex = None
    if gm is None:
        for f in GM.STATE_DIR.glob("*"):                # another machine, another day: no note of an entry already done
            f.unlink()
        gm, ex = make_mgr()
        gm._clock = lambda: clock[0]
        gm.attach_chain_provider(_chain(ex))
    eng = E.ICEngine.__new__(E.ICEngine)
    eng.sid, eng.gm, eng._open_drop_next, eng._open_drop_since = "IC_V4", gm, 0.0, 0.0
    eng.broker = types.SimpleNamespace(is_ready=lambda: True, get_data_kite=lambda: kite)
    if ex is None:
        return eng, gm, None
    eng._data_creds, eng._wing_reach = (lambda: (None, None)), (lambda: 10)
    ce, pe = [(24150, "N24150CE", 84.0), (24700, "N24700CE", 3.8)], [(24100, "N24100PE", 78.0), (23200, "N23200PE", 3.5)]
    toks = {"N24150CE": 11, "N24100PE": 12, "N24700CE": 13, "N23200PE": 14}
    monkeypatch.setattr(E, "snapshot_weekly_chain", lambda *a, **k: (date(2026, 7, 30), [], {}))
    monkeypatch.setattr(E, "build_chain_candidates", lambda r, l: (ce, pe, toks))
    monkeypatch.setattr(E, "load_strategy_config_ex", lambda sid: (cfg, False))
    monkeypatch.setattr(E, "resolve_execution_mode", lambda sid: (mode, False))
    assert eng._attempt_entry(cfg) == "FINAL"
    assert gm.current_group() is not None and len(gm.current_group().legs) == 4
    return eng, gm, ex


def step(eng, clock, secs=0):
    """What the engine's loop does with it."""
    clock[0] += secs
    eng._settle_open_drop(datetime.fromtimestamp(clock[0], tz=GM.IST))
    eng.gm.process_due(int(clock[0]))


def stop(gm, leg="L1"):
    lg = gm.current_group().legs[leg]
    gm.on_tick(int(gm._rt[leg]["token"]), lg.sl + 1)
    assert lg.state == L_CLOSED


def test_tc_ic4_0220_the_vps_on_29_december(ENG, monkeypatch, clock):
    k = Kite(ltp=25357.5, close=25335.3)
    eng, gm, _ = start(ENG, monkeypatch, clock, k, 16)
    step(eng, clock, 4)
    assert gm.open_drop_check() is None and "09:17 close 25335.3" in gm._adj_open_drop and "-0.26%" in gm._adj_open_drop
    assert ALERTS.count("IC_OPEN_DROP") == 1
    stop(gm)
    assert not gm.pending_view()["adjust"]
    stop(gm, "L2")
    step(eng, clock, 61)
    assert "L1A" not in gm.current_group().legs and not gm.second_pending()


def test_tc_ic4_0221_a_dip_at_the_entry_is_not_a_drop(ENG, monkeypatch, clock):
    k = Kite(ltp=25325.0, close=25376.0)
    eng, gm, _ = start(ENG, monkeypatch, clock, k, 1)
    stop(gm)                                            # a second after the entry, before the candle is read
    step(eng, clock, 4)
    assert gm.open_drop_check() is None and gm._adj_open_drop is None and "IC_OPEN_DROP" not in ALERTS
    step(eng, clock, 61)
    assert gm.current_group().legs["L1A"].state == L_OPEN


def test_tc_ic4_0222_two_machines_one_verdict(ENG, monkeypatch, clock):
    got = []
    for at, ltp in ((3, 25339.0), (16, 25357.5), (45, 25399.0)):
        eng, gm, _ = start(ENG, monkeypatch, clock, Kite(ltp, 25335.3), at)
        step(eng, clock, 5)
        got.append(gm._adj_open_drop)
    assert got[0] and got == [got[0]] * 3


def test_tc_ic4_0223_the_condor_does_not_wait(ENG, monkeypatch, clock):
    k = Kite(25380.0, 25335.3)
    eng, gm, _ = start(ENG, monkeypatch, clock, k, 0)
    step(eng, clock, 2)
    assert k.asked == 0 and gm.open_drop_check()
    step(eng, clock, 1)
    assert k.asked == 1 and gm.open_drop_check() is None


@pytest.mark.parametrize("ltp, blocked", [(25357.5, False), (25325.0, True)])
def test_tc_ic4_0224_the_candle_is_late_or_never_comes(ENG, monkeypatch, clock, ltp, blocked):
    k = Kite(ltp, None)
    eng, gm, _ = start(ENG, monkeypatch, clock, k, 1)
    for _ in range(14):
        step(eng, clock, 4)                             # the loop comes every 4 s: 56 s
    assert 5 <= k.asked <= 6 and gm.open_drop_check() and "IC_OPEN_DROP_UNREAD" not in ALERTS
    k.broken, n = True, k.asked
    for _ in range(80):
        step(eng, clock, 4)
    assert k.asked - n <= 9                              # no answer: every 30 s, so that the loop keeps watching the prices
    assert gm.open_drop_check() is None and bool(gm._adj_open_drop) is blocked and ALERTS.count("IC_OPEN_DROP_UNREAD") == 1
    eng, gm, _ = start(ENG, monkeypatch, clock, k, 1)
    step(eng, clock, 4)
    k.broken, k.close = False, 25335.3                  # there at the second look
    step(eng, clock, 31)
    assert gm.open_drop_check() is None and "09:17 close" in gm._adj_open_drop


def test_tc_ic4_0225_a_restart_before_the_candle(ENG, monkeypatch, clock):
    k = Kite(25357.5, 25335.3)
    eng, gm, _ = start(ENG, monkeypatch, clock, k, 1)

    def again():
        p = ic_carry_store.load_session(gm.strategy_id)
        p = p[0] if isinstance(p, tuple) else p
        m, _ex = make_mgr()
        m._clock = lambda: clock[0]
        assert m.restore_session_payload(p)
        return m
    m2 = again()
    assert m2.open_drop_check() == {"entry_ts": ENTRY, "pct": 0.2}
    k.broken = True
    eng2, m2, _ = start(ENG, monkeypatch, clock, k, 3600, gm=m2)      # back an hour later, and Kite does not answer at once
    step(eng2, clock)
    assert m2.open_drop_check() and "IC_OPEN_DROP_UNREAD" not in ALERTS
    k.broken = False
    step(eng2, clock, 31)
    assert m2.open_drop_check() is None and "09:17 close" in m2._adj_open_drop
    m3 = again()
    assert m3.open_drop_check() is None and m3._adj_open_drop == m2._adj_open_drop


def test_tc_ic4_0226_armed_before_the_verdict(ENG, monkeypatch, clock):
    k = Kite(25357.5, None)
    eng, gm, _ = start(ENG, monkeypatch, clock, k, 1)
    stop(gm), stop(gm, "L2")
    assert set(gm.pending_view()["adjust"]) == {"L1", "L2"} and gm.second_pending()
    step(eng, clock, 5)
    k.close = 25335.3
    step(eng, clock, 60)
    assert "L1A" not in gm.current_group().legs and "L2A" not in gm.current_group().legs and not gm.pending_view()["adjust"]
    clock[0] += 1800
    step(eng, clock)
    assert not gm.second_pending() and "L1N" not in gm.current_group().legs and "IC_SECOND_OPENED" not in ALERTS


@pytest.mark.parametrize("ltp, close, bought", [(25357.5, 25335.3, False), (25325.0, 25376.0, True), (25357.5, None, True), (25325.0, None, False)])
def test_tc_ic4_0228_due_before_the_candle(ENG, monkeypatch, clock, ltp, close, bought):
    k = Kite(ltp, None)
    eng, gm, _ = start(ENG, monkeypatch, clock, k, 0)
    stop(gm), stop(gm, "L2")                              # both shorts gone: only a waiting adjustment still holds the wings
    legs = gm.current_group().legs
    for _ in range(20):
        step(eng, clock, 4)                             # 80 s: due since 20 s
    assert "L1A" not in legs and "L1" in gm.pending_view()["adjust"] and legs["L3"].state == L_OPEN
    k.close = close
    for _ in range(4 if close else 60):
        step(eng, clock, 4)
    assert gm.open_drop_check() is None and ("L1A" in legs) is bought and not gm.pending_view()["adjust"]
    if not bought:
        assert legs["L3"].state == L_CLOSED


@pytest.mark.parametrize("mode", ["PAPER", "LIVE"])
def test_tc_ic4_0229_through_the_engine_loop(ENG, monkeypatch, clock, mode):
    cfg = _ic4_cfg(adjust_open_drop_pct=0.2, entry_time="09:18", second_condor=H_ON, trade_execution_mode=mode)
    k = Kite(25357.5, 25335.3)
    eng, gm, ex = start(ENG, monkeypatch, clock, k, 16, cfg=cfg, mode=mode)
    real = ENG.ICEngine(gm, eng.broker)
    real._attempt_date = datetime.fromtimestamp(clock[0], tz=GM.IST).strftime("%Y-%m-%d")
    monkeypatch.setattr(real, "_attempt_entry", lambda cfg: "FINAL")
    monkeypatch.setattr(ENG.time, "time", lambda: clock[0])

    def loop(secs):
        clock[0] += secs
        real._step(datetime.fromtimestamp(clock[0], tz=GM.IST))
    loop(4)
    assert gm.open_drop_check() is None and "09:17 close" in gm._adj_open_drop
    stop(gm)
    n = [o for o in ex.orders if "BUY" in str(o[0]) and o[0] != "BUY_EXIT"]
    for _ in range(20):
        loop(4)
    assert "L1A" not in gm.current_group().legs and "L1" not in gm.pending_view()["adjust"]
    assert [o for o in ex.orders if "BUY" in str(o[0]) and o[0] != "BUY_EXIT"] == n and bool(ex.orders) is (mode == "LIVE")


def test_tc_ic4_0230_the_check_breaks(ENG, monkeypatch, clock):
    eng, gm, _ = start(ENG, monkeypatch, clock, Kite(25357.5, 25335.3), 1)
    real = ENG.ICEngine(gm, eng.broker)
    real._attempt_date = "2026-07-29"
    monkeypatch.setattr(real, "_attempt_entry", lambda cfg: "FINAL")
    seen = []
    due = gm.process_due
    monkeypatch.setattr(gm, "process_due", lambda now_ts=None: (seen.append(1), due(now_ts))[1])
    gm.await_open_drop({"entry_ts": None})
    monkeypatch.setattr(gm, "_persist_session", lambda: (_ for _ in ()).throw(OSError("disk full")))
    clock[0] += 4
    real._step(datetime.fromtimestamp(clock[0], tz=GM.IST))
    assert seen and gm.open_drop_check() is None


@pytest.mark.parametrize("extra", [{"adjust_open_drop_pct": 0}, {"adjust_on_sl": False}])
def test_tc_ic4_0227_rule_off(ENG, monkeypatch, clock, extra):
    k = Kite(25300.0, 25300.0)
    cfg = _ic4_cfg(entry_time="09:18", **{"adjust_open_drop_pct": 0.2, **extra})
    eng, gm, _ = start(ENG, monkeypatch, clock, k, 1, cfg=cfg)
    step(eng, clock, 5)
    assert k.asked == 0 and gm._adj_open_drop is None and gm.open_drop_check() is None
