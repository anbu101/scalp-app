# backend/app/engine/ic/test_ic_pick_record.py — ── PICK_RECORD_20261218 ── (TD-297) TC-PICK-0011…0014
# Icarus / Icefield leave a line for every strike pick made after the morning entry: the adjustment
# buy and the second condor, driven through the real group manager (test_ic_group_manager.py's
# harness). The record is log only: when it fails, the order is placed exactly as before.
#   TC-PICK-0011  adjustment buy: one line, kind ADJ, the contract bought, its cap, the chain seen
#   TC-PICK-0012  second condor: one line per leg, kind SECOND, the contracts opened
#   TC-PICK-0013  a recorder that raises changes nothing: the adjustment is still bought
#   TC-PICK-0014  the three hooks sit inside their own try / except and import nothing at module load
#   TC-PICK-0015  the morning entry through the engine: one line per leg with the engine's id and book;
#                 the selection handed on is the same with the recorder, without it, and when it raises
# Run: cd backend/app/engine/ic && python3 -m pytest -q test_ic_pick_record.py
import importlib
import importlib.util
import re
import sys
import types
from datetime import date
from pathlib import Path

import pytest

from test_ic_group_manager import (       # noqa: F401  (clean = autouse fixture)
    clean, _Cfg, ALERTS, GM, make_mgr, make_selection, _v2_cfg, _chain_provider_stub, fast_forward, TEST_SID,
)
from test_ic4_icefield import clock, _mgr, _ic4_cfg, _both_stopped, H_ON   # noqa: F401  (clock = fixture)
from ic_live_core import L_OPEN

HERE = Path(__file__).resolve()
_spec = importlib.util.spec_from_file_location("app.engine.pick_record", HERE.parents[1] / "pick_record.py")
PR = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(PR)


@pytest.fixture
def picks(tmp_path, monkeypatch):
    """The real recorder, installed where the engine imports it from, writing under tmp_path."""
    monkeypatch.setitem(sys.modules, "app.engine.pick_record", PR)
    monkeypatch.setattr(sys.modules["app.engine"], "pick_record", PR, raising=False)
    d = tmp_path / "exports" / "picks"
    monkeypatch.setattr(PR, "root", lambda: d)

    def read():
        out = []
        for f in sorted(d.glob("*.jsonl")) if d.is_dir() else []:
            out += PR.load(f.stem, d)
        return out
    return read


def _l1_stopped():
    _Cfg.strategy = _v2_cfg()
    m, ex = make_mgr()
    m.attach_chain_provider(_chain_provider_stub(ex))
    assert m.enter_day(make_selection(), mode="PAPER")
    g = m.current_group()
    ex.ltp["N24150CE"] = 120.0
    m.on_tick(11, 120.0)                      # L1 SL (paper) → ADJ armed
    assert "L1" in m.pending_view()["adjust"]
    return m, g


def test_tc_pick_0011_adjustment_buy_leaves_a_line(picks):
    m, g = _l1_stopped()
    fast_forward(m)
    assert g.legs["L1A"].state == L_OPEN and g.legs["L1A"].symbol == "N24200CE"
    r = [x for x in picks() if x["kind"] == "ADJ"]
    assert len(r) == 1, r
    x = r[0]
    assert (x["sid"], x["book"], x["leg"], x["action"], x["type"], x["pick"], x["px"]) == \
        (TEST_SID, "PAPER", "L1A", "BUY", "CE", "N24200CE", 82.0)
    assert x["cap"] == float(_v2_cfg()["adjust"]["L1"]["premium_max"])
    assert ["N24200CE", 82.0] in x["near"]


def test_tc_pick_0012_second_condor_leaves_a_line_per_leg(picks, clock):
    m, ex, g = _mgr(_ic4_cfg(second_condor=H_ON), clock)
    _both_stopped(m, ex, g, clock)
    due = int(clock[0]) + 30 * 60
    clock[0] = due
    m.process_due(due)
    assert "IC_SECOND_OPENED" in ALERTS
    r = {x["leg"]: x for x in picks() if x["kind"] == "SECOND"}
    assert sorted(r) == ["L1", "L2", "L3", "L4"], r
    assert r["L1"]["pick"] == g.legs["L1N"].symbol == "X24350CE"
    assert r["L2"]["pick"] == g.legs["L2N"].symbol and r["L3"]["pick"] == g.legs["L3N"].symbol
    assert {x["book"] for x in r.values()} == {"PAPER"}
    # the day's adjustment contract was taken out of the pool before the pick, so it is not on the line
    assert all(s != "X24300CE" for s, _p in r["L1"]["near"])


def test_tc_pick_0013_a_failing_recorder_changes_nothing(picks, monkeypatch):
    monkeypatch.setattr(PR, "note", lambda *a, **k: 1 / 0)
    monkeypatch.setattr(PR, "note_ic", lambda *a, **k: 1 / 0)
    m, g = _l1_stopped()
    fast_forward(m)
    assert g.legs["L1A"].state == L_OPEN and g.legs["L1A"].symbol == "N24200CE"
    assert "IC_ADJ_NO_STRIKE" not in ALERTS
    assert picks() == []


