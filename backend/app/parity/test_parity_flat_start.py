# backend/app/parity/test_parity_flat_start.py
#
# ── PARITY_FLAT_START_20261221 ── (DEF-233, TD-317) TC-PAR-0173…0184
# Velvet 21 Dec 2026: "✗ 1 extra", app −₹55,152.50 against a backtest ₹0. The replay began FLAT on 18 Dec
# (the entry day of the 25900PE carried into the 21st) although the app already held 25750PE from 17 Dec,
# whose own chain began on 16 Dec. The legs below are that week's PAPER book as the app stored it.
# The replay and the day pack are stubbed: the stub trades as the real runner did on Anbu's Mac
# (from 18 Dec, flat: the start entry + the 09:24 flip use the cap of 2 and the 11:04 flip into 25900PE is
# blocked; from 17 Dec or earlier, the same trades as the app). The runner side is test_vet_start_uncapped.py.
#   cd backend && PYTHONPATH=$PWD python3 app/parity/test_parity_flat_start.py
import os
import sys
import tempfile
from datetime import date

TMP = tempfile.mkdtemp(prefix="parity_flat_start_")
os.environ["HOME"] = TMP
from app.recorder import rec_db as RD                     # noqa: E402
from app.parity import parity_core as PC                  # noqa: E402
import app.api.fleet_today_routes as F                    # noqa: E402

FAILS, PASSES = [], [0]


def check(name, cond, detail=""):
    if cond:
        PASSES[0] += 1
        print(f"  PASS  {name}")
    else:
        FAILS.append(name)
        print(f"  FAIL  {name}  [{str(detail)[:400]}]")


def T(dd, hh=0, mm=0):
    return PC.day_start(date(2026, 12, dd)) + hh * 3600 + mm * 60


def D(dd):
    return date(2026, 12, dd)


check("throw-away HOME in force", str(RD.db_path()).startswith(TMP), RD.db_path())


def leg(sym, short, et, xt, entry, ex, reason="FLIP", book="PAPER", open_=False):
    return {"symbol": sym, "short": short, "qty": 650, "entry_ts": et, "exit_ts": xt, "entry": entry,
            "exit": ex, "reason": None if open_ else reason, "book": book, "open": open_}


# Velvet's PAPER book, 15–21 Dec 2026 (sold leg + its wing; the 15 Dec chain ended on that day's flip)
WEEK = [
    leg("NIFTY26D1525850CE", True, T(15, 11, 4), T(15, 11, 34), 59.6, 84.8),
    leg("NIFTY26D2225650CE", True, T(16, 9, 19), T(17, 11, 54), 319.3, 149.35),
    leg("NIFTY26D2227050CE", False, T(16, 9, 19), T(17, 11, 54), 3.55, 1.9),
    leg("NIFTY26D2225750PE", True, T(17, 11, 54), T(18, 9, 24), 217.7, 245.5),
    leg("NIFTY26D2224700PE", False, T(17, 11, 54), T(18, 9, 24), 4.0, 3.1),
    leg("NIFTY26D2225400CE", True, T(18, 9, 24), T(18, 11, 4), 256.2, 395.95),
    leg("NIFTY26D2226450CE", False, T(18, 9, 24), T(18, 11, 4), 3.85, 3.65),
    leg("NIFTY26D2225900PE", True, T(18, 11, 4), T(21, 9, 19), 205.0, 289.85),
    leg("NIFTY26D2224950PE", False, T(18, 11, 4), T(21, 9, 19), 3.85, 2.05),
    leg("NIFTY26D2225600CE", True, T(21, 9, 19), None, 110.35, None, open_=True),
    leg("NIFTY26D2226200CE", False, T(21, 9, 19), None, 4.0, None, open_=True),
]
RAW = list(WEEK)
F._legs_for = lambda sid, warns: [dict(x) for x in RAW]

