#!/usr/bin/env python3
# backend/app/parity/test_emc_parity.py
#
# ── EMBER_F_20270101 ── (TD-438) TC-EMF-0570…0580, 0583…0586: the new Ember in the evening's comparison with the backtest, on a made-up market of NIFTY
# and Sensex (fixture_snx.py) through its real runner: NIFTY days, Sensex's expiry days, the settings the app ran with, days whose
# candles are not on this computer, and a day from before the new rules.
# Throw-away HOME; nothing is sent; no network.
#   python3 scripts/run_suites.py backend/app/parity/test_emc_parity.py
import hashlib
import os
import shutil
import sqlite3
import sys
import tempfile
from datetime import date, datetime, timedelta
from pathlib import Path

TMP = Path(tempfile.mkdtemp(prefix="emc_parity_test_"))
os.environ["HOME"] = os.environ["USERPROFILE"] = str(TMP / "home")
(TMP / "home").mkdir()
for _v in ("SCALP_APP_HOME", "DB_PATH", "SCALP_DATA_DIR", "SCALP_SUPERVISED"):
    os.environ.pop(_v, None)
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from app.parity import parity_core as PC                                 # noqa: E402
from app.parity import vps_parity as VP                                  # noqa: E402
from app.backtest.emc import ember_runner as RUN                         # noqa: E402
from app.backtest.snx import fixture_snx as FX                           # noqa: E402
from app.backtest.snx import sphinx_data as SD                           # noqa: E402
from app.config.strategy_loader import ember_settings                    # noqa: E402

FAILS, PASSES = [], [0]


def check(tc, name, cond, detail=""):
    """cond: a value, or a function; one that breaks is a failure of this case only."""
    try:
        ok = bool(cond() if callable(cond) else cond)
    except Exception as e:
        ok, detail = False, f"{type(e).__name__}: {e} · {detail}"
    PASSES[0] += ok
    print(f"  {'PASS' if ok else 'FAIL'}  {tc} {name}" + ("" if ok else f"  [{str(detail)[:900]}]"))
    if not ok:
        FAILS.append(tc)


def safe(fn, *a, **k):
    try:
        return fn(*a, **k)
    except Exception as e:
        return {"broke": f"{type(e).__name__}: {e}", "rows": [], "summary": {}}


def raw(t, book="LIVE", **o):
    """A backtest trade as the app would have stored it."""
    return {"symbol": t.symbol, "short": False, "qty": t.qty, "entry_ts": t.entry_ts + 2, "exit_ts": t.exit_ts + 2,
            "entry": t.entry_price, "exit": t.exit_price, "reason": t.exit_reason, "book": book, "open": False, **o}


OLD = {"trade_execution_mode": "LIVE", "lots": 1, "ema_fast": 7, "ema_slow": 20, "sel_prem_min": 150, "sel_prem_max": 200, "sl_pts": 31}
LIVE = {**ember_settings({"edition": "F", "trade_execution_mode": "LIVE", "lots": 1}), "paper_lots": {"lots": 2}}
ist = lambda ts: datetime.fromtimestamp(ts, PC.IST)                                         # noqa: E731
given = lambda cfg: (lambda d, sid, until=None: (dict(cfg) if cfg else None, []))           # noqa: E731

print("── which candles a day needs")
stores = lambda d, cfg: safe(lambda: PC.stores_of("EMC_V1", d, given(cfg)))                 # noqa: E731
thu, tue, wed = date(2026, 12, 31), date(2026, 12, 29), date(2026, 12, 30)                  # Sensex's own expiry day, NIFTY's, a day between
got = {"thu": stores(thu, LIVE), "tue": stores(tue, LIVE), "wed": stores(wed, LIVE), "thu, switch off": stores(thu, {**LIVE, "sensex_expiry_on": False})}
check("TC-EMF-0570", "Ember is compared: on the day Sensex's own weekly contract ends with Sensex's candles, on every other day (and with that switch off) with NIFTY's",
      PC.SUPPORTED.get("EMC_V1") == "Ember" and got == {"thu": ("S",), "tue": ("N",), "wed": ("N",), "thu, switch off": ("N",)}, got)
