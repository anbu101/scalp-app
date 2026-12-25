# backend/app/engine/tsg/test_tsg_v2_live.py
#
# ── TSG_V2_20261216 ── TSG_V2 ("Tigris 2") end to end through the REAL
# ExecutionRouter over the Kite-shaped fake broker (as test_tsg_e2e.py does
# for TSG_V1): the profit bank buys the shorts back and re-sells them the
# next minute; an IV stop and the basket SL each queue a CE BUY that lands
# the next minute; the buy's trail; kill / EOD stop anything still to land;
# a restart keeps what was queued; PAPER places nothing at the broker.
# ── TSG_V2_ED11_20261216 ── Edition 1.1: with adj_sl_from 14:00 a basket SL before 14:00 buys
# nothing and the day ends (TC-TSG2-0022); one after 14:00 buys (TC-TSG2-0023).
# Run standalone:  python3 test_tsg_v2_live.py
import sys
import tempfile
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from app.engine.tsg import tsg_manager as TM                     # noqa: E402
from app.engine.tsg import tsg_v2_manager as V2M                 # noqa: E402
from app.engine.tsg.tsg_live_core import (                       # noqa: E402
    L_OPEN, L_CLOSED, D_OPEN, D_CLOSED)
from app.execution.execution_router import ExecutionRouter       # noqa: E402
from app.execution.testkit_fake_kite import FakeKite, isolate    # noqa: E402
from app.license import license_state                            # noqa: E402

license_state.ui_level = lambda: "admin"   # ── UI_SAY_IT_20261225 ── (TD-356) the state route tells bank, times and queue to an admin only

FAILS, ALERTS, BOOK = [], [], {"ins": [], "cls": []}
DAY = datetime(2026, 12, 16, 9, 20, tzinfo=TM.IST)
CE1, CE2, CE3, CEW = "NIFTY26DEC24300CE", "NIFTY26DEC24400CE", "NIFTY26DEC24500CE", "NIFTY26DEC25500CE"
PE1, PE2, PE3, PEW = "NIFTY26DEC23700PE", "NIFTY26DEC23600PE", "NIFTY26DEC23500PE", "NIFTY26DEC22500PE"
PX = {CE1: 120.0, CE2: 84.0, CE3: 55.0, CEW: 4.5, "NIFTY26DEC25600CE": 2.0,
      PE1: 118.0, PE2: 82.0, PE3: 50.0, PEW: 4.8, "NIFTY26DEC22400PE": 2.2}
LEGS = [{"id": "L1", "action": "SELL", "opt_type": "CE", "premium_max": 85},
        {"id": "L2", "action": "SELL", "opt_type": "PE", "premium_max": 85},
        {"id": "L3", "action": "BUY", "opt_type": "CE", "premium_max": 5},
        {"id": "L4", "action": "BUY", "opt_type": "PE", "premium_max": 5}]


