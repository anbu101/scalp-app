# backend/app/execution/test_broker_truth_mutkill_exit.py
#
# ── MUT_BT_EXIT_20261220 ── (TD-306) broker_truth "exit once" and holder / net-qty helpers:
# the edges the 19 Dec mutation run found unpinned.
#   TC-EXEC-0393  app-order day-file writer: with nothing to write it naps 50 times x 0.1 s, then stops
#   TC-EXEC-0394  app-order day-file writer: ids go one per line into a file in a folder it creates;
#                new work restarts the 50-nap countdown
#   TC-EXEC-0395  app-order persist: one daemon "AppOrdersWriter" thread; a live writer is reused,
#                a dead one replaced
#   TC-EXEC-0396  other strategies' DB holdings: the rows are returned, the unreadable strategy
#                names kept (text before the first ':'), blanks dropped
#   TC-EXEC-0397  DB holdings read failure: nothing known, the error kept as "Type: message"
#                (160 chars at most), never raises
#   TC-EXEC-0398  DB holdings cache: re-read at exactly 3 s, not before
#   TC-EXEC-0399  _db_sids: every strategy of the fleet, whatever the licence allows (SAME_STRIKE_20270101, DEF-441)
#   TC-EXEC-0400  exit-order proof: book unreadable, app orders, wrong side, unpriced orders and bad
#                rows never prove a flat leg, and do not hide a later real exit
#   TC-EXEC-0401  exit-order proof: the order must be at/after the leg's entry (5 s grace, exact edges);
#                with no time helper any time counts
#   TC-EXEC-0402  exit-order proof: the order used is claimed (it proves one leg, once)
#   TC-EXEC-0403  flat_proven: an exit order proves at once and ends the flat run; entry time passed on
#   TC-EXEC-0404  flat_proven: 3 reads over >= 120 s accept; read counting, 600 s forget edge,
#                per strategy and per contract
#   TC-EXEC-0405  flat_proven: the FLAT / FLAT_UNPROVEN log lines word for word
#   TC-EXEC-0406  own_net_qty: an open reading ends a flat run (for that strategy and contract)
#   TC-EXEC-0407  own_net_qty: the shared-contract log names the other holders (or "unknown"),
#                once per 10 min per strategy and contract
#   TC-EXEC-0408  foreign_exit_fill: a zero-quantity order is skipped, not the end of the search;
#                fills before the leg's entry do not count; with no time helper any time counts
#   TC-EXEC-0409  send_exit_once: the order still goes out when the tag context cannot be made
#   TC-EXEC-0410  exit intents are dated by the IST day even on a machine on UTC
#   TC-EXEC-0411  expected_net: another holder unknown -> None (never raises)
# ── EMPTY_TAG_GUARD_20261220 ── (TD-309)
#   TC-EXEC-0433  find_tagged with an empty or missing tag finds nothing (never the first untagged order)
#   TC-EXEC-0434  no tag from the tag maker → no exit note written, the exit still placed once
#   TC-EXEC-0435  a saved note with an empty tag (damaged file) never adopts a manual untagged order
# Run:  cd backend && SCALP_TEST_MODE=1 PYTHONPATH=. python3 app/execution/test_broker_truth_mutkill_exit.py
import os
import sys
import tempfile
import time
import types
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
os.environ.setdefault("SCALP_TEST_MODE", "1")

from app.execution import broker_truth as BT                        # noqa: E402
from app.execution import instance_guard as IG                       # noqa: E402
import app.config.account_bindings as AB                             # noqa: E402

AB.load_bindings = lambda: {}                    # every strategy on one account
FAILS = []
TMP = Path(tempfile.mkdtemp(prefix="bt_mutkill_exit_"))
T0 = 1_795_000_000
X, Y = "NIFTY26DEC24300CE", "NIFTY26DEC24400CE"
_real_time, _real_sleep = time.time, time.sleep


def check(name, cond, detail=""):
    print(f"[{'ok  ' if cond else 'MISS'}] {name}" + (f" — {detail}" if not cond else ""))
    if not cond:
        FAILS.append(name)


