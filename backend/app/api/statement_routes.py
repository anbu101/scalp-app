# backend/app/api/statement_routes.py
# ── STATEMENT_20261224 ── (TD-345) The monthly statement and return on capital: Analytics → Statement.
#   GET    /api/statement?month=YYYY-MM&book=LIVE|PAPER   one month and its financial year
#   GET    /api/statement/csv …                           the same numbers as a CSV file
#   GET    /api/statement/print …                         the same numbers as a page to print or save as PDF
#   POST   /api/statement/capital {"from", "amount"}      "capital from this date" (the same date replaces its entry)
#   DELETE /api/statement/capital?day=YYYY-MM-DD
# Read-only on the trades: the rows come from the readers of the Analytics page (LIVE) and the Trades page (PAPER), and the
# charges are what the app booked per leg, else the Zerodha model (est = True, shown as ≈). A leg counts on the day it CLOSED
# (IST), a position on the day its last leg closed. LIVE and PAPER are never added together.
# Every licence reads its own statement, so nothing here carries a strategy id, a symbol or an exit reason: codenames only.
from __future__ import annotations

import csv
import html
import io
import json
import math
import re
import sqlite3
import threading
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Optional

from fastapi import APIRouter, HTTPException
from fastapi.responses import HTMLResponse, Response

from app.api import paper_trades_routes as _paper
from app.api import trade_history_routes as _live
from app.api.closed_recent_routes import BASKET_STRATEGIES as TIGRIS, BASKET_WINDOW_S
from app.api.fleet_today_routes import BASKET_STRATEGIES, PRIVATE_TABLES
from app.config.setup_store import _write as _write_json      # atomic: temp file, then replace
from app.config.strategy_display import codename
from app.risk.gap_risk import _num as _grouped
from app.utils.app_paths import STATE_DIR
from app.utils.market_hours import is_trading_day

router = APIRouter(prefix="/api/statement", tags=["statement"])

CAPITAL_FILE = STATE_DIR / "statement_capital.json"   # {"entries": [{"from": "2026-04-01", "amount": 2500000}, …]}
FIRST_DAY = date(2015, 1, 1)
MAX_AMOUNT = 1e12
MAX_ENTRIES = 200
# Whose group id is one per position. Not Tigris: its LIVE legs share one id all day (for days on end while the app keeps
# running) and its paper legs have none. Not the option buyers: one word ("ORB", "EMC", …) on every paper trade they make.
BY_GROUP = (BASKET_STRATEGIES | set(PRIVATE_TABLES)) - TIGRIS
IST = timezone(timedelta(hours=5, minutes=30))
_lock = threading.Lock()


def _today() -> date:
    return datetime.now(IST).date()


def _day(ts) -> date:
    return datetime.fromtimestamp(int(ts), IST).date()


def _num(v: float) -> str:
    """12,34,567: a half rupee rounds up, as the page's own figures do."""
    return _grouped(math.floor(abs(v) + 0.5))


def _rs(v: float) -> str:
    n = _num(v)
    return ("" if n == "0" else "−" if v < 0 else "+") + f"₹{n}"


def _month_label(m: str) -> str:
    return date.fromisoformat(m + "-01").strftime("%B %Y")


def _day_label(d: date) -> str:
    return f"{d.day} {d.strftime('%b %Y')}"


def _next_month(m: str) -> str:
    return (date.fromisoformat(m + "-01") + timedelta(days=32)).strftime("%Y-%m")


# ── capital ───────────────────────────────────────────────────────────────────────────────────────────────────────────

