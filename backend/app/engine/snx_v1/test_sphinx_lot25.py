#!/usr/bin/env python3
# backend/app/engine/snx_v1/test_sphinx_lot25.py — ── SNX_LOT25_20270101 ── (TD-437) TC-SPH-0446…0460
#
# Sensex options have 25 units a lot from the contract that expires on 7 January 2027 on; before it was 20. The real classes trade contracts of 25 here:
# the contract list as the file on the disk -> SphinxFeed -> SphinxEngine -> SphinxManager -> StrategyExecutor -> ExecutionRouter -> ZerodhaOrderExecutor
# with its own lot check -> relay (stand-in) -> the stand-in Zerodha of test_sphinx_orders_chain.py. The units are counted at the ACCOUNT, not in the app.
# Throw-away HOME, no network, no broker.
#
#   python3 backend/app/engine/snx_v1/test_sphinx_lot25.py
import shutil
import sys
import types
from datetime import date, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

import app.engine.snx_v1.test_sphinx_orders_chain as C                            # noqa: E402
import app.fetcher.zerodha_instruments as ZI                                      # noqa: E402
from app.engine.snx_v1 import test_sphinx_engine as T                             # noqa: E402
from app.engine.snx_v1.sphinx_feed import SphinxFeed                              # noqa: E402
from app.engine.snx_v1.test_sphinx_engine import ALERTS, CLOCK, D1, D2, D3, LOT, M, TOK, FakeKite, at, build, check, core, day0, rows, wipe  # noqa: E402
from app.engine.snx_v1.test_sphinx_orders_chain import CUR, EVENTS, HOW, SYM, ZE, closed, codes, goes_on, happens, kill, rests, sent, state  # noqa: E402

LIST = ZI.INSTRUMENTS_PATH
assert str(LIST).startswith(str(T.TMP)), LIST


def listed(lot, path=LIST):
    """The contract list as the app keeps it, with this lot for the Sensex options."""
    LOT["S"] = lot
    path.parent.mkdir(parents=True, exist_ok=True)
    df = T.instruments()
    df = df.assign(segment=df["exchange"] + "-OPT", tick_size=.05, last_price=0, exchange_token=5)
    df.loc[len(df)] = {**df.iloc[0].to_dict(), "name": "SENSEX", "tradingsymbol": "SENSEX", "exchange": "BSE", "segment": "INDICES", "instrument_type": "EQ", "expiry": None, "instrument_token": 265, "lot_size": 0}
    df.to_csv(path, index=False)
    return path


def forget():
    """The order path starts without a lot in its memory."""
    ZE._LOT_CACHE.clear()
    ZE._LOT_SRC.clear()
    ZE._LOT_CSV_DONE.clear()


