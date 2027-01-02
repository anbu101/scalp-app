# backend/app/engine/test_late_stops.py
#
# ── LATE_STOPS_20270102 ── (TD-458) LIVE: an old stop order (GTT) that Zerodha did not take off. Who is told of it, and when does the account
# guard keep its option shut?
#   DEF-486  Timberwolf told the guard of it only when its whole trade was finished. Now from the moment on in which the exit leaves it behind.
#   DEF-492  One without a record, found when a condor is closed: the user was told, the guard was not.
#   DEF-495  The app's exit had filled a part, then the old stop order filled the whole leg: the units that are too many were nobody's, and nobody was told.
#   DEF-506  It fired while the other legs were being closed, and was taken for the ordinary stop of its leg.
#   DEF-500  It fired on an earlier day: "still OPEN" every ten minutes, and its option stayed shut for good.
#   DEF-501  Its sale WAS the exit of the trade, and the user was told of an unintended trade.
# The REAL managers on the Fleet's one Kite-shaped account. No order changes: counted here too. (TC-LSTOP-0065, the real Sphinx: snx_v1/test_sphinx_stop.py)
# Run:  python3 scripts/run_suites.py backend/app/engine/test_late_stops.py
import contextlib
import gc
import sys
import threading
import time
import types
import weakref
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "ic"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_own_stop as O                                          # noqa: E402  (sets the other paths)
from app.event_bus import alert_words as AW                        # noqa: E402
from app.execution import no_answer as NA                          # noqa: E402

K, T, F, BT, quiet, net = O.K, O.T, O.F, O.BT, O.quiet, O.net
S, P, Q, SOLD, HEDGE, T130, CONDORS = O.S, O.P, O.Q, O.SOLD, O.HEDGE, O.T130, O.CONDORS
FAILS = []
REAL_TIME, REAL_START = time, NA._start_page
SELLERS = ("IC_V2", "IC_V4", "TMA_V2", "TSG_V2", "VET_V1")


def check(name, cond, detail=""):
    print(("  PASS  " if cond else "  FAIL  ") + name + ("" if cond else f"  [{str(detail)[:1500]}]"))
    if not cond:
        FAILS.append(name)


def shut(sym):
    """Why may Tigris, Velvet and the condors not sell this option? (the reason, or None when one of them may)"""
    why = [BT.open_block(sym, sid, "SELL") for sid in SELLERS]
    return why[0] if all(why) else None


def fire(f, sym, px):
    """The price touches the stop order for a moment."""
    k = f.kite
    was = k.px[sym]
    k.set_px(sym, px)
    k.set_px(sym, was)


def fresh():
    for n in ("_KILL_NOW", "_KILL_READ", "_KILL_TRIED"):
        getattr(BT, n).clear()
    for p in BT._kill_dir().glob("*_gtt_kill.json"):
        p.unlink()
    BT.LEDGER.clear()
    BT.reset_app_orders()


def has(f, text):
    return [str(m) for m in f.crit if text in str(m)]


class Clock:
    """The module `time` on the account's clock."""
    def __init__(self, clk): self.c = clk
    def time(self): return self.c.t
    def monotonic(self): return self.c.t
    def sleep(self, s): self.c.t += max(0.0, float(s))
    def __getattr__(self, n): return getattr(REAL_TIME, n)


@contextlib.contextmanager
def on(clk):
    sys.modules["time"] = Clock(clk)
    try:
        yield
    finally:
        sys.modules["time"] = REAL_TIME


# ── DEF-486: Timberwolf ─────────────────────────────────────────────────────
def t_timberwolf():
    fresh()
    f, gid = O.timberwolf(); k = f.kite
    check("TC-LSTOP-0001 Timberwolf's trade is open and nothing closes it: its stop order is no old one", f.t2._stuck_stops() == {}, f.t2._stuck_stops())
    k.reject[HEDGE] = "no buyer"
    quiet(f.t2.kill_close, f.ts_of(13, 30))
    sent = [(o["transaction_type"], o["tradingsymbol"], o["status"]) for o in k.orders[f.n0:]]
    why = shut(SOLD)
    check("TC-LSTOP-0002 its sold option is bought back although the stop order stays armed, and the bought leg finds no buyer: nobody opens anything in the sold option from now on, Timberwolf included, and the reason names that stop order",
          f.t2.group is not None and SOLD not in net(f) and O.armed(f, gid) and why and gid in why, (net(f), why))
    check("TC-LSTOP-0003 ...its orders are the same as ever: one buy-back, one sale that is refused; the option of the bought leg is not shut by this",
          [x[:2] for x in sent] == [("BUY", SOLD), ("SELL", HEDGE)] and gid not in str(BT.LEDGER.block(HEDGE, "VET_V1", "BUY")), sent)
    for m in range(31, 40):
        quiet(f.t2.on_minute, f.ts_of(13, m), None, f.chain)
    check("TC-LSTOP-0004 ...also nine minutes later, while the bought leg is still there", f.t2.group is not None and shut(SOLD), (f.t2.group is not None, shut(SOLD)))
    K.up(f); k.reject.clear()
    k.clock.t += 60
    for m in range(40, 44):
        k.clock.t += 60
        f.t2._gtt_kill._last = 0
        quiet(f.t2.on_minute, f.ts_of(13, m), None, f.chain)
    check("TC-LSTOP-0005 ...the bought leg is sold and Zerodha takes the stop order off: the option is free again", f.t2.group is None and f.t2._gtt_kill.ids() == [] and not net(f) and shut(SOLD) is None, (net(f), shut(SOLD)))

    fresh()
    f, gid = O.timberwolf(stays=False); k = f.kite
    seen, real = [], k._new_order

    def order(s, txn, *a, **kw):
        seen.append((txn, s, dict(f.t2._stuck_stops())))
        return real(s, txn, *a, **kw)
    k._new_order = order
    quiet(f.t2.kill_close, f.ts_of(13, 30))
    check("TC-LSTOP-0006 an ordinary exit, its stop order comes off first: it never counts as an old one", seen and not [x for x in seen if x[2]] and f.t2.group is None, seen)

    fresh()
    f, gid = O.timberwolf(); k = f.kite
    seen, real = [], k._new_order
    k._new_order = order
    quiet(f.t2.kill_close, f.ts_of(13, 30))
    check("TC-LSTOP-0007 it does not come off: the guard knows before the buy-back goes out", seen and seen[0][:2] == ("BUY", SOLD) and seen[0][2] == {gid: SOLD}, seen)

    fresh()
    f, gid = O.timberwolf(stays=False); k = f.kite
    k.reject[HEDGE] = "no buyer"
    k.set_px(SOLD, 230.0)                                          # (its stop order waits at 224: it fires as the ordinary stop)
    quiet(f.t2_sweep, 3)
    check("TC-LSTOP-0008 the stop order fires as the ordinary stop of the trade and the bought leg finds no buyer: that one is used up, and shuts nothing",
          f.t2.group is not None and SOLD not in net(f) and f.t2._stuck_stops() == {} and "old stop" not in str(shut(SOLD)), (net(f), f.t2._stuck_stops(), shut(SOLD)))


