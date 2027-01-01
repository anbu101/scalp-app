# backend/app/api/test_standard_view_routes.py
#
# ── UI_SAY_IT_20261225 ── (TD-356) guard: no strategy route tells a standard licence a rule.
#
# Every strategy state route is called for real (fake manager / engine / book behind it, everything
# filled in: a position, closed trades, levels, a queued order), once as an admin and once as a
# standard licence, and the whole standard answer is walked. It fails on
#   * a field that is a rule: a parameter, stop, target, trail, time rule, signal value, broker trigger;
#   * a text that names one: an exit reason, a document name, a clock time, an engine's own words;
#   * a field nobody listed in standard_view.KEEP (so a field added to a route later stays out);
#   * a loss of what is the user's own: contract, side, quantity, entry, price now, P&L, times.
# The admin's answer must be the route's own, with every rule field in it.
# Route functions are called directly (no TestClient: build-Mac httpx pin). Made-up contracts and prices.
#
#   python3 scripts/run_suites.py backend/app/api/test_standard_view_routes.py

import glob
import os
import re
import sqlite3
import sys
import tempfile
import time
from types import SimpleNamespace as NS

from app.license import license_state

FAILS, N = [], [0]


def check(name, cond, detail=""):
    N[0] += 1
    print(f"  {'PASS' if cond else 'FAIL'}  {name}" + (f"  [{str(detail)[:600]}]" if detail and not cond else ""))
    if not cond:
        FAILS.append(name.split(" ", 1)[0])


_real_level = license_state.ui_level


def _raise():
    raise RuntimeError("no licence file")


def as_(level, fn):
    license_state.ui_level = _raise if level == "unreadable" else (lambda: level)
    try:
        return fn()
    finally:
        license_state.ui_level = _real_level


NOW = int(time.time())
TMP = tempfile.mkdtemp(prefix="stdview_")
CE, PE, FAR_CE, FAR_PE = "NIFTY26N1723500CE", "NIFTY26N1723300PE", "NIFTY26N1724200CE", "NIFTY26N1722600PE"

# ── the generic trade tables, one file ─────────────────────────────────────────────────────────────
import app.db.sqlite as SQ                                                             # noqa: E402

BOOK = os.path.join(TMP, "book.db")
_con = sqlite3.connect(BOOK, isolation_level=None, check_same_thread=False)
_con.row_factory = sqlite3.Row
_con.executescript("""
CREATE TABLE paper_trades (paper_trade_id TEXT, strategy_name TEXT, trade_mode TEXT, symbol TEXT, side TEXT,
  trade_direction TEXT, qty INTEGER, lots INTEGER, entry_price REAL, exit_price REAL, exit_reason TEXT,
  entry_time INTEGER, exit_time INTEGER, candle_ts INTEGER, state TEXT, sl_price REAL, tp_price REAL,
  pnl_value REAL, total_charges REAL, net_pnl REAL, group_id TEXT, trade_class TEXT);
CREATE TABLE trades (trade_id TEXT, strategy_id TEXT, slot TEXT, symbol TEXT, trade_direction TEXT, qty INTEGER,
  entry_price REAL, exit_price REAL, exit_reason TEXT, entry_time INTEGER, exit_time INTEGER, state TEXT,
  group_id TEXT, trade_class TEXT);
""")
SQ.get_conn = lambda: _con


def paper(sid, gid, cls, sym, direction, ent, ext, reason):
    qty, side = 650, sym[-2:]
    g = None if ext is None else ((ent - ext) if direction == "SHORT" else (ext - ent)) * qty
    _con.execute("INSERT INTO paper_trades VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                 (f"{sid}{gid}{cls}{ext}", sid, "PAPER", sym, side, direction, qty, 10, ent, ext, reason, NOW - 900,
                  None if ext is None else NOW - 60, NOW - 900, "OPEN" if ext is None else "CLOSED", ent * .8, ent * 1.6,
                  g, 50.0, None if g is None else g - 50.0, gid, cls))


for _sid, _gid, _why in (("ORB_V1", "ORB", "TARGET"), ("EMC_V1", "EMC", "SL"), ("BRK_V1", "09:25", "OCO_SL"), ("BB_V3", "BB3", "SL"),   # ── BB3_PAPER_20261226 ──
                         ("SNX_V1", "SNX", "SL")):   # ── SNX_V1_20261228 ──
    paper(_sid, _gid, "", CE, "LONG", 170.0, 150.0, _why)
    paper(_sid, _gid, "", PE, "LONG", 175.0, None, None)
for _cls, _sym, _d, _e, _x, _why in (("CE", CE, "SHORT", 80.0, 40.0, "NEXT_OPEN"), ("PE", PE, "SHORT", 75.0, 105.0, "SL"),
                                     ("CW", FAR_CE, "LONG", 4.0, 1.0, "NEXT_OPEN"), ("PW", FAR_PE, "LONG", 4.0, 1.0, "NEXT_OPEN"),
                                     ("PEA", PE, "LONG", 105.0, 120.0, "ADJ_TRAIL")):
    paper("IC_V2", "IC-20261117-c1", _cls, _sym, _d, _e, _x, _why)
    if _cls != "PEA":
        paper("TSG_V1", None, _cls, _sym, _d, _e, _x, "IV_SL" if _cls == "PE" else "MTM_BANK")

# ── fakes: the live objects each route reads ───────────────────────────────────────────────────────
import app.api.brk_v1_state_routes as BRK                                              # noqa: E402
import app.api.closed_recent_routes as CR                                              # noqa: E402
import app.api.emc_state_routes as EMC                                                 # noqa: E402
import app.api.ha_state_routes as HA                                                   # noqa: E402
import app.api.ic_state_routes as IC                                                   # noqa: E402
import app.api.orb_state_routes as ORB                                                 # noqa: E402
import app.api.scalp_v1_state as S1                                                    # noqa: E402
import app.api.scalp_v3_state_routes as S3                                             # noqa: E402
import app.api.scalpv5_state_routes as S5                                              # noqa: E402
import app.api.selection_routes as SEL                                                 # noqa: E402
import app.api.tma2_state_routes as TMA2                                               # noqa: E402
import app.api.tma_state_routes as TMA                                                 # noqa: E402
import app.api.trade_state_routes as TS                                                # noqa: E402
import app.api.tsg_v1_state_routes as TSG1                                             # noqa: E402
import app.api.tsg_v2_state_routes as TSG2                                             # noqa: E402
import app.api.vet_state_routes as VET                                                 # noqa: E402
import app.engine.brk.brk_runtime as BRK_RT                                            # noqa: E402
import app.engine.emc.emc_runtime as EMC_RT                                            # noqa: E402
import app.engine.ic.ic_runtime as IC_RT                                               # noqa: E402
import app.engine.orb.orb_runtime as ORB_RT                                            # noqa: E402
import app.engine.tma.tma_selection_loop as TMA_L                                      # noqa: E402
import app.engine.tma2.tma2_selection_loop as TMA2_L                                   # noqa: E402
import app.engine.tsg.tsg_runtime as TSG_RT                                            # noqa: E402
import app.engine.vet.vet_selection_loop as VET_L                                      # noqa: E402
from app.engine.tma.tma_common import TMARepo                                          # noqa: E402
from app.engine.tma2.tma2_common import TMA2Repo                                       # noqa: E402
from app.engine.vet.vet_common import VetRepo                                          # noqa: E402

CR._db_path = IC._ic_db_path = lambda: BOOK
CR.CACHE_TTL_S = 0