class Ex:
    def __init__(self, book=None, boom=False, positions=None):
        self.book, self.boom, self.positions = book or [], boom, positions

    def get_orders(self):
        if self.boom:
            raise RuntimeError("orders: timeout")
        return self.book

    def get_open_positions_or_none(self):
        return self.positions


def o(oid, qty=65, side="BUY", sym=X, st="COMPLETE", px=141.0, ts=T0):
    return {"order_id": oid, "tradingsymbol": sym, "transaction_type": side, "quantity": qty,
            "filled_quantity": qty, "status": st, "average_price": px, "exchange_timestamp": ts}


class no_fill_pick:
    """app.execution.fill_pick cannot be imported inside the block."""
    def __enter__(self):
        import app.execution as pkg
        self.pkg = pkg
        self.mod = sys.modules.get("app.execution.fill_pick")
        self.had = hasattr(pkg, "fill_pick")
        if self.had:
            delattr(pkg, "fill_pick")
        sys.modules["app.execution.fill_pick"] = None

    def __exit__(self, *a):
        if self.mod is not None:
            sys.modules["app.execution.fill_pick"] = self.mod
        else:
            sys.modules.pop("app.execution.fill_pick", None)
        if self.had:
            self.pkg.fill_pick = self.mod
        return False


def fresh():
    BT.LEDGER.clear()
    BT.LEDGER._clock = _real_time
    BT._DB_BOOK.update(ts=1e18, who={}, bad=[], err="")
    BT._FLAT_SEEN.clear()
    BT._SHARED_LOGGED.clear()
    BT.reset_app_orders()


# ── BX-01..03 app-order day file ─────────────────────────────────────────
class _Stop(Exception):
    pass


def run_drain(on_sleep=None, limit=300):
    naps = []

    def fake_sleep(s):
        naps.append(s)
        if on_sleep:
            on_sleep(len(naps))
        if len(naps) > limit:
            raise _Stop("drain never stops")
    time.sleep = fake_sleep
    try:
        BT._app_orders_drain()
        return naps, None
    except Exception as e:
        return naps, e
    finally:
        time.sleep = _real_sleep
        del BT._APP_ORDERS_Q[:]


def t_drain_idle():
    del BT._APP_ORDERS_Q[:]
    naps, err = run_drain()
    check("TC-EXEC-0393 nothing to write: 50 naps of 0.1 s, then the writer stops",
          err is None and naps == [0.1] * 50, (len(naps), naps[:3], err))


def t_drain_writes():
    f1 = TMP / "w" / "a" / "b" / "app_orders_20261220.txt"
    f2 = TMP / "w2" / "app_orders_20261220.txt"
    BT._APP_ORDERS_Q.extend([(f1, "O1"), (f2, "P1"), (f1, "O2")])
    naps, err = run_drain()
    check("TC-EXEC-0394 ids written one per line, folders created, each file its own ids",
          f1.exists() and f1.read_text() == "O1\nO2\n" and f2.read_text() == "P1\n",
          (f1.exists() and f1.read_text(), f2.exists() and f2.read_text()))
    check("TC-EXEC-0394b …then 50 idle naps after the last write", err is None and naps == [0.1] * 50,
          (len(naps), err))

    def late(n):                                   # more work arrives at the 10th nap
        if n == 10:
            BT._APP_ORDERS_Q.append((f2, "P2"))
    naps, err = run_drain(on_sleep=late)
    check("TC-EXEC-0394c new work restarts the countdown: 10 + 50 naps",
          err is None and len(naps) == 60 and f2.read_text() == "P1\nP2\n",
          (len(naps), err, f2.read_text()))


class FakeThread:
    made = []

    def __init__(self, target=None, daemon=None, name=None, **kw):
        self.target, self.daemon, self.name, self.kw = target, daemon, name, kw
        self.started, self.alive = 0, True
        FakeThread.made.append(self)

    def start(self):
        self.started += 1

    def is_alive(self):
        return self.alive