from app.utils import market_hours as MH                                                    # noqa: E402
real = MH.is_trading_day
MH.is_trading_day = lambda d=None: d != thu and real(d)
moved = (stores(wed, LIVE), stores(tue, LIVE))
MH.is_trading_day = lambda d=None: d not in (thu, wed) and real(d)
both = stores(tue, LIVE)
MH.is_trading_day = real
check("TC-EMF-0571", "a holiday on that day moves it to the session before; a day on which both contracts end is a NIFTY day", moved == (("S",), ("N",)) and both == ("N",), (moved, both))
check("TC-EMF-0572", "a day with the settings from before the new rules, or without any, is replayed as before: out of the NIFTY day pack; the other strategies as they were",
      stores(thu, OLD) == () == stores(thu, None) and PC.stores_of("SNX_V1", thu) == PC.OWN_STORES["SNX_V1"] and PC.stores_of("VET_V1", thu) == ()
      and "fill_moment" not in PC.to_runner_config("EMC_V1", LIVE, thu)[0], (stores(thu, OLD), stores(thu, None)))

print("── through its own runner")
BT = TMP / "bt"
M = FX.market(BT)
DB = M["db"]
SD.NIFTY_EARLY_DAYS, SD.RECORDER_FROM, SD.NOT_MONTHLY = M["early"], FX.REC_FROM, frozenset((FX.BAD_MONTHLY,))
DAYS = [d for d in FX.sessions() if d != FX.SHORT]
PC.session_calendar = lambda a, b: [d.isoformat() for d in DAYS] + [(DAYS[-1] + timedelta(days=3)).isoformat()]


def emc(a, b, cfg=LIVE, db=DB):
    return RUN.run_ember_backtest(db_path=db, strategy_id="EMC_V1", underlying="", date_from=a, date_to=b, config_override=cfg)


full = emc(DAYS[0], DAYS[-1])["trades"]                     # fills ember_lines.db, as a backtest on the page does
by = {}
for t in full:
    by.setdefault(ist(t.entry_ts).date(), []).append(t)
n_days = [d for d in by if by[d][0].underlying == "NIFTY"]
s_days = [d for d in by if by[d][0].underlying == "SENSEX"]
sha = lambda p: hashlib.sha256(Path(p).read_bytes()).hexdigest()                            # noqa: E731
before = {p: sha(p) for p in BT.rglob("*.db")}


def day(d, cfg=LIVE, app=None, db=DB):
    return safe(PC.run_day, "EMC_V1", d, "LIVE", main_path=db, legs_raw=[raw(t) for t in (by[d] if app is None else app)], cfg_provider=given(cfg))


def verdict(r):
    return (r.get("summary") or {}).get("verdict")


res = {d: day(d) for d in n_days + s_days}
check("TC-EMF-0573", f"{len(n_days)} NIFTY days and {len(s_days)} expiry days of Sensex on which the app did what the backtest does show no difference",
      len(n_days) >= 5 and len(s_days) >= 2 and all(r["ok"] and verdict(r) == "match" and r["summary"]["paired"] == len(by[d]) for d, r in res.items()),
      lambda: {str(d): verdict(r) or r for d, r in res.items()})
S1 = s_days[-1]
gone = day(S1, app=[])
check("TC-EMF-0574", "a trade of Sensex that only the backtest has is shown as missed by the app",
      lambda: verdict(gone) == "trades differ" and {r["bt"]["symbol"] for r in gone["rows"] if r["status"] == "MISSED"} == {t.symbol for t in by[S1]}, gone)