def t_restart():
    """The app is started again in the middle of Timberwolf's forced exit."""
    def rows(f):
        g = f.t2.group
        return [dict(id=g["sell"]["db_id"], group_id=g["group_id"], direction="SELL", mode="LIVE", tradingsymbol=SOLD, qty=T130, entry_price=100.0, entry_ts=int(time.time()), sl=224.0, tp=10.0, sell_gtt_id=g["sell"]["gtt_id"], instrument_type="CE", condition="E1"),
                dict(id=g["hedge"]["db_id"], group_id=g["group_id"], direction="BUY", mode="LIVE", tradingsymbol=HEDGE, qty=T130, entry_price=5.0, entry_ts=int(time.time()), instrument_type="CE", condition="E1")]

    def go(held, how=None):
        fresh()
        f, gid = O.timberwolf(); k = f.kite
        rs = rows(f)
        k.net[SOLD] = held
        if how == "gone":
            k.gtts[gid]["status"] = "deleted"
        elif how == "fired":
            k.gtts[gid]["status"] = "triggered"
        elif how == "unreadable":
            k.get_gtt_status = lambda g: None
        elif how == "listed":
            BT.GttKillList("TMA_V2").add(gid, SOLD, "", watch=True)
        BT.LEDGER.clear()
        m = F.T2.TMA2TradeManager({}, F.TMA2Repo(db_path=f.t2_db), executor=f.t2.executor)
        n0 = len(k.orders)
        quiet(m.adopt_rows, rs, kite=types.SimpleNamespace(positions=lambda: {"net": None if how == "no positions" else [{"tradingsymbol": s, "quantity": q} for s, q in k.net.items()]}))
        return m, gid, len(k.orders) - n0, k
    def checks(k, ex, n):
        """The app's broker check goes through the lists of strategies that do not run."""
        for _ in range(n):
            k.clock.t += 200
            with on(k.clock):
                quiet(BT.retry_left_stops, lambda sid: ex, page=lambda sid, m, sev: said.append(m))
    said, ids = [], lambda: BT.GttKillList("TMA_V2").ids()
    m, gid, sent, k = go(0); stopped = m.disabled and m.group is None; del m
    check("TC-LSTOP-0009 the app is started again after the buy-back, before the bought leg is sold. The account does not match, so Timberwolf stops, as ever, and the app drops its manager; the stop order is still armed, and the option is shut",
          stopped and gid in str(shut(SOLD)) and sent == 0 and k.gtts[gid]["status"] == "active", (stopped, shut(SOLD), sent))
    m, gid, sent, k = go(-65); ex, n0 = m.executor, len(k.orders); stopped = m.disabled; del m
    checks(k, ex, 5)
    check("TC-LSTOP-0010 ...a part of the short is still there: the same, and nothing ever takes the stop order off, it protects that part; nobody is told anything about it", stopped and gid in str(shut(SOLD)) and sent == 0 and k.gtts[gid]["status"] == "active" and not said and len(k.orders) == n0, (shut(SOLD), sent, said))
    k.gtts[gid]["status"] = "deleted"; checks(k, ex, 2)
    check("TC-LSTOP-0014 ...the user deletes it in Kite: the option is free some minutes later", shut(SOLD) is None and ids() == [] and not said, (shut(SOLD), said))
    m, gid, sent, k = go(0); ex = m.executor; del m
    k.gtts[gid]["status"] = "triggered"; checks(k, ex, 2)
    check("TC-LSTOP-0015 ...it fires: what it bought belongs to nobody, and the option stays shut until the evening", "has fired although its trade was closed" in str(shut(SOLD)) and ids() == [], shut(SOLD))
    m, gid, sent, k = go(0, "unreadable"); ex = m.executor; del m
    first = shut(SOLD); checks(k, ex, 3)
    check("TC-LSTOP-0011 ...Zerodha does not say what became of it: shut as well, and it stays shut", gid in str(first) and gid in str(shut(SOLD)), (first, shut(SOLD)))
    out = [(how, go(0, how)[0]._gtt_kill.ids()) for how in ("gone", "fired")]
    check("TC-LSTOP-0012 ...it is gone, or has fired (the ordinary stop): it does not count", not any(x[1] for x in out), out)
    m, gid, sent, k = go(-T130, "no positions"); stopped = m.disabled; del m
    check("TC-LSTOP-0016 the positions cannot be read at the start: Timberwolf stops, as ever, and the option is shut", stopped and gid in str(shut(SOLD)), shut(SOLD))
    m, gid, sent, k = go(-T130, "listed")
    check("TC-LSTOP-0013 the app is started again and the trade is there, whole: Timberwolf goes on with it, and its stop order is no old one, also when an earlier start had put it on the list", not m.disabled and m.group and m._stuck_stops() == {} and ids() == [], (m.disabled, m._stuck_stops(), ids()))
    m = None
    real_start(rows)


