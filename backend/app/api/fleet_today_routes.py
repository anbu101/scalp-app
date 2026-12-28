# backend/app/api/fleet_today_routes.py
#
# ── DASH_MODERN_20260925 ── GET /api/fleet/today
# ONE read-only feed for the Modern dashboard: every strategy's TODAY, split by
# BOOK — LIVE and PAPER are never summed into one number (a PAPER_LIVE strategy
# has one row per book) — plus fleet totals per book and a 1-minute MTM path
# per row and per book. Never throws. Touches no engine, no manager, no other
# route; a strategy that fails to read is skipped and reported in `warnings`.
#
# PARITY BY CONSTRUCTION with the Trades page and the closed-recent card:
#   legs come from closed_recent_routes._legs (paper_trades / trades / the
#   SCALP_V3 + V5 mappers) and, for the private-table strategies, the SAME
#   mappers the Paper-Trades / Analytics pages use (_load_tma_paper,
#   _query_tma_live) — so a number here can never disagree with a number the
#   operator already trusts there.
#
# Definitions ("today" = the current IST day on the real clock):
#   realised    gross P&L of legs whose EXIT is today          (before charges)
#   charges     booked total_charges where the store has them, else the
#               backtest charges model; a leg with neither is flagged approx
#   unrealised  (LTP − entry) × qty on every OPEN leg (sign-flipped for
#               shorts), LTP from LTPStore; a leg with no LTP counts 0 and
#               flags approx — never an invented mark
#   gross       realised + unrealised                          (the "MTM")
#   carried     an OPEN leg entered before today: its P&L is SINCE ENTRY (no
#               previous-close mark store exists), the row says so
#   stop        the row's rupee stop where the strategy exposes one (TSG_V1:
#               the day's effective mtm_sl from the manager, else config);
#               risk_to_stops = Σ (gross − stop) over open rows with a stop
#
# MTM path: fleet_mtm_samples(day, key, minute, mtm) in app.db, created lazily
# (shadow_links precedent), keyed "<STRATEGY_ID>:<BOOK>" per row and
# "__LIVE__" / "__PAPER__" for the per-book fleet totals. Written by
# fleet_mtm_sample_job (APScheduler, every minute, is_market_open()-gated —
# holiday-aware) AND by this route whenever it is polled in a minute that has
# no sample yet, so a late boot leaves no gap while the dashboard is open.
# KEEP_DAYS days are retained.
#
# Masking: exit reasons read "CLOSED" for non-admin licences, server-side,
# applied AFTER the cache (fails closed) — same contract as closed_recent.

from __future__ import annotations

import sqlite3
import threading
import time
from typing import Dict, List, Optional

from fastapi import APIRouter

from app.event_bus.audit_logger import write_audit_log
from app.api import closed_recent_routes as _cr

router = APIRouter(tags=["fleet"])

# Same order as StrategyHost.ACTIVE_STRATEGY_IDS (the Settings rail order).
FLEET_IDS = ["SCALP_V1", "SCALP_V3", "SCALP_V5", "IC_V1", "IC_V2", "IC_V4", "TSG_V1", "TSG_V2", "BB_V1",
             "BB_V2", "HA_V1", "TMA_V1", "TMA_V2", "VET_V1", "BRK_V1", "ORB_V1",
             "EMC_V1", "BB_V3", "SNX_V1"]   # ── SNX_V1_20261228 ── SNX_V1   # ── BB3_PAPER_20261226 ── BB_V3   # ── EMC_V1_LIVE_20261011 ──   ── STRAT_PRUNE_20261216 ── LVB_V1 removed
PRIVATE_TABLES = {"TMA_V1": "tma_trades", "TMA_V2": "tma2_trades", "VET_V1": "vet_trades"}
# Multi-leg strategies: one POSITION = the legs entered within BASKET_WINDOW_S
# of each other (closed_recent's clustering), never one row per leg.
BASKET_STRATEGIES = {"TSG_V1", "TSG_V2", "IC_V1", "IC_V2", "IC_V4", "TMA_V1", "TMA_V2"}   # ── IC4_ICEFIELD_20261211 ──
BOOKS = ("LIVE", "PAPER")
FLEET_KEY = {"LIVE": "__LIVE__", "PAPER": "__PAPER__"}
IST_OFF = 5 * 3600 + 30 * 60
SESSION_OPEN_MIN = 9 * 60 + 15      # 09:15  (frontend mirror: marketSession.MARKET_START_MIN)
SESSION_CLOSE_MIN = 15 * 60 + 45    # 15:45  NFO close (CAS_DEC2026_20261204; marketSession.FNO_END_MIN)
CACHE_TTL_S = 3                     # dashboard polls every 5 s
KEEP_DAYS = 10
CACHE: Dict = {}                    # ts, day0, rows (UNMASKED — mask on the way out)
_lock = threading.Lock()
_warned = set()
_last_sampled = [None]              # (day, minute) written by this process