# Outrider
_orb_day = NS(guard=NS(frozen=False), refused=None, orb_high=23410.0, orb_low=23330.0, _eod_min=780, _block_min=720,
              prefix=[NS(ts=NOW - 60, close=23415.0)], day_trades=1, side_trades={"CE": 1, "PE": 0}, dropped_open=1,
              dropped_budget=2, dropped_block=0, pending_side="PE", consumed_sigs=3)
_orb = NS(day=_orb_day, mode=lambda: "PAPER", day_stats={"entries": 1, "exits": {"TARGET": 1}, "refused": None, "frozen": None},
          cfg=lambda: {"target_value": 60, "sl_points": 0.04, "entry_block_time": "12:00", "eod_square_off": "13:00", "lots": 10,
                       "premium_min": 150, "premium_max": 200, "max_trades_per_day": 2, "max_trades_per_side": 1},
          pos=NS(symbol=PE, side="PE", mode="PAPER", entry_px=175.0, qty=650, lots=10, sl_spot=23424.4, tp_prem=280.0,
                 entry_ts=NOW - 900, row_id="r1"), kill_all=lambda: 1)
_orb_eng = NS(last_poll_ts=NOW - 2, last_spot=23415.0, last_spot_ts=NOW - 2, last_marks={PE: 181.5})
ORB_RT.get_orb_manager, ORB_RT.get_orb_engine = (lambda: _orb), (lambda: _orb_eng)

# Ember, ── EMBER_F_20270101 ── (TD-438) Edition F: a trend put held for real, a trade closed at its stop, the readings of the last minute
import threading                                                                       # noqa: E402
import numpy as _np                                                                    # noqa: E402
from datetime import date as _date                                                     # noqa: E402
from app.engine.emc.ember_core import FLAT_DEFAULTS as _EMC_CFG, NB as _NB, Book as _Book      # noqa: E402
_emc = NS(mode=lambda: "PAPER", day_stats={"entries": 2, "exits": {"SL": 1}, "refused": None},
          cfg=lambda: {"edition": "F", "trade_execution_mode": "PAPER", "lots": 10, "lot_size_n": 0, "lot_size_s": 0, "dte_lot_mult": {"1": 0}, "sensex_expiry_on": True,
                       "pause_on": True, "trend_on": True, "turn_on": True, "trap_on": True, "morning_on": True},
          pos=NS(symbol=PE, side="PE", mode="LIVE", entry_px=175.0, qty=650, lots=10, sl=122.5, tp=None, entry_ts=NOW - 900, sig_ts=NOW - 960,
                 mark=181.5, row_id="r2", leg="trend", carried=False), stop_at_zerodha=lambda: True, close_by_hand=lambda: 1, late=None,
          unsettled=lambda: {"action": "SELL", "symbol": PE, "qty": 650, "entry_ts": NOW - 40, "order": "445566"})
_emc_book = _Book(_EMC_CFG)
_emc_book.bought("pause", 0); _emc_book.sold("pause", -900.0, 70); _emc_book.bought("trend", 1)
_emc_live = NS(cfg=dict(_EMC_CFG), book=_emc_book, u=212.5, quiet=_np.full(_NB, 1.24), loud=_np.full(_NB, 0.35), share=_np.full(_NB, 0.55),
               seen=[(98, "Trend, a call: signal while a trade is open, one trade at a time")], signals=[{"leg": "trend", "side": 1, "m": 85, "last": 85, "done": True, "fails": 0}],
               levels=lambda: {"index_in": 23450.0, "index_now": 23415.0, "index_stop": 23481.88, "index_target": None})
_emc_eng = NS(last_poll_ts=NOW - 2, phase=lambda: "IN_POSITION", over=lambda: False, ready=True, refused=None, spot={"close": 23415.0, "ts": NOW - 60}, lock=threading.RLock(),
              ix="N", why=None, left=2, expiry=_date(2026, 11, 19), size={"lots": 10, "lot": 65, "tag": "base"}, live=_emc_live, read_m=97, answers=97, missed=1,
              picks=[{"at": "10:41", "leg": "trend", "strike": 23500, "asked": 2}], diag={"no_contract": 1}, _stored=lambda ix: 30, waits_for=lambda: None,
              _out_by=lambda p: 346, _m=lambda ts: 85)
EMC_RT.get_emc_manager, EMC_RT.get_emc_engine = (lambda: _emc), (lambda: _emc_eng)

# ── BB3_PAPER_20261226 ── Beacon (TD-370): a call held, a closed one in the book, the day's levels and signals
import app.api.bb3_state_routes as BB3S                                                # noqa: E402
import app.engine.bb_v3.beacon_runtime as BB3_RT                                       # noqa: E402
from datetime import date as _date                                                     # noqa: E402
_bb3 = NS(mode=lambda: "PAPER", day_stats={"entries": 2, "exits": {"SL": 1}, "refused": None},
          cfg=lambda: {"candle_min": 2, "call_bb_k": 1.5, "call_rsi": 70.0, "call_st_len": 7, "call_stop_pct": 15.0, "put_until": "12:30",
                       "guard_from": "10:00", "guard_until": "11:15", "weekend_buy": "15:21", "weekend_sell": "09:20", "eod_square_off": "15:20",
                       "lots": 10},
          pos=NS(symbol=CE, side="CE", mode="PAPER", entry_px=170.0, qty=650, lots=10, sl=144.5, entry_ts=NOW - 900, mark=181.5,
                 row_id="r3", leg="call", carried=False), close_by_hand=lambda: 1, late=None, unsettled=lambda: {"action": "SELL", "symbol": CE, "qty": 650, "entry_ts": NOW - 40, "order": "445566"})   # ── BB3_LIVE_20261229 ── and a real sale nobody has confirmed
_bb3_live = NS(losing={"call": 1, "put": 0, "weekend": 0}, seen=[(625, "call 10:25: signal in the watch-only window, watched")],
               cfg={"guard": {"on": True, "start": "10:00", "end": "11:15"}}, hold={"armed": False},
               lanes=[{"leg": "call", "sigs": [{"sig": 625, "exit": 650}, {"sig": 702, "exit": None}]}],
               levels=lambda: {"r1": 23500.0, "s1": 23300.0, "atr": 210.0, "gap": 0.12})
_bb3_eng = NS(last_poll_ts=NOW - 2, phase=lambda: "IN_POSITION", ready=True, refused=None, spot={"close": 23415.0, "ts": NOW - 60},
              expiry=_date(2026, 11, 24), next_day=_date(2026, 11, 18), day=_date(2026, 11, 17), diag={"no_contract": 1},
              picks=[{"at": "11:42", "leg": "call", "strike": 23400, "asked": 2}], live=_bb3_live)
BB3_RT.get_bb3_manager, BB3_RT.get_bb3_engine = (lambda: _bb3), (lambda: _bb3_eng)

# ── SNX_V1_20261228 ── Sphinx (TD-390): a morning put held, a closed trade in the book, a gauge and an evening reading
import app.api.snx_state_routes as SNXS                                                # noqa: E402
import app.engine.snx_v1.sphinx_runtime as SNX_RT                                      # noqa: E402
_snx = NS(mode=lambda: "PAPER", day_stats={"entries": 2, "exits": {"SL": 1}, "refused": None},
          cfg=lambda: {"trade_execution_mode": "PAPER", "lots": 10, "lot_size": 0, "weekend_on": True, "evening_on": True, "morning_on": True, "break_on": False},
          pos=NS(symbol=PE, side="PE", mode="PAPER", entry_px=175.0, qty=650, lots=10, sl=154.0, tp=306.25, entry_ts=NOW - 900, mark=181.5,
                 row_id="r4", leg="morning", carried=False), close_by_hand=lambda: 1, late=None,   # ── SNX_LIVE_SAFE_20261228 ── and a real sale nobody has confirmed
          unsettled=lambda: {"action": "SELL", "symbol": PE, "qty": 650, "entry_ts": NOW - 40, "order": "445566"})
