# backend/app/engine/ic/test_ic_open_guard.py — fence OPEN_GUARD_20261217 (TD-266)
#
# Icarus / Icefield never take the other side of a contract this account holds:
#   TC-IC4-0209  LIVE 09:18 entry: a condor contract another strategy holds on the other
#                side → nothing is sent, the refusal names it (the engine selects around it)
#   TC-IC4-0210  select_ic_strikes(skip=): a blocked contract is left out, the next strike
#                taken (short and wing); the same pick without skip is unchanged
#   TC-IC4-0211  LIVE adjustment buy: another strategy's claimed short is skipped (next
#                strike); with who-holds-what unreadable NOTHING is bought (it bought blind)
#   TC-IC4-0212  LIVE second condor: a short another strategy holds long is taken one
#                strike further; nothing is sold on the other book's long
#   TC-IC4-0213  the engine: a refused entry is selected around (next strike), and
#                unreadable holdings answer RETRY (never FINAL, never opened blind)
# Run: cd backend/app/engine/ic && python3 -m pytest -q test_ic_open_guard.py
from datetime import date

import pytest

from test_ic_group_manager import (       # noqa: F401  (clean = autouse fixture)
    clean, _Cfg, ALERTS, GM, LTPStore, DB, make_mgr, make_selection, _v2_cfg, fast_forward,
)
from test_ic4_icefield import clock, _ic4_cfg, H_ON, _both_stopped      # noqa: F401
from ic_live_core import L_OPEN
from ic_selection import select_ic_strikes

BTm = GM._bt()


class _Book:
    def __init__(self, legs=None, boom=False):
        self.legs, self.boom = dict(legs or {}), boom

    def view(self):
        if self.boom:
            raise RuntimeError("unreadable")
        return dict(self.legs)


@pytest.fixture(autouse=True)
def ledger():
    BTm.LEDGER.clear()
    BTm._DB_BOOK.update(ts=1e18, who={}, bad=[], err="")
    getattr(BTm, "_REFUSED_SEEN", set()).clear()
    yield
    BTm.LEDGER.clear()
    BTm._DB_BOOK.update(ts=0.0, who={}, bad=[], err="")


def _chain2(ex):
    def provider():
        ce = [(24200, "N24200CE", 82.0), (24250, "N24250CE", 70.0)]
        pe = [(24000, "N24000PE", 80.0)]
        tokens = {"N24200CE": 21, "N24250CE": 23, "N24000PE": 22}
        for _k, s, p in ce + pe:
            ex.ltp[s] = p
            LTPStore.set(s, p)
        return date(2026, 7, 9), ce, pe, tokens
    return provider


def test_tc_ic4_0209_live_entry_refuses_a_held_contract():
    vet = _Book({"N24700CE": -65})                      # Velvet short the condor's L3 wing
    BTm.LEDGER.register("VET_V1", vet.view)
    m, ex = make_mgr()
    ok = m.enter_day(make_selection(), mode="LIVE")
    assert not ok and ex.orders == []
    assert getattr(m, "og_refused", None) and m.og_refused[1] == "N24700CE" and "VET_V1" in m.og_refused[0]


def test_tc_ic4_0210_selection_skips_blocked_contracts():
    legs = [{"id": "L1", "action": "SELL", "opt_type": "CE", "premium_max": 85, "lots": 1},
            {"id": "L2", "action": "SELL", "opt_type": "PE", "premium_max": 85, "lots": 1},
            {"id": "L3", "action": "BUY", "opt_type": "CE", "premium_max": 4, "lots": 1},
            {"id": "L4", "action": "BUY", "opt_type": "PE", "premium_max": 4, "lots": 1}]
    ce = [(24150, "A24150CE", 84.0), (24200, "A24200CE", 70.0), (24700, "A24700CE", 3.8), (24750, "A24750CE", 3.1)]
    pe = [(24100, "A24100PE", 78.0), (23200, "A23200PE", 3.5)]
    toks = {s: i for i, (_k, s, _p) in enumerate(ce + pe)}
    base = select_ic_strikes(legs, ce, pe, toks, date(2026, 7, 9))
    assert base.picks["L1"].symbol == "A24150CE" and base.picks["L3"].symbol == "A24700CE"
    blocked = {("A24150CE", "SELL"), ("A24700CE", "BUY")}
    sel = select_ic_strikes(legs, ce, pe, toks, date(2026, 7, 9), skip=lambda s, a: (s, a) in blocked)
    assert sel.ok and sel.picks["L1"].symbol == "A24200CE" and sel.picks["L3"].symbol == "A24750CE"
    assert sel.picks["L2"].symbol == base.picks["L2"].symbol


def test_tc_ic4_0211_live_adjustment():
    _Cfg.strategy = _v2_cfg()
    m, ex = make_mgr()
    m.attach_chain_provider(_chain2(ex))
    assert m.enter_day(make_selection(), mode="LIVE")
    BTm.LEDGER.register("TMA_V2", _Book().view)         # (registered, holds nothing)
    if hasattr(BTm, "open_claim"):
        assert BTm.open_claim("N24200CE", "TMA_V2", "SELL", 65) is None    # picked this instant
    else:
        BTm.LEDGER.reserve("TMA_V2", {"N24200CE": -65})
    n0 = len(ex.orders)
    m._activate_adjust("L1")
    g = m.current_group()
    assert "L1A" in g.legs and g.legs["L1A"].symbol == "N24250CE"
    assert [o[1] for o in ex.orders[n0:] if o[0] == "BUY_ENTRY"] == ["N24250CE"]


