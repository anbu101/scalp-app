# backend/app/monitor/screener_highs.py — ── STOCK_SCREENER_20261231 ── (TD-434)
"""The 10-year high of the stocks the Fleet Monitor's screener asks for (monitor_server/screener.py).

NSE's free history goes back 5 years, Kite's goes back further. So a machine with a Kite login asks the portal which stocks it
needs (those near their 52-week high first, each again after four months), reads their daily candles from Kite, and sends one
number per stock: the highest price and its day. No candle is kept here or sent.

── SCREENER_VPS_20261231 ── (TD-435) The admin's VPS does it, 17:00 and two retries, in a thread of its own (a restart never waits for it).
The Mac that sends the evening reports is the backup: from 20:00 it reads only what is still missing. Never before 16:00: Kite's
request limit belongs to the trades. At most VPS_BUDGET_S / BUDGET_S a run; what is left waits for the next one. Never raises."""
from __future__ import annotations

import threading
import time
from datetime import date, datetime, timedelta
from typing import Any, Callable, Dict, List, Optional, Tuple

FENCE = "STOCK_SCREENER_20261231"
PATH = "/api/v1/screener/highs"
YEARS_DAYS, CHUNK_DAYS = 3680, 1990        # 2,520 sessions; Kite answers at most 2,000 days of daily candles at a time
PAUSE_S, BUDGET_S, PART = 0.5, 15 * 60, 50
FROM_HOUR = 20                             # the Mac, after the VPS (── SCREENER_VPS_20261231 ── (TD-435))
VPS_TIMES, VPS_FROM_HOUR, VPS_BUDGET_S = ((17, 0), (19, 0), (21, 30)), 16, 100 * 60
TRIES, TRY_AGAIN_S = 4, 20                 # the portal restarts, or the line is down for a moment
_running = threading.Lock()


