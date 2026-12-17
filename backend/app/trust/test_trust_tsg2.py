#!/usr/bin/env python3
# backend/app/trust/test_trust_tsg2.py — ── TRUST_TSG2_20261218 ── (TD-284) TC-TRUST-0106…0111
#
# Tigris 2 (TSG_V2) inside the backtest-trust bridge: its price rule, leg roles and exit classes, its LIVE
# legs read from the shared table, S / W / G on one session (the 17 Dec 2026 paper day's contracts and
# minutes), its place in parity, and the role its orders get on the Slippage tab.
# Throw-away folder; no network.
#
#   python3 backend/app/trust/test_trust_tsg2.py
import os
import shutil
import sqlite3
import sys
import tempfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(tempfile.mkdtemp(prefix="trust_tsg2_test_"))
os.environ["HOME"] = str(ROOT / "home")
os.environ["USERPROFILE"] = str(ROOT / "home")
(ROOT / "home").mkdir()
for _v in ("SCALP_APP_HOME", "DB_PATH", "SCALP_DATA_DIR", "SCALP_SUPERVISED"):
    os.environ.pop(_v, None)
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from app.trust import trust_core as TC, trust_job as TJ, trust_live as TL, trust_replay as TR  # noqa: E402
from app.parity import parity_core as PC  # noqa: E402
from app.slippage import slip_resolve as SR  # noqa: E402

IST = timezone(timedelta(hours=5, minutes=30))
FAILS, PASSES = [], [0]


def check(tc, name, cond, detail=""):
    if cond:
        PASSES[0] += 1
        print(f"  ok   {tc} {name}")
    else:
        FAILS.append(f"{tc} {name}")
        print(f"  FAIL {tc} {name}  -> {str(detail)[:400]}")


def ts(day, hms):
    return int(datetime.fromisoformat(f"{day} {hms}").replace(tzinfo=IST).timestamp())


def dt(day, hm):
    return datetime.fromisoformat(f"{day} {hm}:00")


D = "2026-12-17"
CE, PE, WCE, WPE, NOON = ("NIFTY26D2225700CE", "NIFTY26D2225400PE", "NIFTY26D2226900CE", "NIFTY26D2224350PE",
                          "NIFTY26D2225750CE")


def leg(label, direction, sym="X", reason="EOD", cond="", sid="TSG_V2"):
    return {"strategy": sid, "leg": label, "condition": cond, "direction": direction, "symbol": sym,
            "reason": reason, "entry_px": 50.0, "exit_px": 40.0, "entry_dt": dt(D, "09:16"),
            "exit_dt": dt(D, "15:29")}


# ── TC-TRUST-0106: family, roles, price rule ──
print("rules")
check("TC-TRUST-0106", "Tigris 2 is a family of its own; Tigris (V1) stays outside the bridge",
      TC.family("TSG_V2") == "TSG" and TC.family("TSG_V1") is None and TC.family("IC_V4") == "IC")
roles = [TC.leg_role(leg(*a)) for a in (("L1", "SHORT"), ("L2", "SHORT"), ("L3", "LONG"), ("L4", "LONG"),
                                        ("L1#1", "SHORT"), ("L1ADJ0", "LONG"), ("NOON", "LONG"))]
check("TC-TRUST-0106", "LIVE labels: L1/L2 and a re-entered short are main, L3/L4 wings, the buys adjustments",
      roles == ["MAIN", "MAIN", "WING", "WING", "MAIN", "ADJ", "ADJ"], roles)
roles = [TC.leg_role(leg("", d, cond=c)) for d, c in (("SHORT", "L1"), ("LONG", "L3·SYN"), ("LONG", "L4"),
                                                      ("LONG", "L2ADJ1"), ("LONG", "NOON"), ("SHORT", "L2#2"))]
check("TC-TRUST-0106", "the replay's own tags give the same roles",
      roles == ["MAIN", "WING", "WING", "ADJ", "ADJ", "MAIN"], roles)
