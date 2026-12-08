"""engine_lease.py — ENGINE_LEASE_20261208 (TD-172, VPS_MODE.md phase 4)

One LIVE engine per Zerodha account, across machines. With a VPS, the same
person can have Scalp Terminal on a Mac and on a server, each with its own
licence key; both LIVE on one Kite account would double every order.
INSTANCE_GUARD_20261115 spots the other engine from its order tags, but only
after that engine has traded. This lease stops the first order.

  * While any Zerodha strategy is LIVE or PAPER_LIVE, the app claims its
    account on the licence server every 60 s (from the liveness ping loop):
    POST /engine_lease {action: claim, account: hash(broker + client id)}.
    The client id itself never leaves this machine.
  * Refused (another machine claimed it within 3 minutes) → NEW entries are
    refused through instance_guard.blocked() — the gate place_sell_entry
    already has; every strategy unwinds an entry whose sell is refused.
    Exits are never blocked. A critical page, again every 10 minutes.
  * No strategy LIVE any more → the claim is released, so the other machine
    can take over at once; an app that just stops frees it after 3 minutes.
  * FAIL-OPEN (Anbu, 8 Dec): no answer, an old server (404) or a licence
    problem is "carry on". A refusal lasts REFUSAL_KEEP_S after the server
    last said so, then fades if the server stays silent.

Cost on the order path: none — blocked() reads memory only.
"""
from __future__ import annotations

import hashlib
import platform
import threading
import time
from typing import Dict, Optional

REFUSAL_KEEP_S = 300.0
REPAGE_S = 600.0
TIMEOUT_S = 8.0
LIVE_MODES = ("LIVE", "PAPER_LIVE")

_LOCK = threading.RLock()
_S: Dict = {"account": None, "granted": None, "holder": "", "answered_at": 0.0,
            "claimed": False, "server": None, "last_page": 0.0}


def _audit(msg: str) -> None:
    try:
        from app.event_bus.audit_logger import write_audit_log
        write_audit_log(f"[ENGINE_LEASE] {msg}")
    except Exception:
        pass


def account_hash(broker: str, client_id: str) -> str:
    return hashlib.sha256(f"{broker.upper()}:{client_id.strip().upper()}".encode()).hexdigest()[:32]


def set_account(broker: str, client_id: Optional[str]) -> None:
    """The broker session tells us whose account this is (Kite profile)."""
    if not client_id:
        return
    acc = account_hash(broker, str(client_id))
    with _LOCK:
        if _S["account"] != acc:
            if _S["account"]:
                _audit("broker account changed — lease state reset")
            _S.update(account=acc, granted=None, holder="", answered_at=0.0, claimed=False)


def live_strategies() -> list:
    """Zerodha strategies in LIVE / PAPER_LIVE (one config read each, every 60 s)."""
    out = []
    try:
        from app.config.strategy_loader import STRATEGY_DIR, load_strategy_config
        from app.config.account_bindings import resolve_broker
        for p in sorted(STRATEGY_DIR.glob("*.json")):
            sid = p.stem
            try:
                mode = str((load_strategy_config(sid) or {}).get("trade_execution_mode") or "OFF").upper()
                if mode in LIVE_MODES and resolve_broker(sid) == "ZERODHA":
                    out.append(sid)
            except Exception:
                continue
    except Exception:
        pass
    return out


def _post(action: str) -> Optional[dict]:
    """The server's answer, or None for no usable answer (fail-open)."""
    try:
        from app.license.license_client import KEY_FILE, _read_text, post_device
        from app.license.machine_id import device_ids
        key = (_read_text(KEY_FILE) or "").strip()
        if not key or not _S["account"]:
            return None
        r = post_device("/engine_lease", {"key": key, **device_ids(), "label": platform.node()[:64],
                                          "account": _S["account"], "action": action}, TIMEOUT_S)
        if r.status_code == 404:
            if _S["server"] != "old":
                _audit("licence server has no /engine_lease yet — guard off until it is deployed")
            _S["server"] = "old"
            return None
        data = r.json() if r.status_code < 500 else None
        if not isinstance(data, dict) or not data.get("ok"):
            return None
        _S["server"] = "ok"
        return data
    except Exception:
        return None


def tick(now: Optional[float] = None) -> None:
    """One round, from the liveness ping loop (every 60 s). Never raises."""
    try:
        now = float(now if now is not None else time.time())
        if not _S["account"]:
            return
        live = live_strategies()
        if not live:
            if _S["claimed"]:
                ans = _post("release")
                with _LOCK:
                    _S.update(claimed=False, granted=None, holder="")
                _audit(f"no LIVE strategy — lease released ({'done' if ans else 'no answer; frees in 3 min'})")
            return
        ans = _post("claim")
        if ans is None:
            return                                   # fail-open: keep what we knew
        granted = bool(ans.get("granted"))
        with _LOCK:
            was = _S["granted"]
            _S.update(granted=granted, holder=str(ans.get("holder") or ""), answered_at=now,
                      claimed=_S["claimed"] or granted)
        if granted and was is not True:
            _audit(f"lease held for this Zerodha account ({', '.join(live)} LIVE)")
        if not granted:
            if was is not False:
                _audit(f"REFUSED: {blocked(now)}")
            _maybe_page(now)
    except Exception as e:
        _audit(f"tick error swallowed: {e!r}")


def blocked(now: Optional[float] = None) -> Optional[str]:
    """Why new entries are refused, or None. Memory only."""
    now = float(now if now is not None else time.time())
    with _LOCK:
        if _S["granted"] is not False or now - _S["answered_at"] > REFUSAL_KEEP_S:
            return None
        who = _S["holder"] or "another machine"
    return (f"ANOTHER SCALP TERMINAL ({who}) is LIVE on this Zerodha account — new entries "
            f"refused here; exits continue. Stop it there (or set its strategies off LIVE) to trade here")


def _maybe_page(now: float) -> None:
    msg = blocked(now)
    if not msg:
        return
    with _LOCK:
        if now - _S["last_page"] < REPAGE_S:
            return
        _S["last_page"] = now
    try:
        from app.api.telegram_api import notify_critical
        notify_critical({"message": f"{msg}. Two engines on one account double every order.",
                         "severity": "error"})
    except Exception:
        pass


def snapshot() -> dict:
    with _LOCK:
        return {"account_known": bool(_S["account"]), "granted": _S["granted"], "holder": _S["holder"],
                "answered_at": _S["answered_at"], "server": _S["server"], "blocked": blocked()}


def reset_for_tests() -> None:
    with _LOCK:
        _S.update(account=None, granted=None, holder="", answered_at=0.0, claimed=False,
                  server=None, last_page=0.0)
