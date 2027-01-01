# backend/app/recon/recon_core.py
#
# ── BROKER_RECON_20261029 ── does the broker hold what the app thinks it holds?
#
# Phase 1 (decided by Anbu 2026-10-29): ALERT-ONLY, Zerodha only, a 45-second
# poll that stays clear of the 09:15–09:18 open burst; manual trades in the
# same account are marked "ignore". Admin licence only for now.
#
# EVERY POLL (09:10–15:40 on trading days; 09:10–09:14 is the carried-position
# check before any strategy acts):
#   app    = every licensed strategy bound to ZERODHA, and one whose licence ended
#            with a LIVE leg open (SAME_STRIKE_20270101) → its OPEN LIVE legs from
#            fleet_today_routes._legs_for (the dashboard's own reader — a DB
#            read), summed per tradingsymbol, SHORT negative, in units.
#   broker = kite.positions()["net"], NFO/BFO only, quantity summed per
#            tradingsymbol across products (the broker nets per instrument).
#   expected broker qty = app qty + ignored manual qty.
#   A symbol with an order in flight, or any order update in the last
#   SETTLE_S, is "settling" and judged next poll.
#   Any other difference is a mismatch:
#     ORPHAN  broker holds it, no strategy does
#     GHOST   a strategy holds it, the broker is flat
#     QTY     both hold it, quantities differ (partial fill / partial exit)
#   A mismatch is CONFIRMED when the same (symbol, kind, broker, expected) is
#   seen on two consecutive polls → one alert (bell + your private Telegram).
#   When the symbol matches again → one "resolved" note.
#
# Never places, modifies or cancels an order; never edits a trade row. (Its JOB
# also takes off old stop orders of closed trades that no running strategy takes
# off: _left_stops, SAME_STRIKE_20270101.) The
# older SCALP_V1-slot job (engine/broker_reconciliation.py) is untouched.
#
# ── RECON_VALUE_20261102 ── quantities can match while the money does not.
# 2026-11-02: IC_V2's L1·ADJ exit was booked at its entry price (80.15) while
# Kite filled 55.85 — every poll said "Matches Zerodha" and the Dashboard
# showed −₹3,113 against Kite's −₹4,491. Every poll now ALSO compares, per
# symbol the app traded TODAY, the day's fills:
#   app    = every LIVE leg of the Zerodha strategies: its entry if it was
#            entered today, its exit if it was closed today (side by
#            direction, booked prices × qty)
#   broker = kite.positions() day buy/sell quantity + value for the symbol
#   FILLS  today's bought / sold quantity differs (a fill the app never
#          booked, or a trade outside the app's strategies on that symbol)
#   PRICE  quantities agree but sell − buy value differs by more than
#          max(VALUE_TOL_MIN, VALUE_TOL_PER_UNIT × units) — a leg booked at
#          a price the broker did not fill. Message names the side, both
#          average prices and the rupee effect on the app's P&L.
# Same two-poll confirmation and resolved note as the quantity check; its own
# table (recon_value_issues), one row per symbol and day. Symbols settling or
# marked manual are skipped. Read-only, like everything here.

from __future__ import annotations

import json
import sqlite3
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from app.services.still_working import job_failed   # ── STILL_WORKING_20261224 ──

FENCE = "BROKER_RECON_20261029"
IST = timezone(timedelta(hours=5, minutes=30))
POLL_S = 45
WINDOW_FROM, WINDOW_TO = 9 * 60 + 10, 15 * 60 + 45       # IST minutes (CAS_DEC2026_20261204: NFO close 15:45)
BURST_FROM, BURST_TO = 9 * 60 + 15, 9 * 60 + 18          # never call Kite here
SETTLE_S = 20
CONFIRM_POLLS = 2
KEEP_RUNS_DAYS = 5
OPTION_EXCHANGES = ("NFO", "BFO")
IN_FLIGHT = {"OPEN", "OPEN PENDING", "PUT ORDER REQ RECEIVED", "VALIDATION PENDING", "MODIFY VALIDATION PENDING",
             "MODIFY PENDING", "CANCEL PENDING", "AMO REQ RECEIVED", "TRIGGER PENDING_MODIFY"}

VALUE_TOL_MIN = 10.0            # ₹ — RECON_VALUE_20261102
VALUE_TOL_PER_UNIT = 0.10       # ₹ per unit traded (two ticks)

_lock = threading.Lock()
_STATE: Dict[str, object] = {"pending": {}, "last": None, "vpending": {}}


