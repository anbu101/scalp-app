# backend/app/monitor/snapshot.py — ── FLEET_MONITOR_20261127 ── (TD-110)
#
# The once-a-minute LIVE picture of this install, from the SAME feed the
# Dashboard uses (api/fleet_today_routes: get_fleet_today for the rows and
# totals, _legs_for for the legs), so a number in the portal can never
# disagree with a number on the machine. LIVE book only.
#
#   build() -> {"day", "market_open", "totals", "rows", "legs", "marks", "warnings", "indices"}
#
# ── FLEET_WEB_HERO_20261218 ── (TD-296) `indices`: NIFTY / BANKNIFTY last price and previous close as the app's own
# index badges show them (MarketIndicesState, in memory: no broker call). The portal keeps one point a minute
# from them to draw the market behind the fleet's MTM on the website.
#
# ── FLEET_STRAT_DETAIL_20261221 ── (TD-311) what the portal needs to show how far an OPEN leg is from its exit:
#   `marks`  {leg id: [ltp, 1 if that mark is old else 0]} — the Dashboard feed's own mark of every open leg. It is
#            its own key because it moves every tick, while the shipper sends `legs` only when a leg changes.
#   `sl` / `tp` on an open leg — the stop and target prices its trade row holds (left out where there is none).
#   `target` on the row of a strategy that exits on its whole MTM, beside the feed's `stop`:
#            {"kind": "bank" | "target", "at": ₹ of day MTM}.
# Read only, own queries, never raises: a failure leaves the fields out and the legs as they were.
#
# ── IC_TRAIL_VIEW_20261222 ── (TD-319) `trails` {leg id: ICGroupManager.trail_view}: the high and the trailing SL of an
#   open condor adjustment buy. Its own key, like `marks`: it is sent on every tick, so a new high and the SL it gives
#   reach the portal together without the whole leg list being sent again.
#
# ── STILL_WORKING_20261224 ── (TD-343) `trouble` [{"text", "kind", "live", "since"}]: the LIVE strategies that have
#   stopped checking the market or cannot see prices, as the app says it itself. [] = all is well.
#
# `legs` are today's LIVE legs read from the trade tables (open, entered
# today, or exited today). The portal stores them by leg id, so its trade
# history comes from the database and a trade whose notify call never ran
# still shows up. Never raises: on any error returns {"error": ...}.
from __future__ import annotations

import os   # ── REMOTE_UPDATE_20261216 ──
import time
from typing import Any, Dict, List

ROW_KEYS = ("id", "mode", "state", "open_legs", "closed_trades", "carried", "realised",
            "unrealised", "gross", "charges", "net", "ltp_missing", "approx",
            "marks_stale", "stop", "first_entry_ts")
TOTAL_KEYS = ("gross", "net", "realised", "unrealised", "charges", "open_legs",
              "closed_trades", "risk_to_stops", "stops_known", "approx", "marks_stale",
              "week_net", "week_trades", "month_net", "month_trades",
              "week_from", "month_from")   # ── UI_CHECK_20261228 ── the first day each one counts
LEG_KEYS = ("id", "symbol", "short", "qty", "lots", "entry", "exit", "entry_ts",
            "exit_ts", "reason", "open", "gross", "charges", "net", "approx", "leg")
MAX_LEGS = 400
BROKER_FRESH_S = 600        # ── KITE_STATUS_PORTAL_20261127 ── older than this → not reported (job outside its window)


def _trading_day() -> bool | None:
    """── KITE_ATTN_HOURS_20261218 ── today (IST) is an NSE session by the app's calendar (weekday, not a
    holiday). The portal shows "Kite not logged in" on Needs attention only on such a day. None = unknown."""
    try:
        from app.utils.market_hours import is_trading_day
        return bool(is_trading_day())
    except Exception:
        return None


_CHIP: Dict[str, Any] = {}
CHIP_CACHE_S = 30