def _entry(e) -> dict:
    """One "capital from <date>" as saved; ValueError with the reason when it is not one."""
    raw, amount = (e.get("from"), e.get("amount")) if isinstance(e, dict) else (None, None)
    try:
        if not (isinstance(raw, str) and re.fullmatch(r"\d{4}-\d\d-\d\d", raw)):
            raise ValueError
        day = date.fromisoformat(raw)
    except ValueError:
        raise ValueError("Choose the date this capital starts from.")
    if not FIRST_DAY <= day <= _today() + timedelta(days=366):
        raise ValueError("The date must be between 2015 and a year from today.")
    if isinstance(amount, bool) or not isinstance(amount, (int, float)) or not 1 <= amount <= MAX_AMOUNT:   # NaN fails it too
        raise ValueError("Type the capital in rupees, for example 2500000.")
    return {"from": raw, "amount": round(amount, 2)}


def _capital() -> tuple:
    """([{from, amount}, …] oldest first, error text). A missing file is no capital; a damaged one says so."""
    try:
        text = CAPITAL_FILE.read_bytes()           # decoded below, where a file that is not text counts as damaged
    except FileNotFoundError:
        return [], None
    except OSError:
        return [], "Your saved capital could not be read."
    try:
        return sorted((_entry(e) for e in json.loads(text)["entries"]), key=lambda e: e["from"]), None
    except Exception:
        return [], "Your saved capital could not be read. Add it again."


def _save_capital(change) -> dict:
    with _lock:
        entries, error = _capital()
        entries = change(entries)
        if error and CAPITAL_FILE.exists():      # keep what was there under another name (a rename: it may not be readable)
            CAPITAL_FILE.replace(CAPITAL_FILE.with_name(f"{CAPITAL_FILE.name}.damaged-{int(datetime.now().timestamp())}"))
        _write_json(CAPITAL_FILE, {"entries": sorted(entries, key=lambda e: e["from"])})
    return {"ok": True}


def _first_trading_day(month: str) -> date:
    d = date.fromisoformat(month + "-01")
    while not is_trading_day(d):
        d += timedelta(days=1)
    return d


def _in_force(entries: List[dict], month: str) -> Optional[dict]:
    """The capital in force on the month's first trading day."""
    first = _first_trading_day(month).isoformat()
    return next((e for e in reversed(entries) if e["from"] <= first), None)


# ── the trades ────────────────────────────────────────────────────────────────────────────────────────────────────────

def _rows(book: str) -> List[dict]:
    if book == "LIVE":
        return _live._with_charges(_live._query_trades(None, None, None))
    got = _paper.get_paper_trades()
    if got.get("error"):
        raise HTTPException(503, "The paper trades could not be read just now. Try again in a minute.")
    groups = {}                              # the Trades page's rows carry no group for the strategies with their own table
    for table in PRIVATE_TABLES.values():
        try:
            for r in _paper.get_conn().execute(f"SELECT id, group_id FROM {table} WHERE mode='PAPER'"):
                groups[f"{table}:{r[0]}"] = r[1]
        except sqlite3.Error:
            pass                             # that strategy never ran: no table
    rows = []
    for t in got["open"] + got["closed"]:
        if str(t.get("trade_mode") or "PAPER").upper() == "LIVE":
            continue
        rows.append(dict(t, strategy_id=t.get("strategy_name"), group_id=t.get("group_id") or groups.get(t.get("paper_trade_id"))))
    return _live._with_charges(rows)


def _legs(book: str) -> tuple:
    """(legs, the months of closed legs that have no price). day = the IST day a leg closed; None = still open."""
    legs, unpriced = [], []
    for r in _rows(book):
        closed = r.get("state") == "CLOSED" or bool(r.get("exit_time"))
        ts = r.get("exit_time") or r.get("entry_time")
        gross = r.get("pnl_value")
        if closed and (gross is None or not ts):
            unpriced.append(_day(ts).strftime("%Y-%m") if ts else None)
            continue
        charges = r.get("total_charges")
        legs.append({"sid": str(r.get("strategy_id") or ""), "group": r.get("group_id"), "entry": int(r.get("entry_time") or 0),
                     "day": _day(ts) if closed else None, "gross": float(gross or 0), "charges": float(charges or 0),
                     "est": closed and (charges is None or bool(r.get("charges_est")))})
    return legs, unpriced


