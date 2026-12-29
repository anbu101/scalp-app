# backend/app/execution/test_angel_strict_reads.py
#
# ── ANGEL_STRICT_20261229 ── (TD-414, DEF-399) "Angel One cannot be read" is not "nothing held".
# Two faults, one result. (1) A refusal ({"status": false, "data": null}) read as an empty list. (2) A good answer read as empty too: Angel One
# names a contract its own way and says `netqty`, and every check looks for the app's name and `quantity`. Either way a LIVE trade could be
# booked closed while the option was still held.
# The REAL AngelOneExecutor, ExecutionRouter, contract resolver, broker_truth and the callers; only Angel One's HTTP answers are stand-ins.
#   python3 scripts/run_suites.py backend/app/execution/test_angel_strict_reads.py          TC-EXEC-0436 … 0459
import datetime as dt
import os
import sys
import tempfile
import threading
import types
from pathlib import Path

os.environ.setdefault("SCALP_TEST_MODE", "1")
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import app.event_bus.audit_logger as AL                               # noqa: E402
SAID = []
AL.write_audit_log = lambda m, *a, **k: SAID.append(str(m))
import app.execution.angel_executor as AE                             # noqa: E402
from app.execution import broker_truth as BT                          # noqa: E402
from app.execution.execution_router import ExecutionRouter            # noqa: E402
from app.marketdata import angel_instrument_resolver as AR            # noqa: E402
from app.marketdata.ltp_store import LTPStore                         # noqa: E402

AE.write_audit_log = lambda m: SAID.append(m)
AR.write_audit_log = lambda m: SAID.append(m)
FAILS = []


def check(name, cond, detail=""):
    print(f"[{'ok  ' if cond else 'MISS'}] {name}" + (f"\n         -> {str(detail)[:600]}" if not cond else ""))
    if not cond:
        FAILS.append(name)


def guarded(name, fn):
    """A test against the code before the fix must fail, not stop the run."""
    try:
        fn()
    except Exception as e:
        check(f"{name} (stopped: {type(e).__name__}: {e})", False)


# ── the Angel One stand-in ──────────────────────────────────────────────
class Angel:
    mode = "ok"                     # ok | refused | timeout | html
    rows, orders = [], []
    ready = True
    asked = []

    def auth_headers(self):
        return {"Authorization": "x"} if self.ready else None

    def relogin_once(self):
        return False

    def get_jwt(self):
        return None


W = Angel()


class Answer:
    ok, status_code, text = True, 200, ""

    def __init__(self, body):
        self.body = body

    def json(self):
        if W.mode == "html":
            raise ValueError("Expecting value: line 1 column 1 (char 0)")
        return self.body


def get(url, **kw):
    W.asked.append(url.rsplit("/", 1)[-1])
    if W.mode == "timeout":
        raise TimeoutError("read timed out")
    if W.mode == "refused":
        return Answer({"status": False, "message": "Invalid Token", "errorcode": "AG8001", "data": None})
    data = W.rows if url.endswith("getPosition") else W.orders
    return Answer({"status": True, "message": "SUCCESS", "errorcode": "", "data": data or None})      # OBSERVED: null when flat


AE.requests = types.SimpleNamespace(get=get, post=lambda *a, **k: (_ for _ in ()).throw(AssertionError("no order call in this test")))

TODAY = dt.datetime.now(tz=AR.IST).date()
res = AR.AngelInstrumentResolver.__new__(AR.AngelInstrumentResolver)
res._lock, res._last_ondemand, res._synced_date = threading.RLock(), 9e18, TODAY
# NIFTY: two weeklies and the monthly of January 2027, the weekly of 2 Feb and that month's monthly. BANKNIFTY: monthlies only.
EXP = {"NIFTY": [dt.date(2027, 1, 5), dt.date(2027, 1, 12), dt.date(2027, 1, 26), dt.date(2027, 2, 2), dt.date(2027, 2, 23), dt.date(2027, 11, 9),
                 dt.date(2027, 11, 30)],
       "BANKNIFTY": [dt.date(2027, 1, 26), dt.date(2027, 2, 23)]}
