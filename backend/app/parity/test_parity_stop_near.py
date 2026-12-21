# backend/app/parity/test_parity_stop_near.py
#
# ── PARITY_STOP_NEAR_20261221 ── (DEF-234, TD-318) TC-PAR-0185…0197
# Icarus 21 Dec 2026 read "✗ 1 missed, 1 exit missed". Both sides sold 25600PE at 09:18: the backtest at 79.95
# (the 09:17 candle's close), the app at 81.25 (its tick at 09:18:02). A 42% stop is 113.53 against 115.38, and
# the day's high, 113.95 at 10:23 (113.65 at 10:22), lay between them. The backtest stopped out at 10:22 and bought
# its adjustment 25550PE at 10:23; the app held on. The label says "stop near the line" and the adjustment counts
# with it. The candles of 25600PE at 09:15–09:18 and 10:15, 10:22–10:25 are the recorded ones; every other minute
# is a quiet stand-in (high 100, low 90). The replay and the day pack are stubbed.
#   cd backend && PYTHONPATH=$PWD python3 app/parity/test_parity_stop_near.py
import copy
import os
import sqlite3
import sys
import tempfile
from datetime import date

TMP = tempfile.mkdtemp(prefix="parity_stop_near_")
os.environ["HOME"] = TMP
from app.recorder import rec_db as RD                     # noqa: E402
from app.parity import parity_core as PC                  # noqa: E402

FAILS, PASSES = [], [0]


def check(name, cond, detail=""):
    if cond:
        PASSES[0] += 1
        print(f"  PASS  {name}")
    else:
        FAILS.append(name)
        print(f"  FAIL  {name}  [{str(detail)[:400]}]")


D21 = date(2026, 12, 21)


def T(hh, mm, ss=0):
    return PC.day_start(D21) + hh * 3600 + mm * 60 + ss


check("throw-away HOME in force", str(RD.db_path()).startswith(TMP), RD.db_path())

PE, ADJ, CE = "NIFTY26D2225600PE", "NIFTY26D2225550PE", "NIFTY26D2225650CE"
REAL = {(9, 15): (45.2, 70.9, 25.25, 70.9), (9, 16): (70.2, 89.0, 70.2, 87.5), (9, 17): (87.5, 94.15, 77.7, 79.95),
        (9, 18): (79.95, 82.3, 71.5, 81.4), (10, 15): (103.15, 108.9, 100.0, 100.65),
        (10, 22): (101.0, 113.65, 100.3, 111.25), (10, 23): (110.3, 113.95, 106.55, 109.05),
        (10, 24): (108.9, 111.35, 107.85, 109.75), (10, 25): (110.15, 110.15, 101.2, 102.55)}


