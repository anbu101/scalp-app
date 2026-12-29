# backend/app/api/bb3_state_routes.py
#
# ── BB3_PAPER_20261226 ── (TD-370) BB_V3 "Beacon" state routes. A read-only panel payload built from the manager,
# the engine and its LiveDay (each part in its own try; a sane payload when the runtime never started). Prices
# tick on the frontend through LTPStore (the engine publishes every quote). A standard licence gets no rule.
from __future__ import annotations
from datetime import datetime, timedelta, timezone
from fastapi import APIRouter
from app.api.standard_view import close_for_licence, for_licence

router = APIRouter(prefix="/api/bb_v3", tags=["BB_V3"])
IST = timezone(timedelta(hours=5, minutes=30))

_EMPTY = {"ok": True, "running": False, "strategy": "BB_V3", "mode": "OFF", "phase": "OFFLINE", "ready": False,
          "position": None, "spot": None, "day": {}, "cfg": {}, "heartbeat_ts": None, "trades": [], "refused": None,
          "signals": [], "seen": [], "picks": [], "expiry": None, "next_session": None, "levels": None,
          "unsettled": None}               # ── BB3_LIVE_20261229 ── a real order nobody has confirmed yet
_RULES = ("candle_min", "bb_len", "rsi_len", "max_signals", "call_on", "call_bb_k", "call_rsi", "call_st_len", "call_st_mult",
          "call_from", "call_until", "call_cap", "call_stop_pct", "call_max_losing", "put_max_losing", "put_on", "put_bb_k", "put_rsi",
          "put_st_len", "put_st_mult", "put_from", "put_until", "put_cap", "put_stop_pct", "put_gap_filter",
          "put_gap_max", "put_slow_arm_pct", "put_slow_min", "put_slow_st_len", "put_slow_st_mult", "guard_on",
          "guard_from", "guard_until", "weekend_on", "weekend_up", "weekend_quiet", "weekend_cap", "weekend_gap_days",
          "weekend_buy", "weekend_sell", "itm_steps", "min_volume", "eod_square_off", "lots")


@router.get("/state")
@for_licence
def bb3_state():
    try:
        from app.engine.bb_v3.beacon_runtime import get_bb3_manager, get_bb3_engine
        from app.engine.bb_v3 import beacon_core as core
        mgr, eng = get_bb3_manager(), get_bb3_engine()
        if mgr is None:
            return dict(_EMPTY)
        out = dict(_EMPTY)
        cfg = mgr.cfg() or {}
        out.update({"running": True, "mode": mgr.mode(), "heartbeat_ts": getattr(eng, "last_poll_ts", None),
                    "cfg": {k: cfg.get(k) for k in _RULES if k in cfg}, "day": dict(mgr.day_stats or {}),
                    "unsettled": mgr.unsettled()})
        if eng is not None:
            out["phase"] = eng.phase()
            out["ready"] = bool(getattr(eng, "ready", False))
            out["refused"] = eng.refused
            out["spot"] = eng.spot
            out["expiry"] = eng.expiry.isoformat() if eng.expiry else None
            if eng.next_day and eng.day:
                out["next_session"] = {"date": eng.next_day.isoformat(), "break_days": (eng.next_day - eng.day).days}
            out["day"]["diag"] = dict(eng.diag)
            out["picks"] = list(eng.picks)
            lv = eng.live
            if lv is not None:
                out["day"]["losing"] = dict(lv.losing)
                out["seen"] = [{"at": core.hm(m), "text": t} for m, t in lv.seen[-8:]]
                sigs = []
                for L in lv.lanes:
                    for sg in L.get("sigs") or []:
                        sigs.append({"leg": L["leg"], "at": core.hm(sg["sig"]),
                                     "exit": None if sg["exit"] is None else core.hm(sg["exit"]),
                                     "watched": core.guarded(lv.cfg, sg["sig"])})
                out["signals"] = sorted(sigs, key=lambda x: x["at"])[-10:]
                try:
                    v = lv.levels()
                    if v and v.get("r1") is not None:
                        out["levels"] = {"r1": round(v["r1"], 2), "s1": round(v["s1"], 2), "atr": round(v["atr"], 2),
                                         "gap": None if v["gap"] is None else round(v["gap"], 3)}
                except Exception:
                    pass
                h = lv.hold
                if h is not None:
                    out["day"]["armed"] = bool(h.get("armed"))
        p = mgr.pos
        if p is not None:
            out["position"] = {"symbol": p.symbol, "side": p.side, "mode": p.mode, "entry": p.entry_px, "qty": p.qty,
                               "lots": p.lots, "sl": p.sl, "entry_ts": p.entry_ts, "mark": p.mark, "row_id": p.row_id,
                               "leg": p.leg, "carried": bool(p.carried)}
        try:
            from app.db.sqlite import get_conn
            from app.db.live_rows import on_book   # ── LIVE_TRADES_TABLE_20261229 ──
            now = datetime.now(IST)
            day0 = int(now.replace(hour=0, minute=0, second=0, microsecond=0).timestamp())
            rows = get_conn().execute(on_book(get_conn(),
                "SELECT paper_trade_id, symbol, side, trade_mode, entry_price, exit_price, exit_reason, qty, state,"
                " entry_time, exit_time, sl_price, pnl_value, net_pnl, trade_class FROM paper_trades"
                " WHERE strategy_name='BB_V3' AND (candle_ts >= ? OR exit_price IS NULL OR exit_time >= ?)"
                " AND paper_trade_id NOT LIKE 'SHD:%' ORDER BY candle_ts DESC LIMIT 20"), (day0, day0)).fetchall()
            out["trades"] = [dict(r) for r in rows]
        except Exception:
            pass
        return out
    except Exception as e:
        return dict(_EMPTY, ok=False, error=repr(e))


@router.post("/square_off")
@close_for_licence
def bb3_square_off():
    try:
        from app.engine.bb_v3.beacon_runtime import get_bb3_manager
        mgr = get_bb3_manager()
        if mgr is None:
            return {"ok": False, "error": "runtime not up"}
        n = mgr.close_by_hand()                            # ── BB3_LIVE_20261229 ── with the rest of a real buy that is still on its way; waits: that one has no end yet
        return {"ok": True, "closed": n, "waits": mgr.late is not None, "sale": bool(getattr(mgr.pos, "sale", None))}
    except Exception as e:
        return {"ok": False, "error": repr(e)}
