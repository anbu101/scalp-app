#!/usr/bin/env python3
# backend/app/trust/test_trust_parity.py — ── TRUST_PARITY_20261217 ── (TD-278) TC-TRUST-0081…0086
#
# Parity's part of the backtest-trust bridge: a missing exit price is never an exit at ₹0, an exit at ₹0 is a
# price, the Velvet wing is exposed, run_day takes injected legs and settings, and the daily card shows LIVE
# columns only where this machine has a LIVE book.
#
#   python3 backend/app/trust/test_trust_parity.py
import os
import sys
import tempfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(tempfile.mkdtemp(prefix="trust_parity_test_"))
os.environ["HOME"] = str(ROOT)
os.environ["USERPROFILE"] = str(ROOT)
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from app.parity import parity_core as PC  # noqa: E402

IST = timezone(timedelta(hours=5, minutes=30))
FAILS, PASSES = [], [0]


def check(tc, name, cond, detail=""):
    if cond:
        PASSES[0] += 1
        print(f"  ok   {tc} {name}")
    else:
        FAILS.append(f"{tc} {name}")
        print(f"  FAIL {tc} {name}  -> {str(detail)[:400]}")


D = date(2026, 12, 16)


def ts(hm):
    return int(datetime.fromisoformat(f"2026-12-16 {hm}").replace(tzinfo=IST).timestamp())


SYM = "NIFTY26D2226000PE"
RAW = [
    {"book": "LIVE", "symbol": SYM, "short": True, "qty": 65, "entry": 100.0, "exit": None,
     "entry_ts": ts("10:00"), "exit_ts": ts("10:30"), "reason": "SL", "open": False},
    {"book": "LIVE", "symbol": "NIFTY26D2225500PE", "short": False, "qty": 65, "entry": 2.0, "exit": 0.0,
     "entry_ts": ts("10:00"), "exit_ts": ts("10:30"), "reason": "EOD", "open": False},
    {"book": "LIVE", "symbol": "NIFTY26D2226100PE", "short": True, "qty": 65, "entry": 80.0, "exit": None,
     "entry_ts": ts("11:00"), "exit_ts": None, "reason": None, "open": True}]

print("missing exit price")
legs, warns = PC.app_legs("TMA_V2", D, raw=RAW)
by = {l["symbol"]: l for l in legs}
check("TC-TRUST-0081", "a closed leg with no exit price has no price and no P/L (it was an exit at ₹0: +₹6,500)",
      by[SYM]["exit"] is None and PC._pnl(by[SYM]) is None and by[SYM]["open"] is False, by[SYM])
check("TC-TRUST-0081", "a note names the leg and says its P/L is left out",
      any("no exit price" in w and SYM in w for w in warns), warns)
check("TC-TRUST-0081", "an exit the app booked AT ₹0 stays a price",
      by["NIFTY26D2225500PE"]["exit"] == 0.0 and PC._pnl(by["NIFTY26D2225500PE"]) == -130.0)
check("TC-TRUST-0081", "an open leg is still open, with no note about it",
      by["NIFTY26D2226100PE"]["open"] is True and by["NIFTY26D2226100PE"]["exit"] is None
      and not any("NIFTY26D2226100PE" in w for w in warns))
rows = PC.match([], [l for l in legs if not l["open"]])
summ = PC.summarise(rows)
check("TC-TRUST-0081", "the day's app P/L counts only the legs with a price", summ["app_pnl"] == -130.0, summ)

print("backtest exit at zero")
b0 = PC.norm_bt({"tradingsymbol": SYM, "direction": "BUY", "qty": 65, "entry_ts": 1, "exit_ts": 2,
                 "entry_price": 3.0, "exit_price": 0.0, "exit_reason": "EOD"})
check("TC-TRUST-0082", "a backtest exit at ₹0 is a price (it was read as no exit)", b0["exit"] == 0.0 and PC._pnl(b0) == -195.0, b0)
b1 = PC.norm_bt({"tradingsymbol": SYM, "direction": "SELL", "qty": 65, "entry_ts": 1, "entry_price": 3.0,
                 "exit_price": None})