_snx_live = NS(weekend={"night": True, "days": 3, "trend": "put", "said": "put", "why": None}, moved=-1.31, no_side=0,      # ── SNX_WEEKEND_20261229 ──
               losing={"weekend": 0, "evening": 0, "morning": 1, "break": 0}, seen=[(98, "morning put 10:53: no option at the price")],
               signals=[{"leg": "morning", "side": 1, "m": 98, "done": True}], lv={"r1": 85500.0, "s1": 84700.0}, ur={"S": 812.5},
               evening={"moves": {"S": -0.4, "N": -0.31, "B": -0.35}, "mean": -0.353, "now": 0.0112, "usual": 0.0127, "said": "put", "why": None})
_snx_eng = NS(last_poll_ts=NOW - 2, phase=lambda: "IN_POSITION", ready=True, refused=None, spot={"close": 85123.0, "ts": NOW - 60},
              expiry=_date(2026, 11, 19), next_day=_date(2026, 11, 18), day=_date(2026, 11, 17), diag={"no_contract": 1},
              picks=[{"at": "10:54", "leg": "morning", "strike": 85100, "asked": 2}], live=_snx_live, gauge_x=-1.62, gauge_at=97, answers=92, missed=1,
              past={"S": [1] * 15, "N": [1] * 15, "B": [1] * 15}, gauge_note=lambda: None)
SNX_RT.get_snx_manager, SNX_RT.get_snx_engine = (lambda: _snx), (lambda: _snx_eng)

# Breaker
_sess = lambda tag: NS(spec=NS(tag=tag), ce_sym=CE, pe_sym=PE, sel_prints={"CE": 171.0, "PE": 168.0}, entered=True, done=False)  # noqa: E731
_brk = NS(pos=NS(symbol=PE, side="PE", tag="09:25", entry_px=175.0, sl_px=145.0, tp_px=235.0, qty=650, mode="LIVE", gtt_id="112233"),
          day_results={"09:25": -1250.0}, close_trade=lambda reason: True)
_brk_eng = NS(core=NS(s1=_sess("09:25"), s2=None, guard=NS(frozen=False)),
              status={"day": "2026-11-17", "minute": 612, "frozen": False, "pos": PE})
BRK_RT.get_brk_manager, BRK_RT.get_brk_engine = (lambda: _brk), (lambda: _brk_eng)

# Velvet
_vrepo = VetRepo(os.path.join(TMP, "vet.db"))
_vrepo.ensure_schema()


def _vleg(gid, role, sym, direction, px, **kw):
    row = {"group_id": gid, "leg_role": role, "mode": "PAPER", "direction": direction, "tradingsymbol": sym, "token": 1,
           "instrument_type": sym[-2:], "strike": float(sym[-7:-2]), "expiry": "2026-11-17", "qty": 650, "lots": 10, "lot_size": 65,
           "entry_ts": NOW - 900, "entry_price": px, "entry_order_id": "P1", "signal_bar_ts": NOW - 1200, "condition": 1,
           "leg_action": "SELL"}
    row.update(kw)
    row["id"] = _vrepo.insert_leg(row)
    return row


_vmain, _vwing = _vleg("v1", "MAIN", PE, "SHORT", 144.6), _vleg("v1", "WING", FAR_PE, "LONG", 6.0)
_vold = [_vleg("v0", "MAIN", CE, "SHORT", 120.0), _vleg("v0", "WING", FAR_CE, "LONG", 8.0)]
for _r, _px, _net in ((_vold[0], 100.0, 12700.0), (_vold[1], 5.0, -2050.0)):
    _vrepo.close_leg(_r["id"], exit_ts=NOW - 60, exit_price=_px, exit_reason="SIGNAL_EXIT")
    with sqlite3.connect(_vrepo.db_path) as _c:
        _c.execute("UPDATE vet_trades SET pnl=?, charges=100, net_pnl=? WHERE id=?", (_net + 100, _net, _r["id"]))
VET._repo = lambda: _vrepo
_vmgr = NS(mode="PAPER", frozen=True, freeze_reason="frozen after KILL", wants_wing=True, _day_entries=1,
           quote_fn=lambda s: {PE: 89.85, FAR_PE: 3.1}.get(s),
           cfg={"leg_action": "SELL", "eod_square": False, "_spot": 23415.0, "quantity": {"lots": 10, "lot_size": 65},
                "max_trades_per_day": 2, "entry_cutoff": "14:30", "exit_time": "15:15", "hedge_enabled": True,
                "hedge_max_premium": 4, "premium_min": 30, "sl_pct": 40, "tp_pct": 80},
           pos={"group_id": "v1", "side": "PE", "main": dict(_vmain, sl=202.4, tp=28.9), "wing": _vwing},
           state=lambda: {"mode": "PAPER", "eod_square": False, "hedged": True, "leg_action": "SELL", "kill_block_side": "PE", "dte": 2})
_veng = NS(status=lambda: {"frozen": False, "freeze_reason": None, "warmup_sessions": 10, "warmup_required": 10, "warmup_ok": True,
                           "bars_today": 80, "last_bar_ts": NOW - 300, "flip_guard": "09:15-10:15"},
           latest_signal=lambda: {"bar_ts": NOW - 600, "condition": 1, "in_range": False, "dir_trend": 1, "spot": 23360.0})
VET_L.get_manager, VET_L.get_engine = (lambda: _vmgr), (lambda: _veng)

# Icarus and its family
_icleg = lambda lid, act, typ, sym, px, **k: NS(**dict(dict(                             # noqa: E731
    leg_id=lid, action=act, opt_type=typ, symbol=sym, qty=650, entry_price=px, sl=px * 1.42, tp=None, state="OPEN", exit_price=None,
    exit_reason=None, mtc_repinned=True, wing_fallback=True, carried=True, is_adjust=False, adjust_of=None, entry_date="2026-11-14",
    expiry="2026-11-17", pnl=lambda: None), **k))
_ictrail = {"armed": True, "high": 160.0, "arm_at": 151.81, "sl": 120.0, "arm_pct": 75.0, "give_pct": 25.0}
_icgrp = NS(state="OPEN", mtc_fired=True, double_sl_minute=True, legs={l.leg_id: l for l in (
    _icleg("L1", "SELL", "CE", CE, 80.0),
    _icleg("L2", "SELL", "PE", PE, 75.0, state="CLOSED", exit_price=105.0, exit_reason="SL", pnl=lambda: -19500.0),
    _icleg("L2A", "BUY", "PE", PE, 105.0, is_adjust=True, adjust_of="L2"),
    _icleg("L3", "BUY", "CE", FAR_CE, 4.0), _icleg("L4", "BUY", "PE", FAR_PE, 4.0))})
_ic = NS(_latch_today=lambda: True, current_group=lambda: _icgrp, is_paper=lambda: False, is_adjust_only=lambda: False,
         leg_runtime=lambda lid: {"gtt_ids": ["998877"], "phantom": lid == "L4"}, carry_committed=lambda: True,
         trail_view=lambda lid: dict(_ictrail) if lid == "L2A" else None,
         pending_view=lambda: {"mtc": {"L1": 80.0}, "adjust": {"L2": {"cap": 120}}}, force_square_off_all=lambda reason: 3)