check("TC-TRUST-0106", "every rule-priced side is the close of the minute before the booked one",
      all(TC.rule_for(leg("L1", "SHORT", reason=r), w) == ("C", -1)
          for r in ("EOD", "MTM_TARGET", "NOON_TIME") for w in ("entry", "exit")))
check("TC-TRUST-0106", "Icarus keeps its own rules (adjustment at the open, NEXT_OPEN at the open)",
      TC.rule_for(leg("L1A", "SHORT", sid="IC_V2"), "entry") == ("O", 0)
      and TC.rule_for(leg("L1", "SHORT", reason="NEXT_OPEN", sid="IC_V2"), "exit") == ("O", 0))

# ── TC-TRUST-0107: exit classes ──
print("classes")
want = {"EOD": "RULE", "MTM_TARGET": "RULE", "MTM_BANK": "RULE", "ADJ_SL": "RULE", "ADJ_TP": "RULE",
        "ADJ_TRAIL": "RULE", "NOON_TIME": "RULE", "MTM_SL": "TRIGGER", "IV_SL": "TRIGGER",
        "IV_SL_HEDGE": "TRIGGER", "NOON_SL": "TRIGGER", "NOON_BE": "TRIGGER", "KILL": "HUMAN",
        "MANUAL": "HUMAN", "UNWIND": "OPS", "SOMETHING_NEW": "UNPRICED"}
got = {r: TC.classify(leg("L1", "SHORT", reason=r), "exit")[0] for r in want}
check("TC-TRUST-0107", "closes on a 1-minute close are rule-priced; stops are triggers; the kill button is human",
      got == want, {k: v for k, v in got.items() if want[k] != v})
check("TC-TRUST-0107", "an entry is rule-priced", TC.classify(leg("L1", "SHORT"), "entry") == ("RULE", ""))
check("TC-TRUST-0107", "a Tigris (V1) leg is still not priced",
      TC.classify(leg("L1", "SHORT", sid="TSG_V1"), "entry")[0] == "UNPRICED")

# ── TC-TRUST-0108: LIVE legs from the shared table ──
print("LIVE legs")
(ROOT / "db").mkdir()
APP = ROOT / "db" / "app.db"
c = sqlite3.connect(APP)
c.execute("""CREATE TABLE trades (trade_id TEXT, strategy_id TEXT, slot TEXT, symbol TEXT, token INT, entry_time INT,
  entry_price REAL, qty INT, buy_order_id TEXT, sl_price REAL, sl_order_id TEXT, tp_price REAL, tp_mode TEXT,
  state TEXT, exit_time INT, exit_price REAL, exit_order_id TEXT, exit_reason TEXT, created_at INT,
  trade_direction TEXT, group_id TEXT, trade_class TEXT)""")
LIVE = [("L1", CE, "SHORT", "09:16:05", 105.95, "15:29:00", 134.9, "EOD"),
        ("L2", PE, "SHORT", "09:16:05", 114.3, "15:29:00", 47.45, "EOD"),
        ("L3", WCE, "LONG", "09:16:05", 3.4, "15:29:00", 1.7, "EOD"),
        ("L4", WPE, "LONG", "09:16:05", 3.3, "15:29:00", 1.55, "EOD"),
        ("NOON", NOON, "LONG", "12:00:03", 114.0, "13:30:02", 105.35, "NOON_TIME")]
for i, (lab, sym, dr, t1, p1, t2, p2, why) in enumerate(LIVE):
    c.execute("INSERT INTO trades VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
              (f"t{i}", "TSG_V2", f"TSG_V2_{lab}", sym, 1, ts(D, t1), p1, 650, f"E{i}", 0, None, 0, "MANUAL",
               "CLOSED", ts(D, t2), p2, f"X{i}", why, ts(D, t1), dr, f"TSG_V2_{D}", lab))
c.execute("INSERT INTO trades VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
          ("h1", "HA_V1", "HA_V1_L1", "NIFTY26D2225500CE", 1, ts(D, "10:00:00"), 80.0, 65, "HE", 0, None, 0, "MANUAL",
           "CLOSED", ts(D, "11:00:00"), 70.0, "HX", "TP", ts(D, "10:00:00"), "LONG", "g", "L1"))
