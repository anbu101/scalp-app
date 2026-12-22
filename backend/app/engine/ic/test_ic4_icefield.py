# backend/app/engine/ic/test_ic4_icefield.py — fence IC4_ICEFIELD_20261211
#
# Icefield (IC_V4) = Icarus (IC_V2) + the 10-11 Dec 2026 study's picks:
#   A  put adjustment target 80%  (config only)
#   D  no adjustment / second condor on an opening-drop day  (IC2_OPEN_DROP_ADJ code)
#   H  second condor once BOTH condor shorts are stopped (+30 min, by 14:00)
#   R  RSI hold: a short reaching its stop while NIFTY's 1-minute RSI runs
#      against it is held; the broker GTT sits at the 55% backstop.
#   TC-IC4-0001  RSI: Wilder series (first change seeds), all-up 100, all-down 0
#   TC-IC4-0002  RSI: stretched() — call ≥ level, put ≤ 100-level, no reading → False
#   TC-IC4-0003  LiveRSI: previous-session seed, closed minutes only, LTP stands in
#                for the candle that just closed, never raises
#   TC-IC4-0004  R live: stop touched with RSI stretched → held (alert); the
#                backstop still closes it
#   TC-IC4-0005  R live: RSI eases with the premium still over the stop → late stop
#   TC-IC4-0006  R live: RSI eases with the premium under the stop → stop restored,
#                the next touch stops as normal
#   TC-IC4-0007  R live: RSI not stretched, or before 09:30 → normal stop
#   TC-IC4-0008  R live: the broker GTT of a held-able short is placed at the backstop;
#                a re-pinned (MTC) short and IC_V2 keep their stop
#   TC-IC4-0009  H live: both shorts stopped → second condor at +30 min, legs L1N..L4N,
#                no target, partners L1N↔L2N, no adjustment from its stops, once a day
#   TC-IC4-0010  H live: no second condor on an opening-drop day or past the cutoff
#   TC-IC4-0011  H live: the waiting second condor survives a same-day restart
#   TC-IC4-0012  H live: its shorts never take the contract of the day's adjustment buy
#   ── IC4_ED2_20261213 ── T: trailing target on the adjustment buy (paper/live)
#   TC-IC4-0014  the ·ADJ buy has no fixed target, arms at +75 % of entry on a minute
#                close, closes (TP) at the first minute close 25 % under the best;
#                the trail state survives a persist / restore
#   ── IC_TRAIL_VIEW_20261222 ── (TD-319)
#   TC-IC4-0214  what the Dashboard and the Fleet report read of T: a new high moves the high AND the SL together
#   TC-IC4-0219  (DEF-235) a high made after the start survives a restart, so the SL does not loosen
#   TC-IC4-0013  a tick reaches EVERY open leg on that instrument (not just the first)
# Run: cd backend/app/engine/ic && python3 -m pytest -q test_ic4_icefield.py
import time as _real_time
import types
from datetime import date, datetime, timedelta, timezone

import pytest

from test_ic_group_manager import (       # noqa: F401  (clean = autouse fixture)
    clean, _Cfg, ALERTS, GM, LTPStore, DB, make_mgr, make_selection, _v2_cfg,
)
from ic_live_core import L_OPEN, L_CLOSED
import ic_carry_store
import ic_rsi

IST = timezone(timedelta(hours=5, minutes=30))
T0 = int(datetime(2026, 7, 30, 11, 0, 0, tzinfo=IST).timestamp())   # = the suite's pinned _now_ist


@pytest.fixture
def clock(monkeypatch):
    """One wall clock for the manager: time.time() inside the module and
    m._clock. Starts at the suite's pinned 11:00 IST."""
    now = [float(T0)]
    fake = types.SimpleNamespace(**{k: getattr(_real_time, k) for k in dir(_real_time) if not k.startswith("_")})
    fake.time = lambda: now[0]
    monkeypatch.setattr(GM, "time", fake)
    monkeypatch.setattr(GM, "_now_ist", lambda: datetime.fromtimestamp(now[0], tz=GM.IST))
    return now


RSI_ON = {"enabled": True, "rsi_level": 70, "rsi_period": 14, "backstop_pct": 55,
          "from_time": "09:30", "restore": True}
H_ON = {"enabled": True, "delay_min": 30, "cutoff": "14:00"}


def _ic4_cfg(**extra):
    cfg = _v2_cfg()
    cfg["adjust"]["L2"]["tp_val"] = 80
    cfg.update(extra)
    return cfg


