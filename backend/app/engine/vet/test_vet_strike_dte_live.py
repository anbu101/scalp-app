# backend/app/engine/vet/test_vet_strike_dte_live.py
#
# ── VET_STRIKE_DTE_20261210 ── ATM offset by CALENDAR days to expiry, live/paper
# side (TD-179). The rule itself is app.backtest.engine.dte_offset, shared with
# the backtest runner (see app/backtest/vet/test_vet_strike_dte.py).
#
#   TC-VET-0381  parser: N / A-B / N+ keys, dict or text, whole strikes within ±10
#   TC-VET-0382  parser: bad input returns ({}, reason), never a partial map
#   TC-VET-0383  look-up order: exact day, then range, then the largest N+ ≤ day, else atm_offset
#   TC-VET-0384  manager: off (absent / {}) = atm_offset every day
#   TC-VET-0385  manager: Suggested {"0":0,"4+":-3} with atm_offset -1 picks ATM / -1 / -3
#                by calendar days to the chain's expiry, CE and PE mirrored
#   TC-VET-0386  manager: a map that does not parse, or a chain row with no expiry,
#                falls back to the plain atm_offset (logged)
#   TC-VET-0387  sync_strike_offsets: a Settings change reaches the running manager;
#                same keys → None; degraded / failed / non-dict reads change nothing
#   TC-VET-0388  live default: strategy_loader VET_V1 has atm_offset_by_dte {"0": 0, "4+": -3}
#                (Suggested) and a ₹4 wing since VET_DEFAULTS_ED3_20261210; atm_offset -1
#   TC-VET-0402  live default: max_trades_per_day 2 and entry_cutoff 14:30 since VET_ED31_20261213
#                (Bible Ed. 3.1, 13 Dec 2026), flip guard still ON
#
# Run from backend/:  python app/engine/vet/test_vet_strike_dte_live.py

from __future__ import annotations

import os
import sys
import tempfile
from datetime import date, datetime, timedelta, timezone

os.environ["HOME"] = tempfile.mkdtemp(prefix="vet_strike_dte_home_")   # throw-away HOME (DEF-113)
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..")))

from app.backtest.engine.dte_offset import (  # noqa: E402
    SUGGESTED, describe, offset_for_dte, parse_offset_by_dte)
from app.engine.vet.vet_common import VetRepo  # noqa: E402
from app.engine.vet.vet_manager import VetManager  # noqa: E402

F = 0
N = [0]


def chk(name, cond, detail=""):
    global F
    N[0] += 1
    print(("  PASS  " if cond else "  FAIL  ") + name + ("" if cond else f"  {detail}"))
    F += 0 if cond else 1


IST = timezone(timedelta(hours=5, minutes=30))
SPOT = 24000.0
EXPIRY = "2026-08-25"                       # a Tuesday


def ts_on(d: date, hh=10, mm=0) -> int:
    return int(datetime(d.year, d.month, d.day, hh, mm, tzinfo=IST).timestamp())


def chain(side, ts, expiry=EXPIRY):
    out = []
    for k in range(23000, 25050, 50):
        out.append({"tradingsymbol": f"NIFTY26AUG{k}{side}", "token": 1000 + k,
                    "strike": float(k), "expiry": expiry, "instrument_type": side,
                    "ltp": round(max(0.05, 180 - abs(k - SPOT) * 0.35), 2)})
    return out


def mk(extra=None, expiry=EXPIRY):
    cfg = {"leg_action": "BUY", "atm_offset": -1, "eod_square": True,
           "quantity": {"lots": 10, "lot_size": 65}, "_spot": SPOT}
    cfg.update(extra or {})
    repo = VetRepo(os.path.join(tempfile.mkdtemp(prefix="vet_sd_"), "v.db"))
    repo.ensure_schema()
    return VetManager(cfg, repo=repo, chain_fn=lambda s, t: chain(s, t, expiry),
                      quote_fn=lambda sym: 150.0, executor=None, mode="PAPER")