def pe_candles(extra=None):
    out = []
    for m in range(9 * 60 + 15, 15 * 60 + 30):
        hm = (m // 60, m % 60)
        o, h, lo, c = (extra or {}).get(hm) or REAL.get(hm) or (95.0, 100.0, 90.0, 95.0)
        out.append((T(*hm), o, h, lo, c))
    return out


def adj_candles():
    out = []
    for m in range(9 * 60 + 15, 15 * 60 + 30):
        hm = (m // 60, m % 60)
        lo = 58.0 if hm == (10, 38) else 70.0
        out.append((T(*hm), 80.0, 90.0, lo, 80.0))
    return out


def bt_leg(sym, side, et, xt, entry, ex, reason):
    return {"symbol": sym, "side": side, "type": sym[-2:], "strike": float(sym[-7:-2]), "qty": 650, "entry_ts": et,
            "exit_ts": xt, "entry": entry, "exit": ex, "reason": reason, "synthetic": False, "wing_modelled": False}


def app_raw(sym, short, et, xt, entry, ex, reason, open_=False):
    return {"symbol": sym, "short": short, "qty": 650, "entry_ts": et, "exit_ts": xt, "entry": entry, "exit": ex,
            "reason": None if open_ else reason, "book": "PAPER", "open": open_}


# 21 Dec as the runner and the app traded it (the shorts and the PE adjustment; the wings change nothing here)
BT = [bt_leg(CE, "SELL", T(9, 18), None, 88.8, None, None),
      bt_leg(PE, "SELL", T(9, 18), T(10, 22), 79.95, 113.53, "SL"),
      bt_leg(ADJ, "BUY", T(10, 23), T(10, 38), 83.95, 58.77, "SL")]
APP = [app_raw(CE, True, T(9, 18, 2), None, 88.7, None, None, open_=True),
       app_raw(PE, True, T(9, 18, 2), None, 81.25, None, None, open_=True)]
STATE = {"bt": BT, "app": APP, "pe": pe_candles(), "adj": adj_candles()}


def fake_replay(sid, d, pack, cfg, d_from=None, summary_out=None):
    return copy.deepcopy(STATE["bt"])                      # a leg with no exit is one the runner still holds


def fake_pack(d, main_path=None, d_from=None, **k):
    p = os.path.join(TMP, "pack.db")
    if os.path.exists(p):
        os.unlink(p)
    c = sqlite3.connect(p)
    c.execute("CREATE TABLE backtest_candles_1m (tradingsymbol TEXT, ts INTEGER, open REAL, high REAL, low REAL, close REAL)")
    c.executemany("INSERT INTO backtest_candles_1m VALUES (?,?,?,?,?,?)",
                  [(PE,) + x for x in STATE["pe"]] + [(ADJ,) + x for x in STATE["adj"]])
    c.commit()
    c.close()
    return p, {"day_spot_bars": 375, "option_rows": 10, "special_days": []}


CFG = {"legs": [{"id": "L1", "action": "SELL", "opt_type": "CE", "lots": 1, "sl_val": 42, "sl_mode": "pct"},
                {"id": "L2", "action": "SELL", "opt_type": "PE", "lots": 1, "sl_val": 42, "sl_mode": "pct"},
                {"id": "L3", "action": "BUY", "opt_type": "CE", "lots": 1, "sl_val": 0},
                {"id": "L4", "action": "BUY", "opt_type": "PE", "lots": 1, "sl_val": 0}],
       "adjust_on_sl": True}


def cfg_provider(day, sid, until=None):
    return copy.deepcopy(STATE.get("cfg") or CFG), []


PC.replay, PC.build_pack = fake_replay, fake_pack


def run(sid="IC_V2"):
    return PC.run_day(sid, D21, "PAPER", legs_raw=copy.deepcopy(STATE["app"]), cfg_provider=cfg_provider)


def row(res, sym, status=None):
    for r in res.get("rows") or []:
        x = r.get("bt") or r.get("app") or {}
        if x.get("symbol") == sym and (status is None or r["status"] == status):
            return r
    return {}


print("── 21 Dec Icarus: the backtest's stop lay below the day's high, the app's above it")
res = run()
r = row(res, PE)
sn = r.get("stop_near") or {}
check("TC-PAR-0185 the sold 25600PE: stops at backtest 113.53 / app 115.38 (42% over 79.95 and 81.25), high 113.95 at "
      "10:23 between them → 'stop near the line', stopped by the backtest",
      res.get("ok") and r.get("exit_missed") and sn.get("near") is True and sn.get("stopped") == "bt"
      and sn.get("bt_stop") == 113.53 and sn.get("app_stop") == 115.38 and sn.get("extreme") == 113.95
      and sn.get("at") == "10:23" and "passed only the backtest's" in (sn.get("text") or ""), (res.get("error"), r))
f = row(res, ADJ, "MISSED")
check("TC-PAR-0186 the backtest's 25550PE bought at 10:23, a minute after that stop, is its adjustment: counted with it",
      bool(f.get("stop_follow")) and "adjustment" in f["stop_follow"]["text"], f)
s = res.get("summary") or {}
check("TC-PAR-0187 verdict 'stop near the line' (was 'trades differ'); line 'Icarus ⚠ stop near the line' "
      "(was '✗ 1 missed, 1 exit missed'); the counts are kept",
      s.get("verdict") == "stop near the line" and PC.line_for(res) == "Icarus ⚠ stop near the line"
      and s.get("missed") == 1 and s.get("exit_missed") == 1 and s.get("stop_near") == 1 and s.get("stop_follow") == 1,
      (s, PC.line_for(res)))

print("── when it is not that")
STATE["pe"] = pe_candles({(11, 0): (100.0, 116.0, 99.0, 100.0)})
res = run()
r = row(res, PE)
sn = r.get("stop_near") or {}
check("TC-PAR-0188 a later high of 116.00 passed the app's stop too: no label (the app should have stopped as well), "
      "a note says the entries do not explain it, and the verdict stays 'trades differ'",
      sn.get("near") is False and "not explained" in (sn.get("text") or "")
      and res["summary"]["verdict"] == "trades differ" and not row(res, ADJ, "MISSED").get("stop_follow")
      and PC.line_for(res) == "Icarus ✗ 1 missed, 1 exit missed", (sn, res.get("summary")))
STATE["pe"] = pe_candles()
STATE["bt"] = BT + [bt_leg("NIFTY26D2225900CE", "BUY", T(12, 0), T(12, 30), 20.0, 15.0, "TIME")]
res = run()
check("TC-PAR-0189 another difference the stop does not explain: still ✗, and the line says how many it does "
      "('✗ 2 missed, 1 exit missed, 2 by a stop near the line')",
      res["summary"]["verdict"] == "trades differ"
      and PC.line_for(res) == "Icarus ✗ 2 missed, 1 exit missed, 2 by a stop near the line", PC.line_for(res))
STATE["bt"] = BT
res = run("IC_V4")
check("TC-PAR-0190 Icefield is read the same way", row(res, PE).get("stop_near", {}).get("near") is True
      and res["summary"]["verdict"] == "stop near the line", res.get("summary"))
rows = [dict(r_, stop_near=None) for r_ in run()["rows"]]
for r_ in rows:
    r_.pop("stop_near", None)
    r_.pop("stop_follow", None)
out = PC.tag_stop_near(copy.deepcopy(rows), "TSG_V2", CFG, {PE: pe_candles()}, D21)
check("TC-PAR-0191 another strategy is never labelled", not any(x.get("stop_near") or x.get("stop_follow") for x in out))

STATE["cfg"] = dict(CFG, legs=CFG["legs"] + [{"id": "L5", "action": "SELL", "opt_type": "PE", "lots": 1,
                                                 "sl_val": 30, "sl_mode": "pct"}])
res = run()
check("TC-PAR-0192 two sold PE legs with different stops: which one applied is not known → no label",
      not row(res, PE).get("stop_near") and res["summary"]["verdict"] == "trades differ", row(res, PE))
STATE["cfg"] = dict(CFG, legs=[dict(x, sl_mode="iv_pct") if x["id"] == "L2" else x for x in CFG["legs"]])
res = run()
check("TC-PAR-0193 an IV stop (not a premium level) → no label", not row(res, PE).get("stop_near"), row(res, PE))
STATE.pop("cfg")

STATE["bt"] = [dict(b, exit=95.0) if b["symbol"] == PE else b for b in BT]
res = run()
check("TC-PAR-0194 the backtest's 'SL' exit at 95.00 is not its own stop (113.53) → no label",
      not row(res, PE).get("stop_near") and res["summary"]["verdict"] == "trades differ", row(res, PE))
STATE["bt"] = BT

print("── the other way round, and the adjustment's own stop")
# the app sold lower (78.00 → stop 110.76) and stopped on 10:22's high 113.65; the backtest sold at 81.25
# (stop 115.38) and held. The app then bought its adjustment at 10:23.
STATE["bt"] = [bt_leg(CE, "SELL", T(9, 18), None, 88.8, None, None), bt_leg(PE, "SELL", T(9, 18), None, 81.25, None, None)]
STATE["app"] = [APP[0], app_raw(PE, True, T(9, 18, 2), T(10, 22, 20), 78.0, 111.0, "SL"),
                app_raw(ADJ, False, T(10, 23, 20), T(10, 38, 10), 84.0, 62.5, "SL")]
res = run()
r = row(res, PE)
sn = r.get("stop_near") or {}
check("TC-PAR-0195 the app stopped (78.00 → 110.76) and the backtest held (81.25 → 115.38) under the high 113.95: "
      "'stop near the line' by the app, and the app's 25550PE adjustment counts with it",
      sn.get("near") is True and sn.get("stopped") == "app" and row(res, ADJ, "EXTRA").get("stop_follow")
      and res["summary"]["verdict"] == "stop near the line", (sn, res.get("summary")))
# both stopped the short and bought the adjustment: the backtest at 85.50 (25% stop 64.13), the app at 83.95
# (stop 62.96). The low 63.50 at 10:38 passed the backtest's stop and not the app's.
STATE["bt"] = [BT[0], BT[1], bt_leg(ADJ, "BUY", T(10, 23), T(10, 38), 85.5, 64.13, "SL")]
STATE["app"] = [app_raw(CE, True, T(9, 18, 2), None, 88.7, None, None, open_=True),
                app_raw(PE, True, T(9, 18, 2), T(10, 22, 30), 79.95, 113.6, "SL"),
                app_raw(ADJ, False, T(10, 23, 5), None, 83.95, None, None, open_=True)]
STATE["adj"] = [(c[0], c[1], c[2], 63.5 if c[0] == T(10, 38) else c[3], c[4]) for c in adj_candles()]
res = run()
r = row(res, ADJ)
sn = r.get("stop_near") or {}
check("TC-PAR-0196 a bought adjustment: 25% stops at backtest 64.13 / app 62.96, the low 63.50 between them → "
      "'stop near the line' on the low",
      sn.get("near") is True and sn.get("stopped") == "bt" and "low 63.50" in (sn.get("text") or ""),
      (r, sn))
STATE.update(bt=BT, app=APP, adj=adj_candles())


def _boom(*a, **k):
    raise sqlite3.OperationalError("no such table")


_sc = PC.stop_candles
PC.stop_candles = _boom
res = run()
check("TC-PAR-0197 the candles cannot be read: the run still completes, with no label",
      res.get("ok") and not row(res, PE).get("stop_near") and res["summary"]["verdict"] == "trades differ",
      (res.get("error"), res.get("summary")))
PC.stop_candles = _sc

print(f"\n{PASSES[0]} passed, {len(FAILS)} failed")
if FAILS:
    print("FAILED:", FAILS)
    sys.exit(1)
print("ALL PARITY STOP-NEAR CHECKS PASSED")
