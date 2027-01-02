# backend/app/engine/ic/test_ic_later_orders.py
#
# ── ENTRY_ON_TIME_20270101 ── (TD-298, DEF-444, DEF-459) TC-ONTIME-0110…0116   ── SETTINGS_KEPT_20270102 ── (TD-455, DEF-470) TC-KEPT-0070
# The condor's later orders of the day, the adjustment buy and the second condor: their size comes from the settings, read again
# at that moment. A file that cannot be read then gives the built-in settings, 10 lots, without a word. And one answer of Zerodha
# without prices used to cost the order.
# Run: cd backend/app/engine/ic && python3 -m pytest -q test_ic_later_orders.py
import importlib
import re
import sys
from copy import deepcopy
from datetime import date

import pytest

from test_ic_group_manager import (       # noqa: F401  (clean = autouse fixture)
    clean, _Cfg, ALERTS, GM, TEST_SID,
)
from test_ic4_icefield import clock, _both_stopped, _ic4_cfg, _mgr, H_ON   # noqa: F401  (clock = fixture)
from ic_live_core import L_OPEN


def _sized(cfg, lots):
    cfg = deepcopy(cfg)
    cfg["legs"] = [dict(leg, lots=lots) for leg in cfg.get("legs") or GM.DEFAULT_LEGS]
    for a in (cfg.get("adjust") or {}).values():
        if isinstance(a, dict):
            a["lots"] = lots
    return cfg


@pytest.fixture
def settings(monkeypatch):
    """The user's settings (3 lots) and the file they stand in: .readable = False gives the built-in ones (10 lots), as the loader does."""
    class File:
        mine = _sized(_ic4_cfg(second_condor=H_ON), 3)
        built_in = _sized(_ic4_cfg(second_condor=H_ON, trade_execution_mode="OFF"), 10)
        readable = True

        def set(self, readable):
            self.readable = readable
            _Cfg.strategy = self.mine if readable else self.built_in
    f = File()
    sl = sys.modules["app.config.strategy_loader"]
    monkeypatch.setattr(sl, "DEFAULT_STRATEGY_CONFIGS", {TEST_SID: f.built_in}, raising=False)
    monkeypatch.setattr(sl, "load_strategy_config_ex", lambda sid: (deepcopy(_Cfg.strategy), not f.readable), raising=False)
    f.set(True)
    return f


def _lot(g):
    return g.legs["L1"].qty // 3


def _call_stopped(settings, clock):
    m, ex, g = _mgr(settings.mine, clock)
    m.on_tick(11, g.legs["L1"].sl + 1)
    assert "L1" in m.pending_view()["adjust"]
    return m, g


def test_tc_ontime_0110_adjustment_never_in_the_built_in_size(settings, clock):
    m, g = _call_stopped(settings, clock)
    settings.set(False)
    clock[0] += 61
    for _ in range(4):                                   # a minute after the stop, and for 20 seconds more
        m.process_due(int(clock[0]))
        assert "L1A" not in g.legs and "L1" in m.pending_view()["adjust"]
        assert all(g.legs[w].state == L_OPEN for w in ("L3", "L4"))     # the wings are kept meanwhile
        clock[0] += GM.ADJ_CHAIN_RETRY_S + 1
    settings.set(True)
    m.process_due(int(clock[0]))
    assert g.legs["L1A"].state == L_OPEN and g.legs["L1A"].qty == 3 * _lot(g)
    assert "IC_ADJ_NO_STRIKE" not in ALERTS and "IC_ADJ_DROPPED" not in ALERTS


def test_tc_ontime_0111_second_condor_never_in_the_built_in_size(settings, clock):
    m, ex, g = _mgr(settings.mine, clock)
    _both_stopped(m, ex, g, clock)
    due = m._second["due"]
    settings.set(False)
    for late in (0, 60, 240):
        clock[0] = due + late
        m.process_due(due + late)
        assert "L1N" not in g.legs and m.second_pending()
    settings.set(True)
    clock[0] = due + 242
    m.process_due(due + 242)
    assert [g.legs[i].qty for i in ("L1N", "L2N", "L3N", "L4N")] == [3 * _lot(g)] * 4 and "IC_SECOND_OPENED" in ALERTS


def test_tc_ontime_0112_second_condor_and_its_time_passes(settings, clock):
    m, ex, g = _mgr(settings.mine, clock)
    _both_stopped(m, ex, g, clock)
    due = m._second["due"]
    settings.set(False)
    m.process_due(due)
    settings.set(True)
    clock[0] = due + m.H_LATE_S + 1
    m.process_due(due + m.H_LATE_S + 1)
    assert "L1N" not in g.legs and not m.second_pending() and ALERTS.count("IC_SECOND_SKIPPED") == 1


