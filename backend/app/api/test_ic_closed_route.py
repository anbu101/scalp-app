# backend/app/api/test_ic_closed_route.py
#
# ── CLOSED_RECENT_20260921 ── behavioural suite for GET /api/ic/{sid}/closed.
# Calls the route function directly (no TestClient — build-Mac httpx pin).
# Timestamps are on the REAL epoch clock: "today" is compared to time.time().
#
#   cd backend && PYTHONPATH=$PWD python3 app/api/test_ic_closed_route.py

import os
import sqlite3
import sys
import tempfile
import time

import app.api.ic_state_routes as R
from app.license import license_state

FAILS = []


def check(name, cond, detail=""):
    print(f"  {'PASS' if cond else 'FAIL'}  {name}" + (f"  [{detail}]" if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


NOW = int(time.time())
DAY0 = R._ic_day_start(NOW)
db = os.path.join(tempfile.mkdtemp(prefix="ic_closed_"), "app.db")
R._ic_db_path = lambda: db
_real_level = license_state.ui_level


def set_admin(on):
    license_state.ui_level = (lambda: "admin") if on else (lambda: "standard")


with sqlite3.connect(db) as c:
    c.executescript("""
    CREATE TABLE paper_trades (paper_trade_id TEXT, strategy_name TEXT, symbol TEXT,
      trade_direction TEXT, qty INTEGER, lots INTEGER, entry_price REAL, exit_price REAL,
      exit_reason TEXT, entry_time INTEGER, exit_time INTEGER, state TEXT,
      pnl_value REAL, total_charges REAL, net_pnl REAL, group_id TEXT, trade_class TEXT);
    CREATE TABLE trades (trade_id TEXT, strategy_id TEXT, symbol TEXT, trade_direction TEXT,
      qty INTEGER, entry_price REAL, exit_price REAL, exit_reason TEXT, entry_time INTEGER,
      exit_time INTEGER, state TEXT, group_id TEXT, trade_class TEXT);
    """)


def paper(sid, gid, cls, sym, direction, ent, ext, reason, ent_ts, ext_ts, qty=650):
    state = "OPEN" if ext_ts is None else "CLOSED"
    g = c_ = n = None
    if ext is not None:
        g = (ent - ext) * qty if direction == "SHORT" else (ext - ent) * qty
        c_ = 50.0
        n = g - c_
    with sqlite3.connect(db) as c:
        c.execute("INSERT INTO paper_trades VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                  (f"{gid}{cls}", sid, sym, direction, qty, qty // 65, ent, ext, reason,
                   ent_ts, ext_ts, state, g, c_, n, gid, cls))


def live(sid, gid, cls, sym, direction, ent, ext, reason, ent_ts, ext_ts, qty=650):
    with sqlite3.connect(db) as c:
        c.execute("INSERT INTO trades VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                  (f"{gid}{cls}", sid, sym, direction, qty, ent, ext, reason, ent_ts, ext_ts,
                   "PROTECTED" if ext_ts is None else "CLOSED", gid, cls))


def condor(book, sid, gid, ent_ts, exits, prices):
    """prices: {cls: (sym, dir, entry, exit)}, exits: {cls: (reason, ts)}"""
    for cls, (sym, d, ent, ext) in prices.items():
        reason, ts = exits.get(cls, (None, None))
        book(sid, gid, cls, sym, d, ent, ext if ts else None, reason, ent_ts, ts)


LEGS = {"L1": ("NIFTY2692223400CE", "SHORT", 63.5, 40.0), "L2": ("NIFTY2692223400PE", "SHORT", 85.0, 60.0),
        "L3": ("NIFTY2692223750CE", "LONG", 2.8, 1.0),    "L4": ("NIFTY2692222850PE", "LONG", 3.75, 1.5)}
ALL_NEXT = lambda ts: {k: ("NEXT_OPEN", ts) for k in LEGS}

print("── 1. helpers")
check("IST day start on the real clock", DAY0 <= NOW < DAY0 + 86400 and (DAY0 + 19800) % 86400 == 0)
check("weekly symbol shortens", R._ic_short("NIFTY2692223400CE") == "23400CE")
check("monthly symbol shortens", R._ic_short("NIFTY26SEP23400PE") == "23400PE")
check("unparseable symbol comes back whole", R._ic_short("WEIRD") == "WEIRD")

