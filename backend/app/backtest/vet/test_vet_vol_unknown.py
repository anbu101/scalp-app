# backend/app/backtest/vet/test_vet_vol_unknown.py
#
# ── VOL_UNKNOWN_20261212 ── (DEF-160) VET's volume gate (min_entry_volume) is not
# applied to option candles imported from the strategies' chain captures: they
# carry prices only (volume 0), so the gate refused every Sep – mid-Oct 2026
# entry of a recorded-data run. End-to-end on the synthetic corpus of
# test_vet_dte_lots (Jan–Mar 2024).
#
#   TC-VET-0398  volume 0 on every option candle of 5–16 Feb, nothing marked: the gate
#                refuses those days' entries (as before)
#   TC-VET-0399  the same contract-days marked as volume-unknown: trades row for row the
#                run with real volumes; diag vol_unknown_entries counts the entries
#                that went through on them
#   TC-VET-0400  marked days with min_entry_volume 0, or a mark on contracts that have
#                real volume: no change at all and no vol_unknown_entries key (it appears
#                only when an entry went through on a mark); the mark is off by default
#   TC-VET-0401  the recorded-data dispatch reads the marks from the recorder's
#                capture_import log (only the run's days) and sets them only around
#                the recorded blocks
#
# Run from backend/:  python app/backtest/vet/test_vet_vol_unknown.py

from __future__ import annotations

import inspect
import os
import shutil
import sqlite3
import sys
import tempfile
from dataclasses import asdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

os.environ["HOME"] = tempfile.mkdtemp(prefix="vet_vol_unknown_home_")   # throw-away HOME (DEF-113)
HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parents[3]))          # backend/
sys.path.insert(0, str(HERE.parent))

from app.backtest.vet import backtest_vet_runner as R  # noqa: E402
from app.backtest.repo import volume_unknown as VU  # noqa: E402
from test_vet_dte_lots import build_corpus  # noqa: E402

_TZ = timezone(timedelta(hours=5, minutes=30))
OK = [0]
FAILS = []
CFG = {"timeframe_minutes": 5, "lots": 10, "underlying": "NIFTY", "atm_offset": -1,
       "leg_action": "SELL", "hedge_max_premium": 5, "hedge_enabled": True,
       "rollover_enabled": True, "eod_square": False, "min_entry_volume": 1}
G0, G1 = date(2024, 2, 5), date(2024, 2, 16)        # the "captured" days


def check(name, cond, detail=""):
    if cond:
        OK[0] += 1
        print("ok  ", name)
    else:
        FAILS.append(name)
        print("FAIL", name, str(detail)[:400])


def day_ts(d):
    return int(datetime(d.year, d.month, d.day, tzinfo=_TZ).timestamp())


def run(db, extra=None, marks=None):
    cfg = dict(CFG)
    cfg.update(extra or {})
    tok = VU.UNKNOWN.set(marks)
    try:
        return R.run_vet_backtest(db_path=db, strategy_id="VET_V1", underlying="NIFTY",
                                  date_from=date(2024, 1, 22), date_to=date(2024, 3, 22),
                                  config_override=cfg)
    finally:
        VU.UNKNOWN.reset(tok)


def rows(r):
    return [{k: v for k, v in asdict(t).items() if k != "run_id"} for t in r["trades"]]


def entry_day(t):
    return datetime.fromtimestamp(int(t.entry_ts), _TZ).date()


def in_gap(t):
    return G0 <= entry_day(t) <= G1


tmp = tempfile.mkdtemp(prefix="vet_vol_unknown_")
real = os.path.join(tmp, "real.db")
build_corpus(real)
zero = os.path.join(tmp, "zero.db")
c = sqlite3.connect(real)
c.execute("VACUUM INTO ?", (zero,))
c.close()
z = sqlite3.connect(zero)
z.execute("UPDATE backtest_candles_1m SET volume=0 WHERE instrument_type IN ('CE','PE') AND ts>=? AND ts<?",
          (day_ts(G0), day_ts(G1) + 86400))
z.commit()
marks = frozenset((s, datetime.fromtimestamp(t, _TZ).date().isoformat()) for s, t in z.execute(
    "SELECT DISTINCT tradingsymbol, ts - ((ts + 19800) % 86400) FROM backtest_candles_1m "
    "WHERE instrument_type IN ('CE','PE') AND ts>=? AND ts<?", (day_ts(G0), day_ts(G1) + 86400)))
z.close()

