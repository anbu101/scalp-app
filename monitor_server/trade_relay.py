"""
monitor_server/trade_relay.py — ── TRADES_CHANNEL_20261216 ── (TD-252)

LIVE entries and exits from the fleet, posted to the relay's Telegram targets (the "Market Makers"
channel) in a short, batched form, so 3–4 machines trading at 09:18 make ONE message, not a flood:

  * one line per machine + strategy + entry/exit, never one per leg (an IC entry is one line; an IC
    exit's four leg exits fold into one line with the summed P&L);
  * one message per minute for the whole fleet (WINDOW_S after the first trade waiting), entries and
    exits in separate messages, at most MAX_LINES lines each ("+N more — see the Fleet Monitor portal");
  * silent (Telegram disable_notification): trades never buzz a phone; alerts stay loud (relay.py);
  * LIVE only — the app's tap never sends a paper trade;
  * each machine's own switch, devices.trades ("Trades to <channel>" in License Admin); new machines
    start ON, machines already in the fleet start as their alert switch (relay) is;
  * a trade older than relay.STALE_S when it arrives (a machine catching up after being offline) is
    not posted; the machine's catch-up is one line.

Pure helpers (render, lines) for tests; add() buffers; take() empties the buffer when due; start() (the
portal's startup, like the watcher; never under MONSRV_NO_WATCHER) runs a daemon thread that calls take()
every TICK_S and queues the messages through relay.broadcast_silent(). Never raises.
"""

from __future__ import annotations

import re
import threading
import time
from datetime import datetime
from html import escape
from typing import Any, Dict, List, Optional, Tuple
from zoneinfo import ZoneInfo

import relay

IST = ZoneInfo("Asia/Kolkata")
WINDOW_S = 60
MAX_LINES = 8
TICK_S = 5
ENTRY_KINDS = ("TRADE_ENTRY", "GROUP_ENTRY")
EXIT_KINDS = ("TRADE_EXIT", "GROUP_EXIT")

_lock = threading.Lock()
_buf: List[Dict[str, Any]] = []          # {"label", "key", "kind", "data", "ts", "arrived"}
_stale: Dict[str, int] = {}              # label -> trades too old to post (catch-up)
_started = [False]


def _f(v: Any) -> Optional[float]:
    try:
        return None if v is None or v == "" else float(v)
    except Exception:
        return None


def _num(v: float) -> str:
    """12.5 -> '12.50', 181.55 -> '181.55', 1234.5 -> '1,234.50'."""
    return f"{v:,.2f}"


def _rupees(v: float) -> str:
    """Signed whole rupees: +₹2,597 / −₹4,052."""
    r = round(v)
    return ("+" if r >= 0 else "−") + f"₹{abs(r):,}"


def short(symbol: Any) -> str:
    """NIFTY26D2226100CE -> 26100CE; anything else unchanged."""
    s = str(symbol or "")
    # NSE/BSE option symbols: UNDERLYING + YY + (weekly M DD | monthly MMM) + STRIKE + CE/PE
    m = re.match(r"^[A-Z&-]+\d{2}(?:[A-Z]{3}|[1-9OND]\d{2})(\d+(?:\.\d+)?)(CE|PE)$", s)
    return m.group(1) + m.group(2) if m else s


def _size(items: List[Dict[str, Any]]) -> str:
    for it in items:
        lots = (it["data"] or {}).get("lots")
        if isinstance(lots, (int, float)) and lots > 0:
            return f" {int(lots)}L"
    for it in items:   # no lots given (IC baskets, single legs): the quantity, ×130
        d = it["data"] or {}
        qs = [d.get("qty")] + [lg.get("qty") for lg in (d.get("legs") or [])]
        qs = [q for q in qs if isinstance(q, (int, float)) and q > 0]
        if qs:
            return f" ×{int(max(qs))}"
    return ""


def _act(d: Dict[str, Any]) -> str:
    """# ── TRADE_SIDE_20261216 ── (TD-253) 'BUY ' / 'SELL ' for a single leg: the app's action (v12.0.78+), else a side
    that says it; an older app that sent neither shows no word."""
    for k in ("action", "side"):
        v = str(d.get(k) or "").strip().upper()
        if v in ("BUY", "LONG"):
            return "BUY "
        if v in ("SELL", "SHORT"):
            return "SELL "
    return ""


def _entry_detail(items: List[Dict[str, Any]]) -> str:
    """'26100CE / 25650PE · ₹181.55 credit' for baskets; '25650CE @ 312.60' for a single leg."""
    sold, bought, net, known = [], [], 0.0, True
    singles = []
    for it in items:
        d = it["data"] or {}
        legs = d.get("legs") if it["kind"] == "GROUP_ENTRY" else None
        if legs:
            for lg in legs:
                act = str(lg.get("action") or "").upper()
                px = _f(lg.get("entry_price"))
                (sold if act == "SELL" else bought).append(short(lg.get("symbol")))
                if px is None:
                    known = False
                else:
                    net += px if act == "SELL" else -px
        else:
            px = _f(d.get("entry_price"))
            singles.append(_act(d) + short(d.get("symbol")) + (f" @ {_num(px)}" if px is not None else ""))   # ── TRADE_SIDE_20261216 ──
    parts = []
    if sold or bought:
        names = sold or bought
        tail = ""
        if known:
            tail = f" · ₹{_num(abs(net))} {'credit' if net >= 0 else 'debit'}"
        parts.append(" / ".join(dict.fromkeys(names)) + tail)
    parts += singles
    return " · ".join(parts)


