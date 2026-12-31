"""── FLEET_DAY_ANALYTICS_20261215 ── (TD-242) Day summary analytics for a period, like the app's backtest result tabs.

Two sources, each named on the page:
  by day    each machine's Daily Summary (its last snapshot of the day): booked (realised) P&L, charges, closed
            trades, per strategy. Net = booked − charges, as on the Summary tab.
  by trade  the machines' trade legs closed in the period (net after charges where the machine has them). Legs of
            one strategy on one machine entered in the same second are one trade.
Tabs: Advanced KPIs · Equity curve · Strategies · Exit reasons · Time of day · Weekly · Monthly.
── FLEET_LEDGER_20261215 ── (TD-244) A machine that sends its trade ledger (every closed LIVE leg, as its Analytics page reads
it) is read from the ledger instead, counted on the day each trade CLOSED, as on the app: merge(). ── STATEMENT_20261224 ──
(DEF-247) it was the day entered, while the app's Dashboard, the Summary tab and the fleet totals use the day closed.
Pure functions; pages.py draws the page around them. SVG uses presentation attributes only (the CSP allows no
inline style).
"""
from __future__ import annotations

from datetime import datetime, timedelta
from statistics import median
from typing import Any, Dict, Iterable, List, Optional
from urllib.parse import urlencode

from store import IST, ist_day
from strategies import codename   # ── FLEET_LEDGER_20261215 ──

VIEWS = [("summary", "Summary"), ("kpis", "Advanced KPIs"), ("equity", "Equity curve"), ("strategies", "Strategies"),
         ("exits", "Exit reasons"), ("time", "Time of day"), ("weekly", "Weekly"), ("monthly", "Monthly")]
VIEW_KEYS = {k for k, _ in VIEWS}
WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


def view_of(v: Any) -> str:
    return v if v in VIEW_KEYS else "summary"


def _f(v: Any) -> float:
    try:
        return float(v or 0)
    except Exception:
        return 0.0


# ── CHARGES_OPEN_LEGS_20261231 ── (TD-433) what Zerodha has already billed for the entry of a leg that is still open. "Charges" counts
# a leg when it closes, both orders at once, so Zerodha's own figure is higher by this while legs are open. The droplet has no copy of
# the backend: the rates follow backend/app/backtest/charges/charges_model.py (TC-MONSRV-0204 compares them).
ORDER_FEE, GST, SEBI, STT_SELL, STAMP_BUY = 20.0, 0.18, 0.000001, 0.0015, 0.00003
EXCHANGE = {"NSE": 0.0003553, "BSE": 0.000325}


def entry_charges(x: Dict[str, Any]) -> Optional[float]:
    """One leg's entry order: brokerage, exchange, SEBI, GST, and STT when it was sold or stamp duty when it was bought."""
    value = _f(x.get("entry")) * _f(x.get("qty"))
    if value <= 0:
        return None
    ex = EXCHANGE["BSE" if str(x.get("symbol") or "").upper().startswith(("SENSEX", "BANKEX")) else "NSE"]
    return (ORDER_FEE + (ex + SEBI) * value) * (1 + GST) + (STT_SELL if x.get("short") else STAMP_BUY) * value


def open_entry(legs_by_machine: Dict[str, List[Dict[str, Any]]]) -> Dict[str, Dict[str, Any]]:
    """{machine: {legs, charges}} of store.legs_open_at; charges None when a leg came without its price (never a figure too low)."""
    out = {}
    for key, legs in legs_by_machine.items():
        ch = [entry_charges(x) for x in legs]
        out[key] = {"legs": len(legs), "charges": None if None in ch else round(sum(ch), 2)}
    return out