def strike_off(m, side, d):
    """offset actually picked, in strikes: negative = ITM (CE below spot, PE above)"""
    p = m._select_main(side, ts_on(d))
    if p is None:
        return None
    k = int(p["strike"])
    return (k - int(SPOT)) // 50 if side == "CE" else (int(SPOT) - k) // 50


print("── parser ──")
mp, err = parse_offset_by_dte("0:0, 1-3:-1, 4+:-3")
chk("TC-VET-0381 text form", not err and mp == {"0": 0, "1-3": -1, "4+": -3}, (mp, err))
mp, err = parse_offset_by_dte({"0": 0, "4+": -3})
chk("TC-VET-0381 dict form", not err and mp == {"0": 0, "4+": -3}, (mp, err))
mp, err = parse_offset_by_dte({4: "-3.0", " 5 ": 2})
chk("TC-VET-0381 int keys / '-3.0' / spaces are normalised", not err and mp == {"4": -3, "5": 2}, (mp, err))
chk("TC-VET-0381 blank / {} / None = off", all(parse_offset_by_dte(x) == ({}, "") for x in ("", {}, None)))
for bad in ("4+", "x:1", "4:-2.5", "4:-11", "3-1:-1", "4:1, 4:2", "4++:-3", 7):
    mp, err = parse_offset_by_dte(bad)
    chk(f"TC-VET-0382 rejects {bad!r}", mp == {} and bool(err), (mp, err))

print("── look-up order ──")
M = {"0": 0, "1-2": -1, "4+": -3, "6+": -5, "6": -4}
chk("TC-VET-0383 exact key wins", offset_for_dte(M, 0, 9) == 0 and offset_for_dte(M, 6, 9) == -4)
chk("TC-VET-0383 range", offset_for_dte(M, 1, 9) == -1 and offset_for_dte(M, 2, 9) == -1)
chk("TC-VET-0383 day nobody covers → default", offset_for_dte(M, 3, 9) == 9)
chk("TC-VET-0383 largest N+ not above the day", offset_for_dte(M, 4, 9) == -3
    and offset_for_dte(M, 5, 9) == -3 and offset_for_dte(M, 7, 9) == -5)
chk("TC-VET-0383 off map / unknown day → default", offset_for_dte({}, 4, -1) == -1
    and offset_for_dte(SUGGESTED, None, -1) == -1)
chk("TC-VET-0383 describe", describe(SUGGESTED, -1) == "0d +0 · 4+d -3 · other days -1",
    describe(SUGGESTED, -1))

print("── manager ──")
exp = date.fromisoformat(EXPIRY)
days = {cal: exp - timedelta(days=cal) for cal in range(0, 8)}
for extra, label in ((None, "absent"), ({"atm_offset_by_dte": {}}, "{}")):
    m = mk(extra)
    chk(f"TC-VET-0384 off ({label}) → -1 every day, CE and PE",
        all(strike_off(m, s, days[c]) == -1 for c in days for s in ("CE", "PE")))
m = mk({"atm_offset_by_dte": dict(SUGGESTED)})
want = {0: 0, 1: -1, 2: -1, 3: -1, 4: -3, 5: -3, 6: -3, 7: -3}
got = {c: (strike_off(m, "CE", days[c]), strike_off(m, "PE", days[c])) for c in days}
chk("TC-VET-0385 Suggested: ATM on expiry day, -1 at 1-3, -3 at 4+ (CE and PE)",
    all(got[c] == (want[c], want[c]) for c in days), got)
m = mk({"atm_offset_by_dte": "0:0, 4+:-3"})
chk("TC-VET-0385 the text form behaves the same",
    all(strike_off(m, "PE", days[c]) == want[c] for c in days))
m = mk({"atm_offset_by_dte": {"0": 0, "4+": -3}})
chk("TC-VET-0385 Friday before a Tuesday expiry is 4 calendar days → -3",
    days[4].weekday() == 4 and strike_off(m, "CE", days[4]) == -3)
