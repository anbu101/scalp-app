# backend/app/backtest/vet/test_vet_start_uncapped.py
#
# ── PARITY_FLAT_START_20261221 ── (DEF-233, TD-317) TC-VET-0410…0414
# A parity replay that starts on a morning the live app already held a position passes
# parity_start_uncapped: the range-start entry (VET·START) stands in for that carried position, which the
# live app never counted as one of the day's entries, so it must not use up max_trades_per_day. On 18 Dec
# 2026 it did: START + the 09:24 flip filled the cap of 2 and the 11:04 flip into 25900PE was blocked.
# Synthetic corpus: clean up-trend warm-up (the regime is +1 at the range start, so START fires), then
# whipsaw sessions with several flips a day. Throw-away temp folder.
#   cd backend && PYTHONPATH=$PWD python3 app/backtest/vet/test_vet_start_uncapped.py
import math
import os
import shutil
import sqlite3
import sys
import tempfile
from collections import defaultdict
from datetime import date, datetime

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..")))
from app.backtest.vet.backtest_vet_runner import run_vet_backtest   # noqa: E402

TMP = tempfile.mkdtemp(prefix="vet_start_uncapped_")
DB = os.path.join(TMP, "corpus.db")
IST = 19800
DDL = """CREATE TABLE backtest_candles_1m(instrument_token INTEGER,ts INTEGER,underlying TEXT,
tradingsymbol TEXT,instrument_type TEXT,strike REAL,expiry TEXT,open REAL,high REAL,low REAL,
close REAL,volume INTEGER,oi INTEGER,PRIMARY KEY(instrument_token,ts));
CREATE INDEX i1 ON backtest_candles_1m(tradingsymbol,ts);
CREATE INDEX i2 ON backtest_candles_1m(underlying,expiry,ts);
CREATE INDEX i3 ON backtest_candles_1m(underlying,instrument_type,ts);"""
DAYS = [date(2026, 6, 1), date(2026, 6, 2), date(2026, 6, 3), date(2026, 6, 4), date(2026, 6, 5), date(2026, 6, 8)]
CHOP = {date(2026, 6, 4), date(2026, 6, 5), date(2026, 6, 8)}
EXPS = ("2026-06-02", "2026-06-09", "2026-06-16")


def ds(d):
    return int((datetime(d.year, d.month, d.day) - datetime(1970, 1, 1)).total_seconds()) - IST


def spot(d, mi):
    if d in CHOP:
        return 24660 + 220 * math.sin(2 * math.pi * mi / 90.0)   # starts where the up-trend left off, rising
    return 24000 + 400 * mi / 374.0 + 130 * DAYS.index(d)


c = sqlite3.connect(DB)
c.executescript(DDL)
rows, tok = [], {}


def tk(s):
    tok.setdefault(s, 100000 + len(tok))
    return tok[s]


for d in DAYS:
    base = ds(d)
    for mi in range(375):
        ts = base + (9 * 60 + 15 + mi) * 60
        sp = spot(d, mi)
        rows.append((tk("SPOT"), ts, "NIFTY", "NIFTY_SPOT", "SPOT", 0.0, "", sp - 2, sp + 3, sp - 3, sp, 0, 0))
        for exp in EXPS:
            if d.isoformat() > exp:
                continue
            dte = (date.fromisoformat(exp) - d).days
            tag = exp.replace("-", "")[2:]
            for k in range(23600, 25200, 50):
                if abs(k - sp) > 400:
                    continue
                for side in ("CE", "PE"):
                    intr = max(sp - k, 0) if side == "CE" else max(k - sp, 0)
                    px = round(intr + 15 + 6 * dte, 1)
                    sym = f"NIFTY{tag}{k}{side}"
                    rows.append((tk(sym), ts, "NIFTY", sym, side, float(k), exp, px, px + 1, px - 1, px, 100, 0))
c.executemany("INSERT INTO backtest_candles_1m VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)", rows)
c.commit()
c.close()

FAILS, PASSES = [], [0]


def check(name, cond, detail=""):
    if cond:
        PASSES[0] += 1
        print(f"  PASS  {name}")
    else:
        FAILS.append(name)
        print(f"  FAIL  {name}  [{str(detail)[:400]}]")


def go(**kw):
    cfg = dict({"warmup_sessions": 3, "eod_square": False, "strike_selection": "atm", "leg_action": "SELL",
                "hedge_enabled": False, "lots": 1, "lot_size": 65}, **kw)
    return run_vet_backtest(db_path=DB, strategy_id="VET_V1", underlying="NIFTY",
                            date_from=date(2026, 6, 4), date_to=date(2026, 6, 8), config_override=cfg)


def by_day(res):
    out = defaultdict(list)
    for t in res["trades"]:
        out[date.fromtimestamp(t.entry_ts + IST).isoformat()].append(t.condition)
    return dict(out)


def sig(res):
    return [(t.tradingsymbol, t.entry_ts, t.exit_ts, t.condition) for t in res["trades"]]


try:
    free = go()
    fd = by_day(free)
    first = fd.get("2026-06-04") or []
    check("corpus: with no cap the first day has the start entry and at least two signal entries after it",
          len(first) >= 3 and first[0].startswith("VET·START"), fd)

    capped = go(max_trades_per_day=2)
    cd = by_day(capped)
    check("TC-VET-0410 cap 2, a normal backtest: the start entry counts — 2 entries on the first day and later "
          "flips blocked (as before)",
          len(cd.get("2026-06-04") or []) == 2 and cd["2026-06-04"][0].startswith("VET·START")
          and capped["summary"]["diag_vet"]["cap_blocked_entries"] > 0, (cd, capped["summary"]["diag_vet"]))

    par = go(max_trades_per_day=2, parity_start_uncapped=True)
    pd = by_day(par)
    check("TC-VET-0411 cap 2 with parity_start_uncapped: the start entry is not counted — start + 2 signal "
          "entries on the first day",
          len(pd.get("2026-06-04") or []) == 3 and pd["2026-06-04"][0].startswith("VET·START"), pd)
    check("TC-VET-0412 …every later day still holds to the cap of 2",
          all(len(v) <= 2 for k, v in pd.items() if k != "2026-06-04") and len(pd) > 1, pd)

    a = go(max_trades_per_day=2, enter_open_state_at_start=False)
    b = go(max_trades_per_day=2, enter_open_state_at_start=False, parity_start_uncapped=True)
    check("TC-VET-0413 no start entry (enter_open_state_at_start off) → the switch changes nothing",
          sig(a) == sig(b) and sig(a), (sig(a)[:3], sig(b)[:3]))
    check("TC-VET-0414 no cap (max_trades_per_day 0) → the switch changes nothing",
          sig(free) == sig(go(parity_start_uncapped=True)))
finally:
    shutil.rmtree(TMP, ignore_errors=True)

print(f"\n{PASSES[0]} passed, {len(FAILS)} failed")
if FAILS:
    print("FAILED:", FAILS)
    sys.exit(1)
print("ALL VET START-UNCAPPED CHECKS PASSED")
