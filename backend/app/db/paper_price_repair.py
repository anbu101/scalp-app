# backend/app/db/paper_price_repair.py
#
# ── OUTAGE_CATCHUP_20261224 ── (DEF-262) PAPER closes booked on an old price.
# Such a close is queued here (a small file, so a restart does not lose it) and
# put right from Kite's 1-minute candles as soon as Kite answers: the close of
# the last minute that ended before the exit, which is the backtest's price.
# PAPER rows only, and only while the row still holds the price booked then.
from __future__ import annotations

import json
import os
import tempfile
import threading
import time
from pathlib import Path
from typing import List, Optional

from app.db.paper_trades_repo import get_conn, reprice_closed_paper_trade
from app.event_bus.audit_logger import write_audit_log
from app.marketdata.kite_minutes import minute_candles

OLD_S = 60                  # a price older than this is old
SETTLE_S = 120              # give Kite this long to have the exit's minute
KEEP_S = 7 * 86400          # the contract has expired by then: give up, and say so
_LOCK = threading.RLock()


def _path() -> Path:
    return Path.home() / ".scalp-app" / "state" / "paper_price_repair.json"


def _load() -> List[dict]:
    try:
        v = json.loads(_path().read_text())
        return v if isinstance(v, list) else []
    except FileNotFoundError:
        return []
    except Exception as e:
        write_audit_log(f"[PAPER_REPAIR] list unreadable: {e!r}")
        return []


def _save(items: List[dict]) -> None:
    p = _path()
    p.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(p.parent))
    with os.fdopen(fd, "w") as f:
        json.dump(items, f)
    os.replace(tmp, p)


def queue(sid: str, paper_trade_id: str, leg_id: str, booked: float, exit_ts: int) -> None:
    """Never raises: the close itself is already booked."""
    try:
        with _LOCK:
            _save([i for i in _load() if i["id"] != paper_trade_id]
                  + [{"sid": sid, "id": paper_trade_id, "leg_id": leg_id, "booked": booked, "exit_ts": exit_ts}])
        write_audit_log(f"[PAPER_REPAIR] {sid} {leg_id} closed at an old price {booked:g} - queued")
    except Exception as e:
        write_audit_log(f"[PAPER_REPAIR] queue failed for {paper_trade_id}: {e!r}")


def pending(sid: str) -> bool:
    return any(i["sid"] == sid for i in _load())


def _drop(paper_trade_id: str) -> None:
    with _LOCK:
        _save([i for i in _load() if i["id"] != paper_trade_id])


def run(sid: str, kite, now: Optional[float] = None) -> List[dict]:
    """One pass over this strategy's queue. Returns the rows it changed."""
    now, fixed = time.time() if now is None else now, []
    for i in [x for x in _load() if x["sid"] == sid]:
        minute = int(i["exit_ts"]) // 60 * 60
        if now < minute + SETTLE_S:
            continue
        r = get_conn().execute("SELECT symbol, token, entry_time, exit_price FROM paper_trades WHERE paper_trade_id=? "
                               "AND state='CLOSED' AND trade_mode='PAPER'", (i["id"],)).fetchone()
        if not r or r[3] is None or abs(float(r[3]) - float(i["booked"])) > 1e-6:
            write_audit_log(f"[PAPER_REPAIR] {sid} {i['leg_id']}: the row changed meanwhile - left alone")
            _drop(i["id"])
            continue
        lo = max(int(r[2] or 0) // 60 * 60, (minute + 19800) // 86400 * 86400 - 19800)
        try:
            c = minute_candles(kite, r[1], lo, minute - 60)
        except Exception as e:
            c = []
            write_audit_log(f"[PAPER_REPAIR] {sid} {r[0]}: {e!r} - tried again in a minute")
        if not c:
            if now > minute + KEEP_S:
                write_audit_log(f"[PAPER_REPAIR] {sid} {r[0]}: no candles from Kite in 7 days - the old price stays")
                _drop(i["id"])
            continue
        change = reprice_closed_paper_trade(i["id"], float(r[3]), c[-1]["close"])
        _drop(i["id"])
        if change is not None:
            fixed.append({"leg_id": i["leg_id"], "symbol": r[0], "old": float(r[3]), "new": c[-1]["close"],
                          "exit_ts": i["exit_ts"], "net_change": change})
    return fixed