# ─────────────────────────────────────────────────────────────────────
# clock + paths (patched by the suite)
# ─────────────────────────────────────────────────────────────────────
def now_ts() -> int:
    return int(time.time())


def ist(ts: int) -> datetime:
    return datetime.fromtimestamp(int(ts), IST)


def mod_of(ts: int) -> int:
    d = ist(ts)
    return d.hour * 60 + d.minute


def db_path() -> Path:
    from app.utils.app_paths import APP_HOME
    return APP_HOME / "recon" / "recon.db"


_SCHEMA = """
CREATE TABLE IF NOT EXISTS recon_runs (
    ts INTEGER PRIMARY KEY, ok INTEGER NOT NULL, n_app INTEGER, n_broker INTEGER, n_mismatch INTEGER,
    settling TEXT, error TEXT
);
CREATE TABLE IF NOT EXISTS recon_issues (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    symbol TEXT NOT NULL, kind TEXT NOT NULL, broker_qty INTEGER NOT NULL, app_qty INTEGER NOT NULL,
    ignored_qty INTEGER NOT NULL DEFAULT 0, strategies TEXT,
    first_seen INTEGER NOT NULL, confirmed_at INTEGER NOT NULL, resolved_at INTEGER, alerted INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_recon_issues_open ON recon_issues (resolved_at, symbol);
CREATE TABLE IF NOT EXISTS recon_value_issues (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    day TEXT NOT NULL, symbol TEXT NOT NULL, kind TEXT NOT NULL,
    app_buy_qty INTEGER NOT NULL, app_sell_qty INTEGER NOT NULL,
    broker_buy_qty INTEGER NOT NULL, broker_sell_qty INTEGER NOT NULL,
    app_cash REAL NOT NULL, broker_cash REAL NOT NULL, delta REAL NOT NULL,
    detail TEXT, strategies TEXT,
    first_seen INTEGER NOT NULL, confirmed_at INTEGER NOT NULL, resolved_at INTEGER
);
CREATE INDEX IF NOT EXISTS idx_recon_value_open ON recon_value_issues (resolved_at, symbol);
CREATE TABLE IF NOT EXISTS recon_ignores (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    symbol TEXT NOT NULL, qty INTEGER NOT NULL, note TEXT, added_at INTEGER NOT NULL, removed_at INTEGER,
    removed_why TEXT
);
"""


def connect() -> sqlite3.Connection:
    p = db_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(str(p), timeout=30)
    c.execute("PRAGMA journal_mode=WAL;")
    c.executescript(_SCHEMA)
    return c


# ─────────────────────────────────────────────────────────────────────
# the two books
# ─────────────────────────────────────────────────────────────────────
def _audit(msg: str) -> None:
    try:
        from app.event_bus.audit_logger import write_audit_log
        write_audit_log(f"[RECON2] {msg}")
    except Exception:
        pass


def _on_zerodha() -> List[str]:
    from app.api import fleet_today_routes as F
    from app.config.account_bindings import resolve_broker
    out = []
    for sid in F.FLEET_IDS:
        try:
            if resolve_broker(sid) == "ZERODHA":
                out.append(sid)
        except Exception:
            continue
    return out


def zerodha_strategies() -> List[str]:
    """The strategies this licence can run on Zerodha and, ── SAME_STRIKE_20270101 ── (DEF-441), every other one that holds an open
    LIVE leg there now: a licence that ends while the app runs does not close it. Without such a leg it is not in here."""
    from app.api import fleet_today_routes as F
    from app.execution import broker_truth as BT
    sids = _on_zerodha()
    if all(map(F._allowed, sids)):
        return sids
    held = {sid for h in BT._db_holders().values() for sid in h}
    return [s for s in sids if F._allowed(s) or s in held]


def any_live_mode(sids: List[str]) -> bool:
    from app.api import fleet_today_routes as F
    return any(F._mode(s) in ("LIVE", "PAPER_LIVE") for s in sids)