IC_RT.get_ic_manager, IC_RT.get_ic_engine = (lambda sid: _ic), (lambda sid: object())
IC._leg_ltp = lambda sym: ({CE: 62.0, PE: 111.0, FAR_CE: 2.0, FAR_PE: 2.2}[sym], 3)
IC.load_strategy_config = lambda sid: {"trade_execution_mode": "PAPER", "entry_time": "09:18", "exit_time": "15:28",
                                       "exit_mode": "NEXT_OPEN", "next_open_time": "09:16", "expiry_exit_time": "15:20"}


# Tomahawk, Timberwolf
def _tma(repo, table, wk):
    row = lambda gid, d, sym, px, **k: repo.insert_leg(dict(dict(                       # noqa: E731
        group_id=gid, mode="PAPER", direction=d, tradingsymbol=sym, token=1, instrument_type=sym[-2:], trend_side="CE", strike=float(sym[-7:-2]),
        expiry="2026-11-17", qty=650, entry_ts=NOW - 900, entry_price=px, sl=px * 1.4, tp=px * .3, sell_gtt_id="556677"), **k))
    row("TMA-20261117-a1", "SELL", PE, 90.0)
    row("TMA-20261117-a1", "BUY", FAR_PE, 5.0)
    if wk:
        row("TMAK-20261117-b1", "BUY", CE, 130.0, condition="WK")
    for d, sym, a, b in (("SELL", CE, 95.0, 40.0), ("BUY", FAR_CE, 5.0, 1.0)):
        rid = row("TMA-20261116-a0", d, sym, a)
        repo.close_leg(rid, exit_ts=NOW - 60, exit_price=b, exit_reason="XOVER", ambiguous=False, pnl=100.0, charges=20.0, net_pnl=80.0)
    group = {"group_id": "TMA-20261117-a1", "mode": "LIVE", "trade_mode": "POSITIONAL", "trend_side": "CE", "expiry": "2026-11-17",
             "sell": {"symbol": PE, "qty": 650, "entry": 90.0, "sl": 126.0, "tp": 27.0, "gtt_id": "556677"},
             "hedge": {"symbol": FAR_PE, "qty": 650, "entry": 5.0, "fallback": True}, "pos": {"last_close": 23415.0, "last_ts": NOW - 300}}
    m = NS(diag={"signals": 4, "blocked_window": 1}, disabled=False, group=group,
           pending={"sell_symbol": CE, "hedge_symbol": FAR_CE, "fill_ts": NOW + 60})
    if wk:
        m.kick = {"symbol": CE, "qty": 650, "entry": 130.0, "mode": "PAPER", "side": "CE", "entry_ts": NOW - 900, "group_id": "TMAK-20261117-b1"}
        m.kick_pending = {"symbol": CE, "fill_ts": NOW + 60}
    return m, NS(frozen=False, diag={"candles": 60, "signals_emitted": 2, "freeze_reason": "prefix instability"})


_t1, _t2 = TMARepo(os.path.join(TMP, "tma.db")), TMA2Repo(os.path.join(TMP, "tma2.db"))
TMA._repo, TMA2._repo = (lambda: _t1), (lambda: _t2)
_tm1, _tm2 = _tma(_t1, "tma_trades", False), _tma(_t2, "tma2_trades", True)
TMA_L.get_manager, TMA_L.get_signal_engine = (lambda: _tm1[0]), (lambda: _tm1[1])
TMA2_L.get_manager, TMA2_L.get_signal_engine = (lambda: _tm2[0]), (lambda: _tm2[1])

# Tigris, Tigris 2
_tsleg = lambda lid, act, typ, sym, px, mark, **k: dict(dict(                            # noqa: E731
    leg_id=lid, action=act, opt_type=typ, symbol=sym, strike=float(sym[-7:-2]), expiry="2026-11-17", qty=650, state="OPEN", entry_price=px,
    entry_order_id="o1", entry_iv=0.121, iv_threshold=0.161, exit_price=None, exit_reason=None, exit_ts=None, last_mark=mark,
    last_iv=0.133), **k)
_tslegs = [_tsleg("L1", "SELL", "CE", CE, 70.0, 55.0), _tsleg("L2", "SELL", "PE", PE, 68.0, None, state="CLOSED", exit_price=90.0,
           exit_reason="IV_SL"), _tsleg("L3", "BUY", "CE", FAR_CE, 3.0, 2.0), _tsleg("L1ADJ2", "BUY", "PE", PE, 90.0, 97.0),
           _tsleg("NOON", "BUY", "CE", CE, 100.0, 104.0), _tsleg("L1#1", "SELL", "CE", CE, 66.0, 60.0)]
_ts = NS(latched_today=lambda: True, square_off_all=lambda why: 2, _core=NS(
    banks=1, pending=[{"kind": "BANK", "opt_type": "CE", "cap": 120}], post_sl=True, noon_done="bought", spot_ref=23390.0, is_expiry=True),
    snapshot=lambda: {"state": "PARTIAL", "paper": False, "mtm_sl": 35000, "mtm_target": 0, "expiry": "2026-11-17", "day_mtm": 4550.0,
                      "realized": -14300.0, "peak_mtm": 9100.0, "iv_armed_used": True, "skip_reason": None,
                      "legs": {l["leg_id"]: dict(l) for l in _tslegs}})
TSG_RT.get_tsg_manager, TSG_RT.get_tsg_engine = (lambda: _ts), (lambda: object())
TSG_RT.get_tsg2_manager, TSG_RT.get_tsg2_engine = (lambda: _ts), (lambda: object())
TSG1.load_strategy_config = lambda sid: {"trade_execution_mode": "LIVE", "entry_time": "09:16", "exit_time": "15:26", "lots": 10,
                                         "expiry_lots": 5, "mtm_sl": 35000, "mtm_sl_per_lot": 3500, "iv_sl_delta_pts": 4}

# Scala, Scenic, Scribe, Harbor
_slot = NS(active_trade=NS(state="PROTECTED", symbol=CE, buy_price=170.0, sl_price=190.0, tp_price=130.0, qty=650, tp_triggered=False))
_hit = NS(active_trade=NS(state="SL_HIT", symbol=PE, buy_price=168.0, sl_price=188.0, tp_price=128.0, qty=650, tp_triggered=True))
TS.TradeStateManager._REGISTRY = {"SCALP_V1": {"CE_1": _slot, "PE_1": _hit}}
S1.get_all_open_paper_trades = lambda sid: [{"symbol": FAR_CE, "entry_price": 160.0, "sl_price": 180.0, "tp_price": 120.0, "qty": 650}]
_pick = lambda sym: {"tradingsymbol": sym, "symbol": sym, "type": sym[-2:], "strike": 23500, "expiry": "2026-11-17", "token": 1,   # noqa: E731
                     "ltp": 171.0, "active": True, "min_price": 150, "max_price": 200, "selected_at": "2026-11-17 09:20:11"}
S3.load_selection = S5.load_selection = SEL.load_selection = lambda sid: {"CE": [_pick(CE)], "PE": [_pick(PE)]}
S3.load_strategy_config = S5.load_strategy_config = lambda sid: {"trade_execution_mode": "PAPER"}
S3.get_open_v3_trade = lambda: {"v3_trade_id": "3a", "paper": 1, "signal_symbol": CE, "signal_side": "CE", "signal_entry_price": 170.0,
                                "signal_sl": 190.0, "signal_tp": 130.0, "hedge_symbol": PE, "hedge_side": "PE", "hedge_entry_price": 160.0,
                                "hedge_sl": 130.0, "hedge_qty": 650, "hedge_gtt_id": "445566", "state": "OPEN"}
