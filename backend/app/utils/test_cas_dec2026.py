# backend/app/utils/test_cas_dec2026.py
#
# ── CAS_DEC2026_20261204 ── SEBI/NSE change to the closing auction, effective
# 2026-12-07: NFO trades to 15:45 (expiring contracts stop 15:30), cash trades
# to 15:30, the auction runs 15:31 → 15:38–15:40, expiring index F&O settle on
# the 15:00–15:30 VWAP. Checks the session clock (backend + frontend mirror),
# every constant that follows the NFO close, and expired-carry settlement.
#
#   cd backend && PYTHONPATH=$PWD python3 app/utils/test_cas_dec2026.py

import ast
import os
import re
import sys
from datetime import date, datetime, timedelta, timezone

import app.utils.market_hours as MH
import app.trading.expired_settle as ES

FAILS = []
IST = timezone(timedelta(hours=5, minutes=30))
APP = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))     # backend/app
REPO = os.path.dirname(os.path.dirname(APP))


def check(name, cond, detail=""):
    print(f"  {'PASS' if cond else 'FAIL'}  {name}" + (f"  [{detail}]" if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


def at(hm, d=date(2026, 12, 8)):          # Tue 8 Dec 2026: a trading day
    h, m = map(int, hm.split(":"))
    return lambda: datetime(d.year, d.month, d.day, h, m, tzinfo=IST)


def module_const(rel, name):
    """Value of a module-level constant, read from the source (no import side effects)."""
    tree = ast.parse(open(os.path.join(APP, rel), encoding="utf-8").read())
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for t in node.targets:
                names = [t] if isinstance(t, ast.Name) else list(getattr(t, "elts", []))
                vals = [node.value] if isinstance(t, ast.Name) else list(getattr(node.value, "elts", []))
                for n, v in zip(names, vals):
                    if isinstance(n, ast.Name) and n.id == name:
                        return eval(compile(ast.Expression(v), rel, "eval"))
    raise KeyError(f"{name} not in {rel}")


def with_clock(fn, hm, d=date(2026, 12, 8)):
    old = MH._now_ist
    MH._now_ist = at(hm, d)
    try:
        return fn()
    finally:
        MH._now_ist = old


# ── session clock ────────────────────────────────────────────────────────────
from datetime import time as T
check("TC-CAS-0001 NFO closes 15:45, expiring contracts 15:30, auction 15:30–15:40",
      MH.FNO_CLOSE == T(15, 45) and MH.FNO_EXPIRY_CLOSE == T(15, 30)
      and MH.CAS_START == T(15, 30) and MH.CAS_END == T(15, 40) and MH.CASH_CLOSE == T(15, 30),
      f"{MH.FNO_CLOSE} {MH.FNO_EXPIRY_CLOSE} {MH.CAS_START} {MH.CAS_END}")
check("TC-CAS-0002 the market is open at 15:44 and closed at 15:45",
      with_clock(MH.is_market_open, "15:44") and not with_clock(MH.is_market_open, "15:45"))
check("TC-CAS-0003 NIFTY is a traded index until 15:30 (open 15:29, not 15:30)",
      with_clock(MH.is_spot_continuous_session, "15:29")
      and not with_clock(MH.is_spot_continuous_session, "15:30"))
check("TC-CAS-0004 the closing-auction window is 15:30–15:40",
      not with_clock(MH.is_in_cas_window, "15:20") and with_clock(MH.is_in_cas_window, "15:30")
      and with_clock(MH.is_in_cas_window, "15:39") and not with_clock(MH.is_in_cas_window, "15:40"))
check("TC-CAS-0005 a weekend is closed at 15:44",
      not with_clock(MH.is_market_open, "15:44", date(2026, 12, 12)))

# ── frontend mirror ──────────────────────────────────────────────────────────
js = open(os.path.join(REPO, "frontend", "src", "marketSession.js"), encoding="utf-8").read()


def js_min(name):
    m = re.search(rf"export const {name}\s*=\s*(\d+)\s*\*\s*60\s*\+\s*(\d+)", js)
    return int(m.group(1)) * 60 + int(m.group(2)) if m else None


def mins(t):
    return t.hour * 60 + t.minute


check("TC-CAS-0006 the frontend session times equal the backend's",
      js_min("FNO_END_MIN") == mins(MH.FNO_CLOSE) and js_min("CAS_START_MIN") == mins(MH.CAS_START)
      and js_min("CAS_END_MIN") == mins(MH.CAS_END) and js_min("CASH_END_MIN") == mins(MH.CASH_CLOSE)
      and js_min("FNO_EXPIRY_END_MIN") == mins(MH.FNO_EXPIRY_CLOSE)
      and re.search(r'export const FNO_END_HM\s*=\s*"15:45"', js) is not None,
      f"{js_min('FNO_END_MIN')} {js_min('CAS_START_MIN')} {js_min('CAS_END_MIN')}")

# ── constants that follow the NFO close ──────────────────────────────────────
close = mins(MH.FNO_CLOSE)
check("TC-CAS-0007 dashboard, Telegram card and alert hours end at the 15:45 close",
      module_const("api/fleet_today_routes.py", "SESSION_CLOSE_MIN") == close
      and module_const("api/telegram_summary_card.py", "SESSION_CLOSE_MIN") == close
      and "555 <= t < 945" in open(os.path.join(APP, "api", "telegram_api.py"), encoding="utf-8").read())
check("TC-CAS-0008 the broker check runs until the 15:45 close",
      module_const("recon/recon_core.py", "WINDOW_TO") == close)
check("TC-CAS-0009 day-run strategies tear down after the close (15:50)",
      module_const("utils/day_cycle.py", "TEARDOWN_MIN") == 15 * 60 + 50)
h, m, s = module_const("engine/ic/ic_engine.py", "CARRY_COMMIT_HM_S")
check("TC-CAS-0010 Icarus commits its overnight carry at 15:45:30, after the close",
      (h, m, s) == (15, 45, 30) and h * 60 + m >= close, f"{(h, m, s)}")
_sched = open(os.path.join(APP, "services", "telegram_scheduler.py"), encoding="utf-8").read()
check("TC-CAS-0020 the Telegram daily and expiry cards go at 15:45, and the default schedule ends 15:50",
      re.search(r"SUMMARY_HOUR\s*=\s*15\b", _sched) is not None
      and re.search(r"SUMMARY_MINUTE\s*=\s*45\b", _sched) is not None
      and module_const("api/telegram_api.py", "_DEFAULT_SCHEDULE")["end"] == "15:50")


# ── expired-carry settlement ─────────────────────────────────────────────────
class FakeKite:
    def __init__(self, minute=None, day=None, raise_minute=False):
        self.minute, self.day, self.raise_minute = minute or [], day, raise_minute
        self.calls = []

    def historical_data(self, token, frm, to, interval):
        self.calls.append(interval)
        if interval == "minute":
            if self.raise_minute:
                raise RuntimeError("timeout")
            return self.minute
        return [{"date": datetime(frm.year, frm.month, frm.day, tzinfo=IST), "close": self.day}] \
            if self.day else []


def bars(d, closes, start=(15, 0), aware=True):
    out, t = [], datetime(d.year, d.month, d.day, *start, tzinfo=IST if aware else None)
    for c in closes:
        out.append({"date": t, "close": c})
        t += timedelta(minutes=1)
    return out


def run(exp, kite, rows=None, close_lookup=None):
    closed, stale, msgs = [], [], []
    rows = rows or [
        {"id": 1, "group_id": "g", "expiry": exp.isoformat(), "tradingsymbol": "NIFTY26D0824000CE",
         "strike": 24000, "instrument_type": "CE", "direction": "SELL", "entry_price": 50.0,
         "qty": 75, "mode": "PAPER"},
        {"id": 2, "group_id": "g", "expiry": exp.isoformat(), "tradingsymbol": "NIFTY26D0823800PE",
         "strike": 23800, "instrument_type": "PE", "direction": "SELL", "entry_price": 40.0,
         "qty": 75, "mode": "PAPER"}]
    rest = ES.settle_open_rows(
        sid="TMA_V2", rows=rows, kite=kite, today=exp + timedelta(days=1),
        close_fn=lambda r, **k: closed.append((r["id"], k["exit_price"])),
        stale_fn=lambda r, note: stale.append(r["id"]),
        alert=lambda msg, sev: msgs.append(msg), close_lookup=close_lookup)
    return closed, stale, msgs, rest


NEW, OLD = date(2026, 12, 8), date(2026, 12, 1)
# 30 bars 15:00–15:29 averaging 24050, plus an auction bar and a 14:59 bar that must be ignored
win = [24040.0] * 15 + [24060.0] * 15
k = FakeKite(minute=bars(NEW, [99999.0], (14, 59)) + bars(NEW, win) + bars(NEW, [1.0], (15, 30)), day=24200.0)
closed, stale, msgs, rest = run(NEW, k)
check("TC-CAS-0011 an expiry from 7 Dec settles on the 15:00–15:30 average, not the close",
      dict(closed) == {1: 50.0, 2: 0.0} and not stale and rest == [], repr(closed))
check("TC-CAS-0012 the message names the 15:00–15:30 average",
      msgs and "15:00–15:30 average 24,050.00" in msgs[0], msgs[0] if msgs else "")
check("TC-CAS-0013 minutes before 15:00 and from 15:30 are not in the average",
      ES.nifty_vwap_proxy_on(k, NEW) == 24050.0)

k2 = FakeKite(minute=bars(OLD, win), day=24200.0)
closed, stale, msgs, _ = run(OLD, k2)
check("TC-CAS-0014 an expiry before 7 Dec still settles on the official close",
      dict(closed) == {1: 200.0, 2: 0.0} and "minute" not in k2.calls
      and "NIFTY close 24,200.00" in msgs[0], repr((closed, k2.calls)))

closed, stale, msgs, _ = run(NEW, FakeKite(raise_minute=True, day=24200.0))
check("TC-CAS-0015 if the 15:00–15:30 minutes can't be read, the close is used and marked approximate",
      dict(closed) == {1: 200.0, 2: 0.0} and "approximate" in msgs[0], msgs[0] if msgs else "")

closed, stale, msgs, _ = run(NEW, FakeKite(minute=bars(NEW, win[:10]), day=None))
check("TC-CAS-0016 too few minutes and no close: legs marked STALE, never priced",
      closed == [] and sorted(stale) == [1, 2] and "unavailable" in msgs[0], repr((closed, stale)))

naive = FakeKite(minute=bars(NEW, win, aware=False))
check("TC-CAS-0017 Kite bars without a timezone are read as IST",
      ES.nifty_vwap_proxy_on(naive, NEW) == 24050.0)

closed, stale, msgs, _ = run(NEW, FakeKite(), close_lookup=lambda d: 23700.0)
check("TC-CAS-0018 a caller's own close lookup is still honoured",
      dict(closed) == {1: 0.0, 2: 100.0} and "NIFTY close 23,700.00" in msgs[0], repr(closed))

check("TC-CAS-0019 the settlement basis switches on 7 Dec 2026",
      ES.settle_basis(date(2026, 12, 4)) == "close" and ES.settle_basis(date(2026, 12, 7)) == "vwap")

print()
if FAILS:
    print(f"FAILED {len(FAILS)}:")
    for x in FAILS:
        print("  -", x)
    sys.exit(1)
print("ALL CAS_DEC2026 CHECKS PASSED")