# ── the numbers ────────────────────────────────────────────────────────
def daily(sums: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """One row per day, oldest first, the machines added up."""
    by: Dict[str, Dict[str, Any]] = {}
    for s in sums:
        t = s.get("totals") or {}
        d = by.setdefault(s["day"], {"day": s["day"], "booked": 0.0, "charges": 0.0, "closed": 0, "machines": 0})
        d["booked"] += _f(t.get("realised"))
        d["charges"] += _f(t.get("charges"))
        d["closed"] += int(_f(t.get("closed_trades")))
        d["machines"] += 1
    out = sorted(by.values(), key=lambda d: d["day"])
    for d in out:
        d["net"] = d["booked"] - d["charges"]
    return out


def trades(legs: Iterable[Dict[str, Any]], d_from: str, d_to: str) -> List[Dict[str, Any]]:
    """Closed legs whose exit day is in the period, grouped into trades, oldest entry first."""
    by: Dict[tuple, Dict[str, Any]] = {}
    for r in legs:
        x = r.get("data") or {}
        if x.get("open") or r.get("is_open") or not (d_from <= str(r.get("day") or "") <= d_to):
            continue
        ets, xts = int(_f(x.get("entry_ts"))), int(_f(x.get("exit_ts")))
        t = by.setdefault((r["device_key"], r.get("strategy_id") or "", x.get("group") or ets),   # ── FLEET_LEDGER_20261215 ── a ledger group
                          {"device": r["device_key"], "strategy": r.get("strategy_id") or "", "entry_ts": ets,
                           "exit_ts": xts, "net": 0.0, "legs": 0, "reason": ""})
        if ets and (not t["entry_ts"] or ets < t["entry_ts"]):
            t["entry_ts"] = ets
        t["net"] += _f(x.get("net"))
        t["legs"] += 1
        if xts >= t["exit_ts"]:
            t["exit_ts"], t["reason"] = xts, str(x.get("reason") or "")
    return sorted(by.values(), key=lambda t: t["entry_ts"])


def from_ledger(rows: Iterable[Dict[str, Any]]) -> tuple:
    """── FLEET_LEDGER_20261215 ── ledger rows → (day sums, legs) in the shapes above, each on the day the trade CLOSED:
    booked = gross, charges as the machine has them (booked, else the Zerodha model), one closed per leg."""
    by: Dict[tuple, Dict[str, Any]] = {}
    legs = []
    for r in rows:
        x = r.get("data") or {}
        dev, sid = r["device_key"], str(r.get("strategy_id") or "")
        day = r.get("exit_day") or ist_day(x.get("exit_ts") or x.get("entry_ts")) or ""   # ── STATEMENT_20261224 ── (DEF-247)
        s = by.setdefault((dev, day), {"device_key": dev, "day": day,
                                       "totals": {"realised": 0.0, "charges": 0.0, "closed_trades": 0}, "st": {}})
        gross, ch = _f(x.get("gross")), _f(x.get("charges"))
        s["totals"]["realised"] += gross
        s["totals"]["charges"] += ch
        s["totals"]["closed_trades"] += 1
        row = s["st"].setdefault(sid, {"id": sid, "codename": codename(sid) or sid, "closed_trades": 0, "realised": 0.0})
        row["closed_trades"] += 1
        row["realised"] += gross
        legs.append({"device_key": dev, "strategy_id": sid, "day": day, "is_open": 0,
                     "data": {"entry_ts": x.get("entry_ts"), "exit_ts": x.get("exit_ts"), "net": gross - ch,
                              "reason": x.get("reason"), "group": x.get("group_id")}})
    sums = [{"device_key": s["device_key"], "day": s["day"], "totals": s["totals"], "rows": list(s["st"].values())}
            for s in sorted(by.values(), key=lambda s: (s["day"], s["device_key"]))]
    return sums, legs


def merge(sums: List[Dict[str, Any]], legs: List[Dict[str, Any]], ledger_rows: Iterable[Dict[str, Any]],
          covered: Iterable[str]) -> tuple:
    """── FLEET_LEDGER_20261215 ── machines in `covered` (they send their ledger) come from the ledger; the others keep their Daily
    Summary and snapshot legs."""
    cov = set(covered)
    ls, ll = from_ledger(r for r in ledger_rows if r["device_key"] in cov)
    return ([s for s in sums if s["device_key"] not in cov] + ls, [g for g in legs if g["device_key"] not in cov] + ll)


def closed_legs(legs: Iterable[Dict[str, Any]], d_from: str, d_to: str) -> List[Dict[str, Any]]:
    return [r["data"] for r in legs if not (r.get("data") or {}).get("open") and not r.get("is_open")
            and d_from <= str(r.get("day") or "") <= d_to]


def _streaks(vals: List[float]) -> tuple:
    best = worst = run_w = run_l = 0
    for v in vals:
        run_w, run_l = (run_w + 1, 0) if v > 0 else (0, run_l + 1) if v < 0 else (0, 0)
        best, worst = max(best, run_w), max(worst, run_l)
    return best, worst


def drawdown(days: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Largest fall of the running net from a high, with the high's and the low's day."""
    eq = peak = 0.0
    peak_day = None
    out = {"dd": 0.0, "peak_day": None, "low_day": None}
    for d in days:
        eq += d["net"]
        if eq > peak:
            peak, peak_day = eq, d["day"]
        if peak - eq > out["dd"]:
            out = {"dd": peak - eq, "peak_day": peak_day, "low_day": d["day"]}
    return out


def kpis(days: List[Dict[str, Any]], trs: List[Dict[str, Any]]) -> Dict[str, Any]:
    traded = [d for d in days if d["closed"] or round(d["net"])]
    nets = [d["net"] for d in traded]
    win = [v for v in nets if v > 0]
    loss = [v for v in nets if v < 0]
    total = sum(d["net"] for d in days)
    dd = drawdown(days)
    ws, ls = _streaks(nets)
    k: Dict[str, Any] = {
        "net": total, "booked": sum(d["booked"] for d in days), "charges": sum(d["charges"] for d in days),
        "days": len(traded), "win_days": len(win), "loss_days": len(loss),
        "win_day_pct": (len(win) / len(traded) * 100) if traded else None,
        "avg_day": (total / len(traded)) if traded else None,
        "avg_win_day": (sum(win) / len(win)) if win else None, "avg_loss_day": (sum(loss) / len(loss)) if loss else None,
        "best": max(traded, key=lambda d: d["net"]) if traded else None,
        "worst": min(traded, key=lambda d: d["net"]) if traded else None,
        "pf_days": (sum(win) / -sum(loss)) if loss else None,
        "dd": dd, "ret_dd": (total / dd["dd"]) if dd["dd"] else None, "win_streak": ws, "loss_streak": ls,
    }
    tn = [t["net"] for t in trs]
    tw = [t for t in trs if t["net"] > 0]
    tl = [t for t in trs if t["net"] < 0]
    hold = [t["exit_ts"] - t["entry_ts"] for t in trs if t["exit_ts"] and t["entry_ts"]]
    hw = [t["exit_ts"] - t["entry_ts"] for t in tw if t["exit_ts"] and t["entry_ts"]]
    hl = [t["exit_ts"] - t["entry_ts"] for t in tl if t["exit_ts"] and t["entry_ts"]]
    tws, tls = _streaks(tn)
    k.update({
        "trades": len(trs), "t_net": sum(tn), "t_win_pct": (len(tw) / len(trs) * 100) if trs else None,
        "expectancy": (sum(tn) / len(trs)) if trs else None,
        "pf_trades": (sum(t["net"] for t in tw) / -sum(t["net"] for t in tl)) if tl else None,
        "avg_win": (sum(t["net"] for t in tw) / len(tw)) if tw else None,
        "avg_loss": (sum(t["net"] for t in tl) / len(tl)) if tl else None,
        "largest_win": max(tn) if tw else None, "largest_loss": min(tn) if tl else None,
        "t_win_streak": tws, "t_loss_streak": tls,
        "avg_hold": (sum(hold) / len(hold)) if hold else None, "median_hold": median(hold) if hold else None,
        "avg_hold_win": (sum(hw) / len(hw)) if hw else None, "avg_hold_loss": (sum(hl) / len(hl)) if hl else None,
    })
    k["win_loss_size"] = (k["avg_win"] / -k["avg_loss"]) if k["avg_win"] and k["avg_loss"] else None
    return k


def periods(days: List[Dict[str, Any]], how: str) -> List[Dict[str, Any]]:
    """Weekly (expiry weeks, Wednesday to Tuesday) or monthly rows, newest first, with the running net."""
    by: Dict[str, Dict[str, Any]] = {}
    for d in days:
        dt = datetime.strptime(d["day"], "%Y-%m-%d")
        if how == "weekly":
            start = dt - timedelta(days=(dt.weekday() - 2) % 7)   # ── UI_CHECK_20261228 ── (DEF-358) Wednesday, the day after the weekly expiry
            key, label = start.strftime("%Y-%m-%d"), "Week of " + start.strftime("%d %b %Y")
        else:
            key, label = dt.strftime("%Y-%m"), dt.strftime("%b %Y")
        p = by.setdefault(key, {"key": key, "label": label, "days": 0, "closed": 0, "booked": 0.0, "charges": 0.0,
                                "net": 0.0, "win_days": 0, "loss_days": 0})
        if d["closed"] or round(d["net"]):
            p["days"] += 1
            if d["net"] > 0:
                p["win_days"] += 1
            elif d["net"] < 0:
                p["loss_days"] += 1
        p["closed"] += d["closed"]
        p["booked"] += d["booked"]
        p["charges"] += d["charges"]
        p["net"] += d["net"]
    out = sorted(by.values(), key=lambda p: p["key"])
    run = 0.0
    for p in out:
        run += p["net"]
        p["cum"] = run
    return list(reversed(out))


def strategies(sums: Iterable[Dict[str, Any]], trs: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Per strategy: from the Daily Summary (closed trades, booked, its own good and bad days, before charges) and
    from the trade legs (trades, win %, net after charges)."""
    by: Dict[str, Dict[str, Any]] = {}
    perday: Dict[tuple, float] = {}
    for s in sums:
        for row in s.get("rows") or []:
            if not (_f(row.get("closed_trades")) or _f(row.get("realised"))):
                continue
            sid = str(row.get("id") or row.get("codename") or "?")
            st = by.setdefault(sid, {"id": sid, "name": str(row.get("codename") or sid), "closed": 0, "booked": 0.0,
                                     "trades": 0, "wins": 0, "t_net": 0.0})
            st["closed"] += int(_f(row.get("closed_trades")))
            st["booked"] += _f(row.get("realised"))
            perday[(sid, s["day"])] = perday.get((sid, s["day"]), 0.0) + _f(row.get("realised"))
    for t in trs:
        st = by.setdefault(t["strategy"], {"id": t["strategy"], "name": codename(t["strategy"]) or t["strategy"], "closed": 0, "booked": 0.0,   # ── UI_FLEET_20261225 ── a code name here too
                                           "trades": 0, "wins": 0, "t_net": 0.0})
        st["trades"] += 1
        st["wins"] += t["net"] > 0
        st["t_net"] += t["net"]
    for sid, st in by.items():
        vals = [v for (k, _), v in perday.items() if k == sid]
        st["days"] = len(vals)
        st["win_days"] = sum(v > 0 for v in vals)
        st["best"] = max(vals) if vals else None
        st["worst"] = min(vals) if vals else None
    return sorted(by.values(), key=lambda s: -s["booked"])


def exit_reasons(legs: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    by: Dict[str, Dict[str, Any]] = {}
    for x in legs:
        r = by.setdefault(str(x.get("reason") or "—"), {"reason": str(x.get("reason") or "—"), "legs": 0, "wins": 0, "net": 0.0})
        r["legs"] += 1
        r["wins"] += _f(x.get("net")) > 0
        r["net"] += _f(x.get("net"))
    return sorted(by.values(), key=lambda r: -r["legs"])


def time_of_day(trs: List[Dict[str, Any]]) -> tuple:
    hours: Dict[int, Dict[str, Any]] = {}
    wdays: Dict[int, Dict[str, Any]] = {}
    for t in trs:
        if not t["entry_ts"]:
            continue
        d = datetime.fromtimestamp(t["entry_ts"], IST)
        for bucket, key in ((hours, d.hour), (wdays, d.weekday())):
            b = bucket.setdefault(key, {"key": key, "trades": 0, "wins": 0, "net": 0.0})
            b["trades"] += 1
            b["wins"] += t["net"] > 0
            b["net"] += t["net"]
    return sorted(hours.values(), key=lambda b: b["key"]), sorted(wdays.values(), key=lambda b: b["key"])


# ── the page ───────────────────────────────────────────────────────────
def subtabs(view: str, d_from: str, d_to: str, picked: Iterable[str]) -> str:
    keep = [("device", k) for k in picked]
    return '<div class="subtabs">' + "".join(
        f'<a href="/day?{urlencode([("from", d_from), ("to", d_to), ("view", k)] + keep)}"{" class=on" if k == view else ""}>{n}</a>'
        for k, n in VIEWS) + '</div>'


def _hold(s: Optional[float]) -> str:
    if s is None:
        return "—"
    m = int(round(s / 60))
    return f"{m // 1440}d {m % 1440 // 60}h" if m >= 1440 else f"{m // 60}h {m % 60:02d}m" if m >= 60 else f"{m}m"


def _pct(v: Optional[float]) -> str:
    return "—" if v is None else f"{v:.1f}%"


def _x(v: Optional[float]) -> str:
    return "—" if v is None else f"{v:.2f}"


def _tile(label: str, value: str, sub: str = "") -> str:
    from pages import e
    return (f'<div class="k"><small>{e(label)}</small><div class="v">{value}</div>'
            + (f'<div class="s">{sub}</div>' if sub else "") + "</div>")


def _wr(wins: int, n: int) -> str:
    return _pct(wins / n * 100 if n else None)


def equity_svg(days: List[Dict[str, Any]], w: int = 1000, h: int = 300) -> tuple:
    """The running net after charges, one point a day, with the drawdown under it."""
    from pages import inr
    if not days:
        return "", ""
    eq, run, peak, dds = [], 0.0, 0.0, []
    for d in days:
        run += d["net"]
        peak = max(peak, run)
        eq.append(run)
        dds.append(run - peak)
    L, R, T, B = 92, 14, 14, 30
    lo, hi = min(eq + [0.0]), max(eq + [0.0])
    rng = (hi - lo) or 1.0
    n = len(eq)

    def X(i):
        return L + (i / (n - 1) * (w - L - R) if n > 1 else (w - L - R) / 2)

    def Y(v):
        return T + (hi - v) / rng * (h - T - B)

    line = "M" + " L".join(f"{X(i):.1f},{Y(v):.1f}" for i, v in enumerate(eq))
    z = Y(0.0)
    col = "#39ff8c" if eq[-1] >= 0 else "#ff4d6d"
    grid = "".join(f'<line x1="{L}" x2="{w - R}" y1="{Y(v):.1f}" y2="{Y(v):.1f}" stroke="#3b2a6e" stroke-dasharray="2 4"/>'
                   f'<text x="{L - 8}" y="{Y(v) + 4:.1f}" text-anchor="end" fill="#a493d6" font-size="12">{inr(v, False)}</text>'
                   for v in sorted({hi, lo, 0.0}))
    ticks = sorted({0, n // 2, n - 1})
    xl = "".join(f'<text x="{X(i):.1f}" y="{h - 8}" text-anchor="middle" fill="#a493d6" font-size="12">'
                 f'{datetime.strptime(days[i]["day"], "%Y-%m-%d").strftime("%d %b %y")}</text>' for i in ticks)
    main = (f'<svg class="eqc" viewBox="0 0 {w} {h}" role="img" aria-label="Equity curve">{grid}'
            f'<path d="{line} L{X(n - 1):.1f},{z:.1f} L{X(0):.1f},{z:.1f} Z" fill="{col}" fill-opacity="0.12"/>'
            f'<path d="{line}" fill="none" stroke="{col}" stroke-width="2.2" stroke-linejoin="round"/>'
            f'<circle cx="{X(n - 1):.1f}" cy="{Y(eq[-1]):.1f}" r="4" fill="{col}"/>{xl}</svg>')
    dlo = min(dds + [0.0]) or -1.0
    h2 = 110

    def Y2(v):
        return 10 + v / dlo * (h2 - 20)

    dline = "M" + " L".join(f"{X(i):.1f},{Y2(v):.1f}" for i, v in enumerate(dds))
    dd = (f'<svg class="eqc" viewBox="0 0 {w} {h2}" role="img" aria-label="Drawdown">'
          f'<line x1="{L}" x2="{w - R}" y1="10" y2="10" stroke="#3b2a6e"/>'
          f'<text x="{L - 8}" y="14" text-anchor="end" fill="#a493d6" font-size="12">₹0</text>'
          f'<text x="{L - 8}" y="{h2 - 6}" text-anchor="end" fill="#a493d6" font-size="12">{inr(dlo)}</text>'
          f'<path d="{dline} L{X(n - 1):.1f},10 L{X(0):.1f},10 Z" fill="#ff4d6d" fill-opacity="0.25"/>'
          f'<path d="{dline}" fill="none" stroke="#ff4d6d" stroke-width="1.6"/></svg>')
    return main, dd


def render(view: str, sums: List[Dict[str, Any]], legs: List[Dict[str, Any]], d_from: str, d_to: str,
           ledger_names: Iterable[str] = (), other_names: Iterable[str] = ()) -> str:   # ── FLEET_LEDGER_20261215 ──
    from pages import e
    ledger_names, other_names = list(ledger_names), list(other_names)
    if not ledger_names:
        return _render(view, sums, legs, d_from, d_to, None)
    note = ('<p class="foot">Read from each machine\'s own trade database, as its Analytics page reads it: every '
            'closed LIVE leg, counted on the day it <b>closed</b>; net = gross − charges (booked, else the Zerodha '
            f'model). Legs of one group are one trade. Machines: {e(", ".join(ledger_names))}.'
            + (f' {e(", ".join(other_names))}: no ledger yet (older app), so its Daily Summary and trade legs, '
               'counted on the day trades closed.' if other_names else "") + '</p>')
    out = _render(view, sums, legs, d_from, d_to, note)
    return out if view in ("kpis", "equity") or "class=\"empty\"" in out else out + note


def _render(view: str, sums: List[Dict[str, Any]], legs: List[Dict[str, Any]], d_from: str, d_to: str,
            src: Optional[str]) -> str:
    from pages import e, money
    days = daily(sums)
    trs = trades(legs, d_from, d_to)
    note = ('<p class="foot">By day = each machine\'s Daily Summary (its last snapshot of the day), net = booked − '
            'charges. By trade = the trade legs closed in the period, net after charges where the machine has them; '
            'legs of one strategy entered in the same second are one trade. Open legs are not counted.</p>')
    note = src or note   # ── FLEET_LEDGER_20261215 ──
    if not days and not trs:
        return '<div class="box"><p class="empty">No snapshot or trade in this period.</p></div>'
    if view == "kpis":
        k = kpis(days, trs)
        b, w = k["best"], k["worst"]
        dd = k["dd"]
        tiles_day = "".join([
            _tile("Net after charges", money(k["net"]), f'booked {money(k["booked"])} · charges {money(-k["charges"])}'),
            _tile("Trading days", str(k["days"]), f'{k["win_days"]} up · {k["loss_days"]} down'),
            _tile("Win days", _pct(k["win_day_pct"])),
            _tile("Avg per trading day", money(k["avg_day"]) if k["avg_day"] is not None else "—"),
            _tile("Avg up day", money(k["avg_win_day"]) if k["avg_win_day"] is not None else "—"),
            _tile("Avg down day", money(k["avg_loss_day"]) if k["avg_loss_day"] is not None else "—"),
            _tile("Best day", money(b["net"]) if b else "—", e(b["day"]) if b else ""),
            _tile("Worst day", money(w["net"]) if w else "—", e(w["day"]) if w else ""),
            _tile("Profit factor (days)", _x(k["pf_days"])),
            _tile("Max drawdown", money(-dd["dd"]) if dd["dd"] else "₹0",
                  f'{e(dd["peak_day"] or "start")} → {e(dd["low_day"])}' if dd["dd"] else ""),
            _tile("Return ÷ Max DD", _x(k["ret_dd"])),
            _tile("Up / down streak (days)", f'{k["win_streak"]} / {k["loss_streak"]}')])
        tiles_tr = "".join([
            _tile("Trades", str(k["trades"]), f'net {money(k["t_net"])}'),
            _tile("Win rate", _pct(k["t_win_pct"])),
            _tile("Expectancy / trade", money(k["expectancy"]) if k["expectancy"] is not None else "—"),
            _tile("Profit factor (trades)", _x(k["pf_trades"])),
            _tile("Win / Loss size", _x(k["win_loss_size"]),
                  f'avg win {money(k["avg_win"]) if k["avg_win"] is not None else "—"} · avg loss '
                  f'{money(k["avg_loss"]) if k["avg_loss"] is not None else "—"}'),
            _tile("Largest win", money(k["largest_win"]) if k["largest_win"] is not None else "—"),
            _tile("Largest loss", money(k["largest_loss"]) if k["largest_loss"] is not None else "—"),
            _tile("Max win / loss streak", f'{k["t_win_streak"]} / {k["t_loss_streak"]}'),
            _tile("Avg hold", _hold(k["avg_hold"]), f'median {_hold(k["median_hold"])}'),
            _tile("Avg hold (wins)", _hold(k["avg_hold_win"])),
            _tile("Avg hold (losses)", _hold(k["avg_hold_loss"]))])
        return (f'<div class="box"><h4>BY DAY</h4><div class="kgrid">{tiles_day}</div></div>'
                f'<div class="box mt"><h4>BY TRADE</h4><div class="kgrid">{tiles_tr}</div></div>' + note)
    if view == "equity":
        if not days:
            return '<div class="box"><p class="empty">No Daily Summary in this period.</p></div>'
        main, dd = equity_svg(days)
        end = sum(d["net"] for d in days)
        return (f'<div class="box"><h4>EQUITY CURVE <span class="muted">net after charges, day by day</span> '
                f'<span class="r">End: {money(end)}</span></h4><div class="pad">{main}</div></div>'
                f'<div class="box mt"><h4>DRAWDOWN <span class="muted">below the last high</span></h4>'
                f'<div class="pad">{dd}</div></div>' + note)
    if view == "strategies":
        rows = "".join(
            f'<tr><td><b>{e(s["name"])}</b></td><td class="r">{s["closed"]}</td><td class="r">{money(s["booked"])}</td>'
            f'<td class="r">{s["days"]}</td><td class="r">{_wr(s["win_days"], s["days"])}</td>'
            f'<td class="r">{money(s["best"]) if s["best"] is not None else "—"}</td>'
            f'<td class="r">{money(s["worst"]) if s["worst"] is not None else "—"}</td>'
            f'<td class="r">{s["trades"]}</td><td class="r">{_wr(s["wins"], s["trades"])}</td>'
            f'<td class="r">{money(s["t_net"]) if s["trades"] else "—"}</td></tr>' for s in strategies(sums, trs))
        return ('<div class="box"><div class="tbl"><table><tr><th>Strategy</th><th class="r">Closed</th>'
                '<th class="r">Booked</th><th class="r">Days</th><th class="r">Win days</th><th class="r">Best day</th>'
                '<th class="r">Worst day</th><th class="r">Trades</th><th class="r">Win rate</th>'
                f'<th class="r">Net (trades)</th></tr>{rows}</table></div></div>'
                '<p class="foot">Closed, Booked, days: Daily Summary, before charges. Trades, Win rate, Net: trade legs, '
                'after charges.</p>')
    if view == "exits":
        cl = closed_legs(legs, d_from, d_to)
        rows = "".join(f'<tr><td><b>{e(r["reason"])}</b></td><td class="r">{r["legs"]}</td>'
                       f'<td class="r">{_wr(r["wins"], r["legs"])}</td><td class="r">{money(r["net"])}</td>'
                       f'<td class="r">{money(r["net"] / r["legs"])}</td></tr>' for r in exit_reasons(cl))
        return ('<div class="box"><div class="tbl"><table><tr><th>Exit reason</th><th class="r">Legs</th>'
                f'<th class="r">Won</th><th class="r">Net</th><th class="r">Avg / leg</th></tr>{rows}</table></div></div>'
                '<p class="foot">Every closed leg, by the reason it closed; net after charges where the machine has them.</p>'
                if rows else '<div class="box"><p class="empty">No closed trade legs in this period.</p></div>')
    if view == "time":
        hrs, wds = time_of_day(trs)
        if not hrs:
            return '<div class="box"><p class="empty">No closed trades in this period.</p></div>'

        def tbl(head, items, name):
            return (f'<div class="box mt"><h4>{head}</h4><div class="tbl"><table><tr><th>{head.title()}</th>'
                    '<th class="r">Trades</th><th class="r">Win rate</th><th class="r">Net</th><th class="r">Avg / trade</th></tr>'
                    + "".join(f'<tr><td><b>{name(b["key"])}</b></td><td class="r">{b["trades"]}</td>'
                              f'<td class="r">{_wr(b["wins"], b["trades"])}</td><td class="r">{money(b["net"])}</td>'
                              f'<td class="r">{money(b["net"] / b["trades"])}</td></tr>' for b in items)
                    + '</table></div></div>')
        return (tbl("ENTRY HOUR", hrs, lambda hh: f"{hh:02d}:00–{hh:02d}:59")
                + tbl("WEEKDAY", wds, lambda i: WEEKDAYS[i])
                + '<p class="foot">Trades by the hour and weekday they were entered (IST); net after charges.</p>')
    if view in ("weekly", "monthly"):
        ps = periods(days, view)
        rows = "".join(
            f'<tr><td><b>{e(p["label"])}</b></td><td class="r">{p["days"]}</td><td class="r">{p["win_days"]} / {p["loss_days"]}</td>'
            f'<td class="r">{p["closed"]}</td><td class="r">{money(p["booked"])}</td><td class="r">{money(-p["charges"])}</td>'
            f'<td class="r">{money(p["net"])}</td><td class="r">{money(p["cum"])}</td></tr>' for p in ps)
        return (f'<div class="box"><div class="tbl"><table><tr><th>{"Week" if view == "weekly" else "Month"}</th>'
                '<th class="r">Trading days</th><th class="r">Up / down days</th><th class="r">Closed</th>'
                '<th class="r">Booked</th><th class="r">Charges</th><th class="r">Net after charges</th>'
                f'<th class="r">Running net</th></tr>{rows}</table></div></div>'
                '<p class="foot">From each machine\'s Daily Summary, newest first.</p>'
                if rows else '<div class="box"><p class="empty">No Daily Summary in this period.</p></div>')
    return ""