def t_persist():
    real = BT.threading
    old_writer = BT._APP_ORDERS_WRITER[0]
    BT.threading = types.SimpleNamespace(Thread=FakeThread)
    try:
        FakeThread.made.clear()
        BT._APP_ORDERS_WRITER[0] = None
        f = TMP / "p" / "app_orders.txt"
        BT._app_orders_persist(f, "Q1")
        t = FakeThread.made[0] if FakeThread.made else None
        check("TC-EXEC-0395 the first id starts ONE daemon thread named AppOrdersWriter running the drain",
              len(FakeThread.made) == 1 and t.target is BT._app_orders_drain and t.daemon is True
              and t.name == "AppOrdersWriter" and not t.kw and t.started == 1
              and BT._APP_ORDERS_WRITER[0] is t and BT._APP_ORDERS_Q == [(f, "Q1")],
              t and (t.target, t.daemon, t.name, t.kw, t.started))
        BT._app_orders_persist(f, "Q2")
        check("TC-EXEC-0395b a writer still alive is reused (no second thread), the id queued",
              len(FakeThread.made) == 1 and BT._APP_ORDERS_Q == [(f, "Q1"), (f, "Q2")],
              len(FakeThread.made))
        t.alive = False
        BT._app_orders_persist(f, "Q3")
        check("TC-EXEC-0395c a writer that stopped is replaced by a new one",
              len(FakeThread.made) == 2 and FakeThread.made[1].started == 1
              and BT._APP_ORDERS_WRITER[0] is FakeThread.made[1], len(FakeThread.made))
    finally:
        BT.threading = real
        BT._APP_ORDERS_WRITER[0] = old_writer
        del BT._APP_ORDERS_Q[:]


# ── BX-04..07 other strategies' holdings from the DB ─────────────────────
class Book:
    def __init__(self, ret=None, boom=None):
        self.ret, self.boom, self.calls = ret, boom, []

    def __call__(self, sids, *a, **kw):
        self.calls.append(list(sids))
        if self.boom:
            raise self.boom
        return self.ret


def with_db(book, allowed=lambda s: True):
    from app.recon import recon_core as RC
    from app.api import fleet_today_routes as F
    saved = (RC.app_book, F._allowed, BT.DB_FALLBACK)
    RC.app_book, F._allowed, BT.DB_FALLBACK = book, allowed, True

    def undo():
        RC.app_book, F._allowed, BT.DB_FALLBACK = saved
        time.time = _real_time
    return undo


def t_db_rows():
    who = {X: {"VET_V1": -65}, Y: {"TMA_V2": 130}}
    bk = Book(ret=({X: -65}, who, ["TMA_V1: database is locked", "IC_V4:rows:bad", "", ":no name",
                                   " BB_V1 "]))
    undo = with_db(bk)
    try:
        time.time = lambda: 5000.0
        BT._DB_BOOK.update(ts=0.0, who={"OLD": {}}, bad=["OLD"], err="old")
        got = BT._db_holders()
        check("TC-EXEC-0396 the open LIVE rows are returned",
              got == who and BT._DB_BOOK["who"] == who, got)
        check("TC-EXEC-0396b unreadable strategies kept by name (text before the first ':'), blanks dropped",
              BT._DB_BOOK["bad"] == ["BB_V1", "IC_V4", "TMA_V1"], BT._DB_BOOK["bad"])
        check("TC-EXEC-0396c a good read clears the old error", not BT._DB_BOOK["err"], BT._DB_BOOK["err"])
    finally:
        undo()


def t_db_fail():
    bk = Book(boom=ValueError("x" * 300))
    undo = with_db(bk)
    try:
        time.time = lambda: 6000.0
        BT._DB_BOOK.update(ts=0.0, who={X: {"OLD": 1}}, bad=["OLD"], err="")
        try:
            got, raised = BT._db_holders(), None
        except Exception as e:
            got, raised = None, e
        check("TC-EXEC-0397 a failing read: nothing known, never raises",
              raised is None and got == {} and BT._DB_BOOK["who"] == {} and BT._DB_BOOK["bad"] == [],
              (got, raised))
        err = BT._DB_BOOK.get("err")
        check("TC-EXEC-0397b …the error is kept as 'Type: message', 160 chars at most",
              err == ("ValueError: " + "x" * 300)[:160] and len(err) == 160, err)
    finally:
        undo()