# ── FLEET_KPIS_PERIOD_20260928 ── period P/L per book: NET realised (after
# charges) of legs whose EXIT falls in the window. ── UI_CHECK_20261228 ── (DEF-358, Anbu 28 Dec 2026) week = the expiry
# week, from the last Wednesday 00:00 IST to Tuesday; month = from the 1st 00:00 IST. The same on Analytics and Trades
# (frontend/src/components/trades/period.js), the Telegram expiry card and the Fleet Monitor.
# Legs come from the same recent-legs read as everything else (closed_recent
# ROW_LIMIT newest per store); a store that hit the limit inside the window
# marks the figure approx rather than reporting a short sum as exact.
WEEK_STARTS = 2                     # Wednesday (Monday = 0): the day after the weekly expiry


def _week_from(day0: int) -> int:
    return day0 - (time.gmtime(day0 + IST_OFF).tm_wday - WEEK_STARTS) % 7 * 86400


def _month_from(day0: int) -> int:
    return day0 - (time.gmtime(day0 + IST_OFF).tm_mday - 1) * 86400


def _period(legs: List[dict], since: int) -> dict:
    mine = [l for l in legs if not l["open"] and l["exit_ts"] and int(l["exit_ts"]) >= since]
    truncated = len(legs) >= _cr.ROW_LIMIT and any(int(l["entry_ts"] or 0) >= since for l in legs[-1:])
    return {"net": round(sum(l["gross"] - l["charges"] for l in mine), 2),
            "trades": len(mine),
            "approx": truncated or any(l["approx"] for l in mine)}


# ───────────────────────────── clock helpers ────────────────────────────

def _now_min(ts: int) -> int:
    """Minute-of-day in IST for an epoch-seconds timestamp."""
    return ((int(ts) + IST_OFF) % 86400) // 60


def _day_key(ts: int) -> str:
    d = time.gmtime(int(ts) + IST_OFF)
    return f"{d.tm_year:04d}-{d.tm_mon:02d}-{d.tm_mday:02d}"


def _hhmm(ts: int) -> str:
    m = _now_min(ts)
    return f"{m // 60:02d}:{m % 60:02d}"


# ───────────────────────── seams (monkeypatched by the suite) ────────────

def _db_path() -> str:
    return _cr._db_path()


def _allowed(sid: str) -> bool:
    try:
        from app.license import license_state
        return bool(license_state.license_allows_strategy(sid))
    except Exception:
        return True                                     # UI fail-open; backend routes are the wall


def _mode(sid: str) -> str:
    try:
        from app.config.strategy_loader import load_strategy_config
        return str((load_strategy_config(sid) or {}).get("trade_execution_mode") or "OFF").upper()
    except Exception:
        return "OFF"


# ── FLEET_TODAY_STRIP_20261015 ── a print older than this is not "live"
# during market hours: LTPStore keeps whatever its LAST publisher wrote, and
# that may be another strategy hours ago (Velvet's wing at Icarus' 09:16 exit).
MARK_FRESH_S = 90


def _print_ts(symbol: str) -> Optional[float]:
    """Age source for _ltp(): the LTPStore print time, or None when unknown
    (an unknown age is treated as live — exactly the old behaviour)."""
    try:
        from app.marketdata.ltp_store import LTPStore
    except Exception:
        return None
    for key in (symbol, str(symbol or "").replace(" ", "").upper()):
        if not key:
            continue
        try:
            res = LTPStore.get_with_timestamp(key)
        except Exception:
            res = None
        if res and res[0] is not None and res[1]:
            return float(res[1])
    return None


def _ltp(symbol: str) -> Optional[float]:
    try:
        from app.marketdata.ltp_store import LTPStore
    except Exception:
        return None
    for key in (symbol, str(symbol or "").replace(" ", "").upper()):
        if not key:
            continue
        try:
            res = LTPStore.get_with_timestamp(key)
        except Exception:
            res = None
        if res and res[0] is not None and float(res[0]) > 0:
            return float(res[0])
    return None


# ── FLEET_MARKS_20260928 ── last-seen marks. LTPStore is memory-only and
# tick-fed: after 15:40 no ticks arrive, and a backend restart empties it, so
# an open leg whose engine does not REST-refresh its mark had NO price and
# counted 0 (the ≈ MTM that drops after close). Every mark this module sees
# is remembered in-process and persisted to fleet_last_marks(symbol, ltp, ts)
# (throttled); a leg with no live mark is valued at its last seen one and the
# row says so (marks_stale / mark_asof). Only a symbol never seen at all
# still counts 0 and flags approx.
MARKS_WRITE_EVERY_S = 30
_seen_marks: Dict[str, tuple] = {}      # symbol -> (ltp, ts) seen live in this process
_marks_dirty: Dict[str, tuple] = {}
_marks_last_write = [0.0]
_db_marks: Dict[str, tuple] = {}        # fleet_last_marks, loaded once per compute


def _ensure_marks_table(conn) -> None:
    conn.execute("CREATE TABLE IF NOT EXISTS fleet_last_marks ("
                 " symbol TEXT PRIMARY KEY, ltp REAL NOT NULL, ts INTEGER NOT NULL)")