def _post(body: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """The portal's answer, None when it cannot be reached or refuses. The shipper's own transport and identity."""
    import ssl

    import httpx

    from app.monitor import shipper
    who = shipper._identity()
    if not who:
        return None
    url, host, ca = shipper.endpoint()
    url = url[:-len(shipper.INGEST_PATH)] + PATH
    verify: Any = ssl.create_default_context(cafile=ca) if isinstance(ca, str) else True
    try:
        with httpx.Client(verify=verify, timeout=60) as c:
            r = c.post(url, json={**who, **body}, headers={"Host": host}, extensions={"sni_hostname": host})
        j = r.json() if r.status_code == 200 else None
        return j if isinstance(j, dict) and j.get("ok") else None
    except Exception:
        return None


def ten_year_high(candles: Callable[[date, date], List[dict]], today: date) -> Optional[Dict[str, str]]:
    """{high, day, from, asof} over the last 10 years of finished days; today's own candle is the screener's business."""
    rows: List[dict] = []
    hi = today - timedelta(days=1)
    first = today - timedelta(days=YEARS_DAYS)
    while hi >= first:
        lo = max(first, hi - timedelta(days=CHUNK_DAYS))
        got = candles(lo, hi)
        if not got:
            break                                          # listed after that
        rows += got
        hi = lo - timedelta(days=1)
    rows = [r for r in rows if (r.get("high") or 0) > 0]
    if not rows:
        return None
    top = max(rows, key=lambda r: r["high"])

    def day(r):
        return str(r["date"])[:10]
    return {"high": float(top["high"]), "day": day(top), "from": min(map(day, rows)), "asof": max(map(day, rows))}


def stocks_of(kite) -> Dict[str, Tuple[int, str]]:
    """{NSE symbol: (token, company)}; a stock in the trade-to-trade group is listed as SYMBOL-BE."""
    out: Dict[str, Tuple[int, str]] = {}
    for r in kite.instruments("NSE"):
        s = str(r.get("tradingsymbol") or "")
        base = s[:-3] if s.endswith(("-BE", "-BZ")) else s
        if r.get("segment") == "NSE" and (base not in out or s == base):
            out[base] = (int(r["instrument_token"]), str(r.get("name") or ""))
    return out


def run(kite, today: date, post: Callable[[dict], Optional[dict]] = _post, sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic, budget_s: float = BUDGET_S) -> Dict[str, Any]:
    t0, post_once = clock(), post

    def post(body):
        for i in range(TRIES):
            r = post_once(body)
            if r is not None:
                return r
            if i < TRIES - 1:
                sleep(TRY_AGAIN_S)
        return None
    ans = post({})
    if ans is None:
        return {"state": "no answer", "sent": 0}
    need = [str(s) for s in ans.get("need") or []]
    if not need:
        return {"state": "done", "sent": 0, "left": 0}
    known = stocks_of(kite)
    post({"names": {s: n for s, (_, n) in known.items() if n}})
    ready: List[dict] = []
    sent = failed = 0

    def candles(token):
        def ask(lo, hi):
            sleep(PAUSE_S)
            return kite.historical_data(token, lo.isoformat(), hi.isoformat(), "day") or []
        return ask
    for i, s in enumerate(need):
        if clock() - t0 > budget_s or failed >= 10:        # ten in a row: Kite does not answer tonight
            break
        if s in known:
            try:
                h = ten_year_high(candles(known[s][0]), today)
                failed = 0
                if h:
                    ready.append({"symbol": s, **h})
            except Exception:
                failed += 1
                sleep(2)
        if ready and (len(ready) >= PART or i == len(need) - 1):
            r = post({"highs": ready})
            if r is None:
                break
            sent, ready = sent + len(ready), []
    if ready and post({"highs": ready}) is not None:
        sent += len(ready)
    return {"state": "done" if sent >= len(need) else "part", "sent": sent, "left": len(need) - sent}


def _work(at: datetime, budget_s: float) -> Dict[str, Any]:
    from app.recon.recon_core import trade_kite
    kite = trade_kite()
    if kite is None:
        return {"state": "no Kite login"}
    out = run(kite, at.date(), budget_s=budget_s)
    if out["sent"] or out["state"] not in ("done",):
        from app.event_bus.audit_logger import write_audit_log
        write_audit_log(f"[SCREENER] 10-year highs for the Fleet Monitor: {out['sent']} sent, {out.get('left', '?')} left ({out['state']})")
    return out


def vps_job(now: Optional[float] = None) -> Dict[str, Any]:
    """The scheduled run on an admin's VPS (VPS_TIMES, Mon-Fri). Starts its own daemon thread and returns at once."""
    try:
        from app.trust import trust_job as TJ
        at = datetime.fromtimestamp(time.time() if now is None else now, TJ.IST)
        if at.hour < VPS_FROM_HOUR or not TJ.on_vps() or not TJ.is_admin():
            return {"state": "off"}
        from app.utils.market_hours import is_trading_day
        if not is_trading_day(at.date()):
            return {"state": "off"}
        if not _running.acquire(blocking=False):
            return {"state": "running"}

        def go():
            try:
                _work(at, VPS_BUDGET_S)
            except Exception as e:
                try:
                    from app.event_bus.audit_logger import write_audit_log
                    write_audit_log(f"[SCREENER] the 10-year highs were not sent: {type(e).__name__}")
                except Exception:
                    pass
            finally:
                _running.release()
        try:
            threading.Thread(target=go, name="screener-highs", daemon=True).start()
        except Exception:
            _running.release()
            raise
        return {"state": "started"}
    except Exception as e:
        return {"state": "failed", "why": type(e).__name__}


def evening(now: float) -> Dict[str, Any]:
    """After the evening's reports, on the Mac that sends them: the backup of the VPS."""
    try:
        from app.engine.snx_v1 import sphinx_share
        from app.trust.trust_job import IST
        at = datetime.fromtimestamp(now, IST)
        if at.hour < FROM_HOUR or not sphinx_share.sends():
            return {"state": "off"}
        return _work(at, BUDGET_S)
    except Exception as e:
        return {"state": "failed", "why": type(e).__name__}