check("TC-TRUST-0082", "a backtest leg with no exit has none", b1["exit"] is None and PC._pnl(b1) is None)

print("the Velvet wing")
from app.backtest.ic.backtest_ic_runner import ICTrade  # noqa: E402
import dataclasses  # noqa: E402

names = {f.name for f in dataclasses.fields(ICTrade)}
check("TC-TRUST-0083", "the trade row can carry the folded wing, and has no field named hedge_symbol",
      {"wing_symbol", "wing_entry_price", "wing_exit_price", "wing_gross", "wing_charges"} <= names
      and "hedge_symbol" not in names)
req = {f.name: (0 if f.type in ("int", "float") else "x") for f in dataclasses.fields(ICTrade)
       if f.default is dataclasses.MISSING and f.default_factory is dataclasses.MISSING}
t_plain = ICTrade(**{**req, "tradingsymbol": SYM, "direction": "SELL", "entry_ts": 1, "exit_ts": 2,
                     "entry_price": 60.0, "exit_price": 80.0, "qty": 65})
check("TC-TRUST-0083", "a row without a wing says nothing about one",
      t_plain.wing_symbol is None and "wing" not in PC.norm_bt(t_plain))
t_w = dataclasses.replace(t_plain, wing_symbol="NIFTY26D2226300CE", wing_entry_price=3.9, wing_exit_price=4.35,
                          wing_gross=29.25, wing_charges=47.86)
w = PC.norm_bt(t_w).get("wing")
check("TC-TRUST-0083", "parity's leg carries the wing's contract, prices, gross and charges",
      w == {"symbol": "NIFTY26D2226300CE", "entry": 3.9, "exit": 4.35, "gross": 29.25, "charges": 47.86}, w)
src = (Path(PC.__file__).resolve().parents[1] / "backtest" / "vet" / "backtest_vet_runner.py").read_text(encoding="utf-8")
check("TC-TRUST-0083", "the Velvet runner fills the wing on its one row per position, real or modelled",
      src.count("**_wing,") == 1 and '"wing_symbol": pos.hedge_symbol' in src and '_wing = {}' in src)
from app.trust import trust_replay as TR  # noqa: E402
check("TC-TRUST-0083", "the trust replay keeps the wing", "wing" in TR.EXTRA)

print("injected legs and settings")
seen = {"own_cfg": 0, "prov": []}
_cf, _fl = PC.config_for, None


def _own(*a, **k):
    seen["own_cfg"] += 1
    return None, []


def provider(day, sid, until=None):
    seen["prov"].append((day, sid, until))
    return None, ["settings injected"]


PC.config_for = _own
try:
    import app.api.fleet_today_routes as F
    _fl = F._legs_for
    F._legs_for = lambda *a, **k: (_ for _ in ()).throw(AssertionError("this machine's own store was read"))
except Exception:
    F = None
