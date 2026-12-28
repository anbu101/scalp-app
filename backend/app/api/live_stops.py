# backend/app/api/live_stops.py — ── UI_CHECK_20261228 ── (TD-393; DEF-354, DEF-355)
# What the pages say about the stop of an Iron Condor leg (IC_V1, IC_V2, IC_V4). A trade row keeps the stop the leg was
# entered with, and never held the number of its stop order at the broker. The running strategy knows both as they are now:
# after the first stop is hit it moves the other one to the entry price. So Analytics, the trade chart, Exit pressure and the
# Fleet Monitor read them from there. Read only: nothing is written, and nothing that trades reads this.
from __future__ import annotations

from typing import Dict, Iterable, List, Optional

CONDORS = ("IC_V1", "IC_V2", "IC_V4")


def _manager(sid: str):
    from app.engine.ic.ic_runtime import get_ic_manager
    return get_ic_manager(sid)


def of(sid: str) -> Optional[Dict[str, dict]]:
    """{row id: {"sl": the stop now or None, "gtts": [order numbers at the broker], "at": the level of that order}} of its open legs. None = it is not
    running here, or could not be read: then nobody can say. Reads the manager's memory without its lock, as
    services/still_working.py does; a leg that opens or closes in this very moment is seen the next time."""
    if sid not in CONDORS:
        return None
    try:
        gm = _manager(sid)
        if gm is None:
            return None
        core = gm.current_group()
        out: Dict[str, dict] = {}
        for leg in core.open_legs() if core is not None else []:
            rt = gm.leg_runtime(leg.leg_id)
            if rt.get("db_id") and not rt.get("phantom"):
                sl = float(leg.sl) if leg.sl else None
                # Icefield holds a sold leg past its stop while the RSI says so: its order waits at a wider level
                at = float(rt["backstop"]) if rt.get("backstop") and leg.is_short and not leg.mtc_repinned else sl
                out[str(rt["db_id"])] = {"sl": sl, "gtts": [str(g) for g in (rt.get("gtt_ids") or [])], "at": at}
        return out
    except Exception:
        return None


def put_in(rows: Iterable[dict]) -> List[dict]:
    """The rows of /paper_trades or /trades/history with the stop as it is now, in place. `stop_now` says that sl_price is
    that stop, `order_known` that the strategy was asked for its order (a row without it proves nothing), `order_sl` the level of that order
    where it is not the stop. Never raises."""
    rows, read = list(rows), {}
    for r in rows:
        try:
            sid = str(r.get("strategy_id") or r.get("strategy_name") or "")
            if sid not in CONDORS:
                continue
            if r.get("exit_time") or str(r.get("state") or "").upper() == "CLOSED":
                if r.get("exit_reason") == "MTC_COST" and r.get("entry_price"):   # closed by the stop that had moved to the entry price
                    r["sl_price"], r["stop_now"] = r["entry_price"], True
                continue
            if sid not in read:
                read[sid] = of(sid)
            now = (read[sid] or {}).get(str(r.get("trade_id") or r.get("paper_trade_id") or ""))
            r["order_known"] = now is not None
            if now is not None:
                r["sl_order_id"] = now["gtts"][0] if now["gtts"] else None
                if now["sl"]:
                    r["sl_price"], r["stop_now"] = now["sl"], True
                if now["gtts"] and now["at"] != now["sl"]:
                    r["order_sl"] = now["at"]
        except Exception:
            continue
    return rows