print("── 2. paper condor entered yesterday, NEXT_OPEN today → counts TODAY")
set_admin(True)
condor(paper, "IC_V2", "gA", DAY0 - 50000, ALL_NEXT(DAY0 + 60), LEGS)
s = R.get_ic_closed("IC_V2")
g = s["groups"][0] if s["groups"] else {}
check("one group, not four legs", s["ok"] and len(s["groups"]) == 1 and g.get("legs") == 4)
check("label = shorts, sub = wings", g.get("label") == "23400CE / 23400PE" and g.get("sub") == "wings 23750CE / 22850PE", str(g))
check("credit = 63.5+85-2.8-3.75 = 141.95", g.get("entry") == 141.95, str(g.get("entry")))
check("debit = 40+60-1-1.5 = 97.5", g.get("exit") == 97.5, str(g.get("exit")))
exp_gross = (141.95 - 97.5) * 650
check("gross = (credit-debit)*qty", abs(g.get("gross", 0) - exp_gross) < 0.01, f"{g.get('gross')} vs {exp_gross}")
check("net = gross - booked charges (4×50)", abs(g.get("net", 0) - (exp_gross - 200)) < 0.01)
check("today by EXIT ts, single reason collapsed", g.get("today") is True and g.get("reason") == "NEXT_OPEN")
check("today_net / closed_today", abs(s["today_net"] - (exp_gross - 200)) < 0.01 and s["closed_today"] == 1)
check("lots from the short legs", g.get("lots") == 10)
# ── CLOSED_LIKE_TRADES_20261230 ── (TD-430) the legs the card unfolds, named as the rows of the Trades page
_l = {x["symbol"]: x for x in g.get("leg_rows", [])}
check("every leg with its own prices, times and P&L; together they are the group's", len(_l) == 4
      and {k: _l["NIFTY2692223400CE"][k] for k in ("trade_direction", "qty", "lots", "entry_price", "exit_price", "exit_reason", "charges")}
      == {"trade_direction": "SHORT", "qty": 650, "lots": 10, "entry_price": 63.5, "exit_price": 40.0, "exit_reason": "NEXT_OPEN", "charges": 50}
      and _l["NIFTY2692222850PE"]["trade_direction"] == "LONG" and _l["NIFTY2692223400CE"]["exit_time"] == DAY0 + 60
      and abs(sum(x["pnl_value"] - x["charges"] for x in _l.values()) - g["net"]) < 0.02, str(_l))

print("── 3. partially closed condor is NOT a closed position")
condor(paper, "IC_V2", "gB", DAY0 + 100, {"L1": ("SL", DAY0 + 500)}, LEGS)
s = R.get_ic_closed("IC_V2")
check("group with open legs excluded", [x["group_id"] for x in s["groups"]] == ["PAPER:gA"])

print("── 4. mixed reasons, exit 1s before IST midnight → not today")
ex = ALL_NEXT(DAY0 - 1); ex["L1"] = ("SL", DAY0 - 4000)
condor(paper, "IC_V2", "gC", DAY0 - 90000, ex, LEGS)
s = R.get_ic_closed("IC_V2")
gc = next(x for x in s["groups"] if x["group_id"] == "PAPER:gC")
check("group exit = LAST leg exit; 1s before midnight is not today", gc["exit_ts"] == DAY0 - 1 and gc["today"] is False)
check("reason summary counts legs", gc["reason"] == "NEXT_OPEN×3 · SL×1", gc["reason"])
check("newest exit first", [x["group_id"] for x in s["groups"]] == ["PAPER:gA", "PAPER:gC"])
check("yesterday's net not in today_net", s["closed_today"] == 1)

print("── 5. sid isolation + unknown sid fails closed")
condor(paper, "IC_V1", "gV1", DAY0 + 10, ALL_NEXT(DAY0 + 20), LEGS)
check("IC_V1 sees only its own group", [x["group_id"] for x in R.get_ic_closed("IC_V1")["groups"]] == ["PAPER:gV1"])
check("IC_V2 unchanged by IC_V1 rows", len(R.get_ic_closed("IC_V2")["groups"]) == 2)
try:
    R.get_ic_closed("IC_V9"); ok = False