def _positions(legs: List[dict]) -> List[tuple]:
    """[(day its last leg closed, strategy)] of every position with no leg left open. A position = the legs of one group;
    for a multi-leg strategy with no group per position (Tigris, old rows), the legs entered within ten minutes, as the
    Dashboard counts them; for the others every row."""
    sets: Dict[tuple, list] = defaultdict(list)
    loose: Dict[str, list] = defaultdict(list)
    for i, l in enumerate(legs):
        if l["group"] and l["sid"] in BY_GROUP:
            sets[(l["sid"], l["group"])].append(l)
        elif l["sid"] in BASKET_STRATEGIES:
            loose[l["sid"]].append(l)
        else:
            sets[(l["sid"], i)].append(l)
    for sid, ls in loose.items():
        first = None
        for l in sorted(ls, key=lambda x: x["entry"]):
            if first is None or l["entry"] - first > BASKET_WINDOW_S:
                first = l["entry"]
            sets[(sid, ("entered", first))].append(l)
    return [(max(l["day"] for l in ls), key[0]) for key, ls in sets.items() if all(l["day"] for l in ls)]


# ── the statement ─────────────────────────────────────────────────────────────────────────────────────────────────────

def _sum(legs: List[dict], positions: int) -> dict:
    gross, charges = sum(l["gross"] for l in legs), sum(l["charges"] for l in legs)
    return {"positions": positions, "gross": round(gross, 2), "charges": round(charges, 2), "net": round(gross - charges, 2),
            "est": any(l["est"] for l in legs)}


def _ret(net: float, cap: Optional[dict]) -> Optional[float]:
    return net / cap["amount"] * 100 if cap else None


def _r2(v: Optional[float]) -> Optional[float]:
    return None if v is None else round(v, 2)


def _month_of(month: Optional[str]) -> str:
    now = _today().strftime("%Y-%m")
    if not month:
        return now
    if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", str(month)) or month < "2015-01":
        raise HTTPException(400, "Choose a month, for example 2026-12.")
    if month > now:
        raise HTTPException(400, "That month has not started yet.")
    return month