def _exit_detail(items: List[Dict[str, Any]]) -> str:
    """'SL · −₹4,052': the reasons (each once) and the summed P&L."""
    reasons, pnl, any_pnl = [], 0.0, False
    for it in items:
        d = it["data"] or {}
        r = str(d.get("reason") or "").strip()
        if r and r not in reasons:
            reasons.append(r)
        p = _f(d.get("pnl"))
        if p is None and it["kind"] == "GROUP_EXIT":
            p = sum(x for x in (_f(lg.get("pnl")) for lg in (d.get("legs") or [])) if x is not None) \
                if any(_f(lg.get("pnl")) is not None for lg in (d.get("legs") or [])) else None
        if p is not None:
            pnl += p
            any_pnl = True
    bits = ["/".join(reasons)] if reasons else []
    bits.append(_rupees(pnl) if any_pnl else "P&L n/a")
    return " · ".join(bits)


def lines(items: List[Dict[str, Any]], entries: bool) -> List[str]:
    """One line per machine + strategy, in the order each first traded."""
    groups: Dict[Tuple[str, str], List[Dict[str, Any]]] = {}
    for it in sorted(items, key=lambda x: (x["ts"], x["arrived"])):
        sid = str((it["data"] or {}).get("strategy_id") or "")
        groups.setdefault((it["key"], sid), []).append(it)
    out = []
    for (_k, sid), its in groups.items():
        d0 = its[0]["data"] or {}
        name = str(d0.get("codename") or sid or "strategy")
        head = f"{escape(its[0]['label'])} · {escape(name)}"
        if entries:
            detail = _entry_detail(its)
            out.append(head + _size(its) + (f" · {escape(detail)}" if detail else ""))
        else:
            out.append(f"{head} · {escape(_exit_detail(its))}")
    return out


def _message(icon: str, title: str, ls: List[str], first_ts: float) -> str:
    hhmm = datetime.fromtimestamp(first_ts, IST).strftime("%H:%M")
    shown = ls[:MAX_LINES]
    if len(ls) > MAX_LINES:
        shown.append(f"+{len(ls) - MAX_LINES} more — see the Fleet Monitor portal")
    return f"{icon} <b>{hhmm} · {title}</b>\n" + "\n".join(shown)


def render(items: List[Dict[str, Any]], stale: Dict[str, int]) -> List[str]:
    """The messages for one batch (pure): entries, exits, catch-up — each only if it has lines."""
    out = []
    ent = [i for i in items if i["kind"] in ENTRY_KINDS]
    ext = [i for i in items if i["kind"] in EXIT_KINDS]
    if ent:
        out.append(_message("🟢", "LIVE entries", lines(ent, True), min(i["ts"] for i in ent)))
    if ext:
        out.append(_message("⚪", "LIVE exits", lines(ext, False), min(i["ts"] for i in ext)))
    if stale:
        out.append("🕘 <b>Trades while offline</b>\n" + "\n".join(
            f"{escape(lb)} · {n} older trade(s) — see the Fleet Monitor portal" for lb, n in stale.items()))
    return out


def add(dev: Dict[str, Any], new_events: List[Dict[str, Any]], now: float) -> int:
    """Buffer this machine's new trade events (its trades switch decides). Returns how many were buffered."""
    try:
        if int(dev.get("trades", 1) if dev.get("trades") is not None else 1) == 0:
            return 0
        label = str(dev.get("label") or "machine")
        n = 0
        with _lock:
            for e in new_events:
                if e.get("kind") not in ENTRY_KINDS + EXIT_KINDS:
                    continue
                ts = float(e.get("ts") or now)
                if now - ts > relay.STALE_S:
                    _stale[label] = _stale.get(label, 0) + 1
                else:
                    _buf.append({"label": label, "key": str(dev.get("key") or label), "kind": e["kind"],
                                 "data": e.get("data") or {}, "ts": ts, "arrived": now})
                n += 1
        return n
    except Exception as e:
        print(f"[TRADES] add failed: {e!r}")
        return 0


def take(now: float, force: bool = False) -> List[str]:
    """When the oldest waiting trade has waited WINDOW_S (or force), empty the buffer into messages."""
    with _lock:
        if not _buf and not _stale:
            return []
        oldest = min([i["arrived"] for i in _buf] or [now])
        if not force and _buf and now - oldest < WINDOW_S:
            return []
        items, stale = list(_buf), dict(_stale)
        _buf.clear()
        _stale.clear()
    try:
        return render(items, stale)
    except Exception as e:
        print(f"[TRADES] render failed: {e!r}")
        return []


def _worker() -> None:
    while True:
        time.sleep(TICK_S)
        try:
            for m in take(time.time()):
                relay.broadcast_silent(m)
        except Exception as e:
            print(f"[TRADES] flush failed: {e!r}")


def start() -> None:
    if not _started[0]:
        _started[0] = True
        threading.Thread(target=_worker, name="trade-relay", daemon=True).start()


def _reset_for_tests() -> None:
    with _lock:
        _buf.clear()
        _stale.clear()