def app_book(sids: List[str], legs_out: Optional[list] = None
             ) -> Tuple[Dict[str, int], Dict[str, Dict[str, int]], List[str]]:
    """({symbol: signed qty}, {symbol: {strategy: signed qty}}, unreadable)
    ── OPEN_GUARD_20261217 ── legs_out (a list) also receives every open LIVE
    leg as (symbol, strategy, signed qty), before anything is summed."""
    from app.api import fleet_today_routes as F
    qty: Dict[str, int] = {}
    who: Dict[str, Dict[str, int]] = {}
    bad: List[str] = []
    for sid in sids:
        warns: list = []
        try:
            legs = F._legs_for(sid, warns)
        except Exception as e:
            bad.append(f"{sid}: {type(e).__name__}")
            continue
        if any("live mapper" in str(w) or "trades:" in str(w) or "paper_trades:" in str(w) for w in warns):
            bad.append(f"{sid}: {warns[0]}"[:160])
            continue
        for l in legs:
            if l.get("book") != "LIVE" or not l.get("open"):
                continue
            sym, q = str(l.get("symbol") or ""), int(l.get("qty") or 0)
            if not sym or not q:
                continue
            s = -q if l.get("short") else q
            if legs_out is not None:
                legs_out.append((sym, sid, s))
            qty[sym] = qty.get(sym, 0) + s
            who.setdefault(sym, {})[sid] = who.get(sym, {}).get(sid, 0) + s
    return qty, who, bad


# ── OPEN_GUARD_20261217 BEGIN ── a contract held LONG by one book and SHORT by
# another (or by two legs of one strategy) is netted by the broker: the books
# still add up to the broker's number, so the quantity check above can never
# see it. Opening orders are refused for exactly this (broker_truth.block());
# this says so if it happens anyway.
def netted_books(legs) -> Dict[str, List[Tuple[str, int]]]:
    """{symbol: [(strategy, signed qty), …]} for every symbol with open legs
    on BOTH sides. legs = [(symbol, strategy, signed qty)] (app_book's legs_out)."""
    by: Dict[str, List[Tuple[str, int]]] = {}
    for sym, sid, q in legs or []:
        if q:
            by.setdefault(str(sym), []).append((str(sid), int(q)))
    return {s: v for s, v in by.items() if any(q > 0 for _, q in v) and any(q < 0 for _, q in v)}


def netted_message(sym: str, held: List[Tuple[str, int]]) -> str:
    try:
        from app.config.strategy_display import codename
    except Exception:
        def codename(s):
            return s
    who = ", ".join(f"{codename(sid)} {'short' if q < 0 else 'long'} {abs(q)}" for sid, q in held)
    return (f"⚠️ Broker check — {sym} is held on BOTH sides\n{who}.\nThe broker nets these: "
            f"it holds only the difference, and closing one book later opens a fresh position "
            f"that needs margin. Check Kite and close one side on purpose.")
# ── OPEN_GUARD_20261217 END ──


def broker_book(kite, pos: Optional[dict] = None) -> Dict[str, int]:
    out: Dict[str, int] = {}
    pos = (kite.positions() or {}) if pos is None else pos
    for p in pos.get("net") or []:
        if str(p.get("exchange") or "") not in OPTION_EXCHANGES:
            continue
        sym = str(p.get("tradingsymbol") or "")
        q = int(p.get("quantity") or 0)
        if sym:
            out[sym] = out.get(sym, 0) + q
    return {s: q for s, q in out.items() if q}


def _ts(v) -> Optional[int]:
    if v is None:
        return None
    if isinstance(v, (int, float)):
        return int(v)
    try:
        d = v if isinstance(v, datetime) else datetime.fromisoformat(str(v))
        if d.tzinfo is None:
            d = d.replace(tzinfo=IST)            # Kite timestamps are IST wall-clock
        return int(d.timestamp())
    except Exception:
        return None


def settling(kite, now: int) -> set:
    out = set()
    for o in kite.orders() or []:
        sym = str(o.get("tradingsymbol") or "")
        if not sym:
            continue
        if str(o.get("status") or "").upper() in IN_FLIGHT:
            out.add(sym)
            continue
        t = max([x for x in (_ts(o.get("exchange_update_timestamp")), _ts(o.get("order_timestamp"))) if x] or [0])
        if t and now - t < SETTLE_S:
            out.add(sym)
    return out


# ─────────────────────────────────────────────────────────────────────
# pure comparison
# ─────────────────────────────────────────────────────────────────────
def compare(app: Dict[str, int], broker: Dict[str, int], ignored: Dict[str, int], skip: set) -> List[dict]:
    out = []
    for sym in sorted(set(app) | set(broker) | set(ignored)):
        if sym in skip:
            continue
        a, b, ig = int(app.get(sym, 0)), int(broker.get(sym, 0)), int(ignored.get(sym, 0))
        if b == a + ig:
            continue
        kind = "ORPHAN" if a == 0 and b != 0 else ("GHOST" if b == 0 and a != 0 else "QTY")
        out.append({"symbol": sym, "kind": kind, "broker_qty": b, "app_qty": a, "ignored_qty": ig})
    return out


