# backend/app/api/emc_state_routes.py
#
# ── EMBER_F_20270101 ── (TD-438) EMC_V1 "Ember", Edition F: state routes. A read-only panel payload built from the manager, the engine and its EmberDay
# (Sphinx's keys and shapes, plus "edition", "index", "size", "readings" and "ways"); a sane payload when the runtime never started. An unknown number is
# null. Prices tick on the frontend through LTPStore (the engine publishes every quote of the held option). A standard licence gets no rule and no reading.
from __future__ import annotations
from datetime import datetime, timedelta, timezone
from fastapi import APIRouter
from app.api.standard_view import close_for_licence, for_licence   # ── UI_SAY_IT_20261225 ── (TD-356) rules stay out for a standard licence

router = APIRouter(prefix="/api/emc_v1", tags=["EMC_V1"])
IST = timezone(timedelta(hours=5, minutes=30))

_EMPTY = {"ok": True, "running": False, "strategy": "EMC_V1", "edition": "F", "mode": "OFF", "phase": "OFFLINE", "ready": False,
          "position": None, "spot": None, "usual": None, "day": {}, "cfg": {}, "heartbeat_ts": None, "trades": [], "refused": None,
          "signals": [], "seen": [], "picks": [], "expiry": None, "index": None, "size": None, "switches": {}, "ways": [],
          "readings": {"at": None, "quiet": None, "loud": None, "puts": None, "need": {}, "history": {"N": 0, "S": 0}, "minutes": 0, "missed": 0, "note": None},
          "unsettled": None}               # a real order nobody has confirmed yet


def _num(v, digits):
    try:
        v = float(v)
        return round(v, digits) if v == v and abs(v) != float("inf") else None
    except (TypeError, ValueError):
        return None