c.commit()
c.close()
check("TC-TRUST-0108", "Tigris 2 is one of the strategies the bridge covers", "TSG_V2" in TL.SIDS)
legs, notes = TL.read_legs(APP, d_from=D)
check("TC-TRUST-0108", "its five closed LIVE legs are read with their labels and booked minutes",
      [(x["strategy"], x["leg"], x["direction"], x["entry_dt"].strftime("%H:%M"), x["exit_dt"].strftime("%H:%M"))
       for x in sorted(legs, key=lambda x: x["leg"])]
      == [("TSG_V2", "L1", "SHORT", "09:16", "15:29"), ("TSG_V2", "L2", "SHORT", "09:16", "15:29"),
          ("TSG_V2", "L3", "LONG", "09:16", "15:29"), ("TSG_V2", "L4", "LONG", "09:16", "15:29"),
          ("TSG_V2", "NOON", "LONG", "12:00", "13:30")], legs)
u = TL.uncovered(APP, D)
check("TC-TRUST-0108", "it is no longer named as not measured; Harbor still is", u == {"HA_V1": 1}, u)
check("TC-TRUST-0108", "the evening line and the Friday line know its name",
      "Tigris 2" in TJ.line_for({"window": {"from": D, "to": D}, "G": {},
                                 "S": {"TSG_V2": {"ALL": {"S": {"value": 0.3, "n": 6, "sessions": 1, "read": "x"}}}}}),
      TJ.line_for({"window": {"from": D, "to": D}, "G": {},
                   "S": {"TSG_V2": {"ALL": {"S": {"value": 0.3, "n": 6, "sessions": 1, "read": "x"}}}}}))

# ── TC-TRUST-0109: S, W and G on the session ──
print("S, W and G")
REC = ROOT / "rec.db"
c = sqlite3.connect(REC)
c.execute("CREATE TABLE backtest_candles_1m (tradingsymbol TEXT, ts INT, open REAL, high REAL, low REAL, close REAL, expiry TEXT)")
BT = [("L1", CE, "SHORT", "09:16", 110.9, "15:29", 135.2, "EOD"), ("L2", PE, "SHORT", "09:16", 110.8, "15:29", 47.25, "EOD"),
      ("L3", WCE, "LONG", "09:16", 3.35, "15:29", 1.75, "EOD"), ("L4", WPE, "LONG", "09:16", 3.2, "15:29", 1.55, "EOD"),
      ("NOON", NOON, "LONG", "12:00", 112.1, "13:30", 103.95, "NOON_TIME")]
for lab, sym, dr, t1, p1, t2, p2, why in BT:                # the candle stamped one minute before holds the rule price
    for hm, px in ((t1, p1), (t2, p2)):
        c.execute("INSERT INTO backtest_candles_1m VALUES (?,?,?,?,?,?,?)",
                  (sym, ts(D, hm + ":00") - 60, px + 1, px + 2, px - 2, px, "2026-12-22"))
        c.execute("INSERT INTO backtest_candles_1m VALUES (?,?,?,?,?,?,?)",
                  (sym, ts(D, hm + ":00"), px + 9, px + 9, px + 9, px + 9, "2026-12-22"))
c.commit()
c.close()
bt = [{"strategy": "TSG_V2", "symbol": sym, "direction": dr, "qty": 65, "entry_px": p1, "exit_px": p2,
       "entry_dt": dt(D, t1), "exit_dt": dt(D, t2), "reason": why, "gross": None, "charges": None, "condition": lab}
      for lab, sym, dr, t1, p1, t2, p2, why in BT]
out = TC.compute(legs, [], {}, {}, {"TSG_V2": bt}, REC, {})
sv = out["summary"]["S"]["TSG_V2"]["ALL"]
check("TC-TRUST-0109", "S is the six main and adjustment sides against the previous minute's close: +0.308",
      sv["S"]["n"] == 6 and abs(sv["S"]["value"] - 1.85 / 6) < 0.001, sv["S"])
