# backend/app/trust/trust_live.py
#
# ── TRUST_BRIDGE_20261217 ── (TD-277, phase P2 of the backtest-trust design TD-273)
# What a LIVE machine did, read from a copy of its app folder (the mirror of a VPS backup, trust_mirror.py, or
# a rescue kit): the LIVE legs from the trade tables, the broker fills from the day books (trust_keep.py) or
# the order stamps, the settings each session ran with (exports/trust_config.json) and the day calendar.
# Everything is opened read-only; nothing here reads this machine's own app folder.
# The shapes are trust_core's (legs, fills, calendar), so compute() takes them as they are.
from __future__ import annotations

import csv
import json
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from app.db.live_rows import on_book   # ── LIVE_TRADES_TABLE_20261229 ──

FENCE = "TRUST_BRIDGE_20261217"
IST = timezone(timedelta(hours=5, minutes=30))
# ── SLIP_REPORT_20261229 ── (TD-407) Beacon and Sphinx: their orders are priced, their days are not replayed: the backtest reads
# BankNifty's and Sensex's downloads, which nobody makes every day, and a replay without them would call every LIVE trade "extra"
PRICE_ONLY = ("BB_V3", "SNX_V1", "EMC_V1")                 # ── EMBER_F_20270101 ── Ember trades Sensex options too
SIDS = ("VET_V1", "IC_V2", "IC_V4", "TMA_V2", "TSG_V2") + PRICE_ONLY   # ── TRUST_TSG2_20261218 ── + Tigris 2 · strategies the bridge can price today
LOT = 65


def _ro(path) -> sqlite3.Connection:
    c = sqlite3.connect(f"file:{Path(path)}?mode=ro", uri=True, timeout=30)
    c.row_factory = sqlite3.Row
    return c


def _dt(ts) -> Optional[datetime]:
    """Epoch seconds -> IST wall time (naive), to the second."""
    if ts in (None, "", 0):
        return None
    return datetime.fromtimestamp(int(float(ts)), IST).replace(tzinfo=None)


def _minute(dt):
    return dt.replace(second=0, microsecond=0) if dt else None