res._index = {(n, e.isoformat(), 26000, o): (f"{n}{e:%d%b%y}26000{o}".upper(), "1") for n, es in EXP.items() for e in es for o in ("CE", "PE")}

KITE = "NIFTY2710526000CE"                 # 5 Jan 2027, a weekly
ANG = "NIFTY05JAN2726000CE"


def row(sym=ANG, qty="65", product="CARRYFORWARD", exchange="NFO", **more):
    return dict(tradingsymbol=sym, netqty=qty, producttype=product, exchange=exchange, netprice="101.5", ltp="99.0", **more)


ex = AE.AngelOneExecutor(W, resolver=res)
router = ExecutionRouter(ex)


def facade():
    """What a bindable strategy really holds: the router behind the account facade."""
    from app.execution.strategy_executor import StrategyExecutor
    return StrategyExecutor("TSG_V1", build=lambda b: router, resolve=lambda: "ANGELONE", is_open=lambda: 0,
                            pin_path=Path(tempfile.mkdtemp()) / "pin.json")
router.broker = "ANGELONE"


def reset(mode="ok", rows=(), orders=(), ready=True):
    W.mode, W.rows, W.orders, W.ready = mode, list(rows), list(orders), ready


def strict():
    fn = getattr(router, "get_open_positions_or_none")
    return fn()


print("── the strict read of the positions ──")
for tc, name, kw in (("TC-EXEC-0436", "Angel One refuses (Invalid Token)", dict(mode="refused")),
                     ("TC-EXEC-0437", "no session", dict(ready=False)),
                     ("TC-EXEC-0438", "the call times out", dict(mode="timeout")),
                     ("TC-EXEC-0439", "an answer that is not JSON", dict(mode="html"))):
    reset(rows=[row()], **kw)

    def _t(tc=tc, name=name):
        check(f"{tc} {name}: the positions cannot be read (None, not an empty list)", strict() is None, strict())
        try:
            got = BT.positions_strict(router)
        except BT.BrokerUnreadable:
            got = "unreadable"
        except Exception as e:
            got = f"raised {type(e).__name__}"
        check(f"{tc}b {name}: every strict caller is told it cannot be read", got == "unreadable", got)
        check(f"{tc}c {name}: read_positions says the same", BT.read_positions(router) is None, BT.read_positions(router))
    guarded(tc, _t)


def _flat():
    reset()
    check("TC-EXEC-0440 a flat account (status true, data null): an empty list, a real answer", strict() == [] and BT.positions_strict(router) == [], strict())


guarded("TC-EXEC-0440", _flat)


def _held():
    reset(rows=[row(), row("NIFTY05JAN2726000PE", "-130", "INTRADAY")])
    got = {p["tradingsymbol"]: (p["quantity"], p["product"], p["average_price"]) for p in strict()}
    check("TC-EXEC-0441 a held row comes out as the app knows it: its name, its quantity, NRML / MIS",
          got == {KITE: (65, "NRML", 101.5), "NIFTY2710526000PE": (-130, "MIS", 101.5)}, got)
    check("TC-EXEC-0441b …and every reader sees the lots", BT.read_positions(router) == {KITE: 65, "NIFTY2710526000PE": -130}, BT.read_positions(router))


guarded("TC-EXEC-0441", _held)