def t_db_cache():
    bk = Book(ret=({}, {X: {"VET_V1": -65}}, []))
    undo = with_db(bk)
    try:
        BT._DB_BOOK.update(ts=0.0, who={}, bad=[], err="")
        time.time = lambda: 1000.0
        BT._db_holders()
        time.time = lambda: 1002.9
        BT._db_holders()
        n1 = len(bk.calls)
        bk.ret = ({}, {Y: {"TMA_V2": 65}}, [])
        time.time = lambda: 1003.0
        got = BT._db_holders()
        check("TC-EXEC-0398 cached under 3 s; read again at exactly 3 s",
              n1 == 1 and len(bk.calls) == 2 and got == {Y: {"TMA_V2": 65}}, (n1, len(bk.calls), got))
    finally:
        undo()


def t_db_sids():
    from app.api import fleet_today_routes as F
    ok = {"VET_V1", "TSG_V2"}
    undo = with_db(Book(ret=({}, {}, [])), allowed=lambda s: s in ok)
    try:
        got = BT._db_sids()
        check("TC-EXEC-0399 _db_sids: every strategy of the fleet, in fleet order, whatever the licence allows (an open leg is a fact)",
              got == F.FLEET_IDS and got is not F.FLEET_IDS, got)
    finally:
        undo()


# ── BX-08..10 _exit_order_seen ────────────────────────────────────────────
def seen(book, short=True, nb=None, app=()):
    BT.reset_app_orders()
    for a in app:
        BT.note_app_order(a)
    return BT._exit_order_seen(Ex(book) if book is not None else Ex(boom=True), X, short, nb)


def t_exit_seen_filters():
    check("TC-EXEC-0400 order book unreadable → no proof", seen(None) is False)
    check("TC-EXEC-0400b a foreign COMPLETE BUY proves a short flat (no entry time given)",
          seen([o("F1")]) is True)
    check("TC-EXEC-0400c …a SELL does not (wrong side for a short)", seen([o("F1", side="SELL")]) is False)
    check("TC-EXEC-0400c2 …and does not hide a later BUY", seen([o("F0", side="SELL"), o("F1")]) is True)
    check("TC-EXEC-0400d an app order first does not hide a later foreign exit",
          seen([o("A1"), o("F1")], app=["A1"]) is True)
    check("TC-EXEC-0400e an unpriced COMPLETE order proves nothing",
          seen([o("F0", px=0)]) is False and seen([dict(o("F0"), average_price=None)]) is False)
    check("TC-EXEC-0400f …and does not hide a later priced one", seen([o("F0", px=0), o("F1")]) is True)
    check("TC-EXEC-0400g a broken row is skipped, a later exit still found", seen([None, o("F1")]) is True)


def t_exit_seen_time():
    nb = T0 + 100
    check("TC-EXEC-0401 an exit long before the leg's entry proves nothing",
          seen([o("F1", ts=T0)], nb=nb) is False)
    check("TC-EXEC-0401b exactly at entry → proof", seen([o("F1", ts=nb)], nb=nb) is True)
    check("TC-EXEC-0401c 5 s before entry (grace edge) → proof", seen([o("F1", ts=nb - 5)], nb=nb) is True)
    check("TC-EXEC-0401d 6 s before entry → no proof", seen([o("F1", ts=nb - 6)], nb=nb) is False)
    check("TC-EXEC-0401e an old exit first does not hide a later one",
          seen([o("F0", ts=T0), o("F1", ts=nb)], nb=nb) is True)
    with no_fill_pick():
        r = seen([o("F1", ts=T0)], nb=nb)
    check("TC-EXEC-0401f no time helper: any time counts", r is True, r)