S5.get_open_v5_trade = lambda: {"v5_trade_id": "5a", "paper": 1, "symbol": CE, "side": "CE", "entry_price": 170.0, "sl_price": 150.0,
                                "tp_price": 210.0, "qty": 650, "gtt_id": "445566", "entry_candle_ts": NOW - 900, "state": "OPEN"}
HA.get_open_trades_for_strategy = lambda sid: [{"trade_id": "h1", "strategy_id": sid, "slot": "HA_CE", "symbol": CE, "token": 1,
                                                "entry_price": 170.0, "qty": 650, "tp_price": 210.0, "sl_price": 150.0, "state": "PROTECTED",
                                                "group_id": None, "trade_class": None, "sl_order_id": "445566"}]
HA._closed_today_rows = lambda: [{"symbol": PE, "entry_price": 160.0, "exit_price": 150.0, "qty": 650, "exit_reason": "HA_FLIP",
                                  "exit_time": NOW - 60, "trade_direction": "LONG", "pnl_value": -6500.0}]

# ── the table: route file, path, call, what only an admin gets, the user's own figures ─────────────
ANY = object()
ROUTES = [
    ("TC-UIRUL-0002", "Outrider", "orb_state_routes.py", "/state", ORB.orb_state,
     "target_value sl_pct entry_block_time eod_square_off premium_min premium_max max_trades_per_side levels last_bar spot refused "
     "dropped_open dropped_budget pending_side consumed_signals side_trades sl_spot tp sl_price tp_price",
     {"running": True, "mode": "PAPER", "position.symbol": PE, "position.side": "PE", "position.entry": 175.0, "position.qty": 650,
      "position.lots": 10, "position.mark": 181.5, "position.entry_ts": ANY, "trades.0.entry_price": ANY, "trades.0.entry_time": ANY}),
    ("TC-UIRUL-0003", "Ember", "emc_state_routes.py", "/state", EMC.emc_state,   # ── EMBER_F_20270101 ──
     "quiet_in quiet_out loud_in index_stop index_target index_in index_now stop_pct target_pct cap_pct risk_per_lot itm_steps max_losing last_signal out put_left "
     "pause_on trend_on turn_on trap_on morning_on sensex_expiry_on dte_lot_mult edition index size readings ways switches usual spot expiry picks signals seen "
     "refused losing entries exits diag sl tp leg row_id signal out_by sl_price tp_price order",
     {"running": True, "mode": "PAPER", "phase": "IN_POSITION", "position.symbol": PE, "position.side": "PE", "position.entry": 175.0, "position.mark": 181.5, "position.qty": 650,
      "position.lots": 10, "position.guarded": True, "position.entry_ts": ANY, "cfg.lots": 10, "trades.0.symbol": ANY, "trades.0.net_pnl": ANY}),
    ("TC-UIRUL-0046", "Beacon", "bb3_state_routes.py", "/state", BB3S.bb3_state,   # ── BB3_PAPER_20261226 ──
     "candle_min call_bb_k call_rsi call_st_len call_stop_pct put_until guard_from guard_until weekend_buy weekend_sell eod_square_off "
     "sl leg row_id signals seen picks levels diag losing armed refused next_session spot entries exits order",
     {"running": True, "mode": "PAPER", "phase": "IN_POSITION", "position.symbol": CE, "position.side": "CE", "position.entry": 170.0,
      "position.qty": 650, "position.lots": 10, "position.mark": 181.5, "position.entry_ts": ANY, "cfg.lots": 10,
      "trades.0.symbol": ANY, "trades.0.net_pnl": ANY}),
    ("TC-UIRUL-0047", "Sphinx", "snx_state_routes.py", "/state", SNXS.snx_state,   # ── SNX_V1_20261228 ──
     "bb_len bb_mult rsi_high rsi_low morning_stop_pct morning_target_pct morning_until morning_out break_stop_pct break_gauge break_out evening_read "
     "weekend_cap_pct weekend_sell weekend_ema weekend_gap_days weekend_on yesterday_max weekend yesterday "      # ── SNX_WEEKEND_20261229 ──
     "evening_sell evening_on morning_on break_on sl tp leg row_id signals seen picks levels diag losing refused next_session spot entries exits "
     "gauge evening switches sl_price tp_price order",
     {"running": True, "mode": "PAPER", "phase": "IN_POSITION", "position.symbol": PE, "position.side": "PE", "position.entry": 175.0,
      "position.qty": 650, "position.lots": 10, "position.mark": 181.5, "position.entry_ts": ANY, "cfg.lots": 10,
      "trades.0.symbol": ANY, "trades.0.net_pnl": ANY,
      "unsettled.action": "SELL", "unsettled.symbol": PE, "unsettled.qty": 650, "unsettled.entry_ts": ANY}),   # ── SNX_LIVE_SAFE_20261228 ── the user's own order, without its number
    ("TC-UIRUL-0004", "Breaker", "brk_v1_state_routes.py", "/state", BRK.brk_state_route,
     "sessions sel_prints day_results status tag sl tp gtt_id",
     {"running": True, "position.symbol": PE, "position.side": "PE", "position.entry": 175.0, "position.mode": "LIVE", "position.qty": 650,
      "position.guarded": True, "trades.0.entry_price": ANY}),
    ("TC-UIRUL-0005", "Velvet", "vet_state_routes.py", "/state", VET.vet_state,
     "leg_action positional hedged freeze_reason engine signal spot entry_cutoff exit_time max_trades_per_day hedge_enabled "
     "hedge_max_premium premium_min sl_pct tp_pct sl tp signal_bar_ts condition wing has_wing entries",
     {"running": True, "mode": "PAPER", "frozen": True, "position.symbol": PE, "position.direction": "SHORT", "position.entry": 144.6,
      "position.mark": 89.85, "position.strike": 23300.0, "position.expiry": "2026-11-17", "position.second_leg.symbol": FAR_PE,
      "position.second_leg.mark": 3.1, "position_source": "MANAGER", "closed.0.net": 10650.0, "closed.0.symbol": CE, "today_net": 10650.0,
      "day.closed_today": 1, "cfg.lots": 10}),
    ("TC-UIRUL-0006", "Velvet, the raw lists", "vet_state_routes.py", "/trades", lambda: VET.vet_trades_route(limit=50, status="all"),
     "leg_role signal_bar_ts condition leg_action entry_order_id",
     {"trades.0.tradingsymbol": ANY, "trades.0.entry_price": ANY, "summary.open": 2, "summary.closed_positions": 1}),
    ("TC-UIRUL-0006", "Velvet, the raw status", "vet_state_routes.py", "/status", VET.vet_status,
     "manager eod_square hedged leg_action kill_block_side dte warmup_required flip_guard bars_today last_bar_ts",
     {"open_legs": 2}),
    ("TC-UIRUL-0007", "Icarus family", "ic_state_routes.py", "/api/ic/{sid}/state", lambda: IC.get_ic_state("IC_V2"),
     "entry_time exit_time exit_mode next_open_time expiry_exit_time sl tp trail mtc_repinned wing_fallback is_adjust adjust_of gtt_ids "
     "phantom mtc_fired double_sl_minute adjust_only pending",
     {"mode": "PAPER", "engine_up": True, "latched_today": True, "group.state": "OPEN", "group.paper": False, "group.realized_pnl": -19500.0,
      "group.mtm": ANY, "group.open_legs_total": 3, "group.carry_committed": True, "group.legs.0.symbol": CE, "group.legs.0.action": "SELL",
      "group.legs.0.entry_price": 80.0, "group.legs.0.ltp": 62.0, "group.legs.0.open_pnl": 11700.0, "group.legs.0.expiry": "2026-11-17",
      "group.legs.0.carried": True, "group.legs.0.entry_date": "2026-11-14", "group.legs.1.exit_price": 105.0, "group.legs.1.pnl": -19500.0}),
    ("TC-UIRUL-0008", "Tomahawk, trades", "tma_state_routes.py", "/trades", lambda: TMA.tma_trades(limit=50, status="all"),
     "trend_side sl tp sell_gtt_id condition ambiguous",
     {"trades.0.tradingsymbol": ANY, "trades.0.group_id": ANY, "trades.0.direction": ANY, "trades.0.entry_price": ANY,
      "trades.0.expiry": "2026-11-17", "summary.net_pnl": 160.0}),
    ("TC-UIRUL-0008", "Tomahawk, status", "tma_state_routes.py", "/status", TMA.tma_status,
     "diag trend_side trade_mode sl tp gtt_id fallback last_close last_ts pending candles signals_emitted freeze_reason",
     {"open_legs": 2, "disabled": False, "group.group_id": ANY, "group.mode": "LIVE", "group.expiry": "2026-11-17", "group.sell.symbol": PE,
      "group.sell.entry": 90.0, "group.sell.qty": 650, "group.sell.guarded": True, "group.hedge.symbol": FAR_PE, "group.hedge.entry": 5.0,
      "signal_engine.frozen": False}),
    ("TC-UIRUL-0009", "Timberwolf, trades", "tma2_state_routes.py", "/trades", lambda: TMA2.tma2_trades_route(limit=50, status="all"),
     "trend_side sl tp sell_gtt_id condition ambiguous",
     {"trades.0.tradingsymbol": ANY, "trades.0.group_id": ANY, "summary.open": 3}),
    ("TC-UIRUL-0009", "Timberwolf, status", "tma2_state_routes.py", "/status", TMA2.tma2_status,
     "diag trend_side trade_mode sl tp gtt_id fallback last_close last_ts pending kicker kicker_pending candles signals_emitted",
     {"open_legs": 3, "group.sell.symbol": PE, "group.hedge.symbol": FAR_PE, "second_leg.symbol": CE, "second_leg.entry": 130.0,
      "second_leg.qty": 650, "second_leg.entry_ts": ANY, "second_leg.group_id": ANY}),
    ("TC-UIRUL-0010", "Tigris", "tsg_v1_state_routes.py", "/api/tsg_v1/state", TSG1.tsg_v1_state,
     "entry_time exit_time expiry_lots mtm_sl mtm_sl_per_lot mtm_target iv_sl_delta_pts iv_sl_pct mtm_sl_effective mtm_target_effective "
     "iv_armed_used entry_iv iv_threshold last_iv entry_order_id",
     {"mode": "LIVE", "engine_up": True, "latched_today": True, "lots": 10, "day.state": "PARTIAL", "day.paper": False, "day.day_mtm": 4550.0,
      "day.realized": -14300.0, "day.peak_mtm": 9100.0, "day.legs.0.symbol": CE, "day.legs.0.action": "SELL", "day.legs.0.entry_price": 70.0,
      "day.legs.0.last_mark": 55.0, "day.legs.0.strike": 23500.0, "day.legs.0.pnl": 9750.0}),
    ("TC-UIRUL-0011", "Tigris 2", "tsg_v2_state_routes.py", "/api/tsg_v2/state", TSG2.tsg_v2_state,
     "entry_time exit_time expiry_lots mtm_sl bank adj wing_max_away noon is_expiry iv_threshold last_iv",
     {"mode": "LIVE", "day.day_mtm": 4550.0, "day.legs.0.symbol": CE}),
    ("TC-UIRUL-0012", "Scala", "scalp_v1_state.py", "/api/scalp_v1/state", S1.get_scalp_v1_state, "sl_price tp_price tp_hit",
     {"SCALP_V1:CE_1.symbol": CE, "SCALP_V1:CE_1.buy_price": 170.0, "SCALP_V1:CE_1.qty": 650, "SCALP_V1:CE_1.state": "PROTECTED",
      f"SCALP_V1:{FAR_CE}.symbol": FAR_CE, f"SCALP_V1:{FAR_CE}.state": "IN_TRADE"}),
    ("TC-UIRUL-0012", "All slots", "trade_state_routes.py", "/trade/state", TS.get_trade_state, "sl_price tp_price tp_hit",
     {"SCALP_V1:CE_1.symbol": CE, "SCALP_V1:CE_1.buy_price": 170.0, "SCALP_V1:CE_1.state": "PROTECTED"}),
    ("TC-UIRUL-0013", "Scenic", "scalp_v3_state_routes.py", "/api/scalp_v3/state", S3.get_scalp_v3_state,
     "signal sl tp gtt_id ltp selected_at min_price",
     {"mode": "PAPER", "open_trade.paper": True, "open_trade.hedge.symbol": PE, "open_trade.hedge.entry": 160.0, "open_trade.hedge.qty": 650,
      "open_trade.hedge.guarded": True,
      "selection.CE.0.tradingsymbol": CE, "selection.CE.0.strike": 23500}),
    ("TC-UIRUL-0014", "Scribe", "scalpv5_state_routes.py", "/api/scalp_v5/state", S5.get_scalp_v5_state,
     "sl tp gtt_id entry_candle_ts ltp selected_at",
     {"mode": "PAPER", "day_blocked": ANY, "open_trade.symbol": CE, "open_trade.side": "CE", "open_trade.entry": 170.0, "open_trade.qty": 650}),
    ("TC-UIRUL-0015", "Harbor", "ha_state_routes.py", "/api/ha/state", HA.get_ha_state, "sl_price tp_price sl_order_id slot",
     {"open.0.symbol": CE, "open.0.entry_price": 170.0, "open.0.qty": 650, "closed_today.0.pnl_value": -6500.0,
      "closed_today.0.exit_time": ANY}),
    ("TC-UIRUL-0016", "Icarus, closed positions", "ic_state_routes.py", "/api/ic/{sid}/closed", lambda: IC.get_ic_closed("IC_V2"), "",
     {"ok": True, "today_net": ANY, "closed_today": 1, "groups.0.label": "23500CE / 23300PE", "groups.0.net": ANY, "groups.0.entry": ANY,
      "groups.0.exit": ANY, "groups.0.exit_ts": ANY, "groups.0.sub": "with 24200CE / 22600PE",
      "groups.0.leg_rows.0.symbol": ANY, "groups.0.leg_rows.0.entry_price": ANY, "groups.0.leg_rows.0.pnl_value": ANY}),   # ── CLOSED_LIKE_TRADES_20261230 ──
    ("TC-UIRUL-0016", "Tigris, closed positions", "closed_recent_routes.py", "/api/closed/{strategy_id}", lambda: CR.get_closed_recent("TSG_V1"), "",
     {"ok": True, "groups.0.label": "23500CE / 23300PE", "groups.0.net": ANY, "groups.0.sub": "with 24200CE / 22600PE"}),
    ("TC-UIRUL-0017", "The contracts a strategy watches", "selection_routes.py", "/current", lambda: SEL.get_current_selection("SCALP_V1"),
     "ltp active min_price max_price selected_at",
     {"CE.0.tradingsymbol": CE, "CE.0.strike": 23500, "PE.0.expiry": "2026-11-17"}),
]