def _tables(c) -> set:
    return {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def _f(v) -> Optional[float]:
    try:
        return float(v) if v not in (None, "") else None
    except (TypeError, ValueError):
        return None


def _leg(sid, row_id, label, direction, symbol, qty, e_ts, e_px, x_ts, x_px, reason, e_oid, x_oid, group):
    en, ex = _dt(e_ts), _dt(x_ts)
    return {"src": "mirror", "src_row": row_id, "strategy": sid, "group": str(group or ""), "leg": str(label or ""),
            "direction": direction, "symbol": str(symbol or "").upper(), "qty": int(qty or 0),
            "entry_px": _f(e_px), "exit_px": _f(x_px), "reason": str(reason or "").upper(),
            # the app's export books the minute; the second is kept beside it
            "entry_dt": _minute(en), "exit_dt": _minute(ex), "entry_seen": en, "exit_seen": ex,
            "entry_order_id": str(e_oid or ""), "exit_order_id": str(x_oid or "")}


def _planned(lg: dict, signal: Optional[datetime]) -> None:
    """── SLIP_REPORT_20261229 ── The minutes the backtest prices this trade at: it buys at the open of the minute after the signal
    minute, and Sphinx and Ember have sales at a fixed minute. A late order is measured against these, so that being late counts as a cost."""
    if signal is not None and lg["entry_dt"] is not None and signal.date() == lg["entry_dt"].date():
        lg["entry_rule_dt"] = _minute(signal) + timedelta(minutes=1)
    x = lg["exit_dt"]
    if (lg["strategy"] == "EMC_V1" and lg["reason"] in ("TIME", "EOD") and x is not None and lg["entry_dt"] is not None      # ── EMBER_F_20270101 ──
            and x.date() == lg["entry_dt"].date()):        # (one kept overnight was sold at a minute no rule names)
        from app.engine.emc import ember_core as C
        t = x.replace(hour=0, minute=0) + timedelta(minutes=C.OPEN_MIN)
        t += timedelta(minutes=C.out_by(lg["leg"], int((lg["entry_dt"] - t).total_seconds() // 60), C.FLAT_DEFAULTS))
        if t <= x:
            lg["exit_rule_dt"] = t
    if lg["strategy"] != "SNX_V1" or x is None or lg["entry_dt"] is None:
        return
    from app.engine.snx_v1.sphinx_core import FLAT_DEFAULTS as F
    same = x.date() == lg["entry_dt"].date()
    key = {("TIME", True, "morning"): "morning_out", ("TIME", True, "break"): "break_out", ("NEXT_MORNING", False, "weekend"): "weekend_sell",
           ("NEXT_MORNING", False, "evening"): "evening_sell"}.get((lg["reason"], same, lg["leg"]))
    if key:
        h, m = F[key].split(":")
        t = x.replace(hour=int(h), minute=int(m))
        if t <= x:
            lg["exit_rule_dt"] = t


def read_legs(app_db, sids=SIDS, d_from: Optional[str] = None) -> Tuple[List[dict], List[str]]:
    """CLOSED LIVE legs of `sids` (entered on or after d_from, ISO) from an app.db copy, and notes: legs still
    open, rows without a price, LIVE strategies the bridge does not cover."""
    legs, notes = [], []
    still_open: Dict[str, int] = {}
    other: Dict[str, int] = {}
    older = 0
    c = _ro(app_db)
    try:
        have = _tables(c)
        if "trades" in have:                               # the shared LIVE table (Icarus, Icefield, …)
            for r in c.execute("SELECT * FROM trades ORDER BY entry_time, rowid"):
                sid = str(r["strategy_id"] or "")
                if sid not in sids:
                    other[sid] = other.get(sid, 0) + 1
                    continue
                if sid.startswith(("VET", "TMA")):
                    continue                               # their own tables below
                if sid in PRICE_ONLY:                      # ── LIVE_TRADES_TABLE_20261229 ── below, with the ones stored the old way
                    continue
                if str(r["state"] or "").upper() != "CLOSED" or not r["exit_time"]:
                    still_open[sid] = still_open.get(sid, 0) + 1
                    continue
                short = str(r["trade_direction"] or "LONG").upper() == "SHORT"
                legs.append(_leg(sid, f"trades:{r['trade_id']}", r["trade_class"] or r["slot"],
                                 "SHORT" if short else "LONG", r["symbol"], r["qty"], r["entry_time"],
                                 r["entry_price"], r["exit_time"], r["exit_price"], r["exit_reason"],
                                 r["buy_order_id"], r["exit_order_id"], r["group_id"]))
        if "vet_trades" in have and "VET_V1" in sids:
            for r in c.execute("SELECT * FROM vet_trades WHERE upper(mode)='LIVE' ORDER BY entry_ts, id"):
                if str(r["status"] or "").upper() != "CLOSED" or not r["exit_ts"]:
                    if str(r["status"] or "").upper() == "OPEN":
                        still_open["VET_V1"] = still_open.get("VET_V1", 0) + 1
                    continue
                short = str(r["direction"] or "").upper() in ("SHORT", "SELL")
                label = "LONG" if str(r["leg_role"] or "").upper() == "WING" else ("SHORT" if short else "MAIN")
                legs.append(_leg("VET_V1", f"vet_trades:{r['id']}", label, "SHORT" if short else "LONG",
                                 r["tradingsymbol"], r["qty"], r["entry_ts"], r["entry_price"], r["exit_ts"],
                                 r["exit_price"], r["exit_reason"], r["entry_order_id"], r["exit_order_id"],
                                 r["group_id"]))
        if "tma2_trades" in have and "TMA_V2" in sids:
            for r in c.execute("SELECT * FROM tma2_trades WHERE upper(mode)='LIVE' ORDER BY entry_ts, id"):
                if str(r["status"] or "").upper() != "CLOSED" or not r["exit_ts"]:
                    if str(r["status"] or "").upper() == "OPEN":
                        still_open["TMA_V2"] = still_open.get("TMA_V2", 0) + 1
                    continue
                short = str(r["direction"] or "").upper() in ("SHORT", "SELL")
                legs.append(_leg("TMA_V2", f"tma2_trades:{r['id']}", "SELL" if short else "BUY",
                                 "SHORT" if short else "LONG", r["tradingsymbol"], r["qty"], r["entry_ts"],
                                 r["entry_price"], r["exit_ts"], r["exit_price"], r["exit_reason"],
                                 r["entry_order_id"], None, r["group_id"]))
        if "paper_trades" in have and any(s in sids for s in PRICE_ONLY):      # ── SLIP_REPORT_20261229 ── their LIVE rows are here
            for r in c.execute(on_book(c, "SELECT * FROM paper_trades WHERE upper(trade_mode)='LIVE' "   # ── LIVE_TRADES_TABLE_20261229 ──
                                          f"AND strategy_name IN ({','.join('?' * len(PRICE_ONLY))}) "
                                          "AND paper_trade_id NOT LIKE 'SHD:%' ORDER BY entry_time, paper_trade_id"), PRICE_ONLY):
                sid = r["strategy_name"]
                if sid not in sids:
                    continue
                if sid == "EMC_V1" and not r["trade_class"]:   # ── EMBER_F_20270101 ── every trade of its rules has its way in
                    older += 1
                    continue
                if str(r["state"] or "").upper() != "CLOSED" or not r["exit_time"]:
                    still_open[sid] = still_open.get(sid, 0) + 1
                    continue
                lg = _leg(sid, f"paper_trades:{r['paper_trade_id']}", r["trade_class"], "LONG", r["symbol"], r["qty"], r["entry_time"],
                          r["entry_price"], r["exit_time"], r["exit_price"], r["exit_reason"], None, None, r["paper_trade_id"])
                lg["token"] = r["token"]
                _planned(lg, _dt(r["candle_ts"]))
                legs.append(lg)
    finally:
        c.close()
    if d_from:
        legs = [lg for lg in legs if lg["entry_dt"] and lg["entry_dt"].date().isoformat() >= d_from]
    bad = [lg for lg in legs if lg["entry_dt"] is None or lg["entry_px"] is None or not lg["qty"]]
    if bad:
        notes.append(f"{len(bad)} LIVE leg(s) without an entry time, price or quantity left out")
        legs = [lg for lg in legs if lg not in bad]
    if older:                                              # ── EMBER_F_20270101 ──
        notes.append(f"{older} LIVE trade(s) of Ember's older rules left out: their backtest priced other minutes")
    for sid, n in sorted(still_open.items()):
        notes.append(f"{sid}: {n} leg(s) still open, counted once they close")
    if other:
        notes.append("LIVE legs of strategies the bridge does not cover yet: "
                     + ", ".join(f"{s} {n}" for s, n in sorted(other.items()) if s))
    legs.sort(key=lambda lg: (lg["entry_seen"], lg["strategy"], lg["symbol"]))
    return legs, notes


# ── broker fills ─────────────────────────────────────────────────────────────────────────────────────────
def _when(s) -> Optional[datetime]:
    if isinstance(s, (int, float)):
        return _dt(s)
    try:
        return datetime.fromisoformat(str(s).strip().replace("Z", "")).replace(tzinfo=None)
    except ValueError:
        return None


def read_day_books(raw_dir) -> Tuple[List[dict], Dict[str, dict]]:
    """Fills from the day books (slippage/raw/<day>.json, written by trust_keep on the LIVE machine) and what
    each book says of itself: {day: {"complete", "orders", "trades"}}. An unreadable book is skipped and named."""
    fills, books = [], {}
    for p in sorted(Path(raw_dir).glob("????-??-??.json")) if Path(raw_dir).is_dir() else ():
        try:
            b = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            books[p.stem] = {"complete": False, "unreadable": True, "orders": 0, "trades": 0}
            continue
        books[p.stem] = {"complete": bool(b.get("complete")), "orders": len(b.get("orders") or []),
                         "trades": len(b.get("trades") or [])}
        for t in b.get("trades") or []:
            ts = _when(t.get("fill_timestamp") or t.get("exchange_timestamp") or t.get("order_timestamp"))
            q, px = _f(t.get("quantity")), _f(t.get("average_price"))
            if ts is None or not q or px is None:
                continue
            fills.append({"symbol": str(t.get("tradingsymbol") or "").upper(),
                          "side": str(t.get("transaction_type") or "").upper(), "qty": int(round(q)), "px": px,
                          "order_id": str(t.get("order_id") or ""), "ts": ts, "src": "day_book"})
    return fills, books


def read_stamps(slip_db) -> Dict[str, dict]:
    """The order stamps (slippage.db): what the app saw when it sent each order. {order_id: stamp}; the row
    with a fill wins when an order has several (send + trigger)."""
    out: Dict[str, dict] = {}
    if not Path(slip_db).is_file():
        return out
    c = _ro(slip_db)
    try:
        if "order_stamps" not in _tables(c):
            return out
        for r in c.execute("SELECT * FROM order_stamps ORDER BY id"):
            oid = str(r["order_id"] or "")
            if not oid:
                continue
            row = {k: r[k] for k in r.keys()}
            if oid not in out or (row.get("fill_price") is not None and out[oid].get("fill_price") is None):
                out[oid] = {**out.get(oid, {}), **{k: v for k, v in row.items() if v is not None}}
    finally:
        c.close()
    return out


def stamp_fills(stamps: Dict[str, dict], skip_days=()) -> List[dict]:
    """Fills from the order stamps, for days without a day book: one fill per filled order, at the order's
    average price."""
    out = []
    for oid, s in stamps.items():
        ts, q, px = _dt(s.get("fill_ts") or s.get("order_ts")), _f(s.get("filled_qty")), _f(s.get("fill_price"))
        if ts is None or not q or px is None or ts.date().isoformat() in skip_days:
            continue
        out.append({"symbol": str(s.get("symbol") or "").upper(), "side": str(s.get("side") or "").upper(),
                    "qty": int(round(q)), "px": px, "order_id": oid, "ts": ts, "src": "stamp"})
    return out


def uncovered(app_db, d_from: Optional[str] = None, sids=SIDS) -> Dict[str, int]:
    """── TRUST_WIDEN_20261217 ── LIVE legs, entered on or after d_from, of strategies the bridge does not
    replay yet ({strategy: legs}). The shared LIVE table only; {} when it cannot be read."""
    out: Dict[str, int] = {}
    try:
        c = _ro(app_db)
        try:
            if "trades" not in _tables(c):
                return out
            for r in c.execute("SELECT strategy_id, entry_time FROM trades"):
                sid = str(r["strategy_id"] or "")
                if not sid or sid in sids:
                    continue
                try:
                    dt = _dt(r["entry_time"])
                except Exception:
                    dt = None
                if dt is None or (d_from and dt.date().isoformat() < d_from):
                    continue
                out[sid] = out.get(sid, 0) + 1
        finally:
            c.close()
    except Exception:
        return {}
    return out


def first_path(*cands) -> Path:
    """── TRUST_VIEW_20261217 ── the first that exists (a mirror keeps the app's layout, a rescue kit has db/)."""
    for p in cands:
        if Path(p).exists():
            return Path(p)
    return Path(cands[0])


def read_session_configs(meta_db, d_from: str, d_to: str):
    """── TRUST_VIEW_20261217 ── a recorder's own session table (a rescue kit's db/recorder_meta.db): the
    settings of each session the machine ran LIVE, in read_configs' shape."""
    by_sid: Dict[str, Dict[str, dict]] = {}
    sessions: Dict[Tuple[str, str], dict] = {}
    notes: List[str] = []
    if not Path(meta_db).is_file():
        return by_sid, sessions, ["no settings record in the copy"]
    c = _ro(meta_db)
    try:
        if "session_config" not in _tables(c):
            return by_sid, sessions, ["no settings record in the copy"]
        for r in c.execute("SELECT day, strategy_id, mode, degraded, config_json, config_hash, app_version "
                           "FROM session_config WHERE day>=? AND day<=? ORDER BY day", (d_from, d_to)):
            day, sid = str(r["day"]), str(r["strategy_id"])
            sessions[(day, sid)] = {"day": day, "strategy_id": sid, "mode": r["mode"], "degraded": bool(r["degraded"]),
                                    "config_hash": r["config_hash"], "app_version": r["app_version"]}
            if str(r["mode"] or "").upper() == "LIVE":
                try:
                    by_sid.setdefault(sid, {})[day] = json.loads(r["config_json"])
                except Exception:
                    notes.append(f"{sid} {day}: the session's settings could not be read")
    finally:
        c.close()
    return by_sid, sessions, notes


def read_fills(tree) -> Tuple[List[dict], Dict[str, dict], Dict[str, dict]]:
    """(fills, day books, stamps) of a tree: the day book of a day when it has one, the order stamps otherwise."""
    tree = Path(tree)
    fills, books = read_day_books(tree / "slippage" / "raw")
    stamps = read_stamps(first_path(tree / "slippage" / "slippage.db", tree / "db" / "slippage.db"))
    fills += stamp_fills(stamps, skip_days={d for d, b in books.items() if b.get("trades")})
    return fills, books, stamps


# ── settings and the calendar ────────────────────────────────────────────────────────────────────────────
def read_configs(path) -> Tuple[Dict[str, Dict[str, dict]], Dict[Tuple[str, str], dict], List[str]]:
    """exports/trust_config.json -> ({sid: {day: settings}}, {(day, sid): session row}, notes). The settings
    of a day are the ones its session snapshot names (taken while the market was open)."""
    by_sid: Dict[str, Dict[str, dict]] = {}
    sessions: Dict[Tuple[str, str], dict] = {}
    notes: List[str] = []
    p = Path(path)
    if not p.is_file():
        return by_sid, sessions, ["no settings record (exports/trust_config.json) in the copy"]
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return by_sid, sessions, ["the settings record (exports/trust_config.json) could not be read"]
    cfgs = d.get("configs") or {}
    for s in d.get("sessions") or []:
        day, sid, h = str(s.get("day") or ""), str(s.get("strategy_id") or ""), s.get("config_hash")
        if not day or not sid:
            continue
        sessions[(day, sid)] = dict(s)
        if h in cfgs:
            by_sid.setdefault(sid, {})[day] = cfgs[h]
        else:
            notes.append(f"{sid} {day}: the session's settings are missing from the record")
    return by_sid, sessions, notes


def read_calendar_csv(path) -> Dict[Tuple[str, str], dict]:
    """The admin's own day notes (day, strategy, live_status, lots, flags, defect_ids, clean, note)."""
    p = Path(path)
    if not p.is_file():
        return {}
    with open(p, newline="", encoding="utf-8-sig") as f:
        return {(r["day"], r["strategy"]): r for r in csv.DictReader(f) if r.get("day") and r.get("strategy")}


def build_calendar(sessions, legs, overrides=None, sids=SIDS) -> Dict[Tuple[str, str], dict]:
    """{(day, sid): row} for trust_core's views. A session the settings record calls LIVE is LIVE; it is clean
    unless the record marks it degraded. A day with LIVE legs and no session row is LIVE and NOT clean (its
    settings are unknown). The admin's own rows (overrides) win field by field."""
    cal: Dict[Tuple[str, str], dict] = {}
    for (day, sid), s in sessions.items():
        if sid not in sids:
            continue
        live = str(s.get("mode") or "").upper() == "LIVE"
        deg = bool(s.get("degraded"))
        cal[(day, sid)] = {"day": day, "strategy": sid, "live_status": "LIVE" if live else "OFF", "lots": "",
                           "flags": "DEGRADED" if deg else "", "defect_ids": "",
                           "clean": "Y" if live and not deg else "N", "config_src": "RECORDED"}
    for lg in legs:
        for t in (lg["entry_dt"], lg["exit_dt"]):
            if t is None:
                continue
            k = (t.date().isoformat(), lg["strategy"])
            if k not in cal:
                cal[k] = {"day": k[0], "strategy": k[1], "live_status": "LIVE", "lots": "", "flags": "NO_SETTINGS",
                          "defect_ids": "", "clean": "N", "config_src": "UNKNOWN"}
            elif not str(cal[k]["live_status"]).startswith("LIVE"):
                cal[k].update(live_status="LIVE", flags="MODE_MISMATCH", clean="N")
    for k, row in (overrides or {}).items():
        cal[k] = {**cal.get(k, {"day": k[0], "strategy": k[1]}), **{a: b for a, b in row.items() if b not in (None, "")}}
    return cal