def t_exit_seen_claims():
    BT.reset_app_orders()
    ex = Ex([o("F1")])
    a = BT._exit_order_seen(ex, X, True)
    ids = BT.app_order_ids()
    b = BT._exit_order_seen(ex, X, True)
    check("TC-EXEC-0402 the exit used is claimed: it proves one leg, once",
          a is True and "F1" in ids and b is False, (a, ids, b))


# ── BX-11..13 flat_proven ─────────────────────────────────────────────────
def fp(ex, t, me="VET_V1", sym=X, nb=None, logs=None):
    return BT.flat_proven(ex, sym, me, True, not_before_ts=nb, clock=lambda: t,
                          log=None if logs is None else logs.append)


def t_flat_exit_order():
    fresh()
    check("TC-EXEC-0403 an exit order before the leg's entry does not prove it (entry time passed on)",
          fp(Ex([o("F1", ts=T0)]), T0, nb=T0 + 100) is False)
    fresh()
    ex = Ex([])
    a, b = fp(ex, T0), fp(ex, T0 + 60)
    ex.book = [o("F1", ts=T0 + 130)]
    c = fp(ex, T0 + 130)                      # proven by the order, run of flat reads ended
    d = fp(ex, T0 + 140)                      # F1 is claimed now: a fresh run starts
    check("TC-EXEC-0403b an exit order proves at once and ends the flat run",
          (a, b, c, d) == (False, False, True, False), (a, b, c, d))


def t_flat_counting():
    fresh()
    ex = Ex([])
    r = [fp(ex, T0), fp(ex, T0 + 200)]
    check("TC-EXEC-0404 two flat reads are not enough, even 200 s apart", r == [False, False], r)
    fresh()
    r = [fp(ex, T0), fp(ex, T0 + 60), fp(ex, T0 + 120)]
    check("TC-EXEC-0404b 3 reads spanning exactly 120 s → accepted", r == [False, False, True], r)
    r = [fp(ex, T0 + 130)]
    check("TC-EXEC-0404c …and the run is over: the next flat read starts again", r == [False], r)
    fresh()
    r = [fp(ex, T0), fp(ex, T0 + 600), fp(ex, T0 + 601)]
    check("TC-EXEC-0404d a read exactly 600 s after the last one still counts", r == [False, False, True], r)
    fresh()
    r = [fp(ex, T0), fp(ex, T0 + 400), fp(ex, T0 + 700)]
    check("TC-EXEC-0404e 600 s are counted from the LAST read, not the first", r == [False, False, True], r)
    fresh()
    r = [fp(ex, T0), fp(ex, T0 + 601), fp(ex, T0 + 700)]
    check("TC-EXEC-0404f more than 600 s since the last read → the run starts again",
          r == [False, False, False], r)
    fresh()
    r = [fp(ex, T0, me="VET_V1"), fp(ex, T0 + 60, me="TMA_V2"), fp(ex, T0 + 130, me="VET_V1"),
         fp(ex, T0 + 140, sym=Y), fp(ex, T0 + 150, me="TMA_V2", sym=Y)]
    check("TC-EXEC-0404g reads are counted per strategy and per contract",
          r == [False] * 5, r)


def t_flat_logs():
    fresh()
    ex, logs = Ex([]), []
    fp(ex, T0, logs=logs)
    fp(ex, T0 + 60, logs=logs)
    ok = fp(ex, T0 + 125, logs=logs)
    want = [f"[BROKER_TRUTH][FLAT_UNPROVEN] VET_V1 {X}: reads flat, no exit order in today's book "
            f"(read 1/3) — NOT booked",
            f"[BROKER_TRUTH][FLAT_UNPROVEN] VET_V1 {X}: reads flat, no exit order in today's book "
            f"(read 2/3) — NOT booked",
            f"[BROKER_TRUTH][FLAT] VET_V1 {X}: flat on 3 reads over 125s, no exit order today — "
            f"accepted as closed (exit on an earlier day or outside the app)"]
    check("TC-EXEC-0405 the FLAT_UNPROVEN and FLAT log lines, word for word",
          ok is True and logs == want, logs)
    fresh()
    r = [fp(ex, T0), fp(ex, T0 + 60), fp(ex, T0 + 125)]
    check("TC-EXEC-0405b no log given → same answers", r == [False, False, True], r)


