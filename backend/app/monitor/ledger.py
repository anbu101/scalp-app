# backend/app/monitor/ledger.py — ── FLEET_LEDGER_20261215 ── (TD-244)
#
# The machine's own trade ledger for the Fleet Monitor: every CLOSED LIVE leg, read exactly as the app's
# Analytics page reads it (api/trade_history_routes: _query_trades + _with_charges, the /trades/history
# feed), so the portal's analytics can show the same absolute numbers as the machine, on every machine.
# The snapshot's legs cover only today; this covers the whole history.
#
# CADENCE. A full read every SCAN_S (a few hundred rows: cheap). Rows the droplet has not acknowledged in
# their current form (new, or changed since: a late fill price, booked charges) go out, BATCH per POST,
# riding on the shipper's normal POST. The first read after a start sends everything (the droplet keeps
# rows by machine + trade id, so a resend is harmless): that is also the backfill of older trades.
# A droplet that does not answer "ledger_acked" (older server) gets the rows again only at the next scan.
#
# Read-only on the app's database; never raises (a failed read sends nothing).
from __future__ import annotations

import hashlib
import json
from typing import Any, Callable, Dict, List, Optional

SCAN_S = 300
BATCH = 300


def _num(v: Any) -> Optional[float]:
    try:
        return None if v is None else round(float(v), 2)
    except Exception:
        return None


def _int(v: Any) -> Optional[int]:
    try:
        return int(float(v)) if v not in (None, "") else None
    except Exception:
        return None


def row_of(d: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """One /trades/history row → the ledger row the droplet stores; None for an open or unpriced row."""
    if d.get("state") != "CLOSED" or d.get("pnl_value") is None:
        return None
    tid = d.get("trade_id") or (f'{d.get("strategy_id")}:{d.get("id")}:{d.get("entry_time")}' if d.get("entry_time") else None)
    if not tid:
        return None
    gross = _num(d.get("pnl_value"))
    ch = _num(d.get("total_charges"))
    net = _num(d.get("net_pnl"))
    return {"trade_id": str(tid)[:120], "strategy_id": str(d.get("strategy_id") or "")[:40],
            "symbol": str(d.get("tradingsymbol") or d.get("symbol") or "")[:60],
            "direction": str(d.get("trade_direction") or "LONG").upper()[:5], "qty": _int(d.get("qty")),
            "entry_price": _num(d.get("entry_price")), "exit_price": _num(d.get("exit_price")),
            "entry_ts": _int(d.get("entry_time")), "exit_ts": _int(d.get("exit_time")),
            "gross": gross, "charges": ch, "net": net if net is not None else gross,
            "charges_est": bool(d.get("charges_est")), "reason": str(d.get("exit_reason") or "")[:60],
            "group_id": str(d.get("group_id"))[:80] if d.get("group_id") else None}


def read_all() -> List[Dict[str, Any]]:
    """Every closed LIVE leg, as Analytics sees it (all dates, all strategies)."""
    try:
        from app.api import trade_history_routes as TH
        rows = TH._with_charges(TH._query_trades(None, None, None))
    except Exception:
        return []
    out = []
    for d in rows:
        try:
            r = row_of(d)
        except Exception:
            r = None
        if r:
            out.append(r)
    return out


def _hash(r: Dict[str, Any]) -> str:
    return hashlib.sha1(json.dumps(r, sort_keys=True, default=str).encode()).hexdigest()


class Ledger:
    """take(now) → the rows to send now (scanning when due); acked(rows) after the droplet stored them."""

    def __init__(self, reader: Optional[Callable[[], List[Dict[str, Any]]]] = None):
        self.reader = reader          # None = read_all, looked up at each scan
        self.sent: Dict[str, str] = {}       # trade id → hash of the form the droplet has
        self.pending: List[Dict[str, Any]] = []
        self.next_scan = 0.0

    def take(self, now: float) -> List[Dict[str, Any]]:
        if not self.pending and now >= self.next_scan:
            self.next_scan = now + SCAN_S
            try:
                rows = (self.reader or read_all)() or []
            except Exception:
                rows = []
            self.pending = [r for r in rows if self.sent.get(r["trade_id"]) != _hash(r)]
        return self.pending[:BATCH]

    def acked(self, rows: List[Dict[str, Any]]) -> None:
        done = {r["trade_id"] for r in rows}
        for r in rows:
            self.sent[r["trade_id"]] = _hash(r)
        self.pending = [r for r in self.pending if r["trade_id"] not in done]

    def refused(self, now: float) -> None:
        """The droplet did not take them (older server): try again at the next scan, not every tick."""
        self.pending = []
        self.next_scan = now + SCAN_S
