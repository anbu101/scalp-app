# backend/app/monitor/snapshot.py — ── FLEET_MONITOR_20261127 ── (TD-110)
#
# The once-a-minute LIVE picture of this install, from the SAME feed the
# Dashboard uses (api/fleet_today_routes: get_fleet_today for the rows and
# totals, _legs_for for the legs), so a number in the portal can never
# disagree with a number on the machine. LIVE book only.
#
#   build() -> {"day", "market_open", "totals", "rows", "legs", "warnings", "indices"}
#
# ── FLEET_WEB_HERO_20261218 ── (TD-296) `indices`: NIFTY / BANKNIFTY last price and previous close as the app's own
# index badges show them (MarketIndicesState, in memory: no broker call). The portal keeps one point a minute
# from them to draw the market behind the fleet's MTM on the website.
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
              "week_net", "week_trades", "month_net", "month_trades")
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


INDEX_KEYS = ("NIFTY", "BANKNIFTY")   # ── FLEET_WEB_HERO_20261218 ──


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
            ev = r.get("last_event")
            row["last_event"] = ({"ts": ev.get("ts"), "kind": ev.get("kind"), "text": str(ev.get("text") or "")[:160]}
                                 if isinstance(ev, dict) else None)
            rows.append(row)
        day0 = CR._day_start(now)
        warns: List[str] = []
        legs = []
        for row in rows:
            sid = row["id"]
            try:
                for lg in F._legs_for(sid, warns):
                    if lg.get("book") != "LIVE":
                        continue
                    if not (lg.get("open") or int(lg.get("entry_ts") or 0) >= day0
                            or int(lg.get("exit_ts") or 0) >= day0):
                        continue
                    x = _pick(lg, LEG_KEYS)
                    x["strategy_id"] = sid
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
                "warnings": [str(w)[:200] for w in (list(feed.get("warnings") or []) + warns)][:20],
                "vps": os.getenv("SCALP_SUPERVISED", "").strip().lower() == "systemd",   # ── REMOTE_UPDATE_20261216 ──
                "indices": indices()}   # ── FLEET_WEB_HERO_20261218 ──
    except Exception as e:
        return {"error": repr(e)[:300]}