except Exception as e:
    ok = getattr(e, "status_code", None) == 404
check("unknown sid → 404", ok)

print("── 6. LIVE book: P&L derived, charges modelled, missing exit price → approx")
condor(live, "IC_V1", "gL", DAY0 + 30, ALL_NEXT(DAY0 + 90), LEGS)
s = R.get_ic_closed("IC_V1")
gl = next(x for x in s["groups"] if x["group_id"] == "LIVE:gL")
check("live gross is direction-aware", abs(gl["gross"] - exp_gross) < 0.01, str(gl["gross"]))
check("live charges modelled (>0) and net = gross - charges", gl["charges"] > 0 and abs(gl["net"] - (gl["gross"] - gl["charges"])) < 0.01)
check("exact live group not flagged approx", gl["approx"] is False and gl["book"] == "LIVE")
lp = dict(LEGS); lp["L1"] = ("NIFTY2692223400CE", "SHORT", 63.5, None)
for cls, (sym, d, ent, ext) in lp.items():
    live("IC_V1", "gM", cls, sym, d, ent, ext, "BROKER_EXIT" if ext is None else "NEXT_OPEN", DAY0 + 40, DAY0 + 95)
gm = next(x for x in R.get_ic_closed("IC_V1")["groups"] if x["group_id"] == "LIVE:gM")
check("leg without exit price → approx, debit withheld", gm["approx"] is True and gm["exit"] is None)

print("── 7. adjustment legs")
adj = dict(LEGS); adj["L1A"] = ("NIFTY2692223500CE", "LONG", 20.0, 30.0)
condor(paper, "IC_V2", "gD", DAY0 + 200, {k: ("EOD", DAY0 + 300) for k in adj}, adj)
gd = next(x for x in R.get_ic_closed("IC_V2")["groups"] if x["group_id"] == "PAPER:gD")
check("adj leg in sub + folded into net, not into the label", gd["sub"].endswith("+1 adj") and gd["label"] == "23400CE / 23400PE" and gd["legs"] == 5)

print("── 8. masking + limit + resilience")
set_admin(False)
check("standard licence: reasons masked", all(x["reason"] == "CLOSED" for x in R.get_ic_closed("IC_V2")["groups"]))
set_admin(True)
check("limit honoured", len(R.get_ic_closed("IC_V2", limit=1)["groups"]) == 1)
check("today_net independent of limit", R.get_ic_closed("IC_V2", limit=1)["today_net"] == R.get_ic_closed("IC_V2")["today_net"])
print("── 8b. a condor carried overnight whose adjustment leg closed YESTERDAY (CLOSED_TODAY_LEGS_20261030)")
_before = R.get_ic_closed("IC_V1")["today_net"]
_y_in, _y_sl, _t_out = DAY0 - 86400 + 3 * 3600, DAY0 - 86400 + 5 * 3600, DAY0 + 3 * 3600   # yesterday 09:18-ish / 11:18-ish, today 08:xx
for cls, sym, d, e, x, xt in (("CE", "N22900CE", "SHORT", 50.0, 20.0, _t_out), ("PE", "N22500PE", "SHORT", 45.0, 12.0, _t_out),
                              ("CW", "N23650CE", "LONG", 2.0, 0.5, _t_out), ("PW", "N21450PE", "LONG", 2.0, 0.4, _t_out),
                              ("PEA", "N22500PE", "SHORT", 60.0, 98.0, _y_sl)):
    paper("IC_V1", "gX", cls, sym, d, e, x, "SL" if cls == "PEA" else "NEXT_OPEN", _y_in, xt)
_after = R.get_ic_closed("IC_V1")
_gx = next(x for x in _after["groups"] if x["group_id"] == "PAPER:gX")
_net = lambda d, e, x: ((e - x) if d == "SHORT" else (x - e)) * 650 - 50.0      # noqa: E731
_today_legs = _net("SHORT", 50, 20) + _net("SHORT", 45, 12) + _net("LONG", 2, .5) + _net("LONG", 2, .4)
_adj = _net("SHORT", 60, 98)
check("group row keeps the WHOLE position's net (today's legs + yesterday's adjustment)", abs(_gx["net"] - (_today_legs + _adj)) < 0.01, _gx)
check("…split into net_today / net_earlier with the earlier exit stamp",
      abs(_gx["net_today"] - _today_legs) < 0.01 and abs(_gx["net_earlier"] - _adj) < 0.01 and _gx["earlier_ts"] == _y_sl, _gx)