def _names():
    want = {"NIFTY12JAN2726000CE": "NIFTY2711226000CE", "NIFTY26JAN2726000CE": "NIFTY27JAN26000CE", "NIFTY02FEB2726000PE": "NIFTY2720226000PE",
            "NIFTY23FEB2726000PE": "NIFTY27FEB26000PE", "NIFTY09NOV2726000CE": "NIFTY27N0926000CE", "BANKNIFTY26JAN2726000CE": "BANKNIFTY27JAN26000CE"}
    reset(rows=[row(a) for a in want])
    got = [p["tradingsymbol"] for p in strict()]
    check("TC-EXEC-0442 weekly, monthly (the last of its month), a November weekly and BankNifty get the app's name", got == list(want.values()), got)
    for tc, what, bad in (("TC-EXEC-0443", "a contract that Angel One's list does not have", "NIFTY19JAN2726000CE"),
                          ("TC-EXEC-0443b", "a NIFTY option name in a form the app does not know", "NIFTY2027012026000CE")):
        reset(rows=[row(), row(bad)])
        check(f"{tc} {what}: the whole read counts as not read, never a list without it", strict() is None, strict())
    reset(rows=[dict(tradingsymbol=ANG, producttype="CARRYFORWARD", exchange="NFO")])
    check("TC-EXEC-0443c a row without a quantity: not read", strict() is None, strict())
    reset(rows=[row(), row("SBIN-EQ", "-100", "DELIVERY", "NSE"), row("NIFTYNXT5026JAN27FUT", "25"), row("NIFTY19JAN2726000CE", "0")])
    got = [(p["tradingsymbol"], p["quantity"]) for p in strict()]
    check("TC-EXEC-0444 other rows pass as they are, and a closed row (quantity 0) is left out, its name never looked up",
          got == [(KITE, 65), ("SBIN-EQ", -100), ("NIFTYNXT5026JAN27FUT", 25)], got)


guarded("TC-EXEC-0442", _names)


def _old_list():
    fetched = []
    res.ensure_fresh_for_live = lambda: fetched.append(1)
    old, res._synced_date = res._synced_date, TODAY - dt.timedelta(days=9)
    try:
        reset(rows=[row()])
        got = strict()
        check("TC-EXEC-0456 a contract list some days old names the contracts it has, without waiting for a download",
              [p["tradingsymbol"] for p in got or []] == [KITE] and not fetched, (got, fetched))
        reset(rows=[row("NIFTY19JAN2726000CE")])
        got = strict()
        check("TC-EXEC-0456b …a contract it lacks asks for a fresh list (at most one download a day); still missing: not read", got is None and fetched == [1], (got, fetched))
    finally:
        res._synced_date = old
        del res.ensure_fresh_for_live


guarded("TC-EXEC-0456", _old_list)

print("── the order list, and the page's read ──")


def _orders():
    reset("refused")
    for tc, what, fn in (("TC-EXEC-0445", "the order list", ex.get_orders), ("TC-EXEC-0446", "the positions for the page", ex.get_open_positions)):
        try:
            got = fn()
        except Exception as e:
            got = f"raised {type(e).__name__}"
        check(f"{tc} {what}: a refusal is not an empty list", str(got).startswith("raised"), got)
    f = ex.get_order_fill("1")
    check("TC-EXEC-0447 the fill of an order after a refusal: not found, which is 'still pending', never rejected", f["found"] is False and f["status"] is None, f)
    reset()
    check("TC-EXEC-0448 no order yet today (data null): an empty list", ex.get_orders() == [] and ex.get_open_positions() == [])
    reset(rows=[row()], orders=[{"orderid": "1", "status": "complete", "tradingsymbol": ANG}])
    check("TC-EXEC-0448b the order list and the page's rows stay as Angel One sends them", ex.get_orders()[0]["orderid"] == "1"
          and ex.get_open_positions()[0]["netqty"] == "65")


guarded("TC-EXEC-0445", _orders)

print("── outside the session ──")