said = lambda r: sum("one Ember trade in ten" in x for x in r.get("notes") or [])          # noqa: E731
told = VP.message("Machine 2", S1, [{**gone, "machine": 2}])
snx = VP.message("Machine 2", S1, [{**gone, "strategy_id": "SNX_V1", "name": "Sphinx", "notes": []}])
check("TC-EMF-0583", "a day with a trade that only one side has says, once, that about one Ember trade in ten differs and why, on the Parity page and in the evening message; "
      "a day without a difference and another strategy do not",
      lambda: said(gone) == 1 and not any(said(r) for r in res.values()) and told.count("one Ember trade in ten") == 1 and "Ember: backtest " in told
      and "one Ember trade in ten" not in snx and len(told) <= 960, (gone.get("notes"), told, snx))
leg = by[S1][0].leg
off = [t for t in emc(S1, S1, {**LIVE, f"{leg}_on": False})["trades"]]
alone = day(S1, {**LIVE, "sensex_expiry_on": False}, app=[t for t in emc(S1, S1, {**LIVE, "sensex_expiry_on": False})["trades"]])
check("TC-EMF-0575", "the replay runs with the settings the app had: a way in that was switched off, NIFTY on Sensex's expiry day, no trades on a day of 0 lots",
      lambda: verdict(day(S1, {**LIVE, f"{leg}_on": False}, app=off)) in ("match", "no trades on either side") and len(off) < len(by[S1])
      and verdict(alone) in ("match", "no trades on either side") and not any("SENSEX" in str(r) for r in alone["rows"])
      and verdict(day(S1, {**LIVE, "dte_lot_mult": {"0": 0}}, app=[])) == "no trades on either side", (verdict(alone), len(off), len(by[S1])))
check("TC-EMF-0576", "the price stores and Ember's memory of the option chains are the same bytes after the comparisons",
      {p: sha(p) for p in BT.rglob("*.db")} == before and (BT / "ember_lines.db").is_file(), "a store was written")

print("── what the app's own trades tell and the stored settings do not")
tn = by[n_days[-1]][0]                                      # (NIFTY has no trade of its own on those days of the made-up market: one is put there)
shift = PC.day_start(S1) - PC.day_start(ist(tn.entry_ts).date())
app_n = [raw(tn, leg=tn.leg, entry_ts=tn.entry_ts + shift + 2, exit_ts=tn.exit_ts + shift + 2)]
f0 = safe(PC.run_day, "EMC_V1", S1, "LIVE", main_path=DB, legs_raw=app_n, cfg_provider=given(LIVE))
check("TC-EMF-0584", "Sensex could not be read on its expiry day and the app traded NIFTY: it is compared with the backtest on NIFTY, and that is said, in the evening message too; no trade of Sensex is called missed",
      lambda: f0["ok"] and (f0["summary"]["missed"], f0["summary"]["extra"]) == (0, 1) and not any("SENSEX" in str(r) for r in f0["rows"])
      and sum("traded NIFTY" in n for n in f0["notes"]) == 1 and not any("traded NIFTY" in n for r in res.values() for n in r["notes"])
      and VP.message("Machine 2", S1, [{**f0, "machine": 2}]).count("the app traded NIFTY, as it does when it cannot read Sensex") == 1, f0)
app_s = [raw(t, leg=t.leg) for t in by[S1]]
f1 = safe(PC.run_day, "EMC_V1", S1, "LIVE", main_path=DB, legs_raw=app_s, cfg_provider=given(OLD))
old_leg = [{**x, "leg": ""} for x in app_s]
f2 = safe(PC.run_day, "EMC_V1", S1, "LIVE", main_path=DB, legs_raw=old_leg, cfg_provider=given(OLD))
check("TC-EMF-0585", "the update came in the morning, after the day's settings were stored: trades with a way in of the new rules are compared by the new rules; "
      "trades without one are of the old rules, as before",
      lambda: f1["ok"] and verdict(f1) == "match" and f1["summary"]["paired"] == len(app_s) and sum("before Ember's new rules" in n for n in f1["notes"]) == 1
      and not any("before Ember's new rules" in n for n in f2.get("notes") or []) and verdict(f2) != "match", (f1, f2.get("error")))
