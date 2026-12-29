# backend/app/backtest/tsg/test_tsg_v2_held.py
#
# ── TSG_V2_HELD_20261217 ── (DEF-205) Tigris 2 backtest parity with live: the bank's
# RESTRIKE re-entry and the adjustment buy never take a contract the basket holds when
# they land, as live's TsgV2DayCore.pick leaves out every open or pending leg (the noon
# buy included). TSG_V1 picks as before. The pure core (simulate_tsg_day), the live pick
# side by side, and the runner end to end on a synthetic day (a temp DB, never
# backtest.db). TC-TSG2-0054 … TC-TSG2-0060, TC-TSG2-0075.
#
# Run: python3 backend/app/backtest/tsg/test_tsg_v2_held.py

import os
import sqlite3
import sys
import tempfile
from datetime import date, timedelta
from pathlib import Path

BACKEND = str(Path(__file__).resolve().parents[3])
if BACKEND not in sys.path:
    sys.path.insert(0, BACKEND)
os.environ.setdefault("SCALP_LOT_SIZE_OFFLINE", "1")

from app.backtest.ic.ic_v1_engine import select_strike  # noqa: E402
from app.backtest.tsg.backtest_tsg_runner import (  # noqa: E402
    TSG_V2_BT_DEFAULTS, run_tsg_backtest, simulate_tsg_day,
)

Q = 650
HEDGES = {"L1": "L3", "L2": "L4"}
MIN = list(range(0, 900, 60))          # minute 120 plays "12:00"; 840 is the EOD minute
BANK = dict(mtm_bank_target=35000.0, bank_mode="RESTRIKE")


def _legs():
    return [
        {"id": "L1", "action": "SELL", "entry_price": 100.0, "qty": Q, "opt_type": "CE", "premium_max": 120, "symbol": "S_CE"},
        {"id": "L2", "action": "SELL", "entry_price": 100.0, "qty": Q, "opt_type": "PE", "premium_max": 120, "symbol": "S_PE"},
        {"id": "L3", "action": "BUY", "entry_price": 5.0, "qty": Q, "opt_type": "CE", "premium_max": 5, "symbol": "W_CE"},
        {"id": "L4", "action": "BUY", "entry_price": 5.0, "qty": Q, "opt_type": "PE", "premium_max": 5, "symbol": "W_PE"},
    ]


def _marks(over=None):
    base = {"L1": 100.0, "L2": 100.0, "L3": 5.0, "L4": 5.0}
    out = {m: dict(base) for m in MIN}
    for m, d in (over or {}).items():
        for mm in MIN:
            if mm >= m:
                out[mm].update(d)
    return out


class Chain:
    """The runner's RESTRIKE pick over a stub chain {type: {symbol: price | {from_minute: price}}}:
    the highest premium ≤ cap (the backtest's select_strike), leaving out `held` when one is given.
    calls = [(minute, type, cap, held set or None)]."""

    def __init__(self, chain):
        self.chain, self.calls = chain, []

    def px(self, ot, s, m):
        v = self.chain[ot][s]
        if isinstance(v, dict):
            ks = [k for k in v if k <= m]
            return v[max(ks)] if ks else None
        return v

    def ladder(self, m):
        return {ot: [(s, self.px(ot, s, m)) for s in syms] for ot, syms in self.chain.items()}

    def __call__(self, m, ot, cap, *held):
        h = set(held[0]) if held else None
        self.calls.append((m, ot, cap, h))
        pool = [(s, p) for s, p in self.ladder(m).get(ot, []) if p is not None and not (h and s in h)]
        pick = select_strike(pool, cap)
        if pick is None:
            return None
        marks = {mm: self.px(ot, pick[0], mm) for mm in MIN if mm >= m}
        return {"symbol": pick[0], "entry_price": marks[m], "marks": marks,
                "strike": 0, "expiry": "2026-12-22"}


