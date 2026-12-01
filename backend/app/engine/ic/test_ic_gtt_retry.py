# backend/app/engine/ic/test_ic_gtt_retry.py — fence DAY2_FEED_20261201
#
# 1 Dec 2026, Icarus LIVE (Dhivakar): L1's SL GTT failed at entry (a stale
# stored price read "already through the stop") and nothing tried again — L1
# rode on the tick check alone until its stop hit at 09:29. The GTT monitor
# now re-places a failed short's SL GTT, at most once a minute.
#   TC-ICGR-0001  failed SL GTT at entry → remembered; retried on the next
#                 sweep; not again inside 60 s; placed once Kite accepts it;
#                 IC_GTT_RETRY_OK alert; nothing left to retry
#   TC-ICGR-0002  the retry survives a same-day restart (session file)
#   TC-ICGR-0003  a leg that is exiting gets no retry; a GTT that lands while
#                 the leg starts closing is cancelled at once, never kept
#   TC-ICGR-0004  carried legs and PAPER are never retried
#   TC-ICGR-0005  an MTC re-pin replaces every GTT → the retry list is cleared
#   TC-ICGR-0006  end to end through the router + fake Kite: the GTT monitor's
#                 sweep re-places both shorts' stops after Kite recovers
# Run: cd backend/app/engine/ic && python3 -m pytest -q test_ic_gtt_retry.py
from test_ic_group_manager import (       # noqa: F401  (clean = autouse fixture)
    clean, _Cfg, DB, ALERTS, GM, LTPStore, make_mgr, make_selection, _v2_cfg,
    _chain_provider_stub, fast_forward, FakeExecutor, TEST_SID, GMON, _entered, _e2e,
    L1S, L2S,
)
from ic_live_core import L_OPEN, L_CLOSED
import ic_carry_store


class Clock:
    def __init__(self, t=1_796_000_000.0):
        self.t = t

    def __call__(self):
        return self.t


def _live_failed(cfg=None):
    _Cfg.strategy = cfg or _v2_cfg()
    m, ex = make_mgr()
    m._clock = Clock()
    ex.fail_sl_only = True
    assert m.enter_day(make_selection(), mode="LIVE")
    g = m.current_group()
    return m, ex, g


def test_tc_icgr_0001_failed_gtt_is_retried_until_placed():
    m, ex, g = _live_failed()
    for lid in ("L1", "L2"):
        rt = m.leg_runtime(lid)
        assert rt["gtt_ids"] == [] and rt["gtt_retry"] == [g.legs[lid].qty]
    assert ALERTS.count("IC_GTT_FAIL") == 2
    calls = []
    orig = ex.place_gtt_sl_only_short

    def counted(**k):
        calls.append(k["symbol"])
        return orig(**k)
    ex.place_gtt_sl_only_short = counted

    assert m.retry_failed_protection() == 0          # Kite still refuses (next sweep)
    assert len(calls) == 2 and m.leg_runtime("L1")["gtt_retry"]
    m._clock.t += 30
    assert m.retry_failed_protection() == 0 and len(calls) == 2   # not inside 60 s
    ex.fail_sl_only = False
    m._clock.t += 31
    assert m.retry_failed_protection() == 2          # both placed
    for lid in ("L1", "L2"):
        rt = m.leg_runtime(lid)
        assert len(rt["gtt_ids"]) == 1 and rt["gtt_retry"] == []
        assert ex.gtts[rt["gtt_ids"][0]]["sl"] == g.legs[lid].sl
    assert ALERTS.count("IC_GTT_RETRY_OK") == 2
    m._clock.t += 120
    assert m.retry_failed_protection() == 0 and len(calls) == 4   # nothing left


def test_tc_icgr_0002_retry_survives_restart():
    m, ex, g = _live_failed()
    payload = ic_carry_store.load_session(TEST_SID)
    assert payload["rt"]["L1"]["gtt_retry"] == [g.legs["L1"].qty]
    ex2 = FakeExecutor()
    m2, _ = make_mgr(ex2)
    m2._clock = Clock()
    assert m2.restore_session_payload(payload) is not False
    assert m2.leg_runtime("L1")["gtt_retry"] == [g.legs["L1"].qty]
    assert m2.retry_failed_protection() == 2
    assert all(len(m2.leg_runtime(l)["gtt_ids"]) == 1 for l in ("L1", "L2"))