# ── BX-14..15 own_net_qty ─────────────────────────────────────────────────
def t_net_ends_flat_run():
    fresh()
    ex = Ex([], positions=[])
    fp(ex, T0)
    fp(ex, T0 + 60)
    fp(ex, T0 + 60, me="TMA_V2")              # another strategy's run on the contract
    fp(ex, T0 + 60, sym=Y)                    # this strategy's run on another contract
    ex.positions = [{"tradingsymbol": X, "quantity": -65}]
    q = BT.own_net_qty(ex, X, "VET_V1")
    ex.positions = []
    r = fp(ex, T0 + 130)
    check("TC-EXEC-0406 an open reading ends this strategy's flat run on the contract",
          q == -65 and r is False, (q, r))
    r2 = [fp(ex, T0 + 130, me="TMA_V2"), fp(ex, T0 + 130, sym=Y)]
    check("TC-EXEC-0406b …and only that one: the other runs go on counting", r2 == [False, False], r2)
    r3 = [fp(ex, T0 + 200, me="TMA_V2"), fp(ex, T0 + 200, sym=Y)]
    check("TC-EXEC-0406c …(their third read over 120 s accepts)", r3 == [True, True], r3)


class Holder:
    def __init__(self, legs=None, boom=False):
        self.legs, self.boom = dict(legs or {}), boom

    def view(self):
        if self.boom:
            raise RuntimeError("down")
        return dict(self.legs)


def t_net_shared_log():
    fresh()
    a, b = Holder({X: -65, Y: -65}), Holder({X: 130})
    BT.LEDGER.register("IC_V4", a.view)
    BT.LEDGER.register("TMA_V2", b.view)
    me = Holder({X: -65, Y: -65})
    BT.LEDGER.register("VET_V1", me.view)
    ex = Ex([], positions=[{"tradingsymbol": X, "quantity": 0}])
    logs = []
    try:
        clk = [float(T0)]
        time.time = lambda: clk[0]
        q = BT.own_net_qty(ex, X, "VET_V1", log=logs.append)
        check("TC-EXEC-0407 a shared contract → None, and the log names the other holders (not itself)",
              q is None and logs == [f"[BROKER_TRUTH] {X} is also held by IC_V4, TMA_V2 — VET_V1 acts on "
                                     f"its own orders only (net position not used)"], logs)
        BT.own_net_qty(ex, Y, "VET_V1", log=logs.append)
        BT.own_net_qty(ex, X, "TMA_V2", log=logs.append)
        check("TC-EXEC-0407b …logged per strategy AND per contract", len(logs) == 3
              and logs[1].startswith(f"[BROKER_TRUTH] {Y} is also held by IC_V4 — VET_V1")
              and logs[2].startswith(f"[BROKER_TRUTH] {X} is also held by IC_V4, VET_V1 — TMA_V2"), logs)
        n = len(logs)
        clk[0] = T0 + 600.0
        BT.own_net_qty(ex, X, "VET_V1", log=logs.append)
        check("TC-EXEC-0407c …not again at exactly 10 min", len(logs) == n, logs[n:])
        clk[0] = T0 + 600.5
        BT.own_net_qty(ex, X, "VET_V1", log=logs.append)
        check("TC-EXEC-0407d …again just after 10 min", len(logs) == n + 1, logs[n:])
        clk[0] = T0 + 1300.0
        BT.own_net_qty(ex, X, "VET_V1", log=logs.append)
        check("TC-EXEC-0407e …and every 10 min after that", len(logs) == n + 2, logs[n:])
        dead = Holder(boom=True)                # held: the ledger keeps weak references
        BT.LEDGER.register("BB_V1", dead.view)
        logs.clear()
        q = BT.own_net_qty(ex, Y, "TMA_V2", log=logs.append)
        check("TC-EXEC-0407f a holder that cannot be read → None, logged as 'another strategy (unknown)'",
              q is None and logs == [f"[BROKER_TRUTH] {Y} is also held by another strategy (unknown) — "
                                     f"TMA_V2 acts on its own orders only (net position not used)"], logs)
    finally:
        time.time = _real_time
        fresh()


