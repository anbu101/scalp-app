# backend/app/slippage/slip_resolve.py — ── SLIP_SOURCE_20261217 ── (TD-280) which strategy sent each order
#
# The order stamps (slip_store) get their strategy after the fact. The older lookup knew the shared trades
# table only, so Velvet's and Timberwolf's orders stayed without a strategy (283 of 530 stamps in the Mac
# month). This pass reads every table that books LIVE legs and labels a stamp two ways:
#   ORDER_ID  the stamp's order id is booked on a leg (entry, stop or exit id; an exit booked as several ids
#             "a,b" counts for each of them);
#   LEG       no id is booked (a Timberwolf exit, a GTT the broker triggered): one strategy only held a LIVE
#             leg in that contract, on that side, booked within −60 s … +120 s of the send.
# It also notes the leg's role (MAIN / WING, Timberwolf SELL / BUY) and whether the order opened or closed
# it. It never changes a strategy an earlier pass wrote, reads the app's database read-only, and never raises.
# Runs with the fill job (15:36 / 15:50) over the last 30 days, so legs booked later are picked up.
from __future__ import annotations

import re
import sqlite3
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

FENCE = "SLIP_SOURCE_20261217"
IST = timezone(timedelta(hours=5, minutes=30))
DAYS = 30
EARLY_S, LATE_S = 60, 120                 # a send against the leg's booked time (Mac month: −43 s … +78 s)
LEG_WAIT_S = 300                          # ── SLIP_LABEL_JOB_20261222 ── younger stamps: by order id only (the leg may not be booked yet)
FRESH_S = 60                              # the Slippage page asks at most this often
_FRESH = {"at": None}
_FRESH_LOCK = threading.Lock()
_SPLIT = re.compile(r"[,;|\s]+")

# table, strategy (None = the row's own strategy_id), symbol, direction, entry time, exit time, role column,
# ((order-id column, entry / exit), …). Columns a database lacks are skipped.
TABLES = (
    ("trades", None, "symbol", "trade_direction", "entry_time", "exit_time", "trade_class",
     (("buy_order_id", "entry"), ("sl_order_id", "exit"), ("exit_order_id", "exit"))),
    ("vet_trades", "VET_V1", "tradingsymbol", "direction", "entry_ts", "exit_ts", "leg_role",
     (("entry_order_id", "entry"), ("exit_order_id", "exit"))),
    ("tma2_trades", "TMA_V2", "tradingsymbol", "direction", "entry_ts", "exit_ts", None,
     (("entry_order_id", "entry"),)),
    ("tma_trades", "TMA_V1", "tradingsymbol", "direction", "entry_ts", "exit_ts", None,
     (("entry_order_id", "entry"),)),
    # ── SLIP_REPORT_20261229 ── Sphinx, Ember, Outrider, Breaker (and Beacon one day): LIVE rows of the paper table, no order ids; bought options, no hedges
    ("paper_trades", None, "symbol", "trade_direction", "entry_time", "exit_time", None, ()),
    ("scalp_v3_trades", "SCALP_V3", None, None, None, None, None,
     (("hedge_order_id", "entry"), ("exit_order_id", "exit"))),
    ("scalpv5_trades", "SCALP_V5", None, None, None, None, None,
     (("order_id", "entry"), ("exit_order_id", "exit"))),
)


def _epoch(v) -> Optional[float]:
    if v is None or v == "":
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        pass
    try:
        d = datetime.fromisoformat(str(v).strip().replace("Z", ""))
        return (d if d.tzinfo else d.replace(tzinfo=IST)).timestamp()
    except Exception:
        return None


def _role(sid: str, role, short: bool) -> str:
    r = str(role or "").upper()
    if sid.startswith("TMA"):
        return "SELL" if short else "BUY"
    if r in ("MAIN", "WING"):
        return r
    if sid == "TSG_V2" and not short and ("ADJ" in r or r == "NOON"):
        return "ADJ"                                       # ── TRUST_TSG2_20261218 ── an adjustment or noon buy, not a hedge
    return "WING" if (r and not short) else "MAIN"          # a named long leg beside the shorts is a hedge