def _chain(ex):
    """A full chain: shorts under the 85 cap, wings under ₹4."""
    def provider():
        ce = [(24300, "X24300CE", 80.0), (24350, "X24350CE", 70.0), (24800, "X24800CE", 3.5)]
        pe = [(24000, "X24000PE", 79.0), (23950, "X23950PE", 68.0), (23300, "X23300PE", 3.6)]
        tokens = {"X24300CE": 31, "X24350CE": 35, "X24800CE": 33,
                  "X24000PE": 32, "X23950PE": 36, "X23300PE": 34}
        for _k, s, p in ce + pe:
            ex.ltp[s] = p
            LTPStore.set(s, p)
        return date(2026, 7, 30), ce, pe, tokens
    return provider


def _mgr(cfg, now, rsi=None):
    _Cfg.strategy = cfg
    m, ex = make_mgr()
    m._clock = lambda: now[0]
    m.attach_chain_provider(_chain(ex))
    if rsi is not None:
        m.attach_rsi_provider(lambda ts: rsi[0])
    assert m.enter_day(make_selection(), mode="PAPER")
    return m, ex, m.current_group()


# ── RSI maths ────────────────────────────────────────────────────────────
def test_tc_ic4_0001_wilder_series():
    s = ic_rsi.wilder_rsi_series([10, 11, 12, 13], 14)
    assert s[0] is None and s[1:] == [100.0, 100.0, 100.0]
    assert ic_rsi.wilder_rsi_series([10, 9, 8], 14)[1:] == [0.0, 0.0]
    # first change seeds both averages: +1 then -1 at period 2 → ag=.5 al=.5 → 50
    assert ic_rsi.wilder_rsi_series([10, 11, 10], 2)[2] == pytest.approx(50.0)


def test_tc_ic4_0002_stretched():
    assert ic_rsi.stretched(70, "CE", 70) and not ic_rsi.stretched(69.9, "CE", 70)
    assert ic_rsi.stretched(30, "PE", 70) and not ic_rsi.stretched(30.1, "PE", 70)
    assert not ic_rsi.stretched(None, "CE", 70)


def test_tc_ic4_0003_live_rsi():
    now = [T0 + 125.0]                     # 11:02:05 — 11:00 and 11:01 have closed
    prev = [100.0 + i for i in range(200)]
    today = [(T0, 400.0), (T0 + 60, 401.0), (T0 + 120, 402.0)]   # 11:02 still forming
    r = ic_rsi.LiveRSI(None, clock=lambda: now[0], fetch_prev=lambda: prev,
                       fetch_today=lambda: today, spot_ltp=lambda: 399.0)
    assert r.rsi_for_candle(T0 + 60) == pytest.approx(100.0)      # rising all the way
    assert r.rsi_for_candle(T0 + 120) is None                       # not closed yet
    assert r._seed == prev[-ic_rsi.SEED_MINUTES:]
    assert all(t + 60 <= now[0] for t, _c in r._today)
    now[0] = T0 + 181.0                    # 11:02 just closed, Kite has not got it yet
    r._last_fetch = now[0]                 # (no refresh inside REFRESH_S)
    assert r.rsi_for_candle(T0 + 120) < 100.0                       # the LTP 399 stood in
    bad = ic_rsi.LiveRSI(None, clock=lambda: now[0], fetch_prev=lambda: 1 / 0,
                         fetch_today=lambda: 1 / 0, spot_ltp=lambda: 1 / 0)
    assert bad.rsi_for_candle(T0) is None


# ── R: RSI hold (live manager, paper) ────────────────────────────────────
def test_tc_ic4_0004_held_then_backstop(clock):
    rsi = [75.0]
    m, ex, g = _mgr(_ic4_cfg(rsi_hold=RSI_ON), clock, rsi)
    l1 = g.legs["L1"]
    stop, back = l1.sl, m._rt["L1"]["backstop"]
    assert back == pytest.approx(84.15 * 1.55, abs=0.05) and back > stop
    m.on_tick(11, stop + 0.5)
    assert l1.state == L_OPEN and m._rt["L1"]["rsi_held"]
    assert "IC_RSI_HOLD" in ALERTS
    m.on_tick(11, back - 0.5)              # under the backstop: still held
    assert l1.state == L_OPEN
    m.on_tick(11, back + 0.5)
    assert l1.state == L_CLOSED and l1.exit_reason == "SL"


