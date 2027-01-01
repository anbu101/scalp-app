# backend/app/monitor/tap.py — ── FLEET_MONITOR_20261127 ── (TD-110)
#
# The one-line taps api/telegram_api.py calls from its notify_* functions:
#
#   trade(kind, data)              TRADE_ENTRY / TRADE_EXIT (single-leg)
#   group(kind, data, pnl=None)    GROUP_ENTRY / GROUP_EXIT (baskets)
#   alert(kind, data, mode=None)   CRITICAL / ORDER_REJECTED / SYSTEM_ALERT
#
# Each builds an ALLOWLISTED payload (no button, URL, token or free-form
# extra key can leak) and enqueues it. LIVE only:
#   * a trade/group event ships only when its own mode is "live" (the mode
#     of the position, not the strategy's current setting, so an exit after
#     the strategy is switched OFF still ships; a PAPER_LIVE paper twin
#     reports mode "paper" and stays home);
#   * a CRITICAL ships unless notify_critical resolved it as PAPER;
#   * ORDER_REJECTED and SYSTEM_ALERT are broker/system facts: always ship.
# Never raises.
from __future__ import annotations

import threading
import time
from typing import Any, Dict, Optional, Tuple

from app.monitor import outbox

_TXT = 1000


def _s(v: Any, n: int = 120) -> Optional[str]:
    if v is None:
        return None
    return str(v)[:n]


def _f(v: Any) -> Optional[float]:
    try:
        return None if v is None or v == "" else round(float(v), 4)
    except Exception:
        return None


def _i(v: Any) -> Optional[int]:
    try:
        return None if v is None or v == "" else int(float(v))
    except Exception:
        return None


def _codename(sid: Optional[str]) -> Optional[str]:
    if not sid:
        return None
    try:
        from app.config.strategy_display import codename
        return _s(codename(sid), 60)
    except Exception:
        return _s(sid, 60)


def _is_live(mode: Any) -> bool:
    return str(mode or "live").strip().lower() == "live"


def _action(d: dict) -> str:
    """# ── TRADE_SIDE_20261216 ── (TD-253) BUY or SELL for a single-leg trade, from what the caller gave:
    action, trade_direction / direction (LONG / SHORT), or a side that already says BUY / SELL; else ""."""
    for k in ("action", "trade_direction", "direction", "side"):
        v = str(d.get(k) or "").strip().upper()
        if v in ("BUY", "LONG"):
            return "BUY"
        if v in ("SELL", "SHORT"):
            return "SELL"
    return ""


def trade(kind: str, data: dict) -> Optional[int]:
    try:
        d = data or {}
        if not _is_live(d.get("mode")):
            return None
        sid = _s(d.get("strategy_id"), 40)
        return outbox.enqueue(kind, {
            "strategy_id": sid, "codename": _codename(sid),
            "symbol": _s(d.get("symbol"), 60), "side": _s(d.get("side"), 12),
            "qty": _i(d.get("quantity") if d.get("quantity") is not None else d.get("qty")),
            "entry_price": _f(d.get("entry_price")), "exit_price": _f(d.get("exit_price")),
            "pnl": _f(d.get("pnl")), "sl": _f(d.get("sl")), "tp": _f(d.get("tp")),
            "reason": _s(d.get("exit_reason") or d.get("reason"), 60),
            "note": _s(d.get("note"), 300),
            "action": _action(d),   # ── TRADE_SIDE_20261216 ──
        })
    except Exception:
        return None


def _leg(leg: dict) -> dict:
    return {"leg_id": _s(leg.get("leg_id"), 40), "action": _s(leg.get("action"), 8),
            "opt_type": _s(leg.get("opt_type"), 4), "symbol": _s(leg.get("symbol"), 60),
            "strike": _f(leg.get("strike")), "qty": _i(leg.get("qty")),
            "entry_price": _f(leg.get("entry_price")), "exit_price": _f(leg.get("exit_price")),
            "pnl": _f(leg.get("pnl"))}


def group(kind: str, data: dict, pnl: Optional[float] = None) -> Optional[int]:
    try:
        d = data or {}
        if not _is_live(d.get("mode")):
            return None
        sid = _s(d.get("strategy_id"), 40)
        legs = [_leg(x) for x in (d.get("legs") or []) if isinstance(x, dict)][:12]
        return outbox.enqueue(kind, {
            "strategy_id": sid, "codename": _codename(sid),
            "expiry": _s(d.get("expiry"), 10), "lots": _i(d.get("lots")),
            "reason": _s(d.get("reason"), 60), "note": _s(d.get("note"), 300),
            "pnl": _f(pnl), "legs": legs,
        })
    except Exception:
        return None