try:
    res = PC.run_day("TMA_V2", D, book="LIVE", legs_raw=RAW, cfg_provider=provider)
    check("TC-TRUST-0084", "injected legs are compared; this machine's own trades are not read",
          res.get("app_fp") == PC.leg_fp([l for l in PC.app_legs("TMA_V2", D, raw=RAW)[0] if l["book"] == "LIVE"]), res)
    check("TC-TRUST-0084", "the injected settings are asked for the day, not this machine's recorder",
          seen["own_cfg"] == 0 and seen["prov"] and seen["prov"][0][1] == "TMA_V2" and seen["prov"][0][2] == D
          and "settings injected" in (res.get("notes") or []), seen)
    check("TC-TRUST-0084", "no settings from the provider: the day is not compared, and it says why",
          res.get("ok") is False and "no saved config" in str(res.get("error")))
    seen["prov"].clear()
    _sc, _tr = PC.session_calendar, PC.to_runner_config
    PC.session_calendar = lambda a, b: ["2026-12-15", "2026-12-16"]
    PC.to_runner_config = lambda sid, cfg, d: (dict(cfg), [])
    try:
        prov2 = lambda day, sid, until=None: ({"v": day.isoformat()}, [])   # noqa: E731
        variants, day_var = PC._day_variants("TMA_V2", date(2026, 12, 15), D, {"v": "2026-12-15"},
                                             {"v": "2026-12-15"}, [], cfg_provider=prov2)
        check("TC-TRUST-0084", "later days of a replay take their settings from the provider too",
              len(variants) == 2 and day_var == {"2026-12-16": 1} and seen["own_cfg"] == 0, (variants, day_var))
    finally:
        PC.session_calendar, PC.to_runner_config = _sc, _tr
    PC.config_for = lambda *a, **k: (seen.__setitem__("own_cfg", seen["own_cfg"] + 1), (None, []))[1]
    if F is not None:
        F._legs_for = lambda sid, warns: []
    r0 = PC.run_day("TMA_V2", D, book="PAPER")
    check("TC-TRUST-0085", "without injection run_day reads this machine's own settings, as before",
          seen["own_cfg"] >= 1 and r0.get("ok") is False)
finally:
    PC.config_for = _cf
    if F is not None and _fl is not None:
        F._legs_for = _fl

print("the daily card")
try:
    import matplotlib
    matplotlib.use("Agg")
    from matplotlib.axes import Axes
    from app.parity import parity_card as CARD
    texts = []
    _text = Axes.text

    def spy(self, x, y, s, *a, **k):
        texts.append(str(s))
        return _text(self, x, y, s, *a, **k)

    Axes.text = spy
    try:
        base = {"name": "Velvet", "verdict": "✓ match", "live_verdict": "", "ok": True, "d_entry": 0.0, "d_exit": 0.0,
                "bt": 100.0, "paper": 90.0, "live": None, "slip": None, "slip_n": 0}
        hist = {"name": "Velvet", "days": 3, "matched": 3, "d_entry": 0.0, "bt": 300.0, "paper": 280.0, "live": None,
                "gap_p": -20.0, "gap_l": None, "slip": None}
        png = CARD._render({"day": "2026-12-16", "today": [base], "hist": [hist], "hist_days": 3})
        t_no = list(texts)
        texts.clear()
        png2 = CARD._render({"day": "2026-12-16", "today": [dict(base, live=80.0, live_verdict="✓ match", slip=12.0, slip_n=2)],
                             "hist": [dict(hist, live=250.0, gap_l=-50.0, slip=30.0)], "hist_days": 3})
        t_live = list(texts)
    finally:
        Axes.text = _text
    check("TC-TRUST-0086", "no LIVE book on this machine: the card is Backtest · Paper, with no Live or slippage column",
          png and "Backtest · Paper" in t_no and "Live" not in t_no and "Σ Live" not in t_no
          and "Slippage" not in t_no and "Σ Slippage" not in t_no and "vs Backtest" in t_no, t_no)
    check("TC-TRUST-0086", "the paper gap is still shown, and the footnote points to the trust line",
          any("₹" in s and "10" in s for s in t_no) and any("Real trades against the backtest" in s for s in t_no))
    check("TC-TRUST-0086", "a machine with a LIVE book keeps every column as before",
          png2 and "Backtest · Paper · Live" in t_live and "Live" in t_live and "Σ Live" in t_live
          and "Slippage" in t_live and any(s.startswith("L ") for s in t_live), t_live)
except ImportError as e:
    print(f"  skip TC-TRUST-0086 (matplotlib not available here: {e})")

import shutil  # noqa: E402
shutil.rmtree(ROOT, ignore_errors=True)
print(f"\n{PASSES[0]} passed, {len(FAILS)} failed")
if FAILS:
    for f in FAILS:
        print("  FAILED:", f)
    sys.exit(1)
print("ALL PASSED")