def _noon(sym, ot, path, hl=None):
    """The noon buy: at minute 120 it takes `sym` priced by `path` {minute: close} unless held."""
    def pick(m, d, cap, held):
        if sym in held:
            return None
        close = {mm: px for mm, px in path.items() if mm >= m}
        return {"symbol": sym, "price": close[m], "close": close, "hl": dict(hl or {}),
                "strike": 0, "expiry": "2026-12-22"}
    return {"ts": 120, "dir": ot, "cap": 120.0, "stop_pct": 40.0, "be_pct": 50.0, "qty": Q,
            "min_mtm": 0.0, "pick_fn": pick, "check_ts": None}


def _flat(px, frm=120, **chg):
    """{minute: px} from `frm`, changed at the minutes given as m300=…"""
    out, cur = {}, px
    chg = {int(k[1:]): v for k, v in chg.items()}
    for m in MIN:
        if m in chg:
            cur = chg[m]
        if m >= frm:
            out[m] = cur
    return out


# the basket banks at minute 240 (both shorts 100 → 40: +₹78,000 ≥ ₹35,000); the shorts re-enter at 300
BANKED = _marks({240: {"L1": 40.0, "L2": 40.0}})


def _bank_day(chain, noon, skip_held=True):
    ch = Chain(chain)
    r = simulate_tsg_day(_legs(), MIN, _marks({240: {"L1": 40.0, "L2": 40.0}}), 0.0,
                         hedge_map=dict(HEDGES), restrike_fn=ch, noon=noon, skip_held=skip_held, **BANK)
    return r, ch


NOON_PE = ("N_PE", "PE", _flat(110.0))
CHAIN_A = {"CE": {"S_CE": 40.0, "C2": 100.0}, "PE": {"S_PE": 40.0, "N_PE": 110.0, "P2": 90.0}}


def test_tc_tsg2_0054_bank_reentry_skips_the_noon_buy():
    """TC-TSG2-0054: the noon buy holds the dearest PE ≤ ₹120 (N_PE ₹110) when the bank re-enters the
    shorts: the PE short is re-sold one strike away (P2 ₹90), never on the noon buy's contract."""
    r, _ = _bank_day(CHAIN_A, _noon(*NOON_PE))
    assert r["banks"] == 1, r["banks"]
    re = r["reentries"]
    assert (re["L1#1"]["symbol"], re["L2#1"]["symbol"]) == ("C2", "P2"), re
    assert r["noon"]["symbol"] == "N_PE" and r["noon"]["reason"] == "EOD", r["noon"]


def test_tc_tsg2_0055_adjustment_buy_skips_the_noon_buy():
    """TC-TSG2-0055: after the CE short's IV stop the CE adjustment buy (cap ₹110) lands while the noon
    CE (N_CE ₹105, the dearest ≤ ₹110) is open: it buys C2 (₹95), never the noon buy's contract."""
    ch = Chain({"CE": {"S_CE": 130.0, "N_CE": 105.0, "C2": 95.0, "W_CE": 5.0}, "PE": {"S_PE": 100.0}})
    ivs = {m: {"L1": 0.20 if m >= 180 else 0.10, "L2": 0.10} for m in MIN}
    r = simulate_tsg_day(_legs(), MIN, _marks({180: {"L1": 130.0}}), 0.0,
                         iv_by_minute=ivs, hedge_map=dict(HEDGES), iv_thresholds={"L1": 0.14, "L2": 0.14},
                         restrike_fn=ch, adj_caps={"CE": 110.0, "PE": 0.0}, adj_after_iv=True,
                         noon=_noon("N_CE", "CE", _flat(105.0)), skip_held=True)
    assert r["exits"]["L1"]["reason"] == "IV_SL" and r["exits"]["L1"]["ts"] == 180, r["exits"]["L1"]
    adj = [v for v in r["reentries"].values() if v.get("action") == "BUY"]
    assert len(adj) == 1 and adj[0]["symbol"] == "C2" and adj[0]["ts"] == 240, r["reentries"]
    m, ot, cap, held = ch.calls[0]
    assert (m, ot, cap) == (240, "CE", 110.0) and held == {"S_PE", "W_PE", "N_CE"}, ch.calls