def _statement(month: Optional[str], book: str) -> dict:
    book = str(book or "").upper()
    if book not in ("LIVE", "PAPER"):
        raise HTTPException(400, "Choose LIVE or PAPER.")
    month, now = _month_of(month), _today().strftime("%Y-%m")
    legs, unpriced = _legs(book)
    pos = _positions(legs)
    capital, capital_error = _capital()

    by_month: Dict[str, list] = defaultdict(list)
    for l in legs:
        if l["day"]:
            by_month[l["day"].strftime("%Y-%m")].append(l)
    pos_month: Dict[str, int] = defaultdict(int)
    for d, _sid in pos:
        pos_month[d.strftime("%Y-%m")] += 1

    # the month
    mine, mine_pos = by_month.get(month, []), [p for p in pos if p[0].strftime("%Y-%m") == month]
    days, run, peak, peak_day, fall = [], 0.0, 0.0, None, (0.0, None, None)
    for d in sorted({l["day"] for l in mine}):
        row = _sum([l for l in mine if l["day"] == d], sum(1 for p in mine_pos if p[0] == d))
        run += row["net"]
        if run > peak:
            peak, peak_day = run, d.isoformat()
        if peak - run > fall[0]:
            fall = (peak - run, peak_day, d.isoformat())
        days.append({"day": d.isoformat(), "label": f"{d.strftime('%a')} {d.day} {d.strftime('%b')}", **row, "run": round(run, 2)})
    strategies = [{"name": codename(sid) or "Other", **_sum([l for l in mine if l["sid"] == sid], sum(1 for p in mine_pos if p[1] == sid))}
                  for sid in {l["sid"] for l in mine}]
    strategies.sort(key=lambda s: (-s["net"], s["name"]))
    total = _sum(mine, len(mine_pos))
    cap = _in_force(capital, month)
    note = None if cap else ("Add your capital to see this" if not capital else
                             f"Your capital starts on {_day_label(date.fromisoformat(capital[0]['from']))}, after this month's first trading day")
    best, worst = (max(days, key=lambda d: d["net"]), min(days, key=lambda d: d["net"])) if days else (None, None)
    summary = {**total, "trading_days": len(days), "winning_days": sum(1 for d in days if d["net"] > 0),
               "best": best and {k: best[k] for k in ("day", "label", "net")},
               "worst": worst and {k: worst[k] for k in ("day", "label", "net")},
               "fall": round(fall[0], 2), "fall_from": fall[1], "fall_to": fall[2],
               "ret": _r2(_ret(total["net"], cap)), "capital": cap and cap["amount"], "capital_from": cap and cap["from"],
               "capital_day": _first_trading_day(month).isoformat(), "capital_note": note}

    # its financial year, April to March
    y0 = int(month[:4]) - (month[5:] < "04")
    ids, m = [], f"{y0}-04"
    while len(ids) < 12:
        ids.append(m)
        m = _next_month(m)
    year, rets = [], []
    for m in ids:
        row, c = _sum(by_month.get(m, []), pos_month[m]), _in_force(capital, m)
        r = None if m > now else _ret(row["net"], c)
        if by_month.get(m):
            rets.append(r)
        year.append({"month": m, "label": _month_label(m), "future": m > now, **row, "ret": _r2(r)})
    y_legs = [l for m in ids for l in by_month.get(m, [])]
    y_total = {**_sum(y_legs, sum(pos_month[m] for m in ids)), "ret": _r2(sum(rets)) if rets and None not in rets else None}

    months, m = [], min([k for k in by_month if k >= "2015-01"] + [month, now])
    while m <= now:
        months.insert(0, {"id": m, "label": _month_label(m)})
        m = _next_month(m)
    return {"book": book, "month": month, "label": _month_label(month), "running": month == now, "months": months,
            "summary": summary, "strategies": strategies, "days": days,
            "year": {"label": f"April {y0} to March {y0 + 1}", "rows": year, "total": y_total},
            "unpriced": sum(1 for m in unpriced if m is None or m in ids), "capital": capital[::-1], "capital_error": capital_error}


@router.get("")
def get_statement(month: Optional[str] = None, book: str = "LIVE"):
    return _statement(month, book)


@router.post("/capital")
def add_capital(body: dict):
    try:
        new = _entry(body)
    except ValueError as e:
        raise HTTPException(400, str(e))

    def change(entries):
        entries = [e for e in entries if e["from"] != new["from"]] + [new]
        if len(entries) > MAX_ENTRIES:
            raise HTTPException(400, f"No more than {MAX_ENTRIES} capital entries.")
        return entries
    return _save_capital(change)


@router.delete("/capital")
def remove_capital(day: str):
    def change(entries):
        left = [e for e in entries if e["from"] != day]
        if len(left) == len(entries):
            raise HTTPException(404, "That entry is not there any more.")
        return left
    return _save_capital(change)


# ── the CSV and the print page ────────────────────────────────────────────────────────────────────────────────────────
NOTES = ("Realised trades only: open positions are not in this statement. A trade counts on the day it closed, a position on "
         "the day its last part closed.",
         "Return = net P&L after charges, divided by the capital in force on the month's first trading day. The year's return "
         "adds the monthly returns; it does not compound them, and shows once every month with trades has capital.",
         "≈ marks charges worked out with the Zerodha rates, for trades where the app did not store them.")