def real_start(rows):
    """The same through the app's own start (_tma2_selection_loop_inner): only settings, data and the account are made up."""
    import asyncio
    import app.config.strategy_loader as SL
    import app.trading.expired_settle as XS
    from app.engine.tma2 import tma2_selection_loop as L
    fresh()
    f, gid = O.timberwolf(); k = f.kite
    rs, ex, made = rows(f), f.t2.executor, []
    k.net[SOLD] = 0
    BT.LEDGER.clear()
    now = int(time.time()); noon = now - (now + 19800) % 86400 + 13 * 3600

    class Repo(F.TMA2Repo):
        def __init__(self): super().__init__(db_path=f.t2_db)
        def open_legs(self): return [dict(r) for r in rs]

    class Signals(L.TMA2LiveSignalEngine):
        def seed_warmup(self, w): return True

    class Manager(L.TMA2TradeManager):
        def __init__(self, *a, **kw):
            super().__init__(*a, **kw); made.append(weakref.ref(self))

    async def nothing(*a, **kw): return []
    new = {(L, "get_executor_for_strategy"): lambda sid: ex, (L, "TMA2Repo"): Repo, (L, "TMA2LiveSignalEngine"): Signals, (L, "TMA2TradeManager"): Manager, (L, "write_audit_log"): lambda *a, **kw: None,
           (L, "off_gate"): types.SimpleNamespace(day_file=nothing, history=nothing), (L, "time"): types.SimpleNamespace(time=lambda: noon, sleep=time.sleep),
           (XS, "settle_tma_family"): lambda a, b, rows, **kw: rows, (SL, "load_strategy_config"): lambda sid: dict(trade_mode="POSITIONAL", trade_execution_mode="LIVE")}
    old = {at: getattr(*at) for at in new}
    kite = types.SimpleNamespace(positions=lambda: {"net": [{"tradingsymbol": s, "quantity": q} for s, q in k.net.items()]})
    try:
        for at, v in new.items():
            setattr(*at, v)
        quiet(lambda: asyncio.run(L._tma2_selection_loop_inner(types.SimpleNamespace(get_kite=lambda: kite))))
    finally:
        for at, v in old.items():
            setattr(*at, v)
    gc.collect()
    check("TC-LSTOP-0017 the same through the app's own start: the manager is gone afterwards, and the option is shut all the same", len(made) == 1 and made[0]() is None and gid in str(shut(SOLD)) and k.gtts[gid]["status"] == "active", (made, shut(SOLD)))


# ── DEF-492: one without a record; one that came late ───────────────────────
def t_sweep():
    for sid, name in CONDORS:
        fresh()
        f = K.overnight(sid); k = f.kite
        ghost = str(k._gtt(S, Q, 137.75, "BUY", 1.05))             # it arrived at Zerodha, its answer did not reach the app
        K.down(f, only=ghost)
        quiet(f.ic.premarket_cancel_gtts)
        f.crit.clear(); f.alerts.clear()
        with on(k.clock):
            quiet(f.ic.morning_square_off)
        told = [m for c, m in f.alerts if "still armed after the position closed" in m]
        check(f"TC-LSTOP-0020 {name} is closed at 09:16 and finds a stop order that it has no record of; it does not come off. The user is asked once to delete it, as ever, and now its option is shut too",
              len(told) == 1 and len(has(f, ghost)) == 1 and f.ic._gtt_kill.ids() == [ghost] and ghost in str(shut(S)), (f.alerts, f.crit, f.ic._gtt_kill.ids(), shut(S)))
        n = len(f.crit)
        with on(k.clock):
            for _ in range(5):
                k.clock.t += 60; quiet(f.ic._gtt_kill_retry)
            early = f.crit[n:]
            for _ in range(7):
                k.clock.t += 60; quiet(f.ic._gtt_kill_retry)
            late = f.crit[n:]
            new = O.at_0918(f)
            went = O.legs(f).get("L1")
            K.up(f); k.clock.t += 60; quiet(f.ic._gtt_kill_retry)
        check(f"TC-LSTOP-0021 {name}: ...not again in the next five minutes; after ten, like every old stop order on the list", not early and len(late) == 1 and "STILL ARMED" in str(late[0]), (early, late))
        check(f"TC-LSTOP-0022 {name}: ...its next condor sells the next strike; once Zerodha has taken the stop order off, the list is empty", new and went == T.X and f.ic._gtt_kill.ids() == [] and k.gtts[ghost]["status"] == "deleted", (new, went, f.ic._gtt_kill.ids()))

    fresh()
    f = K.overnight("IC_V2"); k = f.kite
    ghost = str(k._gtt(S, Q, 137.75, "BUY", 1.05))
    BT.LEDGER.register("VET_V1", lambda: {S: -130}); k.net[S] -= 130
    f.keep = BT.LEDGER._providers["VET_V1"]
    quiet(f.ic.premarket_cancel_gtts); quiet(f.ic.morning_square_off)
    check("TC-LSTOP-0023 Velvet is short of the same option: the stop order can be Velvet's own, so it is not touched and not put on the list (as before)", k.gtts[ghost]["status"] == "active" and ghost not in f.ic._gtt_kill.ids(), f.ic._gtt_kill.ids())