def test_tc_ic4_0005_late_stop(clock):
    rsi = [75.0]
    m, ex, g = _mgr(_ic4_cfg(rsi_hold=RSI_ON), clock, rsi)
    l1 = g.legs["L1"]
    m.on_tick(11, l1.sl + 1)
    assert m._rt["L1"]["rsi_held"]
    clock[0] += 60
    m.on_tick(11, l1.sl + 2)               # the next minute closes over the stop
    rsi[0] = 60.0                          # RSI eases
    clock[0] += 60
    m.process_due(int(clock[0]))
    assert l1.state == L_CLOSED and l1.exit_reason == "SL"
    assert "L1" in m.pending_view()["adjust"]      # the stop's consequences still fire


def test_tc_ic4_0006_restore(clock):
    rsi = [75.0]
    m, ex, g = _mgr(_ic4_cfg(rsi_hold=RSI_ON), clock, rsi)
    l1 = g.legs["L1"]
    m.on_tick(11, l1.sl + 1)
    clock[0] += 60
    m.on_tick(11, l1.sl - 5)               # back under the stop
    rsi[0] = 60.0
    clock[0] += 60
    m.process_due(int(clock[0]))
    assert l1.state == L_OPEN and not m._rt["L1"]["rsi_held"]
    m.on_tick(11, l1.sl + 1)               # RSI not stretched now → normal stop
    assert l1.state == L_CLOSED


def test_tc_ic4_0007_normal_stop_when_not_stretched(clock):
    m, ex, g = _mgr(_ic4_cfg(rsi_hold=RSI_ON), clock, [55.0])
    m.on_tick(11, g.legs["L1"].sl + 1)
    assert g.legs["L1"].state == L_CLOSED


def test_tc_ic4_0007b_normal_stop_before_hold_from(clock):
    early = dict(RSI_ON, from_time="11:30")          # 11:00 is before "from"
    m, ex, g = _mgr(_ic4_cfg(rsi_hold=early), clock, [90.0])
    m.on_tick(11, g.legs["L1"].sl + 1)
    assert g.legs["L1"].state == L_CLOSED


def test_tc_ic4_0008_gtt_at_backstop(clock):
    m, ex, g = _mgr(_ic4_cfg(rsi_hold=RSI_ON), clock, [50.0])
    l1 = g.legs["L1"]
    assert m._gtt_stop(l1) == m._rt["L1"]["backstop"]
    l1.mtc_repinned = True
    assert m._gtt_stop(l1) == l1.sl


def test_tc_ic4_0008b_no_rsi_hold_keeps_stop(clock):
    m, ex, g = _mgr(_ic4_cfg(), clock)               # no rsi_hold (IC_V2 shape)
    assert m._gtt_stop(g.legs["L1"]) == g.legs["L1"].sl


# ── H: second condor ─────────────────────────────────────────────────────
def _both_stopped(m, ex, g, clock):
    m.on_tick(11, g.legs["L1"].sl + 1)                 # L1 stop
    ex.ltp["N24100PE"] = 70.0; LTPStore.set("N24100PE", 70.0)   # put under cost: re-pin, not market-out
    clock[0] += 61
    m.process_due(int(clock[0]))                       # L2 → cost, L1A bought
    assert g.legs["L2"].mtc_repinned
    m.on_tick(12, g.legs["L2"].sl + 0.5)               # L2 at cost
    assert g.legs["L2"].state == L_CLOSED


def test_tc_ic4_0009_second_condor_opens(clock):
    m, ex, g = _mgr(_ic4_cfg(second_condor=H_ON), clock)
    _both_stopped(m, ex, g, clock)
    due = int(clock[0]) + 30 * 60
    assert m.second_pending() and m._second["due"] == due
    m.process_due(due - 5)
    assert "L1N" not in g.legs
    clock[0] = due
    m.process_due(due)
    assert "IC_SECOND_OPENED" in ALERTS
    for lid in ("L1N", "L2N", "L3N", "L4N"):
        assert g.legs[lid].state == L_OPEN
    l1n = g.legs["L1N"]
    assert l1n.tp is None and l1n.mtc_partner == "L2N" and g.legs["L2N"].mtc_partner == "L1N"
    # TC-IC4-0012: not the contract of the day's adjustment buy (L1A took 24300 CE)
    assert g.legs["L1A"].symbol == "X24300CE" and l1n.symbol == "X24350CE"
    assert l1n.sl == pytest.approx(70.0 * 1.42, abs=0.05)
    assert sum(1 for r in DB["paper"].values() if str(r.get("trade_class", "")).endswith("N")) == 4
    # its stop moves the partner to cost but arms no adjustment, and no third condor
    m.on_tick(35, l1n.sl + 1)
    assert l1n.state == L_CLOSED
    assert "L1N" not in m.pending_view()["adjust"]
    assert not m.second_pending()