def _key(m: dict) -> tuple:
    return (m["symbol"], m["kind"], m["broker_qty"], m["app_qty"] + m["ignored_qty"])


# ─────────────────────────────────────────────────────────────────────
# ── RECON_VALUE_20261102 ── today's fills: quantity AND money
# ─────────────────────────────────────────────────────────────────────
def day_start_ts(now: int) -> int:
    d = ist(now)
    return int(datetime(d.year, d.month, d.day, tzinfo=IST).timestamp())


def _flow():
    return {"bq": 0, "bv": 0.0, "sq": 0, "sv": 0.0}


def app_day_flows(sids: List[str], day0: int) -> Tuple[Dict[str, dict], Dict[str, Dict[str, int]], Dict[str, list]]:
    """({symbol: flow}, {symbol: {sid: legs}}, {symbol: [leg notes]}) of the
    LIVE fills the app booked today. A leg whose price is missing is noted
    and makes its symbol unverifiable (left out)."""
    from app.api import fleet_today_routes as F
    flows: Dict[str, dict] = {}
    who: Dict[str, Dict[str, int]] = {}
    notes: Dict[str, list] = {}
    blind: set = set()
    for sid in sids:
        try:
            legs = F._legs_for(sid, [])
        except Exception:
            continue
        for l in legs:
            if l.get("book") != "LIVE":
                continue
            sym, q = str(l.get("symbol") or ""), int(l.get("qty") or 0)
            if not sym or q <= 0:
                continue
            short = bool(l.get("short"))
            ent_ts, ext_ts = int(l.get("entry_ts") or 0), l.get("exit_ts")
            touched = False
            f = flows.setdefault(sym, _flow())
            if ent_ts >= day0:
                if l.get("entry") is None:
                    blind.add(sym)
                else:
                    px = float(l["entry"])
                    if short:
                        f["sq"] += q; f["sv"] += px * q
                    else:
                        f["bq"] += q; f["bv"] += px * q
                touched = True
            if ext_ts and int(ext_ts) >= day0:
                if l.get("exit") is None:
                    blind.add(sym)
                else:
                    px = float(l["exit"])
                    if short:
                        f["bq"] += q; f["bv"] += px * q
                    else:
                        f["sq"] += q; f["sv"] += px * q
                touched = True
            if touched:
                who.setdefault(sym, {})[sid] = who.get(sym, {}).get(sid, 0) + 1
                notes.setdefault(sym, []).append(
                    f"{l.get('leg') or ''} {'S' if short else 'B'} {q}@{l.get('entry')}"
                    + (f"→{l.get('exit')}" if ext_ts and int(ext_ts) >= day0 else ""))
    for sym in list(flows):
        if sym in blind or sym not in who:
            flows.pop(sym, None)
    return flows, who, notes


def broker_day_flows(pos: dict) -> Dict[str, dict]:
    """{symbol: flow} of today's trades from kite.positions(): the "day" list
    (today only by definition), else the net rows' day_* fields."""
    out: Dict[str, dict] = {}
    rows = pos.get("day") or []
    pre = ""
    if not rows:
        rows, pre = pos.get("net") or [], "day_"
    for p in rows:
        if str(p.get("exchange") or "") not in OPTION_EXCHANGES:
            continue
        sym = str(p.get("tradingsymbol") or "")
        if not sym:
            continue
        f = out.setdefault(sym, _flow())
        f["bq"] += int(p.get(pre + "buy_quantity") or 0)
        f["bv"] += float(p.get(pre + "buy_value") or 0.0)
        f["sq"] += int(p.get(pre + "sell_quantity") or 0)
        f["sv"] += float(p.get(pre + "sell_value") or 0.0)
    return out


def _avg(v: float, q: int) -> Optional[float]:
    return round(v / q, 2) if q else None