def read_book(conn: sqlite3.Connection, since: float) -> Tuple[Dict[str, tuple], List[tuple]]:
    """(ids, legs) from an app database: ids {order id: (strategy, role, entry / exit)}; legs
    [(strategy, symbol, entry side, entry ts, exit ts, role)] of LIVE legs entered since `since`."""
    ids: Dict[str, tuple] = {}
    legs: List[tuple] = []
    have = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    for table, fixed, c_sym, c_dir, c_in, c_out, c_role, id_cols in TABLES:
        if table not in have:
            continue
        cols = {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
        id_cols = [(c, w) for c, w in id_cols if c in cols]
        c_sid = "strategy_name" if table == "paper_trades" else "strategy_id"      # ── SLIP_REPORT_20261229 ──
        c_mode = "trade_mode" if table == "paper_trades" else "mode"
        if fixed is None and c_sid not in cols:
            continue
        timed = bool(c_sym and c_in and {c_sym, c_dir, c_in} <= cols)
        cur = conn.execute(f"SELECT * FROM {table}")
        names = [d[0] for d in cur.description]
        for row in cur:
            r = dict(zip(names, row))
            sid = str(fixed or r.get(c_sid) or "")
            if not sid or (c_mode in cols and str(r.get(c_mode) or "").upper() != "LIVE"):
                continue
            short = str(r.get(c_dir) or "").upper() in ("SHORT", "SELL") if c_dir else False
            role = _role(sid, r.get(c_role) if c_role and r.get("lots") is None else None, short)   # ── LIVE_TRADES_TABLE_20261229 ── lots is kept only by the strategies that buy one option: no hedge
            for c, which in id_cols:
                for oid in _SPLIT.split(str(r.get(c) or "")):
                    if oid:
                        ids.setdefault(oid, (sid, role, which))
            if timed:
                t_in = _epoch(r.get(c_in))
                if t_in is not None and t_in >= since - 7 * 86400:
                    legs.append((sid, str(r.get(c_sym) or ""), "SELL" if short else "BUY", t_in,
                                 _epoch(r.get(c_out)) if c_out in cols else None, role))
    return ids, legs


def by_leg(legs: List[tuple], symbol: str, side: str, sent: float) -> Optional[tuple]:
    """(strategy, role, entry / exit) when exactly ONE strategy has a leg this order can belong to."""
    hits = []
    for sid, sym, entry_side, t_in, t_out, role in legs:
        if sym != symbol:
            continue
        if side == entry_side and -EARLY_S <= sent - t_in <= LATE_S:
            hits.append((abs(sent - t_in), sid, role, "entry"))
        elif side != entry_side and t_out is not None and -EARLY_S <= sent - t_out <= LATE_S:
            hits.append((abs(sent - t_out), sid, role, "exit"))
    if not hits or len({h[1] for h in hits}) != 1:
        return None
    _d, sid, role, which = min(hits)
    return sid, role, which


def _app_db() -> Path:
    from app.utils.app_paths import APP_HOME
    return Path(APP_HOME) / "data" / "app.db"


def resolve(days: int = DAYS, now: Optional[float] = None, app_db=None) -> dict:
    """Label the stamps of the last `days` days. -> counts; {"error": …} when it could not run. Never raises."""
    out = {"checked": 0, "by_order_id": 0, "by_leg": 0, "role_added": 0, "open": 0}
    try:
        from app.slippage.slip_store import connect
        now = float(now or time.time())
        since = now - max(1, int(days)) * 86400
        p = Path(app_db) if app_db else _app_db()
        if not p.is_file():
            return {**out, "error": "no app database"}
        a = sqlite3.connect(f"file:{p}?mode=ro", uri=True, timeout=10)
        try:
            ids, legs = read_book(a, since)
        finally:
            a.close()
        c = connect()
        try:
            rows = c.execute("SELECT id, order_id, side, symbol, sent_at, strategy_id FROM order_stamps "
                             "WHERE sent_at >= ? AND (strategy_id IS NULL OR leg_role IS NULL)", (since,)).fetchall()
            for rid, oid, side, sym, sent, sid in rows:
                out["checked"] += 1
                hit, src = (ids.get(str(oid)) if oid else None), "ORDER_ID"
                if hit is None and now - float(sent) >= LEG_WAIT_S:     # ── SLIP_LABEL_JOB_20261222 ──
                    hit, src = by_leg(legs, str(sym or ""), str(side or ""), float(sent)), "LEG"
                if hit is None or (sid and sid != hit[0]):          # an earlier label is never overwritten
                    out["open"] += 1
                    continue
                c.execute("UPDATE order_stamps SET strategy_id=?, strategy_src=COALESCE(strategy_src, ?), leg_role=?, "
                          "leg_which=? WHERE id=?", (hit[0], None if sid else src, hit[1], hit[2], rid))
                out["role_added" if sid else ("by_order_id" if src == "ORDER_ID" else "by_leg")] += 1
            c.commit()
        finally:
            c.close()
        return out
    except Exception as e:
        return {**out, "error": type(e).__name__}


def fresh() -> None:
    """── SLIP_LABEL_JOB_20261222 ── (DEF-236) the Slippage page is opened: name what can be named now, at most once
    in FRESH_S. A second request waits for the running pass, so both read the same labels. Never raises."""
    try:
        with _FRESH_LOCK:
            at = _FRESH["at"]
            if at is not None and time.monotonic() - at < FRESH_S:
                return
            resolve()
            _FRESH["at"] = time.monotonic()
    except Exception:
        pass


def resolve_job() -> Optional[dict]:
    """With the fill job. Writes one audit line when it labelled something."""
    res = resolve()
    try:
        if res.get("error") or res.get("by_order_id") or res.get("by_leg") or res.get("role_added"):
            from app.event_bus.audit_logger import write_audit_log
            write_audit_log(f"[SLIP] strategies resolved: {res}")
    except Exception:
        pass
    return res