def _load_db_marks() -> None:
    try:
        with sqlite3.connect(_db_path(), timeout=30) as conn:
            _ensure_marks_table(conn)
            _db_marks.clear()
            for sym, ltp, ts in conn.execute("SELECT symbol, ltp, ts FROM fleet_last_marks"):
                _db_marks[sym] = (float(ltp), int(ts))
    except Exception:
        pass


def _persist_marks(now: int, force: bool = False) -> int:
    if not _marks_dirty or (not force and now - _marks_last_write[0] < MARKS_WRITE_EVERY_S):
        return 0
    batch = dict(_marks_dirty)
    try:
        with sqlite3.connect(_db_path(), timeout=30) as conn:
            _ensure_marks_table(conn)
            conn.executemany("INSERT OR REPLACE INTO fleet_last_marks (symbol, ltp, ts) VALUES (?,?,?)",
                             [(s, float(v[0]), int(v[1])) for s, v in batch.items()])
            conn.commit()
    except Exception:
        return 0
    for s in batch:
        _marks_dirty.pop(s, None)
    _marks_last_write[0] = now
    return len(batch)


# ── FLEET_MARKS_REST_20260928 ── a symbol with NO mark anywhere (never ticked
# since boot, nothing in fleet_last_marks — the post-close-restart case that
# left ₹1.46L of open legs at 0 on 28 Sep) is priced once from Kite REST
# quote(): all such symbols in ONE call, at most one call per
# REST_EVERY_S, never inside the 09:15 quote burst (REST_QUIET). The price
# and its last_trade_time land in the feed's own mark cache only — LTPStore
# is never written from here — and show as a stale mark ("marks as of").
REST_EVERY_S = 60
REST_QUIET = ((9 * 60 + 15, 9 * 60 + 20),)      # minute-of-day windows with no REST from this feed
REST_MAX_SYMBOLS = 200
_rest_last = [0.0]
_rest_confirmed: Dict[str, tuple] = {}   # ── ACCOUNT_GUARD_20261224 ── symbol -> (price, when Kite last confirmed it)
_rest_failed = [None]


def _rest_allowed(now: int) -> bool:
    m = _now_min(now)
    return not any(a <= m < b for a, b in REST_QUIET)


def _rest_quote(symbols: List[str]) -> Dict[str, tuple]:
    """symbol -> (ltp, ts). Seam; the suite replaces it. Never raises."""
    out: Dict[str, tuple] = {}
    try:
        from app.api.zerodha_routes import zerodha_manager
        kite = zerodha_manager.get_data_kite() or zerodha_manager.get_trade_kite()
        if kite is None:
            return out
        from app.utils.fo_exchange import quote_key   # ── SNX_V1_20261228 ── a Sensex option is on BFO
        q = kite.quote([quote_key(s) for s in symbols[:REST_MAX_SYMBOLS]]) or {}
        for k, v in q.items():
            sym = k.split(":", 1)[1] if ":" in k else k
            px = (v or {}).get("last_price")
            if not px or float(px) <= 0:
                continue
            ltt = (v or {}).get("last_trade_time")
            try:
                ts = int(ltt.timestamp()) if ltt is not None and hasattr(ltt, "timestamp") else int(time.time())
            except Exception:
                ts = int(time.time())
            out[sym] = (float(px), ts)
    except Exception as e:
        key = type(e).__name__
        if _rest_failed[0] != key:
            _rest_failed[0] = key
            try:
                write_audit_log(f"[FLEET][MARKS_REST][WARN] {e!r}")
            except Exception:
                pass
    return out


def _rest_fill(legs: List[dict], now: int) -> int:
    """Price every OPEN leg that has no mark anywhere. Throttled, batched."""
    mkt = _market_open()   # ── FLEET_TODAY_STRIP_20261015 ── + stale prints in market hours
    missing = sorted({l["symbol"] for l in legs if l["open"] and l["symbol"]
                      and _needs_rest(l["symbol"], now, mkt)})
    if not missing or now - _rest_last[0] < REST_EVERY_S or not _rest_allowed(now):
        return 0
    _rest_last[0] = now
    got = _rest_quote(missing)
    for sym, (px, ts) in got.items():
        _seen_marks[sym] = (px, ts)
        _marks_dirty[sym] = (px, ts)
        _rest_confirmed[sym] = (px, now)
    return len(got)


def _needs_rest(sym: str, now: int, mkt: bool) -> bool:
    """── FLEET_TODAY_STRIP_20261015 ── never marked anywhere (the original
    rule), or — in market hours only — every known mark is older than
    MARK_FRESH_S (a print of unknown age counts as live)."""
    px = _ltp(sym)
    if px is None and sym not in _seen_marks and sym not in _db_marks:
        return True
    if not mkt:
        return False
    pts = _print_ts(sym) if px is not None else None
    if px is not None and (pts is None or now - pts <= MARK_FRESH_S):
        return False
    ts = [pts] if pts else []
    for src in (_seen_marks, _db_marks):
        if sym in src:
            ts.append(int(src[sym][1]))
    return not ts or now - max(ts) > MARK_FRESH_S