def compare_values(app: Dict[str, dict], broker: Dict[str, dict], skip: set) -> List[dict]:
    out = []
    for sym in sorted(app):
        if sym in skip:
            continue
        a, b = app[sym], broker.get(sym, _flow())
        a_cash, b_cash = a["sv"] - a["bv"], b["sv"] - b["bv"]
        base = {"symbol": sym, "app_buy_qty": a["bq"], "app_sell_qty": a["sq"],
                "broker_buy_qty": b["bq"], "broker_sell_qty": b["sq"],
                "app_cash": round(a_cash, 2), "broker_cash": round(b_cash, 2),
                "delta": round(a_cash - b_cash, 2)}
        if (a["bq"], a["sq"]) != (b["bq"], b["sq"]):
            base["kind"] = "FILLS"
            base["detail"] = (f"bought today: app {a['bq']} / Kite {b['bq']}; "
                              f"sold today: app {a['sq']} / Kite {b['sq']}")
            out.append(base)
            continue
        tol = max(VALUE_TOL_MIN, VALUE_TOL_PER_UNIT * max(a["bq"], a["sq"]))
        if abs(a_cash - b_cash) <= tol:
            continue
        parts = []
        if a["sq"] and abs(a["sv"] - b["sv"]) > tol / 2:
            parts.append(f"SELL avg app {_avg(a['sv'], a['sq'])} vs Kite {_avg(b['sv'], b['sq'])}")
        if a["bq"] and abs(a["bv"] - b["bv"]) > tol / 2:
            parts.append(f"BUY avg app {_avg(a['bv'], a['bq'])} vs Kite {_avg(b['bv'], b['bq'])}")
        base["kind"] = "PRICE"
        base["detail"] = "; ".join(parts) or "booked prices differ"
        out.append(base)
    return out


def value_message(m: dict, who: Dict[str, int], notes: List[str]) -> str:
    sign = "better" if m["delta"] > 0 else "worse"
    rs = f"₹{abs(m['delta']):,.2f}"
    if m["kind"] == "PRICE":
        head = (f"{m['symbol']}: the app booked a price Kite did not fill — "
                f"{m['detail']}. The app's P&L is {rs} {sign} than the broker's.")
    else:
        head = (f"{m['symbol']}: today's fills differ — {m['detail']}. "
                "A fill the app never booked, or a trade outside the app's strategies.")
    legs = "; ".join(notes[:6])
    return (f"🔎 Broker check — {m['kind']}\n{head}\n"
            f"Strategies: {_names(who) if who else 'none'}" + (f"\nLegs: {legs}" if legs else ""))


def _open_value_issues(conn) -> Dict[str, dict]:
    conn.row_factory = sqlite3.Row
    try:
        return {r["symbol"]: dict(r) for r in
                conn.execute("SELECT * FROM recon_value_issues WHERE resolved_at IS NULL")}
    finally:
        conn.row_factory = None


def value_pass(conn, pos: dict, sids: List[str], skip: set, ign: Dict[str, int], now: int):
    """One value comparison inside a poll. Returns (mismatches, confirmed
    [(row, text)], resolved rows). Writes recon_value_issues; never alerts."""
    day0 = day_start_ts(now)
    day = ist(now).date().isoformat()
    app, who, notes = app_day_flows(sids, day0)
    broker = broker_day_flows(pos)
    vm = compare_values(app, broker, set(skip) | set(ign))
    pending: Dict[tuple, int] = _STATE.setdefault("vpending", {})      # type: ignore[assignment]
    opened = _open_value_issues(conn)
    # a previous day's issue cannot be judged against today's book
    for sym, iss in list(opened.items()):
        if iss["day"] != day:
            conn.execute("UPDATE recon_value_issues SET resolved_at=? WHERE id=?", (now, iss["id"]))
            opened.pop(sym)
    confirmed, resolved, new_pending = [], [], {}
    for x in vm:
        key = (x["symbol"], x["kind"], round(x["delta"]))
        cnt = pending.get(key, 0) + 1
        new_pending[key] = cnt
        iss = opened.get(x["symbol"])
        if iss and (iss["kind"], round(iss["delta"])) == key[1:]:
            continue
        if cnt >= CONFIRM_POLLS:
            if iss:
                conn.execute("UPDATE recon_value_issues SET resolved_at=? WHERE id=?", (now, iss["id"]))
            conn.execute("INSERT INTO recon_value_issues (day, symbol, kind, app_buy_qty, app_sell_qty, "
                         "broker_buy_qty, broker_sell_qty, app_cash, broker_cash, delta, detail, strategies, "
                         "first_seen, confirmed_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                         (day, x["symbol"], x["kind"], x["app_buy_qty"], x["app_sell_qty"],
                          x["broker_buy_qty"], x["broker_sell_qty"], x["app_cash"], x["broker_cash"],
                          x["delta"], x["detail"], json.dumps(who.get(x["symbol"], {})),
                          now - (cnt - 1) * POLL_S, now))
            confirmed.append((x, value_message(x, who.get(x["symbol"], {}), notes.get(x["symbol"], []))))
    _STATE["vpending"] = new_pending
    bad = {x["symbol"] for x in vm}
    for sym, iss in opened.items():
        if sym not in bad and sym not in skip:
            conn.execute("UPDATE recon_value_issues SET resolved_at=? WHERE id=?", (now, iss["id"]))
            resolved.append(iss)
    return vm, confirmed, resolved


