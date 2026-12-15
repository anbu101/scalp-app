"""
monitor_server/known_causes.py — ── LOG_AGENT_20261215 ── (TD-235, layer 1)

Fixed rules that put a likely cause and the fix next to an alert, within the
minute the alert arrives: no AI, no cost. Each rule matches the alert's kind
and its title + message (the texts the app really sends; the list was built from
the 90 days of alerts on this droplet, 15 Dec 2026). The first rule that matches
wins; an alert no rule knows gets nothing added. The nightly report (layer 2,
a scheduled Claude task on Anbu's plan) reads the same diagnosis in the digest.

A rule never acts: it only says what is likely wrong and what an admin or the
user should do.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

ALERTS = ("CRITICAL", "ORDER_REJECTED", "SYSTEM_ALERT")

# (id, kinds, pattern, cause, fix). Patterns run on "<title> | <message>", case-insensitive.
RULES: List[tuple] = [
    ("kite_ip_not_allowed", ALERTS, r"IP \(.*?\) is not allowed to place orders|not allowed to place orders",
     "Kite refused the order: the address it came from is not on the Kite app's IP whitelist.",
     "Add the machine's static IP on developers.kite.trade (the Kite app → IP whitelist). "
     "On a VPS the app sends orders over IPv4; the IP is on the user's welcome sheet."),
    ("kite_session", ALERTS, r"TokenException|access_token|api_key.{0,20}access_token|session expired|"
                             r"Incorrect `?api_key`? or `?access_token|invalid session",
     "The Kite session has ended (Kite logs every session out each morning, and on a password change).",
     "The user logs in to Kite again in the app (Connections → Kite → Login). Nothing trades until then."),
    ("kite_not_logged_in", ("SYSTEM_ALERT", "CRITICAL"), r"Kite is not logged in",
     "The user has not logged in to Kite today.",
     "Remind the user to log in to Kite in the app before the open; the app picks the session up by itself."),
    ("margin_short", ALERTS, r"insufficient (funds|margin)|margin (is )?(short|not enough|exceeds)|"
                             r"required margin|RMS:Margin",
     "Not enough margin in the Kite account for this order.",
     "The user adds funds in Kite or lowers the strategy's lots (Settings). Check Kite positions: a "
     "half-placed entry may need closing."),
    ("relay_down", ALERTS, r"order relays are DOWN|relays? (is |are )?down",
     "The app lost its order connection to Kite (internet or Kite trouble on that machine).",
     "It recovers by itself. If it is not back within 2 minutes: check the machine's internet, then "
     "restart the app (support door → Restart). Live orders cannot go out meanwhile."),
    ("gtt_unfilled", ("CRITICAL", "ORDER_REJECTED"), r"GTT .*triggered.*has not filled|buy-back order .*not filled",
     "A stop-loss fired but its buy-back order did not fill: the price ran past the order's limit.",
     "Open the Kite order book now: modify that order to market or exit the leg in Kite."),
    ("stale_carry", ("CRITICAL",), r"refusing to restore a .*old carry snapshot",
     "The app found an old saved position and would not trust it.",
     "Compare the Kite positions with the app's Dashboard now and close anything the app does not know about."),
    ("unwound_entry", ("CRITICAL",), r"entry failed|IC_UNWOUND|unwound",
     "A live entry failed part-way, so the app unwound the legs that had filled.",
     "Check Kite positions are flat for that strategy; the reason for the failure is in the alert text."),
    ("feed_down", ("CRITICAL",), r"data connection is not up|no NIFTY spot candle yet",
     "The market-data connection is down, so the strategy cannot decide.",
     "It retries by itself. If it lasts past 2 minutes: check the machine's internet and the Kite login, "
     "then restart the app."),
    ("feed_stall", ("SYSTEM_ALERT",), r"no NIFTY tick for \d+s|no spot candle for \d+s",
     "The market-data feed stalled; the app reconnects by itself.",
     "Nothing, unless no \"feed back\" note follows within 2 minutes; then restart the app."),
    ("rebuild_failed", ("SYSTEM_ALERT", "CRITICAL"), r"rebuild failed \(Kite returned",
     "Kite's history did not cover the gap, so the strategy's signals are held back while it retries.",
     "Nothing at first; if signals are still held after 10 minutes, restart the app."),
    ("disk_full", ALERTS, r"No space left on device|disk (is )?(full|nearly full)|low on disk",
     "The machine's disk is full.",
     "Free space: `sudo scalp-backup list` and remove old backups, or clear old recordings; then restart the app."),
    ("order_rejected_other", ("ORDER_REJECTED",), r".",
     "Kite rejected the order; the reason is in the alert text.",
     "Check the reason (price band, freeze quantity, market closed …) and Kite positions; if a strategy "
     "is left half in, close it in Kite."),
]
_COMPILED = [(rid, kinds, re.compile(pat, re.I | re.S), cause, fix) for rid, kinds, pat, cause, fix in RULES]


def diagnose(kind: str, data: Optional[Dict[str, Any]]) -> Optional[Dict[str, str]]:
    """{id, cause, fix} for the first rule that matches this alert, else None. Never raises."""
    try:
        if kind not in ALERTS:
            return None
        d = data or {}
        text = f"{d.get('title') or ''} | {d.get('message') or ''}"
        for rid, kinds, rx, cause, fix in _COMPILED:
            if kind in kinds and rx.search(text):
                return {"id": rid, "cause": cause, "fix": fix}
    except Exception:
        return None
    return None
