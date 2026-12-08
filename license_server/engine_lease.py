# license_server/engine_lease.py
#
# ── ENGINE_LEASE_20261208 ── (TD-172, VPS_MODE.md phase 4) one LIVE engine per
# broker account.
# ============================================================================
# Two Scalp Terminals trading one Zerodha account double every order. The
# licence does not stop it: each machine has its own key, and nothing ties a
# key to a Kite account (VPS_MODE.md section 12). INSTANCE_GUARD_20261115
# notices a second engine from its order tags, but only after it has traded.
#
# This is the lease that stops the first order. An app with a LIVE strategy
# POSTs /engine_lease {action: claim, account} every 60 s, where account is a
# hash of broker + client id (the client id itself never reaches this server).
#   * no holder, the same holder (licence key + machine id), or a holder
#     silent for TTL_S                      → granted, this caller holds it
#   * another holder seen within TTL_S      → refused, with its label
# A holder that stops being LIVE sends {action: release}; one that just
# stops (laptop shut, app closed) frees the account TTL_S after its last claim.
#
# The app treats "no answer" as "carry on" (fail-open, Anbu's call 8 Dec):
# an outage of this server never stops anyone trading.
#
# STORAGE: engine_leases.json beside liveness.json. Small: one entry per
# account that was ever LIVE.
# ============================================================================

from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path

TTL_S = 180

_DATA_DIR = Path(os.environ.get("LICSRV_DATA_DIR",
                                Path(__file__).resolve().parent / "data"))
STATE_FILE = _DATA_DIR / "engine_leases.json"
_lock = threading.Lock()


def _load() -> dict:
    try:
        return json.loads(STATE_FILE.read_text())
    except Exception:
        return {}


def _save(state: dict) -> None:
    try:
        _DATA_DIR.mkdir(parents=True, exist_ok=True)
        tmp = STATE_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(state, indent=1))
        os.replace(tmp, STATE_FILE)
    except Exception as e:
        print(f"[ENGINE_LEASE] save failed: {e!r}")


def _answer(granted: bool, rec: dict, now: int) -> dict:
    return {"ok": True, "granted": granted, "ttl": TTL_S,
            "holder": rec.get("label") or "", "holder_since": rec.get("since"),
            "holder_seen_s": now - int(rec.get("seen") or now)}


def claim(account: str, key: str, machine_id: str, label: str, now: int | None = None) -> dict:
    """Called by the /engine_lease route after the key/machine pair validated."""
    now = int(now if now is not None else time.time())
    with _lock:
        st = _load()
        rec = st.get(account) or {}
        mine = rec.get("key") == key and rec.get("machine_id") == machine_id
        fresh = now - int(rec.get("seen") or 0) < TTL_S
        if rec and not mine and fresh:
            return _answer(False, rec, now)
        if not mine or not fresh:
            if rec and not mine:
                print(f"[ENGINE_LEASE] {account[:8]}… taken over from {rec.get('label')!r} "
                      f"(silent {now - int(rec.get('seen') or 0)} s) by {label!r}")
            rec = {"key": key, "machine_id": machine_id, "since": now}
        rec.update(label=(label or "")[:64], seen=now)
        st[account] = rec
        _save(st)
        return _answer(True, rec, now)


def release(account: str, key: str, machine_id: str) -> dict:
    """Only the holder can release; anyone else's release changes nothing."""
    with _lock:
        st = _load()
        rec = st.get(account) or {}
        if rec.get("key") == key and rec.get("machine_id") == machine_id:
            del st[account]
            _save(st)
            return {"ok": True, "released": True}
    return {"ok": True, "released": False}


def snapshot(now: int | None = None) -> dict:
    """Admin view: holder label and age per account (keys shortened)."""
    now = int(now if now is not None else time.time())
    with _lock:
        st = _load()
    return {a[:8]: {"label": r.get("label"), "key": str(r.get("key") or "")[:6] + "…",
                    "since": r.get("since"), "silent_for_s": now - int(r.get("seen") or 0),
                    "active": now - int(r.get("seen") or 0) < TTL_S}
            for a, r in st.items()}