def _session():
    real = BT.session_open
    try:
        reset(rows=[row()])
        for open_, tc in ((False, "TC-EXEC-0449"), (True, "TC-EXEC-0450")):
            BT.session_open = lambda o=open_: o
            got = []
            for fn in (BT.positions_strict, BT.gtts_strict):
                ex.get_gtts = lambda: [{"id": "7", "status": "NEW"}]
                try:
                    fn(router, in_session_only=True)
                    got.append("read")
                except BT.BrokerUnreadable:
                    got.append("nothing inferred")
            want = ["read", "read"] if open_ else ["nothing inferred", "nothing inferred"]
            check(f"{tc} {'in' if open_ else 'outside'} the session the monitors of an Angel One trade {'read' if open_ else 'conclude nothing'}",
                  got == want and BT.infer_allowed(router) is open_, (got, BT.infer_allowed(router)))
        BT.session_open = lambda: False
        check("TC-EXEC-0451 a read that has no session rule (start-up, an exit) still answers outside the session", BT.positions_strict(router) != [])
    finally:
        BT.session_open = real
        ex.__dict__.pop("get_gtts", None)


guarded("TC-EXEC-0449", _session)

print("── the callers ──")


def _bb():
    import app.engine.bb_options.bb_trade_state_manager as BB
    LTPStore.update(KITE, 99.0)
    closed = []
    BB.close_trade = lambda **kw: closed.append(kw["trade_id"])
    for tc, what, kw, want in (("TC-EXEC-0452", "refused", dict(mode="refused", rows=[row()]), []),
                               ("TC-EXEC-0452b", "the lots are held", dict(rows=[row()]), []),
                               ("TC-EXEC-0452c", "really flat", dict(), ["T1"])):
        reset(**kw)
        closed.clear()
        f = Path(tempfile.mkdtemp()) / "bb.json"
        f.write_text('{"leg1": {"trade_id": "T1", "symbol": "%s", "qty": 65, "sl_price": 80, "tp_price": 140, "gtt_id": null}}' % KITE)
        m = BB.BBTradeStateManager("CE", "BB_V1", router, f)
        check(f"{tc} Bollard restarts with an open LIVE trade, Angel One {what}: "
              + ("the trade stays open" if not want else "the trade is booked closed"), closed == want and m.in_trade == (not want), (closed, m.in_trade))


guarded("TC-EXEC-0452", _bb)


def _tma():
    from app.engine.tma.tma_gtt_monitor import TMAGTTMonitor
    mon = TMAGTTMonitor(router, types.SimpleNamespace(group=None))
    sell = {"symbol": KITE, "qty": 65}
    for tc, what, kw, want in (("TC-EXEC-0453", "refused", dict(mode="refused"), True), ("TC-EXEC-0453b", "the short is held", dict(rows=[row(qty="-65")]), True),
                               ("TC-EXEC-0453c", "really flat", dict(), False)):
        reset(**kw)
        check(f"{tc} Tempo asks whether its short is still there, Angel One {what}: {'yes' if want else 'no'}", mon._position_open(sell) is want)


guarded("TC-EXEC-0453", _tma)


def _exits():
    """Ember, Outrider and Breaker sell only when the broker shows the lots: with no strict read they could never sell at Angel One."""
    from app.engine.brk.brk_manager import BrkManager
    me = types.SimpleNamespace(executor=router)
    reset(rows=[row()])
    held = BrkManager._broker_flat(me, KITE)
    reset()
    flat = BrkManager._broker_flat(me, KITE)
    reset("refused", rows=[row()])
    refused = BrkManager._broker_flat(me, KITE)
    check("TC-EXEC-0454 Breaker's exit at Angel One: held → it sells; flat → booked; refused → not taken as flat", (held, flat, refused) == (False, True, False),
          (held, flat, refused))


guarded("TC-EXEC-0454", _exits)


def _kill():
    from app.execution import kill_check as KC
    KC._ex = lambda sid: router
    check("TC-EXEC-0455 KILL: Angel One still has no strict list of stop orders, so what is left there stays 'not checked'", KC.can_ask("BB_V1") is False)


guarded("TC-EXEC-0455", _kill)


