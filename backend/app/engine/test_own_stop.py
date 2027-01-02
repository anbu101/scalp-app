# backend/app/engine/test_own_stop.py
#
# ── OWN_STOP_20270102 ── (TD-453) LIVE, and Zerodha's stop-order service is down: a strategy closes a trade by force, its stop order (GTT)
# cannot be taken off and stays armed; the user is told to delete it in Kite.
#   DEF-467  The account guard kept only the OTHER strategies out of that option. Icarus, Icefield and Timberwolf opened their own next trade
#            there, and the old stop order would have closed it. It now counts for its own strategy too: the next strike is taken.
#   DEF-468  The message about it went out before the exit order, which waited for Telegram (up to 10 seconds for each channel), and the
#            second short waited for the messages of the first. Now the exit comes first, and the message has a thread of its own.
# The REAL condor manager and engine, the REAL Timberwolf and the REAL order layer on the Fleet's one Kite-shaped account (the helpers of
# ic/test_ic_stuck_stop.py and ic/test_ic_same_strike.py).
#   TC-STRK-0386…0394, 0429  the condor's entry at 09:18, through its real engine
#   TC-STRK-0421…0425, 0446  from the close at 09:16 until then the engine tries its old stop orders again, and nothing holds up the entry
#   TC-STRK-0430…0433, 0448  an old stop order fires (DEF-494): nobody opens anything in that option until the evening
#   TC-STRK-0395…0398  its adjustment buy, and Icefield's second condor
#   TC-STRK-0399…0400  Timberwolf
#   TC-STRK-0401…0403  the order layer, for every strategy that keeps a list of its old stop orders
#   TC-STRK-0404…0416, 0427, 0428, 0447  the exit first, then the message: the condors, Timberwolf; the messages keep their order
#   TC-STRK-0417…0420, 0426  the bell in the app gets each of these messages too, not only the phone; the Fleet Monitor gets each of them once
# Run:  python3 scripts/run_suites.py backend/app/engine/test_own_stop.py
import contextlib
import importlib.util
import sys
import threading
import time
import types
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "ic"))

import test_ic_stuck_stop as K                                     # noqa: E402  (sets the other paths)
from app.engine.ic import ic_engine as IE                          # noqa: E402
from app.engine.ic.ic_live_core import G_CLOSED, L_CLOSED, L_OPEN  # noqa: E402
from app.config import account_bindings as AB                       # noqa: E402
from app.event_bus import inapp_events as BELL                      # noqa: E402
from app.execution import no_answer as NA                          # noqa: E402
from app.monitor import tap as TAP                                 # noqa: E402
from app.utils import market_hours as MH                           # noqa: E402

T, BT, ICM = K.T, K.BT, K.ICM
F, A, T2 = T.F, T.A, T.F.T2
FAILS = T.FAILS
check, quiet, S, P, Q = T.check, T.quiet, T.S, T.P, T.Q
X, X2 = T.X, F.sym(24800, "PE")                                    # the next strikes under the condor's cap of 100: 25450 CE and 24800 PE, both @60
W, W2 = T.W, F.W_IC_PE                                             # its two bought legs
RULE, NEXT = {"L1": S, "L2": P, "L3": W, "L4": W2}, {"L1": X, "L2": X2, "L3": W, "L4": W2}
CONDORS = (("IC_V2", "Icarus"), ("IC_V4", "Icefield"))


def net(f):
    return {s: q for s, q in f.kite.net.items() if q}


def legs(f):
    return {i: a.symbol for i, a in f.ic.current_group().legs.items() if a.state == L_OPEN}


def armed(f, *gids):
    return all(f.kite.gtts[g]["status"] == "active" for g in gids)


# ── the condor at 09:18 ─────────────────────────────────────────────────────
def morning(sid, only=None, before=None):
    """Monday 09:16: Friday's condor is closed by force, and its stop orders do not come off (only: this one). -> (the account, both of them)"""
    f = K.overnight(sid)
    g1, g2 = K.stop_of(f, "L1"), K.stop_of(f, "L2")
    K.down(f, only=g1 if only == "L1" else None)
    quiet(f.ic.premarket_cancel_gtts)
    if before:
        before(f, g1, g2)
    assert quiet(f.ic.morning_square_off) == 0 and f.ic.current_group().state == G_CLOSED, (f.ic_legs(), f.crit)
    return f, g1, g2


@contextlib.contextmanager
def engine(f, mode="LIVE"):
    """The REAL engine of the condor over the account's prices. -> it, and its settings"""
    k, chain = f.kite, f.ic._chain_provider
    f.ic.set_carry_hold(False)
    ICM._latch_path(f.ic.strategy_id).unlink(missing_ok=True)      # (Friday's entry; that file goes by the computer's date)
    eng = IE.ICEngine(f.ic, types.SimpleNamespace(get_data_kite=lambda: k, is_data_ready=lambda: True, is_ready=lambda: True, get_kite=lambda: k))
    f.ic.attach_chain_provider(chain)                              # (the engine has put its own there)
    expiry, ce, pe, tokens = chain()
    cfg = dict(ICM.load_strategy_config(f.ic.strategy_id), trade_execution_mode=mode, entry_time="09:18", adjust_open_drop_pct=0)
    stubs = {"now_ist": lambda: f.now, "snapshot_weekly_chain": lambda *a, **kw: (expiry, [1], {"x": 1.0}), "build_chain_candidates": lambda rows, ltps: (ce, pe, tokens),
             "load_strategy_config": lambda sid: cfg, "load_strategy_config_ex": lambda sid: (cfg, False), "resolve_execution_mode": lambda sid: (mode, False),
             "warm_list": lambda: None, "write_audit_log": lambda m, *a, **kw: f.log.append(str(m))}
    real, is_open = {n: getattr(IE, n) for n in stubs}, MH.is_market_open
    f.log, log = [], ICM.write_audit_log
    for n, v in stubs.items():
        setattr(IE, n, v)
    MH.is_market_open, ICM.write_audit_log = (lambda *a, **kw: True), stubs["write_audit_log"]
    f.n0 = len(k.orders)
    try:
        yield eng, cfg
    finally:
        for n, v in real.items():
            setattr(IE, n, v)
        MH.is_market_open, ICM.write_audit_log = is_open, log


def at_0918(f, mode="LIVE"):
    """Its entry at 09:18. -> True when a new condor is open"""
    old = f.ic.current_group()
    f.kite.clock.t += 120
    f.now = f.now.replace(hour=9, minute=18, second=2)
    with engine(f, mode) as (eng, cfg):
        quiet(eng._attempt_entry, cfg)
    return f.ic.current_group() is not old


