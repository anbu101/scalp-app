# backend/app/recon/test_recon_netted.py
#
# ── OPEN_GUARD_20261217 ── (TD-266) the broker check also says when one
# contract is held LONG by one book and SHORT by another (or by two legs of
# one strategy). The broker nets them: the books still add up to the broker's
# number, so the quantity check alone can never see it. Same harness as
# test_recon.py (throw-away HOME, real migrations, a fake Kite that only
# answers positions() and orders()).
#   TC-RECON-0070  two strategies on opposite sides of one contract, the broker
#                  flat: the quantity check is clean, and a "held on BOTH sides"
#                  alert names both by codename (never the id)
#   TC-RECON-0071  …once per contract per day; a new day says it again
#   TC-RECON-0072  legs on the same side, or a PAPER leg against a LIVE one → no alert
#   TC-RECON-0073  one strategy holding both sides of one contract → alerted too
# Run standalone:  python3 test_recon_netted.py
import os
import shutil
import sys
import tempfile
from datetime import date, datetime, timedelta, timezone

FAILS = []
PASSES = [0]


def check(name, cond, detail=""):
    if cond:
        PASSES[0] += 1
        print(f"  PASS  {name}")
    else:
        FAILS.append(name)
        print(f"  FAIL  {name}  [{str(detail)[:300]}]")


TMP = tempfile.mkdtemp(prefix="recon_netted_")
os.environ["HOME"] = TMP
IST = timezone(timedelta(hours=5, minutes=30))
D = date(2026, 11, 2)                                           # a Monday

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from app.event_bus.audit_logger import audit_muted             # noqa: E402
from app.db.sqlite import get_conn                             # noqa: E402
from app.db.migrations.runner import run_migrations            # noqa: E402
from app.recon import recon_core as RC                         # noqa: E402
from app.api import fleet_today_routes as F                    # noqa: E402
import app.config.account_bindings as AB                       # noqa: E402

APP = get_conn()
with audit_muted():
    run_migrations(APP)
check("throw-away HOME in force", str(RC.db_path()).startswith(TMP), RC.db_path())


def ts_of(d, hh, mm, ss=0):
    return int(datetime(d.year, d.month, d.day, hh, mm, ss, tzinfo=IST).timestamp())


class FakeKite:
    def __init__(self):
        self.pos, self.ords = [], []

    def positions(self):
        return {"net": list(self.pos), "day": []}

    def orders(self):
        return list(self.ords)

    def __getattr__(self, name):                                # anything else = the check tried to trade
        raise AssertionError(f"reconciliation called kite.{name}")


K = FakeKite()
LEGS, MODES = {}, {}


def bpos(sym, q):
    return {"tradingsymbol": sym, "exchange": "NFO", "product": "NRML", "quantity": q}


def leg(sym, q, short, book="LIVE"):
    return {"symbol": sym, "qty": q, "short": short, "book": book, "open": True}


F.FLEET_IDS = ["TSG_V2", "VET_V1", "IC_V4", "TMA_V2"]
F._allowed = lambda sid: True
F._mode = lambda sid: MODES.get(sid, "OFF")
F._legs_for = lambda sid, warns: list(LEGS.get(sid, []))
AB.load_bindings = lambda: {}
RC.trading_day = lambda d: d.weekday() < 5
ALERTS = []
RC._alert = lambda text, severity="error": ALERTS.append((severity, text))


def poll(hh, mm, d=D):
    RC._STATE["last"] = None
    with audit_muted():
        return RC.run_once(ts_of(d, hh, mm), kite=K)


def netted_alerts():
    return [t for _s, t in ALERTS if "BOTH sides" in t]


A, B = "NIFTY26N0424000CE", "NIFTY26N0423500PE"
MODES.update({"TSG_V2": "LIVE", "VET_V1": "LIVE", "IC_V4": "LIVE", "TMA_V2": "LIVE"})

print("── 1. two books on opposite sides of one contract")
LEGS["TSG_V2"] = [leg(A, 65, False)]                            # Tigris 2's noon buy
LEGS["VET_V1"] = [leg(A, 65, True)]                             # Velvet sold the same CE
K.pos = [bpos(A, 0)]                                            # the broker nets them: flat
r = poll(12, 5)
check("TC-RECON-0070 the quantity check alone is clean (the books add up to the broker)",
      r.get("ok") and r.get("mismatches") == [], r)
na = netted_alerts()
check("TC-RECON-0070b …and the netting is alerted, naming the contract",
      len(na) == 1 and A in na[0] and A in (r.get("netted") or {}), (ALERTS, r.get("netted")))
check("TC-RECON-0070c …by codename, never the strategy id",
      na and "TSG_V2" not in na[0] and "VET_V1" not in na[0] and "short 65" in na[0] and "long 65" in na[0],
      na)

print("── 2. once per contract per day")
poll(12, 6)
check("TC-RECON-0071 the next poll does not alert it again", len(netted_alerts()) == 1, netted_alerts())
poll(10, 0, d=D + timedelta(days=1))
check("TC-RECON-0071b a new day says it again", len(netted_alerts()) == 2, netted_alerts())

print("── 3. not netting")
ALERTS.clear()
RC._STATE.pop("netted", None)
LEGS.clear()
LEGS["TSG_V2"] = [leg(B, 65, True)]
LEGS["IC_V4"] = [leg(B, 65, True)]                              # both short: the broker holds −130
LEGS["VET_V1"] = [leg(A, 65, True), ]
LEGS["TMA_V2"] = [leg(A, 65, False, book="PAPER")]              # a paper long is no position
K.pos = [bpos(B, -130), bpos(A, -65)]
r = poll(12, 10)
check("TC-RECON-0072 same side, or a PAPER leg against a LIVE one → no alert",
      r.get("ok") and not netted_alerts() and not (r.get("netted") or {}), (ALERTS, r.get("netted")))

print("── 4. one strategy on both sides")
LEGS.clear()
LEGS["TSG_V2"] = [leg(A, 65, True), leg(A, 65, False)]
K.pos = [bpos(A, 0)]
r = poll(12, 15)
check("TC-RECON-0073 one strategy holding both sides of one contract → alerted",
      len(netted_alerts()) == 1 and A in (r.get("netted") or {}), (ALERTS, r.get("netted")))

shutil.rmtree(TMP, ignore_errors=True)
print(f"\n{PASSES[0]} passed, {len(FAILS)} failed")
if FAILS:
    print("FAILURES:", FAILS)
    sys.exit(1)
print("ALL RECON NETTED CHECKS PASSED")