def test_tc_ic4_0010_no_second_on_drop_day_or_past_cutoff(clock):
    m, ex, g = _mgr(_ic4_cfg(second_condor=H_ON), clock)
    m.set_open_drop_block("NIFTY -0.4% from today's open")
    m.on_tick(11, g.legs["L1"].sl + 1)
    clock[0] += 61
    m.process_due(int(clock[0]))
    m.on_tick(12, g.legs["L2"].sl + 0.5)
    assert g.legs["L2"].state == L_CLOSED and not m.second_pending()


def test_tc_ic4_0010b_no_second_past_cutoff(clock):
    late = dict(H_ON, cutoff="11:15")                  # 11:01 + 30 min > 11:15
    m, ex, g = _mgr(_ic4_cfg(second_condor=late), clock)
    _both_stopped(m, ex, g, clock)
    assert not m.second_pending()


def test_tc_ic4_0011_waiting_second_survives_restart(clock):
    m, ex, g = _mgr(_ic4_cfg(second_condor=H_ON), clock)
    _both_stopped(m, ex, g, clock)                         # L1A still open → group open
    due = m._second["due"]
    m._persist_session()
    payload = ic_carry_store.load_session("IC_V2")
    if isinstance(payload, tuple):
        payload = payload[0]
    assert payload["second"] == {"due": due}
    m2, _ex2 = make_mgr()
    m2.restore_session_payload(payload)
    assert m2.second_pending() and m2._second["due"] == due


