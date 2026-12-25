"""
test_status_trading_day.py - ── UI_SAY_IT_20261225 ── (TD-356): /status tells the pages whether today is a trading day. The browser
knows weekends only, so on an NSE holiday the app said "Market open, closes in 2h".   python3 app/api/test_status_trading_day.py
"""
import os
import sys
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from app.api import status_routes as SR            # noqa: E402
from app.utils import market_hours as MH           # noqa: E402

fails = 0


def check(tc, ok, msg):
    global fails
    fails += not ok
    print(f"  {'PASS' if ok else 'FAIL'}  {tc}  {msg}")


holiday = min(d for d in MH.holiday_dates() if d.weekday() < 5 and d >= date(2026, 1, 1))
real = MH._now_ist
got = {}
for name, d in (("holiday", holiday), ("saturday", date(2026, 11, 21)), ("tuesday", date(2026, 11, 17))):
    MH._now_ist = lambda d=d: real().replace(year=d.year, month=d.month, day=d.day)
    got[name] = SR.get_status().get("trading_day")
MH._now_ist = real
check("TC-SAY-0040", got == {"holiday": False, "saturday": False, "tuesday": True}, f"/status: no trading day on an NSE holiday and at the weekend ({got})")
print(f"\n{'FAILED' if fails else 'OK'}: {1 - fails}/1")
sys.exit(1 if fails else 0)