def t_was_it_the_stop():
    """A correct exit by the stop order itself, seen late: no message about an unintended trade, nothing shut (found by the review of the first version)."""
    def told(f): return has(f, "TRIGGERED") + has(f, "too many")
    for sid, name in CONDORS:
        out = []
        for how in ("tick", "EOD"):
            for n in range(4):
                fresh()
                f = K.condor(sid, freeze=130); k = f.kite
                f.crit.clear(); k.set_px(S, 140.0); k.unnamed = n
                quiet(T.tick, f, "L1", 140.0) if how == "tick" else quiet(f.ic.force_square_off_all, "EOD")
                out.append((how, n, net(f).get(S, 0), T.leg(f, "L1").state, told(f), shut(S)))
        check(f"TC-LSTOP-0024 {name}: a leg with two stop orders, both fire, and Zerodha names their orders some looks later: closed, nobody is told of too many, nothing is shut", all(x[2:] == (0, "CLOSED", [], None) for x in out), out)
        out = []
        for n in (0, 1, 2, 6):
            fresh()
            f = K.condor(sid); k = f.kite
            K.down(f, blind=True); k.set_px(S, 140.0); k.set_px(S, 100.0); f.crit.clear()
            real = f.ic._gtt_leftovers_to_kill

            def back(real=real, f=f, k=k, n=n):
                if "got" not in f.__dict__ and not any(x.state == "OPEN" for x in f.ic.current_group().legs.values()):
                    f.got = 1; K.up(f); k.unnamed = n
                return real()
            f.ic._gtt_leftovers_to_kill = back
            quiet(f.ic.force_square_off_all, "EOD")
            for _ in range(4):
                k.clock.t += 30; f.ic._gtt_kill._last = 0; quiet(f.ic._gtt_kill_retry)
            out.append((n, net(f), T.leg(f, "L1").exit_price, told(f), shut(S), f.ic._gtt_kill.ids()))
        check(f"TC-LSTOP-0025 {name}: a forced exit while the list of stop orders cannot be read, and the stop order was the exit; Zerodha names its order some looks later: no message, nothing shut, nothing left on the list",
              all(x[1:] == ({}, 140.0, [], None, []) for x in out), out)
    out = []
    for n in (0, 1, 2, 4):
        fresh()
        f, gid = O.timberwolf(stays=False); k = f.kite
        K.down(f, blind=True); k.set_px(SOLD, 230.0); k.set_px(SOLD, 200.0); f.crit.clear()
        real = f.t2._gtt_leftover_to_kill

        def back(g, real=real, f=f, k=k, n=n):
            K.up(f); k.unnamed = n
            return real(g)
        f.t2._gtt_leftover_to_kill = back
        quiet(f.t2.kill_close, f.ts_of(13, 30))
        for _ in range(4):
            k.clock.t += 60; f.t2._gtt_kill._last = 0; quiet(f.t2._gtt_kill_retry)
        out.append((n, net(f), f.t2.group, told(f), shut(SOLD), f.t2._gtt_kill.ids()))
    check("TC-LSTOP-0026 Timberwolf, the same", all(x[1:] == ({}, None, [], None, []) for x in out), out)


# ── DEF-495: both have filled ───────────────────────────────────────────────
OVER = "have both filled"


def t_both_filled():
    for sid, name in CONDORS:
        fresh()
        f = K.condor(sid); k = f.kite
        gid = K.stop_of(f, "L1")
        K.down(f, only=gid)
        k.partial_once[S], k.modify_ok = 65, False
        quiet(f.ic._flatten_live, T.leg(f, "L1"), reason="SL", force=True)
        k.modify_ok = True
        fire(f, S, 140.0)
        K.up(f); k.clock.t += 30; f.crit.clear()
        n0 = len(k.orders)
        quiet(f.ic._flatten_live, T.leg(f, "L1"), reason="SL", force=True)
        said = has(f, OVER)
        check(f"TC-LSTOP-0030 {name}: the exit has bought back 65 of 195, then the old stop order buys 195. The user is told once that 65 are too many and what to do, and no order goes out for them",
              k.net[S] == 65 and len(said) == 1 and "65 too many were bought" in said[0] and "SELL 65" in said[0] and len(k.orders) == n0, (k.net[S], f.crit, len(k.orders) - n0))
        quiet(f.ic.force_square_off_all, reason="EOD")
        for _ in range(3):
            k.clock.t += 30; quiet(f.ic._gtt_kill.retry, f.ic.executor, force=True)
        check(f"TC-LSTOP-0031 {name}: ...the whole condor is closed: nobody opens anything in that option, and the user hears of it only once", OVER in str(shut(S)) and len(has(f, OVER)) == 1 and net(f) == {S: 65}, (shut(S), f.crit, net(f)))
        k.net[S] = 0
        check(f"TC-LSTOP-0032 {name}: ...until the evening, also when the user has sold them; the next option is free", OVER in str(shut(S)) and shut(T.X) is None, (shut(S), shut(T.X)))

        fresh()
        f = K.condor(sid); k = f.kite
        k.partial_once[S] = 65
        quiet(f.ic.force_square_off_all, reason="EOD")
        check(f"TC-LSTOP-0033 {name}: an exit that fills in two parts, 195 in all: nothing is too much, nobody is told, nothing is shut", not net(f) and not has(f, OVER) and shut(S) is None, (net(f), f.crit, shut(S)))

    fresh()
    f, gid = O.timberwolf(); k = f.kite
    k.partial_once[SOLD], k.modify_ok = 65, False
    quiet(f.t2.kill_close, f.ts_of(13, 30))
    k.modify_ok = True
    fire(f, SOLD, 230.0)
    for m in range(31, 40):
        quiet(f.t2.on_minute, f.ts_of(13, m), None, f.chain)
    check("TC-LSTOP-0034 Timberwolf, the same: 65 too many. Its own comparison with the account tells the user, as before, and now the option is shut",
          net(f) == {SOLD: 65} and f.t2.group is None and has(f, "broker net qty 65, expected 0") and not has(f, OVER) and OVER in str(shut(SOLD)), (net(f), f.crit, shut(SOLD)))
    said = AW._said([{"id": 1, "ts": 1000.0, "event_type": "ALERT", "strategy_id": "IC_V2", "symbol": "", "side": None, "mode": "live", "entry_price": None, "exit_price": None, "pnl": None, "severity": "error", "code": "",
                      "message": f"IC_V2: {S} (L1): the app's exit and the old stop order (GTT) have both filled. 65 too many were bought, and no strategy knows of them. Look under Positions in Kite and SELL 65 of it there once."}], False)
    check("TC-LSTOP-0035 a standard user reads it in plain words: close the new position in Kite", said and "close that there" in str(said[0]), said)


