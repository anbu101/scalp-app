# backend/app/recorder/rec_capture_import.py
#
# ── CAPTURE_IMPORT_20261212 ── (TD-197) fill the Sep–Oct 2026 option gap from
# the strategies' own 1-minute chain captures.
#
# WHY: backtest.db's Dhan chain ends 31 Aug 2026 and the recorder's first
# clean day is 28 Oct, so recorded-data backtests had no options for
# Sep–Oct. Dhan needs a paid data plan. But Timberwolf / Tomahawk wrote every
# closed minute of the front-week chain they watched to
#   ~/.scalp-app/tma2_capture/YYYY-MM-DD.jsonl  (and tma_capture/)
# one line {sym, ts, open, high, low, close} per contract per minute, built
# from Kite live ticks: ~122 contracts a day (ATM ±30 strikes, CE + PE).
# Measured 12 Dec 2026 on Anbu's data: ts = minute start (0 shift against
# backtest.db spot, mean |Δclose| 0.3 pts); option closes against the
# recorder's Kite historical candles on shared days: mean |Δ| ₹0.05–0.14,
# 71–87 % identical, highs / lows equal on average.
#
# WRITES: ONLY the recorder (rec_db.connect(), ~/.scalp-app/backtest/recorder/
# NIFTY.db) — backtest.db is attached read-only for the checks and never
# written (decided 2026-10-29: the Dhan corpus stays untouched).
#   * a day the recorder graded 'clean' is skipped whole (Kite historical wins)
#   * a day backtest.db holds option rows for (the Dhan era) is skipped whole
#   * a contract-day the recorder already holds is never touched
#   * only 09:15–15:29 minute bars with sane OHLC; volume / OI are 0
#   * token, expiry and strike come from the dated instrument snapshot
#     (state/instruments_history/NFO_<day>.csv, looking back SNAPSHOT_LOOKBACK
#     days); a contract found in none is skipped and counted, never invented
#   * every imported contract-day is logged in capture_import, and the day's
#     previous day_status in capture_import_days, so remove() undoes it exactly
#
# GRADE (day_status, read by recorded-data backtests: only 'clean' days are
# used): 'clean' when
#   * the day has ≥ EXPECTED_BARS spot bars (backtest.db ∪ recorder),
#   * the front-week chain is there: rec_pull's CHAIN rule (≥ 80 % of the
#     strikes ATM ±5 around the 09:15 spot, CE and PE alike), and
#   * that core chain is present in ≥ MIN_MINUTES of the 375 minutes (a minute
#     counts when ≥ 80 % of the core contracts have a bar in it);
# otherwise 'partial', with notes naming what is missing (gaps by time).
# Captures hold the front week only: next-week and monthly contracts are not
# there, and the notes say so.
#
#   cd backend && PYTHONPATH=$PWD python3 -m app.recorder.rec_capture_import --dry-run
#   … --from 2026-09-01 --to 2026-10-31      import (default: cutover → yesterday)
#   … --remove                               delete every imported row, restore day_status

from __future__ import annotations

import csv
import json
import math
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from app.recorder import rec_db as RD
from app.recorder import rec_pull as RP

FENCE = "CAPTURE_IMPORT_20261212"
CAPTURE_DIRS = ("tma2_capture", "tma_capture")   # earlier wins on a shared contract-minute
SNAPSHOT_LOOKBACK = 10
EXPECTED_BARS = RP.EXPECTED_BARS                  # 375
MIN_MINUTES = 370                                 # = rec_seam.MIN_COMMON
MINUTE_CORE_SHARE = 0.8
FIRST_TS_MIN = RP.OPEN_MIN                        # 09:15
LAST_TS_MIN = RP.CLOSE_MIN - 1                    # 15:29
SOURCE_NOTE = "imported from strategy captures (CAPTURE_IMPORT_20261212)"

