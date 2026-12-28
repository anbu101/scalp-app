"""
monitor_server/strategies.py — ── ALERT_STRATEGY_INFER_20261127 ──

Strategy id → codename, a COPY of the app's STRATEGY_DISPLAY
(backend/app/config/strategy_display.py; the droplet runs without the app's
code). test_monitor_server.py fails if the two drift apart. Codenames only,
like every other place outside the admin UI.

  infer(text) -> (strategy_id, codename) | (None, None)
    An alert whose app did not name a strategy: an id anywhere ("TMA_V2: SL GTT…")
    or a codename that starts the message ("Velvet: no NIFTY tick…"). A codename
    elsewhere in the text is not taken (an ordinary word, e.g. "circuit breaker").
"""

from __future__ import annotations

import re
from typing import Dict, Iterable, List, Optional, Tuple

CODENAMES = {
    "SCALP_V1": "Scala",
    "SCALP_V2": "Scarab",
    "SCALP_V3": "Scenic",
    "SCALP_V4": "Scaffold",
    "SCALP_V5": "Scribe",
    "IC_V1": "Indica",
    "IC_V2": "Icarus",
    "IC_V3": "Ionic",      # ── STRATEGY_LISTS_IC4_20261211 ── (DEF-152)
    "IC_V4": "Icefield",   # ── STRATEGY_LISTS_IC4_20261211 ── (DEF-152)
    "TSG_V1": "Tigris",
    "TSG_V2": "Tigris 2",   # STRAT_PRUNE_20261216 (DEF-183): missing since v12.0.75
    "BB_V1": "Bobbin",
    "BB_V2": "Baobab",
    "HA_V1": "Harbor",
    "TMA_V1": "Tomahawk",
    "TMA_V2": "Timberwolf",
    "VET_V1": "Velvet",
    "ORB_V1": "Outrider",
    "BRK_V1": "Breaker",
    "EMC_V1": "Ember",
    "STFC_V1": "Sabre",
    "FIB_V1": "Firebird",   # ── FIB_V1_20261224 ── backtest only
    "BB_V3": "Beacon",   # ── BB3_BACKTEST_20261226 ──
    "SNX_V1": "Sphinx",   # ── SNX_V1_20261228 ──
}

_ID = re.compile(r"\b(" + "|".join(sorted(map(re.escape, CODENAMES), key=len, reverse=True)) + r")\b")
_BY_NAME = {v.lower(): k for k, v in CODENAMES.items()}
_LEAD = re.compile(r"^\W*(" + "|".join(sorted(map(re.escape, CODENAMES.values()), key=len, reverse=True)) + r")\b")


def codename(sid: Optional[str]) -> Optional[str]:
    return CODENAMES.get(str(sid or "").upper()) if sid else None


def say(text: object) -> str:
    """── UI_FLEET_20261225 ── (TD-358, finding 25) a text with every strategy id in it read as its codename: "TMA_V2: SL GTT triggered"
    → "Timberwolf: SL GTT triggered". The rest of the text is as it was."""
    return _ID.sub(lambda m: CODENAMES[m.group(1)], str(text or ""))


def choices(ids: Iterable[Optional[str]]) -> List[Dict[str, str]]:
    """── UI_FLEET_20261225 ── (TD-358, findings 25 and 26) a list to pick a strategy from: each id once, shown by its codename."""
    out = [{"id": i, "name": codename(i) or i} for i in dict.fromkeys(str(x) for x in ids if x)]
    return sorted(out, key=lambda x: x["name"].lower())


def infer(text: str) -> Tuple[Optional[str], Optional[str]]:
    t = str(text or "")
    m = _ID.search(t)
    if m:
        return m.group(1), CODENAMES[m.group(1)]
    m = _LEAD.match(t)
    if m:
        sid = _BY_NAME[m.group(1).lower()]
        return sid, CODENAMES[sid]
    return None, None