# ── what the review found: two more callers that the strict read wakes up ──
def _tempo_restart():
    from app.engine.tsg import tsg_manager as TM
    W.ready = True
    reset(orders=[{"orderid": "A1", "status": "open", "transactiontype": "SELL", "tradingsymbol": ANG, "filledshares": "0"}])
    m = TM.TsgManager.__new__(TM.TsgManager)
    m.executor, m._clock = router, lambda: 10_000.0
    m._core = types.SimpleNamespace(legs={})
    got = m._look_up_entry(types.SimpleNamespace(symbol=KITE, qty=65, is_short=True, leg_id="S1", action="SELL"), {"tag": "T1", "ts": 0})
    check("TC-EXEC-0457 Tempo restarts with an entry order working at Angel One, whose orders carry no tag: not told, never \"did not reach the broker\"",
          got[0] is None and "order book" in got[1], got)


guarded("TC-EXEC-0457", _tempo_restart)


def _through_facade():
    from app.engine.tsg import tsg_manager as TM
    f = facade()
    reset()
    m = TM.TsgManager.__new__(TM.TsgManager)
    m.executor, m._clock = f, lambda: 10_000.0
    m._core = types.SimpleNamespace(legs={})
    got = m._look_up_entry(types.SimpleNamespace(symbol=KITE, qty=65, is_short=True, leg_id="S1", action="SELL"), {"tag": "T1", "ts": 0})
    check("TC-EXEC-0459 Angel One is known also through the account facade the strategy holds",
          BT.is_angel(f) and BT.is_angel(router) and got[0] is None and "order book" in got[1], (BT.is_angel(f), got))


guarded("TC-EXEC-0459", _through_facade)


def _scalp_slot():
    from app.trading import trade_state_manager as TS
    closed, clock = [], [1000.0]
    TS.close_trade = lambda **k: closed.append(k)
    TS.time = types.SimpleNamespace(time=lambda: clock[0])
    TS.LTPStore = types.SimpleNamespace(has_any=lambda: True, get=lambda s: 50.0)
    m = TS.TradeStateManager.__new__(TS.TradeStateManager)
    m.executor, m.name, m._save_state, m._send_exit_notification = router, "CE", lambda: None, lambda i: None
    m._log = lambda *a: None
    held = lambda: types.SimpleNamespace(trade_id="t1", symbol=KITE, trade_direction="LONG", gtt_id=None, sl_price=10.0, tp_price=90.0)
    m.active_trade, m.in_trade, m.selection_locked = held(), True, True
    ready, was = True, BT.session_open
    try:
        reset()
        BT.session_open = lambda: False
        m.reconcile_with_broker()
        clock[0] += 600
        m.reconcile_with_broker()
        check("TC-EXEC-0458 a scalp trade at Angel One: nothing is read into a flat account outside the session", not closed, closed)
        BT.session_open = lambda: True
        m.reconcile_with_broker()
        clock[0] += 60
        m.reconcile_with_broker()
        check("TC-EXEC-0458b …in the session one flat read, or one minute of them, closes nothing", not closed, closed)
        reset(rows=[row()])
        m.reconcile_with_broker()
        reset()
        m.reconcile_with_broker()
        clock[0] += 60
        m.reconcile_with_broker()
        check("TC-EXEC-0458c …seen held again, the two minutes start anew", not closed, closed)
        clock[0] += 61
        m.reconcile_with_broker()
        check("TC-EXEC-0458d …flat for two minutes: closed", len(closed) == 1 and m.active_trade is None, closed)
        closed.clear()
        m.executor, m.active_trade, m._flat_since = facade(), held(), None
        m.reconcile_with_broker()
        check("TC-EXEC-0458e …through the account facade too, one flat read closes nothing", not closed, closed)
        reset("refused")
        clock[0] += 600
        m.reconcile_with_broker()
        reset()
        m.reconcile_with_broker()
        check("TC-EXEC-0458f …a read that fails in between starts the two minutes anew", not closed, closed)
    finally:
        BT.session_open = was


guarded("TC-EXEC-0458", _scalp_slot)

print(f"\n{len(FAILS)} failed" if FAILS else "\nall passed")
sys.exit(1 if FAILS else 0)