# ── IC4_ED2_20261213 ── T: trailing target on the adjustment buy
def test_tc_ic4_0014_adjustment_trailing_target(clock):
    cfg = _ic4_cfg()
    cfg["adjust"]["L1"].update({"tp_val": 0, "trail_arm": 75, "trail_pct": 25})
    m, ex, g = _mgr(cfg, clock)
    m.on_tick(11, g.legs["L1"].sl + 1)                 # L1 stop → adjustment armed
    ex.ltp["N24100PE"] = 70.0; LTPStore.set("N24100PE", 70.0)
    clock[0] += 61
    m.process_due(int(clock[0]))                       # L1A bought: X24300CE @ 80
    l1a = g.legs["L1A"]
    assert l1a.state == L_OPEN and l1a.tp is None and l1a.sl == pytest.approx(80 * 0.75, abs=0.05)
    tr = m._rt["L1A"]["trail"]
    assert tr == {"arm": 75.0, "pct": 25.0, "best": 80.0, "armed": False}
    tok = m._rt["L1A"]["token"]

    def minute(ltp):
        clock[0] += 30
        m.on_tick(tok, ltp)                            # the minute's last price
        clock[0] = (int(clock[0]) // 60 + 1) * 60 + 5  # 5 s into the next minute
        m.process_due(int(clock[0]))

    minute(100.0)                                      # best 100 < 140: not armed
    assert l1a.state == L_OPEN and not tr["armed"]
    minute(150.0)                                      # best 150 ≥ 140: armed
    assert l1a.state == L_OPEN and tr["armed"] and tr["best"] == 150.0
    # survives a persist / restore
    m._persist_session()
    payload = ic_carry_store.load_session("IC_V2")
    if isinstance(payload, tuple):
        payload = payload[0]
    assert payload["rt"]["L1A"]["trail"]["armed"] is True and payload["rt"]["L1A"]["trail"]["best"] == 150.0
    minute(120.0)                                      # 120 > 112.5: still on
    assert l1a.state == L_OPEN
    minute(110.0)                                      # 110 ≤ 112.5 → closed, reason TP
    assert l1a.state == L_CLOSED and l1a.exit_reason == "TP"
    assert "IC_ADJ_TRAIL" in ALERTS


# ── IC_TRAIL_VIEW_20261222 ── (TD-319) the reading the two pages show
def test_tc_ic4_0214_trail_view_moves_high_and_sl_together(clock):
    cfg = _ic4_cfg()
    cfg["adjust"]["L1"].update({"tp_val": 0, "trail_arm": 75, "trail_pct": 25})
    m, ex, g = _mgr(cfg, clock)
    m.on_tick(11, g.legs["L1"].sl + 1)
    ex.ltp["N24100PE"] = 70.0; LTPStore.set("N24100PE", 70.0)
    clock[0] += 61
    m.process_due(int(clock[0]))                       # L1A bought @ 80: starts at 140
    l1a, tok = g.legs["L1A"], m._rt["L1A"]["token"]
    view = lambda: (lambda v: (v["armed"], v["high"], v["sl"]))(m.trail_view("L1A"))   # noqa: E731

    def minute(ltp):
        clock[0] += 30
        m.on_tick(tok, ltp)
        clock[0] = (int(clock[0]) // 60 + 1) * 60 + 5
        m.process_due(int(clock[0]))

    assert m.trail_view("L1A") == {"armed": False, "high": 80.0, "arm_at": 140.0, "sl": None, "arm_pct": 75.0, "give_pct": 25.0}
    minute(100.0)
    assert view() == (False, 100.0, None)              # a new high before the start: shown, no SL yet
    minute(150.0)
    assert view() == (True, 150.0, 112.5)
    minute(200.0)
    assert view() == (True, 200.0, 150.0)              # a new high: both move
    minute(180.0)
    assert view() == (True, 200.0, 150.0)              # a lower close: neither moves
    before = dict(m._rt["L1A"]["trail"])
    m.trail_view("L1A")
    assert m._rt["L1A"]["trail"] == before             # reading changes nothing
    assert m.trail_view("L2") is None and m.trail_view("NOPE") is None   # a leg with no trail
    l1a.carried = True
    assert m.trail_view("L1A") is None                 # carried: the engine no longer trails it
    l1a.carried = False
    minute(150.0)                                      # 150 <= 150: closed AT the SL shown
    assert l1a.state == L_CLOSED and l1a.exit_reason == "TP" and m.trail_view("L1A") is None


# ── IC_TRAIL_VIEW_20261222 ── (DEF-235) a high made after the start is on disk at once
def test_tc_ic4_0219_restart_keeps_the_latest_high(clock, monkeypatch):
    cfg = _ic4_cfg()
    cfg["adjust"]["L1"].update({"tp_val": 0, "trail_arm": 75, "trail_pct": 25})
    m, ex, g = _mgr(cfg, clock)
    m.on_tick(11, g.legs["L1"].sl + 1)
    ex.ltp["N24100PE"] = 70.0; LTPStore.set("N24100PE", 70.0)
    clock[0] += 61
    m.process_due(int(clock[0]))
    tok = m._rt["L1A"]["token"]

    def minute(ltp):
        clock[0] += 30
        m.on_tick(tok, ltp)
        clock[0] = (int(clock[0]) // 60 + 1) * 60 + 5
        m.process_due(int(clock[0]))

    minute(150.0)                                      # started: SL 112.50
    minute(200.0)                                      # a new high: SL 150
    payload = ic_carry_store.load_session("IC_V2")
    if isinstance(payload, tuple):
        payload = payload[0]
    m2, _ex2 = make_mgr()                              # the app restarts
    assert m2.restore_session_payload(payload)
    v = m2.trail_view("L1A")
    assert (v["armed"], v["high"], v["sl"]) == (True, 200.0, 150.0)
    saves = []
    monkeypatch.setattr(m, "_persist_session", lambda: saves.append(1))
    minute(180.0)                                      # no new high: nothing to save
    assert saves == [] and g.legs["L1A"].state == L_OPEN


def test_tc_ic4_0014b_no_trail_keys_no_trail(clock):
    m, ex, g = _mgr(_ic4_cfg(), clock)
    m.on_tick(11, g.legs["L1"].sl + 1)
    ex.ltp["N24100PE"] = 70.0; LTPStore.set("N24100PE", 70.0)
    clock[0] += 61
    m.process_due(int(clock[0]))
    assert g.legs["L1A"].state == L_OPEN and m._rt["L1A"]["trail"] is None


def test_tc_ic4_0013_tick_reaches_every_leg_on_the_token(clock):
    m, ex, g = _mgr(_ic4_cfg(), clock)
    m._rt["L3"]["token"] = 11                          # force L3 (long) onto L1's token
    m.on_tick(11, g.legs["L1"].sl + 1)
    assert g.legs["L1"].state == L_CLOSED              # the short behind it still saw the tick