# ── the walk ───────────────────────────────────────────────────────────────────────────────────────
RULE_KEYS = set("""sl tp sl_price tp_price sl_spot sl_pct tp_pct sl_pts tp_pts stop target target_value trail trail_view levels ema ema_fast
 ema_slow last_cross gap_cross setup signal signals signal_bar_ts condition trend_side diag pending pending_side dropped_open dropped_budget
 dropped_block consumed_signals side_trades sessions sel_prints tag status_raw gtt_id gtt_ids sl_order_id sell_gtt_id mtc_fired mtc_repinned
 double_sl_minute wing wing_fallback has_wing wing_max_away hedged hedge_enabled hedge_max_premium premium_min premium_max max_trades_per_day
 max_trades_per_side max_losses_per_day entry_cutoff entry_block_time eod_square_off exit_mode next_open_time expiry_exit_time expiry_lots
 mtm_sl mtm_sl_per_lot mtm_target mtm_sl_effective mtm_target_effective iv_sl_delta_pts iv_sl_pct iv_threshold entry_iv last_iv iv_armed_used
 bank adj noon is_expiry expiry_rules dte dte_tag kicker kicker_pending leg_action positional freeze_reason fallback phantom is_adjust adjust_of
 adjust_only min_price max_price selected_at last_bar engine manager entry_candle_ts trend""".split())