chk("TC-VET-0385 a time after 18:30 IST is still the same IST day",
    m._select_main("CE", ts_on(days[4], 23, 50)) is not None
    and (int(m._select_main("CE", ts_on(days[4], 23, 50))["strike"]) - int(SPOT)) // 50 == -3)
m = mk({"atm_offset_by_dte": "4:-2.5"})
chk("TC-VET-0386 a map that does not parse → plain -1",
    all(strike_off(m, "CE", days[c]) == -1 for c in (0, 4)))
m = mk({"atm_offset_by_dte": dict(SUGGESTED)}, expiry="")
chk("TC-VET-0386 chain row without expiry → plain -1", strike_off(m, "PE", days[4]) == -1)

print("── live follows Settings ──")
from app.engine.vet import vet_selection_loop as L  # noqa: E402
m = mk({"atm_offset_by_dte": {}})
ch = L.sync_strike_offsets(m, lambda: ({"atm_offset": -1, "atm_offset_by_dte": dict(SUGGESTED)}, False))
chk("TC-VET-0387 a saved map reaches the manager",
    ch is not None and m.cfg["atm_offset_by_dte"] == SUGGESTED and strike_off(m, "CE", days[5]) == -3, ch)
chk("TC-VET-0387 the change text says old → new",
    ch == "offset -1 every day → 0d +0 · 4+d -3 · other days -1", ch)
chk("TC-VET-0387 same keys again → None",
    L.sync_strike_offsets(m, lambda: ({"atm_offset": -1, "atm_offset_by_dte": dict(SUGGESTED)}, False)) is None)
ch = L.sync_strike_offsets(m, lambda: ({"atm_offset": -2, "atm_offset_by_dte": dict(SUGGESTED)}, False))
chk("TC-VET-0387 an atm_offset change alone is followed too",
    ch is not None and m.cfg["atm_offset"] == -2 and strike_off(m, "CE", days[2]) == -2, ch)
chk("TC-VET-0387 degraded read changes nothing",
    L.sync_strike_offsets(m, lambda: ({"atm_offset": 0, "atm_offset_by_dte": {}}, True)) is None
    and m.cfg["atm_offset"] == -2 and m.cfg["atm_offset_by_dte"] == SUGGESTED)


def _boom():
    raise RuntimeError("disk")


chk("TC-VET-0387 failed read changes nothing", L.sync_strike_offsets(m, _boom) is None
    and m.cfg["atm_offset_by_dte"] == SUGGESTED)
chk("TC-VET-0387 non-dict read changes nothing", L.sync_strike_offsets(m, lambda: (None, False)) is None)
ch = L.sync_strike_offsets(m, lambda: ({"atm_offset": -2, "atm_offset_by_dte": {}}, False))
chk("TC-VET-0387 switching it off is followed", ch is not None and m.cfg["atm_offset_by_dte"] == {}
    and strike_off(m, "CE", days[5]) == -2, ch)

print("── live default ──")
from app.config.strategy_loader import DEFAULT_STRATEGY_CONFIGS as _D  # noqa: E402
chk("TC-VET-0388 VET_V1 default is Suggested (0:0, 4+:-3) with atm_offset -1 and a ₹4 wing",
    _D["VET_V1"].get("atm_offset_by_dte") == SUGGESTED and _D["VET_V1"].get("atm_offset") == -1
    and float(_D["VET_V1"].get("hedge_max_premium")) == 4.0 and _D["VET_V1"].get("hedge_enabled") is True)
# ── VET_ED31_20261213 ──
chk("TC-VET-0402 VET_V1 default caps entries at 2 a day and takes no new entry from 14:30 (Edition 3.1), guard ON",
    int(_D["VET_V1"].get("max_trades_per_day") or 0) == 2 and _D["VET_V1"].get("entry_cutoff") == "14:30"
    and _D["VET_V1"].get("flip_guard_enabled") is True and _D["VET_V1"].get("atm_offset_by_dte") == SUGGESTED)

if F:
    print(f"\n{F} of {N[0]} FAILED")
    sys.exit(1)
print(f"\nALL {N[0]} VET STRIKE-BY-DTE LIVE CHECKS PASSED")