def test_tc_ic4_0211b_live_adjustment_never_blind():
    _Cfg.strategy = _v2_cfg()
    m2, ex2 = make_mgr()
    m2.attach_chain_provider(_chain2(ex2))
    assert m2.enter_day(make_selection(), mode="LIVE")
    down = _Book(boom=True)
    BTm.LEDGER.register("VET_V1", down.view)
    n0 = len(ex2.orders)
    m2._activate_adjust("L1")
    assert "L1A" not in m2.current_group().legs and ex2.orders[n0:] == []


def test_tc_ic4_0212_live_second_condor(clock):
    def chain(ex):
        def provider():
            ce = [(24300, "X24300CE", 80.0), (24350, "X24350CE", 70.0), (24400, "X24400CE", 60.0),
                  (24800, "X24800CE", 3.5)]
            pe = [(24000, "X24000PE", 79.0), (23950, "X23950PE", 68.0), (23300, "X23300PE", 3.6)]
            tokens = {s: 30 + i for i, (_k, s, _p) in enumerate(ce + pe)}
            for _k, s, p in ce + pe:
                ex.ltp[s] = p
                LTPStore.set(s, p)
            return date(2026, 7, 30), ce, pe, tokens
        return provider
    _Cfg.strategy = _ic4_cfg(second_condor=H_ON)
    m, ex = make_mgr()
    m._clock = lambda: clock[0]
    m.attach_chain_provider(chain(ex))
    assert m.enter_day(make_selection(), mode="LIVE")
    g = m.current_group()
    _both_stopped(m, ex, g, clock)
    tma = _Book({"X24350CE": 65})                       # Timberwolf's kicker is long 24350 CE
    BTm.LEDGER.register("TMA_V2", tma.view)
    due = int(m._second["due"])
    clock[0] = due
    n0 = len(ex.orders)
    m.process_due(due)
    assert g.legs["L1N"].state == L_OPEN and g.legs["L1N"].symbol == "X24400CE"
    assert not [o for o in ex.orders[n0:] if o[0] == "SELL_ENTRY" and o[1] == "X24350CE"]


def test_tc_ic4_0213_engine_selects_around_and_retries(monkeypatch):
    import importlib
    import re
    import sys
    E = None
    for _ in range(25):        # the suite stubs app.* modules: give a stub any name ic_engine imports
        try:
            E = importlib.import_module("ic_engine")
            break
        except ImportError as e:
            nf = re.search(r"No module named '([\w.]+)'", str(e))
            if nf:                 # app.engine.ic.X → the sibling module the suite loaded as X
                monkeypatch.setitem(sys.modules, nf.group(1),
                                    importlib.import_module(nf.group(1).rsplit(".", 1)[-1]))
                continue
            mm = re.search(r"cannot import name '(\w+)' from '([\w.]+)'", str(e))
            if not mm or mm.group(2) not in sys.modules:
                raise
            monkeypatch.setattr(sys.modules[mm.group(2)], mm.group(1), lambda *a, **k: None, raising=False)
    assert E is not None
    calls = []

    class _GM:
        og_refused = None

        def og_entry_skip(self, mode):
            return (lambda s, a: s in self.lost), None

        def og_lose(self, s):
            self.lost.add(s)

        def set_open_drop_block(self, why):
            pass

        def enter_day(self, sel, mode):
            calls.append(sel.picks["L1"].symbol)
            self.og_refused = ("TMA_V2 holds it", sel.picks["L1"].symbol) if len(calls) == 1 else None
            return len(calls) > 1
    gm = _GM()
    gm.lost = set()
    eng = E.ICEngine.__new__(E.ICEngine)
    eng.sid, eng.gm = "IC_V4", gm
    eng.broker = type("B", (), {"is_ready": lambda s: True, "get_data_kite": lambda s: object()})()
    eng._data_creds = lambda: (None, None)
    eng._wing_reach = lambda: 10
    eng._open_drop_reason = lambda cfg, k: None
    ce = [(24150, "A24150CE", 84.0), (24200, "A24200CE", 70.0), (24700, "A24700CE", 3.8)]
    pe = [(24100, "A24100PE", 78.0), (23200, "A23200PE", 3.5)]
    monkeypatch.setattr(E, "snapshot_weekly_chain", lambda *a, **k: (date(2026, 7, 9), [], {}))
    monkeypatch.setattr(E, "build_chain_candidates", lambda r, l: (ce, pe, {}))
    monkeypatch.setattr(E, "load_strategy_config_ex", lambda sid: ({"trade_execution_mode": "LIVE"}, False))
    monkeypatch.setattr(E, "resolve_execution_mode", lambda sid: ("LIVE", False))
    import types
    monkeypatch.setitem(sys.modules, "app.utils.market_hours", types.SimpleNamespace(is_market_open=lambda: True))
    assert eng._attempt_entry({}) == "FINAL" and calls == ["A24150CE", "A24200CE"]
    gm.og_entry_skip = lambda mode: (None, "UNKNOWN: VET_V1's live legs could not be read")
    calls.clear()
    assert eng._attempt_entry({}) == "RETRY" and calls == []
