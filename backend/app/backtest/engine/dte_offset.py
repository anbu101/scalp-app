# backend/app/backtest/engine/dte_offset.py
#
# ── VET_STRIKE_DTE_20261210 ── strike offset by days to expiry (TD-179).
# ============================================================================
# One rule, shared by the VET_V1 backtest runner and the live/paper manager:
#
#     atm_offset_by_dte = {"0": 0, "4+": -3}      (absent / {} = OFF)
#
# DTE here is CALENDAR days from the entry day to the expiry of the contract
# being entered: (expiry - entry_day).days. That is what the 10 Dec 2026 study
# measured ("Suggested": 0 on expiry day, -1 at 1-3 days, -3 at 4+ days). It
# is NOT the trading-session DTE that dte_lot_mult uses: a Friday entry on a
# Tuesday expiry is 4 calendar days (-3), but only 2 sessions.
#
# Keys:  "N" (exact day) · "A-B" (inclusive range) · "N+" (N or more days).
# Look-up order: exact key, then the first range that holds the day, then the
# "N+" key with the largest N not above the day. A day no key covers uses the
# plain atm_offset, so {"0": 0, "4+": -3} with atm_offset -1 is the study.
# Offsets are whole strikes, -10..+10, negative = in the money (same sign as
# atm_offset).
#
# Pure: no app imports, so the backtest, the live manager, the Settings API and
# the tests all read the same function.
# ============================================================================

from __future__ import annotations

import re
from typing import Dict, Optional, Tuple

FENCE = "VET_STRIKE_DTE_20261210"
OFFSET_LIMIT = 10
SUGGESTED = {"0": 0, "4+": -3}          # with atm_offset -1: the study's "Suggested"

_KEY = re.compile(r"^\s*(\d{1,3})\s*(?:(-)\s*(\d{1,3})|(\+))?\s*$")


def _canon_key(k) -> Optional[str]:
    m = _KEY.match(str(k))
    if not m:
        return None
    a = int(m.group(1))
    if m.group(2):
        b = int(m.group(3))
        return f"{a}-{b}" if b >= a else None
    if m.group(4):
        return f"{a}+"
    return str(a)


def parse_offset_by_dte(raw) -> Tuple[Dict[str, int], str]:
    """→ (map, error). map is {} when OFF; error is "" when the input is valid.

    Accepts a dict ({"0": 0, "4+": -3}) or text ("0:0, 1-3:-1, 4+:-3").
    An invalid input returns ({}, reason) — callers decide whether that aborts
    (backtest) or falls back to the plain offset (live)."""
    if raw is None or raw == "" or raw == {}:
        return {}, ""
    items = []
    if isinstance(raw, dict):
        items = list(raw.items())
    elif isinstance(raw, str):
        for part in raw.replace(";", ",").split(","):
            if not part.strip():
                continue
            if ":" not in part:
                return {}, f"'{part.strip()}' is not DAYS:OFFSET"
            k, v = part.rsplit(":", 1)
            items.append((k, v))
    else:
        return {}, f"unreadable strike-by-DTE value {raw!r}"
    out: Dict[str, int] = {}
    for k, v in items:
        ck = _canon_key(k)
        if ck is None:
            return {}, f"day key '{k}' must be N, A-B or N+"
        try:
            fv = float(str(v).strip())
        except (TypeError, ValueError):
            return {}, f"offset '{v}' for {ck} is not a number"
        if fv != int(fv):
            return {}, f"offset {v} for {ck} must be a whole number of strikes"
        iv = int(fv)
        if abs(iv) > OFFSET_LIMIT:
            return {}, f"offset {iv} for {ck} is beyond ±{OFFSET_LIMIT} strikes"
        if ck in out:
            return {}, f"day {ck} is given twice"
        out[ck] = iv
    return out, ""


def offset_for_dte(mp: Dict[str, int], cal_dte: Optional[int], default: int) -> int:
    """The strike offset for an entry `cal_dte` calendar days before expiry."""
    if not mp or cal_dte is None:
        return int(default)
    d = int(cal_dte)
    if str(d) in mp:
        return int(mp[str(d)])
    for k, v in mp.items():
        if "-" in k:
            a, b = (int(x) for x in k.split("-"))
            if a <= d <= b:
                return int(v)
    best = None
    for k, v in mp.items():
        if k.endswith("+"):
            n = int(k[:-1])
            if n <= d and (best is None or n > best[0]):
                best = (n, int(v))
    return best[1] if best else int(default)


def describe(mp: Dict[str, int], default: int) -> str:
    """'0d 0 · 1-3d -1 · 4+d -3' — for logs and the run summary."""
    if not mp:
        return f"{default:+d} every day"
    def _start(k):
        return int(re.match(r"\d+", k).group(0))
    parts = [f"{k}d {v:+d}" for k, v in sorted(mp.items(), key=lambda kv: _start(kv[0]))]
    return " · ".join(parts) + f" · other days {default:+d}"