def _mark(symbol: str, now: int):
    """(ltp, mark_ts, stale) — live mark first, else the last seen one.
    ── FLEET_TODAY_STRIP_20261015 ── in market hours a print is live only when
    it is younger than MARK_FRESH_S; an older one competes with the last seen
    mark and a REST quote, newest wins, flagged stale when old. After the
    close: exactly the original behaviour."""
    ltp = _ltp(symbol)
    mkt = _market_open()
    pts = _print_ts(symbol) if (ltp is not None and mkt) else None
    if ltp is not None and (not mkt or pts is None or now - pts <= MARK_FRESH_S):
        _seen_marks[symbol] = (ltp, now)
        _marks_dirty[symbol] = (ltp, now)
        return ltp, now, False
    if not mkt:
        m = _seen_marks.get(symbol) or _db_marks.get(symbol)
        if m:
            return float(m[0]), int(m[1]), True
        return None, None, False
    cands = [(ltp, int(pts))] if ltp is not None else []
    for src in (_seen_marks, _db_marks):
        m = src.get(symbol)
        if m:
            cands.append((float(m[0]), int(m[1])))
    if not cands:
        return None, None, False
    px, ts = max(cands, key=lambda c: c[1])
    return px, ts, now - ts > MARK_FRESH_S


def _stop_for(sid: str, book: str) -> Optional[float]:
    """Rupee stop for the row, NEGATIVE (a level the MTM falls to). Only
    where the strategy exposes one; None otherwise (shown as —)."""
    if sid not in ("TSG_V1", "TSG_V2"):
        return None
    try:
        from app.engine.tsg import tsg_runtime as _tr   # ── TSG_V2_20261216 ──
        gm = _tr.get_tsg_manager() if sid == "TSG_V1" else _tr.get_tsg2_manager()
        snap = gm.snapshot() if gm is not None else None
        if snap and snap.get("mtm_sl"):
            return -abs(float(snap["mtm_sl"]))          # the day's EFFECTIVE level (LD5a)
    except Exception:
        pass
    try:
        from app.config.strategy_loader import load_strategy_config
        v = (load_strategy_config(sid) or {}).get("mtm_sl")
        return -abs(float(v)) if v else None
    except Exception:
        return None


def _market_open() -> bool:
    try:
        from app.utils.market_hours import is_market_open
        return bool(is_market_open())
    except Exception:
        return False


# ─────────────────────────────── legs ────────────────────────────────────

def _legs_for(sid: str, warns: list) -> List[dict]:
    legs = _cr._legs(sid, warns)                         # paper_trades + trades (+ V3/V5 mappers)
    # ── FLEET_V3V5_OPEN_20260929 ── closed_recent only ever needed CLOSED rows
    # from the SCALP_V3 / V5 paper mappers, so an OPEN V3/V5 paper trade was
    # invisible here (Scalp V3 "idle" while in a hedge trade, 29 Sep). Add the
    # mappers' OPEN rows through the same mapper. V3 rows are the bought hedge
    # (LONG); V5 carries `side`.
    if sid in ("SCALP_V3", "SCALP_V5"):
        try:
            from app.api import paper_trades_routes as _p
            load = _p._load_scalp_v3_paper if sid == "SCALP_V3" else _p._load_scalpv5_paper
            with sqlite3.connect(_db_path(), timeout=30) as conn:
                conn.row_factory = sqlite3.Row
                _open, _closed = load(conn)
            for d in _open or []:
                d = dict(d)
                side = str(d.get("trade_direction") or d.get("side") or d.get("hedge_side") or "LONG").upper()
                d["trade_direction"] = "SHORT" if side in ("SHORT", "SELL") else "LONG"
                d["pnl_value"] = d["total_charges"] = d["net_pnl"] = None
                legs.append(_cr._norm(d, book="PAPER", rid=d.get("paper_trade_id"), open_=True))
        except Exception as e:
            warns.append(f"{sid} open mapper: {e!r}")
    tbl = PRIVATE_TABLES.get(sid)
    if not tbl:
        return legs
    try:
        from app.api.paper_trades_routes import _load_tma_paper
        with sqlite3.connect(_db_path(), timeout=30) as conn:
            conn.row_factory = sqlite3.Row
            o, c = _load_tma_paper(conn, table=tbl, strategy_name=sid)
        for d in list(o or []) + list(c or []):
            d = dict(d)
            legs.append(_cr._norm(d, book="PAPER", rid=d.get("paper_trade_id"),
                                  open_=d.get("state") == "OPEN"))
    except Exception as e:
        warns.append(f"{sid} paper mapper: {e!r}")
    try:
        from app.api.trade_history_routes import _query_tma_live
        for d in _query_tma_live(None, None, table=tbl, strategy_id=sid) or []:
            d = dict(d)
            d["pnl_value"] = None                       # mapper's pnl_value is NET — let _norm derive gross
            d["total_charges"] = d["net_pnl"] = None
            legs.append(_cr._norm(d, book="LIVE", rid=d.get("trade_id"),
                                  open_=d.get("state") == "OPEN"))
    except Exception as e:
        warns.append(f"{sid} live mapper: {e!r}")
    return legs


