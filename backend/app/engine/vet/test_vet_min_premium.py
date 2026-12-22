# backend/app/engine/vet/test_vet_min_premium.py
#
# ── VET_MIN_PREMIUM_20261222 ── Velvet takes no option under ₹30 (TD-324). 22 Dec 2026, LIVE:
# NIFTY26D2225350PE sold at ₹11.15 at 14:00 on expiry day.
#
#   TC-VET-0415  live default: premium_min 30, with premium_min_set
#   TC-VET-0416  manager: an ₹11.15 pick is not traded and the log says why; the same signal trades at the
#                next bar once the price is ₹30; exactly ₹30 is allowed; 0 = off trades the ₹11.15 one
#   TC-VET-0417  manager: a refused pick uses none of the day's 2 entries; a flip whose new side is too
#                cheap still closes the open position
#   TC-VET-0418  loader: a file saved before this (premium_min 0, no premium_min_set) reads ₹30 and stays
#                untouched on disk; a BUY config and a typed value keep theirs
#   TC-VET-0419  loader: once saved from Settings the file's value is followed, 0 (off) too
#   TC-VET-0420  loop: a Settings change reaches the running manager, alone or with the strike keys; a
#                degraded or unreadable value changes nothing
#   TC-VET-0421  the live-replay view reads the same value as the live engine
#   TC-VET-0422  backtest runner: with 30 every trade entered at ₹30 or more, the skips are counted, and a
#                skipped signal is taken at a later bar; the runner's own default stays 0 (old runs repeat)
#
# Run from backend/:  python app/engine/vet/test_vet_min_premium.py

from __future__ import annotations

import json
import os
import sys
import tempfile
from datetime import date
from pathlib import Path

HOME = tempfile.mkdtemp(prefix="vet_min_prem_home_")   # throw-away HOME (DEF-113)
os.environ["HOME"] = os.environ["USERPROFILE"] = HOME
for _v in ("SCALP_APP_HOME", "DB_PATH", "SCALP_DATA_DIR"):
    os.environ.pop(_v, None)
BACKEND = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(BACKEND))
sys.path.insert(0, str(BACKEND / "app" / "backtest" / "vet"))

from app.backtest.replay import live_replay as LR  # noqa: E402
from app.config import strategy_loader as SL  # noqa: E402
from app.engine.vet import vet_manager as VM, vet_selection_loop as LOOP  # noqa: E402
from app.engine.vet.vet_common import VetRepo  # noqa: E402
from app.engine.vet.vet_live_core import FLIP  # noqa: E402

N, FAILS = [0], []


def chk(name, cond, detail=""):
    N[0] += 1
    print(("  PASS  " if cond else "  FAIL  ") + name + ("" if cond else f"  {detail}"))
    if not cond:
        FAILS.append(name)


D = SL.DEFAULT_STRATEGY_CONFIGS["VET_V1"]
print("── default ──")
chk("TC-VET-0415 default is ₹30, marked as seen", D["premium_min"] == 30 and D["premium_min_set"] is True)

print("── manager ──")
LOG = []
_real_log = VM.write_audit_log
VM.write_audit_log = lambda m, *a, **k: (LOG.append(str(m)), _real_log(m, *a, **k))
PX = {"CE": 11.15, "PE": 11.15}
SPOT = 25373.0


def chain(side, ts):
    """ATM costs PX[side]; far strikes fall to wing prices."""
    out = []
    for k in range(24500, 26300, 50):
        otm = (k - 25350) if side == "CE" else (25350 - k)
        px = PX[side] - otm * 0.05 if otm >= 0 else PX[side] - otm
        out.append({"tradingsymbol": f"NIFTY26D22{k}{side}", "token": k, "strike": float(k), "expiry": "2026-12-22",
                    "instrument_type": side, "ltp": round(max(0.05, px), 2)})
    return out


def mk(**extra):
    cfg = {**json.loads(json.dumps(D)), "_spot": SPOT, "atm_offset": 0, "atm_offset_by_dte": {}, **extra}
    repo = VetRepo(os.path.join(tempfile.mkdtemp(prefix="vet_mp_"), "v.db"))
    repo.ensure_schema()
    return VM.VetManager(cfg, repo=repo, chain_fn=chain, quote_fn=lambda s: 20.0, executor=None, mode="PAPER")


T0 = 1797928200    # 22 Dec 2026, 14:00 IST
m = mk()
p = m.open_position("PE", ts=T0, bar_ts=T0, condition=1)
chk("TC-VET-0416 ₹11.15 is not traded", p is None and m.pos is None, p)
chk("TC-VET-0416 …and the log says why", any("11.15 is under the ₹30 minimum" in x for x in LOG), LOG[-3:])
chk("TC-VET-0417 a refused pick uses none of the day's entries", m._day_entries == 0, m._day_entries)
PX["PE"] = 29.95
chk("TC-VET-0416 ₹29.95 is not traded", m.open_position("PE", ts=T0 + 300, bar_ts=T0 + 300, condition=1) is None)
PX["PE"] = 30.0
p = m.open_position("PE", ts=T0 + 600, bar_ts=T0 + 600, condition=1)
chk("TC-VET-0416 exactly ₹30 trades at a later bar, with its wing",
    p is not None and p["main"]["strike"] == 25350 and p["wing"] is not None, p)
r = m.on_decision({"action": FLIP, "side": "CE", "bar_ts": T0 + 900, "condition": -1, "reason": "FLIP"}, ts=T0 + 900)
chk("TC-VET-0417 a flip into an ₹11.15 option closes the open one and stays flat",
    r and r["flip"] and r["closed"] and not r["opened"] and m.pos is None, r)