# ─────────────────────────────────────────────────────────────────────
# alerts
# ─────────────────────────────────────────────────────────────────────
def _names(who: Dict[str, int]) -> str:
    try:
        from app.config.strategy_display import codename
    except Exception:
        def codename(s):
            return s
    return ", ".join(f"{codename(s)} {q:+d}" for s, q in sorted(who.items())) or "no strategy"


def message_for(m: dict, who: Dict[str, int]) -> str:
    s, b, a, ig = m["symbol"], m["broker_qty"], m["app_qty"], m["ignored_qty"]
    ign = f" (+{ig:+d} marked manual)" if ig else ""
    if m["kind"] == "ORPHAN":
        what = (f"Broker holds {b:+d} of {s}; no strategy holds it{ign}.\n"
                "Check Kite. If it is your manual trade, mark it ignored in the app.")
    elif m["kind"] == "GHOST":
        what = (f"{_names(who)} hold {a:+d} of {s}, but the broker is flat.\n"
                "It may have been closed outside the app (GTT, manual exit, RMS square-off).")
    else:
        what = (f"Broker holds {b:+d} of {s}; the app expects {a + ig:+d} ({_names(who)}{ign}).\n"
                "Likely a partial fill or a partial exit.")
    return f"🔎 Broker check — {m['kind']}\n{what}"


def _alert(text: str, severity: str = "error") -> None:
    try:
        from app.api.telegram_api import notify_critical
        notify_critical({"severity": severity, "message": text, "mode": "LIVE", "personal": True})
    except Exception as e:
        _audit(f"alert failed: {e!r} — {text}")


# ─────────────────────────────────────────────────────────────────────
# one poll
# ─────────────────────────────────────────────────────────────────────
def ignores(conn) -> Dict[str, int]:
    out: Dict[str, int] = {}
    for sym, q in conn.execute("SELECT symbol, qty FROM recon_ignores WHERE removed_at IS NULL"):
        out[sym] = out.get(sym, 0) + int(q)
    return out


def _open_issues(conn) -> Dict[str, dict]:
    conn.row_factory = sqlite3.Row
    try:
        return {r["symbol"]: dict(r) for r in conn.execute("SELECT * FROM recon_issues WHERE resolved_at IS NULL")}
    finally:
        conn.row_factory = None


