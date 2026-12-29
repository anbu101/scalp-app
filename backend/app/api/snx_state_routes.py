# backend/app/api/snx_state_routes.py
#
# ── SNX_V1_20261228 ── (TD-390) SNX_V1 "Sphinx" state routes. A read-only panel payload built from the manager, the engine
# and its LiveDay (Beacon's keys and shapes, plus "gauge", "weekend", "evening", "yesterday" and "switches"); a sane payload when the runtime never
# started. Prices tick on the frontend through LTPStore (the engine publishes every quote of the held option). A standard
# licence gets no rule and no reading.
from __future__ import annotations
from datetime import datetime, timedelta, timezone
from fastapi import APIRouter
from app.api.standard_view import close_for_licence, for_licence

router = APIRouter(prefix="/api/snx", tags=["SNX_V1"])
IST = timezone(timedelta(hours=5, minutes=30))

_EMPTY = {"ok": True, "running": False, "strategy": "SNX_V1", "mode": "OFF", "phase": "OFFLINE", "ready": False,
          "position": None, "spot": None, "day": {}, "cfg": {}, "heartbeat_ts": None, "trades": [], "refused": None,
          "signals": [], "seen": [], "picks": [], "expiry": None, "next_session": None, "levels": None,
          "gauge": {"value": None, "at": None, "need": 1.25, "minutes": 0, "missed": 0, "history": {"S": 0, "N": 0, "B": 0}, "note": None},
          "evening": {"moves": None, "mean": None, "now": None, "usual": None, "said": None, "why": None},
          "weekend": {"night": None, "days": None, "trend": None, "said": None, "why": None},      # ── SNX_WEEKEND_20261229 ──
          "yesterday": {"move": None, "need": 1.2, "blocks": None},
          "switches": {"weekend": True, "evening": True, "morning": True, "break": True}, "unsettled": None}      # ── SNX_LIVE_SAFE_20261228 ── a real order nobody has confirmed yet


def _num(v, digits):
    try:
        v = float(v)
        return round(v, digits) if v == v and abs(v) != float("inf") else None
    except (TypeError, ValueError):
        return None


@router.get("/state")
@for_licence
def snx_state():
    try:
        from app.engine.snx_v1.sphinx_runtime import get_snx_manager, get_snx_engine
        from app.engine.snx_v1 import sphinx_core as core
        mgr, eng = get_snx_manager(), get_snx_engine()
        if mgr is None:
            return dict(_EMPTY)
        out = dict(_EMPTY)
        own = mgr.cfg() or {}
        cfg = dict(core.FLAT_DEFAULTS, **{k: own[k] for k in ("lots", "lot_size", "weekend_on", "evening_on", "morning_on", "break_on") if k in own})
        out.update({"running": True, "mode": mgr.mode(), "heartbeat_ts": getattr(eng, "last_poll_ts", None), "cfg": cfg,
                    "day": dict(mgr.day_stats or {}),
                    "switches": {leg: bool(cfg[f"{leg}_on"]) for leg in core.LEGS}, "unsettled": mgr.unsettled()})
        if eng is not None:
            out["phase"] = eng.phase()
            out["ready"] = bool(eng.ready)
            out["refused"] = eng.refused
            out["spot"] = eng.spot
            out["expiry"] = eng.expiry.isoformat() if eng.expiry else None
            if eng.next_day and eng.day:
                out["next_session"] = {"date": eng.next_day.isoformat(), "break_days": (eng.next_day - eng.day).days}
            out["day"]["diag"] = dict(eng.diag)
            out["picks"] = list(eng.picks)
            out["gauge"] = {"value": _num(eng.gauge_x, 2), "at": None if eng.gauge_at is None else core.hm(eng.gauge_at),
                            "need": float(cfg["break_gauge"]), "minutes": int(eng.answers), "missed": int(eng.missed),
                            "history": {ix: len(eng.past.get(ix) or []) for ix in core.INDEXES}, "note": eng.gauge_note()}
            lv = eng.live
            if lv is not None:
                out["day"]["losing"] = dict(lv.losing)
                out["seen"] = [{"at": core.hm(m), "text": t} for m, t in lv.seen[-8:]]
                out["signals"] = [{"leg": s["leg"], "side": core.SIDES[s["side"]], "at": core.hm(s["m"]), "exit": None,
                                   "watched": False, "taken": bool(s["done"])} for s in lv.signals[-10:]]
                e = lv.evening
                out["evening"] = {**e, "moves": None if e["moves"] is None else dict(e["moves"]), "mean": _num(e["mean"], 3),
                                  "now": _num(e["now"], 6), "usual": _num(e["usual"], 6)}
                out["weekend"] = dict(lv.weekend)          # ── SNX_WEEKEND_20261229 ──
                out["yesterday"] = {"move": _num(lv.moved, 2), "need": float(cfg["yesterday_max"]),
                                    "blocks": {0: "call", 1: "put"}.get(lv.no_side)}
                if lv.lv:
                    out["levels"] = {"r1": _num(lv.lv["r1"], 2), "s1": _num(lv.lv["s1"], 2), "atr": _num(lv.ur.get("S"), 2), "gap": None}
        p = mgr.pos
        if p is not None:
            out["position"] = {"symbol": p.symbol, "side": p.side, "mode": p.mode, "entry": p.entry_px, "qty": p.qty,
                               "lots": p.lots, "sl": _num(p.sl, 2), "tp": _num(p.tp, 2), "entry_ts": p.entry_ts, "mark": p.mark,
                               "row_id": p.row_id, "leg": p.leg, "carried": bool(p.carried)}
        try:
            from app.db.sqlite import get_conn
            from app.db.live_rows import on_book   # ── LIVE_TRADES_TABLE_20261229 ──
            now = datetime.now(IST)
            day0 = int(now.replace(hour=0, minute=0, second=0, microsecond=0).timestamp())
            rows = get_conn().execute(on_book(get_conn(),
                "SELECT paper_trade_id, symbol, side, trade_mode, entry_price, exit_price, exit_reason, qty, state,"
                " entry_time, exit_time, sl_price, tp_price, pnl_value, net_pnl, trade_class FROM paper_trades"
                " WHERE strategy_name='SNX_V1' AND (candle_ts >= ? OR exit_price IS NULL OR exit_time >= ?)"
                " AND paper_trade_id NOT LIKE 'SHD:%' ORDER BY candle_ts DESC LIMIT 20"), (day0, day0)).fetchall()
            out["trades"] = [dict(r) for r in rows]
        except Exception:
            pass
        return out
    except Exception as e:
        return dict(_EMPTY, ok=False, error=repr(e))


@router.post("/square_off")
@close_for_licence
def snx_square_off():
    try:
        from app.engine.snx_v1.sphinx_runtime import get_snx_manager
        mgr = get_snx_manager()
        if mgr is None:
            return {"ok": False, "error": "runtime not up"}
        n = mgr.close_by_hand()                            # ── SNX_LIVE_SAFE_20261228 ── with the rest of a real buy that is still on its way; waits: that one has no end yet
        return {"ok": True, "closed": n, "waits": mgr.late is not None, "sale": bool(getattr(mgr.pos, "sale", None))}
    except Exception as e:
        return {"ok": False, "error": repr(e)}