print("── flat_start walks the chain of carries back")
d, held = PC.flat_start("VET_V1", D(18), "PAPER", D(14), WEEK)
check("TC-PAR-0173 from 18 Dec (holding 17 Dec's 25750PE, itself a flip of 16 Dec's 25650CE) → 16 Dec, "
      "the last morning with no position", (d, held) == (D(16), False), (d, held))
d, held = PC.flat_start("VET_V1", D(16), "PAPER", D(9), WEEK)
check("TC-PAR-0174 a day the app began with no position is its own start", (d, held) == (D(16), False), (d, held))
d, held = PC.flat_start("VET_V1", D(18), "PAPER", D(17), WEEK)
check("TC-PAR-0175 the walk stops at the floor (MAX_CARRY_DAYS) and says a position was still held there",
      (d, held) == (D(17), True), (d, held))
d, held = PC.flat_start("VET_V1", D(18), "LIVE", D(14), WEEK)
check("TC-PAR-0176 another book's carry does not pull the replay back", (d, held) == (D(18), False), (d, held))

SEEN = []


def _bt(sym, et, xt, entry, ex, reason="FLIP"):
    typ = sym[-2:]
    return {"symbol": sym, "side": "SELL", "type": typ, "strike": float(sym[-7:-2]), "qty": 650, "entry_ts": et,
            "exit_ts": xt, "entry": entry, "exit": ex, "reason": reason, "synthetic": False, "wing_modelled": False}


def fake_replay(sid, d, pack, cfg, d_from=None, summary_out=None):
    """Trades as the real VET runner did on 21 Dec's data (max_trades_per_day 2)."""
    SEEN.append({"d_from": d_from, "uncapped": bool(cfg.get("parity_start_uncapped"))})
    out = []
    if d_from <= D(16):
        out.append(_bt("NIFTY26D2225650CE", T(16, 9, 19), T(17, 11, 59), 319.3, 157.8))
    if d_from == D(17):
        out.append(_bt("NIFTY26D2225400CE", T(17, 9, 19), T(17, 11, 59), 251.0, 315.9))   # VET·START
    if d_from <= D(17):
        out.append(_bt("NIFTY26D2225750PE", T(17, 11, 59), T(18, 9, 24), 206.95, 245.5))
    else:
        out.append(_bt("NIFTY26D2225750PE", T(18, 9, 19), T(18, 9, 24), 228.85, 245.5))     # VET·START
    out.append(_bt("NIFTY26D2225400CE", T(18, 9, 24), T(18, 11, 4), 256.2, 394.75))
    if d_from <= D(17) or cfg.get("parity_start_uncapped"):
        out.append(_bt("NIFTY26D2225900PE", T(18, 11, 4), T(21, 9, 19), 205.0, 289.85))
    out.append(_bt("NIFTY26D2225600CE", T(21, 9, 19), T(21, 15, 29), 110.35, 66.45, "RANGE_END_OPEN"))
    return out


def fake_pack(d, main_path=None, d_from=None, **k):
    p = os.path.join(TMP, "pack.db")
    open(p, "w").close()
    return p, {"day_spot_bars": 375, "option_rows": 10, "special_days": []}


def cfg_provider(day, sid, until=None):
    return {"quantity": {"lots": 10}, "max_trades_per_day": 2, "eod_square": False}, []


PC.replay, PC.build_pack = fake_replay, fake_pack

print("── 21 Dec is replayed from the last flat morning")
SEEN.clear()
r = PC.run_day("VET_V1", D(21), "PAPER", cfg_provider=cfg_provider)
rows = {x["status"]: x for x in r.get("rows", [])}
pe = [x for x in r.get("rows", []) if (x.get("app") or {}).get("symbol") == "NIFTY26D2225900PE"]
check("TC-PAR-0177 replayed from 16 Dec: the carried 25900PE is MATCHED, backtest −55,152.50 = app, nothing extra "
      "(was '✗ 1 extra', backtest ₹0)",
      r.get("ok") and r["replayed_from"] == "2026-12-16" and pe and pe[0]["status"] == "MATCHED"
      and pe[0]["bt_pnl"] == pe[0]["app_pnl"] == -55152.5 and r["summary"]["extra"] == 0
      and r["summary"]["verdict"] == "match", (r.get("error"), r.get("replayed_from"), r.get("summary")))