check("header 'today' adds ONLY legs exited today — yesterday's stop stays in yesterday",
      abs((_after["today_net"] - _before) - _today_legs) < 0.01, (_before, _after["today_net"], _today_legs))
# a leg closed today inside a condor that is still OPEN counts today too (as the Dashboard row does)
paper("IC_V1", "gY", "PEA", "N22400PE", "SHORT", 40.0, 70.0, "SL", DAY0 + 3600, DAY0 + 2 * 3600)
paper("IC_V1", "gY", "CE", "N23000CE", "SHORT", 55.0, None, None, DAY0 + 3600, None)
_after2 = R.get_ic_closed("IC_V1")
check("a stop taken today inside a still-open condor is in today's total",
      abs((_after2["today_net"] - _after["today_net"]) - _net("SHORT", 40, 70)) < 0.01 and
      not any(x["group_id"] == "PAPER:gY" for x in _after2["groups"]), _after2["today_net"])

R._ic_db_path = lambda: os.path.join(os.path.dirname(db), "missing", "nope.db")
r = R.get_ic_closed("IC_V2")
check("unreadable DB never raises", r["groups"] == [] and "today_net" in r)
R._ic_db_path = lambda: db

with sqlite3.connect(db) as c:
    c.execute("ALTER TABLE trades RENAME COLUMN trade_class TO leg_tag")
r = R.get_ic_closed("IC_V2")
check("schema drift is SURFACED, paper book still served", r.get("warnings") and len(r["groups"]) >= 3, str(r.get("warnings")))

print("── 9. existing endpoints untouched")
st = R.get_ic_state("IC_V2")
check("/state still answers with its keys", {"mode", "engine_up", "group", "latched_today"} <= set(st))

print("── 10. trailing SL of an adjustment buy (IC_TRAIL_VIEW_20261222, TD-319)")
import types   # noqa: E402
import app.engine.ic.ic_runtime as IR   # noqa: E402
_mk_leg = lambda lid, **k: types.SimpleNamespace(**dict(dict(   # noqa: E731
    leg_id=lid, action="BUY", opt_type="PE", symbol=lid, qty=130, entry_price=86.75, sl=60.72, tp=None, state="OPEN", exit_price=None,
    exit_reason=None, mtc_repinned=False, wing_fallback=False, pnl=lambda: None), **k))
_view = {"armed": True, "high": 160.0, "arm_at": 151.81, "sl": 120.0, "arm_pct": 75.0, "give_pct": 25.0}
_core = types.SimpleNamespace(legs={k: _mk_leg(k) for k in ("L2", "L2A")}, state="OPEN", mtc_fired=False, double_sl_minute=False)
_gm = types.SimpleNamespace(_latch_today=lambda: True, current_group=lambda: _core, leg_runtime=lambda lid: {}, is_paper=lambda: False,
                            trail_view=lambda lid: dict(_view) if lid == "L2A" else None)
_keep_rt = (IR.get_ic_manager, IR.get_ic_engine)
IR.get_ic_manager, IR.get_ic_engine = (lambda sid: _gm), (lambda sid: object())
_g1 = R.get_ic_state("IC_V4")["group"]
_view.update(high=200.0, sl=150.0)
_g2 = R.get_ic_state("IC_V4")["group"]
IR.get_ic_manager, IR.get_ic_engine = _keep_rt
_by = lambda g: {x["leg_id"]: x["trail"] for x in g["legs"]}   # noqa: E731
check("TC-IC4-0215 /state gives each leg its trailing SL as the engine has it now (none for a leg without one): a new high "
      "and the SL it gives are in the next answer", _by(_g1) == {"L2": None, "L2A": dict(_view, high=160.0, sl=120.0)}
      and _by(_g2) == {"L2": None, "L2A": _view}, str((_g1, _g2)))

license_state.ui_level = _real_level
print()
if FAILS:
    print(f"  {len(FAILS)} FAILED: {FAILS}")
    sys.exit(1)
print("  ALL CHECKS PASSED")