@router.get("/csv")
def get_statement_csv(month: Optional[str] = None, book: str = "LIVE"):
    d = _statement(month, book)
    s, out = d["summary"], io.StringIO()
    w = csv.writer(out)
    n = lambda v: "" if v is None else f"{v:.2f}"
    yes = lambda r: "yes" if r["est"] else ""
    money = lambda r: [r["positions"], n(r["gross"]), n(r["charges"]), n(r["net"])]
    cols = ["Positions closed", "P&L before charges", "Charges", "Net P&L after charges"]
    w.writerows([
        ["Scalp Terminal statement"], ["Month", d["label"]], ["Trades", d["book"]], ["Amounts", "INR, realised trades only"], [],
        ["Trading days", s["trading_days"]], ["Winning days", s["winning_days"]], ["Positions closed", s["positions"]],
        ["P&L before charges", n(s["gross"])], ["Charges", n(s["charges"]), "partly estimated" if s["est"] else ""],
        ["Net P&L after charges", n(s["net"])], ["Capital on the first trading day", n(s["capital"])],
        ["Return on capital %", n(s["ret"])],
        ["Best day", (s["best"] or {}).get("day", ""), n((s["best"] or {}).get("net"))],
        ["Worst day", (s["worst"] or {}).get("day", ""), n((s["worst"] or {}).get("net"))],
        ["Largest fall from a peak", n(s["fall"])],
        *([["Left out: closed trades of this financial year with no exit price", d["unpriced"]]] if d["unpriced"] else []), [],
        ["Strategy", *cols, "Charges estimated"], *[[r["name"], *money(r), yes(r)] for r in d["strategies"]], [],
        ["Day", *cols, "Net so far in the month", "Charges estimated"],
        *[[r["day"], *money(r), n(r["run"]), yes(r)] for r in d["days"]], [],
        [f"Financial year {d['year']['label']}", *cols, "Return on capital %", "Charges estimated"],
        *[[r["label"], *money(r), n(r["ret"]), yes(r)] for r in d["year"]["rows"] if not r["future"]],
        ["Year total", *money(d["year"]["total"]), n(d["year"]["total"]["ret"]), yes(d["year"]["total"])],
    ])
    name = f"scalp-statement-{d['book'].lower()}-{d['month']}.csv"
    return Response(out.getvalue(), media_type="text/csv; charset=utf-8", headers={"Content-Disposition": f'attachment; filename="{name}"'})


PRINT_CSS = """
@page{size:A4;margin:14mm}
*{box-sizing:border-box}
body{font:12px/1.45 -apple-system,"Segoe UI",Roboto,Arial,sans-serif;color:#111;background:#fff;margin:0 auto;padding:24px;max-width:820px}
h1{font-size:20px;margin:0}h2{font-size:14px;margin:22px 0 6px}p{margin:3px 0;color:#555}
table{width:100%;border-collapse:collapse}th,td{padding:4px 8px;text-align:right;border-bottom:1px solid #ddd;white-space:nowrap}
th{color:#555;font-weight:600;font-size:11px}th:first-child,td:first-child{text-align:left}td{font-variant-numeric:tabular-nums}
tr{break-inside:avoid}thead{display:table-header-group}tr.t td{font-weight:700;border-top:1px solid #111}
dl{display:grid;grid-template-columns:repeat(3,1fr);gap:12px 16px;margin:16px 0 0;padding:12px 0;border-top:1px solid #111;border-bottom:1px solid #111}
dt{color:#555;font-size:11px}dd{margin:0;font-size:15px;font-weight:700}dd small{display:block;font-size:11px;font-weight:400;color:#555}
.top{display:flex;justify-content:space-between;align-items:flex-start;gap:16px}
button{font:inherit;font-weight:600;padding:8px 14px;border:1px solid #111;border-radius:6px;background:#111;color:#fff;cursor:pointer}
@media(max-width:600px){body{padding:16px}dl{grid-template-columns:1fr 1fr}.x{overflow-x:auto}}
@media print{body{padding:0;max-width:none}button{display:none}}
"""