def test_tc_pick_0014_hooks_are_guarded_and_lazy():
    here = HERE.parent
    for name, n in (("ic_engine.py", 1), ("ic_group_manager.py", 2)):
        src = (here / name).read_text(encoding="utf-8")
        lines = src.splitlines()
        idx = [i for i, l in enumerate(lines) if "from app.engine import pick_record as _PR" in l]
        assert len(idx) == n, (name, idx)
        for i in idx:
            assert lines[i - 1].strip().startswith("try:"), (name, lines[i - 1])
            ind = len(lines[i - 1]) - len(lines[i - 1].lstrip())
            tail = [l for l in lines[i + 1:i + 8] if l.strip()]
            j = next(k for k, l in enumerate(tail) if l.strip().startswith("except Exception:"))
            assert len(tail[j]) - len(tail[j].lstrip()) == ind and tail[j + 1].strip() == "pass", (name, tail)
        # never imported at module load: the engine starts even if the recorder file is missing
        head = "\n".join(l for l in lines if not l.startswith((" ", "\t")))
        assert "pick_record" not in head, name


def _engine(monkeypatch, mode):
    """ICEngine's entry attempt over a fixed chain (test_ic_open_guard.py's way of loading the engine)."""
    E = None
    for _ in range(25):        # the suite stubs app.* modules: give a stub any name ic_engine imports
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
    assert E is not None
    got = []

    class _GM:
        og_refused = None

        def og_entry_skip(self, m):
            return None, None

        def set_open_drop_block(self, why):
            pass

        def enter_day(self, sel, mode):
            got.append((mode, {k: (p.symbol, p.ltp, p.fallback) for k, p in sel.picks.items()}, dict(sel.tokens), sel.ok))
            return True
    eng = E.ICEngine.__new__(E.ICEngine)
    eng.sid, eng.gm = "IC_V4", _GM()
    eng.broker = type("B", (), {"is_ready": lambda s: True, "get_data_kite": lambda s: object()})()
    eng._data_creds = lambda: (None, None)
    eng._wing_reach = lambda: 10
    eng._open_drop_reason = lambda cfg, k: None
    ce = [(24150, "A24150CE", 86.0), (24200, "A24200CE", 70.0), (24700, "A24700CE", 3.8), (24650, "A24650CE", 4.4)]
    pe = [(24100, "A24100PE", 78.0), (24150, "A24150PE", 91.0), (23200, "A23200PE", 3.5)]
    monkeypatch.setattr(E, "snapshot_weekly_chain", lambda *a, **k: (date(2026, 7, 9), [], {}))
    monkeypatch.setattr(E, "build_chain_candidates", lambda r, l: (list(ce), list(pe), {}))
    monkeypatch.setattr(E, "load_strategy_config_ex", lambda sid: ({"trade_execution_mode": mode}, False))
    monkeypatch.setattr(E, "resolve_execution_mode", lambda sid: (mode, False))
    monkeypatch.setitem(sys.modules, "app.utils.market_hours", types.SimpleNamespace(is_market_open=lambda: True))
    return eng, got


def test_tc_pick_0015_morning_entry_through_the_engine(picks, monkeypatch):
    eng, got = _engine(monkeypatch, "LIVE")
    assert eng._attempt_entry({"trade_execution_mode": "LIVE"}) == "FINAL" and len(got) == 1
    r = {x["leg"]: x for x in picks() if x["kind"] == "ENTRY"}
    assert sorted(r) == ["L1", "L2", "L3", "L4"], r
    assert {x["sid"] for x in r.values()} == {"IC_V4"} and {x["book"] for x in r.values()} == {"LIVE"}
    mode, sel, tokens, ok = got[0]
    assert {k: v["pick"] for k, v in r.items()} == {k: v[0] for k, v in sel.items()}
    assert {k: v["px"] for k, v in r.items()} == {k: v[1] for k, v in sel.items()}
    caps = {l["id"]: float(l["premium_max"]) for l in sys.modules["ic_engine"].DEFAULT_LEGS}
    assert {k: v["cap"] for k, v in r.items()} == caps
    over = next(c for c in [("A24150CE", 86.0), ("A24150PE", 91.0)] if c[1] > caps["L1"]) if caps["L1"] < 91 else None
    if over:                                   # the strike the cap turned away is on the line with its price
        assert any([over[0], over[1]] in v["near"] for v in r.values())
    # the same attempt with a recorder that raises, and with no recorder at all: the same selection goes on
    eng2, got2 = _engine(monkeypatch, "LIVE")
    monkeypatch.setattr(PR, "note_ic", lambda *a, **k: 1 / 0)
    assert eng2._attempt_entry({"trade_execution_mode": "LIVE"}) == "FINAL"
    eng3, got3 = _engine(monkeypatch, "LIVE")
    monkeypatch.delitem(sys.modules, "app.engine.pick_record")
    monkeypatch.delattr(sys.modules["app.engine"], "pick_record", raising=False)
    assert eng3._attempt_entry({"trade_execution_mode": "LIVE"}) == "FINAL"
    assert got2 == got == got3
    assert len(picks()) == 4                   # neither of the two wrote anything more


def test_tc_pick_0015b_paper_book_is_paper(picks, monkeypatch):
    eng, got = _engine(monkeypatch, "PAPER")
    assert eng._attempt_entry({"trade_execution_mode": "PAPER"}) == "FINAL"
    assert {x["book"] for x in picks()} == {"PAPER"} and len(picks()) == 4