def run_once(now: Optional[int] = None, *, kite=None, force: bool = False) -> dict:
    """One poll. Gates: window + burst (unless force); some strategy LIVE on
    Zerodha or an open LIVE leg; a Kite trade session. Never raises."""
    now = now_ts() if now is None else int(now)
    if not _lock.acquire(blocking=False):
        return {"ran": False, "reason": "a poll is already running"}
    conn = None
    try:
        m = mod_of(now)
        if not force:
            if not (WINDOW_FROM <= m < WINDOW_TO) or not trading_day(ist(now).date()):
                return {"ran": False, "reason": "outside the reconciliation window"}
            if BURST_FROM <= m < BURST_TO:
                return {"ran": False, "reason": "09:15–09:18 open burst — no Kite calls"}
        sids = zerodha_strategies()
        _legs: list = []                                 # ── OPEN_GUARD_20261217 ──
        app, who, bad = app_book(sids, legs_out=_legs)
        netted = netted_books(_legs)
        _seen = _STATE.setdefault("netted", set())       # one alert per contract per day
        _day = ist(now).date().isoformat()
        for _sym, _held in sorted(netted.items()):
            if (_day, _sym) in _seen:
                continue
            _seen.add((_day, _sym))
            _text = netted_message(_sym, _held)
            _audit(_text.replace("\n", " | "))
            _alert(_text)
        if not app and not any_live_mode(sids):
            return {"ran": False, "reason": "no strategy is LIVE on Zerodha and the app holds no live legs"}
        conn = connect()
        if bad:
            conn.execute("INSERT OR REPLACE INTO recon_runs (ts, ok, error) VALUES (?,?,?)",
                         (now, 0, "unreadable: " + "; ".join(bad)))
            conn.commit()
            return {"ran": True, "ok": False, "error": "could not read every strategy's legs", "unreadable": bad}
        k = kite if kite is not None else trade_kite()
        if k is None:
            conn.execute("INSERT OR REPLACE INTO recon_runs (ts, ok, error) VALUES (?,?,?)", (now, 0, "no Kite session"))
            conn.commit()
            return {"ran": True, "ok": False, "error": "no Kite session"}
        pos = k.positions() or {}                       # ── RECON_VALUE_20261102 ── read once
        _STATE["pos"] = (now, pos)                       # ── STOP_AUDIT_20261224 ── (TD-342) the stop check uses this read again
        broker = broker_book(k, pos)
        skip = settling(k, now)
        ign = ignores(conn)
        # a manual position the broker no longer holds is done → its ignore lapses
        for sym in [s for s in ign if broker.get(s, 0) == 0 and app.get(s, 0) == 0]:
            conn.execute("UPDATE recon_ignores SET removed_at=?, removed_why='broker flat' "
                         "WHERE symbol=? AND removed_at IS NULL", (now, sym))
            ign.pop(sym, None)
        mism = compare(app, broker, ign, skip)
        pending: Dict[tuple, int] = _STATE["pending"]          # type: ignore[assignment]
        seen_now = {_key(x): x for x in mism}
        opened = _open_issues(conn)
        confirmed, resolved = [], []
        new_pending: Dict[tuple, int] = {}
        for key, x in seen_now.items():
            cnt = pending.get(key, 0) + 1
            new_pending[key] = cnt
            iss = opened.get(x["symbol"])
            same = iss and (iss["kind"], iss["broker_qty"], iss["app_qty"] + iss["ignored_qty"]) == key[1:]
            if same:
                continue                                       # already alerted, unchanged
            if cnt >= CONFIRM_POLLS:
                if iss:                                        # changed shape → close the old, open the new
                    conn.execute("UPDATE recon_issues SET resolved_at=? WHERE id=?", (now, iss["id"]))
                conn.execute("INSERT INTO recon_issues (symbol, kind, broker_qty, app_qty, ignored_qty, strategies, "
                             "first_seen, confirmed_at, alerted) VALUES (?,?,?,?,?,?,?,?,1)",
                             (x["symbol"], x["kind"], x["broker_qty"], x["app_qty"], x["ignored_qty"],
                              json.dumps(who.get(x["symbol"], {})), now - (cnt - 1) * POLL_S, now))
                confirmed.append(x)
        _STATE["pending"] = new_pending
        bad_syms = {x["symbol"] for x in mism}
        for sym, iss in opened.items():
            if sym not in bad_syms and sym not in skip:
                conn.execute("UPDATE recon_issues SET resolved_at=? WHERE id=?", (now, iss["id"]))
                resolved.append(iss)
        # ── RECON_VALUE_20261102 ── money, not just quantity
        vm, vconfirmed, vresolved, verr = [], [], [], None
        try:
            # ── SAME_STRIKE_20270101 ── (DEF-441) every strategy's fills of today count, also of one without licence that is flat again:
            # in a contract it shared, Zerodha's list of today has them too
            vm, vconfirmed, vresolved = value_pass(conn, pos, _on_zerodha(), skip, ign, now)
        except Exception as e:
            verr = f"{type(e).__name__}: {e}"
            _audit(f"value check failed: {verr}")
        conn.execute("INSERT OR REPLACE INTO recon_runs (ts, ok, n_app, n_broker, n_mismatch, settling) "
                     "VALUES (?,?,?,?,?,?)", (now, 1, len(app), len(broker), len(mism) + len(vm),
                                              json.dumps(sorted(skip))))
        conn.execute("DELETE FROM recon_runs WHERE ts < ?", (now - KEEP_RUNS_DAYS * 86400,))
        conn.commit()
        for x in confirmed:
            text = message_for(x, who.get(x["symbol"], {}))
            _audit(text.replace("\n", " | "))
            _alert(text)
        for iss in resolved:
            text = f"✅ Broker check — resolved\n{iss['symbol']} matches again (was {iss['kind']})."
            _audit(text.replace("\n", " | "))
            _alert(text, severity="info")
        for x, text in vconfirmed:                      # ── RECON_VALUE_20261102 ──
            _audit(text.replace("\n", " | "))
            _alert(text)
        for iss in vresolved:
            text = f"✅ Broker check — resolved\n{iss['symbol']} booked prices match Kite again (was {iss['kind']})."
            _audit(text.replace("\n", " | "))
            _alert(text, severity="info")
        out = {"ran": True, "ok": True, "app": app, "broker": broker, "settling": sorted(skip),
               "mismatches": mism, "confirmed": confirmed, "resolved": [r["symbol"] for r in resolved],
               "value_mismatches": vm, "value_confirmed": [x["symbol"] for x, _ in vconfirmed],
               "value_resolved": [r["symbol"] for r in vresolved], "value_error": verr,
               "netted": netted}                          # ── OPEN_GUARD_20261217 ──
        _STATE["last"] = {"ts": now, "ok": True, "n_mismatch": len(mism) + len(vm)}
        return out
    except Exception as e:
        _audit(f"poll failed: {type(e).__name__}: {e}")
        try:
            if conn is not None:
                conn.execute("INSERT OR REPLACE INTO recon_runs (ts, ok, error) VALUES (?,?,?)",
                             (now, 0, f"{type(e).__name__}: {e}"[:300]))
                conn.commit()
        except Exception:
            pass
        return {"ran": True, "ok": False, "error": f"{type(e).__name__}: {e}"}
    finally:
        if conn is not None:
            conn.close()
        _lock.release()


