# backend/app/parity/test_parity_stop_near2.py
#
# ── PARITY_STOP_NEAR2_20261222 ── (TD-323) TC-PAR-0198…0209
# 22 Dec 2026, Dhivakar's VPS, LIVE. Two more levels hang on each side's own entry price:
#  · Icefield's adjustment buy 25550PE: backtest 76.55 at 09:19, app 86.75 at 09:20. Its trailing exit arms on a
#    close 75% over entry (133.96 / 151.81) and exits 25% under the best close. The morning's best close, 139.60 at
#    10:33, armed only the backtest's: out at 10:46 at 101.55. The app's armed at 11:19, out at 13:29 (best 301.25).
#  · Tigris 2: the basket's MTM stop ₹3,500 (1 lot × 3,500). Entries at 09:16: backtest credit 164.95, app 167.40
#    (₹159 more). At the 10:04 close the backtest's MTM was −3,526, the app's −3,367: backtest out at 10:05, app 10:33.
# The closes at 10:04 / 10:33 / 13:28 and the best closes are the recorded ones; the minutes between are stand-ins
# that keep the same shape. The replay and the day pack are stubbed.
#   cd backend && PYTHONPATH=$PWD python3 app/parity/test_parity_stop_near2.py
import copy
import os
import sqlite3
import sys
import tempfile
from datetime import date

TMP = tempfile.mkdtemp(prefix="parity_stop_near2_")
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


D22 = date(2026, 12, 22)


def T(hh, mm, ss=0):
    return PC.day_start(D22) + hh * 3600 + mm * 60 + ss


def M(hh, mm):
    return hh * 60 + mm


check("throw-away HOME in force", str(RD.db_path()).startswith(TMP), RD.db_path())


