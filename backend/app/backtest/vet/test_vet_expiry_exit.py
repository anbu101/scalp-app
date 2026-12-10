# backend/app/backtest/vet/test_vet_expiry_exit.py
#
# ── VET_EXPIRY_EXIT_20261210 ── (DEF-147) with rollover OFF the VET_V1 backtest
# closes the expiring contract at exit_time (capped 15:20), filled at the 1m
# print ending at that minute — what live does (vet_selection_loop:
# expiry_exit_min = min(exit_min, 15:20)). It used to close at roll_time
# (15:00, filled at 15:04), about 15 minutes before live on every expiry day.
# Synthetic corpus of test_vet_dte_lots (Jan–Mar 2024, real calendar/clock).
#
#   TC-VET-0394  roll OFF, exit_time 15:15: every EXPIRY_EXIT is on the contract's
#                own expiry day at the 15:14 print; none at roll_time any more
#   TC-VET-0395  exit_time 15:10 → the 15:09 print; 15:25 → capped, the 15:19 print;
#                same on the 15-minute timeframe
#   TC-VET-0396  roll ON is unchanged: row for row the runner before this fix
#   TC-VET-0397  roll OFF: every trade that does not end on its own expiry day is
#                unchanged; no position outlives its expiry day
#
# Real corpus (2020-01-01 … 2026-08-20, Edition 3 seal) measured at apply time —
# see the delivery note / DEF-147 row in the QA Register.
#
# Run from backend/:  python app/backtest/vet/test_vet_expiry_exit.py

from __future__ import annotations

import importlib.util
import os
import sys
import tempfile
from dataclasses import asdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

os.environ["HOME"] = tempfile.mkdtemp(prefix="vet_expiry_exit_home_")   # throw-away HOME (DEF-113)
HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parents[3]))          # backend/
sys.path.insert(0, str(HERE.parent))

from app.backtest.vet import backtest_vet_runner as NEWR  # noqa: E402
from test_vet_dte_lots import build_corpus  # noqa: E402

FENCE = "VET_EXPIRY_EXIT_20261210"
_TZ = timezone(timedelta(hours=5, minutes=30))
OK = [0]
FAILS = []
CFG = {"timeframe_minutes": 5, "lots": 10, "underlying": "NIFTY", "atm_offset": -1,
       "leg_action": "SELL", "hedge_max_premium": 5, "hedge_enabled": True,
       "rollover_enabled": False, "roll_time": "15:00", "exit_time": "15:15",
       "eod_square": False, "min_entry_volume": 1,
       "reenter_after_forced_exit": False,    # as the Edition 3 seal and the Backtest form
       "entry_cutoff_time": "15:00"}          # the seal: no new entry at or after 15:00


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


def ist(ts):
    return datetime.fromtimestamp(int(ts), _TZ)


def exp_of(t):
    return date.fromisoformat(str(t.expiry)[:10])


def expiry_exits(r):
    return [t for t in r["trades"] if t.exit_reason in ("EXPIRY_EXIT", "EXPIRY_FORCE")]


def load_orig():
    bak = HERE.parent / f"backtest_vet_runner.py.bak-{FENCE}"
    if not bak.exists():
        return None
    tmp = HERE.parent / "_vet_orig_for_expiry_exit_test.py"
    tmp.write_text(bak.read_text())
    name = "app.backtest.vet._vet_orig_for_expiry_exit_test"
    try:
        spec = importlib.util.spec_from_file_location(name, tmp)
        mod = importlib.util.module_from_spec(spec)
        sys.modules[name] = mod                 # dataclasses need the module registered
        spec.loader.exec_module(mod)
        return mod
    finally:
        tmp.unlink()


def main_tests(db):
    r = run(NEWR, db)
    xs = expiry_exits(r)
    check("TC-VET-0394 the corpus has expiry-day closes", len(xs) >= 3, len(xs))
    bad = [(t.tradingsymbol, ist(t.exit_ts)) for t in xs
           if not (ist(t.exit_ts).date() == exp_of(t) and ist(t.exit_ts).strftime("%H:%M") == "15:14")]
    check("TC-VET-0394 every expiry close is on its expiry day at the 15:14 print", not bad, bad[:4])
    check("TC-VET-0394 …none left at roll_time (15:00–15:04)",
          not any("15:00" <= ist(t.exit_ts).strftime("%H:%M") <= "15:04" for t in xs))
    check("TC-VET-0397 no position outlives its expiry day",
          all(t.exit_ts and ist(t.exit_ts).date() <= exp_of(t) for t in r["trades"]))

    for extra, want, label in (({"exit_time": "15:10"}, "15:09", "15:10 → 15:09"),
                               ({"exit_time": "15:25"}, "15:19", "15:25 capped → 15:19"),
                               ({"timeframe_minutes": 15}, "15:14", "15-minute bars → 15:14")):
        xs2 = expiry_exits(run(NEWR, db, extra))
        check(f"TC-VET-0395 {label}", xs2 and all(ist(t.exit_ts).strftime("%H:%M") == want
                                                  and ist(t.exit_ts).date() == exp_of(t) for t in xs2),
              [ist(t.exit_ts) for t in xs2][:3])

    orig = load_orig()
    if orig is None:
        print("note: no .bak next to the runner — original comparisons skipped (run via the apply script)")
        return
    a, b = run(orig, db, {"rollover_enabled": True}), run(NEWR, db, {"rollover_enabled": True})
    check("TC-VET-0396 roll ON ≡ the runner before this fix, row for row", rows(a) == rows(b) and rows(b))
    check("TC-VET-0396 …and diag for diag", a["summary"]["diag_vet"] == b["summary"]["diag_vet"])
    o = run(orig, db)
    old_x = expiry_exits(o)
    check("TC-VET-0396 the old runner closed them at roll_time (15:04) — what DEF-147 fixed",
          old_x and all(ist(t.exit_ts).strftime("%H:%M") == "15:04" for t in old_x))

    def key(t):
        return (t.tradingsymbol, t.entry_ts, t.exit_ts, t.exit_reason, round(t.net_pnl, 4))

    def off_expiry(res):
        return sorted(key(t) for t in res["trades"] if ist(t.exit_ts).date() != exp_of(t))
    check("TC-VET-0397 trades not ending on their expiry day are unchanged", off_expiry(o) == off_expiry(r))
    same_day = lambda res: sorted((t.tradingsymbol, t.entry_ts) for t in res["trades"]   # noqa: E731
                                  if ist(t.exit_ts).date() == exp_of(t))
    check("TC-VET-0397 the same positions close on their expiry day (only the minute moves)",
          same_day(o) == same_day(r))


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as td:
        dbp = os.path.join(td, "bt.db")
        print("building synthetic corpus…")
        build_corpus(dbp)
        main_tests(dbp)
    if FAILS:
        print(f"\n{len(FAILS)} FAILURES: {FAILS}")
        sys.exit(1)
    print(f"\nALL {OK[0]} VET_V1 EXPIRY-EXIT CHECKS PASSED")