def test_tc_ontime_0113_second_condor_asks_for_the_prices_again(settings, clock):
    m, ex, g = _mgr(settings.mine, clock)
    _both_stopped(m, ex, g, clock)
    clock[0] += 61
    m.process_due(int(clock[0]))                         # the put's own adjustment first: it asks for the prices too
    due, good, left = m._second["due"], m._chain_provider, [1, 1]

    def flaky():
        if left:
            left.pop()
            if left:
                raise TimeoutError("Read timed out")
            return None, [], [], {}
        return good()
    m._chain_provider = flaky
    for n in (0, 2):
        clock[0] = due + n
        m.process_due(due + n)
        assert "L1N" not in g.legs and m.second_pending() and "IC_SECOND_SKIPPED" not in ALERTS
    clock[0] = due + 4
    m.process_due(due + 4)
    assert g.legs["L1N"].state == L_OPEN and not m.second_pending() and ALERTS.count("IC_SECOND_OPENED") == 1


@pytest.mark.parametrize("then", [False, "MAX_LOSS_HIT", "never"])
def test_tc_kept_0070_second_condor_and_the_daily_limits_cannot_be_read(settings, clock, monkeypatch, then):
    """── SETTINGS_KEPT_20270102 ── (DEF-470) asked again until its time has passed: then it is opened, or the limit is reached, or it is skipped. Said once."""
    m, ex, g = _mgr(settings.mine, clock)
    _both_stopped(m, ex, g, clock)
    due, says = m._second["due"], ["SETTINGS_UNREADABLE"]
    monkeypatch.setattr(GM, "check_strategy_max_loss", lambda sid: says[0])
    for late in (0, 2, 4, 60, 240):
        clock[0] = due + late
        m.process_due(due + late)
        assert "L1N" not in g.legs and m.second_pending() and "IC_SECOND_SKIPPED" not in ALERTS
    if then == "never":
        clock[0] = due + m.H_LATE_S + 1
    else:
        says[0] = then
        clock[0] = due + 242
    for _ in range(3):
        m.process_due(int(clock[0]))
    if then is False:
        assert [g.legs[i].qty for i in ("L1N", "L2N", "L3N", "L4N")] == [3 * _lot(g)] * 4 and ALERTS.count("IC_SECOND_OPENED") == 1
    else:
        assert "L1N" not in g.legs and not m.second_pending() and ALERTS.count("IC_SECOND_SKIPPED") == 1


def test_tc_ontime_0114_a_user_who_kept_the_built_in_settings(settings, clock):
    """They are 10 lots too, and the file can be read: the order goes out."""
    settings.mine = settings.built_in
    settings.set(True)
    m, g = _call_stopped(settings, clock)
    clock[0] += 61
    m.process_due(int(clock[0]))
    assert g.legs["L1A"].state == L_OPEN and g.legs["L1A"].qty == g.legs["L1"].qty


def test_tc_ontime_0115_no_settings_at_all_counts_as_unreadable(settings, clock, monkeypatch):
    m, g = _call_stopped(settings, clock)
    monkeypatch.setattr(m, "_cfg", lambda: {})           # the loader raised
    settings.readable = False
    clock[0] += 61
    m.process_due(int(clock[0]))
    assert "L1A" not in g.legs and "L1" in m.pending_view()["adjust"]


def test_tc_ontime_0116_contracts_without_a_price_are_no_answer(monkeypatch):
    """The engine's own look at the chain for these orders."""
    E = None
    for _ in range(25):                                  # the suite stubs app.* modules: give a stub any name ic_engine imports
        try:
            E = importlib.import_module("ic_engine")
            break
        except ImportError as e:
            nf = re.search(r"No module named '([\w.]+)'", str(e))
            if nf:
                monkeypatch.setitem(sys.modules, nf.group(1), importlib.import_module(nf.group(1).rsplit(".", 1)[-1]))
                continue
            mm = re.search(r"cannot import name '(\w+)' from '([\w.]+)'", str(e))
            assert mm and mm.group(2) in sys.modules, e
            monkeypatch.setattr(sys.modules[mm.group(2)], mm.group(1), lambda *a, **k: None, raising=False)
    eng = E.ICEngine.__new__(E.ICEngine)
    eng.sid, eng.broker = TEST_SID, type("B", (), {"is_ready": lambda s: True, "get_data_kite": lambda s: None})()
    monkeypatch.setattr(eng, "_data_creds", lambda: ("k", "t"), raising=False)
    monkeypatch.setattr(eng, "_wing_reach", lambda: 1500, raising=False)
    rows = [{"tradingsymbol": "X24300CE", "instrument_type": "CE", "strike": 24300, "instrument_token": 31}]
    day = date(2026, 7, 30)
    for px, want in (({"X24300CE": 0.0}, None), ({}, None), ({"X24300CE": 80.0}, day)):
        monkeypatch.setattr(E, "snapshot_weekly_chain", lambda *a, px=px, **k: (day, rows, px))
        assert eng._chain_provider()[0] == want
