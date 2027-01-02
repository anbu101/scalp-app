#!/usr/bin/env python3
# backend/app/risk/test_one_read_more.py — ── ONE_READ_MORE_20270102 ── (TD-454; DEF-465, DEF-471, DEF-502, DEF-503) TC-ONEREAD-0068…0083
#
# Scalp V3, Scalp V5, Bollinger V1 and V2, Outrider and Harbor: one signal each, from the strategy's own gates to the order or the paper book, with a real settings
# file of which chosen readings fail. A new trade has the user's mode, size, stop, target, session and side, or there is none and that is said. Then the day of Outrider
# and of Breaker, set up while the file cannot be read: their real loops on a clock of their own. Throw-away HOME, no network, no broker, never a real order.
#
#   python3 backend/app/risk/test_one_read_more.py
import importlib
import sqlite3
import sys
import threading
import types
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import app.risk.test_unread_settings as T                                        # noqa: E402  (the file whose readings fail; it sets the throw-away HOME first)
from app.risk.test_unread_settings import BACK, BELL, GONE, PHONE, READ, TELLERS, check, fresh, told      # noqa: E402

PR = importlib.reload(T.PR)                                                      # (the real paper book again: that suite puts a list in its place)
import app.engine.bb_options.bb_trade_manager as BB                              # noqa: E402
import app.engine.brk.brk_engine as BRE                                          # noqa: E402
import app.engine.brk.brk_manager as BRM                                         # noqa: E402
import app.engine.ha_options.ha_tick_engine as HTE                               # noqa: E402
import app.engine.ha_options.ha_trade_manager as HTM                             # noqa: E402
import app.engine.orb.orb_engine as ORE                                          # noqa: E402
import app.engine.orb.orb_manager as ORM                                         # noqa: E402
import app.engine.scalp_v3.scalp_v3_manager as V3                                # noqa: E402
import app.engine.scalpv5.scalpv5_manager as V5                                  # noqa: E402

NS = types.SimpleNamespace
GOT, USED, AUDIT = [], [], []                                                    # what was ordered or booked; the day's trades that were used up; the log
NOON = datetime(2027, 1, 4, 14, 0)                                               # inside the user's session, outside the built-in one of Harbor


class At(datetime):
    @classmethod
    def now(cls, tz=None):
        return NOON


class Exec:
    """Takes the order; it is not filled (what comes after the order is not the matter here)."""
    resolve_symbol = lambda self, s: s                                           # noqa: E731
    resolve_ltp = lambda self, s: 100.0                                          # noqa: E731
    place_market_sell = get_order_fill = get_open_positions_or_none = lambda self, *a, **k: None

    def place_buy(self, symbol, token, qty):
        GOT.append(("LIVE", qty))
        return "o1", 120.0, qty


SESSION = {"primary": {"start": "13:30", "end": "14:30"}}
inside = lambda now, start, end: (start, end) == ("13:30", "14:30")              # noqa: E731  (only the user's own session is open now)
for M in (V3, V5, PR, HTE):
    M.load_global_config = lambda: {"trade_on": True}
for M in (V3, V5):
    M.is_within_session, M.notify_trade_entry = inside, lambda d: None
BB.datetime = HTE.datetime = At
BB.evaluate_strategy_risk = HTM.evaluate_strategy_risk = lambda *a, **k: None    # (its own reading of the file is DEF-470)
BB.record_alert = HTM.record_alert = ORM.record_alert = BRE.record_alert = lambda *a, **k: AUDIT.append(("ALERT", a, k))
BB.write_audit_log = AUDIT.append
V3.get_open_v3_trade = V5.get_open_v5_trade = lambda: None
V5.is_v5_day_blocked = lambda: False
V3.insert_v3_trade = lambda **k: GOT.append(("PAPER" if k["paper"] else "row", k["hedge_qty"], k["hedge_sl"]))
V5.insert_v5_trade = lambda **k: GOT.append(("PAPER" if k["paper"] else "row", k["qty"], k["sl_price"], k["tp_price"]))
PR.has_open_paper_trade_by_side = lambda **k: False
PR.insert_paper_trade = lambda **k: GOT.append(("PAPER", k["qty"], round(k["sl_price"], 2), round(k["tp_price"], 2)))
ORM.insert_paper_trade = lambda **k: GOT.append(("PAPER" if k["trade_mode"] == "PAPER" else "row", k["qty"], k["symbol"]))
ORM.OrbManager._notify = lambda self, *a: None