def _positions(sid: str, legs: List[dict]) -> int:
    if not legs:
        return 0
    if sid in BASKET_STRATEGIES:
        return len(_cr._baskets(legs))
    return len(legs)


def _row(sid: str, book: str, mode: str, legs: List[dict], now: int, day0: int) -> dict:
    open_ = [l for l in legs if l["open"]]
    closed = [l for l in legs if not l["open"]]
    unreal = 0.0
    missing = 0
    stale = 0
    mark_asof = None
    for l in open_:
        ltp, mts, is_stale = _mark(l["symbol"], now)   # ── FLEET_MARKS_20260928 ──
        if ltp is None or l["entry"] is None:
            missing += 1
            continue
        if is_stale:
            stale += 1
            mark_asof = mts if mark_asof is None else min(mark_asof, mts)
        d = (float(l["entry"]) - ltp) if l["short"] else (ltp - float(l["entry"]))
        unreal += d * int(l["qty"] or 0)
    realised = sum(l["gross"] for l in closed)
    charges = sum(l["charges"] for l in closed)
    approx = missing > 0 or any(l["approx"] for l in closed)
    ev = None
    for l in legs:
        if l["exit_ts"] and (ev is None or l["exit_ts"] >= ev["ts"]):
            ev = {"ts": int(l["exit_ts"]), "kind": "exit", "symbol": l["symbol"], "reason": l["reason"] or "—", "legs": 1}
        if l["entry_ts"] and (ev is None or l["entry_ts"] > ev["ts"]):
            ev = {"ts": int(l["entry_ts"]), "kind": "entry", "symbol": l["symbol"], "reason": None, "legs": 1}
    if ev is not None and sid in BASKET_STRATEGIES:
        ev["legs"] = sum(1 for l in legs if abs(int(l["entry_ts" if ev["kind"] == "entry" else "exit_ts"] or 0) - ev["ts"]) <= _cr.BASKET_WINDOW_S)
    return {
        "id": sid, "book": book, "key": f"{sid}:{book}", "mode": mode,
        "state": "OPEN" if open_ else ("CLOSED" if closed else "IDLE"),
        "open_legs": len(open_), "closed_trades": _positions(sid, closed),
        "carried": any(int(l["entry_ts"] or 0) < day0 for l in open_),
        "realised": round(realised, 2), "unrealised": round(unreal, 2),
        "gross": round(realised + unreal, 2), "charges": round(charges, 2),
        "net": round(realised + unreal - charges, 2),
        "ltp_missing": missing, "approx": approx,
        "marks_stale": stale, "mark_asof": mark_asof,   # ── FLEET_MARKS_20260928 ──
        "stop": _stop_for(sid, book) if open_ else None,
        "first_entry_ts": min((int(l["entry_ts"]) for l in legs if l["entry_ts"]), default=None),
        "last_event": ev,
    }


def _with_periods(row: dict, legs: List[dict], day0: int) -> dict:
    """── FLEET_KPIS_PERIOD_20260928 ── attach week/month net realised for the
    row's book from ALL its recent legs (not just today's)."""
    mine = [l for l in legs if l["book"] == row["book"]]
    row["week"] = _period(mine, _week_from(day0))
    row["month"] = _period(mine, _month_from(day0))
    return row


# ── UNLISTED_LIVE_PNL_20261124 ── DEF-101: money a strategy already made or
# lost LIVE still counts in the LIVE book's week / month figures after the
# licence stops listing it (Dhivakar, 24 Nov: TSG_V1's 17 Nov live trade,
# −₹3,867.15 net, was missing from "This month · Live"). The licence decides
# what may RUN, not what was booked. Such a strategy gets one LIVE row that is
# always IDLE and flagged "unlisted": never a tile, an idle entry, a sample or
# a path, only part of _totals' week/month sums. Its paper legs stay out (no
# money, and it cannot run). Only strategies with a live leg closed in the
# month window get a row.
def _unlisted_rows(sids: List[str], now: int, day0: int, warns: list) -> List[dict]:
    out: List[dict] = []
    since = min(_month_from(day0), _week_from(day0))   # ── UI_CHECK_20261228 ── a week can begin in the month before
    for sid in sids:
        try:
            live = [l for l in _legs_for(sid, warns) if l["book"] == "LIVE"]
            if not any(not l["open"] and l["exit_ts"] and int(l["exit_ts"]) >= since for l in live):
                continue
            r = _with_periods(_row(sid, "LIVE", "OFF", [], now, day0), live, day0)
            r["unlisted"] = True
            out.append(r)
        except Exception as e:                           # never blanks the fleet
            warns.append(f"{sid} (unlisted): {e!r}")
    return out


