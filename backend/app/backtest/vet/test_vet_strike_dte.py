# backend/app/backtest/vet/test_vet_strike_dte.py
#
# ── VET_STRIKE_DTE_20261210 ── ATM offset by CALENDAR days to expiry on the
# VET_V1 backtest runner (TD-179), end-to-end on the synthetic corpus of
# test_vet_dte_lots (Jan–Mar 2024, real expiry calendar / symbols / clock).
#
#   TC-VET-0389  OFF ≡ ORIGINAL: no key (or {}) gives row-for-row the trades of the
#                runner before this change (its .bak, when present) and adds no
#                config / diag keys
#   TC-VET-0390  a map that gives every day the plain offset changes nothing but diag
#   TC-VET-0391  {"0+": -3} ≡ plain atm_offset -3, row for row
#   TC-VET-0392  Suggested {"0":0,"4+":-3} with atm_offset -1: every trade's strike sits
#                0 / -1 / -3 strikes from the entry minute's ATM by its calendar days to
#                expiry; diag strike_offset_picks counts them; config echoes the map
#   TC-VET-0393  a bad map, or a map with % of spot / premium selection, ABORTS with the reason
#
# The real-corpus check (2020-01-01 … 2026-08-20, Edition 3 seal) was run at
# apply time: OFF ₹1,21,57,798 / DD ₹4,65,646 and Suggested ₹1,31,52,313 /
# DD ₹4,26,445, 2,907 trades each — the 10 Dec 2026 study to the rupee.
#
# Run from backend/:  python app/backtest/vet/test_vet_strike_dte.py

from __future__ import annotations

import importlib.util
import os
import sqlite3
import sys
import tempfile
from dataclasses import asdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

os.environ["HOME"] = tempfile.mkdtemp(prefix="vet_strike_dte_bt_home_")   # throw-away HOME (DEF-113)
HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parents[3]))          # backend/
sys.path.insert(0, str(HERE.parent))

from app.backtest.vet import backtest_vet_runner as NEWR  # noqa: E402
from test_vet_dte_lots import build_corpus  # noqa: E402

FENCE = "VET_STRIKE_DTE_20261210"
_TZ = timezone(timedelta(hours=5, minutes=30))
OK = [0]
FAILS = []
CFG = {"timeframe_minutes": 5, "lots": 10, "underlying": "NIFTY", "atm_offset": -1,
       "leg_action": "SELL", "hedge_max_premium": 5, "hedge_enabled": True,
       # rollover ON: rolls re-select strikes too, and OFF ≡ ORIGINAL stays a
       # pure strike check (VET_EXPIRY_EXIT_20261210 moved the roll-OFF expiry exit)
       "rollover_enabled": True, "eod_square": False, "min_entry_volume": 1}


def check(name, cond, detail=""):
    if cond:
        OK[0] += 1
        print("ok  ", name)
    else:
        FAILS.append(name)
        print("FAIL", name, detail)


def run(mod, db, extra=None):
    cfg = dict(CFG)
    cfg.update(extra or {})
    return mod.run_vet_backtest(db_path=db, strategy_id="VET_V1", underlying="NIFTY",
                                date_from=date(2024, 1, 22), date_to=date(2024, 3, 22),
                                config_override=cfg)


def rows(r):
    return [asdict(t) for t in r["trades"]]


def offsets(r, db, lag):
    """(calendar days, offset in strikes) per trade; ATM from spot `lag` s before entry_ts"""
    c = sqlite3.connect(db)
    out = []
    for t in r["trades"]:
        sym = t.tradingsymbol
        side = "CE" if sym.endswith("CE") else "PE"
        row = c.execute("select close from backtest_candles_1m where instrument_type='SPOT' and ts=?",
                        (int(t.entry_ts) - lag,)).fetchone()
        if row is None or not t.strike:
            out.append((None, None))
            continue
        atm = round(row[0] / 50) * 50
        off = int(round((t.strike - atm) / 50)) * (1 if side == "CE" else -1)
        day = datetime.fromtimestamp(int(t.entry_ts), _TZ).date()
        out.append(((date.fromisoformat(str(t.expiry)[:10]) - day).days, off))
    c.close()
    return out