PX["PE"] = 11.15
m0 = mk(premium_min=0)
chk("TC-VET-0416 0 = off trades the ₹11.15 one", m0.open_position("PE", ts=T0, bar_ts=T0, condition=1) is not None)

print("── loader ──")
path = SL._get_strategy_path("VET_V1")
chk("the suite writes only under its own HOME", str(path).startswith(HOME) or str(path).startswith(os.path.realpath(HOME)), path)
path.parent.mkdir(parents=True, exist_ok=True)
OLD = {k: v for k, v in D.items() if k != "premium_min_set"}


def saved(**kw):
    path.write_text(json.dumps({**OLD, "premium_min": 0, **kw}))
    return SL.load_strategy_config("VET_V1")


c = saved(trade_execution_mode="LIVE", quantity={"lot_size": 65, "lots": 1})
chk("TC-VET-0418 a file saved before this reads ₹30; its other values stay",
    c["premium_min"] == 30 and c["trade_execution_mode"] == "LIVE" and c["quantity"]["lots"] == 1, c)
raw = json.loads(path.read_text())
chk("TC-VET-0418 …and the file is untouched", raw["premium_min"] == 0 and "premium_min_set" not in raw)
chk("TC-VET-0421 the replay view reads ₹30 too", LR.live_cfg("VET_V1")[0].get("premium_min") == 30)
chk("TC-VET-0418 a BUY config keeps 0", saved(leg_action="BUY")["premium_min"] == 0)
chk("TC-VET-0418 a typed value stays", saved(premium_min=45)["premium_min"] == 45)
raw = {k: v for k, v in OLD.items() if k != "premium_min"}
path.write_text(json.dumps(raw))
chk("TC-VET-0418 a file without the key reads ₹30", SL.load_strategy_config("VET_V1")["premium_min"] == 30)
c = saved()
SL.save_strategy_config("VET_V1", {**c, "premium_min": 0})
chk("TC-VET-0419 0 saved from Settings is followed", SL.load_strategy_config("VET_V1")["premium_min"] == 0
    and LR.live_cfg("VET_V1")[0].get("premium_min") == 0)
SL.save_strategy_config("VET_V1", {**c, "premium_min": 40})
chk("TC-VET-0419 40 saved from Settings is followed", SL.load_strategy_config("VET_V1")["premium_min"] == 40)

print("── Settings change while running ──")
m = mk()
keep = {"atm_offset": 0, "atm_offset_by_dte": {}}
sync = LOOP.sync_strike_offsets
chk("TC-VET-0420 nothing changed → None", sync(m, lambda: ({**keep, "premium_min": 30}, False)) is None)
ch = sync(m, lambda: ({**keep, "premium_min": 45}, False))
chk("TC-VET-0420 45 is followed", ch == "minimum premium ₹30 → ₹45" and m.cfg["premium_min"] == 45, ch)
ch = sync(m, lambda: ({"atm_offset": -1, "atm_offset_by_dte": {}, "premium_min": 0}, False))
chk("TC-VET-0420 off, together with a strike change", ch == "offset +0 every day → offset -1 every day; minimum premium ₹45 → off"
    and m.cfg["premium_min"] == 0 and m.cfg["atm_offset"] == -1, ch)
chk("TC-VET-0420 a degraded read changes nothing", sync(m, lambda: ({"premium_min": 30}, True)) is None and m.cfg["premium_min"] == 0)
m.cfg["premium_min"] = 30
chk("TC-VET-0420 an unreadable value changes nothing",
    sync(m, lambda: ({"atm_offset": -1, "atm_offset_by_dte": {}, "premium_min": "x"}, False)) is None and m.cfg["premium_min"] == 30)

print("── backtest runner ──")
from app.backtest.vet import backtest_vet_runner as RUN  # noqa: E402
from test_vet_dte_lots import build_corpus  # noqa: E402
db = os.path.join(tempfile.mkdtemp(prefix="vet_mp_bt_"), "c.db")
build_corpus(db)


def bt(**kw):
    return RUN.run_vet_backtest(db_path=db, strategy_id="VET_V1", underlying="NIFTY", date_from=date(2024, 1, 22),
                                date_to=date(2024, 3, 22),
                                config_override={"timeframe_minutes": 5, "lots": 10, "underlying": "NIFTY", "leg_action": "SELL",
                                                 "atm_offset": 0, "hedge_enabled": True, "hedge_max_premium": 4, "eod_square": False,
                                                 "rollover_enabled": False, "entry_cutoff_time": "15:00", **kw})


a, b = bt(), bt(premium_min=30)
ea, eb = [t.entry_price for t in a["trades"]], [t.entry_price for t in b["trades"]]
chk("TC-VET-0422 the corpus has entries under ₹30 to refuse", len(ea) > 10 and min(ea) < 30, (len(ea), ea and min(ea)))
chk("TC-VET-0422 with 30 none is under ₹30", eb and min(eb) >= 30, eb and min(eb))
chk("TC-VET-0422 the skips are counted", b["summary"]["diag_vet"]["premium_veto_entries"] > 0
    and a["summary"]["diag_vet"]["premium_veto_entries"] == 0)
ta, tb = {t.entry_ts for t in a["trades"]}, {t.entry_ts for t in b["trades"]}
low = [t for t in a["trades"] if t.entry_price < 30]
chk("TC-VET-0422 a skipped signal is taken at a later bar", any(any(t.entry_ts < x <= t.entry_ts + 6 * 3600 for x in tb - ta) for t in low))
chk("TC-VET-0422 the runner's own default stays 0", float(RUN.DEFAULT_VET_CONFIG["premium_min"]) == 0.0)

if FAILS:
    print(f"\n{len(FAILS)} of {N[0]} FAILED")
    sys.exit(1)
print(f"\nALL {N[0]} VET MINIMUM PREMIUM CHECKS PASSED")