RULE_TEXT = re.compile(r"\b(sl|tp|stop|target|trail\w*|mtc|eod|flip|signal\w*|wings?|kick\w*|adj\w*|noon|bank|ema\w*|breakout|rsi|supertrend"
                       r"|dte\w*|premium|bible|sealed|gtt|oco\w*|xover|next_open|iv_sl|spot|intraday|positional)\b|\.pdf|_sl\b|_tp\b|(^|\s)\d{1,2}:\d{2}($|\s)", re.I)
ID_TEXT = re.compile(r"(?<![a-z])(orb|emc|brk|vet|tmak?|tsg|scalp|stfc|fib|snx|ic|bb\d)(?![a-z])", re.I)


def walk(v, path=""):
    if isinstance(v, dict):
        for k, x in v.items():
            yield f"{path}.{k}".lstrip("."), k, x
            yield from walk(x, f"{path}.{k}".lstrip("."))
    elif isinstance(v, (list, tuple)):
        for i, x in enumerate(v):
            yield from walk(x, f"{path}.{i}".lstrip("."))


def at(v, path):
    """'group.legs.0.symbol' -> the value (a key may itself hold a colon, never a dot)."""
    for p in path.split("."):
        if isinstance(v, (list, tuple)):
            v = v[int(p)] if int(p) < len(v) else None
        elif isinstance(v, dict):
            v = v.get(p)
        else:
            return None
    return v


def leaks(ans, dynamic=False):
    from app.api.standard_view import KEEP
    bad = []
    for path, k, v in walk(ans):
        if dynamic and "." not in path:
            continue                                                # SCALP_V1:CE_1 → the slot's key, not a field
        if k in RULE_KEYS:
            bad.append(f"{path}: a rule field")
        elif k not in KEEP:
            bad.append(f"{path}: not listed in standard_view.KEEP")
        if isinstance(v, str) and k != "strategy" and (RULE_TEXT.search(v) or ID_TEXT.search(v)):
            bad.append(f"{path} = {v!r}: names a rule or an id")
    return bad



