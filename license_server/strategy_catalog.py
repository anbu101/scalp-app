# license_server/strategy_catalog.py
# ── LICENSE_STRATEGY_LIST_20261228 ── (TD-391, DEF-351) the ONE list of strategies the licence server knows.
# ============================================================================
# Until now License Admin had its list typed into admin_ui.html, a second copy in server.py and a third in
# onboard.py. Every new strategy had to be added by hand and the licence server deployed by hand, so EMC_V1,
# IC_V4, TSG_V2 and BB_V3 were each missing when Anbu wanted to give them to someone.
#
# Now the list is made FROM THE APP (gen_strategy_defaults.py → strategy_list.json) and reaches this server
# in two ways:
#   1. with every deploy of the licence server (strategy_list.json beside this file);
#   2. by itself with every app release: the release carries strategy_list.json, and this module reads it when
#      License Admin is opened (at most once in 10 minutes). No licence deploy is needed for a new strategy.
# The last good copy is kept on disk, so a restart while GitHub cannot be reached loses nothing.
#
# The list is the two together: a strategy that is in either one can be given. Where both have a strategy, the
# release says what it looks like. It holds ids, codenames, lots fields and the "admins only" mark, no settings.
# ============================================================================
from __future__ import annotations

import json
import os
import re
import threading
import time
import urllib.request
from pathlib import Path

import db

LIST_FILE = Path(__file__).resolve().parent / "strategy_list.json"
RELEASE_URL = os.environ.get("LICSRV_STRATEGY_LIST_URL",
                             "https://github.com/anbu101/scalp-releases/releases/latest/download/strategy_list.json")
CHECK_OK_S = 600
CHECK_ERR_S = 60
MAX_BYTES = 200_000
_ID = re.compile(r"[A-Z][A-Z0-9_]{1,23}")
_PATH = re.compile(r"[a-z0-9_]{1,40}(\.[A-Za-z0-9_]{1,40}){0,5}")

_lock = threading.Lock()
_state = {"next": 0.0, "error": ""}


def release_copy() -> Path:
    return Path(db.DB_PATH).parent / "strategy_list.release.json"


def _fetch(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "scalp-license-strategy-list"})
    with urllib.request.urlopen(req, timeout=6) as r:
        return r.read(MAX_BYTES + 1)


fetch = _fetch                     # test seam


def parse(raw) -> dict:
    """{id: {id, code, admin_only, lots}} of a strategy_list.json. Raises when it is not one."""
    if len(raw) > MAX_BYTES:
        raise ValueError("strategy list too large")
    rows = json.loads(raw)["strategies"]
    out = {}
    for r in rows:
        sid, lots = r["id"], r.get("lots") or []
        if not (isinstance(sid, str) and _ID.fullmatch(sid)):
            raise ValueError(f"strategy list: bad id {str(sid)[:40]!r}")
        if not (isinstance(lots, list) and all(isinstance(p, str) and _PATH.fullmatch(p) for p in lots)):
            raise ValueError(f"strategy list: bad lots fields for {sid}")
        out[sid] = {"id": sid, "code": str(r.get("code") or "")[:40], "admin_only": r.get("admin_only") is True,
                    "lots": list(lots)}
    if not out:
        raise ValueError("strategy list is empty")
    return out


def _read(path: Path) -> dict:
    try:
        return parse(path.read_bytes())
    except Exception:
        return {}


def refresh(now: float | None = None) -> None:
    """Read the newest release's list, unless that was just done. Never raises; the reason is kept in _state."""
    now = time.time() if now is None else now
    if not RELEASE_URL:
        return
    with _lock:
        if now < _state["next"]:
            return
        _state["next"] = now + CHECK_ERR_S
        try:
            raw = fetch(RELEASE_URL)
            parse(raw)
            tmp = release_copy().with_suffix(".tmp")
            tmp.write_bytes(raw)
            os.replace(tmp, release_copy())
            _state.update(next=now + CHECK_OK_S, error="")
        except Exception as e:
            _state["error"] = f"{type(e).__name__}: {str(e)[:120]}"


def strategies() -> dict:
    """{id: row}, in the app's order: what this server was deployed with, plus what the newest release added."""
    out = _read(LIST_FILE)
    out.update(_read(release_copy()))
    return out


def lots_paths() -> dict:
    return {sid: r["lots"] for sid, r in strategies().items() if r["lots"]}


def error() -> str:
    return _state["error"]