_LOG_SQL = """
CREATE TABLE IF NOT EXISTS capture_import (
    day              TEXT    NOT NULL,
    tradingsymbol    TEXT    NOT NULL,
    instrument_token INTEGER NOT NULL,
    rows             INTEGER NOT NULL,
    first_ts         INTEGER NOT NULL,
    last_ts          INTEGER NOT NULL,
    source           TEXT    NOT NULL,
    imported_at      INTEGER NOT NULL,
    PRIMARY KEY (day, tradingsymbol)
);
CREATE TABLE IF NOT EXISTS capture_import_days (
    day          TEXT PRIMARY KEY,
    prev_status  TEXT,                 -- JSON of the day_status row before the import; NULL = there was none
    quality      TEXT NOT NULL,
    imported_at  INTEGER NOT NULL
);
"""
_STATUS_KEYS = ("day", "band_n", "pulled_n", "lost_n", "error_n", "bars", "spot_bars", "completeness", "quality",
                "last_pull_at", "final_at", "attempts", "notes")


# ─────────────────────────────────────────────────────────────────────
# reading captures
# ─────────────────────────────────────────────────────────────────────
def _home() -> Path:
    return Path(str(RD.app_home()))


def capture_days(home: Optional[Path] = None) -> List[date]:
    home = home or _home()
    out = set()
    for d in CAPTURE_DIRS:
        for p in (home / d).glob("20??-??-??.jsonl"):
            try:
                out.add(date.fromisoformat(p.stem))
            except ValueError:
                pass
    return sorted(out)


def _sane(o, h, lo, c) -> bool:
    try:
        vals = [float(x) for x in (o, h, lo, c)]
    except (TypeError, ValueError):
        return False
    if not all(math.isfinite(v) and v > 0 for v in vals):
        return False
    o, h, lo, c = vals
    return h >= max(o, c) and lo <= min(o, c)