@router.get("/print")
def get_statement_print(month: Optional[str] = None, book: str = "LIVE"):
    d = _statement(month, book)
    s, y, e = d["summary"], d["year"], html.escape
    ap = lambda r: "≈" if r["est"] else ""
    pc = lambda v: "—" if v is None else f"{'−' if v < 0 else '+' if v > 0 else ''}{abs(v):.2f}%"
    dl = lambda iso: _day_label(date.fromisoformat(iso))
    money = lambda r: f'<td>{r["positions"]}</td><td>{_rs(r["gross"])}</td><td>{ap(r)}₹{_num(r["charges"])}</td><td>{_rs(r["net"])}</td>'
    table = lambda head, body: ('<div class="x"><table><thead><tr>' + "".join(f"<th>{h}</th>" for h in head) + "</tr></thead><tbody>"
                                + "".join(body) + "</tbody></table></div>")
    cols = ["Positions", "Before charges", "Charges", "Net"]
    tile = lambda k, v, sub="": f"<div><dt>{k}</dt><dd>{v}<small>{sub}</small></dd></div>"
    day = lambda x: (_rs(x["net"]), dl(x["day"])) if x else ("—", "")
    fall = ("—", "") if not s["fall"] else (_rs(-s["fall"]), f"{dl(s['fall_from']) if s['fall_from'] else 'from the start of the month'} to {dl(s['fall_to'])}")
    tiles = "".join([
        tile("Net P&amp;L after charges", _rs(s["net"])), tile("P&amp;L before charges", _rs(s["gross"])),
        tile("Charges", f'{ap(s)}₹{_num(s["charges"])}'),
        tile("Return on capital", pc(s["ret"]), f'on ₹{_num(s["capital"])}' if s["capital"] else e(s["capital_note"])),
        tile("Trading days", s["trading_days"], f'{s["winning_days"]} winning'), tile("Positions closed", s["positions"]),
        tile("Best day", *day(s["best"])), tile("Worst day", *day(s["worst"])), tile("Largest fall from a peak", *fall)])
    month_part = "<p>No trade closed in this month.</p>" if not d["days"] else (
        "<h2>By strategy</h2>" + table(["Strategy", *cols], [f'<tr><td>{e(r["name"])}</td>{money(r)}</tr>' for r in d["strategies"]]
                                       + [f'<tr class="t"><td>Total</td>{money(s)}</tr>'])
        + "<h2>By day</h2>" + table(["Day", *cols, "Net so far"], [f'<tr><td>{e(r["label"])}</td>{money(r)}<td>{_rs(r["run"])}</td></tr>' for r in d["days"]]))
    year_part = f"<h2>Financial year, {e(y['label'])}</h2>" + table(
        ["Month", *cols, "Return"], [f'<tr><td>{e(r["label"])}</td>{money(r)}<td>{pc(r["ret"])}</td></tr>' for r in y["rows"] if not r["future"]]
        + [f'<tr class="t"><td>Year total</td>{money(y["total"])}<td>{pc(y["total"]["ret"])}</td></tr>'])
    notes = list(NOTES[:2]) + ([NOTES[2]] if y["total"]["est"] else [])
    if d["unpriced"]:
        notes.append(f'{d["unpriced"]} closed trade(s) of this financial year with no exit price are left out.')
    kind = "LIVE trades" if d["book"] == "LIVE" else "Paper trades (no real money)"
    return HTMLResponse(
        f'<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
        f'<title>Scalp statement {d["book"]} {d["month"]}</title><style>{PRINT_CSS}</style></head><body>'
        f'<div class="top"><div><h1>Statement, {e(d["label"])}</h1><p>{kind}{", the month so far" if d["running"] else ""}. '
        f'Made on {_day_label(_today())}.</p></div><button type="button" onclick="window.print()">Print / save as PDF</button></div>'
        f'<dl>{tiles}</dl>{month_part}{year_part}<h2>Notes</h2>{"".join(f"<p>{e(x)}</p>" for x in notes)}'
        f'<script>addEventListener("load",function(){{setTimeout(function(){{window.print()}},300)}})</script></body></html>')
