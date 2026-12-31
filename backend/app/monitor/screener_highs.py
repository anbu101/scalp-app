# backend/app/monitor/screener_highs.py — ── STOCK_SCREENER_20261231 ── (TD-434)
"""The 10-year high of the stocks the Fleet Monitor's screener asks for (monitor_server/screener.py).

NSE's free history goes back 5 years, Kite's goes back further. So the one Mac that sends the evening reports asks the portal
which stocks it needs (only those near their 52-week high, and each again after four months), reads their daily candles from
Kite, and sends one number per stock: the highest price and its day. No candle is kept here or sent.

Never on a VPS, never before 16:00 or on a day's trading time: Kite's request limit belongs to the trades. At most BUDGET_S an
evening; what is left waits for the next one. Never raises."""
from __future__ import annotations

import time
from datetime import date, datetime, timedelta
from typing import Any, Callable, Dict, List, Optional, Tuple

FENCE = "STOCK_SCREENER_20261231"
PATH = "/api/v1/screener/highs"
YEARS_DAYS, CHUNK_DAYS = 3680, 1990        # 2,520 sessions; Kite answers at most 2,000 days of daily candles at a time
PAUSE_S, BUDGET_S, PART = 0.5, 15 * 60, 50
FROM_HOUR = 16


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
        clock: Callable[[], float] = time.monotonic) -> Dict[str, Any]:
    t0 = clock()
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
        if clock() - t0 > BUDGET_S or failed >= 10:        # ten in a row: Kite does not answer tonight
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


def evening(now: float) -> Dict[str, Any]:
    """After the evening's reports, on the Mac that sends them."""
    try:
        from app.engine.snx_v1 import sphinx_share
        from app.trust.trust_job import IST
        at = datetime.fromtimestamp(now, IST)
        if at.hour < FROM_HOUR or not sphinx_share.sends():
            return {"state": "off"}
        from app.recon.recon_core import trade_kite
        kite = trade_kite()
        if kite is None:
            return {"state": "no Kite login"}
        out = run(kite, at.date())
        if out["sent"] or out["state"] not in ("done",):
            from app.event_bus.audit_logger import write_audit_log
            write_audit_log(f"[SCREENER] 10-year highs for the Fleet Monitor: {out['sent']} sent, {out.get('left', '?')} left ({out['state']})")
        return out
    except Exception as e:
        return {"state": "failed", "why": type(e).__name__}