def scalp_v3():
    m = V3.ScalpV3Manager.__new__(V3.ScalpV3Manager)
    m.executor, m._entry_lock, m._reserved, m._confirm_fill_worker = Exec(), threading.Lock(), False, lambda *a: None
    m.open_hedge_trade(signal_symbol="NCE", signal_token=1, signal_side="CE", signal_entry_price=150.0, signal_sl=160.0, signal_tp=130.0, signal_candle_ts=1,
                       hedge_symbol="NPE", hedge_token=2, hedge_side="PE")
    assert not m._reserved


def scalp_v5():
    m = V5.ScalpV5Manager.__new__(V5.ScalpV5Manager)
    m.executor, m._entry_lock, m._reserved, m._confirm_fill_worker = Exec(), threading.Lock(), False, lambda *a: None
    m.open_trade(symbol="NCE", token=1, side="CE", entry_price=100.0, sl_price=84.0, tp_price=None, entry_candle_ts=1)      # (the candle's reading had failed: built-in stop)
    assert not m._reserved


class Sig:
    confirm_entry = lambda self, side: USED.append(side)                         # noqa: E731
    notify_exit = lambda self, side: None                                        # noqa: E731
    can_enter = lambda self, side: (True, "")                                    # noqa: E731


def bollinger(sid, action="ENTER_CE"):
    m = BB.BBTradeManager(sid, "LIVE", Exec(), "FUT", 30, 10, 25.0, 100.0, 305, 5, {})
    m.selector = NS(select=lambda **k: ("BCE", 100.0) if k["max_premium_override"] == 222 else ("WRONG", 300.0))
    BB.LTPStore.update("FUT", 52000.0)
    state = NS(in_trade=False)
    m.attach_state_managers(state, state, Sig())
    m._resolve_fill = lambda **k: ("DEAD", 0.0)
    m._exit = lambda side, effective_mode: GOT.append(("EXIT", side, effective_mode))
    m.handle_signal(NS(action=action, reason="", rejection_reason=None))
    PHONE.clear()                                                                # (its own message: the order was not filled)


def harbor():
    e = HTE.HAOptionsTickEngine.__new__(HTE.HAOptionsTickEngine)
    e._arb_state_lock, e._active_trade_lock, e._active_trade_symbols, e._arb_timer, e._signal_engine = threading.Lock(), threading.Lock(), set(), None, Sig()
    e._pending_arb = {"bucket_ts": 1, "candidates": [{"symbol": "NCE", "side": "CE", "entry_ltp": 100.0, "sl": 90.0, "condition": ""}]}
    m = e._trade_manager = HTM.HATradeManager.__new__(HTM.HATradeManager)
    m.strategy_id, m._startup_mode, m._last_effective_mode = "HA_V1", "LIVE", None
    m._rr_fallback, m._lot_fallback, m._lot_size_fallback = 2.8, 1, 65
    m.clear_pending = lambda: None
    m._enter_live = lambda symbol, side, entry, sl, tp, qty: bool(GOT.append(("LIVE", qty, sl, tp))) or True
    e._resolve_arbitration(1)


def outrider():
    m = ORM.OrbManager(Exec())
    m._allow_degraded = True
    m.day = NS(on_entry_abandoned=lambda: AUDIT.append("abandoned"), on_entry_fill=lambda **k: NS(sl_spot=25000.0, tp_prem=180.0))
    e = ORE.OrbEngine(m, None)
    e._chain_meta = {s: {"instrument_type": "CE", "token": 1} for s in ("N170CE", "N120CE")}
    e._chain_snapshot = lambda: {"N170CE": 170.0, "N120CE": 120.0}               # (the built-in band, 150 to 200, would take the first)
    e._on_signal("CE", 1, 25100.0)
    assert m.pos is not None or "abandoned" in AUDIT