def steps(f, *things, since=15, to=120, wait=True, mode="LIVE"):
    """Its REAL steps from 09:16:15 to 09:18:00, five seconds apart as in the app. things: (seconds after 09:16, what happens then). -> True when a new condor is open"""
    old, kl, f.took = f.ic.current_group(), f.ic._gtt_kill, []
    with engine(f, mode) as (eng, _cfg):
        for s in range(since, to + 1, 5):
            for at, fn in things:
                if s - 5 < at <= s:
                    fn()
            f.now = f.now.replace(hour=9 + (16 + s // 60) // 60, minute=(16 + s // 60) % 60, second=s % 60)
            f.kite.clock.t += 5
            kl._last -= 5                                          # (the list measures its 25 seconds on the computer's clock)
            t0 = time.time()
            quiet(eng._step, f.now)
            f.took.append(time.time() - t0)
            f.trying = bool(eng._old_stops and eng._old_stops.is_alive())
            if wait and eng._old_stops:
                eng._old_stops.join(20)
        f.thread = eng._old_stops
    return f.ic.current_group() is not old


def t_entry():
    for sid, name in CONDORS:
        f, g1, g2 = morning(sid); k = f.kite
        new = at_0918(f)
        check(f"TC-STRK-0386 {name} was closed by force at 09:16 and both of its old stop orders stay armed: at 09:18 it sells the next strike on each side, so none of its legs stands beside one of them; the bought legs are "
              "those of the rule, and the log says why", new and legs(f) == NEXT and net(f) == {X: -Q, X2: -Q, W: Q, W2: Q} and armed(f, g1, g2) and f.ic._gtt_kill.ids() == [g1, g2]
              and all(len([m for m in f.log if "left out of the choice" in m and sym in m and g in m]) == 1 for sym, g in ((S, g1), (P, g2))), (new, f.ic_legs(), net(f), f.log[-12:]))
        k.set_px(S, 140.0)                                         # (the old stop order waits at 137.75)
        quiet(f.ic_sweep)
        k.clock.t += 5
        quiet(f.ic.process_due, int(time.time()))
        f.crit.clear()
        quiet(f.ic._gtt_kill.retry, f.ic.executor, force=True, page=lambda m, sev="error": f.crit.append(m))
        check(f"TC-STRK-0387 {name}: ...then the price reaches the old stop order. It closes nothing of today's condor: the four legs are open at the broker as in the app, each short with its own stop order, and the user is "
              "told of the unintended trade",
              legs(f) == NEXT and {s: q for s, q in net(f).items() if s != S} == {X: -Q, X2: -Q, W: Q, W2: Q} and armed(f, K.stop_of(f, "L1"), K.stop_of(f, "L2"))
              and len(f.crit) == 1 and "unintended trade" in f.crit[0] and g1 in f.crit[0], (f.ic_legs(), net(f), f.crit))

    f, g1, _g2 = morning("IC_V4", only="L1")
    check("TC-STRK-0388 only the call's old stop order stays armed: only the call goes to the next strike, the put is that of the rule",
          at_0918(f) and legs(f) == dict(RULE, L1=X) and f.ic._gtt_kill.ids() == [g1], (f.ic_legs(), f.ic._gtt_kill.ids()))

    for sid, name in CONDORS:
        f, g1, g2 = morning(sid)
        new = steps(f, (30, lambda: K.up(f)))
        check(f"TC-STRK-0389 {name}, and Zerodha takes stop orders off again half a minute after the close: the engine has both off before 09:18, and the strikes are those of the rule, as on every ordinary morning",
              new and legs(f) == RULE and not f.ic._gtt_kill.ids() and not armed(f, g1) and not armed(f, g2), (new, f.ic_legs(), f.ic._gtt_kill.ids()))

    f = K.overnight("IC_V4")
    quiet(f.ic.premarket_cancel_gtts)
    assert quiet(f.ic.morning_square_off) == 0
    check("TC-STRK-0389b an ordinary morning, the stop orders come off at 09:14: the strikes of the rule", at_0918(f) and legs(f) == RULE, f.ic_legs())

    f, g1, g2 = morning("IC_V2")
    for n in ("_KILL_NOW", "_KILL_READ"):
        getattr(BT, n).clear()
    BT.LEDGER.clear()                                              # a new process: the list is only on the disk
    old = f.ic
    T.manager(f)
    f.ic._core = None
    check("TC-STRK-0390 the app is started again between 09:16 and 09:18: the old stop orders are known all the same, and the next strikes are taken",
          f.ic is not old and at_0918(f) and legs(f) == NEXT and f.ic._gtt_kill.ids() == [g1, g2], (f.ic_legs(), f.ic._gtt_kill.ids()))

    f, g1, g2 = morning("IC_V2", before=lambda f, *_: f.kite.set_px(S, 139.0))
    f.kite.px[S] = 97.0
    check("TC-STRK-0391 the call's old stop order has FIRED before 09:16, it was the exit: no left-over, so the call's strike is that of the rule; the put's stays armed, and the put goes to the next one",
          f.kite.gtts[g1]["status"] == "triggered" and at_0918(f) and legs(f) == dict(RULE, L2=X2), (f.kite.gtts[g1], f.ic_legs()))

    f, *_ = morning("IC_V2")
    check("TC-STRK-0392 the condor was put on Paper in the meantime: the strikes of the rule, and no real order", at_0918(f, "PAPER") and legs(f) == RULE and T.out(f) == [], (f.ic_legs(), T.out(f)))

    f, g1, _g2 = morning("IC_V2")                                  # the choice was made before the list had it
    ICM._latch_path("IC_V2").unlink(missing_ok=True)
    f.ic.set_carry_hold(False)
    f.n0 = len(f.kite.orders)
    opened = quiet(f.ic_enter)
    check("TC-STRK-0393 a condor that was chosen before this was known is refused as a whole when it claims its options, with the option named, and no order is sent: the engine then chooses around it",
          not opened and T.out(f) == [] and (f.ic.og_refused or ("", ""))[1] == S and g1 in f.ic.og_refused[0], (opened, T.out(f), f.ic.og_refused))

    f, *_ = morning("IC_V2")
    other = AB.resolve_broker
    AB.resolve_broker = lambda sid: "ANGELONE" if sid == "IC_V2" else "ZERODHA"
    try:
        ok = at_0918(f) and legs(f) == NEXT
    finally:
        AB.resolve_broker = other
    check("TC-STRK-0394 the condor has moved to Angel One since: the app does not know on which account an old stop order is, so it takes the next strikes there too. No harm is done, the strikes of the rule would do", ok,
          f.ic_legs())


    f, *_ = morning("IC_V2")
    skip, _why = f.ic.og_entry_skip("LIVE")
    log, real_log, block = [], ICM.write_audit_log, BT.open_block
    ICM.write_audit_log = lambda m, *a, **kw: log.append(str(m))
    BT.open_block = lambda sym, *a, **kw: f"IC_V4 is short {sym} (-65)" if sym in (S, P) else f"{BT.OPEN_UNKNOWN}: the trades of another strategy could not be read"
    try:
        out = [skip(x, "SELL") for x in (S, P, X, X2)]
    finally:
        ICM.write_audit_log, BT.open_block = real_log, block
    check("TC-STRK-0429 an option that is left out for another reason (another strategy has it, the account cannot be read) is left out without a line in the log, as before: with two condors that is every ordinary day", out == [True] * 4 and log == [],
          (out, log))


# ── from 09:16 to 09:18 ─────────────────────────────────────────────────────
def t_until_0918():
    for sid, name in CONDORS:
        f, g1, g2 = morning(sid)                                   # (the service stays down: the app cannot take them off)

        def by_hand():
            for g in (g1, g2):
                f.kite.gtts[g]["status"] = "deleted"
        new = steps(f, (60, by_hand))
        check(f"TC-STRK-0421 {name}: the user deletes both old stop orders in Kite at 09:17, as the message asks. The engine sees that they are gone, and the strikes are those of the rule",
              new and legs(f) == RULE and not f.ic._gtt_kill.ids(), (new, f.ic_legs(), f.ic._gtt_kill.ids()))

        f, g1, g2 = morning(sid)
        before = len(f.tries)
        new = steps(f)
        tries = f.tries[before:]
        check(f"TC-STRK-0422 {name}: Zerodha takes none off all morning. Both are tried again about every 25 seconds until 09:18, and then the next strikes are taken",
              new and legs(f) == NEXT and 3 <= tries.count(g1) <= 5 and tries.count(g1) == tries.count(g2), (new, f.ic_legs(), tries))

        f, g1, g2 = morning(sid)                                   # neither comes back: the try does not get past its first question
        hang, asked, ask = threading.Event(), [], f.ic._gtt_kill.retry
        f.ic._gtt_kill.retry = lambda *a, **kw: (asked.append(1), len(asked) == 1 and hang.wait(20), len(f.ic._gtt_kill))[2]
        new = steps(f, wait=False)
        still, in_time = f.trying, max(f.took)
        hang.set()
        f.ic._gtt_kill.retry = ask
        check(f"TC-STRK-0423 {name}: Zerodha (or Telegram) hangs on such a try for a minute: no step of the engine waits for it, no second try is started beside it, and at 09:18 the new condor is opened in time, with the next strikes",
              new and legs(f) == NEXT and still and asked == [1] and in_time < 10.0, (new, f.ic_legs(), still, asked, in_time))

    f, g1, g2 = morning("IC_V2")
    before = len(f.tries)
    early = steps(f, since=-3 * 3600, to=-3 * 3600 + 60), steps(f, since=-90, to=-65), len(f.tries) - before
    ready = steps(f, since=-60, to=-60), len(f.tries) - before
    check("TC-STRK-0424 more than three minutes before the entry, at night too, the engine does not try (the broker check does, from 09:10 on); from 09:15 on it does", early == (False, False, 0) and ready == (False, 2), (early, ready))

    f = K.overnight("IC_V2")
    quiet(f.ic.premarket_cancel_gtts)
    assert quiet(f.ic.morning_square_off) == 0
    started, real_thread = [], IE.threading
    IE.threading = types.SimpleNamespace(Thread=lambda *a, **kw: started.append(kw) or 1 / 0)
    try:
        ordinary = steps(f) and legs(f) == RULE, list(started)
        f, g1, g2 = morning("IC_V2")
        new = steps(f)
    finally:
        IE.threading = real_thread
    check("TC-STRK-0425 on an ordinary morning nothing is started for it; and when the computer has no thread left, the engine goes on all the same: the new condor is opened at 09:18, with the next strikes",
          ordinary == (True, []) and started and new and legs(f) == NEXT and any("were not tried" in m for m in f.log), (ordinary, len(started), new, f.ic_legs(), f.log[-5:]))

    got = {}
    for mode in ("OFF", "PAPER"):
        f, g1, g2 = morning("IC_V2")
        new = steps(f, (30, lambda f=f: K.up(f)), mode=mode)
        got[mode] = new, f.ic._gtt_kill.ids(), armed(f, g1) or armed(f, g2), getattr(f.thread, "daemon", "no try"), T.out(f)
    check("TC-STRK-0446 after the close at 09:16 the user has switched the condor OFF, or to Paper: its two old stop orders are still armed at Zerodha, so they are tried all the same, and both are off before 09:18. Such a try does "
          "not keep the app from closing", got == {"OFF": (False, [], False, True, []), "PAPER": (True, [], False, True, [])}, got)


# ── it fires before 09:18 ───────────────────────────────────────────────────
def t_fired():
    everybody = ("IC_V2", "IC_V4", "TSG_V2", "TMA_V2", "VET_V1", "EMC_V1", "BB_V1")

    def who(sym=S):
        return [(w, side) for w in everybody for side in ("BUY", "SELL") if not BT.LEDGER.block(sym, w, side)]

    for sid, name in CONDORS:
        f, g1, g2 = morning(sid); k = f.kite

        def fires():
            px = k.px[S]
            k.set_px(S, 140.0), k.set_px(S, px)                    # (it waits at 137.75)
        new = steps(f, (70, fires))
        check(f"TC-STRK-0430 {name}: the call's old stop order fires at 09:17:10, in an option that is empty by then. The user is told of the unintended trade at once. At 09:18 the new condor takes the next strike, so that it is "
              "not netted with what the old stop order bought: its four legs are open at the broker as in the app, and the unintended trade is still there for the user to see. The log says why",
              new and legs(f) == NEXT and net(f) == {S: Q, X: -Q, X2: -Q, W: Q, W2: Q} and f.ic._gtt_kill.ids() == [g2] and len([m for m in f.crit if "unintended trade" in m and g1 in m]) == 1
              and len([m for m in f.log if "left out of the choice" in m and S in m and "has fired" in m]) == 1, (new, f.ic_legs(), net(f), f.ic._gtt_kill.ids(), f.crit))
        why, now, broker = BT.LEDGER.block(S, "TSG_V2", "SELL") or "", BT.LEDGER._clock, AB.resolve_broker
        shut = who()
        try:
            BT.LEDGER._clock = lambda: now() + 6.5 * 3600            # 15:47, the market has closed
            evening = who()
            BT.LEDGER._clock = lambda: now() + 23.9 * 3600           # 09:11 on the next day
            later = who()
            BT.LEDGER._clock = now
            AB.resolve_broker = lambda w: "ANGELONE" if w == "BB_V1" else "ZERODHA"
            elsewhere = who()
        finally:
            BT.LEDGER._clock, AB.resolve_broker = now, broker
        check(f"TC-STRK-0431 {name}: ...and no other strategy opens anything in that option until the evening, on neither side; the reason names the old stop order and sends the user to the positions in Kite. Another option, the next day, "
              "and a strategy on another account are free", shut == evening == [] and len(later) == 2 * len(everybody) and elsewhere == [("BB_V1", "BUY"), ("BB_V1", "SELL")] and who(F.sym(25700, "CE")) == later
              and all(x in why for x in (sid, g1, S, "has fired", "Positions in Kite", "until the evening")), (shut, evening, later, elsewhere, why))

    f, g1, g2 = morning("IC_V2"); k = f.kite
    new = steps(f, (20, lambda: k.set_px(S, 400.0)), (75, lambda: k.set_px(S, 97.0)))
    check("TC-STRK-0432 the price jumps far over the old stop order: it fires, its order finds no seller, and the app cancels that order. Nothing was bought, so the strike of the rule is free: only the put, whose old stop order is "
          "still armed, goes to the next one", new and k.gtts[g1]["status"] == "triggered" and legs(f) == dict(RULE, L2=X2) and net(f) == {S: -Q, X2: -Q, W: Q, W2: Q}
          and len([m for m in f.crit if "No trade resulted" in m and g1 in m]) == 1, (new, f.ic_legs(), net(f), f.crit))

    f, g1, g2 = morning("IC_V4"); k = f.kite
    f.crit.clear()
    new = steps(f, (30, lambda: (K.up(f), k.fire.update({S: 140.0}))))
    said = [m for m in f.crit if g1 in m]
    check("TC-STRK-0433 Zerodha takes stop orders off again, and the call's old one fires in the very second in which the app takes it off: the user is told that it has fired, not that it is cancelled, and the call goes to the next "
          "strike; the put's comes off, and the put is that of the rule", new and k.gtts[g1]["status"] == "triggered" and legs(f) == dict(RULE, L1=X) and net(f) == {S: Q, X: -Q, P: -Q, W: Q, W2: Q}
          and not f.ic._gtt_kill.ids() and len(said) == 1 and "unintended trade" in said[0], (new, k.gtts[g1]["status"], f.ic_legs(), net(f), f.ic._gtt_kill.ids(), f.crit))


    f = T.fleet("IC_V2", tigris=False); k = f.kite                 # Icarus has 195 of each leg, Icefield 130 in the same options
    icarus, real = f.ic, ICM.load_strategy_config
    ICM.load_strategy_config = lambda sid: dict(real(sid), **({"legs": [dict(g, lots=2, **({"sl_val": 60} if g["action"] == "SELL" else {})) for g in real(sid)["legs"]]} if sid == "IC_V4" else {}))
    try:
        icefield = T.manager(f, "IC_V4")
        both = quiet(f.ic_enter) and net(f) == {S: -325, P: -325, W: 325, W2: 325}
        k.clock.t += 60
        f.ic, g1 = icarus, K.stop_of(f, "L1")                      # (at 137.75; Icefield's waits at 160)
        K.down(f)
        quiet(icarus.force_square_off_all, "MTM")
        px = k.px[S]
        k.set_px(S, 140.0), k.set_px(S, px)                        # it fires: 195 bought, and Icefield is short 130
        K.up(f)
        k.clock.t += 60
        icarus._gtt_kill._last = 0
        quiet(icarus._gtt_kill_retry)
        fired = net(f).get(S), who()
        for _ in range(4):
            quiet(icefield.force_square_off_all, "EOD")
            k.clock.t += 61
    finally:
        ICM.load_strategy_config = real
    left = [g for g in icefield.current_group().legs.values() if g.state == L_OPEN], net(f).get(S), [o["quantity"] for o in k.orders if o["tradingsymbol"] == S and o["transaction_type"] == "BUY"]
    taken = [o["order_id"] in BT.app_order_ids() for o in k.orders if o.get("src") == "GTT"]
    check("TC-STRK-0448 Icarus (195) and Icefield (130) are short in the same option. Icarus is closed by force, its old stop order stays armed and fires later: 195 are bought. In the evening Icefield finds no short in the account and "
          "takes that order for its own exit. 65 units are left, which belong to no strategy: nobody opens anything in that option, also after Icefield has booked the order", both and fired == (65, []) and left == ([], 65, [195, 195])
          and taken == [True] and who() == [], (both, fired, left, taken, who()))


# ── the adjustment buy, the second condor ───────────────────────────────────
def handed_over(f, lid, px=138.0):
    """The stop of this sold leg, and its stop order neither fires nor comes off: the monitor hands over, and the app closes the leg itself. -> that stop order"""
    gid = K.stop_of(f, lid)
    f.kite.gtts[gid]["trigger"] = 9999.0
    f.kite.px[T.leg(f, lid).symbol] = px
    quiet(f.ic.escalate_unfilled_gtt, leg_id=lid)
    assert T.leg(f, lid).state == L_CLOSED and T.leg(f, lid).exit_reason == "SL", T.state(f, lid)
    return gid


def t_later_legs():
    for off in (False, True):
        f = K.condor(); k = f.kite
        gid = K.stop_of(f, "L1")
        K.down(f, only=gid)
        handed_over(f, "L1")
        k.px[S], k.px[P] = 84.0, 60.0                              # the price has come back, under the adjustment's cap of 85
        if off:
            K.up(f)
            k.clock.t += 30
            assert quiet(f.ic._gtt_kill.retry, f.ic.executor, force=True) == 0 and not f.ic._stuck_stops()
        quiet(f.ic.process_due, int(time.time()) + 61)
        a = f.ic.current_group().legs.get("L1A")
        if off:
            check("TC-STRK-0396 ...and when Zerodha has taken it off by then, the adjustment buys the strike of the rule, the very one that was stopped", a and a.symbol == S and a.state == L_OPEN, f.ic_legs())
        else:
            check("TC-STRK-0395 the sold call is stopped out and its old stop order stays armed (it BUYS when it fires): a minute later the adjustment buys the next strike, not the one in which that order waits",
                  a and a.symbol == X and a.state == L_OPEN and net(f).get(S) is None and armed(f, gid), (f.ic_legs(), net(f)))

    cfg = ICM.load_strategy_config
    for off in (False, True):
        f = K.condor("IC_V4"); k = f.kite
        plain = ICM.load_strategy_config
        ICM.load_strategy_config = lambda s: dict(plain(s), second_condor={"enabled": True, "delay_min": 30, "cutoff": "23:59"})      # ── LATE_STOPS_20270102 ──
        f.now = f.now.replace(hour=10, minute=0)
        K.down(f)
        g1, g2 = handed_over(f, "L1"), handed_over(f, "L2")
        k.px[S] = k.px[P] = 97.0
        if off:
            K.up(f)
            k.clock.t += 30
            quiet(f.ic._gtt_kill.retry, f.ic.executor, force=True)
        f.now = f.now.replace(hour=10, minute=31)
        f.ic._pending_adjust.clear()
        quiet(f.ic.process_due, f.ic._second["due"] + 1)
        got = {i[:2]: a.symbol for i, a in f.ic.current_group().legs.items() if i.endswith("N") and a.state == L_OPEN}
        if off:
            check("TC-STRK-0398 ...and when Zerodha has taken them off by then, the second condor sells the strikes of the rule", got == RULE, got)
        else:
            check("TC-STRK-0397 both of Icefield's shorts are stopped out and both old stop orders stay armed: its second condor, half an hour later, sells the next strike on each side",
                  got == NEXT and armed(f, g1, g2), got)
    ICM.load_strategy_config = cfg


# ── Timberwolf ──────────────────────────────────────────────────────────────
SOLD, SOLD2, HEDGE, T130 = F.S_VT, F.sym(25100, "CE"), F.W_SHARED, 130   # its short under the cap of 205, the next one, its bought leg


def timberwolf(stays=True):
    """Timberwolf alone on the account: 130 sold, 130 bought. stays: its stop order will not come off. -> (the account, that stop order)"""
    f = K.condor()
    quiet(f.ic.force_square_off_all, "EOD")
    quiet(f.t2_enter)
    g = f.t2.group
    assert g and g["sell"]["symbol"] == SOLD and net(f) == {SOLD: -T130, HEDGE: T130}, (g, net(f))
    if stays:
        K.down(f, only=g["sell"]["gtt_id"])
    f.crit.clear()
    f.n0 = len(f.kite.orders)
    return f, str(g["sell"]["gtt_id"])


def t_timberwolf():
    f, gid = timberwolf(); k = f.kite
    quiet(f.t2.kill_close, f.ts_of(13, 30))
    flat = f.t2.group is None and not net(f) and f.t2._gtt_kill.ids() == [gid]
    f.t2.busy_until = 0
    quiet(f.t2_enter, (13, 35))
    g = f.t2.group
    check("TC-STRK-0399 Timberwolf was closed by force and its old stop order stays armed: at the next signal it sells the next strike under its cap, not the one in which that order waits",
          flat and g and g["sell"]["symbol"] == SOLD2 and net(f) == {SOLD2: -T130, HEDGE: T130} and armed(f, gid), (flat, g and g["sell"]["symbol"], net(f)))
    k.set_px(SOLD, 230.0)                                          # (the old stop order waits at 224)
    quiet(f.t2_sweep)
    check("TC-STRK-0399b ...the price reaches the old stop order: today's trade is untouched, with its own stop order", f.t2.group is g and net(f).get(SOLD2) == -T130 and armed(f, g["sell"]["gtt_id"]), net(f))

    f, gid = timberwolf(stays=False)
    quiet(f.t2.kill_close, f.ts_of(13, 30))
    f.t2.busy_until = 0
    quiet(f.t2_enter, (13, 35))
    g = f.t2.group
    check("TC-STRK-0400 ...the stop order came off, as on every ordinary day: it sells the strike of the rule again", g and g["sell"]["symbol"] == SOLD and f.t2._gtt_kill.ids() == [], (g and g["sell"]["symbol"], net(f)))


# ── the order layer ─────────────────────────────────────────────────────────
def t_order_layer():
    sells = ("IC_V2", "IC_V4", "TMA_V2")
    bad, paged = [], []
    for sid in sells + ("EMC_V1", "SNX_V1", "BB_V1", "BB_V2", "BB_V3"):
        f = K.condor(); k = f.kite
        quiet(f.ic.force_square_off_all, "EOD")
        BT._REFUSED_SEEN.clear()
        ex, short = A.facade(k, sid), sid in sells
        gid = str(k._gtt(S, Q, 9999.0 if short else 1.0, "BUY" if short else "SELL", 1.05))
        left = BT.GttKillList(sid)
        left.add(gid, S, "exit")
        entry, n0 = (ex.place_sell_entry if short else ex.place_buy), len(k.orders)
        said, real = [], BT.open_refused
        BT.open_refused = lambda *a, **kw: (said.append(kw.get("page")), real(*a, **kw))[1]
        why = []
        for _ in range(2):
            try:
                quiet(entry, S, 1, Q)
            except BT.OpenRefused as e:
                why.append(str(e))
        BT.open_refused = real
        none = len(k.orders) == n0
        # a trade that is open in that option all the same: closing it, and its stop order, must always go through
        k.net[S] = -Q if short else Q
        n1 = len(k.orders)
        quiet(ex.place_buy_exit if short else ex.place_market_sell, S, Q, *(["SL"] if short else []))
        closed = k.net[S] == 0 and len(k.orders) == n1 + 1
        stop = quiet(ex.place_gtt_sl_only_short if short else ex.place_gtt_sl_only_long, S, Q, 130.0 if short else 50.0)
        gone = quiet(ex.cancel_gtt_verified, stop)
        free = quiet(entry, X, 1, Q)
        if not (len(why) == 2 and all(gid in w and sid in w for w in why) and none):
            bad.append((sid, "opening", why, none))
        if not (closed and stop and gone and free and k.net[X]):
            bad.append((sid, "closing", closed, stop, gone, free))
        paged.append(said)
        left.drop(gid)
        BT.LEDGER.unclaim(sid)
    check("TC-STRK-0401 the last check before every opening order, for each strategy that keeps a list of its old stop orders (Icarus, Icefield, Timberwolf, Ember, Sphinx, Beacon, Bollinger V1 and V2): its own opening order in that option is not "
          "sent, and the reason names the stop order to delete; the next option is free", not [b for b in bad if b[1] == "opening"], bad)
    check("TC-STRK-0402 ...closing orders, stop orders and taking them off go through for each of them, also in that very option", not [b for b in bad if b[1] == "closing"], bad)

    f = K.condor(); k = f.kite
    quiet(f.ic.force_square_off_all, "EOD")
    spent = BT.GttKillList("IC_V2")
    spent.add("G9", S, "closed over a fired stop", spent=True)
    check("TC-STRK-0403 a stop order that has fired is no left-over (the list keeps it only for an order that may still wait): its option stays free for its own strategy and for the others",
          BT.leftover_stops(S, "IC_V2") == [] and BT.open_block(S, "IC_V2", "SELL") is None and K.free(S) == K.OTHERS, (BT.leftover_stops(S), K.free(S)))
    spent.drop("G9")


# ── the exit first, then the message ────────────────────────────────────────
HAND = "could not be cancelled but"
REAL_START = F.PAGE_THREAD                                         # the real one: a thread (the Fleet's account sends at once)


def events(f, hang=None):
    """Every order, message, booking and thread for a message, in the order in which it happens. hang: a message about an old stop order that cannot be taken off waits for this event."""
    seen, k = [], f.kite
    order = k._new_order
    k._new_order = lambda s, txn, *a, **kw: (seen.append(("order", txn, s)), order(s, txn, *a, **kw))[1]

    def tell(who):
        def send(d):
            m = str(d.get("message"))
            if HAND in m:
                seen.append(("message", dict(d)))
                if hang is not None:
                    hang.wait(20)
                    seen.append(("came back", m))
            else:
                seen.append((who, m))
        return send
    ICM.notify_critical, T2.notify_critical = tell("other"), tell("other")
    booked = ICM.close_trade
    ICM.close_trade = lambda **kw: (seen.append(("booked", kw.get("trade_id"))), booked(**kw))[1]
    return seen


def text(sid, why, gid, sym, the=""):
    return {"message": f"{sid} {why}: GTT {gid} on {sym} could not be cancelled but {the}position is being flattened NOW. DELETE THE GTT MANUALLY in Kite.", "severity": "error"}


def kinds(seen, *which):
    return [x for x in seen if x[0] in which]


def t_exit_first():
    NA._start_page = lambda fn: fn()                               # in place, so that the order of things is certain
    for sid, name in CONDORS:
        f = K.overnight(sid)
        g1, g2 = K.stop_of(f, "L1"), K.stop_of(f, "L2")
        K.down(f)
        quiet(f.ic.premarket_cancel_gtts)
        seen = events(f)
        left = quiet(f.ic.morning_square_off)
        got = kinds(seen, "order", "message")
        check(f"TC-STRK-0404 {name}, the 09:16 close, and no stop order comes off: for each short the exit order goes out first and then the message, with the text it always had, once for each stop order",
              left == 0 and got == [("order", "BUY", S), ("message", text(sid, "NEXT_OPEN", g1, S)), ("order", "BUY", P), ("message", text(sid, "NEXT_OPEN", g2, P)), ("order", "SELL", W), ("order", "SELL", W2)], got)

    f = K.condor(); k = f.kite                                     # the broker refuses the exit too
    gid = K.stop_of(f, "L1")
    K.down(f)
    seen = events(f)
    takes = k._new_order
    T.app_refused(k, S)
    first = quiet(f.ic._flatten_live, T.leg(f, "L1"), reason="MTM", force=True)
    again = quiet(f.ic._flatten_live, T.leg(f, "L1"), reason="MTM", force=True)
    got = kinds(seen, "order", "message", "other")
    tried = [("order", "BUY", S), ("message", text("IC_V2", "MTM", gid, S))]
    quiet(f.ic._alert_stuck, T.leg(f, "L1"), "UNWIND", "said on another occasion")
    check("TC-STRK-0405 Zerodha refuses the exit order as well: the message still comes, after it, once for each try as before. The alarm that the leg is still open is the last word of the first try, as before; the leg stays open, and "
          "a later alarm about it goes out at once", first == again == ("FAIL", None) and got[:2] == got[3:] == tried and got[2][0] == "other" and "(L1, SHORT x" in got[2][1] and "App retries automatically" in got[2][1]
          and T.leg(f, "L1").state == L_OPEN and seen[-1][0] == "other" and "said on another occasion" in seen[-1][1], (first, again, got, seen[-1]))
    k._new_order = takes
    k.reject.clear(); seen.clear()
    at_last = quiet(f.ic._flatten_live, T.leg(f, "L1"), reason="MTM", force=True)
    got = kinds(seen, "order", "message", "other")
    check("TC-STRK-0427 ...at the next try Zerodha takes the order: the message about the stop order comes first, then \"exit now CONFIRMED\", as before",
          at_last[0] == "FLAT" and got[:2] == tried and len(got) == 3 and got[2][0] == "other" and "exit now CONFIRMED" in got[2][1], (at_last, got))

    f = K.condor()                                                 # no old stop order is left: nothing to wait for
    T.app_refused(f.kite, S)
    seen, inner = events(f), f.ic._flatten_now
    f.ic._flatten_now = lambda *a, **kw: (inner(*a, **kw), seen.append(("the exit ends",)))[0]
    got = quiet(f.ic._flatten_live, T.leg(f, "L1"), reason="MTM", force=True), kinds(seen, "order", "message", "other", "the exit ends")
    check("TC-STRK-0447 the stop order comes off, and Zerodha refuses the exit order: the alarm that the leg is still open goes out at once, from within the exit, as before", got[0] == ("FAIL", None)
          and [x[0] for x in got[1]] == ["order", "other", "the exit ends"] and "App retries automatically" in got[1][1][1], got)

    f = K.condor()
    gid = K.stop_of(f, "L1")
    K.down(f)
    f.kite.hand(S, "BUY", Q)
    seen = events(f)
    got = quiet(f.ic._flatten_live, T.leg(f, "L1"), reason="MTM", force=True), kinds(seen, "order", "message", "other")
    check("TC-STRK-0428 the user has bought the short back by hand in Kite, and its stop order cannot be taken off: no order goes out; first the message about the stop order, then the one that the leg was already flat, as before",
          got[0][0] == "FLAT" and len(got[1]) == 2 and got[1][0] == ("message", text("IC_V2", "MTM", gid, S)) and "already flat at the broker" in got[1][1][1], got)

    f = K.condor()                                                 # something in the exit breaks
    gid = K.stop_of(f, "L1")
    K.down(f)
    seen = events(f)
    f.ic._observed_qty = lambda *a, **kw: 1 / 0
    try:
        quiet(f.ic._flatten_live, T.leg(f, "L1"), reason="MTM", force=True)
        raised = None
    except ZeroDivisionError as e:
        raised = e
    check("TC-STRK-0406 the exit breaks with an error: the message comes all the same, and the error goes on to the caller as before",
          raised is not None and kinds(seen, "message") == [("message", text("IC_V2", "MTM", gid, S))], (raised, seen))

    f = K.condor(freeze=130)                                       # two parts, so two stop orders
    gids = list(T.gtts(f, "L1"))
    K.down(f)
    seen = events(f)
    got = quiet(f.ic._flatten_live, T.leg(f, "L1"), reason="EOD", force=True)
    check("TC-STRK-0407 a leg in two parts with two stop orders: both exit orders first, then one message for each stop order",
          len(gids) == 2 and got[0] == "FLAT" and kinds(seen, "order", "message") == [("order", "BUY", S)] * 2 + [("message", text("IC_V2", "EOD", g, S)) for g in gids], (gids, got, seen))

    f = K.condor()                                                 # the monitor hands a stop over to the app
    gid = K.stop_of(f, "L1")
    K.down(f)
    seen = events(f)
    handed_over(f, "L1")
    got = kinds(seen, "order", "message")
    check("TC-STRK-0408 the stop of a sold leg that its stop order does not fill: the app's own exit first, then the message", got[:2] == [("order", "BUY", S), ("message", text("IC_V2", "SL", gid, S))], got)

    started = []
    NA._start_page = lambda fn: (started.append(1), fn())
    f = K.condor()
    seen = events(f)
    quiet(f.ic.force_square_off_all, "EOD")
    check("TC-STRK-0409 an ordinary close, the stop orders come off: no such message, and nothing is started for one", kinds(seen, "message") == [] and started == [] and f.ic.current_group().state == G_CLOSED, (seen, started))

    def no_thread(fn):
        raise RuntimeError("can't start new thread")
    NA._start_page = no_thread
    f = K.condor()
    gid = K.stop_of(f, "L1")
    K.down(f)
    seen = events(f)
    got = quiet(f.ic._flatten_live, T.leg(f, "L1"), reason="EOD", force=True)
    check("TC-STRK-0410 the computer has no thread left for the message: it goes out from the exit itself, after the order, and the exit's answer is the same",
          got[0] == "FLAT" and kinds(seen, "order", "message") == [("order", "BUY", S), ("message", text("IC_V2", "EOD", gid, S))], (got, seen))

    NA._start_page = lambda fn: fn()
    f = K.condor(freeze=130)
    gids, told = list(T.gtts(f, "L1")), []
    K.down(f)

    def broken(d):
        told.append(d)
        raise RuntimeError("Telegram is down")
    ICM.notify_critical = broken
    got = quiet(f.ic._flatten_live, T.leg(f, "L1"), reason="EOD", force=True)
    check("TC-STRK-0411 the first message cannot be sent: the second one is tried all the same, and the exit's answer does not change", got[0] == "FLAT" and told == [text("IC_V2", "EOD", g, S) for g in gids], (got, told))


def t_telegram_hangs():
    NA._start_page = REAL_START
    for sid, name in CONDORS:
        f = K.overnight(sid)
        K.down(f)
        quiet(f.ic.premarket_cancel_gtts)
        hang = threading.Event()
        seen = events(f, hang)
        done = []
        t = threading.Thread(target=lambda: done.append(quiet(f.ic.morning_square_off)), daemon=True)
        t.start()
        t.join(15)
        in_time = not t.is_alive()
        now = list(seen)
        hang.set()
        t.join(15)
        for _ in range(100):
            if len(kinds(seen, "came back")) == 2:
                break
            time.sleep(0.05)
        check(f"TC-STRK-0412 {name}, the 09:16 close while Telegram hangs on the messages about the two stop orders: neither holds up its own exit, the booking or the next leg. The four legs are closed and booked before the first "
              "message is through", in_time and done == [0] and len(kinds(now, "order")) == 4 and len(kinds(now, "booked")) == 4 and kinds(now, "came back") == [] and f.ic.current_group().state == G_CLOSED, (in_time, done, now))
        check(f"TC-STRK-0413 {name}: ...both messages do come", len(kinds(seen, "message")) == 2 and len(kinds(seen, "came back")) == 2, kinds(seen, "message", "came back"))


def t_timberwolf_exit():
    NA._start_page = lambda fn: fn()
    f, gid = timberwolf()
    seen = events(f)
    quiet(f.t2.kill_close, f.ts_of(13, 30))
    got = kinds(seen, "order", "message")
    check("TC-STRK-0414 Timberwolf's forced exit, and its stop order does not come off: it buys back, sells the bought leg, and then the message goes out, once, with the text it always had",
          f.t2.group is None and got == [("order", "BUY", SOLD), ("order", "SELL", HEDGE), ("message", text("TMA_V2", "EOD", gid, SOLD, "the "))], got)

    f, gid = timberwolf()
    seen = events(f)
    T.app_refused(f.kite, SOLD)
    for _ in range(2):                                             # the buy-back is refused, and tried again
        quiet(f.t2.kill_close, f.ts_of(13, 30))
    got = kinds(seen, "order", "message", "other")
    check("TC-STRK-0415 ...Zerodha refuses its buy-back too: the message comes after the first try, and is not repeated at the next one; \"SHORT IS STILL OPEN\" comes after it and is the last word, as before",
          f.t2.group is not None and got[:2] == [("order", "BUY", SOLD), ("message", text("TMA_V2", "EOD", gid, SOLD, "the "))] and len(kinds(got, "message")) == 1
          and len(kinds(got, "other")) == 1 and "SHORT IS STILL OPEN" in got[2][1], got)

    f, gid = timberwolf()
    seen, busy = events(f), []
    tell = T2.notify_critical
    T2.notify_critical = lambda d: (busy.append(f.t2._exiting), tell(d))[1]
    f.t2._exit_sell_leg = lambda *a, **kw: 1 / 0
    try:
        quiet(f.t2._exit_group, {"exit_ts": f.ts_of(13, 30), "exit_price": 200.0, "exit_reason": "EOD"}, forced=True)
        raised = None
    except ZeroDivisionError as e:
        raised = e
    check("TC-STRK-0415b ...its exit breaks with an error: the message comes all the same, the error goes on to the caller, and the next try is not blocked, not even while the message goes out",
          raised is not None and kinds(seen, "message") == [("message", text("TMA_V2", "EOD", gid, SOLD, "the "))] and f.t2._exiting is False and busy == [False], (raised, seen, busy))

    NA._start_page = REAL_START
    f, gid = timberwolf()
    hang = threading.Event()
    seen = events(f, hang)
    t = threading.Thread(target=lambda: quiet(f.t2.kill_close, f.ts_of(13, 30)), daemon=True)
    t.start()
    t.join(15)
    in_time, now = not t.is_alive(), list(seen)
    hang.set()
    t.join(15)
    check("TC-STRK-0416 ...while Telegram hangs on that message: both orders are out and the trade is booked, and it can take the next signal",
          in_time and kinds(now, "order") == [("order", "BUY", SOLD), ("order", "SELL", HEDGE)] and kinds(now, "came back") == [] and f.t2.group is None and not net(f) and f.t2._exiting is False, (in_time, now))


def real(path):
    """This module of the app once more, without the stubs that the test kit puts into the app's own copy."""
    spec = importlib.util.spec_from_file_location("real_" + Path(path).stem, Path(__file__).resolve().parents[1] / path)
    sys.modules[spec.name] = m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def t_bell():
    """The bell in the app leaves a critical alert out when another one came less than three seconds before it. The REAL notify_critical, the REAL list of
    alerts and the REAL feed of the Fleet Monitor, on a clock that stands still: nothing here waits."""
    EV, TG = real("event_bus/inapp_events.py"), real("api/telegram_api.py")
    now, phone, portal = [1.8e9], [], {}
    EV.time = types.SimpleNamespace(time=lambda: now[0])
    TG._fanout = lambda key, message, **kw: phone.append(message)
    asked, waited, clock, out, feed = BELL.recent_alert_within, NA._sleep, TAP._clock, TAP.outbox, BELL.record_alert
    TAP._clock = lambda: now[0]
    TAP.outbox = types.SimpleNamespace(enqueue=lambda kind, d: portal.__setitem__(len(portal) + 1, d["message"]) or len(portal), discard=lambda n: portal.__setitem__(n, None))

    def no_waiting(s):
        raise AssertionError("it waits")
    NA._sleep = no_waiting

    def exit_of_the_call(refused=False, **kw):
        """-> its stop orders; what the phone, the bell and the Fleet Monitor got, in this order"""
        f = K.condor(**kw)
        gids = list(T.gtts(f, "L1"))
        K.down(f)
        if refused:
            T.app_refused(f.kite, S)
        ICM.notify_critical, ICM.record_alert, BELL.record_alert = TG.notify_critical, EV.record_alert, EV.record_alert
        now[0] += 3600
        phone.clear(); EV._events.clear(); portal.clear()
        quiet(f.ic._flatten_live, T.leg(f, "L1"), reason="EOD", force=True)
        return gids, list(phone), [e["message"] for e in EV._events], [m for m in portal.values() if m]

    def like_a_thread(fn):                                         # (but at once: what breaks in there does not reach the exit)
        try:
            fn()
        except Exception:
            pass

    def each_named(gids, texts):
        return len(texts) == len(gids) and all(f"GTT {g} " in m and HAND in m for g, m in zip(gids, texts))
    try:
        BELL.recent_alert_within = EV.recent_alert_within
        NA._start_page = like_a_thread
        gids, ph, bell, fleet_ = exit_of_the_call(freeze=130)
        check("TC-STRK-0417 a leg with two stop orders, neither comes off: the phone and the bell in the app get both messages, each once and one right after the other. Nothing waits for the bell",
              len(gids) == 2 and each_named(gids, ph) and each_named(gids, bell), (ph, bell))
        check("TC-STRK-0426 ...and the Fleet Monitor gets each of them once", each_named(gids, fleet_), fleet_)
        gids, ph, bell, _fl = exit_of_the_call(refused=True)
        check("TC-STRK-0418 Zerodha refuses the exit order too: the phone gets the message about the stop order and then the alarm that the leg is still open, and so does the bell, which had noted that alarm at once",
              len(ph) == 2 and each_named(gids, ph[:1]) and "(L1, SHORT x" in ph[1] and len(bell) == 3 and bell[0] == bell[2] and "(L1, SHORT x" in bell[2] and each_named(gids, bell[1:2]), (ph, bell))

        def no_thread(fn):
            raise RuntimeError("can't start new thread")
        NA._start_page = no_thread
        gids, ph, bell, _fl = exit_of_the_call(freeze=130)
        check("TC-STRK-0419 no thread to be had, so the exit itself sends them: the phone and the bell get both all the same", each_named(gids, ph) and each_named(gids, bell), (ph, bell))

        NA._start_page = like_a_thread

        def broken(*a, **kw):
            raise RuntimeError("no answer from the bell")
        BELL.recent_alert_within = broken
        g1, one, _b, _fl = exit_of_the_call(freeze=130)
        check("TC-STRK-0420 the bell cannot be asked: the phone gets both messages all the same", each_named(g1, one), one)
    finally:
        BELL.recent_alert_within, NA._sleep, TAP._clock, TAP.outbox, BELL.record_alert = asked, waited, clock, out, feed


if __name__ == "__main__":
    for fn in (t_entry, t_until_0918, t_fired, t_later_legs, t_timberwolf, t_order_layer, t_exit_first, t_telegram_hangs, t_timberwolf_exit, t_bell):
        print(f"── {fn.__name__}")
        try:
            fn()
        except Exception as e:
            import traceback
            traceback.print_exc()
            FAILS.append(f"{fn.__name__} raised {e!r}")
        finally:
            NA._start_page = REAL_START
            K.unwatch()
    if FAILS:
        print(f"\n{len(FAILS)} FAILED: {FAILS}")
        sys.exit(1)
    print("\nALL OWN-STOP CHECKS PASSED")
