# backend/app/engine/ic/test_ic_account_guard.py
#
# ── ACCOUNT_GUARD_20261224 ── (TD-338) "No new trades today" inside Icarus / Icefield, on their own harness
# (the state itself: app/risk/test_account_guard.py; the whole fleet: app/engine/test_account_guard_fleet.py).
#   TC-ACCG-0120  LIVE: today's trade is refused before any order, the group stays empty
#   TC-ACCG-0121  PAPER + LIVE: the paper book trades the day alone, nothing at the broker
#   TC-ACCG-0122  Icefield's second condor (new sold legs) is refused; the running group is untouched
#   TC-ACCG-0123  the same in PAPER: it opens as usual
#   TC-ACCG-0124  the adjustment buy is marked as one while it is placed, and only then
# Run on its own:  cd backend/app/engine/ic && python3 -m pytest -q test_ic_account_guard.py
import sys
from datetime import date
from contextlib import contextmanager
from types import SimpleNamespace

import pytest
import test_ic_group_manager as H
from test_ic_group_manager import GM, _e2e, make_mgr, make_selection, clean      # noqa: F401  (clean = autouse fixture)
from test_ic4_icefield import H_ON, _Cfg, _both_stopped, _ic4_cfg, _mgr, clock   # noqa: F401
from test_ic_open_guard import LTPStore, ledger                               # noqa: F401  (ledger = autouse fixture)
from ic_live_core import L_CLOSED, L_OPEN, G_OPEN


def _live_day(clock, **cfg):
    """A LIVE group of the Icefield settings with a chain the adjustment and the second condor can pick from."""
    _Cfg.strategy = _ic4_cfg(**cfg)
    m, ex = make_mgr()
    m._clock = lambda: clock[0]

    def provider():
        ce = [(24300, "X24300CE", 80.0), (24350, "X24350CE", 70.0), (24800, "X24800CE", 3.5)]
        pe = [(24000, "X24000PE", 79.0), (23950, "X23950PE", 68.0), (23300, "X23300PE", 3.6)]
        for _k, s, p in ce + pe:
            ex.ltp[s] = p
            LTPStore.set(s, p)
        return date(2026, 7, 30), ce, pe, {s: 30 + i for i, (_k, s, _p) in enumerate(ce + pe)}
    m.attach_chain_provider(provider)
    return m, ex


@pytest.fixture
def guard(monkeypatch):
    """The state is on; what was asked, and whether an adjustment is being placed."""
    g = SimpleNamespace(on=True, asked=[], adjusting=False)

    def refuse(sid, what="", then=""):
        g.asked.append((sid, what, then))
        return "no new trades today (set at 11:42 by the loss limit)" if g.on else None

    @contextmanager
    def adjustment():
        g.adjusting = True
        try:
            yield
        finally:
            g.adjusting = False
    monkeypatch.setattr(sys.modules["app.risk"], "account_guard",
                        SimpleNamespace(refuse=refuse, adjustment=adjustment), raising=False)
    return g


def test_tc_accg_0120_live_entry_refused(monkeypatch, guard):
    m, kite = _e2e(monkeypatch)
    monkeypatch.setattr(m, "_paper_fallback_allowed", lambda: False)
    assert m.enter_day(make_selection(), mode="LIVE") is False
    assert not kite.events and not H.DB["live"] and not H.DB["paper"]
    assert not m.has_open_group() and len(guard.asked) == 1


def test_tc_accg_0121_paper_live_trades_paper_alone(monkeypatch, guard):
    m, kite = _e2e(monkeypatch)
    monkeypatch.setattr(m, "_paper_fallback_allowed", lambda: True)
    assert m.enter_day(make_selection(), mode="LIVE")
    assert m.is_paper() and m.current_group().state == G_OPEN
    assert not kite.events and len(H.DB["paper"]) == 4 and not H.DB["live"]
    assert "paper book" in guard.asked[0][2]


def test_tc_accg_0122_second_condor_refused(clock, guard):
    guard.on = False
    m, ex = _live_day(clock, second_condor=H_ON)
    assert m.enter_day(make_selection(), mode="LIVE")
    g = m.current_group()
    _both_stopped(m, ex, g, clock)
    assert m.second_pending()
    guard.on, n0 = True, len(ex.orders)
    clock[0] = int(m._second["due"])
    for i in range(3):
        m.process_due(int(clock[0]) + i)
    after = ex.orders[n0:]
    assert not [o for o in after if o[0] == "SELL_ENTRY"] and not [x for x in g.legs if x.endswith("N")]
    # what the running group does by itself goes on: L2's own adjustment is bought, the wings that hedge nothing are sold
    assert [(o[0], o[1]) for o in after if o[0] == "BUY_ENTRY"] == [("BUY_ENTRY", "X24000PE")]
    assert g.legs["L1A"].state == L_OPEN and g.legs["L2A"].state == L_OPEN and g.legs["L3"].exit_reason == "HEDGE_FLAT"
    assert not m.second_pending()                                       # and it does not ask again
    assert [a[1] for a in guard.asked].count("the second condor") == 1


def test_tc_accg_0123_paper_second_condor_opens(clock, guard):
    m, ex, g = _mgr(_ic4_cfg(second_condor=H_ON), clock)                # PAPER
    _both_stopped(m, ex, g, clock)
    clock[0] = int(m._second["due"])
    m.process_due(int(clock[0]))
    assert all(g.legs[x].state == L_OPEN for x in ("L1N", "L2N", "L3N", "L4N")) and not guard.asked


def test_tc_accg_0124_adjustment_is_marked(clock, guard):
    guard.on = False
    m, ex = _live_day(clock)
    seen = []
    real = m._place_and_confirm
    m._place_and_confirm = lambda leg: (seen.append((leg.leg_id, guard.adjusting)), real(leg))[1]
    assert m.enter_day(make_selection(), mode="LIVE")
    g = m.current_group()
    guard.on = True
    _both_stopped(m, ex, g, clock)
    assert g.legs["L1"].state == L_CLOSED and g.legs["L1A"].state == L_OPEN
    assert [x for x in seen if x[1]] == [("L1A", True)] and guard.adjusting is False
