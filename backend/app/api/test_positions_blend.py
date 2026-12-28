# backend/app/api/test_positions_blend.py — ── POS_BLEND_20261201 ── (DEF-124)
# The header's Today P&L (/positions/today) must equal the broker's truth per row:
# realised + unrealised = Kite `value` + quantity × LTP. 1 Dec 2026, Dhivakar: TMA_V2's
# carried short 26000 PE (198.80) and IC_V2's same-day round trip on the same contract
# (101.95 / 102.35) share one Kite row whose average_price blends to 150.375; the header
# read ₹3,148 low. Rows below are that morning's real Kite rows (trimmed).
#   cd backend && PYTHONPATH=$PWD python3 app/api/test_positions_blend.py
import os, sys, tempfile
os.environ["HOME"] = tempfile.mkdtemp(prefix="pos_blend_")
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
OK, FAILS = [0], []


def check(n, c, d=""):
    if c:
        OK[0] += 1; print(f"  PASS  {n}")
    else:
        FAILS.append(n); print(f"  FAIL  {n}  [{str(d)[:300]}]")


import app.api.positions_routes as PR   # noqa: E402

PR.write_audit_log = lambda *a, **k: None
PR._compute_slot_health = lambda: {}
PR._acc2_account_status = lambda: {}
PR._merge_angel_positions = lambda o, c: False
PR._map_position_to_slot = lambda p: None

BLEND = {   # TMA_V2 carried short + IC_V2 round trip, one Kite row
    "tradingsymbol": "NIFTY26D0126000PE", "quantity": -65, "overnight_quantity": -65, "multiplier": 1,
    "average_price": 150.375, "last_price": 115.05, "value": 12896, "pnl": 2546.38,
    "buy_quantity": 65, "buy_value": 6652.75, "sell_quantity": 130, "sell_value": 19548.75,
    "day_buy_quantity": 65, "day_buy_price": 102.35, "day_sell_quantity": 65, "day_sell_price": 101.95}
WING = {    # TMA_V2 carried hedge, untouched today
    "tradingsymbol": "NIFTY26D0125300PE", "quantity": 65, "overnight_quantity": 65, "multiplier": 1,
    "average_price": 5.2, "last_price": 0.65, "value": -338, "pnl": -295.75,
    "buy_quantity": 65, "buy_value": 338, "sell_quantity": 0, "sell_value": 0,
    "day_buy_quantity": 0, "day_buy_price": 0, "day_sell_quantity": 0, "day_sell_price": 0}
FRESH = {   # VET_V1 short opened today
    "tradingsymbol": "NIFTY26D0125850CE", "quantity": -65, "overnight_quantity": 0, "multiplier": 1,
    "average_price": 106.05, "last_price": 108.75, "value": 6893.25, "pnl": -175.5,
    "buy_quantity": 0, "buy_value": 0, "sell_quantity": 65, "sell_value": 6893.25,
    "day_buy_quantity": 0, "day_buy_price": 0, "day_sell_quantity": 65, "day_sell_price": 106.05}
CLOSED = {  # IC_V2 L1 opened and stopped today
    "tradingsymbol": "NIFTY26D0125950CE", "quantity": 0, "overnight_quantity": 0, "multiplier": 1,
    "average_price": 0, "last_price": 54.25, "value": -2281.5, "pnl": -2281.5,
    "buy_quantity": 65, "buy_value": 7845.5, "sell_quantity": 65, "sell_value": 5564,
    "day_buy_quantity": 65, "day_buy_price": 120.7, "day_sell_quantity": 65, "day_sell_price": 85.6}


class Kite:
    def __init__(self, rows, ltps):
        self.rows, self.ltps = rows, ltps

    def positions(self):
        return {"net": [dict(r) for r in self.rows]}

    def ltp(self, keys):
        return {k: {"last_price": self.ltps[k.split(":", 1)[1]]} for k in keys if k.split(":", 1)[1] in self.ltps}


def run(rows, ltps):
    PR.get_kite = lambda: Kite(rows, ltps)
    return PR.positions_today()


def truth(rows, ltps):
    return round(sum(r["value"] + r["quantity"] * ltps.get(r["tradingsymbol"], 0) * r["multiplier"]
                     for r in rows), 2)


LTP = {"NIFTY26D0126000PE": 111.2, "NIFTY26D0125300PE": 0.65, "NIFTY26D0125850CE": 108.75}