def _header_chip_status() -> Dict[str, Any] | None:
    """── KITE_STATUS_ANYTIME_20261130 ── (TD-137) the same answer as the app header's Zerodha / "No Broker" chip
    (api/zerodha_routes.py /status: credentials saved AND zerodha_manager.is_trade_ready()). Local only — no call
    to Kite. None when it cannot be read (e.g. broker modules not loaded)."""
    try:
        from app.api import zerodha_routes as ZR
        creds = ZR.load_credentials()
        ready = bool(creds) and bool(ZR.zerodha_manager.is_trade_ready())
        logged_in = ready
        if not ready and creds:
            try:
                from app.brokers.zerodha_auth import is_token_valid
                logged_in = bool(is_token_valid())
            except Exception:
                logged_in = False
        return {"logged_in": logged_in, "trade_ready": ready}
    except Exception:
        return None


def broker_status(now: float) -> Dict[str, Any] | None:
    """── KITE_STATUS_PORTAL_20261127 ── (TD-112) this machine's Kite session as the 2-minute broker watch last
    saw it: {"logged_in", "trade_ready", "checked_at"}.
    ── KITE_STATUS_ANYTIME_20261130 ── (TD-137) the watch runs only 08:00–15:59 on weekdays, so before 08:30, after the close and at
    weekends there was no answer and the portal showed nothing — Anbu, 30 Nov 07:16: two machines not logged in,
    no sign of it. Now, when the watch has no fresh answer, the app header chip's own answer is sent (cached 30 s).
    None only when neither can be read."""
    try:
        from app.jobs.broker_session_watch import LAST
        ts = float(LAST.get("ts") or 0)
        if ts and now - ts <= BROKER_FRESH_S:
            return {"logged_in": bool(LAST.get("logged_in")), "trade_ready": bool(LAST.get("trade_ready")),
                    "checked_at": int(ts)}
    except Exception:
        pass
    if not _CHIP or now - float(_CHIP.get("at") or 0) > CHIP_CACHE_S:
        st = _header_chip_status()
        _CHIP.clear()
        _CHIP.update(at=now, st=st)
    st = _CHIP.get("st")
    return dict(st, checked_at=int(_CHIP["at"])) if st else None


def trade_ready_now(now: float) -> bool | None:
    """── KITE_CHANGE_NOW_20261130 ── (TD-141) just "can this machine trade on Kite now?", asked every 5 s by the
    shipper to spot a login / logout: the broker watch's fresh answer, else saved credentials AND the manager's
    trade-ready flag. Local only — unlike broker_status() it never validates the token with Kite. None = unknown."""
    try:
        from app.jobs.broker_session_watch import LAST
        ts = float(LAST.get("ts") or 0)
        if ts and now - ts <= BROKER_FRESH_S:
            return bool(LAST.get("trade_ready"))
    except Exception:
        pass
    try:
        from app.api import zerodha_routes as ZR
        return bool(ZR.load_credentials()) and bool(ZR.zerodha_manager.is_trade_ready())
    except Exception:
        return None


INDEX_KEYS = ("NIFTY", "BANKNIFTY", "SENSEX")   # ── FLEET_WEB_HERO_20261218 ──   ── SENSEX_TICKER_20261230 ──


def indices() -> Dict[str, Any]:
    """── FLEET_WEB_HERO_20261218 ── {"NIFTY": {"ltp", "prev_close"}, …} for an index whose both numbers are known and
    above zero; {} when the index state cannot be read. Never raises."""
    try:
        from app.marketdata.market_indices_state import MarketIndicesState
        snap = MarketIndicesState.snapshot() or {}
    except Exception:
        return {}
    out = {}
    for idx in INDEX_KEYS:
        s = snap.get(idx) if isinstance(snap, dict) else None
        ltp, prev = (s or {}).get("ltp"), (s or {}).get("prev_close")
        if all(isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0 for v in (ltp, prev)):
            out[idx] = {"ltp": round(float(ltp), 2), "prev_close": round(float(prev), 2)}
    return out


def _pick(d: Dict[str, Any], keys) -> Dict[str, Any]:
    return {k: d.get(k) for k in keys}


def _px(v: Any):
    """A recorded stop / target price: a positive number, or None (0 and blanks mean "none")."""
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return round(f, 2) if f > 0 else None


