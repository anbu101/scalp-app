# backend/app/trust/trust_words.py
#
# ── SLIP_REPORT_20261229 ── (TD-407) the words of the evening report and the Friday report. They go to the Telegram channel
# "Market Makers", so they are written for a reader who does not know the app: what is compared, is it good or bad, in
# rupees for one lot. Never in here: a client id, an account, a machine's name, the size or the profit of an account.
from __future__ import annotations

from datetime import date, timedelta
from typing import Callable, Dict, List, Optional

from app.trust import trust_core as TC

TITLE = "Real trades against the backtest"        # event_bus/alert_words.py knows the report by these words


def _day(iso, year: bool = False) -> str:
    try:
        d = date.fromisoformat(str(iso))
        return f"{d.day} {d.strftime('%b %Y' if year else '%b')}"
    except ValueError:
        return str(iso or "")


def _amount(x: float) -> str:
    return f"₹{abs(x):,.0f}"


def _n(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


def pick(views: Optional[dict], metric: str) -> dict:
    """The clean days when there are any, else the days nobody closed by hand, else all of them."""
    from app.trust.trust_job import pick_view
    return (views or {}).get(pick_view(views, metric)) or {} if views else {}


def _price(per_lot: float) -> str:
    if round(per_lot) == 0:
        return "the same as the backtest's"
    return f"{_amount(per_lot)} {'worse' if per_lot > 0 else 'better'} than the backtest's"


def _result(per_lot: float) -> str:
    if round(per_lot) == 0:
        return "the same as the backtest"
    return f"{_amount(per_lot)} {'more' if per_lot > 0 else 'less'} than the backtest"


def verdict(S: dict, plan: float) -> str:
    n, k = int(S.get("n") or 0), int(S.get("sessions") or 0)
    need_n, need_k = TC.GATE["S"]
    if str(S.get("read") or "").startswith("early") or n < need_n or k < need_k:
        return f"⏳ Too early to judge: {n} of {need_n} orders, {k} of {need_k} days"
    lo, hi = S.get("lo"), S.get("hi")
    if hi is not None and hi <= plan:
        return "✅ Good: orders cost no more than we allow"
    if lo is not None and lo > plan:
        return "❌ Bad: orders cost more than we allow"
    return "➖ Not clear yet: close to what we allow"


def evening(summary: dict, name: Callable[[str], str]) -> str:
    w = summary.get("window") or {}
    first, last = w.get("from"), w.get("to")
    span = _day(last, True) if not first or first == last else f"{_day(first)} to {_day(last, True)}"
    head = [f"📊 {TITLE}", f"{span}. All amounts are for 1 lot."]
    s_all, g_all, checks = summary.get("S") or {}, summary.get("G") or {}, summary.get("checks") or {}
    blocks: List[str] = []
    for sid in sorted(set(s_all) | set(g_all), key=name):
        S, G = pick(s_all.get(sid), "S").get("S") or {}, pick(g_all.get(sid), "G")
        lot, plan, out = TC.lot_units(sid), TC.plan_of(sid), []
        if S.get("value") is not None:
            out += [verdict(S, plan), f"Price of an order: {_price(S['value'] * lot)} (we allow {_amount(plan * lot)})"]
        no_ref = int((checks.get(sid) or {}).get("no_ref") or 0)
        if no_ref:
            out.append(f"No market price for {_n(no_ref, 'order')}, so not compared")
        elif not out and s_all.get(sid):
            out.append("No order to compare: only orders at a planned time count, not a stop, a target or a sale by hand")
        if G.get("G_per_lot_session") is not None:
            out.append(f"Result of a day: {_result(G['G_per_lot_session'])}")
        elif TC.family(sid) in TC.LOTS:
            out.append("Result of a day: not compared yet, only the price is")
        if out:
            blocks.append("\n".join([name(sid)] + out))
    for sid in summary.get("live_now") or []:
        if sid not in s_all and sid not in g_all:
            blocks.append(f"{name(sid)}\nTrades with real money; no finished trade to compare yet")
    unc = summary.get("uncovered") or {}
    if unc:
        blocks.append("Real trades not compared yet: " + ", ".join(name(sid) for sid in sorted(unc)))
    if not blocks:
        return "\n".join(head[:1] + [f"{span}. No real trades to compare yet."])
    foot = ["What this means",
            "The backtest is our test of each strategy on recorded market prices. This report checks that real trading keeps up with it.",
            "Price of an order: what we really paid or got, against the price the backtest uses for the same order.",
            "Result of a day: our average profit or loss, against the backtest on the same days."]
    return "\n\n".join(["\n".join(head)] + blocks + ["\n".join(foot)])


def week(summary: dict, day_rows: List[dict], today: date, name: Callable[[str], str]) -> str:
    mon = today - timedelta(days=today.weekday())
    rows: Dict[str, List[dict]] = {}
    for r in day_rows:
        if mon.isoformat() <= r["day"] <= today.isoformat():
            rows.setdefault(r["strategy"], []).append(r)
    blocks = []
    for sid in sorted(set(rows) | set(summary.get("S") or {}), key=name):
        mine, out = rows.get(sid) or [], []
        if not mine:
            out.append("No finished real trade this week")
        elif TC.family(sid) in TC.LOTS:
            out.append("Result of a day: not compared yet, only the price is")
        else:
            lots = sum(max(1, int(r.get("lots") or 1)) for r in mine)
            out.append(f"Result of a day this week: {_result(sum(float(r.get('g') or 0) for r in mine) / lots)} ({_n(len(mine), 'day')})")
        S = pick((summary.get("S") or {}).get(sid), "S").get("S") or {}
        if S.get("value") is not None:
            out.append(f"Price of an order so far: {_price(S['value'] * TC.lot_units(sid))} (we allow {_amount(TC.plan_of(sid) * TC.lot_units(sid))})")
        blocks.append("\n".join([name(sid)] + out))
    head = f"📊 {TITLE}: the week\n{_day(mon.isoformat())} to {_day(today.isoformat(), True)}. All amounts are for 1 lot."
    return "\n\n".join([head] + (blocks or ["No real trades to compare this week."]))