def _compute(now: int, warns: list) -> List[dict]:
    day0 = _cr._day_start(now)
    rows: List[dict] = []
    _load_db_marks()   # ── FLEET_MARKS_20260928 ──
    # ── FLEET_MARKS_REST_20260928 ── read every strategy's legs first, price
    # the never-marked open symbols in one REST call, then build the rows.
    read: List[tuple] = []
    unlisted: List[str] = []                             # ── UNLISTED_LIVE_PNL_20261124 ──
    for sid in FLEET_IDS:
        if not _allowed(sid):
            unlisted.append(sid)
            continue
        try:
            read.append((sid, _legs_for(sid, warns), None))
        except Exception as e:
            read.append((sid, None, e))
    try:
        _rest_fill([l for _, legs, err in read if legs for l in legs], now)
    except Exception as e:
        warns.append(f"marks rest: {e!r}")
    for sid, legs, err in read:
        try:
            if err is not None:
                raise err
            mode = _mode(sid)
            for book in BOOKS:
                mine = [l for l in legs if l["book"] == book and
                        (l["open"] or (l["exit_ts"] and int(l["exit_ts"]) >= day0))]
                rows.append(_with_periods(_row(sid, book, mode, mine, now, day0), legs, day0))   # ── FLEET_KPIS_PERIOD_20260928 ──
        except Exception as e:                           # one bad strategy never blanks the fleet
            warns.append(f"{sid}: {e!r}")
            for book in BOOKS:
                rows.append({"id": sid, "book": book, "key": f"{sid}:{book}", "mode": "OFF",
                             "state": "IDLE", "open_legs": 0, "closed_trades": 0, "carried": False,
                             "realised": 0.0, "unrealised": 0.0, "gross": 0.0, "charges": 0.0,
                             "net": 0.0, "ltp_missing": 0, "approx": True, "stop": None,
                             "first_entry_ts": None, "last_event": None, "error": True,
                             "marks_stale": 0, "mark_asof": None,
                             "week": {"net": 0.0, "trades": 0, "approx": True},
                             "month": {"net": 0.0, "trades": 0, "approx": True}})
    rows.extend(_unlisted_rows(unlisted, now, day0, warns))   # ── UNLISTED_LIVE_PNL_20261124 ──
    _persist_marks(now)   # ── FLEET_MARKS_20260928 ── throttled
    return rows


# ─────────────────────────────── samples ─────────────────────────────────

def _ensure_table(conn) -> None:
    conn.execute(
        "CREATE TABLE IF NOT EXISTS fleet_mtm_samples ("
        " day TEXT NOT NULL, key TEXT NOT NULL, minute INTEGER NOT NULL, mtm REAL NOT NULL,"
        " PRIMARY KEY (day, key, minute))")


def _write_samples(now: int, values: Dict[str, float]) -> int:
    day, minute = _day_key(now), _now_min(now)
    with sqlite3.connect(_db_path(), timeout=30) as conn:
        _ensure_table(conn)
        conn.executemany(
            "INSERT OR REPLACE INTO fleet_mtm_samples (day, key, minute, mtm) VALUES (?,?,?,?)",
            [(day, k, minute, float(v)) for k, v in values.items()])
        conn.execute("DELETE FROM fleet_mtm_samples WHERE day < ?",
                     (_day_key(now - KEEP_DAYS * 86400),))
        conn.commit()
    _last_sampled[0] = (day, minute)
    return len(values)


def _read_paths(now: int) -> Dict[str, List[list]]:
    out: Dict[str, List[list]] = {}
    try:
        with sqlite3.connect(_db_path(), timeout=30) as conn:
            _ensure_table(conn)
            for k, m, v in conn.execute(
                    "SELECT key, minute, mtm FROM fleet_mtm_samples WHERE day=? ORDER BY minute",
                    (_day_key(now),)):
                out.setdefault(k, []).append([int(m), round(float(v), 2)])
    except Exception:
        pass
    return out


def _sample_values(rows: List[dict]) -> Dict[str, float]:
    # ── FLEET_CHART_V2_20260928 ── rows only. The per-book total is no longer
    # sampled on its own: a strategy that failed to read for one minute used to
    # drop out of the stored total (a spike the row lines never showed). The
    # total is now derived at read time from the row paths (_book_paths), so
    # it is the sum of the drawn lines by construction.
    return {r["key"]: r["gross"] for r in rows if r["state"] != "IDLE" and not r.get("error")}


def _book_paths(paths: Dict[str, List[list]], rows: List[dict]) -> Dict[str, List[list]]:
    """── FLEET_CHART_V2_20260928 ── per-book total path = Σ rows, forward-filled:
    at each minute any row has a sample, every row contributes its latest
    sample at or before that minute (0 before its first)."""
    out: Dict[str, List[list]] = {}
    for book in BOOKS:
        keys = [r["key"] for r in rows if r["book"] == book and r["state"] != "IDLE"]
        minutes = sorted({m for k in keys for m, _ in paths.get(k, [])})
        idx = {k: 0 for k in keys}
        last: Dict[str, Optional[float]] = {k: None for k in keys}
        series: List[list] = []
        for m in minutes:
            total = 0.0
            for k in keys:
                p = paths.get(k, [])
                i = idx[k]
                while i < len(p) and p[i][0] <= m:
                    last[k] = p[i][1]
                    i += 1
                idx[k] = i
                if last[k] is not None:
                    total += last[k]
            series.append([m, round(total, 2)])
        out[book] = series
    return out