def main_tests(db):
    base = run(NEWR, db)
    check("TC-VET-0389 the corpus gives trades", len(base["trades"]) >= 20, len(base["trades"]))
    dg0 = base["summary"]["diag_vet"]
    check("TC-VET-0389 OFF adds no config / diag keys",
          "atm_offset_by_dte" not in base["config"] and "strike_offset_picks" not in dg0)
    check("TC-VET-0389 {} ≡ no key", rows(run(NEWR, db, {"atm_offset_by_dte": {}})) == rows(base)
          and rows(run(NEWR, db, {"atm_offset_by_dte": ""})) == rows(base))
    bak = HERE.parent / f"backtest_vet_runner.py.bak-{FENCE}"
    if bak.exists():
        tmp = HERE.parent / "_vet_orig_for_strike_dte_test.py"
        tmp.write_text(bak.read_text())
        try:
            spec = importlib.util.spec_from_file_location("app.backtest.vet._vet_orig_for_strike_dte_test", tmp)
            orig = importlib.util.module_from_spec(spec)
            sys.modules[spec.name] = orig          # dataclasses need the module registered
            spec.loader.exec_module(orig)
            o = run(orig, db)
            check("TC-VET-0389 OFF ≡ ORIGINAL runner, row for row", rows(o) == rows(base))
            check("TC-VET-0389 …and diag for diag", o["summary"]["diag_vet"] == dg0)
        finally:
            sys.modules.pop("app.backtest.vet._vet_orig_for_strike_dte_test", None)
            tmp.unlink()
    else:
        print("note: no .bak next to the runner — OFF ≡ ORIGINAL skipped (run via the apply script)")

    # calibrate: which spot minute the runner reads ATM from (plain -1 must read -1 everywhere)
    lag = next((g for g in (0, 60, 120) if all(o == -1 for _, o in offsets(base, db, g))), None)
    check("TC-VET-0392 calibration: plain -1 reads -1 on every trade", lag is not None)
    lag = lag or 0

    same = run(NEWR, db, {"atm_offset_by_dte": {"0+": -1}})
    check("TC-VET-0390 a map giving the plain offset every day changes no trade",
          rows(same) == rows(base))
    check("TC-VET-0390 …but says so in diag",
          same["summary"]["diag_vet"].get("strike_offset_picks", {}).get("-1", 0) >= len(base["trades"]))

    m3 = run(NEWR, db, {"atm_offset_by_dte": {"0+": -3}})
    p3 = run(NEWR, db, {"atm_offset": -3})
    check("TC-VET-0391 {'0+': -3} ≡ atm_offset -3, row for row", rows(m3) == rows(p3) and len(p3["trades"]) > 0)

    s = run(NEWR, db, {"atm_offset_by_dte": "0:0, 4+:-3"})
    offs = offsets(s, db, lag)
    want = lambda cal: 0 if cal == 0 else (-1 if cal <= 3 else -3)   # noqa: E731
    bad = [(c, o) for c, o in offs if c is None or o != want(c)]
    check("TC-VET-0392 Suggested: each trade 0 / -1 / -3 strikes by calendar days", not bad and offs, bad[:5])
    seen = {want(c) for c, _ in offs}
    check("TC-VET-0392 the run holds all three offsets", seen == {0, -1, -3}, seen)
    dg = s["summary"]["diag_vet"]
    check("TC-VET-0392 diag picks + label + config echo",
          set(dg.get("strike_offset_picks", {})) == {"0", "-1", "-3"}
          and dg.get("atm_offset_by_dte") == "0d +0 · 4+d -3 · other days -1"
          and s["config"].get("atm_offset_by_dte") == {"0": 0, "4+": -3}, (dg.get("strike_offset_picks"),
                                                                            dg.get("atm_offset_by_dte")))

    for extra, why in (({"atm_offset_by_dte": "4:-2.5"}, "whole number"),
                       ({"atm_offset_by_dte": "4+"}, "DAYS:OFFSET"),
                       ({"atm_offset_by_dte": {"4+": -3}, "atm_offset_pct": -1.2}, "% of"),
                       ({"atm_offset_by_dte": {"4+": -3}, "strike_selection": "premium"}, "Strike selection")):
        r = run(NEWR, db, extra)
        check(f"TC-VET-0393 aborts: {extra}", r.get("aborted") and why in (r.get("reason") or "")
              and not r["trades"], r.get("reason"))


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as td:
        dbp = os.path.join(td, "bt.db")
        print("building synthetic corpus…")
        build_corpus(dbp)
        main_tests(dbp)
    if FAILS:
        print(f"\n{len(FAILS)} FAILURES: {FAILS}")
        sys.exit(1)
    print(f"\nALL {OK[0]} VET_V1 STRIKE-BY-DTE BACKTEST CHECKS PASSED")
