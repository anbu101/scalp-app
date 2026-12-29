#!/usr/bin/env python3
# backend/app/engine/bb_v3/test_beacon_orders_chain.py — ── BB3_LIVE_20261229 ── (TD-409) TC-BB3-0110…0128
#
# Beacon's real orders through the app's own code, end to end: BeaconEngine -> BeaconManager (Sphinx's order handling) -> StrategyExecutor ->
# ExecutionRouter -> ZerodhaOrderExecutor -> relay (its HTTP is a stand-in) -> a stand-in for Zerodha with orders, fills and positions. The market is
# the made-up BankNifty one of test_beacon_engine.py, the account that of Sphinx's test_sphinx_orders_chain.py, which tests the order handling itself
# case by case. Here: that Beacon's engine and names go with it. What must hold in the end is what the ACCOUNT holds.
# Throw-away HOME, no network, no broker.
#
#   python3 backend/app/engine/bb_v3/test_beacon_orders_chain.py
import shutil
import sys
import threading
import types
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

import app.engine.snx_v1.test_sphinx_orders_chain as C                           # noqa: E402  (its account and relay; imported first: the next line puts Beacon's book in place)
import app.engine.bb_v3.test_beacon_engine as T                                  # noqa: E402
from app.engine.bb_v3.test_beacon_engine import ALERTS, BOOK, BY_DATE, CLOCK, DAYS, FLAT, SYM, TOK, at, build, check, core, date_of, minute, mm, rows, run, wipe  # noqa: E402
import app.engine.snx_v1.sphinx_manager as SMG                                 # noqa: E402
import app.engine.bb_v3.beacon_live as LV                                        # noqa: E402
import app.engine.bb_v3.beacon_runtime as RT                                     # noqa: E402
import app.execution.strategy_executor as SE                                     # noqa: E402
from app.execution import broker_truth as BT, kill_check as KC, kill_switch as KS, order_notes as ON  # noqa: E402

ZE, HOW, EVENTS, CUR, MG = C.ZE, C.HOW, C.EVENTS, C.CUR, T.MG
L = dict(FLAT, trade_execution_mode="LIVE")
A = DAYS[16]
FRI = next(x for x in DAYS if x.weekday() == 4 and x >= A)
MON = DAYS[DAYS.index(FRI) + 1]
_e = BY_DATE[A]["expiry"]
_k = min((K for (e, K, s) in SYM if s == "CE" and e == _e), key=lambda K: abs(K - BY_DATE[A]["spot"][160][3]))
CALL, PUT = SYM[(_e, _k, "CE")], SYM[(_e, _k, "PE")]
C.CLOCK, C.SYM = CLOCK, PUT                                                       # (K.account() without a name: the put)
MG.record_alert = lambda code, msg, **k: ALERTS.append((code, msg, k.get("severity"), k.get("mode"), k.get("strategy_id")))
NOTES = {w: MG.SphinxManager._note_file.__func__(T.MG.BeaconManager, w) for w in ("buy", "sale", "kill")}
KS._mode = lambda sid: CUR["m"].mode() if sid == "BB_V3" else "PAPER"
ON._wall = CLOCK


STILL = [False]                                                                  # the buys of these cases have no signal of BankNifty behind them, so its SuperTrend shall not sell them
_now = LV.LiveDay._sell_now
LV.LiveDay._sell_now = lambda self, m, h, day: (lambda why: None if STILL[0] and why == "lane" else why)(_now(self, m, h, day))


class Account(C.Zerodha):
    """The same account; BankNifty options are on NFO, and the last price is the market's."""

    def positions(self):
        out = super().positions()
        for p in out["net"]:
            p["exchange"] = "NFO"
        return out

    def ltp(self, k):
        return {k: {"last_price": CUR["fk"].quote([k])[k]["last_price"]}}