def sample_now(now: Optional[int] = None, force: bool = False) -> dict:
    """Record this minute's MTM for every active row + the per-book fleet
    totals. Gated on the NFO session unless force=True. Never raises."""
    now = int(now or time.time())
    try:
        if not force and not _market_open():
            return {"sampled": False, "reason": "market closed"}
        warns: list = []
        rows = _compute(now, warns)
        n = _write_samples(now, _sample_values(rows))
        return {"sampled": True, "keys": n, "minute": _now_min(now), "warnings": warns}
    except Exception as e:
        return {"sampled": False, "reason": repr(e)}


def fleet_mtm_sample_job() -> None:
    """APScheduler entry point (cron, every minute 09:00–15:59 Mon–Fri IST;
    the session gate lives in sample_now). Never raises."""
    try:   # ── INDEX_PATH_20261117 ── the index line's own minute samples (never raises)
        from app.api import index_path as _ip
        _ip.sample()
    except Exception:
        pass
    try:
        r = sample_now()
        if not r.get("sampled") and r.get("reason") not in (None, "market closed"):
            write_audit_log(f"[FLEET][MTM_SAMPLER][WARN] {r.get('reason')}")
    except Exception as e:
        try:
            write_audit_log(f"[FLEET][MTM_SAMPLER][ERR] {e!r}")
        except Exception:
            pass
    try:   # ── ACCOUNT_GUARD_20261224 ── (TD-338) the account loss limit, on the prices just read (returns at once when none is set)
        from app.risk import account_guard as _ag
        _ag.evaluate()
    except Exception as e:
        write_audit_log(f"[ACCOUNT_GUARD] not checked: {e!r}")


# ─────────────────────────────── route ───────────────────────────────────

def _event_text(sid: str, ev: Optional[dict], admin: bool) -> Optional[dict]:
    if not ev:
        return None
    reason = ev.get("reason")
    if reason is not None and not admin:
        reason = "CLOSED"
    at = _hhmm(ev["ts"])
    sym = _cr._short(ev.get("symbol") or "")
    if ev["kind"] == "entry":
        text = f"Entered {ev['legs']} legs at {at}" if ev.get("legs", 1) > 1 else f"Entered {sym} at {at}"
    else:
        text = f"Exited {ev['legs']} legs {reason} at {at}" if ev.get("legs", 1) > 1 else f"Exited {sym} {reason} at {at}"
    return {"ts": ev["ts"], "kind": ev["kind"], "reason": reason, "text": text}


def _totals(rows: List[dict], paths: Dict[str, List[list]], day0: int = 0, book_paths: Optional[Dict[str, List[list]]] = None) -> Dict[str, dict]:   # ── FLEET_KPIS_PERIOD_20260928 ── day0 ── FLEET_CHART_V2_20260928 ── book_paths
    out = {}
    if book_paths is None:
        book_paths = _book_paths(paths, rows)
    for book in BOOKS:
        mine = [r for r in rows if r["book"] == book and r["state"] != "IDLE"]
        fp = book_paths.get(book, [])
        gross = round(sum(r["gross"] for r in mine), 2)
        peak_pt = max(fp, key=lambda p: p[1]) if fp else None
        peak = max(gross, peak_pt[1]) if peak_pt else gross
        out[book] = {
            "gross": gross,
            "realised": round(sum(r["realised"] for r in mine), 2),
            "unrealised": round(sum(r["unrealised"] for r in mine), 2),
            "charges": round(sum(r["charges"] for r in mine), 2),
            "net": round(sum(r["net"] for r in mine), 2),
            "peak": round(peak, 2),
            "peak_min": (peak_pt[0] if peak_pt and peak_pt[1] >= gross else None),
            "risk_to_stops": round(sum(r["gross"] - r["stop"] for r in mine if r["stop"] is not None), 2),
            "stops_known": sum(1 for r in mine if r["stop"] is not None),
            "open_legs": sum(r["open_legs"] for r in mine),
            "closed_trades": sum(r["closed_trades"] for r in mine),
            "rows": len(mine),
            "approx": any(r["approx"] for r in mine),
            # ── FLEET_MARKS_20260928 ── legs valued at their last seen mark, oldest such mark
            "marks_stale": sum(r.get("marks_stale", 0) for r in mine),
            "mark_asof": min((r["mark_asof"] for r in mine if r.get("mark_asof")), default=None),
            # ── FLEET_KPIS_PERIOD_20260928 ── over EVERY row of the book, idle-today included
            "week_net": round(sum(r["week"]["net"] for r in rows if r["book"] == book), 2),
            "week_trades": sum(r["week"]["trades"] for r in rows if r["book"] == book),
            "week_approx": any(r["week"]["approx"] for r in rows if r["book"] == book),
            "week_from": _day_key(_week_from(day0)),
            "month_net": round(sum(r["month"]["net"] for r in rows if r["book"] == book), 2),
            "month_trades": sum(r["month"]["trades"] for r in rows if r["book"] == book),
            "month_approx": any(r["month"]["approx"] for r in rows if r["book"] == book),
            "month_from": _day_key(_month_from(day0)),
        }
    return out