def test_tc_icgr_0003_exiting_leg_and_late_gtt():
    m, ex, g = _live_failed()
    ex.fail_sl_only = False
    m._rt["L1"]["_exiting"] = True                   # a stop exit is running
    m._rt["L2"]["_exiting"] = True
    assert m.retry_failed_protection() == 0 and ex.gtts == {}
    m._rt["L1"]["_exiting"] = False
    m._rt["L2"]["_exiting"] = False

    orig = ex.place_gtt_sl_only_short

    def closing_meanwhile(**k):                      # the tick stop starts closing L1
        gid = orig(**k)
        if k["symbol"] == g.legs["L1"].symbol:
            m._rt["L1"]["_exiting"] = True
        return gid
    ex.place_gtt_sl_only_short = closing_meanwhile
    m._clock.t += 61
    m.retry_failed_protection()
    assert m.leg_runtime("L1")["gtt_ids"] == []      # never attached to the closing leg
    assert not any(x["symbol"] == g.legs["L1"].symbol for x in ex.gtts.values())   # cancelled


def test_tc_icgr_0004_carried_and_paper_not_retried():
    m, ex, g = _live_failed()
    ex.fail_sl_only = False
    for lid in ("L1", "L2"):
        g.legs[lid].carried = True
    assert m.retry_failed_protection() == 0 and ex.gtts == {}


def test_tc_icgr_0004b_paper_not_retried():
    _Cfg.strategy = _v2_cfg()
    mp, exp = make_mgr()
    assert mp.enter_day(make_selection(), mode="PAPER")
    mp._rt["L1"]["gtt_retry"] = [65]
    assert mp.retry_failed_protection() == 0 and exp.gtts == {}


def test_tc_icgr_0005_mtc_repin_clears_retry():
    m, ex, g = _live_failed()
    m.attach_chain_provider(_chain_provider_stub(ex))
    ex.fail_sl_only = False
    ex.ltp[g.legs["L1"].symbol] = 45.0; LTPStore.set(g.legs["L1"].symbol, 45.0)
    m.on_backstop_leg_exit(leg_id="L2", exit_price=111.0, reason="SL")
    fast_forward(m)                                  # MTC re-pins L1 at cost
    assert g.legs["L1"].mtc_repinned
    rt = m.leg_runtime("L1")
    assert rt["gtt_retry"] == [] and len(rt["gtt_ids"]) == 1
    m._clock.t += 120
    n = len(ex.gtts)
    m.retry_failed_protection()
    assert len(ex.gtts) == n                         # no second stop on L1


def test_tc_icgr_0006_monitor_sweep_replaces_stops_e2e(monkeypatch):
    m, kite = _e2e(monkeypatch)
    kite.gtt_fail = True                             # Kite refuses GTTs at entry
    assert m.enter_day(make_selection(), mode="LIVE")
    g = m.current_group()
    assert kite.active_gtts() == []
    assert "IC_GTT_FAIL" in ALERTS
    kite.gtt_fail = False
    GMON.ICGTTMonitor(m.executor, m)._sweep()
    assert sorted(x["symbol"] for x in kite.active_gtts()) == [L2S, L1S]
    assert all(abs(x["limit"] / x["trigger"] - 1.05) < 0.002 for x in kite.active_gtts())
    assert g.legs["L1"].state == L_OPEN and g.legs["L2"].state == L_OPEN
    GMON.ICGTTMonitor(m.executor, m)._sweep()
    assert len(kite.active_gtts()) == 2              # no duplicates


if __name__ == "__main__":
    import os
    import subprocess
    import sys
    here = os.path.dirname(os.path.abspath(__file__))
    env = dict(os.environ, PYTHONPATH=os.pathsep.join([os.path.abspath(os.path.join(here, "..", "..", "..")), "."]))
    rc = 0
    for f in (os.path.basename(__file__), "test_ic_group_manager.py"):
        r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", f],
                           cwd=here, env=env)
        rc = rc or r.returncode
    sys.exit(rc)