def chain(day=A, t0="11:58", t1="12:00", keep=False, still=True, **cfg):
    """A fresh app on this account (keep: the account, the book and the app's own notes of before: a restart). still: the option's price stands at 100."""
    if not keep:
        wipe()
        BT.reset_app_orders()
        CUR.update(z=Account(), sent=[], gtt=[])
        HOW.clear()
        EVENTS.clear()
        for f in NOTES.values():
            f.unlink(missing_ok=True)
    STILL[0] = still
    ON._reset_for_tests()
    ALERTS.clear()
    K = CUR["z"]
    ZE._load_relay_config = lambda: {"relays": [{"url": f"http://{r}", "host": r, "secret": "s", "is_primary": r == "relay-1"} for r in ("relay-1", "relay-2")]}
    ze = ZE.ZerodhaOrderExecutor(types.SimpleNamespace(is_trade_ready=lambda: True, refresh=lambda: None, get_trade_kite=lambda: K, get_data_kite=lambda: K))
    ze._ensure_trading_enabled, ze._get_lot_size, ze.EXIT_TICK_FRESH_S = lambda: None, lambda kite, symbol, qty: 30, 1e18
    ex = SE.StrategyExecutor("BB_V3", build=lambda b: C.ExecutionRouter(ze), resolve=lambda: "ZERODHA", is_open=lambda: 0, pin_path=T.TMP / "pin.json")
    m, e, fk = build(dict(L, **cfg))
    m.executor, m.sleep = ex, lambda s: setattr(CLOCK, "t", CLOCK.t + s)
    if still:
        fk.old = {x: (100.0, 5, 100.0) for x in (CALL, PUT)}
    SE._is_live = lambda sid: m.mode() == "LIVE"
    CUR.update(m=m, e=e, fk=fk)
    CLOCK.t = at(day, t0)
    if t1:
        run(e, day, day, t0, t1)
    for x in (CALL, PUT):
        C.LTPStore.update(x, 100.0)

    def buy(leg="put"):
        side = "PE" if leg == "put" else "CE"
        sym, sig = (PUT if side == "PE" else CALL), (int(CLOCK.t) // 60 - 1) * 60
        px = m.open_trade(symbol=sym, token=TOK[sym], side=side, leg=leg, ltp=100.0, sig_ts=sig, stop_frac={"call": .15, "put": .10}.get(leg), lot=30)
        if px is not None:
            e.live.bought(leg, side, e._m(sig), px, e._m(int(CLOCK.t)))
        return px
    return K, m, e, buy


def goes_on(s, px=None, step=1):
    """The app runs `s` seconds; px: the option's price from now on."""
    e = CUR["e"]
    if px is not None:
        for x in (CALL, PUT):
            CUR["fk"].old[x] = (px, 5, px)
            C.LTPStore.update(x, px)
            CUR["z"].market(x, px)                                               # ── SNX_BROKER_STOP_20261229 ──
    end = CLOCK.t + s
    while CLOCK.t < end:
        t = CLOCK.t
        C.happens(t)
        e.tick(t)
        CLOCK.t = max(CLOCK.t, t + step)


def waits(s):
    end = CLOCK.t + s
    while CLOCK.t < end:
        t = CLOCK.t + min(1.0, end - CLOCK.t)
        if int(t) != int(CLOCK.t):
            C.happens(t)
            C.WHO[0] = 2
            CUR["e"].tick(int(t))
            C.WHO[0] = 1
        CLOCK.t = max(CLOCK.t, t)


def kill():
    """The real KILL on this app."""
    m, e, ex = CUR["m"], CUR["e"], CUR["m"].executor
    live = lambda: [r for r in rows() if r["trade_mode"] == "LIVE" and r["state"] == "OPEN"]                          # noqa: E731
    ON.threading = types.SimpleNamespace(get_ident=lambda: C.WHO[0], RLock=threading.RLock)
    KC._clock = ON._clock = KS._clock = lambda: CLOCK.t
    KC._sleep = KS._sleep = waits
    KC._ex, KC._own_lots = lambda sid: ex._router(ex.broker), lambda: {}
    KC._legs = lambda *sids: [(r["symbol"], "BB_V3", r["qty"]) for r in live()] if "BB_V3" in sids or not sids else []
    KS._flip_to_paper = lambda sid: m.state_cfg["cfg"].update(trade_execution_mode="PAPER") or True
    KS._book_left, KS._spawn, KS._notify_critical = lambda sid: len(live()), lambda fn: None, C.PHONE.append
    KS.record_alert = lambda code, msg, **k: ALERTS.append((code, msg, k.get("severity"), k.get("mode"), "BB_V3"))
    KS.write_audit_log = lambda s: None
    RT._MANAGER, RT._ENGINE = m, e
    KS.register_adapter("BB_V3", m.kill_adapter)
    KC._SEEN.clear()
    return KS.kill("BB_V3")


codes = lambda: [a[0] for a in ALERTS]                                           # noqa: E731
sent = lambda: [(s, n) for _, s, n in CUR["sent"]]                               # noqa: E731
closed = lambda: [(r["qty"], r["state"], r["exit_reason"]) for r in rows() if r["trade_mode"] == "LIVE"]                # noqa: E731
clock = lambda ts: f"{minute(ts) // 60 + 9 + (minute(ts) % 60 + 15) // 60:02d}:{(minute(ts) + 15) % 60:02d}"             # noqa: E731


def state():
    m, K = CUR["m"], CUR["z"]
    return {"sent": CUR["sent"], "account": K.account(), "pos": m.pos and (m.pos.symbol, m.pos.qty, m.pos.sold_units, m.pos.leaving), "late": m.late and m.late.get("order"),
            "rows": closed(), "alerts": [a[:2] for a in ALERTS][-6:]}


def main():
    ZE.requests = types.SimpleNamespace(post=C.relay, delete=C.relay_delete, exceptions=ZE.requests.exceptions)
    ZE.time = types.SimpleNamespace(sleep=lambda s: setattr(CLOCK, "t", CLOCK.t + s), time=ZE.time.time, monotonic=ZE.time.monotonic)
    ZE.write_audit_log = lambda s: None
    seen = []                                                                    # every text the bell got, for the last case

    print("whole days")
    # the same days on PAPER and with real orders; every real order fills at once
    said = []
    for mode in ("PAPER", "LIVE"):
        K, m, e, _ = chain(t1=None, still=False, trade_execution_mode=mode)
        fk, tick = CUR["fk"], e.tick

        def live_tick(t, tick=tick, m=m, fk=fk):
            if m.pos is not None:
                p = fk.price(m.pos.symbol, t)
                if p:
                    C.LTPStore.update(m.pos.symbol, p)
            tick(t)
        e.tick = live_tick
        run(e, A, DAYS[-1])
        said.append([(r["symbol"], r["trade_class"], date_of(r["entry_time"]), minute(r["entry_time"]), date_of(r["exit_time"] or 0), minute(r["exit_time"] or 0), r["exit_reason"], r["qty"], r["lots"])
                     for r in rows()])
        seen += [a[1] for a in ALERTS]
    got = rows()
    check("TC-BB3-0110", f"{len(got)} trades over the days of the made-up market with real orders are the paper trades: option, day, minute, exit, 300 units; every one is a LIVE row, one buy and one sale "
          "each at Zerodha, and the account ends flat", said[0] == said[1] and len(got) >= 5 and {r["trade_mode"] for r in got} == {"LIVE"} and sent() == [("BUY", 300), ("SELL", 300)] * len(got)
          and K.account() == 0 and not sum(f[2] for f in K.fills) and not [a for a in ALERTS if a[2] == "critical"], ([x for x in zip(*said) if x[0] != x[1]][:3], len(got), sent()[:6], ALERTS[:4]))
    check("TC-BB3-0111", "the price of a real trade is the price Zerodha gave, in and out", all(any(o["tradingsymbol"] == r["symbol"] and o["transaction_type"] == s and abs(o["average_price"] - r[k]) < 1e-6
          for o in K.book) for r in got for s, k in (("BUY", "entry_price"), ("SELL", "exit_price"))), got[:2])

    print("a real buy")
    K, m, e, buy = chain()
    HOW["BUY"] = [C.lost(30), C.at_once]
    a, b = buy(), buy()
    first = NOTES["buy"].exists()
    goes_on(60, 100.0)
    held = m.pos and (m.pos.qty, m.pos.entry_px, m.pos.sl, e.live.hold is not None)
    goes_on(20, 84.0)
    seen += [x[1] for x in ALERTS]
    check("TC-BB3-0112", "the answer to a buy is lost, the order comes half a minute later and fills: it is not sent twice, nothing else is bought meanwhile, it is the trade with its 10% stop, and the stop sells it",
          a is None and b is None and first and held == (300, 100.0, 90.0, True) and sent() == [("BUY", 300), ("SELL", 300)] and K.account() == 0 and closed() == [(300, "CLOSED", "SL")]
          and codes()[:3] == ["FILL_TIMEOUT", "NO_NEW_TRADES", "SNX_ORDER_SETTLED"] and e.live.hold is None and e.live.losing["put"] == 1, (first, held, e.live.losing, state()))

    K, m, e, buy = chain()
    HOW["BUY"], K.can_cancel = C.rests(150, 150), False
    buy()
    goes_on(20, 100.0)
    half = (m.pos.qty, m.pos.sl)
    goes_on(20, 84.0)
    one = (K.account(), closed(), e.live.losing["put"])
    goes_on(200, 84.0)
    seen += [x[1] for x in ALERTS]
    check("TC-BB3-0113", "half of a buy fills and is sold at its stop; the other half fills two minutes later and is sold at once: the account is flat, and the day counts one losing put, not two",
          half == (150, 90.0) and one == (0, [(150, "CLOSED", "SL")], 1) and K.account() == 0 and [r[:2] for r in closed()] == [(150, "CLOSED")] * 2 and e.live.losing["put"] == 1, (half, one, e.live.losing, state()))

    K, m, e, buy = chain()
    HOW["BUY"] = C.refused("MarginException", 422, 400)
    a = buy()
    seen += [x[1] for x in ALERTS]
    check("TC-BB3-0114", "Zerodha refuses the buy (too little money): said, nothing is open, nothing is waited for", a is None and rows() == [] and m.late is None and codes() == ["BUY_FAIL"], state())

    print("its stop at Zerodha")                                                  # ── SNX_BROKER_STOP_20261229 ── (every case of it: test_sphinx_stop.py)
    got = []
    for leg, px in (("put", 89.0), ("call", 84.0), ("weekend", 60.0)):
        K, m, e, buy = chain()
        K.fires = True
        buy(leg)
        gtt = [(g["exchange"], g["trigger_values"], g["orders"][0]["quantity"]) for g in CUR["gtt"]]
        goes_on(5, 100.0)
        goes_on(20, px)
        got.append((gtt, sent(), closed(), len(K.active()), codes()))
        seen += [x[1] for x in ALERTS]
    b = [("BUY", 300)]
    check("TC-BB3-0168", "the put's stop is a GTT on NFO at 10% under the price paid, the call's at 15%, and Zerodha sells there; the weekend call gets none",
          got == [([("NFO", [90.0], 300)], b, [(300, "CLOSED", "SL")], 0, []), ([("NFO", [85.0], 300)], b, [(300, "CLOSED", "SL")], 0, []), ([], b, [(300, "OPEN", None)], 0, [])], (got, state()))
    K, m, e, buy = chain()
    HOW["GTT"] = C.refused("InputException", 422, 400)
    buy()
    goes_on(30, 100.0)
    HOW.pop("GTT")
    goes_on(60, 100.0)
    K.gtt_can_go = False
    goes_on(60, 84.0)
    K.gtt_can_go = True
    goes_on(60, 84.0)
    seen += [x[1] for x in ALERTS]
    check("TC-BB3-0169", "Beacon's GTT is refused, later taken, and at the sale it cannot be taken off for a while: all of that is said, one sale, and no GTT is left", codes()[:3] == ["GTT_FAIL", "SNX_STOP_BACK", "GTT_CANCEL_FAIL"]
          and sent() == b + [("SELL", 300)] and K.account() == 0 and not K.active(), state())

    print("a real sale")
    K, m, e, buy = chain()
    buy()
    HOW["SELL"] = [C.refused("InputException", 422, 400)] * 3 + [C.at_once]
    goes_on(3, 84.0)
    on = m.pos and m.pos.leaving
    goes_on(60, 130.0)
    seen += [x[1] for x in ALERTS]
    check("TC-BB3-0115", "the sale at the stop is refused, and the price comes back over it: it stays due and is tried every few seconds until it is through (before: only while the price was under the stop)",
          on == "SL" and K.account() == 0 and closed() == [(300, "CLOSED", "SL")] and m.pos is None and sent().count(("SELL", 300)) == 4, (on, state()))

    K, m, e, buy = chain(t0="15:00", t1="15:17")
    buy("put")
    HOW["SELL"] = C.refused("InputException", 422, 400)
    goes_on((mm("15:22") - mm("15:17")) * 60 - 1, 100.0)
    five = (m.pos.leaving, "EOD_BACKSTOP" in codes())
    goes_on(16 * 60)
    before = len(sent())
    goes_on(8 * 60)
    quiet, last = len(sent()), [x for x in ALERTS if x[0] == "SNX_UNSOLD"]
    HOW.clear()
    d2 = DAYS[DAYS.index(A) + 1]
    seen += [x[1] for x in ALERTS]
    K, m, e, _ = chain(day=d2, t0="09:05", t1="09:15", keep=True)
    goes_on(55, 100.0)
    n = len(sent())
    goes_on(20)
    seen += [x[1] for x in ALERTS]
    check("TC-BB3-0116", "Zerodha refuses every sale at the end of the day: the app tries on after 15:30, until 15:44, and then says what is left; the next morning the put is no \"stale row\" but is sold at 09:16",
          five == ("EOD", False) and before >= 10 and before < quiet and len(last) == 1 and "300 units could not be sold before trading ended" in last[0][1] and n == quiet and K.account() == 0
          and closed() == [(300, "CLOSED", "EOD")] and clock(rows()[0]["exit_time"]) == "09:16", (five, before, quiet, last, n, state()))

    K, m, e, buy = chain(t0="15:00", t1="15:17")
    buy("put")
    HOW["SELL"] = C.refused("InputException", 422, 400)
    goes_on(6 * 60 + 5, 100.0)
    import app.utils.market_hours as MH
    from app.jobs.bb3_live_eod import bb3_live_eod_job
    RT._MANAGER, keep_day, MH.is_trading_day = m, MH.is_trading_day, lambda d: True
    ALERTS.clear()
    bb3_live_eod_job()
    no = [x[1] for x in ALERTS if x[0] == "EOD_BACKSTOP"]
    HOW.clear()
    CLOCK.t += 60                                                                # (a refused sale waits a little before the next)
    bb3_live_eod_job()
    yes = [x[1] for x in ALERTS if x[0] == "EOD_BACKSTOP"][len(no):]
    MH.is_trading_day = keep_day
    seen += no + yes
    check("TC-BB3-0117", "the 15:23 check says what really happened: that it could not sell yet and the engine tries again, or that it sold", len(no) == len(yes) == 1 and "could NOT sell it yet" in no[0]
          and "investigate" not in no[0] and "sold it" in yes[0] and K.account() == 0, (no, yes, state()))

    print("closed and started again")
    K, m, e, buy = chain()
    buy()
    goes_on(10, 100.0)
    K, m, e, _ = chain(t0="12:05", t1="12:06", keep=True)
    back = m.pos and (m.pos.mode, m.pos.qty, m.pos.sl, m.pos.leg)
    HOW["SELL"] = [C.rests(150), C.at_once]
    K.can_cancel = True
    goes_on(2, 84.0)
    t = clock(CLOCK.t)
    K, m, e, _ = chain(t0="12:08", t1="12:10", keep=True)
    goes_on(60, 84.0)
    seen += [x[1] for x in ALERTS]
    check("TC-BB3-0118", "a restart with a real trade open: it is watched again with its stop; a restart in the middle of its sale: only the rest is sold, the account ends at 0 and not short",
          back == ("LIVE", 300, 90.0, "put") and K.account() == 0 and closed() == [(300, "CLOSED", "SL")] and sum(n for s, n in sent() if s == "SELL") >= 300, (back, t, state()))

    K, m, e, buy = chain()
    HOW["BUY"] = C.lost(20)
    buy()
    K, m, e, _ = chain(t0="12:02", t1="12:03", keep=True)
    goes_on(20, 100.0)
    check("TC-BB3-0119", "closed while a buy has no answer: the next run finds the order by its tag, and it is the trade with its stop", m.pos is not None and m.pos.qty == 300 and m.pos.sl == 90.0
          and sent() == [("BUY", 300)] and K.account() == 300 and rows()[0]["trade_mode"] == "LIVE", state())

    K, m, e, buy = chain()
    buy()
    keep = SMG.get_conn
    SMG.get_conn = lambda: (_ for _ in ()).throw(RuntimeError("disk I/O error"))
    K, m, e, _ = chain(t0="12:02", t1="12:04", keep=True)
    dark, loud = (e.phase(), m.pos, sent()), [x for x in ALERTS if x[0] == "RESUME_FAIL" and x[2] == "critical"]
    SMG.get_conn = keep
    goes_on(70, 100.0)
    back = m.pos and m.pos.qty
    goes_on(10, 84.0)
    seen += [x[1] for x in ALERTS]
    check("TC-BB3-0128", "after a start the trade book cannot be read for two minutes while a real trade is open: that is said as critical once, nothing is bought, and then the trade is watched again with its stop",
          dark == ("NO_BOOK", None, [("BUY", 300)]) and len(loud) == 1 and "Look at Positions in Kite" in loud[0][1] and back == 300 and K.account() == 0 and closed() == [(300, "CLOSED", "SL")], (dark, loud, back, state()))

    print("the weekend call")
    K, m, e, buy = chain(day=FRI, t0="15:10", t1="15:21")
    buy("weekend")
    goes_on(9 * 60, 100.0)
    over = m.pos is not None and m.pos.sl is None and K.account(CALL) == 300
    K, m, e, _ = chain(day=MON, t0="09:05", t1="09:19", keep=True)
    goes_on(59, 60.0)
    held = K.account(CALL)
    goes_on(10, 60.0)
    check("TC-BB3-0120", "a real weekend call is held over the weekend without a stop, also through a restart, and sold at 09:20 on Monday", over and held == 300 and K.account(CALL) == 0
          and closed() == [(300, "CLOSED", "WEEKEND")] and clock(rows()[0]["exit_time"]) == "09:20", (over, held, state()))

    K, m, e, buy = chain(day=FRI, t0="15:10", t1="15:21")
    buy("weekend")
    K, m, e, _ = chain(day=MON, t0="09:05", t1=None, keep=True, bb_len=0)              # settings that the engine refuses: no trading today
    run(e, MON, MON, "09:05", "09:19")
    held = K.account(CALL)
    goes_on(70, 60.0)
    seen += [x[1] for x in ALERTS]
    check("TC-BB3-0121", "on a day that a safety check has stopped, Friday's real weekend call is sold all the same at 09:20, and that is said", bool(e.refused) and held == 300 and K.account(CALL) == 0
          and closed() == [(300, "CLOSED", "WEEKEND")] and "WEEKEND_EXIT" in codes(), (e.refused, held, state()))

    print("KILL, the panel, the settings")
    K, m, e, buy = chain()
    HOW["BUY"], K.can_cancel = C.rests(0, 120), False
    buy()
    r = kill()
    p1 = (r["ok"], K.account(), m.mode(), m.killed is not None)
    b = buy()
    goes_on(200, 100.0)
    flat = (K.account(), m.mode())
    goes_on(1900, 100.0, 5)                                                      # (kill_switch's own watch does it at once in the app; without it Beacon does it itself)
    seen += [x[1] for x in ALERTS]
    check("TC-BB3-0122", "KILL while a real buy has no end: it says that it is not through, nothing new is bought, what still fills is sold at once, and then Beacon is on PAPER", p1 == (False, 0, "LIVE", True) and b is None and flat == (0, "LIVE")
          and sent() == [("BUY", 300), ("SELL", 300)] and K.account() == 0 and m.late is None and closed() == [(300, "CLOSED", "KILL")] and m.mode() == "PAPER", (p1, b, m.mode(), state()))

    K, m, e, buy = chain()
    buy()
    m.state_cfg["cfg"]["trade_execution_mode"] = "PAPER"
    RT._MANAGER, RT._ENGINE = m, e
    can = KS.eligibility()["BB_V3"]
    goes_on(20, 84.0)
    after = KS.eligibility()["BB_V3"]["eligible"]
    check("TC-BB3-0123", "Beacon is set to PAPER while its real trade is open: KILL is still offered, and the stop still sends a real sale", can["eligible"] and K.account() == 0 and sent()[-1] == ("SELL", 300)
          and closed() == [(300, "CLOSED", "SL")] and not after, (can, after, state()))

    from app.api import bb3_state_routes as RO
    K, m, e, buy = chain()
    HOW["BUY"], K.can_cancel = C.rests(150, 60), False
    buy()
    RT._MANAGER, RT._ENGINE = m, e
    keep = SMG.get_conn
    s1 = RO.bb3_state()
    fn = RO.bb3_square_off
    ans = fn()
    goes_on(120, 100.0)
    check("TC-BB3-0124", "\"Close this trade\" while half of the buy is still on its way: what is there is sold, the answer says that the order has no end yet, and what it still buys is sold at once",
          ans.get("ok") and ans.get("closed") == 1 and ans.get("waits") is True and K.account() == 0 and [r[2] for r in closed()] == ["MANUAL", "MANUAL"] and m.unsettled() is None, (ans, s1, state()))
    SMG.get_conn = keep

    print("whose it is")
    from app.config import account_bindings as AB
    check("TC-BB3-0125", "Beacon trades live at Zerodha only: its account cannot be set to Angel One, and it gets the shared order facade (the Stop button, the loss limit and KILL see its orders)",
          "BB_V3" in AB.ZERODHA_ONLY_STRATEGIES and "BB_V3" not in AB.BINDABLE_STRATEGIES and "BB_V3" in ON.FOLLOWS and KS._VERIFIERS["BB_V3"]() == 0, KS._VERIFIERS["BB_V3"]())
    check("TC-BB3-0126", "its notes about real orders are its own files, not Sphinx's", {f.name for f in NOTES.values()} == {"bb_v3_buy.json", "bb_v3_sale.json", "bb_v3_kill.json"}
          and {MG.SphinxManager._note_file(w).name for w in NOTES} == {"snx_v1_buy.json", "snx_v1_sale.json", "snx_v1_kill.json"} and not any(MG.SphinxManager._note_file(w).exists() for w in NOTES), NOTES)
    from app.event_bus import alert_words as W
    bad = [x for x in seen if any(w in x for w in ("Sphinx", "Sensex", "SENSEX", "SNX"))]
    check("TC-BB3-0127", f"none of the {len(seen)} texts the bell got names Sphinx or the Sensex", len(seen) >= 12 and not bad, (len(seen), bad[:3]))

    print(f"\n{'FAILED: ' + ', '.join(T.FAILS) if T.FAILS else 'all passed'}")
    return 1 if T.FAILS else 0


if __name__ == "__main__":
    try:
        rc = main()
    finally:
        shutil.rmtree(T.TMP, ignore_errors=True)
        shutil.rmtree(C.T.TMP, ignore_errors=True)
    sys.exit(rc)