def app(day=D1, keep=False, lots=1, own=None, legs=False, how="fires", **cfg):
    """The whole app on the account, with the REAL lot check of the order path. own: a lot size typed into Settings. legs: all four trades are on."""
    if not keep:
        wipe()
        C.BT.reset_app_orders()
        CUR.update(z=C.Zerodha(), sent=[], gtt=[], asked=[])
        HOW.clear()
        EVENTS.clear()
        forget()
    C.ON._reset_for_tests()
    C.AUDIT.clear()
    ALERTS.clear()
    K = CUR["z"]
    K.fires = how == "fires"
    K.instruments = lambda ex: (CUR["asked"].append(ex), T.instruments()[lambda d: d["exchange"] == ex].to_dict("records"))[1]
    ZE._load_relay_config = lambda: {"relays": [{"url": "http://relay-1", "host": "relay-1", "secret": "s", "is_primary": True}]}
    ze = ZE.ZerodhaOrderExecutor(types.SimpleNamespace(is_trade_ready=lambda: True, refresh=lambda: None, get_trade_kite=lambda: K, get_data_kite=lambda: K))
    ze._ensure_trading_enabled, ze.EXIT_TICK_FRESH_S = lambda: None, 1e18
    ex = C.SE.StrategyExecutor("SNX_V1", build=lambda b: C.ExecutionRouter(ze), resolve=lambda: "ZERODHA", is_open=lambda: 0, pin_path=T.TMP / "pin.json")
    fk = CUR["fk"] = FakeKite()
    on = {} if legs else dict(evening_on=False, morning_on=False, break_on=False, weekend_on=False)
    m, e, _ = build(day, kite=fk, executor=ex, **{**dict(trade_execution_mode="LIVE", lots=lots, lot_size=own or 0), **on, **cfg})
    e.feed.instruments_fn = None                               # the contracts out of the file, as in the app
    C.SE._is_live = lambda sid: m.mode() == "LIVE"
    CUR.update(m=m, e=e, ze=ze)
    if not legs:
        fk.old = {SYM: (100.0, 5, 100.0)}
        T.run(e, at(day, "11:58"), at(day, "12:00"))
        C.LTPStore.update(SYM, 100.0)

    def buy(leg="break", lot=None):
        sig = (int(CLOCK.t) // 60 - 1) * 60
        v = e.feed.chains(day)["S"][1]
        lot = lot or next(x["lot"] for x in v.values() if x["sym"] == SYM)
        px = m.open_trade(symbol=SYM, token=TOK[SYM], side="CE", leg=leg, ltp=100.0, sig_ts=sig, stop_frac=None if leg in core.NIGHTS else .25, lot=lot)
        if px is not None:
            e._took(leg, 0, e._m(sig), px, e._m(int(CLOCK.t)))
        return px
    return K, m, e, buy


def lives(e, t0, t1):
    """The app runs and the options move: a stop order at Zerodha fires when its option trades at its level."""
    CLOCK.t, K, fk = t0, CUR["z"], CUR["fk"]
    while CLOCK.t < t1:
        t = int(CLOCK.t)
        for g in K.active():
            s = g["condition"]["tradingsymbol"]
            p = fk.price(s, t)
            if p:
                C.LTPStore.update(s, p[0])
                K.market(s, p[0])
        happens(t)
        for j in [j for j in T.JOBS if j[1] is e and j[0] <= t]:
            T.JOBS.remove(j)
            j[2]()
        e.tick(t)
        CLOCK.t = max(CLOCK.t, t + 1)


def sizes(rs):
    return {(r["lots"], r["lot_size"], r["qty"]) for r in rs}


def main():
    ZE.requests = types.SimpleNamespace(post=C.relay, delete=C.relay_delete, exceptions=ZE.requests.exceptions)
    ZE.time = types.SimpleNamespace(sleep=lambda s: setattr(CLOCK, "t", CLOCK.t + s), time=ZE.time.time, monotonic=ZE.time.monotonic)
    ZE.write_audit_log = C.SAY
    real_now = ZI._now
    ZI._now = lambda: datetime.fromtimestamp(CLOCK.t, ZI.IST)     # the list on the disk is of the day of this clock
    write_at = lambda d: __import__("os").utime(LIST, (at(d, "08:31"), at(d, "08:31")))                                      # noqa: E731
    ZI.list_is_usable = lambda now=None: True

    print("the contract list")
    import csv
    two = T.TMP / "two.csv"
    with open(two, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["instrument_token", "exchange_token", "tradingsymbol", "name", "last_price", "expiry", "strike", "tick_size", "lot_size", "instrument_type", "segment", "exchange"])
        for e_, lot in (("2026-12-31", 20), ("2027-01-07", 25), ("2027-01-14", 25)):
            for s in ("CE", "PE"):
                w.writerow([hash((e_, s)) % 10 ** 7, 5, f"SENSEX{e_}{s}", "SENSEX", 0, e_, 82000, .05, lot, s, "BFO-OPT", "BFO"])
        w.writerow([1, 5, "NIFTYCE", "NIFTY", 0, "2027-01-05", 26000, .05, 65, "CE", "NFO-OPT", "NFO"])
        w.writerow([265, 1, "SENSEX", "SENSEX", 0, "", 0, 0, 0, "EQ", "INDICES", "BSE"])
    keep_path, ZI.INSTRUMENTS_PATH = ZI.INSTRUMENTS_PATH, two
    got = {}
    for d in (date(2026, 12, 31), date(2027, 1, 1), date(2027, 1, 7)):
        CLOCK.t = at(d, "09:05")
        e_, v = SphinxFeed(lambda: None).chains(d)["S"]
        got[str(d)] = (str(e_), sorted({x["lot"] for x in v.values()}))
    ZI.INSTRUMENTS_PATH = keep_path
    check("TC-SPH-0446", "the contract list says 20 for the contract of 31 December and 25 for the next ones: on 31 December Sphinx's chain has 20 units a lot, from 1 January 2027 on 25",
          got == {"2026-12-31": ("2026-12-31", [20]), "2027-01-01": ("2027-01-07", [25]), "2027-01-07": ("2027-01-07", [25])}, got)

    print("two days on paper, at 20 and at 25 units a lot")
    days, book = {}, {}
    for lot in (20, 25):
        listed(lot)
        wipe()
        mgr, eng, kite = build(D1)
        CLOCK.t = at(D1, "09:04", 30)
        write_at(D1)
        eng.feed.instruments_fn = None
        T.run(eng, at(D1, "09:04", 30), at(D1, "15:31"))
        T.run(eng, at(D2, "08:59"), at(D2, "09:17"))
        days[lot], book[lot] = rows(), [a[0] for a in ALERTS]
        net = {lot: mgr.last_net}
        days[lot, "net"] = net[lot]
    same = lambda rs: [(r["candle_ts"], r["entry_time"], r["trade_class"], r["symbol"], r["entry_price"], r["sl_price"], r["tp_price"], r["exit_time"], r["exit_price"], r["exit_reason"]) for r in rs]   # noqa: E731
    one = days[25][-1]
    want = mgr.net_of(one["entry_price"], one["exit_price"], 250, one["symbol"])
    check("TC-SPH-0447", "paper: with contracts of 25 the same trades at the same prices with the same stops and targets as with contracts of 20, 10 lots = 250 units instead of 200, and the evening option is sold the next morning",
          same(days[20]) == same(days[25]) and len(days[25]) >= 3 and {r["trade_class"] for r in days[25]} >= {"morning", "break", "evening"} and sizes(days[20]) == {(10, 20, 200)}
          and sizes(days[25]) == {(10, 25, 250)} and one["exit_reason"] == "NEXT_MORNING" and abs(days[25, "net"] - want) < .01 and book == {20: [], 25: []}, (days, book, want))

    print("two days with real orders, 1 lot (as it trades), through the whole order path")
    listed(25)
    write_at(D1)
    CLOCK.t = at(D1, "09:04", 30)
    K, m, e, _ = app(legs=True)
    lives(e, at(D1, "09:04", 30), at(D1, "15:31"))
    r1, left = rows(), {f[1]: K.account(f[1]) for f in K.fills if K.account(f[1])}
    ev = r1[-1]
    legs = [r["trade_class"] for r in r1]
    orders = [(o["transaction_type"], o["quantity"], o["status"], o["filled_quantity"]) for o in K.book]
    gtt = [g["orders"][0]["quantity"] for g in K.gtts]
    check("TC-SPH-0448", f"real orders for 1 lot: every order and every stop order at Zerodha is for 25 units, none for 20; the same signals as on paper ({', '.join(legs)}); at the close only the evening option of 25 units is left",
          [(r["candle_ts"], r["trade_class"], r["symbol"]) for r in r1] == [(r["candle_ts"], r["trade_class"], r["symbol"]) for r in days[25][:len(r1)]] and len(r1) == len(days[25]) and sizes(r1) == {(1, 25, 25)}
          and {r["trade_mode"] for r in r1} == {"LIVE"} and {n for _, n, _, _ in orders} == {25} and all(o[2:] == ("COMPLETE", 25) for o in orders) and set(gtt) == {25}
          and len(gtt) == sum(x not in core.NIGHTS for x in legs) and left == {ev["symbol"]: 25} and codes() == [], (orders, gtt, left, [dict(r) for r in r1], ALERTS))
    check("TC-SPH-0449", "the lot check of the order path takes 25 from the contract list on the disk: the list is not downloaded inside an order", CUR["asked"] == []
          and CUR["ze"]._instrument_cache and set(CUR["ze"]._instrument_cache.values()) == {25} and {ZE._LOT_SRC[s] for s in CUR["ze"]._instrument_cache} == {"csv"}, (CUR["asked"], CUR["ze"]._instrument_cache))
    K.book, K.coming = [], []                                  # Zerodha lists the orders of today only
    C.BT.reset_app_orders()
    n = len(CUR["sent"])
    CLOCK.t = at(D2, "09:05")
    K, m, e, _ = app(D2, keep=True, legs=True)                  # the app is started anew over the night
    lives(e, at(D2, "09:05"), at(D2, "09:15", 30))
    held = m.pos and (m.pos.leg, m.pos.carried, m.pos.qty, m.pos.lots, m.pos.mode)
    lives(e, at(D2, "09:15", 30), at(D2, "09:16", 10))
    x = rows()[len(r1) - 1]
    check("TC-SPH-0450", "the app is started anew in the night: the evening option is taken up with its 25 units and sold with one order of 25 at 09:16, the account holds nothing", held == ("evening", True, 25, 1, "LIVE")
          and [s[1:] for s in CUR["sent"][n:]] == [("SELL", 25)] and not any(K.account(f[1]) for f in K.fills) and x["exit_reason"] == "NEXT_MORNING" and 0 <= x["exit_time"] - at(D2, "09:16") <= 3
          and x["qty"] == 25, (held, CUR["sent"][n:], x, ALERTS))

    print("the weekend option: 29 December has no session here, so 28 December is the last one before a break of two days")
    write_at(D1)
    CLOCK.t = at(D1, "09:04", 30)
    away = lambda d: T.trading(d) and d != D2                       # noqa: E731
    K, m, e, _ = app(legs=True, open_on=away)
    CUR["fk"].shut = {D2}
    lives(e, at(D1, "09:04", 30), at(D1, "15:31"))
    r1 = rows()
    left = {f[1]: K.account(f[1]) for f in K.fills if K.account(f[1])}
    K.book, K.coming = [], []
    C.BT.reset_app_orders()
    n = len(CUR["sent"])
    write_at(D3)
    CLOCK.t = at(D3, "09:05")
    K, m, e, _ = app(D3, keep=True, legs=True, open_on=away)
    CUR["fk"].shut = {D2}
    lives(e, at(D3, "09:05"), at(D3, "09:19", 58))
    held = m.pos and (m.pos.leg, m.pos.carried, m.pos.qty, m.pos.lots, m.pos.mode), len(CUR["sent"]) - n
    lives(e, at(D3, "09:19", 58), at(D3, "09:20", 10))
    x = rows()[len(r1) - 1]
    check("TC-SPH-0460", "the weekend option for 1 lot: 25 units bought at 15:15 of the last session before the break, taken up by an app that was started anew, sold with one order of 25 at 09:20 of the next session; the account holds nothing",
          r1[-1]["trade_class"] == "weekend" and sizes(r1) == {(1, 25, 25)} and left == {r1[-1]["symbol"]: 25} and held == (("weekend", True, 25, 1, "LIVE"), 0) and [s[1:] for s in CUR["sent"][n:]] == [("SELL", 25)]
          and not any(K.account(f[1]) for f in K.fills) and x["exit_reason"] == "NEXT_MORNING" and 0 <= x["exit_time"] - at(D3, "09:20") <= 3 and codes() == [], ([dict(r) for r in r1], left, held, CUR["sent"][n:], x, ALERTS))

    print("stop, target, a sale by hand, KILL")
    got = {}
    for lots in (1, 10):
        K, m, e, buy = app(lots=lots)
        buy()
        g = CUR["gtt"][-1]
        goes_on(e, 20, 74.0)                                   # the option falls to the stop: Zerodha sells
        got[lots] = (g["orders"][0]["quantity"], g["trigger_values"], sent(), K.account(), closed(), codes())
    check("TC-SPH-0451", "the stop order at Zerodha is for the units of the trade, 25 for 1 lot and 250 for 10, and when it fires nothing is left and nothing is short",
          got == {k: (25 * k, [75.0], [("BUY", 25 * k)], 0, [(25 * k, "CLOSED", "SL")], []) for k in (1, 10)}, got)
    got = {}
    for why in ("TARGET", "TIME", "MANUAL", "KILL"):
        K, m, e, buy = app(lots=1)
        buy()
        goes_on(e, 5, 100.0)
        rep = kill()[0] if why == "KILL" else m.close_trade(reason=why, ltp=100.0)
        goes_on(e, 5, 100.0)
        got[why] = (sent(), K.account(), [c[:2] for c in closed()], bool(rep), len(K.active()), sizes(rows()))
    check("TC-SPH-0452", "target, timed sale, a sale by hand and KILL sell the 25 units with one order, and the stop order at Zerodha is taken off",
          got == {w: ([("BUY", 25), ("SELL", 25)], 0, [(25, "CLOSED")], True, 0, {(1, 25, 25)}) for w in got}, got)

    print("orders that fill in parts")
    K, m, e, buy = app(lots=10)
    HOW["BUY"], K.can_cancel = rests(100, 40), False
    a = buy()
    goes_on(e, 5, 100.0)
    half = (m.pos.qty, m.pos.lots, sizes(rows()), [g["orders"][0]["quantity"] for g in K.active()])
    goes_on(e, 90, 100.0)
    whole = (m.pos.qty, m.pos.lots, sizes(rows()), [g["orders"][0]["quantity"] for g in K.active()], m.late)
    m.close_trade(reason="TIME", ltp=100.0)
    goes_on(e, 5, 100.0)
    check("TC-SPH-0453", "10 lots of which 4 fill at once and 6 later: first 100 units are the trade with 4 lots and a stop order of 100, then 250 units with 10 lots and one of 250; the sale is one order of 250",
          a and half == (100, 4, {(4, 25, 100)}, [100]) and whole == (250, 10, {(10, 25, 250)}, [250], None) and sent() == [("BUY", 250), ("SELL", 250)] and K.account() == 0 and not K.active(), (half, whole, state()))
    K, m, e, buy = app(lots=10)
    buy()
    goes_on(e, 5, 100.0)
    HOW["SELL"] = [rests(75), C.at_once]
    m.close_trade(reason="TIME", ltp=100.0)
    goes_on(e, 90, 100.0)
    check("TC-SPH-0454", "a sale of 250 units of which 75 fill: the rest of 175 is sold with the next order, never more than the account holds", sent() == [("BUY", 250), ("SELL", 250), ("SELL", 175)]
          and K.account() == 0 and m.pos is None and [c[:2] for c in closed()] == [(250, "CLOSED")], state())

    print("a contract list or a setting that is not right")
    K, m, e, buy = app(lots=1)
    old = listed(20, T.TMP / "old.csv")
    listed(25)
    forget()
    ZE._load_lot_sizes_from_csv(old)                           # the order path still has yesterday's 20
    a, said, asked = buy(), codes(), list(CUR["asked"])
    b = (K.account(), sizes(rows()))
    forget()
    ZE._LOT_CSV_DONE.set()                                     # …or no list at all
    m.close_trade(reason="TIME", ltp=100.0)
    check("TC-SPH-0455", "the order path knows an old lot of 20, or none: it asks Kite's own list before it refuses anything, and the buy of 25 and its sale go out", a and said == [] and asked == ["BFO"] and b == (25, {(1, 25, 25)})
          and sent() == [("BUY", 25), ("SELL", 25)] and K.account() == 0, (a, asked, b, state()))
    K, m, e, buy = app(lots=1, own=20)
    a = buy()
    check("TC-SPH-0456", "a lot size of 20 typed into Settings: the app refuses the order itself and says so, nothing goes to Zerodha, nothing is bought. (Settings: 0 = the contract's own lot)",
          a is None and sent() == [] and K.book == [] and K.account() == 0 and rows() == [] and codes() == ["BUY_FAIL"] and "25" in str(ALERTS), state())
    K, m, e, buy = app(lots=2)
    m.open_trade(symbol=SYM, token=TOK[SYM], side="CE", leg="break", ltp=100.0, sig_ts=at(D1, "11:59"), stop_frac=.25, lot=0)
    check("TC-SPH-0457", "a contract list without a lot size: 25 is taken, the lot of every Sensex contract that is listed", sent() == [("BUY", 50)] and K.account() == 50 and sizes(rows()) == {(2, 25, 50)}, state())

    print("an option of 20 units a lot that is still open")
    wipe()
    CLOCK.t = at(D1, "15:15", 4)
    T.fake_insert(paper_trade_id="old", strategy_name="SNX_V1", trade_mode="PAPER", symbol=SYM, token=TOK[SYM], side="CE", entry_price=100.0, candle_ts=at(D1, "15:14"), sl_price=0, tp_price=0,
                  qty=200, lots=10, lot_size=20, trade_class="evening", group_id="SNX")
    listed(25)
    mgr, eng, k = build(D2)
    eng.feed.instruments_fn = None
    CLOCK.t = at(D2, "09:05")
    write_at(D2)
    k.old = {SYM: (100.0, 5, 100.0)}
    T.run(eng, at(D2, "09:05"), at(D2, "09:15", 30))
    mid = mgr.pos and (mgr.pos.qty, mgr.pos.lots)
    T.run(eng, at(D2, "09:15", 30), at(D2, "09:17"))
    x = rows()[0]
    check("TC-SPH-0458", "an option that was bought with 20 units a lot keeps its own 200 units over the change, and is sold with them", mid == (200, 10) and (x["qty"], x["lot_size"], x["exit_reason"]) == (200, 20, "NEXT_MORNING"), (mid, x))

    print("the paper twin of a real trade")
    from app.config import strategy_loader as LD
    from app.db.migrations.runner import run_migrations
    from app.db.sqlite import DB_PATH, get_conn as app_conn
    import app.db.paper_trades_repo as PR
    from app.risk import execution_modes as XM
    assert str(DB_PATH).startswith(str(T.TMP)), DB_PATH
    run_migrations(app_conn())
    keep_active, XM.shadow_active, real_cfg = XM.shadow_active, (lambda sid: True), LD.load_strategy_config
    got = {}
    try:
        for tid, paper in (("same", None), ("ten", 10)):
            LD.load_strategy_config = lambda sid, paper=paper: {**real_cfg(sid), "lots": 1, **({"paper_lots": {"lots": paper}} if paper else {})}
            PR.insert_paper_trade(paper_trade_id=tid, strategy_name="SNX_V1", trade_mode="LIVE", symbol=SYM, token=1, side="CE", entry_price=100.0, candle_ts=at(D1, "10:00"), sl_price=75.0,
                                  tp_price=0.0, rr=0.0, lots=1, lot_size=25, qty=25, group_id="SNX", trade_class="break")
            twin = PR._shadow.link_for(tid)
            PR.close_paper_trade(paper_trade_id=tid, exit_price=110.0, exit_reason="TIME")
            got[tid] = [tuple(app_conn().execute("SELECT trade_mode, lots, lot_size, qty, pnl_value FROM trade_book WHERE paper_trade_id=?", (i,)).fetchone()) for i in (tid, twin)]
    finally:
        XM.shadow_active, LD.load_strategy_config = keep_active, real_cfg
    check("TC-SPH-0459", "Paper and Live together: the paper twin of a real trade of 25 units has 25 units, and with 10 paper lots 250; both rows carry the lot of 25",
          got == {"same": [("LIVE", 1, 25, 25, 250.0), ("PAPER", 1, 25, 25, 250.0)], "ten": [("LIVE", 1, 25, 25, 250.0), ("PAPER", 10, 25, 250, 2500.0)]}, got)
    ZI._now = real_now

    print(f"\n{'FAILED: ' + ', '.join(T.FAILS) if T.FAILS else 'all passed'}")
    return 1 if T.FAILS else 0


if __name__ == "__main__":
    try:
        rc = main()
    finally:
        shutil.rmtree(T.TMP, ignore_errors=True)
    sys.exit(rc)