SCALP = dict(session=SESSION, trade_side_mode="CE")
WAYS = {                                                                         # the user's settings; what a LIVE signal and a PAPER one must do; seconds it may wait
    "SCALP_V3": (scalp_v3, dict(SCALP, quantity={"lots": 2, "lot_size": 65}, hedge_sl_points=12), [("LIVE", 130), ("row", 130, 88.0)], [("PAPER", 130, 88.0)]),
    "SCALP_V5": (scalp_v5, dict(SCALP, quantity={"lots": 2, "lot_size": 65}, sl_points=10, tp_points=30), [("LIVE", 130), ("row", 130, 90.0, 130.0)], [("PAPER", 130, 90.0, 130.0)]),
    "BB_V1": (lambda: bollinger("BB_V1"), dict(lots=2, ce_lots=2, sl_pct=12, tp_pct=34, max_premium=222, session_start="13:30"), [("LIVE", 60)], [("PAPER", 60, 88.0, 134.0)]),
    "BB_V2": (lambda: bollinger("BB_V2"), dict(ce_lots=2, pe_lots=3, sl_pct=12, tp_pct=34, max_premium=222, session_start="13:30"), [("LIVE", 60)], [("PAPER", 60, 88.0, 134.0)]),
    "HA_V1": (harbor, dict(SCALP, quantity={"lots": 2, "lot_size": 65}, risk_reward_ratio=3, target_override={"enabled": True, "points": 17}), [("LIVE", 130, 90.0, 117.0)], [("PAPER", 130, 90.0, 117.0)]),
    "ORB_V1": (outrider, dict(lots=2, lot_size=65, premium_min=100, premium_max=130), [("LIVE", 130), ("row", 130, "N120CE")], [("PAPER", 130, "N120CE")]),
}
NAMES = {"SCALP_V3": "Scalp V3", "SCALP_V5": "Scalp V5", "BB_V1": "Bollinger V1", "BB_V2": "Bollinger V2", "HA_V1": "Harbor", "ORB_V1": "Outrider"}


def signal(sid, mode, bad=lambda n: False, **more):
    for x in (GOT, USED, AUDIT):
        x.clear()
    fresh(sid, mode, bad, **{**WAYS[sid][1], **more})
    WAYS[sid][0]()
    return list(GOT), READ.n


def signals(tc):
    for sid, (_, cfg, live, paper) in WAYS.items():
        name, longest = NAMES[sid], 3.01 if sid == "ORB_V1" else .61
        got, n = signal(sid, "LIVE")
        check(tc(0), f"{name}, LIVE, 2 lots: a real order with the user's size, stop and target, in the user's session, from ONE reading of the file", got == live and n == 1 and not TELLERS, (got, n))
        wrong = []
        for k in range(1, 7):
            for many in (1, 2, 50):
                got, _ = signal(sid, "LIVE", lambda i: k <= i < k + many)
                waited, none = sum(T.WAITED), k == 1 and many == 50
                if got != ([] if none else live) or (none and USED) or waited > longest or told() != (([(BACK, "live")], 1) if none else ([], 0)):
                    wrong.append((k, many, got, list(USED), waited, list(BELL)))
        check(tc(1), f"{name}, LIVE: whichever reading fails: made again at once, and the real order is the user's. The file stays away: no order, no paper trade, none of the day's trades used up, and it is said on the bell and "
              "the phone", not wrong, wrong[:3])
        got, n = signal(sid, "PAPER")
        ok = got == paper and n == 1
        bad, _ = signal(sid, "PAPER", lambda i: True)
        check(tc(2), f"{name}, PAPER: booked with the user's size. The file cannot be read: nothing is booked, one line in the bell, nothing on the phone", ok and bad == [] and told() == ([(BACK, "paper")], 0), (got, bad, BELL, PHONE))
        for bad in (lambda i: False, lambda i: True):
            got, _ = signal(sid, "OFF", bad)
            check(tc(3), f"{name}, OFF{', and the file cannot be read' if bad(1) else ''}: no trade, and nothing is said", got == [] and told() == ([], 0), (got, BELL))
        both, odd = signal(sid, "PAPER_LIVE")[0], signal(sid, "BOTH")[0]
        check(tc(4), f"{name}: set to Paper and Live it is a real order; a word the app does not write itself is a paper trade, never a real order", both == live and odd == paper, (both, odd))
    for sid in ("SCALP_V3", "SCALP_V5", "HA_V1"):
        got, _ = signal(sid, "LIVE", trade_side_mode="PE")
        check("TC-ONEREAD-0073", f"{NAMES[sid]}: calls are switched off; the signal has come through on a failed reading earlier on the way: no order", got == [] and not TELLERS, got)
        got, _ = signal(sid, "LIVE", session={"primary": {"start": "09:30", "end": "11:00"}})
        check("TC-ONEREAD-0073", f"{NAMES[sid]}: outside the user's session: no order", got == [] and not TELLERS, got)
    for sid in ("BB_V1", "BB_V2"):
        fresh(sid, "LIVE", lambda i: True, **WAYS[sid][1])
        GOT.clear()
        bollinger(sid, "EXIT_CE")
        check("TC-ONEREAD-0074", f"{NAMES[sid]}: the signal to sell goes on at once when the file cannot be read, and nothing waits or is said", GOT == [("EXIT", "CE", "PAPER")] and not T.WAITED and not TELLERS, (GOT, T.WAITED))