def main():
    print("── the routes, with everything filled in")
    answers = {}
    for tid, name, fname, path, call, only_admin, own in ROUTES:
        dyn = fname in ("scalp_v1_state.py", "trade_state_routes.py")
        adm = as_("admin", call)
        keys = {k for _, k, _ in walk(adm)}
        gone = [k for k in only_admin.split() if k not in keys]
        check(f"{tid} {name}: an admin gets the route's whole answer, rule fields included", not gone, gone)
        try:
            std = as_("standard", call)
            bad = leaks(std, dyn)
            lost = [f"{p} = {at(std, p)!r}, expected {('something' if w is ANY else repr(w))}" for p, w in own.items()
                    if (at(std, p) is None if w is ANY else at(std, p) != w)]
            shut = as_("unreadable", call)
        except Exception as e:                                          # noqa: BLE001
            bad, lost, shut, std = [repr(e)], [], None, ANY
        check(f"{tid} {name}: a standard licence gets no rule, no signal value, no time rule, no reason that names one", not bad, bad[:8])
        check(f"{tid} {name}: …and keeps its own position: contract, side, quantity, entry, price now, P&L, times", not lost, lost)
        strip_ts = lambda a: {k: v for k, v in a.items() if k != "server_ts"} if isinstance(a, dict) else a   # noqa: E731
        check(f"{tid} {name}: a licence that cannot be read counts as standard (fail closed)", strip_ts(shut) == strip_ts(std))
        answers[name] = (adm, std)

    print("── nobody forgets a route")
    API = os.path.dirname(os.path.abspath(__file__))
    found = set()
    for f in sorted(glob.glob(os.path.join(API, "*.py"))):
        base = os.path.basename(f)
        if base.startswith("test_") or not re.search(r"state(_routes)?\.py$", base):
            continue
        for p in re.findall(r"@\w+\.get\(\s*\"([^\"]+)\"", open(f, encoding="utf-8").read()):
            found.add((base, p))
    known = {(fname, path) for _, _, fname, path, *_ in ROUTES}
    check("TC-UIRUL-0001 every GET route in the strategies' state files is called here: a new one cannot be forgotten",
          len(found) >= 17 and not found - known, found - known)

    print("── the details that carry a rule in a harmless-looking field")
    adm, std = answers["Icarus family"]
    check("TC-UIRUL-0007 a leg that a rule added gets the next plain number, a simulated leg is no position of the user's",
          [(l["leg_id"], l["symbol"]) for l in std["group"]["legs"]] == [("L1", CE), ("L2", PE), ("L3", FAR_CE), ("L4", PE)], std["group"]["legs"])
    check("TC-UIRUL-0007 an exit reason is CLOSED, an open leg has none",
          [l["exit_reason"] for l in std["group"]["legs"]] == [None, "CLOSED", None, None])
    for name, tid in (("Tomahawk", "TC-UIRUL-0008"), ("Timberwolf", "TC-UIRUL-0009")):
        rows, st = answers[f"{name}, trades"][1]["trades"], answers[f"{name}, status"][1]
        owner = lambda sym: {r["group_id"] for r in rows if r["tradingsymbol"] == sym and r["status"] == "OPEN"}   # noqa: E731
        check(f"{tid} {name}: the two answers still name the same position the same way, without the strategy's id in it",
              owner(PE) == {st["group"]["group_id"]} and len({r["group_id"] for r in rows}) == (3 if name == "Timberwolf" else 2)
              and (name == "Tomahawk" or owner(CE) == {st["second_leg"]["group_id"]}), st)
    adm, std = answers["Tigris"]
    ids = [l["leg_id"] for l in (std.get("day") or {}).get("legs", [])]
    check("TC-UIRUL-0010 the extra legs of the day have plain numbers, all different", all(re.fullmatch(r"L\d+", i) for i in ids)
          and len(set(ids)) == len(ids) == 6, ids)
    adm, std = answers["Scala"]
    check("TC-UIRUL-0012 a slot that ended says CLOSED, never which way", std.get("SCALP_V1:PE_1", {}).get("state") == "CLOSED"
          and adm["SCALP_V1:PE_1"]["state"] == "SL_HIT", std.get("SCALP_V1:PE_1"))


    def _skipped():
        old = _ts.snapshot
        _ts.snapshot = lambda: dict(old(), state="SKIPPED", skip_reason="no CE ≤ ₹85 within 300 pts", legs={})
        try:
            return TSG1.tsg_v1_state()
        finally:
            _ts.snapshot = old


    s, a = as_("standard", _skipped), as_("admin", _skipped)
    check("TC-UIRUL-0010 a day without an entry is said, its reason only to an admin",
          s["day"]["skip_reason"] is True and a["day"]["skip_reason"].startswith("no CE"), s["day"])

    _tm2[0].group["sell"]["gtt_id"] = None
    check("TC-UIRUL-0009 a LIVE position without an order at the broker is still said, without the order's id",
          as_("standard", TMA2.tma2_status)["group"]["sell"]["guarded"] is False)

    # ── UI_ONE_LOOK_20261225 ── (TD-360) plain yes or no for everybody, without the numbers behind it
    _emc_eng.ready, _pos, _emc.pos = False, _emc.pos, None
    s = as_("standard", EMC.emc_state)
    _emc_eng.ready = True
    s2 = as_("standard", EMC.emc_state)
    _emc.pos = _pos
    check("TC-UIPAN-0164 while Ember is still reading its prices the answer says so to everybody: that it shows no trade then is no proof that nothing is open",
          (s["ready"], s["position"], s2["ready"]) == (False, None, True), (s, s2))
    _st = _veng.status
    _veng.status = lambda: dict(_st(), warmup_ok=False, warmup_sessions=4)
    s, a = as_("standard", VET.vet_state), as_("admin", VET.vet_state)
    _veng.status = _st
    check("TC-UIPAN-0165 Velvet without enough days of prices: everybody reads that it is not ready, only an admin how many days it needs",
          s["ready"] is False and "warmup" not in str(s) and a["engine"]["warmup_sessions"] == 4 and as_("standard", VET.vet_state)["ready"] is True, s)
    _open = HA.get_open_trades_for_strategy
    s = as_("standard", HA.get_ha_state)["open"][0]
    HA.get_open_trades_for_strategy = lambda sid: [dict(r, sl_order_id=None) for r in _open(sid)]
    s2, a = as_("standard", HA.get_ha_state)["open"][0], as_("admin", HA.get_ha_state)["open"][0]
    HA.get_open_trades_for_strategy = _open
    check("TC-UIPAN-0166 Harbor: everybody reads whether an order at the broker guards a LIVE trade, the order's number only an admin",
          (s["guarded"], s2["guarded"], a["guarded"]) == (True, False, False) and "sl_order_id" not in s and "sl_order_id" in a, (s, s2, a))

    print("── the phase chip")
    _p = {}
    for ph, ref in (("OFFLINE", None), ("PRE_OPEN", None), ("WINDOW", None), ("ARMED", None), ("NO_NEW_ENTRIES", None), ("DONE", None),
                    ("BOOTING", None), ("WAITING_CROSS", None), ("SETUP_PENDING", None), ("HALTED", None), ("IN_POSITION", None), ("NO_BOOK", None),
                    ("FROZEN", None), ("REFUSED", "CFG_MISSING: strategy config empty"), ("REFUSED", "DTE_SKIP: today is 3DTE"),
                    ("REFUSED", "DTE_SKIP 3DTE"), ("REFUSED", "EXPIRY_SKIP: expiry day")):
        _emc_eng.phase, _emc_eng.refused = (lambda ph=ph: ph), ref
        _p[(ph, (ref or "")[:8])] = (as_("standard", EMC.emc_state).get("phase"), as_("admin", EMC.emc_state).get("phase"))
    _emc_eng.phase, _emc_eng.refused = (lambda: "IN_POSITION"), None
    WAIT = {"PRE_OPEN", "WINDOW", "ARMED", "NO_NEW_ENTRIES", "DONE", "BOOTING", "WAITING_CROSS", "SETUP_PENDING", "HALTED"}
    check("TC-UIRUL-0018 a standard licence sees waiting / in a position / paused / not running / cannot read its own trades: when the strategy starts, stops or arms stays unsaid",
          all(v[0] == ("WAITING" if k[0] in WAIT or k[1].startswith(("DTE", "EXPIRY")) else "PAUSED" if k[0] in ("FROZEN", "REFUSED") else k[0])
              for k, v in _p.items()), _p)
    check("TC-UIRUL-0018 an admin still sees the engine's own phase", all(v[1] == k[0] for k, v in _p.items()), _p)

    print("── square off")
    OFF = [("Outrider", ORB.orb_square_off), ("Ember", EMC.emc_square_off), ("Breaker", BRK.brk_square_off_route),
           ("Icarus", lambda: IC.post_ic_square_off("IC_V2")), ("Tigris", TSG1.tsg_v1_square_off), ("Tigris 2", TSG2.tsg_v2_square_off), ("Beacon", BB3S.bb3_square_off),   # ── BB3_PAPER_20261226 ──
           ("Sphinx", SNXS.snx_square_off)]   # ── SNX_V1_20261228 ──
    check("TC-UIRUL-0019 Square off works for every licence", all(as_(lv, fn).get("ok") is True and as_(lv, fn).get("closed", 0) >= 1
                                                                  for _, fn in OFF for lv in ("admin", "standard", "unreadable")))


    def _boom(*a, **k):
        raise RuntimeError("engine id=7 SL GTT 445566 still armed")


    _orb.kill_all = _brk.close_trade = _ic.force_square_off_all = _ts.square_off_all = _boom
    _bb3.close_by_hand = _snx.close_by_hand = _emc.close_by_hand = _boom   # ── BB3_PAPER_20261226 ──, ── SNX_V1_20261228 ──, ── SNX_LIVE_SAFE_20261228 ── its own way now, ── EMBER_F_20270101 ── Ember's too
    bad_s = {n: as_("standard", fn) for n, fn in OFF}
    bad_a = {n: as_("admin", fn) for n, fn in OFF}
    check("TC-UIRUL-0019 when it fails a standard user gets a sentence and where to look, not the engine's words",
          all(v["ok"] is False and "445566" not in str(v) and "Kite" in str(v) for v in bad_s.values()), bad_s)
    check("TC-UIRUL-0019 …and an admin the engine's own words", all("445566" in str(v) for v in bad_a.values()), bad_a)

    from app.api.standard_view import close_for_licence
    _down = close_for_licence(lambda: {"ok": False, "error": "runtime not up"})
    check("TC-UIRUL-0044 the strategy is not running: a standard user's page is told so too, so it can say to close the trade by hand",
          as_("standard", _down)["error"] == as_("admin", _down)["error"] == "runtime not up", as_("standard", _down))
    _api = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "api_server.py"), encoding="utf-8").read()
    check("TC-UIRUL-0045 the day's engine log is for the admin licence only", "include_router(log_router, dependencies=[Depends(_require_admin_ui)])" in _api)

    print("── a route that fails")
    ORB_RT.get_orb_manager = EMC_RT.get_emc_manager = BRK_RT.get_brk_manager = _boom
    bad_s = [as_("standard", f) for f in (ORB.orb_state, EMC.emc_state, BRK.brk_state_route)]
    bad_a = [as_("admin", f) for f in (ORB.orb_state, EMC.emc_state, BRK.brk_state_route)]
    check("TC-UIRUL-0020 a read that failed does not print the engine's words to a standard user (an admin still gets them)",
          all("445566" not in str(v) and v.get("error") for v in bad_s) and all("445566" in str(v) for v in bad_a), bad_s)

    license_state.ui_level = _real_level
    _con.close()
    print()
    if FAILS:
        print(f"  {len(FAILS)} of {N[0]} FAILED: {sorted(set(FAILS))}")
        sys.exit(1)
    print(f"  ALL {N[0]} CHECKS PASSED")


if __name__ == "__main__":              # frontend/uitest/test_ui_standard_view.py imports this file for its fakes: the pages on the real routes
    main()