print("── TC-POSPNL-0001 carried short + same-day round trip on one contract (1 Dec)")
r = run([BLEND], LTP)
o = r["open"][0]
check("open leg priced at the carried short's own 198.80, not Kite's 150.375", o.get("pnl_avg") == 198.8, o.get("pnl_avg"))
check("open leg P&L (198.80 − 111.20) × 65 = 5,694", o["pnl"] == 5694.0, o["pnl"])
check("round trip booked once as realised −26", r["totals"]["realised"] == -26.0, r["totals"])
check("total = Kite value + qty × LTP (5,668)", r["totals"]["total"] == truth([BLEND], LTP) == 5668.0, r["totals"])
check("Kite's average_price left as Kite sent it (display)", o["average_price"] == 150.375, o["average_price"])

print("── TC-POSPNL-0002 the whole 1 Dec book: every kind of row adds up to the broker's truth")
rows = [BLEND, WING, FRESH, CLOSED]
r = run(rows, LTP)
check("total = Σ (value + qty × LTP) over all rows", r["totals"]["total"] == truth(rows, LTP), (r["totals"], truth(rows, LTP)))
old = r["totals"]["realised"] + sum((LTP[p["tradingsymbol"]] - p["average_price"]) * p["quantity"] for p in r["open"])
check("(198.80 − 150.375) × 65 = ₹3,147.63 above the old Kite-average total — the 1 Dec gap",
      abs(r["totals"]["total"] - old - 3147.625) < 0.01, (r["totals"], old))

print("── TC-POSPNL-0003 rows with nothing blended keep Kite's average exactly")
r = run([WING, FRESH], LTP)
by = {p["tradingsymbol"]: p for p in r["open"]}
check("carried hedge: 5.2", by["NIFTY26D0125300PE"].get("pnl_avg") == 5.2, by["NIFTY26D0125300PE"])
check("short opened today: 106.05", by["NIFTY26D0125850CE"].get("pnl_avg") == 106.05, by["NIFTY26D0125850CE"])

print("── TC-POSPNL-0004 a row Kite sends without value / buy_value / sell_value")
bare = {k: v for k, v in BLEND.items() if k not in ("value", "buy_value", "sell_value")}
r = run([bare], LTP)
check("falls back to Kite's average_price, as before (no crash)", r["open"][0].get("pnl_avg") == 150.375, r["open"][0])
nv = {k: v for k, v in BLEND.items() if k != "value"}
r = run([nv], LTP)
check("no `value` but buy/sell values → still 198.80", r["open"][0].get("pnl_avg") == 198.8, r["open"][0])

print("── TC-POSPNL-0005 part of a carried long sold today (no matched day round trip)")
part = {"tradingsymbol": "NIFTY26D0125000PE", "quantity": 65, "overnight_quantity": 130, "multiplier": 1,
        "average_price": 10.0, "last_price": 12.0, "value": -1300 + 65 * 20.0,
        "buy_quantity": 130, "buy_value": 1300, "sell_quantity": 65, "sell_value": 1300,
        "day_buy_quantity": 0, "day_buy_price": 0, "day_sell_quantity": 65, "day_sell_price": 20.0}
lt = {"NIFTY26D0125000PE": 12.0}
r = run([part], lt)
check("total keeps the 650 made on the half sold today (= value + qty × LTP = 780)",
      r["totals"]["total"] == truth([part], lt) == 780.0, r["totals"])

print("── TC-POSPNL-0006 no live LTP for the row → Kite's cached pnl, as before")
r = run([BLEND], {})
check("pnl = Kite's 2546.38", r["open"][0]["pnl"] == 2546.38, r["open"][0]["pnl"])

print("── TC-POSPNL-0010 carried, traded both ways today, all closed (DEF-362)")   # ── UI_CHECK_20261228 ──
GONE = {**BLEND, "quantity": 0, "overnight_quantity": -65, "average_price": 0, "value": 9321.0, "pnl": 9321.0, "buy_quantity": 130, "buy_value": 10227.75,
        "sell_quantity": 130, "sell_value": 19548.75, "day_buy_quantity": 130, "day_buy_price": 78.675, "day_sell_quantity": 65, "day_sell_price": 101.95}
r = run([GONE], {})
check("Closed = the whole result, the carried part at its own price", r["totals"]["realised"] == 9321.0 and r["totals"]["total"] == 9321.0 and not r["open"], r["totals"])
r = run([{k: v for k, v in GONE.items() if k != "value"}], {})
check("without `value`: sells − buys", r["totals"]["realised"] == 9321.0, r["totals"])
r = run([{k: v for k, v in GONE.items() if k not in ("value", "buy_value", "sell_value")}], {})
check("without any of them: today's round trip, as before", r["totals"]["realised"] == round(65 * (101.95 - 78.675), 2), r["totals"])
r = run([CLOSED], {})
check("opened and closed today: as before", r["totals"]["realised"] == round(65 * (85.6 - 120.7), 2), r["totals"])

print(f"\n{OK[0]} passed, {len(FAILS)} failed")
sys.exit(1 if FAILS else 0)