def check(name, cond, detail=""):
    print(f"[{'ok  ' if cond else 'MISS'}] {name}" + (f" — {detail}" if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


def setup(state_dir=None, kite=None, cfg_over=None):
    isolate()
    ALERTS.clear()
    d = Path(state_dir or tempfile.mkdtemp(prefix="tsg2e2e_"))
    TM.STATE_DIR, TM.SESSION_PATH = d, d / "TSG_V1_session.json"
    TM.TsgManager._sweep_stale_live_rows = lambda self: None
    TM.TsgManager._alert = lambda self, code, msg, **k: ALERTS.append((code, msg))
    TM.TsgManager._notify_group_entry = lambda self, *a, **k: None
    TM.TsgManager._notify_group_exit = lambda self, *a, **k: None
    TM.TsgManager._notify = lambda self, *a, **k: None
    TM._now_ist = V2M._now_ist = lambda: DAY
    TM.is_day_blocked = lambda sid: False
    TM.check_strategy_max_loss = lambda sid: False
    TM.insert_trade = lambda **k: (BOOK["ins"].append(k), f"T{len(BOOK['ins'])}")[1]
    TM.close_trade = lambda **k: BOOK["cls"].append(k)
    TM.insert_paper_trade = V2M.insert_paper_trade = lambda **k: f"P{len(BOOK['ins'])}"
    TM.close_paper_trade = lambda **k: None
    cfg = {"lots": 1, "lot_size": 65, "mtm_sl_per_lot": 3000, "mtm_sl_hard_mult": 0,
           "mtm_target": 0, "iv_sl_pct": 0, "iv_sl_delta_pts": 0, "min_entry_iv": 0,
           "entry_fill_timeout_s": 2, "entry_repeg_max": 1, "exit_time": "15:29",
           "mtm_bank_per_lot": 0, "bank_reentry_cutoff": "14:30",
           "adj_buy_ce_max": 100, "adj_buy_pe_max": 0, "adj_after_iv_sl": True,
           "adj_after_mtm_sl": True, "adj_trail_arm_pct": 75, "adj_trail_giveback_pct": 25,
           "legs": LEGS}
    cfg.update(cfg_over or {})
    TM.load_strategy_config = lambda sid: cfg
    kite = kite or FakeKite(dict(PX))
    m = V2M.TsgV2Manager(executor=ExecutionRouter(kite),
                         quote_fn=lambda syms: {s: kite.px[s] for s in syms if s in kite.px})
    m._sleep, m._clock = kite.clock.sleep, kite.clock
    return m, kite, d


def chain():
    rows = [{"tradingsymbol": s, "instrument_type": s[-2:], "strike": int(s[10:15]),
             "instrument_token": 1000 + int(s[10:15])} for s in PX]
    return ("2026-12-16", rows, dict(PX))


def minute(m, hh, mm):
    m.on_minute(DAY.replace(hour=hh, minute=mm))


def entered(mode="LIVE", **over):
    m, kite, d = setup(cfg_over=over)
    ok = m.enter_day(chain(), mode=mode)
    check(f"{mode}: TSG_V2 day opens with 4 legs at the V1 picks",
          ok and m._core.state == D_OPEN and m._core.legs["L1"].symbol == CE2
          and m._core.legs["L2"].symbol == PE2)
    return m, kite, d


def t_bank_restrike():
    m, kite, _ = entered(mtm_bank_per_lot=1000)          # ₹1,000 at 1 lot
    check("BANK: target = per lot × the day's lots", m._core.bank_target == 1000)
    n0 = len(kite.events)
    kite.set_px(CE2, 74.0); kite.set_px(PE2, 72.0)       # +₹1,300
    minute(m, 10, 0)
    L = m._core.legs
    check("BANK: both shorts bought back, wings kept", L["L1"].state == L_CLOSED
          and L["L2"].state == L_CLOSED and L["L3"].state == L_OPEN and L["L4"].state == L_OPEN
          and L["L1"].exit_reason == "MTM_BANK")
    check("BANK: re-sales queued, nothing sold yet",
          [p["kind"] for p in m._core.pending] == ["BANK", "BANK"]
          and [e[0] for e in kite.kinds()[n0:]] == ["BUY", "BUY"], str(kite.kinds()[n0:]))
    minute(m, 10, 1)
    L = m._core.legs
    check("BANK: next minute re-sells each short at the highest premium ≤ its cap",
          L.get("L1#1") and L["L1#1"].state == L_OPEN and L["L1#1"].action == "SELL"
          and L["L1#1"].symbol == CE2 and L["L1#1"].entry_price == 74.0
          and L.get("L2#1") and L["L2#1"].symbol == PE2, str(sorted(L)))
    check("BANK: re-sold shorts carry no IV stop; bank base moves to the day MTM",
          L["L1#1"].iv_threshold is None and abs(m._core.bank_base - 1300) < 1e-6
          and m._core.banks == 1 and not m._core.pending)
    check("BANK: broker saw BUY, BUY then SELL, SELL", [e[0] for e in kite.kinds()[n0:]]
          == ["BUY", "BUY", "SELL", "SELL"], str(kite.kinds()[n0:]))
    m.square_off_all("EOD")
    check("BANK: EOD flattens the re-sold book", kite.flat() and m._core.state == D_CLOSED)
    return m, kite


def _iv_stop(m, kite):
    m._core.legs["L1"].iv_threshold = 0.20
    m._solve_strike_iv = lambda leg, mark, sib, spot: 0.50
    kite.set_px(CE2, 94.0)                               # losing: −₹650, SL not hit
    minute(m, 10, 0)


def t_iv_stop_buy_and_trail():
    m, kite, _ = entered()
    _iv_stop(m, kite)
    L = m._core.legs
    check("IV: L1 + its wing closed, CE buy queued", L["L1"].state == L_CLOSED
          and L["L3"].state == L_CLOSED and [p["kind"] for p in m._core.pending] == ["IV"])
    n0 = len(kite.events)
    minute(m, 10, 1)
    adj = [i for i in m._core.legs if "ADJ" in i]
    a = m._core.legs[adj[0]] if adj else None
    check("IV: next minute BUYS the highest CE ≤ ₹100, same qty", a is not None
          and a.action == "BUY" and a.symbol == CE2 and a.entry_price == 94.0
          and a.qty == 65 and a.state == L_OPEN
          and [e[0] for e in kite.kinds()[n0:]] == ["BUY"], f"{adj} {kite.kinds()[n0:]}")
    kite.set_px(CE2, 170.0)                              # best 170 (> +75 %)
    minute(m, 10, 2)
    check("IV: L2 short still open while the buy runs", m._core.legs["L2"].state == L_OPEN)
    kite.set_px(CE2, 125.0)                              # ≤ 170 × 0.75
    minute(m, 10, 3)
    check("IV: the buy's trail exits it (ADJ_TRAIL), the strangle's other side stays",
          a.state == L_CLOSED and a.exit_reason == "ADJ_TRAIL"
          and m._core.legs["L2"].state == L_OPEN, f"{a.state} {a.exit_reason}")
    m.square_off_all("EOD")
    check("IV: EOD flat", kite.flat())


def t_sl_buy_runs_alone():
    m, kite, _ = entered()
    kite.set_px(CE2, 134.0)                              # −₹3,250 ≤ −₹3,000
    minute(m, 11, 0)
    check("SL: all four legs closed, the basket stopped",
          all(m._core.legs[i].state == L_CLOSED for i in ("L1", "L2", "L3", "L4"))
          and m._core.post_sl and [p["kind"] for p in m._core.pending] == ["SL"])
    check("SL: the day is still live for the engine (a buy to land)", m.has_open_day())
    minute(m, 11, 1)
    adj = [i for i in m._core.legs if "ADJ" in i]
    a = m._core.legs[adj[0]] if adj else None
    check("SL: next minute BUYS a CE (the worst short's type) ≤ ₹100", a is not None
          and a.opt_type == "CE" and a.symbol == CE3 and a.state == L_OPEN
          and m._core.state == D_OPEN, str(adj))
    kite.set_px(CE2, 300.0); kite.set_px(PE2, 300.0)     # the stopped legs' prices no longer count
    minute(m, 11, 2)
    check("SL: no second stop / no new short after the SL", a.state == L_OPEN
          and not m._core.pending and len([i for i in m._core.legs if "ADJ" in i]) == 1)
    m.square_off_all("EOD")
    check("SL: EOD closes the buy, flat", a.state == L_CLOSED and kite.flat()
          and not m.has_open_day())


def t_kill_drops_queued():
    m, kite, _ = entered()
    _iv_stop(m, kite)
    check("KILL: a buy is queued", bool(m._core.pending))
    res = m.kill_all()
    n0 = len(kite.events)
    minute(m, 10, 1)
    check("KILL: flat, the queued buy never placed", res["flat"] and kite.flat()
          and not m._core.pending and len(kite.events) == n0
          and not [i for i in m._core.legs if "ADJ" in i])


def t_restart_keeps_queue():
    m, kite, d = entered(mtm_bank_per_lot=1000)
    kite.set_px(CE2, 74.0); kite.set_px(PE2, 72.0)
    minute(m, 10, 0)
    m2, _, _ = setup(state_dir=d, kite=kite, cfg_over={"mtm_bank_per_lot": 1000})
    check("RESTART: session file is TSG_V2's own", (d / "TSG_V2_session.json").exists()
          and not (d / "TSG_V1_session.json").exists())
    check("RESTART: the queued re-sales survive", m2._core is not None
          and [p["kind"] for p in m2._core.pending] == ["BANK", "BANK"]
          and m2._core.bank_target == 1000)
    minute(m2, 10, 1)
    check("RESTART: they land the next minute", m2._core.legs.get("L1#1") is not None
          and m2._core.legs["L1#1"].state == L_OPEN)
    m2.kill_all()
    check("RESTART: restored book flattens", kite.flat())


def t_bank_cutoff():
    m, kite, _ = entered(mtm_bank_per_lot=1000)
    kite.set_px(CE2, 74.0); kite.set_px(PE2, 72.0)
    minute(m, 14, 30)                                    # re-sale would be 14:31 > 14:30
    check("CUTOFF: no bank after the re-entry cutoff", m._core.banks == 0
          and m._core.legs["L1"].state == L_OPEN and not m._core.pending)
    m.kill_all()


def t_paper():
    m, kite, _ = entered(mode="PAPER", mtm_bank_per_lot=1000)
    kite.set_px(CE2, 74.0); kite.set_px(PE2, 72.0)
    minute(m, 10, 0)
    minute(m, 10, 1)
    check("PAPER: bank + re-sale with zero broker orders", not kite.events
          and m._core.legs.get("L1#1") is not None and m._core.legs["L1#1"].state == L_OPEN)
    m.square_off_all("EOD")
    check("PAPER: EOD closes everything", m._core.state == D_CLOSED and not kite.events)


def t_state_routes():
    from app.api import tsg_v1_state_routes as R1, tsg_v2_state_routes as R2
    m, kite, _ = entered(mtm_bank_per_lot=1000)
    kite.set_px(CE2, 74.0); kite.set_px(PE2, 72.0)
    minute(m, 10, 0)
    cfg = TM.load_strategy_config("TSG_V2")
    R1.load_strategy_config = lambda sid: dict(cfg, trade_execution_mode="LIVE")
    R2._getters = lambda: (m, object())
    st = R2.tsg_v2_state()
    check("STATE: V2 route shows the day, the bank and what is queued",
          st["engine_up"] and st["mode"] == "LIVE" and st["day"] and st["exit_time"] == "15:29"
          and st["bank"]["banks"] == 1 and st["bank"]["per_lot"] == 1000
          and [p["kind"] for p in st["adj"]["pending"]] == ["BANK", "BANK"]
          and {l["leg_id"] for l in st["day"]["legs"]} >= {"L1", "L2", "L3", "L4"}, str(st)[:300])
    R1._default_getters = lambda: (None, None)
    s1 = R1.tsg_v1_state()
    check("STATE: TSG_V1 route unchanged in shape (no runtime → mode + config, no day)",
          s1["engine_up"] is False and s1["day"] is None and "bank" not in s1 and s1["mode"] == "LIVE")
    m.kill_all()



# ── TSG_V2_ED11_20261216 BEGIN ──
def t_sl_before_from_ends_day():
    """TC-TSG2-0022: adj_sl_from 14:00 — a basket SL at 11:00 queues no buy; the day ends flat."""
    m, kite, _ = entered(adj_sl_from="14:00")
    check("ED11: the core carries adj_sl_from", m._core.adj_sl_from == "14:00")
    kite.set_px(CE2, 134.0)                              # −₹3,250 ≤ −₹3,000
    minute(m, 11, 0)
    check("ED11: SL before 14:00 — four legs closed, nothing queued",
          all(m._core.legs[i].state == L_CLOSED for i in ("L1", "L2", "L3", "L4"))
          and m._core.post_sl and not m._core.pending, str(m._core.pending))
    minute(m, 11, 1)
    check("ED11: no buy lands, the day is over and flat",
          not [i for i in m._core.legs if "ADJ" in i] and not m.has_open_day() and kite.flat())


def t_sl_after_from_buys():
    """TC-TSG2-0023: adj_sl_from 14:00 — a basket SL at 14:10 buys the CE at 14:11, as Edition 1 did."""
    m, kite, _ = entered(adj_sl_from="14:00")
    kite.set_px(CE2, 134.0)
    minute(m, 14, 10)
    check("ED11: SL after 14:00 — the CE buy is queued", [p["kind"] for p in m._core.pending] == ["SL"])
    minute(m, 14, 11)
    adj = [i for i in m._core.legs if "ADJ" in i]
    check("ED11: the buy lands at 14:11 and runs on", len(adj) == 1
          and m._core.legs[adj[0]].opt_type == "CE" and m._core.legs[adj[0]].state == L_OPEN)
    from app.api import tsg_v1_state_routes as R1, tsg_v2_state_routes as R2
    cfg = TM.load_strategy_config("TSG_V2")
    R1.load_strategy_config = lambda sid: dict(cfg, trade_execution_mode="LIVE")
    R2._getters = lambda: (m, object())
    st = R2.tsg_v2_state()
    check("ED11: the V2 route shows the start time", st["adj"].get("sl_from") == "14:00", str(st.get("adj")))
    m.square_off_all("EOD")
    check("ED11: EOD closes the buy, flat", kite.flat() and not m.has_open_day())
# ── TSG_V2_ED11_20261216 END ──

ALL = [t_state_routes, t_bank_restrike, t_iv_stop_buy_and_trail, t_sl_buy_runs_alone, t_kill_drops_queued,
       t_restart_keeps_queue, t_bank_cutoff, t_paper,
       t_sl_before_from_ends_day, t_sl_after_from_buys]   # ── TSG_V2_ED11_20261216 ──

if __name__ == "__main__":
    for t in ALL:
        try:
            t()
        except Exception as e:
            import traceback; traceback.print_exc()
            check(f"{t.__name__} raised {e!r}", False)
    if FAILS:
        print(f"\n{len(FAILS)} FAILURES: {FAILS}")
        sys.exit(1)
    print(f"\nALL TSG_V2 LIVE FLOWS PASSED ({len(ALL)} scenarios)")