def looks(f, mgr, n=4, dt=30):
    """The next tries of the list, on the account's clock."""
    with on(f.kite.clock):
        for _ in range(n):
            f.kite.clock.t += dt
            mgr._gtt_kill._last = 0
            quiet(mgr._gtt_kill_retry)


def behind(k, secs):
    """Zerodha's positions are some seconds behind its orders."""
    past, real = [(k.clock.t, dict(k.net))], k.tick

    def tick():
        out = real()
        if past[-1][1] != k.net:
            past.append((k.clock.t, dict(k.net)))
        return out
    k.tick = tick
    k.get_open_positions_or_none = lambda: [{"tradingsymbol": s, "quantity": q} for s, q in ([n for at, n in past if at <= k.clock.t - secs] or [past[0][1]])[-1].items() if q]


# ── DEF-506: it fires while the other legs are still being closed ───────────
def t_in_the_middle():
    for sid, name in CONDORS:
        fresh()

        def before(f, g1, g2):
            real = f.kite._new_order

            def order(s, txn, *a, **kw):
                if s == P and kw.get("src", "APP") == "APP" and not f.__dict__.get("done"):
                    f.done = True
                    fire(f, S, 140.0)
                return real(s, txn, *a, **kw)
            f.kite._new_order = order
        f, g1, g2 = O.morning(sid, before=before); k = f.kite
        for v in f.ic._gtt_kill._items.values():                  # (the morning ran on the computer's clock, the looks run on the account's)
            v.pop("seen", None); v.pop("wait", None)
        looks(f, f.ic, 1); early = has(f, "unintended trade"), shut(S)
        looks(f, f.ic)
        told = has(f, "unintended trade")
        check(f"TC-LSTOP-0040 {name} at 09:16: the sold call is bought back, its old stop order stays armed and fires while the put is being bought back: 195 calls that nobody knows of. Its option is shut at once; the user is told once, when the account has shown it twice, a minute apart",
              not early[0] and early[1] and net(f).get(S) == Q and len(told) == 1 and g1 in told[0] and shut(S), (net(f), f.crit, shut(S)))
        new = O.steps(f, (40, lambda: K.up(f)))
        check(f"TC-LSTOP-0041 {name}: ...its next condor sells the next strike, and holds what it believes to hold", new and O.legs(f).get("L1") == T.X and net(f).get(T.X) == -Q, (O.legs(f), net(f)))

        fresh()
        f = K.condor(sid); k = f.kite
        gid = K.stop_of(f, "L1")
        k.set_px(S, 140.0)
        quiet(f.icmon._sweep)
        quiet(f.ic.force_square_off_all, "EOD")
        f.ic._gtt_kill._last = 0
        quiet(f.ic._gtt_kill_retry)
        check(f"TC-LSTOP-0042 {name}: the ordinary stop of a leg fires, and the rest is closed later: nobody is told of an unintended trade", not has(f, "unintended trade") and not net(f) and shut(S) is None, (f.crit, net(f), shut(S)))

        fresh()
        f = K.condor(sid); k = f.kite
        gid = K.stop_of(f, "L1")
        K.down(f, only=gid)
        k.reject[S] = "margin"
        quiet(f.ic._flatten_live, T.leg(f, "L1"), reason="SL", force=True)
        k.reject.clear(); fire(f, S, 140.0); k.clock.t += 30
        quiet(f.ic.force_square_off_all, "EOD")
        f.ic._gtt_kill._last = 0
        quiet(f.ic._gtt_kill_retry)
        check(f"TC-LSTOP-0043 {name}: the forced exit was refused and the old stop order then closed the leg. The app books it as the exit: no message about an unintended trade, nothing is shut",
              not net(f) and not has(f, "unintended trade") and not has(f, OVER) and shut(S) is None, (net(f), f.crit, shut(S)))

    fresh()
    f, gid = O.timberwolf(); k = f.kite
    real = k._new_order

    def order(s, txn, *a, **kw):
        if s == HEDGE and not f.__dict__.get("done"):
            f.done = True
            fire(f, SOLD, 230.0)
        return real(s, txn, *a, **kw)
    k._new_order = order
    quiet(f.t2.kill_close, f.ts_of(13, 30))
    looks(f, f.t2)
    check("TC-LSTOP-0044 Timberwolf: its old stop order fires while the bought leg is being sold: the user is told once, and the option is shut", net(f) == {SOLD: T130} and len(has(f, "unintended trade")) == 1 and shut(SOLD), (net(f), f.crit, shut(SOLD)))

    def last_order(f, mgr, close, sym, px, late=0, named=0, back=True):
        """Its old stop order fires with the last order of the close. The positions are `late` seconds behind, Zerodha names its order `named` looks later."""
        k = f.kite
        behind(k, late)
        real = k._new_order

        def order(s, txn, *a, **kw):
            out = real(s, txn, *a, **kw)
            if kw.get("src", "APP") == "APP" and not [q for s2, q in k.net.items() if q] and not f.__dict__.get("done"):
                f.done, k.unnamed = True, named
                was = k.px[sym]
                k.set_px(sym, px)
                if back:
                    k.set_px(sym, was)
            return out
        k._new_order = order
        f.crit.clear()
        with on(k.clock):
            quiet(close)
        f.early = shut(sym)
        looks(f, mgr, 14, 12)
        return [o["status"] for o in k.orders if o["src"] == "GTT"]
    cases = [(name, S, lambda sid=sid: K.condor(sid), lambda f: f.ic, lambda f: f.ic.force_square_off_all(reason="EOD"), 140.0, 170.0, 100.0, Q) for sid, name in CONDORS]
    cases.append(("Timberwolf", SOLD, lambda: O.timberwolf()[0], lambda f: f.t2, lambda f: f.t2.kill_close(f.ts_of(13, 30)), 230.0, 300.0, 200.0, T130))
    for name, sym, make, mgr, close, hit, gap, calm, q in cases:
        out = []
        for late in (0, 0.5, 2, 20, 40):
            fresh(); f = make()
            if name != "Timberwolf":
                K.down(f, only=K.stop_of(f, "L1"))
            last_order(f, mgr(f), lambda: close(f), sym, hit, late=late)
            out.append((late, net(f), len(has(f, "unintended trade")), bool(f.early), bool(shut(sym))))
        check(f"TC-LSTOP-0045 {name}: the old stop order fires with the last order of the close, and Zerodha's positions are up to 40 seconds behind: told once, and shut from the first moment", all(x[1:] == ({sym: q}, 1, True, True) for x in out), out)
        out = []
        for named in (0, 1, 2, 5):
            fresh(); f = make()
            if name != "Timberwolf":
                K.down(f, only=K.stop_of(f, "L1"))
            st = last_order(f, mgr(f), lambda: close(f), sym, gap, named=named, back=False)
            f.kite.set_px(sym, calm)
            out.append((named, st, net(f), len(has(f, "a resting order of the fired stop GTT")), has(f, "unintended trade"), mgr(f)._gtt_kill.ids(), shut(sym)))
        check(f"TC-LSTOP-0046 {name}: it fires past its limit, its order waits, and Zerodha names it some looks later: the app takes that order off and says so, as before; the price comes back, and nothing is bought", all(x[1:] == (["CANCELLED"], {}, 1, [], [], None) for x in out), out)


