# backend/app/monitor/book_guard.py — ── FLEET_BOOK_GUARD_20261218 ── (TD-295, DEF-222)
#
# The backstop behind every strategy's own trade alerts.
#
# A LIVE entry or exit reaches the Fleet Monitor (Timeline, feed, the Telegram
# trades channel) only when the strategy calls a notify_* function
# (api/telegram_api → monitor/tap). A strategy, or one new order path of it,
# that never makes the call trades in silence: Tigris 2's noon buy, bank
# re-entry and adjustment buy did (18 Dec 2026, DEF-222).
#
# The trade book cannot forget. The snapshot already carries today's LIVE legs
# as the database has them (snapshot.build → "legs"). scan() looks at each
# leg's entry, and its exit once closed, when it is GRACE_S old:
#   * the same strategy queued an entry (exit) event from BEFORE_S before it to
#     GRACE_S after it → announced, nothing to do. One event covers every leg
#     the strategy booked around it: a basket's four legs, a hedge beside its
#     main leg;
#   * no such event → ONE TRADE_ENTRY / TRADE_EXIT built from the leg is
#     queued, marked "book_ref": <leg id> (so it is never queued twice, also
#     after a restart), and the audit log names the strategy that stayed silent.
#
# So a new strategy needs nothing here: once its LIVE legs are in the trade
# tables the Dashboard reads (api/fleet_today_routes), its entries and exits
# reach the portal with or without alerts of its own.
#
# Late by design. A strategy's own event can follow its database row by a
# minute or two (on the fleet's history, 27 Nov – 18 Dec 2026: Velvet ~70 s, a
# Timberwolf exit up to 131 s), so the guard waits GRACE_S (5 minutes) before
# it speaks: an alert sent twice is worse than a backstop that is late.
# On that history (340 LIVE legs) this rule finds one leg nobody announced:
# the Tigris 2 noon buy. Legs older than MAX_AGE_S are left alone (an app that
# was down for an hour does not replay its morning).
# LIVE only: the snapshot's legs are. Never raises.
from __future__ import annotations

import time
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple
from zoneinfo import ZoneInfo

from app.monitor import outbox, tap

GRACE_S = 300.0
BEFORE_S = 180.0
MAX_AGE_S = 1800.0
ENTRY_KINDS = ("TRADE_ENTRY", "GROUP_ENTRY")
EXIT_KINDS = ("TRADE_EXIT", "GROUP_EXIT")
_IST = ZoneInfo("Asia/Kolkata")


def _log(msg: str) -> None:
    try:
        from app.event_bus.audit_logger import write_audit_log
        write_audit_log(msg)
    except Exception:
        pass


def due(legs: Any, now: float) -> List[Tuple[str, float, dict]]:
    """("E" | "X", when, leg) for each entry / exit old enough to judge and young enough to matter."""
    out = []
    for lg in legs if isinstance(legs, list) else []:
        if not isinstance(lg, dict) or not lg.get("id") or not lg.get("strategy_id"):
            continue
        for cls, ts in (("E", lg.get("entry_ts")), ("X", None if lg.get("open") else lg.get("exit_ts"))):
            try:
                t = float(ts or 0)
            except Exception:
                continue
            if t > 0 and GRACE_S <= now - t <= MAX_AGE_S:
                out.append((cls, t, lg))
    return out


def payload(cls: str, lg: dict, t: float) -> Dict[str, Any]:
    """The single-leg trade event tap.trade would have built, from the leg as the database has it."""
    sid = tap._s(lg.get("strategy_id"), 40)
    sym = str(lg.get("symbol") or "")
    act = "SELL" if lg.get("short") else "BUY"          # the position's side, as tap.trade's "action"
    entry = cls == "E"
    name = tap._codename(sid) or sid
    when = datetime.fromtimestamp(t, _IST).strftime("%H:%M:%S")
    return {
        "strategy_id": sid, "codename": tap._codename(sid),
        "symbol": tap._s(sym, 60), "side": sym[-2:] if sym[-2:] in ("CE", "PE") else None,
        "qty": tap._i(lg.get("qty")),
        "entry_price": tap._f(lg.get("entry")),
        "exit_price": None if entry else tap._f(lg.get("exit")),
        "pnl": None if entry else tap._f(lg.get("gross")),
        "sl": None, "tp": None,
        "reason": None if entry else tap._s(lg.get("reason"), 60),
        "note": f"From the trade book: {name} sent no alert for this {'entry' if entry else 'exit'} at {when}.",
        "action": act,
        "book_ref": tap._s(lg.get("id"), 80),
    }


def scan(legs: Any, now: Optional[float] = None) -> int:
    """Queue an event for every LIVE entry / exit in `legs` that nobody announced. Returns how many."""
    try:
        now = time.time() if now is None else float(now)
        todo = due(legs, now)
        if not todo:
            return 0
        own: Dict[str, Dict[str, List[float]]] = {"E": {}, "X": {}}
        refs = set()
        for r in outbox.recent(now - MAX_AGE_S - BEFORE_S):   # raises when unreadable: then nothing is judged
            cls = "E" if r["kind"] in ENTRY_KINDS else "X" if r["kind"] in EXIT_KINDS else None
            if cls is None:
                continue
            d = r["data"] if isinstance(r["data"], dict) else {}
            if d.get("book_ref"):
                refs.add((cls, str(d["book_ref"])))            # the guard's own: counts for its leg only
            else:
                own[cls].setdefault(str(d.get("strategy_id") or ""), []).append(float(r["ts"]))
        n = 0
        for cls, t, lg in sorted(todo, key=lambda x: x[1]):
            sid, ref = str(lg["strategy_id"]), str(lg["id"])[:80]
            if (cls, ref) in refs:
                continue
            if any(-BEFORE_S <= e - t <= GRACE_S for e in own[cls].get(sid, ())):
                continue
            body = payload(cls, lg, t)
            if outbox.enqueue("TRADE_ENTRY" if cls == "E" else "TRADE_EXIT", body) is None:
                continue
            refs.add((cls, ref))
            n += 1
            _log(f"[MONITOR][BOOK_GUARD] {sid} {'entry' if cls == 'E' else 'exit'} {body['symbol']} "
                 f"({ref}) had no alert of its own — sent to the fleet monitor from the trade book")
        return n
    except Exception as e:
        _log(f"[MONITOR][BOOK_GUARD] scan failed, nothing sent: {e!r}")
        return 0