# ── BX-16 foreign_exit_fill ───────────────────────────────────────────────
def t_foreign_fill():
    fresh()
    z = dict(o("Z0"), quantity=0, filled_quantity=0)
    r = BT.foreign_exit_fill(Ex([z, o("F1", qty=65, px=140.0)]), X, True)
    check("TC-EXEC-0408 a zero-quantity order is skipped, the later fill still counted",
          r == (65, 140.0), r)
    fresh()
    with no_fill_pick():
        r = BT.foreign_exit_fill(Ex([o("F1", qty=65, px=140.0, ts=T0)]), X, True,
                                 not_before_ts=T0 + 1000)
    check("TC-EXEC-0408b no time helper: any time counts", r == (65, 140.0), r)
    fresh()
    r = BT.foreign_exit_fill(Ex([o("F0", qty=65, px=150.0, ts=T0), o("F1", qty=65, px=140.0, ts=T0 + 1000)]),
                             X, True, not_before_ts=T0 + 1000)
    check("TC-EXEC-0408c a fill from before the leg's entry is not counted, a later one is",
          r == (65, 140.0), r)
    fresh()


# ── BX-17..19 exit intents ────────────────────────────────────────────────
def t_send_no_tag_ctx():
    BT.INTENT_DIR = TMP / "intent"
    BT._INTENTS.pop("SX1", None)
    real = IG.order_tag
    calls = []

    def boom(tag):
        raise RuntimeError("no tag")
    IG.order_tag = boom
    try:
        try:
            r = BT.send_exit_once("SX1", "k", Ex([]), symbol=X, txn="BUY", qty=65, reason="SL",
                                  place=lambda: calls.append(1) or "NEW", run="R1", now=T0)
        except Exception as e:
            r = e
    finally:
        IG.order_tag = real
    check("TC-EXEC-0409 the tag context cannot be made → the exit is still placed, once",
          r == "NEW" and calls == [1], r)


class UtcMachine(datetime):
    """A machine on UTC at 20:00 on 20 Dec — already 21 Dec in India."""
    @classmethod
    def now(cls, tz=None):
        inst = datetime(2026, 12, 20, 20, 0, tzinfo=timezone.utc)
        return inst.astimezone(tz) if tz is not None else inst.replace(tzinfo=None)


def t_intent_ist_day():
    BT.INTENT_DIR = TMP / "intent"
    BT._INTENTS.pop("SX2", None)
    real = BT.datetime
    BT.datetime = UtcMachine
    try:
        BT.exit_intent_note("SX2", "k", X, "BUY", 65, "SL", now=T0, run="R")
        day = (BT._INTENTS.get("SX2") or {}).get("k", {}).get("day")
        listed = BT.exit_intents("SX2")
        BT._INTENTS["SX2"]["old"] = {"tag": "T", "day": "2026-12-20"}
        listed2 = BT.exit_intents("SX2")
    finally:
        BT.datetime = real
    check("TC-EXEC-0410 an exit note is dated by the IST day (machine on UTC)", day == "2026-12-21", day)
    check("TC-EXEC-0410b …and listed as today's; a note of the UTC date is not",
          set(listed) == {"k"} and set(listed2) == {"k"}, (listed, listed2))


def t_expected_net():
    fresh()
    dead = Holder(boom=True)                    # held: the ledger keeps weak references
    BT.LEDGER.register("IC_V4", dead.view)
    try:
        r = BT.expected_net(X, "VET_V1", -65)
    except Exception as e:
        r = e
    check("TC-EXEC-0411 another holder unknown → expected_net None (never raises)", r is None, r)
    fresh()
    ic = Holder({X: -130})
    BT.LEDGER.register("IC_V4", ic.view)
    r = BT.expected_net(X, "VET_V1", -65)
    check("TC-EXEC-0411b …known → own + others", r == -195, r)
    fresh()