def _levels(F, sid: str) -> Dict[str, tuple]:
    """── FLEET_STRAT_DETAIL_20261221 ── {leg id: (sl, tp)} of a strategy's OPEN LIVE legs, as its trade rows hold them
    (the ids are closed_recent's: "LIVE:<row id>"). Each store is read on its own; one that fails is skipped."""
    out: Dict[str, tuple] = {}
    import sqlite3
    try:
        with sqlite3.connect(F._db_path(), timeout=5) as conn:
            for sql in ("SELECT trade_id, sl_price, tp_price FROM trades WHERE strategy_id=? AND exit_time IS NULL",
                        "SELECT paper_trade_id, sl_price, tp_price FROM paper_trades WHERE strategy_name=?"
                        " AND state='OPEN' AND UPPER(COALESCE(trade_mode,''))='LIVE'"):
                try:
                    for rid, sl, tp in conn.execute(sql, (sid,)):
                        out[f"LIVE:{rid}"] = (_px(sl), _px(tp))
                except Exception:
                    pass
    except Exception:
        pass
    tbl = getattr(F, "PRIVATE_TABLES", {}).get(sid)
    if tbl:
        try:
            from app.api.trade_history_routes import _query_tma_live
            for d in _query_tma_live(None, None, table=tbl, strategy_id=sid) or []:
                if d.get("state") == "OPEN":
                    out[f"LIVE:{d.get('trade_id')}"] = (_px(d.get("sl_price")), _px(d.get("tp_price")))
        except Exception:
            pass
    try:   # ── UI_CHECK_20261228 ── (DEF-355) a condor's stop as it is now: its row keeps the one it was entered with
        from app.api.live_stops import of
        for rid, now_ in (of(sid) or {}).items():
            if f"LIVE:{rid}" in out and now_["sl"]:
                out[f"LIVE:{rid}"] = (_px(now_["sl"]), out[f"LIVE:{rid}"][1])
    except Exception:
        pass
    return out


def _trails(sid: str) -> Dict[str, dict]:
    """── IC_TRAIL_VIEW_20261222 ── {leg id: trailing SL} of a condor's open LIVE adjustment buys, from the engine."""
    out: Dict[str, dict] = {}
    if sid not in ("IC_V1", "IC_V2", "IC_V4"):
        return out
    try:
        from app.engine.ic.ic_runtime import get_ic_manager
        gm = get_ic_manager(sid)
        core = gm.current_group() if gm is not None and not gm.is_paper() else None
        for lid in list(core.legs) if core is not None else []:
            v, rid = gm.trail_view(lid), gm.leg_runtime(lid).get("db_id")
            if v and rid:
                out[f"LIVE:{rid}"] = v
    except Exception:
        pass
    return out


def _target_for(sid: str, now: float):
    """── FLEET_STRAT_DETAIL_20261221 ── the day-MTM level at which a whole-MTM strategy books, beside the feed's
    `stop`: Tigris / Tigris 2's MTM target when one is set, else Tigris 2's next bank while one can still happen
    (the bank is measured on the basket since the last bank, so its level in day MTM = target + bank base + the noon
    buy's own P&L). None when the strategy has no such level, or it cannot be read."""
    if sid not in ("TSG_V1", "TSG_V2"):
        return None
    try:
        from app.engine.tsg import tsg_runtime as _tr
        gm = _tr.get_tsg_manager() if sid == "TSG_V1" else _tr.get_tsg2_manager()
        if gm is None or getattr(gm, "_core", None) is None:
            return None
        if not gm._lock.acquire(timeout=0.25):   # the engine is mid-tick: no level this time, never wait on it
            return None
        try:
            c = gm._core
            if c is None or not c.open_ids():
                return None
            if float(getattr(c, "mtm_target", 0) or 0) > 0:
                return {"kind": "target", "at": round(float(c.mtm_target), 2)}
            bank = float(getattr(c, "bank_target", 0) or 0)
            if bank <= 0 or getattr(c, "post_sl", False) or getattr(c, "stopped", False):
                return None
            if int(getattr(c, "bank_max", 0) or 0) > 0 and int(getattr(c, "banks", 0) or 0) >= int(c.bank_max):
                return None
            hhmm = time.strftime("%H:%M", time.gmtime(float(now) + 19800))   # IST
            if hhmm > str(getattr(c, "bank_cutoff", "") or "23:59"):
                return None
            return {"kind": "bank", "at": round(bank + float(getattr(c, "bank_base", 0) or 0) + float(c.noon_mtm({})), 2)}
        finally:
            gm._lock.release()
    except Exception:
        return None