def paper_book():
    fresh("SCALP_V1", "PAPER", quantity={"lots": 2, "lot_size": 65})
    book = lambda: PR.PaperTradeRecorder.record_entry(strategy_id="SCALP_V1", symbol="NCE", token=1, entry_price=100.0, sl_price=110.0, tp_price=80.0, candle_ts=1, trade_direction="SHORT")      # noqa: E731
    wrong = []
    for many in (0, 1, 2, 50):
        GOT.clear()
        fresh("SCALP_V1", "PAPER", lambda i: i <= many, quantity={"lots": 2, "lot_size": 65})
        pid, got = book(), list(GOT)
        if (got, bool(pid)) != (([], False) if many == 50 else ([("PAPER", 130, 110.0, 80.0)], True)) or told() != (([(BACK, "paper")], 0) if many == 50 else ([], 0)):
            wrong.append((many, got, pid, list(BELL)))
    check("TC-ONEREAD-0075", "Scalp V1 on PAPER: the paper book reads the lots itself. That reading fails: made again; the file stays away: nothing is booked, and that is said. Never the built-in 10 lots", not wrong, wrong)


# ───────────────────────────── the day of Outrider and of Breaker ─────────────────────────────
class Clock:
    """The loop's own time: it sleeps, and the clock goes on."""

    def __init__(self, start, tz):
        self.t, self.tz = datetime(2027, 1, 4, *start, tzinfo=tz), tz
        self.at, self.eng = {}, None

    def sleep(self, s):
        self.t += timedelta(seconds=s)
        self.step()

    def step(self):
        for when in [w for w in self.at if self.t >= w]:
            self.at.pop(when)()
        if self.t >= self.end:
            self.eng._running = False

    time = lambda self: self.t.timestamp()                                       # noqa: E731
    now = lambda self: self.t                                                    # noqa: E731

    def run(self, until, *events):
        self.end = self.t.replace(hour=until[0], minute=until[1], second=0)
        self.at = {self.t.replace(hour=h, minute=m, second=s): fn for (h, m, s), fn in events}
        self.eng._running = True
        self.eng._loop()


class Yesterday:
    """The day of yesterday, still there: it must get no price of today."""

    def process(self, bar):
        AUDIT.append("yesterday got a price of today")
        return [("SIGNAL", "CE", bar.ts)]
    on_entry_abandoned = lambda self: None                                       # noqa: E731
    position = refused = None
    guard = NS(frozen=False)