def read_day(d: date, home: Optional[Path] = None) -> Tuple[Dict[str, Dict[int, tuple]], dict]:
    """{tradingsymbol: {ts: (o, h, l, c)}} of option bars inside 09:15–15:29
    from every capture dir (the first dir in CAPTURE_DIRS wins a shared
    minute), and counts of what was dropped. SPOT lines are not imported."""
    home = home or _home()
    ds = RP.day_start(d)
    lo_ts, hi_ts = ds + FIRST_TS_MIN * 60, ds + LAST_TS_MIN * 60
    bars: Dict[str, Dict[int, tuple]] = {}
    drop = {"bad_line": 0, "outside_session": 0, "not_minute": 0, "bad_ohlc": 0, "files": 0}
    for sub in CAPTURE_DIRS:
        p = home / sub / f"{d.isoformat()}.jsonl"
        if not p.exists():
            continue
        drop["files"] += 1
        with open(p, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                try:
                    r = json.loads(line)
                    sym, ts = str(r["sym"]), int(r["ts"])
                except Exception:
                    drop["bad_line"] += 1
                    continue
                if sym == "SPOT" or not sym.startswith(RD.UNDERLYING) or sym[-2:] not in ("CE", "PE"):
                    continue
                if ts % 60:
                    drop["not_minute"] += 1
                    continue
                if ts < lo_ts or ts > hi_ts:
                    drop["outside_session"] += 1
                    continue
                o, h, lo, c = r.get("open"), r.get("high"), r.get("low"), r.get("close")
                if not _sane(o, h, lo, c):
                    drop["bad_ohlc"] += 1
                    continue
                bars.setdefault(sym, {}).setdefault(ts, (float(o), float(h), float(lo), float(c)))
    return bars, drop


# ─────────────────────────────────────────────────────────────────────
# instrument snapshots (csv, no pandas)
# ─────────────────────────────────────────────────────────────────────
_SNAP_CACHE: Dict[str, Dict[str, dict]] = {}


def _snapshot(path: Path) -> Dict[str, dict]:
    key = str(path)
    if key in _SNAP_CACHE:
        return _SNAP_CACHE[key]
    out: Dict[str, dict] = {}
    try:
        with open(path, newline="", encoding="utf-8") as fh:
            for r in csv.DictReader(fh):
                try:
                    if str(r.get("name") or "").upper() != RD.UNDERLYING:
                        continue
                    if r.get("instrument_type") not in ("CE", "PE"):
                        continue
                    if not str(r.get("segment") or "NFO-OPT").startswith("NFO"):
                        continue
                    exp = str(r.get("expiry") or "")[:10]
                    date.fromisoformat(exp)
                    out[str(r["tradingsymbol"])] = {"token": int(r["instrument_token"]),
                                                    "instrument_type": r["instrument_type"],
                                                    "strike": float(r.get("strike") or 0.0), "expiry": exp}
                except Exception:
                    continue
    except OSError:
        pass
    _SNAP_CACHE[key] = out
    return out


def resolve(sym: str, d: date) -> Optional[dict]:
    """The contract as day d's snapshot (or the nearest earlier one) lists it;
    None when no snapshot within SNAPSHOT_LOOKBACK days has it alive on d."""
    sdir = RP._snapshot_dir()
    for back in range(SNAPSHOT_LOOKBACK + 1):
        p = sdir / f"NFO_{(d - timedelta(days=back)).isoformat()}.csv"
        if not p.exists():
            continue
        r = _snapshot(p).get(sym)
        if r and r["expiry"] >= d.isoformat():
            return r
    return None


# ─────────────────────────────────────────────────────────────────────
# grading
# ─────────────────────────────────────────────────────────────────────
def _hm(ts: int) -> str:
    return datetime.fromtimestamp(ts, RD.IST).strftime("%H:%M")


def grade(conn, d: date) -> Tuple[str, List[str], dict]:
    """(quality, notes, numbers) for day d on an open_fill connection
    (recorder = main, backtest.db = bt, temp view = the union)."""
    ds = RP.day_start(d)
    first, last = ds + FIRST_TS_MIN * 60, ds + LAST_TS_MIN * 60
    spot = conn.execute("SELECT ts, open FROM backtest_candles_1m WHERE underlying=? AND instrument_type='SPOT' "
                        "AND ts>=? AND ts<=? ORDER BY ts", (RD.UNDERLYING, first, last)).fetchall()
    spot_bars = len({int(r[0]) for r in spot})
    notes: List[str] = []
    nums = {"spot_bars": spot_bars, "core": 0, "covered_minutes": 0}
    if not spot:
        return "partial", ["no NIFTY spot bars for this day"], nums
    try:
        from app.backtest.engine.expiry_calendar import expected_expiry_for_day
        exp = expected_expiry_for_day(d).isoformat()
    except Exception as e:
        return "partial", [f"expiry calendar unavailable: {type(e).__name__}"], nums
    atm = round(float(spot[0][1]) / RP.STRIKE_STEP) * RP.STRIKE_STEP
    lo, hi = atm - RP.CHAIN_STEPS * RP.STRIKE_STEP, atm + RP.CHAIN_STEPS * RP.STRIKE_STEP
    want = 2 * RP.CHAIN_STEPS + 1
    core = conn.execute("SELECT DISTINCT tradingsymbol, instrument_type, strike FROM main.backtest_candles_1m "
                        "WHERE underlying=? AND expiry=? AND ts>=? AND ts<=? AND strike BETWEEN ? AND ? "
                        "AND instrument_type IN ('CE','PE')", (RD.UNDERLYING, exp, first, last, lo, hi)).fetchall()
    ce = len({r[2] for r in core if r[1] == "CE"})
    pe = len({r[2] for r in core if r[1] == "PE"})
    nums["core"] = len(core)
    quality = "clean"
    if spot_bars < EXPECTED_BARS:
        quality = "partial"
        notes.append(f"only {spot_bars} of {EXPECTED_BARS} NIFTY spot bars")
    if min(ce, pe) < RP.CHAIN_MIN_SHARE * want:
        quality = "partial"
        notes.append(f"week expiry {exp}: only {ce} CE / {pe} PE of the {want} strikes {lo:.0f}–{hi:.0f} "
                     f"(09:15 ATM ±{RP.CHAIN_STEPS}) recorded — chain incomplete")
    if core:
        syms = [r[0] for r in core]
        qs = ",".join("?" * len(syms))
        per_min: Dict[int, int] = {}
        for (ts,) in conn.execute(f"SELECT ts FROM main.backtest_candles_1m WHERE tradingsymbol IN ({qs}) "
                                  "AND ts>=? AND ts<=?", (*syms, first, last)):
            per_min[int(ts)] = per_min.get(int(ts), 0) + 1
        need = MINUTE_CORE_SHARE * len(syms)
        covered = [t for t in range(first, last + 60, 60) if per_min.get(t, 0) >= need]
        nums["covered_minutes"] = len(covered)
        if len(covered) < MIN_MINUTES:
            quality = "partial"
            have = set(covered)
            gaps, start = [], None
            for t in range(first, last + 120, 60):
                if t <= last and t not in have:
                    start = t if start is None else start
                elif start is not None:
                    gaps.append(f"{_hm(start)} ({(t - start) // 60} min)")
                    start = None
            notes.append(f"the chain is there in {len(covered)} of {EXPECTED_BARS} minutes — missing from "
                         + ", ".join(gaps[:8]) + (" …" if len(gaps) > 8 else ""))
    return quality, notes, nums


# ─────────────────────────────────────────────────────────────────────
# import / remove
# ─────────────────────────────────────────────────────────────────────
def _ensure_log(conn) -> None:
    conn.executescript(_LOG_SQL)


def _status_row(conn, d: date) -> Optional[dict]:
    r = conn.execute(f"SELECT {', '.join(_STATUS_KEYS)} FROM day_status WHERE day=?", (d.isoformat(),)).fetchone()
    return dict(zip(_STATUS_KEYS, r)) if r else None


def _corpus_has_options(conn, d: date) -> bool:
    if "bt" not in RD.attached(conn):
        return False
    ds = RP.day_start(d)
    return conn.execute("SELECT 1 FROM bt.backtest_candles_1m WHERE underlying=? AND instrument_type IN ('CE','PE') "
                        "AND ts>=? AND ts<? LIMIT 1", (RD.UNDERLYING, ds, ds + 86400)).fetchone() is not None


def _is_trading_day(d: date) -> bool:
    try:
        from app.utils.market_hours import is_trading_day
        return bool(is_trading_day(d))
    except Exception:
        return d.weekday() < 5


def import_day(conn, d: date, *, dry_run: bool = False, now: Optional[int] = None) -> dict:
    """Import day d's captures into the recorder (an open_fill connection)."""
    now = RP.now_ts() if now is None else int(now)
    out = {"day": d.isoformat(), "rows": 0, "contracts": 0}
    if d < RD.CUTOVER:
        return dict(out, skipped="before the cutover (backtest.db holds this era)")
    if not _is_trading_day(d):
        return dict(out, skipped="not a trading day")
    _ensure_log(conn)
    st = _status_row(conn, d)
    imported_before = conn.execute("SELECT quality FROM capture_import_days WHERE day=?",
                                   (d.isoformat(),)).fetchone()
    if st and st.get("quality") == "clean" and not imported_before:
        return dict(out, skipped="recorder has this day (clean)")
    if _corpus_has_options(conn, d):
        return dict(out, skipped="backtest.db holds option rows for this day")
    bars, drop = read_day(d)
    out["dropped"] = {k: v for k, v in drop.items() if v and k != "files"}
    if not bars:
        return dict(out, skipped="no capture for this day")
    ds = RP.day_start(d)
    have = {r[0] for r in conn.execute("SELECT DISTINCT tradingsymbol FROM main.backtest_candles_1m "   # indexed
                                       "WHERE underlying=? AND instrument_type IN ('CE','PE') AND ts>=? AND ts<?",
                                       (RD.UNDERLYING, ds, ds + 86400))}
    unknown, kept, rows = [], 0, []
    log = []
    for sym in sorted(bars):
        if sym in have:
            kept += 1
            continue
        inst = resolve(sym, d)
        if inst is None:
            unknown.append(sym)
            continue
        tss = sorted(bars[sym])
        for ts in tss:
            o, h, lo, c = bars[sym][ts]
            rows.append((inst["token"], ts, RD.UNDERLYING, sym, inst["instrument_type"], inst["strike"],
                         inst["expiry"], o, h, lo, c, 0, 0))
        log.append((d.isoformat(), sym, inst["token"], len(tss), tss[0], tss[-1], "capture", now))
    out.update(contracts=len(log), rows=len(rows), recorder_already=kept, unknown=len(unknown))
    if unknown:
        out["unknown_examples"] = unknown[:5]
    if dry_run:
        return out
    if not rows and not imported_before:
        return dict(out, skipped="nothing new (every captured contract is already in the recorder)")
    if conn.in_transaction:
        conn.commit()
    conn.execute("BEGIN IMMEDIATE")
    try:
        conn.executemany(f"INSERT OR IGNORE INTO main.backtest_candles_1m ({RD.COLS}) "
                         "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)", rows)
        conn.executemany("INSERT OR REPLACE INTO capture_import (day, tradingsymbol, instrument_token, rows, first_ts, "
                         "last_ts, source, imported_at) VALUES (?,?,?,?,?,?,?,?)", log)
        quality, gnotes, nums = grade(conn, d)
        n_imp, bars_imp = conn.execute("SELECT COUNT(*), COALESCE(SUM(MIN(rows, ?)), 0) FROM capture_import "
                                       "WHERE day=?", (EXPECTED_BARS, d.isoformat())).fetchone()
        exps = sorted({r[0] for r in conn.execute(
            "SELECT DISTINCT b.expiry FROM main.backtest_candles_1m b JOIN capture_import c "
            "ON c.day=? AND c.tradingsymbol=b.tradingsymbol AND b.ts BETWEEN c.first_ts AND c.last_ts",
            (d.isoformat(),))})
        notes = [f"{SOURCE_NOTE}: {n_imp} contracts, expiry {', '.join(exps)} only — next-week and monthly "
                 "contracts were not captured"] + gnotes
        if imported_before:
            prev_json = conn.execute("SELECT prev_status FROM capture_import_days WHERE day=?",
                                     (d.isoformat(),)).fetchone()[0]
            base = json.loads(prev_json) if prev_json else None
        else:
            base = st
            conn.execute("INSERT INTO capture_import_days (day, prev_status, quality, imported_at) VALUES (?,?,?,?)",
                         (d.isoformat(), json.dumps(st) if st else None, quality, now))
        completeness = round(bars_imp / (n_imp * EXPECTED_BARS), 4) if n_imp else None
        if base:                                       # the recorder's own row: keep its counters
            try:
                prev_notes = json.loads(base.get("notes") or "[]")
            except Exception:
                prev_notes = [str(base.get("notes"))]
            # the recorder's own chain note for the day is superseded by this grade
            prev_notes = [n for n in prev_notes if "chain incomplete" not in str(n)]
            conn.execute("UPDATE day_status SET quality=?, spot_bars=?, notes=? WHERE day=?",
                         (quality, nums["spot_bars"], json.dumps(sorted(set(prev_notes + notes)))[:2000],
                          d.isoformat()))
        elif imported_before:                          # a row this import made: re-grade, keep its timestamps
            conn.execute("UPDATE day_status SET band_n=?, pulled_n=?, bars=?, spot_bars=?, completeness=?, "
                         "quality=?, notes=? WHERE day=?",
                         (n_imp, n_imp, bars_imp, nums["spot_bars"], completeness, quality,
                          json.dumps(sorted(set(notes)))[:2000], d.isoformat()))
        else:
            conn.execute("INSERT INTO day_status (day, band_n, pulled_n, lost_n, error_n, bars, spot_bars, "
                         "completeness, quality, last_pull_at, final_at, attempts, notes) "
                         "VALUES (?,?,?,0,0,?,?,?,?,?,?,1,?)",
                         (d.isoformat(), n_imp, n_imp, bars_imp, nums["spot_bars"], completeness, quality, now, now,
                          json.dumps(sorted(set(notes)))[:2000]))
        conn.execute("UPDATE capture_import_days SET quality=? WHERE day=?", (quality, d.isoformat()))
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return dict(out, quality=quality, covered_minutes=nums["covered_minutes"], notes=gnotes)


def run(date_from: Optional[date] = None, date_to: Optional[date] = None, *, dry_run: bool = False,
        main_path=None) -> dict:
    main_path = main_path or RD.main_db_path()
    today = RP.ist_date(RP.now_ts())
    d0 = max(date_from or RD.CUTOVER, RD.CUTOVER)
    d1 = min(date_to or (today - timedelta(days=1)), today - timedelta(days=1))
    days = [d for d in capture_days() if d0 <= d <= d1]
    conn = RD.open_fill(main_path)
    try:
        _ensure_log(conn)
        res = [import_day(conn, d, dry_run=dry_run) for d in days]
        summary = {"from": d0.isoformat(), "to": d1.isoformat(), "dry_run": dry_run,
                   "days": len(res), "imported_days": sum(1 for r in res if r.get("quality")),
                   "clean": sum(1 for r in res if r.get("quality") == "clean"),
                   "partial": [r["day"] for r in res if r.get("quality") == "partial"],
                   "rows": sum(r.get("rows", 0) for r in res)}
        if not dry_run and summary["imported_days"]:
            RD.set_meta(conn, "capture_import", json.dumps(dict(summary, at=RP.now_ts())))
        return {"summary": summary, "days": res}
    finally:
        conn.close()


def remove(rec_path=None) -> dict:
    """Undo every import: delete the logged rows, restore each day's previous
    day_status (or delete the row the import created), clear the logs."""
    conn = RD.connect(rec_path)
    try:
        conn.isolation_level = None
        _ensure_log(conn)
        conn.execute("BEGIN IMMEDIATE")
        try:
            n = 0
            for day, sym, tok, first, last in conn.execute(
                    "SELECT day, tradingsymbol, instrument_token, first_ts, last_ts FROM capture_import").fetchall():
                n += conn.execute("DELETE FROM main.backtest_candles_1m WHERE instrument_token=? AND tradingsymbol=? "
                                  "AND ts BETWEEN ? AND ?", (tok, sym, first, last)).rowcount
            days = conn.execute("SELECT day, prev_status FROM capture_import_days").fetchall()
            for day, prev in days:
                if prev:
                    p = json.loads(prev)
                    cols = [k for k in _STATUS_KEYS if k != "day"]
                    conn.execute(f"UPDATE day_status SET {', '.join(c + '=?' for c in cols)} WHERE day=?",
                                 (*[p.get(c) for c in cols], day))
                else:
                    conn.execute("DELETE FROM day_status WHERE day=?", (day,))
            conn.execute("DELETE FROM capture_import")
            conn.execute("DELETE FROM capture_import_days")
            conn.execute("DELETE FROM meta WHERE key='capture_import'")
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise
        return {"ok": True, "rows_deleted": n, "days_restored": len(days)}
    finally:
        conn.close()


def _print(res: dict) -> None:
    for r in res["days"]:
        if r.get("skipped"):
            print(f"  {r['day']}  skip   {r['skipped']}")
            continue
        q = r.get("quality") or "dry-run"
        extra = f"  {r.get('covered_minutes', '')} min" if r.get("covered_minutes") is not None else ""
        print(f"  {r['day']}  {q:<7} {r['contracts']:>4} contracts {r['rows']:>7} rows"
              f"{extra}  {'; '.join(r.get('notes') or [])}"
              + (f"  ({r['unknown']} not in any snapshot)" if r.get("unknown") else ""))
    s = res["summary"]
    print(f"\n{s['days']} capture days {s['from']} → {s['to']}: {s['rows']} rows"
          + ("" if s["dry_run"] else f", {s['clean']} clean, partial: {', '.join(s['partial']) or 'none'}"))


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(description="Import strategy chain captures into the recorder (CAPTURE_IMPORT_20261212)")
    ap.add_argument("--from", dest="d0")
    ap.add_argument("--to", dest="d1")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--remove", action="store_true")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    if a.remove:
        print(json.dumps(remove()))
    else:
        out = run(date.fromisoformat(a.d0) if a.d0 else None, date.fromisoformat(a.d1) if a.d1 else None,
                  dry_run=a.dry_run)
        print(json.dumps(out, indent=1, default=str) if a.json else "", end="")
        if not a.json:
            _print(out)