check("TC-TRUST-0109", "W is the four wing sides: +0.05", sv["W"]["n"] == 4 and abs(sv["W"]["value"] - 0.05) < 0.001, sv["W"])
check("TC-TRUST-0109", "no side is left without a reference price or a rule",
      sv["no_ref"] == 0 and sv["excluded"] == {"TRIGGER": 0, "HUMAN": 0, "OPS": 0, "UNPRICED": 0, "OPEN": 0}, sv)
day = [r for r in out["days"] if r["strategy"] == "TSG_V2"]
pairs = out["pairs"]
check("TC-TRUST-0109", "all five legs pair with the replay's; nothing missed, extra or on another contract",
      len(pairs) == 5 and len(day) == 1 and all(day[0][k] == 0 for k in ("missed", "extra", "contract", "timing", "path")),
      (len(pairs), day))
want_px = -sum(650 * x for x in (4.95, -0.3, -3.5, 0.2, 1.9, -1.4, 0.05, 0.05, 0.1, 0.0))
check("TC-TRUST-0109", "the gap is the price lines plus charges and adds up exactly",
      abs(day[0]["entry_px"] + day[0]["exit_px"] - want_px) < 0.05 and abs(day[0]["unexplained"]) < 0.01
      and abs(day[0]["G"] - (day[0]["live_net"] - day[0]["bt_net"])) < 0.01, day)
gt = out["summary"]["G"].get("TSG_V2")
check("TC-TRUST-0109", "the summary carries a gap for Tigris 2", bool(gt), out["summary"]["G"])

# ── TC-TRUST-0110: parity and the replay's settings ──
print("parity and replay settings")
check("TC-TRUST-0110", "parity lists Tigris 2", PC.SUPPORTED.get("TSG_V2") == "Tigris 2" and PC.SUPPORTED.get("TSG_V1") == "Tigris")
cfg = {"lots": 10, "expiry_lots": 4, "legs": [{"id": "L1"}, {"id": "L2", "lots": 3}], "noon_buy": True}
rc, _n = PC.to_runner_config("TSG_V2", cfg, date(2026, 12, 17))
check("TC-TRUST-0110", "a leg without its own lots gets the top-level lots, as for Tigris",
      [x.get("lots") for x in rc["legs"]] == [10, 3] and rc["noon_buy"] is True, rc)
rc, n2 = PC.to_runner_config("TSG_V2", cfg, date(2026, 12, 22))
check("TC-TRUST-0110", "on expiry day the expiry lots are used and said", [x.get("lots") for x in rc["legs"]] == [4, 3]
      and any("expiry_lots" in x for x in n2), (rc, n2))
one = TR.with_lots("TSG_V2", dict(cfg, paper_lots=2), 1)
check("TC-TRUST-0110", "the trust replay runs it at one lot on every leg",
      one["lots"] == 1 and [x["lots"] for x in one["legs"]] == [1, 1] and "paper_lots" not in one, one)

# ── TC-TRUST-0111: the role on the Slippage tab ──
print("order roles")
got = [SR._role("TSG_V2", lab, short) for lab, short in (("L1", True), ("L3", False), ("L1ADJ0", False),
                                                         ("NOON", False), ("L1#1", True))]
check("TC-TRUST-0111", "Tigris 2 buys are adjustments, not wings", got == ["MAIN", "WING", "ADJ", "ADJ", "MAIN"], got)
check("TC-TRUST-0111", "other strategies keep their roles",
      [SR._role("IC_V2", "L3", False), SR._role("VET_V1", "WING", False), SR._role("TMA_V2", None, True),
       SR._role("IC_V2", "L1A", True)] == ["WING", "WING", "SELL", "MAIN"])

shutil.rmtree(ROOT, ignore_errors=True)
print(f"\n{PASSES[0]} passed, {len(FAILS)} failed")
if FAILS:
    for x in FAILS:
        print("  FAILED:", x)
    sys.exit(1)
print("ALL PASSED")