def _trouble() -> list:
    """── STILL_WORKING_20261224 ──"""
    try:
        from app.services.still_working import problems
        return [p for p in problems() if p["live"]]
    except Exception:
        return []


def build() -> Dict[str, Any]:
    try:
        from app.api import fleet_today_routes as F
        from app.api import closed_recent_routes as CR
        from app.config.strategy_display import codename
        now = int(time.time())
        feed = F.get_fleet_today()
        if not feed.get("ok"):
            return {"error": str(feed.get("error") or "fleet feed not ok")[:300]}
        rows = []
        for r in feed.get("strategies") or []:
            if r.get("book") != "LIVE":
                continue
            row = _pick(r, ROW_KEYS)
            row["codename"] = codename(r.get("id"))
            if r.get("open_legs"):   # ── FLEET_STRAT_DETAIL_20261221 ──
                row["target"] = _target_for(str(r.get("id")), now)
            ev = r.get("last_event")
            row["last_event"] = ({"ts": ev.get("ts"), "kind": ev.get("kind"), "text": str(ev.get("text") or "")[:160]}
                                 if isinstance(ev, dict) else None)
            rows.append(row)
        day0 = CR._day_start(now)
        warns: List[str] = []
        legs = []
        marks: Dict[str, list] = {}   # ── FLEET_STRAT_DETAIL_20261221 ──
        trails: Dict[str, dict] = {}   # ── IC_TRAIL_VIEW_20261222 ──
        for row in rows:
            sid = row["id"]
            if row.get("open_legs"):   # ── IC_TRAIL_VIEW_20261222 ──
                trails.update(_trails(str(sid)))
            lv = None   # ── FLEET_STRAT_DETAIL_20261221 ── read once per strategy, only when it has an open leg
            try:
                for lg in F._legs_for(sid, warns):
                    if lg.get("book") != "LIVE":
                        continue
                    if not (lg.get("open") or int(lg.get("entry_ts") or 0) >= day0
                            or int(lg.get("exit_ts") or 0) >= day0):
                        continue
                    x = _pick(lg, LEG_KEYS)
                    x["strategy_id"] = sid
                    if lg.get("open"):   # ── FLEET_STRAT_DETAIL_20261221 ── live price, stop and target of an open leg
                        try:
                            ltp, _mts, stale = F._mark(lg.get("symbol"), now)
                            if ltp is not None:
                                marks[str(lg.get("id"))] = [round(float(ltp), 2), 1 if stale else 0]
                            if lv is None:
                                lv = _levels(F, sid)
                            sl, tp = lv.get(str(lg.get("id")), (None, None))
                            if sl is not None:
                                x["sl"] = sl
                            if tp is not None:
                                x["tp"] = tp
                        except Exception:
                            pass
                    legs.append(x)
            except Exception as e:
                warns.append(f"{sid} legs: {e!r}"[:200])
        legs.sort(key=lambda x: int(x.get("entry_ts") or 0), reverse=True)
        return {"broker": broker_status(time.time()),     # ── KITE_STATUS_PORTAL_20261127 ──
                "day": feed.get("day"),
                "market_open": bool((feed.get("session") or {}).get("market_open")),
                "trading_day": _trading_day(),   # ── KITE_ATTN_HOURS_20261218 ──
                "totals": _pick((feed.get("totals") or {}).get("LIVE") or {}, TOTAL_KEYS),
                "rows": rows, "legs": legs[:MAX_LEGS],
                "marks": {x["id"]: marks[x["id"]] for x in legs[:MAX_LEGS] if x.get("id") in marks},   # ── FLEET_STRAT_DETAIL_20261221 ──
                "trails": trails,   # ── IC_TRAIL_VIEW_20261222 ──
                "warnings": [str(w)[:200] for w in (list(feed.get("warnings") or []) + warns)][:20],
                "vps": os.getenv("SCALP_SUPERVISED", "").strip().lower() == "systemd",   # ── REMOTE_UPDATE_20261216 ──
                "trouble": _trouble(),   # ── STILL_WORKING_20261224 ──
                "indices": indices()}   # ── FLEET_WEB_HERO_20261218 ──
    except Exception as e:
        return {"error": repr(e)[:300]}