base = run(real)
gap_base = [t for t in base["trades"] if in_gap(t)]
check("the real-volume run trades on the 'captured' days (the test is not vacuous)",
      len(gap_base) >= 3 and "vol_unknown_entries" not in base["summary"]["diag_vet"],
      (len(gap_base), base["summary"]["diag_vet"].get("vol_unknown_entries", 0)))

blocked = run(zero)
bd = blocked["summary"]["diag_vet"]
check("TC-VET-0398 volume 0 and nothing marked: the gate refuses the captured days' entries",
      not any(in_gap(t) for t in blocked["trades"]) and bd["liq_gate_entries"] > 0
      and "vol_unknown_entries" not in bd,
      ([str(entry_day(t)) for t in blocked["trades"] if in_gap(t)], bd["liq_gate_entries"]))

fixed = run(zero, marks=marks)
fd = fixed["summary"]["diag_vet"]
n_gap_entries = sum(1 for t in fixed["trades"] if in_gap(t))
check("TC-VET-0399 the same days marked volume-unknown: trades row for row the real-volume run",
      rows(fixed) == rows(base), (len(rows(fixed)), len(rows(base))))
check("TC-VET-0399 …and vol_unknown_entries counts the entries that went through on them",
      fd.get("vol_unknown_entries", 0) == n_gap_entries and n_gap_entries > 0
      and fd["liq_gate_entries"] == base["summary"]["diag_vet"]["liq_gate_entries"],
      (fd.get("vol_unknown_entries"), n_gap_entries, fd["liq_gate_entries"]))

off = run(zero, extra={"min_entry_volume": 0}, marks=marks)
off_ref = run(zero, extra={"min_entry_volume": 0})
check("TC-VET-0400 gate off (min_entry_volume 0): the marks change nothing, count 0",
      rows(off) == rows(off_ref) and "vol_unknown_entries" not in off["summary"]["diag_vet"])
real_marked = run(real, marks=marks)
check("TC-VET-0400 marks on contracts that have real volume: no change, count 0",
      rows(real_marked) == rows(base) and "vol_unknown_entries" not in real_marked["summary"]["diag_vet"])
check("TC-VET-0400 the mark is off by default, and a run it does not touch carries no new diag key",
      VU.UNKNOWN.get() is None and not VU.is_unknown("X", G0)
      and set(base["summary"]["diag_vet"]) == set(blocked["summary"]["diag_vet"]) == set(off_ref["summary"]["diag_vet"]))

# ── the dispatch side ──
from app.recorder import rec_db as RD  # noqa: E402
from app.recorder import rec_capture_import as CI  # noqa: E402
from app.backtest import queue_worker as QW  # noqa: E402

rc = RD.connect()
CI._ensure_log(rc)
for d_, s_ in (("2026-09-02", "NIFTY2690822550CE"), ("2026-09-03", "NIFTY2690822550PE"),
               ("2026-10-28", "NIFTY26N0322550CE")):
    rc.execute("INSERT OR REPLACE INTO capture_import VALUES (?,?,?,?,?,?,?,?)", (d_, s_, 1, 375, 0, 0, "capture", 0))
rc.commit()
rc.close()
got = QW._capture_contract_days(date(2026, 9, 1), date(2026, 9, 30))
src = inspect.getsource(QW._dispatch_recorded)
check("TC-VET-0401 the dispatch reads the run's capture-imported contract-days from capture_import",
      got == frozenset({("NIFTY2690822550CE", "2026-09-02"), ("NIFTY2690822550PE", "2026-09-03")}), sorted(got))
check("TC-VET-0401 …sets them only around the recorded blocks, and reports how many",
      src.index("_VU.UNKNOWN.set(") > src.index("_usable_blocks(") and "_VU.UNKNOWN.reset(vtok)" in src
      and src.index("if has_dhan:") < src.index("_VU.UNKNOWN.set(")
      and "volume_unknown_contract_days" in src)
check("TC-VET-0401 no recorder → no marks", QW._capture_contract_days.__doc__ and
      (lambda: (os.rename(str(RD.db_path()), str(RD.db_path()) + ".x"),
                QW._capture_contract_days(date(2026, 9, 1), date(2026, 9, 30)),
                os.rename(str(RD.db_path()) + ".x", str(RD.db_path())))[1])() == frozenset())

shutil.rmtree(tmp, ignore_errors=True)                 # ~900 MB of corpora: never leave it behind
shutil.rmtree(os.environ["HOME"], ignore_errors=True)
print(f"\n{OK[0]} passed, {len(FAILS)} failed")
if FAILS:
    sys.exit(1)