# ── DEF-500: it fired on an earlier day ─────────────────────────────────────
def t_yesterday():
    def evening(who, dated=True, clean=False, spent=False, today=False):
        """It goes off after the last try of the day. -> the next morning, 09:20: (the account, its list, one try, the option)"""
        fresh()
        if who == "TMA_V2":
            f, gid = O.timberwolf(); quiet(f.t2.kill_close, f.ts_of(13, 30)); sym = SOLD
            fire(f, sym, 230.0)
        else:
            f, gid, _ = O.morning(who); sym = S
            fire(f, sym, 140.0)
        k = f.kite
        K.up(f)
        t0 = datetime.fromtimestamp(k.clock.t, BT._IST).replace(hour=15, minute=0).timestamp()
        k.clock.t, stamp, rows = t0, datetime.fromtimestamp(t0, BT._IST).strftime("%Y-%m-%d %H:%M:%S"), k._gtt_rows
        if dated:
            k._gtt_rows = lambda: [dict(g, updated_at=stamp) for g in rows()]
        k.orders = type(k.orders)()
        k.clock.t += 600 if today else 18.3 * 3600
        if clean:
            k.net[sym] = 0
        fresh()
        kl = BT.GttKillList(who)
        for g in kl.ids():
            kl.drop(g)
        kl.add(gid, sym, "exit", spent=spent)
        f.said = []
        ex = f.t2.executor if who == "TMA_V2" else f.ic.executor

        def tries(n):
            with on(k.clock):
                for _ in range(n):
                    k.clock.t += 60
                    quiet(kl.retry, ex, page=lambda m, sev="error": f.said.append(m), force=True)
        return f, kl, tries, sym
    for who, name in CONDORS + (("TMA_V2", "Timberwolf"),):
        f, kl, tries, sym = evening(who)
        tries(1); one = list(f.said); tries(60)
        check(f"TC-LSTOP-0050 {name}'s old stop order fired yesterday, and its units are in the account. The user is told once, with the day, that it may have opened a position; it leaves the list, and the option is shut",
              len(one) == 1 and f.said == one and "has TRIGGERED on 20" in one[0] and "still OPEN" not in one[0] and kl.ids() == [] and shut(sym), (f.said, kl.ids(), shut(sym)))
        f, kl, tries, sym = evening(who, clean=True)
        tries(61)
        check(f"TC-LSTOP-0051 {name}: ...nothing of it is in the account any more: told once all the same, and the option is free", len(f.said) == 1 and kl.ids() == [] and shut(sym) is None, (f.said, kl.ids(), shut(sym)))
    f, kl, tries, sym = evening("IC_V2", spent=True)
    tries(61)
    check("TC-LSTOP-0052 the ordinary stop of a leg that fired yesterday: it leaves the list, and nobody is told", not f.said and kl.ids() == [] and shut(sym) is None, (f.said, kl.ids()))
    f, kl, tries, sym = evening("IC_V2", dated=False)
    tries(3)
    check("TC-LSTOP-0053 Zerodha names no day: as before, the app says that the order may still be open, and keeps it on the list", len(f.said) == 1 and "still OPEN" in f.said[0] and len(kl.ids()) == 1, (f.said, kl.ids()))
    f, kl, tries, sym = evening("IC_V2", today=True)
    tries(3)
    check("TC-LSTOP-0054 it fired today and the list of orders does not show its order yet: as before too", len(f.said) == 1 and "still OPEN" in f.said[0] and len(kl.ids()) == 1, (f.said, kl.ids()))