# ─────────────────────────────────────────────────────────────────────
# environment
# ─────────────────────────────────────────────────────────────────────
def trading_day(d) -> bool:
    try:
        from app.utils.market_hours import is_trading_day
        return bool(is_trading_day(d))
    except Exception:
        return d.weekday() < 5


def trade_kite():
    try:
        from kiteconnect import KiteConnect
        from app.brokers.zerodha_manager import load_access_token, load_credentials
        api_key = (load_credentials() or {}).get("api_key")
        token = load_access_token()
        if not api_key or not token:
            return None
        k = KiteConnect(api_key=api_key)
        k.set_access_token(token)
        return k
    except Exception:
        return None


def is_admin() -> bool:
    try:
        from app.license import license_state
        return license_state.ui_level() == "admin"
    except Exception:
        return False


def _goes_on() -> bool:
    """── SAME_STRIKE_20270101 ── (DEF-441) Admin licence only (phase 1). But a licence that ends while the app runs (it reads as a standard
    one then) does not switch the check off while LIVE legs are open, or while that cannot be read: the strategies go on with them."""
    if is_admin():
        _STATE["on"] = True
        return True
    if not _STATE.get("on"):
        return False
    app, _who, bad = app_book(zerodha_strategies())
    return bool(app or bad)


def _left_stops() -> None:
    """── SAME_STRIKE_20270101 ── (DEF-441) On every licence: the old stop orders of strategies that are OFF since the last start are tried here
    (broker_truth.retry_left_stops); they can fire only while the market is open, so in the same window as the check."""
    from app.execution import broker_truth as BT
    from app.execution.executor_factory import get_executor_for_strategy
    now = now_ts()
    m = mod_of(now)
    if not (WINDOW_FROM <= m < WINDOW_TO) or BURST_FROM <= m < BURST_TO or not trading_day(ist(now).date()):
        return

    def page(sid: str, msg: str, sev: str) -> None:
        from app.event_bus.inapp_events import record_alert
        from app.api.telegram_api import notify_critical
        record_alert("TMA_ORPHAN_GTT", msg, severity=sev, strategy_id=sid, mode="live")
        notify_critical({"message": msg, "severity": sev, "mode": "live"})      # (without a strategy: every channel gets it)
    BT.retry_left_stops(get_executor_for_strategy, log=_audit, page=page)


def recon_job() -> None:
    """APScheduler entry, every POLL_S seconds. The check: admin licence only (phase 1), see _goes_on."""
    try:
        _left_stops()
    except Exception as e:                                     # (the check goes on)
        _audit(f"old stop orders not tried: {e!r}")
    try:
        if _goes_on():
            r = run_once() or {}
            # ── STILL_WORKING_20261224 ── run_once hands its errors back instead of raising them. Without a Kite login
            # there is nothing to compare, and the login watch says so.
            if r.get("ran") and not r.get("ok") and r.get("error") != "no Kite session":
                job_failed("broker_recon_poll")
    except Exception as e:                                     # pragma: no cover
        _audit(f"job error: {e!r}")
        job_failed("broker_recon_poll")