def test_tc_tsg2_0056_what_counts_as_held():
    """TC-TSG2-0056: held at a landing = the contracts open then: the wings, a landing earlier in the same
    minute (the CE re-entry C2) and the noon buy; never the banked shorts (closed a minute earlier), so a
    banked short's own contract can be re-sold when it is the dearest left."""
    r, ch = _bank_day(CHAIN_A, _noon(*NOON_PE))
    pe = [c for c in ch.calls if c[1] == "PE"]
    assert len(pe) == 1 and pe[0][0] == 300 and pe[0][3] == {"W_CE", "W_PE", "N_PE", "C2"}, ch.calls
    ce = [c for c in ch.calls if c[1] == "CE"]
    assert ce[0][3] == {"W_CE", "W_PE", "N_PE"}, ch.calls          # the CE re-entry lands first
    r, _ = _bank_day({"CE": {"C2": 100.0}, "PE": {"S_PE": 100.0, "N_PE": 110.0, "P2": 90.0}}, _noon(*NOON_PE))
    assert r["reentries"]["L2#1"]["symbol"] == "S_PE", r["reentries"]


def test_tc_tsg2_0057_noon_stopped_inside_the_landing_minute():
    """TC-TSG2-0057: a noon buy whose resting stop (−40 %: ₹66 on ₹110) fills inside the re-entry minute
    no longer blocks its contract (live closes it on the ~4 s refresh, before the minute's landings), so the
    re-entry may sell it; one still open at that minute's close blocks it."""
    chain = {"CE": {"C2": 100.0}, "PE": {"S_PE": 40.0, "N_PE": {0: 110.0, 300: 64.0}, "P2": 50.0}}
    r, _ = _bank_day(chain, _noon("N_PE", "PE", _flat(110.0, m300=64.0), hl={300: (70.0, 60.0)}))
    assert (r["noon"]["reason"], r["noon"]["xts"]) == ("NOON_SL", 300), r["noon"]
    assert r["reentries"]["L2#1"]["symbol"] == "N_PE", r["reentries"]
    chain["PE"]["N_PE"] = {0: 110.0, 300: 80.0}
    r, _ = _bank_day(chain, _noon("N_PE", "PE", _flat(110.0, m300=80.0), hl={300: (82.0, 78.0)}))
    assert r["noon"]["reason"] == "EOD", r["noon"]
    assert r["reentries"]["L2#1"]["symbol"] == "P2", r["reentries"]


def test_tc_tsg2_0058_tsg_v1_unchanged():
    """TC-TSG2-0058: skip_held off (TSG_V1, and the default): the pick is asked with (minute, type, cap)
    only, as before, and keeps its old choice even on a contract the noon buy holds."""
    r, ch = _bank_day(CHAIN_A, _noon(*NOON_PE), skip_held=False)
    assert all(c[3] is None for c in ch.calls) and len(ch.calls) == 2, ch.calls
    assert r["reentries"]["L2#1"]["symbol"] == "N_PE", r["reentries"]

    def strict(m, ot, cap):                                  # a 3-argument pick still works
        return Chain(CHAIN_A)(m, ot, cap)
    r = simulate_tsg_day(_legs(), MIN, BANKED, 0.0, hedge_map=dict(HEDGES), restrike_fn=strict,
                         noon=_noon(*NOON_PE), **BANK)
    assert r["reentries"]["L2#1"]["symbol"] == "N_PE" and r["bank_reentry_fail"] == 0, r["reentries"]