# ── DEF-501: its sale was the exit ──────────────────────────────────────────
def t_was_the_exit():
    def fired(take=None, wait=None, left=0, **how):
        fresh()
        f = K.condor(); k = f.kite
        quiet(f.ic.force_square_off_all, "EOD")
        gid = str(k._gtt(S, Q, 90.0, "SELL", 1.05))
        k.net[S] = Q
        kl = BT.GttKillList("SNX_V1")
        kl.add(gid, S, "it could not be taken off before the sale", **how)
        k.gtts[gid]["trigger"] = 9999.0
        k.set_px(S, k.px[S])
        oid = str((((k.gtts[gid]["orders"][0].get("result") or {}).get("order_result")) or {}).get("order_id"))
        assert k.gtts[gid]["status"] == "triggered" and k.net[S] == 0 and oid, (k.gtts[gid], k.net[S])
        if take:
            BT.claim_orders([oid])
            if take[0]:
                BT.note_order_owner(oid, *take)
        k.net[S] = left
        kl.trade_open = wait
        f.said = []

        def tries(n, dt=60):
            with on(k.clock):
                for _ in range(n):
                    k.clock.t += dt
                    quiet(kl.retry, f.ic.executor, page=lambda m, sev="error": f.said.append(m), force=True)
        return f, kl, tries
    f, kl, tries = fired(("SNX_V1", False))
    tries(3)
    check("TC-LSTOP-0060 an old stop order has sold, and the app has booked that sale as the exit of this very trade: nobody is told of an unintended trade, it leaves the list, and the option is free", not f.said and kl.ids() == [] and "has fired" not in str(BT.open_block(S, "SNX_V1", "BUY")), (f.said, kl.ids()))
    f, kl, tries = fired(("EMC_V1", False), left=-65)
    tries(3)
    check("TC-LSTOP-0061 ANOTHER strategy has taken that order for its exit, and its leg was smaller: 65 are left over, so the user is told, as before", len(f.said) == 1 and "unintended trade" in f.said[0] and kl.ids() == [], (f.said, kl.ids()))
    f, kl, tries = fired()
    tries(3)
    check("TC-LSTOP-0062 nobody has booked it: the user is told, as before", len(f.said) == 1 and "unintended trade" in f.said[0], f.said)
    f, kl, tries = fired(wait=lambda gid: True)
    tries(9); early, block = list(f.said), BT.open_block(S, "SNX_V1", "BUY"); tries(4)
    check("TC-LSTOP-0063 its trade is still open and may book that sale in a moment: the message waits, the option is shut meanwhile; after ten minutes the user is told all the same", not early and block and len(f.said) == 1 and "unintended trade" in f.said[0], (early, block, f.said))

    f, kl, tries = fired(("", False))
    tries(3)
    check("TC-LSTOP-0066 the app has booked it, nobody wrote down for whom (Icarus, Icefield, Timberwolf), and the account holds nothing that is not in the books: nobody is told", not f.said and kl.ids() == [] and "has fired" not in str(BT.open_block(S, "SNX_V1", "BUY")), (f.said, kl.ids()))
    f, kl, tries = fired(("", False), left=-65)
    tries(3)
    check("TC-LSTOP-0067 ...65 are left over: the user is told", len(f.said) == 1 and "unintended trade" in f.said[0], (f.said, kl.ids()))
    f, kl, tries = fired(("", False), left=-65)
    mine = lambda: {S: -65}                                         # noqa: E731  (the guard holds it weakly: kept here)
    BT.LEDGER.register("SNX_V1", mine)
    tries(3)
    check("TC-LSTOP-0071 ...those 65 are the strategy's own, in its books: nobody is told", not f.said and kl.ids() == [], (f.said, kl.ids()))
    BT.LEDGER.unregister("SNX_V1")
    f, kl, tries = fired(("", False))
    tries(1); f.kite.net[S] = -65; early = list(f.said); tries(1)
    check("TC-LSTOP-0076 ...nothing left over at the first look, 65 a minute later (Zerodha's positions were behind): the user is told", not early and len(f.said) == 1 and "unintended trade" in f.said[0], (early, f.said))
    f, kl, tries = fired(look=True, spent=True)
    tries(1); wait = kl.ids(), BT.open_block(S, "SNX_V1", "BUY"); tries(1)
    check("TC-LSTOP-0068 it fired into a leg that is closed, and the account holds nothing of it, twice, a minute apart: it was the exit, nobody is told; shut until then", wait[0] and wait[1] and not f.said and kl.ids() == [] and BT.open_block(S, "SNX_V1", "BUY") is None, (f.said, kl.ids()))
    f, kl, tries = fired(left=-Q, look=True, spent=True)
    tries(2)
    check("TC-LSTOP-0069 ...the account holds its units, twice: the user is told", len(f.said) == 1 and "unintended trade" in f.said[0] and BT.open_block(S, "SNX_V1", "BUY"), (f.said, kl.ids()))
    f, kl, tries = fired(left=-Q, look=True, spent=True)
    real, BT.lots_left = BT.lots_left, lambda *a, **kw: None
    try:
        tries(9); early, block = list(f.said), BT.open_block(S, "SNX_V1", "BUY"); tries(4)
    finally:
        BT.lots_left = real
    check("TC-LSTOP-0070 ...the account cannot be read: the message waits and the option is shut; after ten minutes the user is told all the same", not early and block and len(f.said) == 1 and "unintended trade" in f.said[0], (early, block, f.said))

    f, kl, tries = fired(left=65, look=True, spent=True)
    tries(3, 12); f.kite.net[S] = 0; tries(2)
    check("TC-LSTOP-0072 ...another strategy's exit is under way at the first looks (its book is behind), and a minute later all is well: nobody is told", not f.said and kl.ids() == [], (f.said, kl.ids()))
    f, kl, tries = fired(left=-Q, look=True, spent=True)
    tries(1); f.kite.gtts[kl.ids()[0]]["status"] = "deleted"; tries(2)
    check("TC-LSTOP-0073 ...the fired stop order disappears from Zerodha's list between the two looks: the user is told all the same", len(f.said) == 1 and "unintended trade" in f.said[0] and BT.open_block(S, "SNX_V1", "BUY"), (f.said, kl.ids()))
    f, kl, tries = fired(wait=lambda gid: True)
    tries(2); f.kite.gtts[kl.ids()[0]]["status"] = "deleted"; kl.trade_open = None; tries(1)
    check("TC-LSTOP-0074 the same while its trade is still open, and then the trade is over: the user is told", len(f.said) == 1 and "unintended trade" in f.said[0], (f.said, kl.ids()))
    f, kl, tries = fired(left=-Q, look=True, spent=True)
    ex, kl, real, BT.lots_left = f.ic.executor, None, BT.lots_left, lambda *a, **kw: None
    try:
        for _ in range(8):
            f.kite.clock.t += 200
            with on(f.kite.clock):
                quiet(BT.retry_left_stops, lambda sid: ex, page=lambda sid, m, sev: f.said.append(m))
    finally:
        BT.lots_left = real
    check("TC-LSTOP-0075 ...its strategy does not run, and the account cannot be read: the user is told after ten minutes as well", len(f.said) == 1 and "unintended trade" in f.said[0] and BT.GttKillList("SNX_V1").ids() == [], f.said)

    f, kl, tries = fired(left=-Q, look=True, spent=True)
    tries(1); f.kite.net[S] = 0; f.kite.clock.t += 17 * 3600; tries(1); first = list(f.said); tries(2)
    check("TC-LSTOP-0077 ...its units are there at the first look, the app is off for the night, and in the morning the user has sold them: nobody is told of an unintended trade, and the option is free", not first and not f.said and kl.ids() == [] and BT.open_block(S, "SNX_V1", "BUY") is None, (first, f.said, kl.ids()))
    f, kl, tries = fired(left=-Q, look=True, spent=True)
    with on(f.kite.clock):
        for i in range(2):
            f.kite.clock.t += 20; quiet(kl.retry, f.ic.executor, page=lambda m, sev="error": f.said.append(m), force=True)
        f.kite.net[S] = 0; f.kite.clock.t += 17 * 3600
        for i in range(4):
            f.kite.clock.t += 26; quiet(kl.retry, f.ic.executor, page=lambda m, sev="error": f.said.append(m), force=True)
    check("TC-LSTOP-0080 ...the same after two looks in the evening, and with looks every 26 seconds in the morning", not f.said and kl.ids() == [] and BT.open_block(S, "SNX_V1", "BUY") is None, (f.said, kl.ids()))
    f, kl, tries = fired(left=-Q, look=True, spent=True)
    real_settle = BT.GttKillList._settle_fired
    BT.GttKillList._settle_fired = staticmethod(lambda ex, gid, log, sent=None: ([], None))      # (the list of stop orders cannot be read at this moment)
    try:
        tries(1)
    finally:
        BT.GttKillList._settle_fired = staticmethod(real_settle)
    kept = kl.ids() != [] and bool(BT.open_block(S, "SNX_V1", "BUY")); tries(3)
    check("TC-LSTOP-0081 ...Zerodha's list fails for one moment at the first look: it stays on the list and the option shut; the user is told once", kept and len(f.said) == 1 and "TRIGGERED" in f.said[0], (kept, f.said, kl.ids()))
    f, kl, tries = fired(left=-Q, look=True, spent=True)
    real, BT.fired_before_today = (BT.fired_before_today, BT.GttKillList._settle_fired), lambda *a, **kw: "2027-01-01"
    BT.GttKillList._settle_fired = staticmethod(lambda ex, gid, log, sent=None: (["OLD"], None))      # (yesterday's order is in no list any more: it seems to wait)
    try:
        tries(3)
    finally:
        BT.fired_before_today, BT.GttKillList._settle_fired = real[0], staticmethod(real[1])
    check("TC-LSTOP-0078 ...it fired yesterday and its units are in the account: the user is told once, with the day, and the option stays shut", len(f.said) == 1 and "TRIGGERED on 2027-01-01" in f.said[0] and kl.ids() == [] and BT.open_block(S, "SNX_V1", "BUY"), (f.said, kl.ids()))

    def beside(kl, did):
        """An exit adds a stop order to the same list at this very moment."""
        th = threading.Thread(target=lambda: kl.add(str(900 + len(did)), "OTHER"), daemon=True)
        th.start(); th.join(5)
        did.append(not th.is_alive())
    out = []
    for how in (dict(look=True, spent=True), dict(take=("", False))):
        f, kl, tries = fired(left=-Q, **how)
        did, real = [], BT.lots_left
        BT.lots_left = lambda *a, **kw: (beside(kl, did), real(*a, **kw))[1]
        try:
            tries(1)
            with on(f.kite.clock):
                f.kite.clock.t += 60
                quiet(kl.retry, f.ic.executor, page=lambda m, sev="error": beside(kl, did) if "unintended" in m else None, force=True)
        finally:
            BT.lots_left = real
        out.append(did)
    check("TC-LSTOP-0079 an exit never waits for the list while the app asks Zerodha what is in the account, nor while the message goes out", all(len(d) >= 1 and all(d) for d in out) and len(out[0]) == 3, out)

    def broken(gid):
        raise RuntimeError("no answer")
    f, kl, tries = fired(wait=broken)
    tries(1)
    check("TC-LSTOP-0064 that question fails: the user is told at once", len(f.said) == 1, f.said)


if __name__ == "__main__":
    for fn in (t_timberwolf, t_restart, t_sweep, t_was_it_the_stop, t_both_filled, t_in_the_middle, t_yesterday, t_was_the_exit):
        print(f"── {fn.__name__}")
        NA._start_page = lambda fn: fn()                           # (the messages at once; that they have a thread of their own is test_own_stop.py's)
        try:
            fn()
        except Exception as e:
            import traceback
            traceback.print_exc()
            FAILS.append(f"{fn.__name__} raised {e!r}")
        finally:
            NA._start_page = REAL_START
            sys.modules["time"] = REAL_TIME
            K.unwatch()
    if FAILS:
        print(f"\n{len(FAILS)} FAILED: {FAILS}")
        sys.exit(1)
    print("\nALL LATE-STOP CHECKS PASSED")