@router.get("/state")
@for_licence
def emc_state():
    try:
        from app.engine.emc.emc_runtime import get_emc_manager, get_emc_engine
        from app.engine.emc import ember_core as core
        from app.engine.emc.ember_engine import LATE_OUT_M
        from app.engine.emc.ember_live import ways
        from app.engine.snx_v1.sphinx_feed import SAY
        from app.utils.fo_exchange import fo_exchange
        mgr, eng = get_emc_manager(), get_emc_engine()
        if mgr is None:
            return dict(_EMPTY)
        over = eng is not None and eng.over()              # the app stayed open: nothing of the day before is today's. Only an option that is still open stays on the panel
        out, own, live = dict(_EMPTY), mgr.cfg() or {}, None if over else getattr(eng, "live", None)
        cfg = dict(core.FLAT_DEFAULTS, **{k: own[k] for k in core.LIVE_KEYS if k in own})
        today = cfg if live is None else live.cfg          # the ways in and Sensex's switch are the day's: a change counts from the next one
        out.update({"running": True, "mode": mgr.mode(), "heartbeat_ts": getattr(eng, "last_poll_ts", None), "cfg": cfg, "unsettled": mgr.unsettled(),
                    "day": dict({"entries": 0, "exits": {}, "refused": None} if over else mgr.day_stats or {}, max_losing=int(cfg["max_losing"])),
                    "switches": {**{p: bool(today[f"{p}_on"]) for p in core.PARTS}, "sensex": bool(today["sensex_expiry_on"])},
                    "ways": ways(today, None if over else getattr(eng, "ix", None), None if live is None else live.book)})
        need = {k: float(cfg[k]) for k in ("quiet_in", "quiet_out", "loud_in")}
        out["readings"] = dict(_EMPTY["readings"], need=need)
        lv = {}
        if over:
            out["phase"] = eng.phase()
        elif eng is not None:
            out.update({"phase": eng.phase(), "ready": bool(eng.ready), "refused": eng.refused, "spot": eng.spot, "picks": list(eng.picks),
                        "expiry": eng.expiry.isoformat() if eng.expiry else None, "size": dict(eng.size) if eng.size else None})
            out["day"]["diag"] = dict(eng.diag)
            if eng.ix is not None:
                out["index"] = {"key": eng.ix, "name": SAY[eng.ix], "why": eng.why, "expiry": out["expiry"], "left": eng.left}
            out["readings"].update(history={ix: eng._stored(ix) for ix in core.INDEXES}, minutes=int(eng.answers), missed=int(eng.missed), note=eng.waits_for())
            if live is not None:
                m = eng.read_m
                with eng.lock:                             # (its own thread adds a minute meanwhile)
                    lv = live.levels()
                if m is not None:
                    out["readings"].update(at=core.hm(m), quiet=_num(live.quiet[m], 2), loud=_num(live.loud[m], 2), puts=_num(live.share[m], 2))
                out["usual"] = _num(live.u, 2)
                out["day"]["losing"] = sum(live.book.losing.values())
                out["seen"] = [{"at": core.hm(x), "text": t} for x, t in live.seen[-8:]]
                out["signals"] = [{"leg": s["leg"], "side": core.SIDES[s["side"]], "at": core.hm(s["m"]), "exit": None,
                                   "watched": False, "taken": bool(s["done"])} for s in live.signals[-10:]]
        p = mgr.pos
        if p is not None:
            old = bool(p.carried or over)                  # bought on an earlier day: sold at 09:16
            out["position"] = {"symbol": p.symbol, "side": p.side, "mode": p.mode, "entry": p.entry_px, "qty": p.qty,
                               "lots": p.lots, "sl": _num(p.sl, 2), "tp": _num(p.tp, 2), "entry_ts": p.entry_ts, "mark": p.mark,
                               "row_id": p.row_id, "leg": p.leg, "carried": old, "index": "S" if fo_exchange(p.symbol) == "BFO" else "N",
                               "signal": None if live is None or old else core.hm(eng._m(p.sig_ts)),
                               "out_by": core.hm(LATE_OUT_M) if old else None if live is None else core.hm(eng._out_by(p)),
                               **{k: _num(lv.get(k), 2) for k in ("index_in", "index_now", "index_stop", "index_target")}}
            if p.mode == "LIVE":
                out["position"]["guarded"] = mgr.stop_at_zerodha()       # its stop is an order at Zerodha too, or not yet
        try:
            from app.db.sqlite import get_conn
            from app.db.live_rows import on_book   # ── LIVE_TRADES_TABLE_20261229 ──
            now = datetime.now(IST)
            day0 = int(now.replace(hour=0, minute=0, second=0, microsecond=0).timestamp())
            rows = get_conn().execute(on_book(get_conn(),
                "SELECT paper_trade_id, symbol, side, trade_mode, entry_price, exit_price, exit_reason, qty, state,"
                " entry_time, exit_time, sl_price, tp_price, pnl_value, net_pnl, trade_class FROM paper_trades"
                " WHERE strategy_name='EMC_V1' AND (candle_ts >= ? OR exit_price IS NULL OR exit_time >= ?)"
                " AND paper_trade_id NOT LIKE 'SHD:%' ORDER BY candle_ts DESC LIMIT 20"), (day0, day0)).fetchall()
            out["trades"] = [dict(r) for r in rows]
        except Exception:
            pass
        return out
    except Exception as e:
        return dict(_EMPTY, ok=False, error=repr(e))


@router.post("/square_off")
@close_for_licence
def emc_square_off():
    try:
        from app.engine.emc.emc_runtime import get_emc_manager
        mgr = get_emc_manager()
        if mgr is None:
            return {"ok": False, "error": "runtime not up"}
        n = mgr.close_by_hand()                            # with the rest of a real buy that is still on its way; waits: that one has no end yet
        return {"ok": True, "closed": n, "waits": mgr.late is not None, "sale": bool(getattr(mgr.pos, "sale", None))}
    except Exception as e:
        return {"ok": False, "error": repr(e)}