def test_tc_tsg2_0059_same_pick_as_live():
    """TC-TSG2-0059: live's TsgV2DayCore.pick and the runner take the same contract from the same chain
    with the same legs open: the bank re-entry (PE, cap ₹120) and the adjustment buy (CE, cap ₹110)."""
    from app.engine.tsg.tsg_live_core import L_CLOSED, L_OPEN, L_PENDING
    from app.engine.tsg.tsg_v2_core import TsgV2DayCore, TsgV2Leg

    def core(legs):
        c = TsgV2DayCore()
        for lid, action, ot, sym, st, noon in legs:
            c.legs[lid] = TsgV2Leg(leg_id=lid, action=action, opt_type=ot, symbol=sym, qty=Q,
                                   state=st, entry_price=100.0, noon=noon)
        return c

    # the re-entry minute of 0054: shorts banked, wings + noon open, the CE re-entry just placed
    r, ch = _bank_day(CHAIN_A, _noon(*NOON_PE))
    live = core([("L1", "SELL", "CE", "S_CE", L_CLOSED, False), ("L2", "SELL", "PE", "S_PE", L_CLOSED, False),
                 ("L3", "BUY", "CE", "W_CE", L_OPEN, False), ("L4", "BUY", "PE", "W_PE", L_OPEN, False),
                 ("NOON", "BUY", "PE", "N_PE", L_OPEN, True), ("L1#1", "SELL", "CE", "C2", L_PENDING, False)])
    got = live.pick({"kind": "BANK", "opt_type": "PE", "cap": 120.0}, ch.ladder(300))
    assert got is not None and got[0] == r["reentries"]["L2#1"]["symbol"] == "P2", (got, r["reentries"])
    # the adjustment minute of 0055: L1 + L3 stopped, L2 + L4 + the noon CE open
    chain = {"CE": {"S_CE": 130.0, "N_CE": 105.0, "C2": 95.0, "W_CE": 5.0}, "PE": {"S_PE": 100.0}}
    ch = Chain(chain)
    ivs = {m: {"L1": 0.20 if m >= 180 else 0.10, "L2": 0.10} for m in MIN}
    r = simulate_tsg_day(_legs(), MIN, _marks({180: {"L1": 130.0}}), 0.0,
                         iv_by_minute=ivs, hedge_map=dict(HEDGES), iv_thresholds={"L1": 0.14, "L2": 0.14},
                         restrike_fn=ch, adj_caps={"CE": 110.0, "PE": 0.0}, adj_after_iv=True,
                         noon=_noon("N_CE", "CE", _flat(105.0)), skip_held=True)
    live = core([("L1", "SELL", "CE", "S_CE", L_CLOSED, False), ("L2", "SELL", "PE", "S_PE", L_OPEN, False),
                 ("L3", "BUY", "CE", "W_CE", L_CLOSED, False), ("L4", "BUY", "PE", "W_PE", L_OPEN, False),
                 ("NOON", "BUY", "CE", "N_CE", L_OPEN, True)])
    got = live.pick({"kind": "IV", "opt_type": "CE", "cap": 110.0}, ch.ladder(240))
    adj = [v for v in r["reentries"].values() if v.get("action") == "BUY"]
    assert got is not None and got[0] == adj[0]["symbol"] == "C2", (got, r["reentries"])


# ── the runner end to end: one synthetic day in a temp DB ────────────────────────────────
IST = 5 * 3600 + 30 * 60
DDL = """CREATE TABLE backtest_candles_1m(instrument_token INTEGER,ts INTEGER,underlying TEXT,
tradingsymbol TEXT,instrument_type TEXT,strike REAL,expiry TEXT,open REAL,high REAL,low REAL,
close REAL,volume INTEGER,oi INTEGER);
CREATE INDEX i1 ON backtest_candles_1m(tradingsymbol,ts);
CREATE INDEX i2 ON backtest_candles_1m(underlying,expiry,ts);
CREATE INDEX i3 ON backtest_candles_1m(underlying,instrument_type,ts);"""


def _ds(d):
    from datetime import datetime
    return int((datetime(d.year, d.month, d.day) - datetime(1970, 1, 1)).total_seconds()) - IST


def _pe_a(k):        # PE premiums at entry: 23850 ₹115 (≤ 120), 23800 ₹100, wing 23200 ₹3
    t = {23850: 115, 23800: 100, 23750: 90, 23700: 80, 23650: 70, 23600: 60, 23550: 50, 23500: 40,
         23450: 30, 23400: 20, 23350: 12, 23300: 7, 23250: 4.5, 23200: 3.0, 23150: 2.0, 23100: 1.5,
         23050: 1.0, 23000: 0.8}
    return float(t[k]) if k in t else 130.0 + (k - 23900) / 50 * 20