def alert(kind: str, data: dict, mode: Optional[str] = None) -> Optional[int]:
    try:
        d = data or {}
        if kind == "CRITICAL" and str(mode or "").upper() == "PAPER":
            return None
        sid = _s(d.get("strategy_id"), 40)
        if kind == "CRITICAL":
            _paired_critical(sid)                 # ── BELL_TO_PORTAL_20261201 ──
        msg = d.get("message")
        if kind == "ORDER_REJECTED":
            msg = d.get("status_message") or msg or "Order rejected by broker"
        return outbox.enqueue(kind, {
            "strategy_id": sid, "codename": _codename(sid),
            "severity": _s(d.get("severity") or ("error" if kind != "SYSTEM_ALERT" else "info"), 10),
            "title": _s(d.get("title"), 60), "message": _s(msg, _TXT),
            "symbol": _s(d.get("symbol"), 60), "order_id": _s(d.get("order_id"), 40),
            "mode": _s(mode, 12),
        })
    except Exception:
        return None


# ── BELL_TO_PORTAL_20261201 BEGIN ────────────────────────────────────────
# 1 Dec 2026: IC_V2 L1's stop GTT failed at entry (record_alert "IC_GTT_FAIL",
# severity error): the bell rang on Dhivakar's Mac, the Fleet Monitor never
# heard of it. 34 error-level alerts (GTT failures, dead entries, partial
# fills, relay down, kill …) reached only the bell; only notify_critical /
# order-rejected / system alerts were shipped. Now every LIVE error / critical
# in-app alert is shipped as a CRITICAL too (the portal relays it to Telegram).
#   * one event, one row: a site that calls BOTH record_alert and
#     notify_critical (either order, within PAIR_S for the same strategy)
#     ships notify_critical's row only — an unsent bell row is taken back;
#   * the same (code, strategy, symbol) ships at most once per REPEAT_S (an
#     alert raised on a loop cannot flood the portal or the channel);
#   * LIVE only: mode "paper", or a strategy configured PAPER, stays home.
PAIR_S = 3.0
REPEAT_S = 600.0
_bell_lock = threading.Lock()
_last_crit: Dict[str, float] = {}               # strategy -> last notify_critical CRITICAL
_last_bell: Dict[str, Tuple[float, int]] = {}   # strategy -> (ts, seq) last forwarded bell row
_last_key: Dict[Tuple[str, str, str], float] = {}


def _clock() -> float:
    return time.time()


SAYS_ITS_MODE = ("SNX_V1", "BB_V3", "EMC_V1")   # ── EMBER_F_20270101 ── EMC_V1 ── BB3_LIVE_20261229 ── BB_V3 ── SNX_LIVE_SAFE_20261228 ── (DEF-343) its alerts say themselves whether real money is in them: a real order that is still out is
                                   # told although the strategy was set to PAPER meanwhile


def _configured_paper(sid: str) -> bool:
    if not sid or sid in SAYS_ITS_MODE:
        return False
    try:
        from app.config.strategy_loader import load_strategy_config
        return str((load_strategy_config(sid) or {}).get("trade_execution_mode") or "").upper() == "PAPER"
    except Exception:
        return False                             # unreadable → ship (fail loud)


def _paired_critical(sid: Optional[str]) -> None:
    """notify_critical is shipping a CRITICAL for sid: take back a bell row
    forwarded for the same event a moment ago (not shipped yet)."""
    try:
        now, k = _clock(), sid or ""
        with _bell_lock:
            _last_crit[k] = now
            b = _last_bell.pop(k, None)
        if b and now - b[0] < PAIR_S:
            outbox.discard(b[1])
    except Exception:
        pass


def bell(code: str, message: str, severity: Any, strategy_id: Any = "",
         symbol: Any = "", mode: Any = "live") -> Optional[int]:
    """record_alert's forward to the portal. Never raises."""
    try:
        if str(severity or "").lower() not in ("error", "critical"):
            return None
        if str(mode or "live").strip().lower() != "live":
            return None
        sid = _s(strategy_id, 40) or ""
        if _configured_paper(sid):
            return None
        now = _clock()
        key = (str(code or ""), sid, str(symbol or ""))
        with _bell_lock:
            if now - _last_crit.get(sid, -1e18) < PAIR_S:
                return None                      # notify_critical just shipped this event
            if now - _last_key.get(key, -1e18) < REPEAT_S:
                return None
            _last_key[key] = now
            if len(_last_key) > 2000:            # bounded memory
                for kk in [kk for kk, t in _last_key.items() if now - t >= REPEAT_S]:
                    _last_key.pop(kk, None)
        seq = outbox.enqueue("CRITICAL", {
            "strategy_id": sid or None, "codename": _codename(sid),
            "severity": _s(str(severity).lower(), 10), "title": _s(code, 60),
            "message": _s(message, _TXT), "symbol": _s(symbol, 60) or None,
            "order_id": None, "mode": "live",
        })
        if seq is not None:
            with _bell_lock:
                _last_bell[sid] = (now, seq)
        return seq
    except Exception:
        return None


def _reset_bell_for_tests() -> None:
    with _bell_lock:
        _last_crit.clear(); _last_bell.clear(); _last_key.clear()
# ── BELL_TO_PORTAL_20261201 END ──────────────────────────────────────────