@router.get("/api/fleet/today")
def fleet_today_answer():
    """── UI_SAY_IT_20261225 ── (TD-356) the page's answer. A licence that is not the admin's gets no stop (a strategy's rule) and
    no error text of a strategy. The Fleet Monitor (monitor/snapshot.py) and /api/strategies/visibility call get_fleet_today()
    itself and still see everything."""
    out = get_fleet_today()
    if _cr._is_admin():
        return out
    out = {k: v for k, v in out.items() if k != "warnings"}
    out["strategies"] = [dict(r, stop=None) for r in out["strategies"]]
    out["totals"] = {b: {k: v for k, v in t.items() if k not in ("risk_to_stops", "stops_known")} for b, t in out["totals"].items()}
    if out.get("error"):
        out["error"] = "The figures could not be read just now."
    return out


def get_fleet_today():
    now = int(time.time())
    out = {"ok": True, "server_ts": now, "day": _day_key(now),
           "session": {"open_min": SESSION_OPEN_MIN, "close_min": SESSION_CLOSE_MIN,
                       "now_min": _now_min(now), "market_open": False},
           "strategies": [], "idle": [], "totals": {}, "paths": {}, "fleet": 0, "active": 0}
    try:
        day0 = _cr._day_start(now)
        with _lock:
            hit = CACHE
            if hit and now - hit["ts"] < CACHE_TTL_S and hit["day0"] == day0:
                rows, warns = hit["rows"], hit["warns"]
            else:
                warns = []
                rows = _compute(now, warns)
                CACHE.clear()
                CACHE.update({"ts": now, "day0": day0, "rows": rows, "warns": warns})
            market_open = _market_open()
            out["session"]["market_open"] = market_open
            stamp = (_day_key(now), _now_min(now))
            if market_open and _last_sampled[0] != stamp:      # self-sample: no gap while the page is open
                try:
                    _write_samples(now, _sample_values(rows))
                except Exception as e:
                    warns = warns + [f"sample: {e!r}"]
        paths = _read_paths(now)
        admin = _cr._is_admin()
        active_ids = set()
        for r in rows:
            if r["state"] == "IDLE":
                continue
            active_ids.add(r["id"])
            path = paths.get(r["key"], [])
            peak = max([p[1] for p in path] + [r["gross"]])
            trough = min([p[1] for p in path] + [r["gross"]])
            out["strategies"].append({
                **{k: v for k, v in r.items() if k != "last_event"},
                "last_event": _event_text(r["id"], r.get("last_event"), admin),
                "peak": round(peak, 2), "trough": round(trough, 2), "path": path,
            })
        seen = set()
        for r in rows:
            if r["id"] in active_ids or r["id"] in seen or r.get("unlisted"):   # ── UNLISTED_LIVE_PNL_20261124 ── not in the fleet
                continue
            seen.add(r["id"])
            out["idle"].append({"id": r["id"], "mode": r["mode"]})
        out["fleet"] = len(active_ids) + len(seen)
        out["active"] = len(active_ids)
        book_paths = _book_paths(paths, rows)   # ── FLEET_CHART_V2_20260928 ── totals derived from the row paths
        out["totals"] = _totals(rows, paths, day0, book_paths)
        out["paths"] = book_paths
        if warns:
            out["warnings"] = warns
            key = str(sorted(set(w.split(":")[0] for w in warns)))
            if key not in _warned:                          # once per process, not per poll
                _warned.add(key)
                write_audit_log(f"[API][FLEET_TODAY][WARN] {warns}")
    except Exception as e:
        out["ok"] = False
        out["error"] = repr(e)
    try:   # ── STILL_WORKING_20261224 ── (TD-343) one sentence when a strategy has stopped checking the market, else null
        from app.services.still_working import headline
        out["trouble"] = headline()
    except Exception:
        out["trouble"] = None
    return out


# ── INDEX_PATH_20261117 ── today's NIFTY / BANKNIFTY line for the Dashboard's MTM chart
# (option C): {ok, day, now_min, indices: {NIFTY|BANKNIFTY: {ltp, prev_close, path:[[min, price]],
# source, note}}}. Kite 1-minute history at most once a minute per index + the app's own live
# samples; see app/api/index_path.py. Same licence wall as /api/fleet/today (none: index data).
@router.get("/api/fleet/indices")
def fleet_indices():
    from app.api import index_path as _ip
    try:
        return _ip.build()
    except Exception as e:
        write_audit_log(f"[API][FLEET_INDICES][ERR] {e!r}")
        return {"ok": False, "error": repr(e), "indices": {}}


# ── READY_PANEL_20261118 ── "Ready for the open" on the Dashboard: market feed state and the
# stops kept at the broker for live carried legs (read-only; see app/api/fleet_ready.py)
@router.get("/api/fleet/ready")
def get_fleet_ready():
    try:
        from app.api.fleet_ready import ready_payload
        return ready_payload()
    except Exception as e:
        return {"ok": False, "error": repr(e), "feed": {"state": "unknown"}, "carried_stops": []}