def _ce_a(k):        # CE premiums at entry: 24100 ₹115, wing 24750 ₹3
    t = {24100: 115, 24150: 100, 24200: 90, 24250: 80, 24300: 70, 24350: 60, 24400: 50, 24450: 40,
         24500: 30, 24550: 20, 24600: 12, 24650: 7, 24700: 4.5, 24750: 3.0, 24800: 2.0, 24850: 1.5,
         24900: 1.0, 24950: 0.8, 25000: 0.6}
    return float(t[k]) if k in t else 130.0 + (24050 - k) / 50 * 20


def build_day(path, d):
    """09:15–15:29. NIFTY 24,000, then 23,900 from 11:00 (−0.42 % by noon: the noon buy is a PE, the
    dearest ≤ ₹120 that the basket does not hold = 23800PE ₹100). From 12:30 the CE short falls ₹115 → 20
    and the PE short rises ₹115 → 125: the basket is up ≥ ₹35,000 → bank; at 12:31 the PE re-entry finds
    23850PE above the cap, 23800PE (the noon buy's) ₹100 and 23750PE ₹90."""
    from app.backtest.engine.expiry_calendar import expected_expiry_for_day
    exp = expected_expiry_for_day(d).isoformat()
    ds = _ds(d)
    conn = sqlite3.connect(path)
    conn.executescript(DDL)
    rows = []
    for m in range(9 * 60 + 15, 15 * 60 + 30):
        ts = ds + m * 60
        sp = 24000.0 if m < 11 * 60 else 23900.0
        rows.append((1, ts, "NIFTY", "NIFTY", "SPOT", None, None, sp, sp, sp, sp, 0, 0))
        late = m >= 12 * 60 + 30
        for k in range(23000, 25001, 50):
            for side in ("CE", "PE"):
                px = _ce_a(k) if side == "CE" else _pe_a(k)
                if late and side == "CE":
                    px = max(0.5, px - 95.0)
                if late and side == "PE" and k >= 23850:
                    px += 10.0
                sym = f"NIFTY{exp.replace('-', '')}{k}{side}"
                rows.append((2, ts, "NIFTY", sym, side, float(k), exp, px, px, px, px, 100, 100))
    conn.executemany("INSERT INTO backtest_candles_1m VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)", rows)
    conn.commit()
    conn.close()
    return exp


def test_tc_tsg2_0060_runner_end_to_end():
    """TC-TSG2-0060: the app's runner on a synthetic day (Edition 2 rules, IV stop off): TSG_V2 re-sells the
    banked PE one strike away (23750PE) from the noon buy's 23800PE; TSG_V1 with the same rules keeps its old
    pick (23800PE). No TSG_V2 re-entry or buy lands on a contract open at that minute."""
    import app.backtest.data.candle_source as cs
    from app.backtest.engine.expiry_calendar import expected_expiry_for_day
    d = date(2026, 1, 21)
    while expected_expiry_for_day(d) == d:                    # a day away from expiry (wings ≤ ₹3.5)
        d += timedelta(days=1)
    td = tempfile.mkdtemp(prefix="tsg_held_")
    dbp = os.path.join(td, "bt.db")
    saved = cs._backtest_db_path
    try:
        exp = build_day(dbp, d).replace("-", "")
        cs._backtest_db_path = lambda: Path(dbp)
        cfg = dict(TSG_V2_BT_DEFAULTS, iv_sl_delta_pts=0, iv_sl_pct=0, min_entry_iv=0, mtm_check="close")
        out = {}
        for sid in ("TSG_V2", "TSG_V1"):
            r = run_tsg_backtest(db_path=dbp, strategy_id=sid, underlying="NIFTY", date_from=d, date_to=d,
                                 config_override=dict(cfg))
            assert not r.get("aborted"), r.get("reason")
            out[sid] = {t.condition: t for t in r["trades"]}
        v2, v1 = out["TSG_V2"], out["TSG_V1"]
        assert {"L1", "L2", "L3", "L4", "L1#1", "L2#1", "NOON"} <= set(v2), sorted(v2)
        assert v2["NOON"].tradingsymbol == f"NIFTY{exp}23800PE" and v2["NOON"].exit_reason == "EOD", v2["NOON"]
        assert v2["L2"].tradingsymbol == f"NIFTY{exp}23850PE" and v2["L2"].exit_reason == "MTM_BANK"
        assert v2["L2#1"].tradingsymbol == f"NIFTY{exp}23750PE", v2["L2#1"].tradingsymbol
        assert v1["L2#1"].tradingsymbol == f"NIFTY{exp}23800PE", v1["L2#1"].tradingsymbol
        for c, t in v2.items():                               # nothing re-struck onto an open contract
            if "#" in c or "ADJ" in c:
                clash = [o for c2, o in v2.items() if c2 != c and o.tradingsymbol == t.tradingsymbol
                         and o.entry_ts < t.entry_ts < (o.exit_ts or 1 << 62)]
                assert not clash, (c, t.tradingsymbol, [o.condition for o in clash])
    finally:
        cs._backtest_db_path = saved
        import shutil
        shutil.rmtree(td, ignore_errors=True)