K1 = next(d for d in n_days if d != DAYS[-1] and DAYS[DAYS.index(d) + 1] in by)
K2 = DAYS[DAYS.index(K1) + 1]
late = [raw(t, leg=t.leg) for t in by[K1][:-1]] + [raw(by[K1][-1], leg=by[K1][-1].leg, exit_ts=PC.day_start(K2) + (9 * 60 + 16) * 60 + 3)] + [raw(t, leg=t.leg) for t in by[K2]]
f3 = safe(PC.run_day, "EMC_V1", K2, "LIVE", main_path=DB, legs_raw=late, cfg_provider=given(LIVE))
check("TC-EMF-0586", "an option that stayed overnight because the app was closed is a difference with another reason: the sentence about one trade in ten is left out",
      lambda: f3["ok"] and verdict(f3) != "match" and any("carried in" in n for n in f3["notes"]) and said(f3) == 0, f3)

print("── candles that are not on this computer")


def without(name, file, d):
    """The stores of a computer that never had one day: neither its candles nor Ember's memory of it."""
    to = TMP / name
    shutil.copytree(BT, to, ignore=shutil.ignore_patterns("ember_lines*"))
    c = sqlite3.connect(to / file)
    t = "bt_c1m" if c.execute("SELECT 1 FROM sqlite_master WHERE name='bt_c1m'").fetchone() else "backtest_candles_1m"
    c.execute(f"DELETE FROM {t} WHERE ts>=? AND ts<?", (PC.day_start(d), PC.day_start(d) + 86400))
    c.commit()
    c.close()
    return str(to / "backtest.db")


NO_S = without("no_sensex", "corpus/SENSEX.db", S1)
p0 = day(S1, db=NO_S)
check("TC-EMF-0577", "Sensex's expiry day without Sensex's candles here is \"cannot be compared yet\", with the reason, and shows no difference",
      lambda: p0["ok"] is False and p0["pending"] is True and "Sensex candles of" in p0["error"] and "rows" not in p0 and PC.line_for({**p0}) == "Ember (live) — not compared yet", p0)
N1 = next(d for d in n_days if d < date(2024, 8, 5))
p1 = day(N1, db=without("no_sensex_n", "corpus/SENSEX.db", N1))
check("TC-EMF-0578", "on a day it trades NIFTY it does not wait for Sensex's candles", lambda: p1["ok"] and verdict(p1) == "match", p1)
N2 = n_days[-1]
hole = DAYS[DAYS.index(N2) - 25]
p2 = day(N2, app=[], db=without("no_nifty", "backtest.db", hole))
check("TC-EMF-0579", "a difference on a day whose earlier days have holes is not shown either: Ember reads each day against the 30 before it",
      lambda: p2.get("pending") is True and "the NIFTY candles of" in p2["missing"] and f"{hole:%d %b}" in p2["missing"] and "Ember reads each day against the 30 before it" in p2["missing"], p2)


class Held:
    """The copy of another computer, as far as vps_parity.compare asks it."""
    legs, tree = {"EMC_V1": [raw(t) for t in by[S1]]}, TMP

    def settings(self, d, sid, until=None):
        return dict(LIVE), []

    def fingerprint(self, *a):
        return ""


VP._nifty_missing = lambda *a, **k: True
v0 = safe(VP.compare, Held(), "EMC_V1", S1, "LIVE", main_path=DB)
Held.settings = lambda self, d, sid, until=None: (dict(OLD), [])
v1 = safe(VP.compare, Held(), "EMC_V1", S1, "LIVE", main_path=DB)
check("TC-EMF-0580", "the VPS's day is compared from the same stores and does not wait for the NIFTY recorder's last pull; a day of the old rules does",
      lambda: v0["ok"] and verdict(v0) == "match" and v1["pending"] is True, (verdict(v0) or v0, v1))

print(f"\n{PASSES[0]} passed, {len(FAILS)} failed")
shutil.rmtree(TMP, ignore_errors=True)
sys.exit(1 if FAILS else 0)