# ── EMPTY_TAG_GUARD_20261220 ── (TD-309) an empty tag never matches an untagged order
def t_empty_tag():
    manual = dict(o("M1"), tag="")
    ours = dict(o("A1"), tag="STAB12")
    book = Ex([manual, ours])
    got = [BT.find_tagged(book, t) for t in ("", None, "  ")]
    check("TC-EXEC-0433 find_tagged: an empty / missing tag finds nothing, never the untagged order",
          got == [(None, True)] * 3, got)
    r = BT.find_tagged(book, "STAB12")
    check("TC-EXEC-0433b …a real tag still finds its order", r[0] and r[0]["order_id"] == "A1" and r[1], r)
    check("TC-EXEC-0433c …an unreadable book with a real tag is still 'cannot tell'",
          BT.find_tagged(Ex(boom=True), "STAB12") == (None, False))

    BT.INTENT_DIR = TMP / "intent"
    BT._INTENTS.pop("SX3", None)
    real = IG.new_order_tag
    IG.new_order_tag = lambda: ""
    calls = []
    try:
        tag = BT.exit_intent_note("SX3", "k", X, "BUY", 65, "SL", now=T0, run="R1")
        notes = BT.exit_intents("SX3")
        r = BT.send_exit_once("SX3", "k", Ex([]), symbol=X, txn="BUY", qty=65, reason="SL",
                              place=lambda: calls.append(1) or "NEW", run="R1", now=T0)
        notes2 = BT.exit_intents("SX3")
    finally:
        IG.new_order_tag = real
    check("TC-EXEC-0434 no tag from the tag maker → no note written, None returned",
          tag is None and notes == {}, (tag, notes))
    check("TC-EXEC-0434b …send_exit_once still places the exit once, and writes no note",
          r == "NEW" and calls == [1] and notes2 == {}, (r, calls, notes2))

    BT._INTENTS.pop("SX4", None)
    BT._INTENTS["SX4"] = {"k": {"tag": "", "symbol": X, "txn": "BUY", "qty": 65, "reason": "SL",
                                "ts": float(T0), "run": "OLD",
                                "day": datetime.now(BT._IST).date().isoformat()}}
    calls = []
    r = BT.send_exit_once("SX4", "k", Ex([manual]), symbol=X, txn="BUY", qty=65, reason="SL",
                          place=lambda: calls.append(1) or "NEW", run="R2", now=T0 + 600)
    check("TC-EXEC-0435 a saved note with an empty tag (damaged) never adopts a manual untagged order: "
          "a new exit is placed", r == "NEW" and calls == [1], (r, calls))
    BT._INTENTS.pop("SX4", None)


if __name__ == "__main__":
    for fn in (t_drain_idle, t_drain_writes, t_persist, t_db_rows, t_db_fail, t_db_cache, t_db_sids,
               t_exit_seen_filters, t_exit_seen_time, t_exit_seen_claims, t_flat_exit_order,
               t_flat_counting, t_flat_logs, t_net_ends_flat_run, t_net_shared_log, t_foreign_fill,
               t_send_no_tag_ctx, t_intent_ist_day, t_expected_net, t_empty_tag):
        try:
            fn()
        except Exception as e:
            import traceback
            traceback.print_exc()
            FAILS.append(f"{fn.__name__}: {e!r}")
    time.time, time.sleep = _real_time, _real_sleep
    BT.INTENT_DIR = None
    BT.LEDGER.clear()
    BT._DB_BOOK.update(ts=0.0, who={}, bad=[], err="")
    import shutil
    shutil.rmtree(TMP, ignore_errors=True)
    if FAILS:
        print(f"\n{len(FAILS)} FAILED: {FAILS}")
        sys.exit(1)
    print("\nALL BROKER_TRUTH EXIT MUTKILL CHECKS PASSED")