def test_tc_tsg2_0075_noon_buy_without_the_opening_candle():
    """TC-TSG2-0075: the index history of the day has no 09:15 candle (162 old days, INDEX_HISTORY_20261228): the noon
    buy measures the move from the open of the 09:16 candle. 24,000 to 23,900 (−0.42 %) buys the same put as on a
    whole day; 23,950 to 23,900 (−0.21 %) buys nothing. With the 09:15 candle there, its close counts, not that open."""
    import shutil
    import app.backtest.data.candle_source as cs
    from app.backtest.engine.expiry_calendar import expected_expiry_for_day
    d = date(2026, 1, 21)
    while expected_expiry_for_day(d) == d:
        d += timedelta(days=1)
    first = _ds(d) + (9 * 60 + 15) * 60
    td = tempfile.mkdtemp(prefix="tsg_open_")
    saved = cs._backtest_db_path
    got = {}
    try:
        for name, opening, second_open in (("whole day", True, 24000.0), ("no 09:15", False, 24000.0),
                                           ("no 09:15, small move", False, 23950.0), ("whole day, other open", True, 23950.0)):
            dbp = os.path.join(td, name.replace(" ", "_") + ".db")
            build_day(dbp, d)
            conn = sqlite3.connect(dbp)
            if not opening:
                conn.execute("DELETE FROM backtest_candles_1m WHERE instrument_type='SPOT' AND ts=?", (first,))
            conn.execute("UPDATE backtest_candles_1m SET open=? WHERE instrument_type='SPOT' AND ts=?", (second_open, first + 60))
            conn.commit()
            conn.close()
            cs._backtest_db_path = lambda p=dbp: Path(p)
            r = run_tsg_backtest(db_path=dbp, strategy_id="TSG_V2", underlying="NIFTY", date_from=d, date_to=d,
                                 config_override=dict(TSG_V2_BT_DEFAULTS, iv_sl_delta_pts=0, iv_sl_pct=0, min_entry_iv=0, mtm_check="close"))
            assert not r.get("aborted"), r.get("reason")
            got[name] = next((t.tradingsymbol for t in r["trades"] if t.condition == "NOON"), None)
    finally:
        cs._backtest_db_path = saved
        shutil.rmtree(td, ignore_errors=True)
    want = got["whole day"]
    assert want and want.endswith("23800PE"), got
    assert got == {"whole day": want, "no 09:15": want, "no 09:15, small move": None, "whole day, other open": want}, got


if __name__ == "__main__":
    fails = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print("  PASS ", name)
            except Exception as e:                        # an old runner fails with TypeError (no skip_held)
                fails += 1
                print("  FAIL ", name, type(e).__name__, e)
    print(f"\n{'ALL PASS' if not fails else f'{fails} FAILED'}")
    sys.exit(1 if fails else 0)