def orb_world(start, **cfg):
    for x in (GOT, AUDIT):
        x.clear()
    fresh("ORB_V1", "LIVE", lots=2, lot_size=65, **cfg)
    m = ORM.OrbManager(Exec())
    m._allow_degraded, m.day = True, Yesterday()
    e, c = ORE.OrbEngine(m, None), Clock(start, ORE.IST)
    c.eng, ORE.time, ORE.now_ist = e, c, c.now
    e._day_key = "2027-01-01"
    e._spot_ltp = lambda: 25100.0
    bars = lambda a, b: [{"date": a + timedelta(minutes=i), "open": 25000.0, "high": 25010.0, "low": 24990.0, "close": 25000.0} for i in range(int((b - a).total_seconds() // 60) + 1)]      # noqa: E731
    e._kite = lambda: NS(historical_data=lambda tok, a, b, tf: bars(a, b))
    return m, e, c


def readable(ok):
    return lambda: setattr(READ, "bad", lambda n: not ok)


def outrider_day():
    beats = []
    ORE.beat = lambda sid, prices_ok=True: beats.append(prices_ok)
    m, e, c = orb_world((9, 15, 0), orb_minutes=30)
    readable(False)()
    c.run((9, 17))
    check("TC-ONEREAD-0076", "Outrider: at 09:15 the file cannot be read: the day is not set up (it would be one with the built-in opening range), yesterday's day gets no price of today, the loop is seen to work, and it is handed over "
          "to be said", isinstance(m.day, Yesterday) and "yesterday got a price of today" not in AUDIT and len(TELLERS) == 1 and len(beats) > 10 and set(beats) == {None}, (m.day, AUDIT[:3], len(TELLERS), beats[:3]))
    c.run((9, 50), ((9, 17, 30), readable(True)))
    check("TC-ONEREAD-0077", "…it can be read from 09:17:30 on: the day is set up with the user's 30 minutes, the minutes that were missed are fetched, and the range of 09:15 to 09:44 is whole", m.day.cfg["orb_minutes"] == 30
          and m.day.orb_high == 25100.0 and m.day.orb_low == 24990.0 and not m.day.refused and not e._replay_pending, (m.day.cfg["orb_minutes"], m.day.orb_high, m.day.orb_low, m.day.refused))
    m, e, c = orb_world((9, 15, 0), orb_minutes=30)
    c.run((9, 16))
    check("TC-ONEREAD-0077", "…the file can be read: set up at once, as before", m.day.cfg["orb_minutes"] == 30 and not e._replay_pending and not TELLERS, m.day)

    m, e, c = orb_world((9, 15, 0), orb_minutes=30)
    readable(False)()
    c.run((9, 50), ((9, 15, 40), readable(True)))
    check("TC-ONEREAD-0077", "…it can be read from 09:15:40 on, still in the first minute: that minute is fetched whole too (its low is 24990; the app itself saw 25100 only)", (m.day.orb_high, m.day.orb_low) == (25100.0, 24990.0)
          and not m.day.refused, (m.day.orb_high, m.day.orb_low, m.day.refused))

    # started again at 10:30 with a trade open
    m, e, c = orb_world((10, 30, 0), orb_minutes=30)
    m.pos = ORM.OrbPositionRow(row_id="1", symbol="N120CE", token=1, side="CE", entry_px=120.0, qty=130, lots=2, mode="PAPER", sl_spot=24900.0, tp_prem=180.0, entry_ts=int(c.time()) - 600, entry_oid=None)
    e._quote_many = lambda syms: {s: 185.0 if c.t.minute >= 33 else 125.0 for s in syms}      # at its target from 10:33 on
    signals_, closed = [], []
    ORM.close_paper_trade = lambda **k: closed.append((c.t.minute, k.get("exit_reason")))
    e._chain_snapshot = lambda: signals_.append(1) or {}
    readable(False)()
    c.run((10, 30 + 2))
    check("TC-ONEREAD-0078", "Outrider is started again with a trade open, and the file cannot be read: after ten seconds the day is set up to sell it, with the stop and the target it was bought with", e._sell_only and m.day.position is not None
          and (m.day.position.sl_spot, m.day.position.tp_prem) == (24900.0, 180.0), (e._sell_only, m.day))
    e._on_signal("CE", 1, 25100.0)
    check("TC-ONEREAD-0078", "…a signal in that time buys nothing", not GOT and not signals_, GOT)
    c.run((10, 36))
    check("TC-ONEREAD-0079", "…it is sold at its target at 10:34. The file still cannot be read: the day waits", len(closed) == 1 and m.pos is None and e._unset, (closed, m.pos, e._unset))
    readable(True)()
    c.run((10, 40))
    check("TC-ONEREAD-0079", "…it can be read: the day is set up anew with the user's settings, and new trades go on", m.day.cfg["orb_minutes"] == 30 and not e._sell_only and not e._unset and not m.day.refused, (m.day, e._sell_only))

    for text in ("[]", "null", '"x"'):
        m, e, c = orb_world((10, 30, 0), orb_minutes=30)
        m.pos = ORM.OrbPositionRow(row_id="1", symbol="N120CE", token=1, side="CE", entry_px=120.0, qty=130, lots=2, mode="PAPER", sl_spot=24900.0, tp_prem=180.0, entry_ts=int(c.time()) - 600, entry_oid=None)
        e._quote_many = lambda syms: {s: 125.0 for s in syms}
        (T.SL.STRATEGY_DIR / "ORB_V1.json").write_text(text)
        c.run((10, 32))
        check("TC-ONEREAD-0078", f"…the same when {text} is all that stands in the file", e._sell_only and m.day is not None and m.day.position is not None and m.day.position.sl_spot == 24900.0, (e._sell_only, m.day))


COLS = "paper_trade_id symbol token side trade_mode entry_price sl_price tp_price qty lots group_id trade_class state exit_price candle_ts strategy_name"
BRM.on_book = lambda conn, sql: sql


def brk_world(start, *rows, **cfg):
    for x in (GOT, AUDIT):
        x.clear()
    fresh("BRK_V1", "LIVE", quantity={"lots": 2, "lot_size": 65}, **{**dict(select_time="09:40", entry_first="09:45", entry_last="09:50", s2_enabled=False, select_below=130, break_above=130), **cfg})
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute(f"CREATE TABLE paper_trades ({COLS.replace(' ', ', ')})")
    for r in rows:
        conn.execute(f"INSERT INTO paper_trades VALUES ({','.join('?' * len(COLS.split()))})", r)
    BRM.get_conn = lambda: conn
    BRM.datetime = type("Now", (datetime,), {"now": classmethod(lambda cls, tz=None: c.t)})
    m = BRM.BrkManager(Exec())
    m._alert = lambda code, msg, severity="warning": AUDIT.append((code, msg))
    e, c = BRE.BrkEngine(m, None), Clock(start, BRE.IST)
    c.eng, BRE.time, BRE.now_ist = e, c, c.now
    e._alert = lambda code, msg, severity="warning": AUDIT.append((code, msg))
    px = {"N170CE": 170.0, "N120CE": 120.0}
    seen = []
    e._chain = lambda: seen.append((c.t.hour, c.t.minute)) or ("x", [{"instrument_type": "CE", "tradingsymbol": s, "instrument_token": 1} for s in px], px)
    e._quote_many = lambda syms: {s: 131.0 if s == "N120CE" and (c.t.hour, c.t.minute) >= (9, 44) else px.get(s, 100.0) for s in syms}
    m.open_trade = lambda **k: GOT.append((c.t.hour, c.t.minute, k["symbol"])) or True
    return m, e, c, seen


def breaker_day():
    beats = []
    BRE.beat = lambda sid, ok=True: beats.append(ok)
    m, e, c, seen = brk_world((9, 20, 0))
    c.run((9, 55))
    want = list(GOT)
    check("TC-ONEREAD-0080", "Breaker: the user's day chooses its option at 09:40 below 130 rupees, and buys it when it breaks out", seen == [(9, 40)] and want and want[0][2] == "N120CE", (seen, want, AUDIT))
    m, e, c, seen = brk_world((9, 20, 0))
    e._day, e.core = "2027-01-01", BRE.BrkCore({**T.SL.DEFAULT_STRATEGY_CONFIGS["BRK_V1"]})        # (yesterday's)
    readable(False)()
    c.run((9, 55), ((9, 35, 0), readable(True)))
    check("TC-ONEREAD-0080", "…the file cannot be read before 09:35: the day is not set up until then, so nothing is chosen at 09:25, the built-in time; at 09:35 it is the user's day, and it buys the same as without the fault",
          seen == [(9, 40)] and GOT == want and len(TELLERS) == 1 and None in beats, (seen, GOT, want, AUDIT))
    m, e, c, seen = brk_world((9, 20, 0))
    readable(False)()
    c.run((9, 55))
    check("TC-ONEREAD-0081", "…it cannot be read all morning: no option is chosen and nothing is bought; said after a minute and when it is over", not seen and not GOT and e.core is None and told(3600) == ([(GONE, "live"), (BACK, "live")], 2), (seen, GOT, BELL))

    today = int(datetime(2027, 1, 4, 9, 30, tzinfo=BRE.IST).timestamp())
    row = ("r1", "N120CE", 1, "CE", "PAPER", 131.0, 115.0, 160.0, 130, 2, "BRK", "", "OPEN", None, today, "BRK_V1")
    closes = []

    def close(reason, ltp=None):
        closes.append((c.t.minute, reason))
        BRM.get_conn().execute("UPDATE paper_trades SET state = 'CLOSED', exit_price = 114.0")
        m.pos = None
        return True
    s2 = dict(s2_enabled=True, s2_select_time="10:25", s2_entry_first="10:30", s2_entry_last="10:35", s2_only_if_loss=True)
    m, e, c, seen = brk_world((10, 0, 0), row, **s2)
    m.close_trade = close
    e._quote_many = lambda syms: {s: 114.0 if c.t.minute >= 5 and s == "N120CE" and c.t.minute < 20 else 131.0 for s in syms}
    readable(False)()
    c.run((10, 3))
    check("TC-ONEREAD-0082", "Breaker is started again at 10:00 with a trade open, and the file cannot be read: after ten seconds the day is set up to sell it, no session of it buys, and the trade is not taken for two", e._sell_only and m.pos is not None
          and all(s.done for s in (e.core.s1, e.core.s2) if s) and not [a for a in AUDIT if a[0] == "RESUME_DOUBLE"], (e._sell_only, m.pos, AUDIT))
    c.run((10, 40), ((10, 10, 0), readable(True)))
    check("TC-ONEREAD-0083", "…it is sold at its stop at 10:05. The file can be read from 10:10 on: the day is set up anew, it knows the loss of the morning, and the second session chooses at 10:25, the user's time", closes == [(5, "SL")]
          and not e._sell_only and seen == [(10, 25)] and m.day_results.get("BRK", 0) < 0 and GOT, (closes, e._sell_only, seen, m.day_results, GOT, AUDIT))

    def no_book(**k):
        raise sqlite3.OperationalError("unable to open database file")
    told_, was = [], BRM.close_paper_trade
    BRM.close_paper_trade = no_book
    m, e, c, seen = brk_world((10, 0, 0), row, **s2)
    m._notify = lambda fn, d: told_.append((c.t.minute, fn, d["exit_price"]))
    e._quote_many = lambda syms: {s: 114.0 if c.t.minute >= 5 and s == "N120CE" and c.t.minute < 20 else 131.0 for s in syms}
    readable(False)()
    c.run((10, 40), ((10, 10, 0), readable(True)))
    BRM.close_paper_trade = was
    check("TC-ONEREAD-0083", "…the same, and its row cannot be closed in the trade book: it is sold and said once, it does not come back as an open trade, and its loss still counts for the second session", len(told_) == 1 and told_[0][:2] == (5, "notify_sl_exit")
          and m.pos is None and seen == [(10, 25)] and m.day_results.get("BRK", 0) < 0 and GOT, (told_[:3], len(told_), m.pos, seen, m.day_results, GOT))


def main():
    print("A new trade goes by one reading")
    signals(lambda i: f"TC-ONEREAD-{68 + i:04d}")
    paper_book()
    print("The day is set up while the file cannot be read")
    outrider_day()
    breaker_day()
    print("FAILED: " + ", ".join(T.FAILS) if T.FAILS else "ALL PASSED")
    return 1 if T.FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