def series(points, quiet=None):
    """Minute candles 09:15–15:29 from {(h, m): close}, closes held between points (open = high = low = close)."""
    out, last = [], quiet
    for m in range(M(9, 15), M(15, 30)):
        last = points.get((m // 60, m % 60), last)
        out.append((T(m // 60, m % 60), last, last, last, last))
    return out


def bt_leg(sym, side, et, xt, entry, ex, reason, qty=130):
    return {"symbol": sym, "side": side, "type": sym[-2:], "strike": float(sym[-7:-2]), "qty": qty, "entry_ts": et,
            "exit_ts": xt, "entry": entry, "exit": ex, "reason": reason, "synthetic": False, "wing_modelled": False}


def app_raw(sym, short, et, xt, entry, ex, reason, qty=130):
    return {"symbol": sym, "short": short, "qty": qty, "entry_ts": et, "exit_ts": xt, "entry": entry, "exit": ex,
            "reason": reason, "book": "LIVE", "open": False}


STATE: dict = {}


def fake_replay(sid, d, pack, cfg, d_from=None, summary_out=None):
    return copy.deepcopy(STATE["bt"])


def fake_pack(d, main_path=None, d_from=None, **k):
    p = os.path.join(TMP, "pack.db")
    if os.path.exists(p):
        os.unlink(p)
    c = sqlite3.connect(p)
    c.execute("CREATE TABLE backtest_candles_1m (tradingsymbol TEXT, ts INTEGER, open REAL, high REAL, low REAL, close REAL)")
    c.executemany("INSERT INTO backtest_candles_1m VALUES (?,?,?,?,?,?)",
                  [(sym,) + x for sym, cs in STATE["candles"].items() for x in cs])
    c.commit()
    c.close()
    return p, {"day_spot_bars": 375, "option_rows": 10, "special_days": []}


def cfg_provider(day, sid, until=None):
    return copy.deepcopy(STATE["cfg"]), []


PC.replay, PC.build_pack = fake_replay, fake_pack


def run(sid):
    return PC.run_day(sid, D22, "LIVE", legs_raw=copy.deepcopy(STATE["app"]), cfg_provider=cfg_provider)


def row(res, sym):
    return next((r for r in res.get("rows") or [] if (r.get("bt") or r.get("app") or {}).get("symbol") == sym), {})


# ── Icefield: the adjustment buy 25550PE ─────────────────────────────────────────────────────────────────────
ADJ = "NIFTY26D2225550PE"
ADJ_PTS = {(9, 19): 81.15, (9, 30): 110.0, (10, 4): 134.5, (10, 33): 139.6, (10, 40): 120.0, (10, 46): 101.55,
           (11, 0): 140.0, (11, 19): 155.1, (12, 41): 301.25, (13, 0): 260.0, (13, 28): 217.0, (14, 0): 200.0}
IC_CFG = {"legs": [{"id": "L1", "action": "SELL", "opt_type": "CE", "lots": 2, "sl_val": 42, "sl_mode": "pct"},
                   {"id": "L2", "action": "SELL", "opt_type": "PE", "lots": 2, "sl_val": 42, "sl_mode": "pct"},
                   {"id": "L3", "action": "BUY", "opt_type": "CE", "lots": 2, "sl_val": 0},
                   {"id": "L4", "action": "BUY", "opt_type": "PE", "lots": 2, "sl_val": 0}],
          "adjust_on_sl": True,
          "adjust": {"L1": {"enabled": True, "lots": 2, "sl_mode": "pct", "sl_val": 30, "tp_val": 0, "trail_arm": 75, "trail_pct": 25},
                     "L2": {"enabled": True, "lots": 2, "sl_mode": "pct", "sl_val": 30, "tp_val": 0, "trail_arm": 75, "trail_pct": 25}}}


def ic_day(app_exit=(T(13, 29, 5), 215.55), pts=None, cfg=None):
    STATE.update(cfg=copy.deepcopy(cfg or IC_CFG), candles={ADJ: series(pts or ADJ_PTS, 76.0)},
                 bt=[bt_leg(ADJ, "BUY", T(9, 19), T(10, 46), 76.55, 101.55, "TP")],
                 app=[app_raw(ADJ, False, T(9, 20, 3), app_exit[0], 86.75, app_exit[1], "TP")])
    return run("IC_V4")


res = ic_day()
sn = row(res, ADJ).get("stop_near") or {}
check("TC-PAR-0198 Icefield's adjustment 25550PE: trailing exit arms at backtest 133.96 / app 151.81 (75% over 76.55 "
      "and 86.75); the best close 139.60 at 10:33 lay between → 'trailing exit near the line', the backtest's",
      sn.get("near") is True and sn.get("kind") == "trail" and sn.get("stopped") == "bt" and sn.get("bt_arm") == 133.96
      and sn.get("app_arm") == 151.81 and sn.get("extreme") == 139.6 and sn.get("at") == "10:33", sn)
check("TC-PAR-0199 the note gives both arm levels, the best close and the backtest's exit",
      all(x in (sn.get("text") or "") for x in ("133.96", "151.81", "139.60", "10:33", "101.55")), sn.get("text"))
s = res.get("summary") or {}
check("TC-PAR-0200 the row stays MATCHED, no adjustment is counted with it, the verdict is unchanged (report only)",
      row(res, ADJ).get("status") == "MATCHED" and s.get("stop_follow") == 0 and s.get("verdict") != "stop near the line"
      and not any(r.get("stop_follow") for r in res.get("rows") or []), (s.get("verdict"), s.get("stop_follow")))

pts = {**ADJ_PTS, (10, 33): 155.0, (10, 40): 155.0}   # a best close of 155.00 armed both
res = ic_day(pts=pts)
sn = row(res, ADJ).get("stop_near") or {}
check("TC-PAR-0201 a best close of 155.00 armed the app's trail too: not near (the app should have trailed out as well)",
      sn.get("near") is False and "not explained" in (sn.get("text") or ""), sn)

res = ic_day(app_exit=(T(10, 46, 20), 101.0))
check("TC-PAR-0202 both trailed out in the same minute: nothing to explain, no label",
      not row(res, ADJ).get("stop_near"), row(res, ADJ).get("stop_near"))

cfg = copy.deepcopy(IC_CFG)
for a in cfg["adjust"].values():
    a["trail_arm"], a["trail_pct"], a["tp_val"] = 0, 0, 30
res = ic_day(cfg=cfg)
check("TC-PAR-0203 no trailing exit set (a fixed target): no label", not row(res, ADJ).get("stop_near"),
      row(res, ADJ).get("stop_near"))

# ── Tigris 2: the basket's MTM stop ─────────────────────────────────────────────────────────────────────────
CE, PE, WC, WP = "NIFTY26D2225550CE", "NIFTY26D2225650PE", "NIFTY26D2225850CE", "NIFTY26D2225350PE"
BT_IN = {CE: 88.4, PE: 85.95, WC: 4.95, WP: 4.45}
APP_IN = {CE: 71.35, PE: 104.75, WC: 4.35, WP: 4.35}
TSG_CFG = {"lots": 1, "mtm_sl": 3500, "mtm_sl_per_lot": 3500, "mtm_sl_hard_mult": 1.05,
           "legs": [{"id": "L1", "action": "SELL", "opt_type": "CE", "lots": 1},
                    {"id": "L2", "action": "SELL", "opt_type": "PE", "lots": 1},
                    {"id": "L3", "action": "BUY", "opt_type": "CE", "lots": 1},
                    {"id": "L4", "action": "BUY", "opt_type": "PE", "lots": 1}]}


def ce_close_for(mtm):
    """The 25550CE close that puts the backtest's MTM at `mtm` (PE 100, wings 4.00 each)."""
    return round(164.95 - 92.0 - mtm / 65.0, 2)


def tsg_day(ce_pts=None, carried=False, bt_out=(10, 5), cfg=None):
    pts = ce_pts or {(9, 16): 73.0, (9, 30): ce_close_for(-2570), (10, 4): ce_close_for(-3526.25),
                     (10, 5): ce_close_for(-3100), (10, 32): ce_close_for(-3601), (10, 33): ce_close_for(-3903)}
    STATE["candles"] = {CE: series(pts, 73.0), PE: series({}, 100.0), WC: series({}, 4.0), WP: series({}, 4.0)}
    marks = {s: dict(((c[0], c[4]) for c in cs)) for s, cs in STATE["candles"].items()}
    et = T(9, 16) - (86400 if carried else 0)
    bx, ax = T(*bt_out), T(10, 33, 4)
    STATE["bt"] = [bt_leg(s, "BUY" if s in (WC, WP) else "SELL", et, bx, BT_IN[s], marks[s][bx], "MTM_SL", 65)
                   for s in (CE, PE, WC, WP)]
    STATE["app"] = [app_raw(s, s not in (WC, WP), et + 3, ax, APP_IN[s], marks[s][T(10, 33)], "MTM_SL", 65)
                    for s in (CE, PE, WC, WP)]
    STATE["cfg"] = copy.deepcopy(cfg or TSG_CFG)
    return run("TSG_V2")


res = tsg_day()
sn = row(res, CE).get("stop_near") or {}
check("TC-PAR-0204 Tigris 2: MTM stop −₹3,500; at the 10:04 close the backtest's MTM −3,526, the app's −3,367 (₹159 "
      "more credit) → every leg of the basket 'MTM stop near the line', the backtest's",
      all((row(res, x).get("stop_near") or {}).get("near") is True for x in (CE, PE, WC, WP))
      and sn.get("kind") == "mtm" and sn.get("stopped") == "bt" and sn.get("at") == "10:04" and sn.get("level") == 3500
      and round(sn.get("bt_mtm") or 0) == -3526 and round(sn.get("app_mtm") or 0) == -3367, sn)
check("TC-PAR-0205 the note gives both MTMs, the 159 apart and when the app stopped",
      all(x in (sn.get("text") or "") for x in ("3,526", "3,367", "159", "10:33")), sn.get("text"))
s = res.get("summary") or {}
check("TC-PAR-0206 verdict stays 'same trades, timing differs'; line 'Tigris 2 (live) ⚠ stop near the line' "
      "(was '⚠ exit 28.5 min apart')",
      s.get("verdict") == "same trades, timing differs" and s.get("stop_timing") is True
      and PC.line_for(res) == "Tigris 2 (live) ⚠ stop near the line", (s.get("verdict"), PC.line_for(res)))

pts = {(9, 16): 73.0, (9, 40): ce_close_for(-3540 - 159.25), (9, 41): ce_close_for(-2900),
       (10, 4): ce_close_for(-3526.25), (10, 5): ce_close_for(-3100), (10, 33): ce_close_for(-3903)}
res = tsg_day(ce_pts=pts)
check("TC-PAR-0207 the app's MTM was past −3,500 too (09:40 close): not near, line keeps the exit gap",
      (row(res, CE).get("stop_near") or {}).get("near") is False and "stop near" not in PC.line_for(res),
      (row(res, CE).get("stop_near"), PC.line_for(res)))

pts = {(9, 16): 73.0, (10, 4): ce_close_for(-3400), (10, 5): ce_close_for(-3100), (10, 33): ce_close_for(-3903)}
res = tsg_day(ce_pts=pts)
check("TC-PAR-0208 no close of the backtest's past the stop (its hard stop fired inside a minute): no label",
      not row(res, CE).get("stop_near"), row(res, CE).get("stop_near"))

res = tsg_day(carried=True)
check("TC-PAR-0209 a leg carried in from the day before: the day's MTM is not this sum → no label, run completes",
      res.get("ok") and not any(r.get("stop_near") for r in res.get("rows") or []),
      [r.get("stop_near") for r in res.get("rows") or []] or res.get("error"))

print(f"\n{PASSES[0]} passed, {len(FAILS)} failed")
if FAILS:
    print("FAILED:", FAILS)
    sys.exit(1)