nn = " ".join(r.get("notes") or [])
check("TC-PAR-0178 …the notes say the app already held a position on 18 Dec's morning and the replay starts on 16 Dec",
      "already held a position on the morning of 2026-12-18" in nn and "replayed from 2026-12-16" in nn, r.get("notes"))
check("TC-PAR-0179 …within the limit the runner is not told to leave its start entry uncapped",
      SEEN and not any(s["uncapped"] for s in SEEN) and all(s["d_from"] == D(16) for s in SEEN), SEEN)

print("── a chain longer than MAX_CARRY_DAYS")
_mcd = PC.MAX_CARRY_DAYS
PC.MAX_CARRY_DAYS = 4                                      # floor = 17 Dec: the walk cannot reach 16 Dec
SEEN.clear()
r = PC.run_day("VET_V1", D(21), "PAPER", cfg_provider=cfg_provider)
pe = [x for x in r.get("rows", []) if (x.get("app") or {}).get("symbol") == "NIFTY26D2225900PE"]
check("TC-PAR-0180 cut at 17 Dec: the runner leaves the start entry out of the daily cap, the 11:04 flip "
      "is taken and 25900PE matches",
      r.get("ok") and r["replayed_from"] == "2026-12-17" and SEEN and all(s["uncapped"] for s in SEEN)
      and pe and pe[0]["status"] == "MATCHED"
      and "more than 4 days back — the backtest starts that day flat" in " ".join(r["notes"]),
      (r.get("error"), r.get("replayed_from"), SEEN, r.get("notes")))
SEEN.clear()
PC.run_day("IC_V2", D(21), "PAPER", cfg_provider=lambda day, sid, until=None: ({"legs": [{"lots": 1}]}, []))
check("TC-PAR-0181 …only Velvet's runner gets that switch (another strategy's config is unchanged)",
      SEEN and not any(s["uncapped"] for s in SEEN), SEEN)
PC.MAX_CARRY_DAYS = _mcd

print("── failures and other sources")
_fs = PC.flat_start


def _boom(*a, **k):
    raise RuntimeError("store unreadable")


PC.flat_start = _boom
SEEN.clear()
r = PC.run_day("VET_V1", D(21), "PAPER", cfg_provider=cfg_provider)
check("TC-PAR-0182 the carry chain cannot be read → replayed from the carried leg's entry day, as before, "
      "with a note (never a failed run)",
      r.get("ok") and r["replayed_from"] == "2026-12-18"
      and any("could not be read (RuntimeError)" in n for n in r["notes"]), (r.get("error"), r.get("notes")))
PC.flat_start = _fs
RAW[:] = []                                                # this machine's store holds none of them
SEEN.clear()
r = PC.run_day("VET_V1", D(21), "PAPER", legs_raw=[dict(x) for x in WEEK], cfg_provider=cfg_provider)
check("TC-PAR-0183 legs passed in (a VPS's book from its mirror) are walked, not this machine's store",
      r.get("ok") and r["replayed_from"] == "2026-12-16" and r["summary"]["extra"] == 0,
      (r.get("error"), r.get("replayed_from"), r.get("summary")))
RAW[:] = list(WEEK)
SEEN.clear()
r = PC.run_day("VET_V1", D(16), "PAPER", cfg_provider=cfg_provider)
check("TC-PAR-0184 a day with no position carried in is replayed on its own, with no note about a carry",
      r.get("ok") and r["replayed_from"] == "2026-12-16"
      and not any("carried in" in n or "already held" in n for n in r["notes"]), (r.get("error"), r.get("notes")))

print(f"\n{PASSES[0]} passed, {len(FAILS)} failed")
if FAILS:
    print("FAILED:", FAILS)
    sys.exit(1)
print("ALL PARITY FLAT-START CHECKS PASSED")
