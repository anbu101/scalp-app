# backend/app/execution/test_same_strike_ledger.py
#
# ── SAME_STRIKE_20270101 ── (TD-443; DEF-441, DEF-442) "An order of one strategy should not close any other strategy's legs when both
# chose the same strike": the part that holds for the whole account. Who holds a contract is read from the trade book whatever the
# licence says now and whatever mode a strategy is in now, a stop order that could not be taken off keeps others out of its contract,
# and an order whose first answer was lost is looked for, also when the second relay brought a refusal.
#   the real trade book, licence state, ledger, order layer (StrategyExecutor -> ExecutionRouter), broker check, ZerodhaOrderExecutor and
#   Scala's slot, in front of a Kite-shaped account. Every case ends with what the ACCOUNT holds, against the books.
#
#   the licence (DEF-441)
#   TC-STRK-0180  the licence ends while Ember holds an option: Velvet's sale of it is refused, the account keeps Ember's units
#   TC-STRK-0181  ... a contract nobody holds can be sold as before; a licence that is valid refuses as before
#   TC-STRK-0182  the broker check compares a strategy without licence while it has an open LIVE leg, and leaves it out without one
#   TC-STRK-0183  the broker check goes on when the licence ends with LIVE legs open, and reports a leg that is gone; it rests when none is open
#   TC-STRK-0184  a standard licence: the broker check stays off, also when that licence ends
#   TC-STRK-0185  licence ended, two strategies in one contract, one has closed today: no false "today's fills differ"
#   TC-STRK-0186  the check of the stop orders looks at a strategy without licence while it holds a LIVE leg
#   rows that cannot be read (DEF-441)
#   TC-STRK-0190  Ember set to PAPER still holds real units and its rows cannot be read: Velvet's sale is refused
#   TC-STRK-0191  what was read last counts for 100 seconds as held; after that the strategy is still "not known"
#   TC-STRK-0192  a strategy on PAPER that never had a LIVE leg and cannot be read stops nobody
#   TC-STRK-0193  the rows can be read again and the leg is closed: the contract is free at once
#   TC-STRK-0194  after four days without one good read a strategy on PAPER stops nobody any more
#   TC-STRK-0195  a strategy that answers for itself (a registered view) is not overruled by what was read last
#   TC-STRK-0196  nothing at all can be read: the same as 0190
#   TC-STRK-0197  what was read last runs out before anyone books a missing part as gone (two minutes)
#   a stop order left at Zerodha (DEF-441)
#   TC-STRK-0200  Ember's stop order could not be taken off: Velvet's wing in that option is refused, and the late stop order hits nobody
#   TC-STRK-0201  a condor's stop order (it buys back) could not be taken off: Velvet's sale there is refused
#   TC-STRK-0202  the strategy's own old stop order counts for its next entry too, until it is off (since OWN_STOP_20270102; before that it did not)
#   TC-STRK-0203  free again as soon as the stop order is off; one that has fired long ago ("spent") never counted
#   TC-STRK-0204  after a restart: the list of a strategy that is not running counts too
#   TC-STRK-0205  a strategy on the other broker account is not stopped
#   TC-STRK-0206  no file is read while strategies choose their strikes
#   TC-STRK-0207  the disk is full and the list cannot be written: the stop order still counts
#   TC-STRK-0208  an exit is never stopped by it
#   TC-STRK-0209  stop_fired: True only for a stop order whose own order is out
#   ... and it fires (DEF-494, OWN_STOP_20270102): the option stays shut, unless that was the exit of a trade after all
#   TC-STRK-0434  shut for everybody; free as soon as the app books its sale as the exit of that trade, which its strategy still has in its book
#   TC-STRK-0435  booked before the app looks at the list: free at once
#   TC-STRK-0436  two orders: free when both are booked; one that has filled nothing does not count
#   TC-STRK-0437  Zerodha does not say which order it has sent: shut, whatever else the app books
#   TC-STRK-0439  its trade is over, and another strategy takes that order for its own exit: still shut, a part of it can be left in the account
#   TC-STRK-0440  Zerodha has refused its order: nothing was traded, the option is free; not when that is said of one of two orders, or of none
#   TC-STRK-0441  its order has filled in part, and the app cancels the rest: shut
#   TC-STRK-0442  two tries of one list at the same time: the user is told once
#   TC-STRK-0443  there is no gap between the list and the lock, and the message waits for neither
#   TC-STRK-0444  found by the broker check's job, for a strategy that does not run: shut
#   TC-STRK-0445  Timberwolf, which asks about the others only, is kept out as well
#   TC-STRK-0449  what does not count as "its trade is still in the book": a claim, another strategy's trade there, a trade in another option
#   TC-STRK-0450  two orders, one booked before the trade was over, the other one later by somebody: still shut
#   ... and its strategy does not run: OFF since the last start, or without a licence (DEF-441)
#   TC-STRK-0275  the broker check's job takes the armed stop order off, on every licence; the contract is free, and the order cannot fire any more
#   TC-STRK-0276  the user has deleted it in Kite, as he was told: the contract is free at the next look, not only at its expiry
#   TC-STRK-0277  Zerodha does not let it go: refused and tried on, said once in ten minutes, and said when it is off
#   TC-STRK-0278  a strategy that runs takes its own off: the job leaves its list alone, and after a start it waits for it
#   TC-STRK-0279  no call at 09:15 to 09:18, before 09:10, after 15:45, or without an old stop order; an error there does not stop the check
#   TC-STRK-0280  it has fired meanwhile: said, and the list is empty
#   who sold what, shortly after another strategy's entry (DEF-439)
#   TC-STRK-0281  Ember bought a minute ago and shows its trade; the whole line is closed in Kite: Velvet sends nothing
#   TC-STRK-0282  ... Ember has booked that first and shows nothing any more: Velvet sends nothing either
#   TC-STRK-0283  an order that is really on its way (not filled, filled in part, or in the middle of its orders) is still "cannot be told"
#   TC-STRK-0284  Breaker, known by its open row only: on its way for the first minute, then its lots are its lots
#   TC-STRK-0285  nobody has touched anything: the exit asks no more and sleeps no more than before, and no one may open the other side
#   an order without an answer (DEF-442)
#   TC-STRK-0215  stop order: no answer from relay 1, a refusal from relay 2; it arrives 20 s later: taken off, said once
#   TC-STRK-0216  the same with an order to buy back: the late one is cancelled, or said when it has filled
#   TC-STRK-0217  a refusal as the first answer: nothing looked up, nothing watched, sure as before
#   TC-STRK-0218  the same with the direct call as the last way
#   TC-STRK-0219  Sphinx's and Ember's order code keeps its note of such an order (not "surely refused")
#   Scala after a restart
#   TC-STRK-0225  Scala and Velvet are short in one option: Scala keeps its own quantity and price, and buys back only its own
#   TC-STRK-0226  Scala alone, half of it bought back by hand: the half that is left, as before
#   TC-STRK-0227  Scala alone, more sold by hand in Kite: never more than its own quantity
#   TC-STRK-0228  nobody can say who else holds the option: Scala keeps its own quantity
#
# Run:  python3 scripts/run_suites.py backend/app/execution/test_same_strike_ledger.py
import os
import sqlite3
import sys
import tempfile
import threading
import time
import types
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
os.environ.setdefault("SCALP_TEST_MODE", "1")

from app.execution import broker_truth as BT                          # noqa: E402
from app.engine.scalp_common import live_exit as LX                   # noqa: E402
from app.execution import executor_factory as EF                      # noqa: E402
from app.execution import strategy_executor as SE                     # noqa: E402
from app.execution import testkit_fake_kite as TK                     # noqa: E402
from app.execution.execution_router import ExecutionRouter            # noqa: E402
from app.api import closed_recent_routes as CR, fleet_today_routes as F  # noqa: E402
from app.config import strategy_loader as SL                          # noqa: E402
import app.config.account_bindings as AB                              # noqa: E402
from app.license import license_state as LS                           # noqa: E402
from app.recon import recon_core as RC, stop_audit as SA              # noqa: E402
import app.trading.recovery as REC                                    # noqa: E402
from app.trading import trade_state_manager as TSM                    # noqa: E402
from app.db.paper_trades_repo import insert_paper_trade, close_paper_trade  # noqa: E402

SENT = TK.isolate()                                                   # no Telegram, no bell, a database of its own
from app.db.sqlite import get_conn                                    # noqa: E402
from app.db.migrations.runner import run_migrations                   # noqa: E402
run_migrations(get_conn())

FAILS = []
X, Y = "NIFTY27JAN0525850PE", "NIFTY27JAN0525800PE"
MODES, BINDINGS, UNREAD = {}, {}, set()                               # {strategy: mode}, {strategy: account}, strategies whose rows cannot be read
ALL = {"strategies": ["*"], "ui_level": "admin"}
IST = timezone(timedelta(hours=5, minutes=30))
_d = datetime.now(IST)
NOON = int(datetime(_d.year, _d.month, _d.day, 12, 0, tzinfo=IST).timestamp())
_time, _sleep, _legs = time.time, time.sleep, CR._legs
AB.load_bindings = lambda: dict(BINDINGS)
SL.load_strategy_config = lambda sid: {"trade_execution_mode": MODES.get(sid, "PAPER")}


def legs_or_locked(sid, warns):
    if sid in UNREAD or "*" in UNREAD:
        raise sqlite3.OperationalError("database is locked")
    return _legs(sid, warns)


CR._legs = legs_or_locked


def check(name, cond, detail=""):
    print(f"[{'ok  ' if cond else 'MISS'}] {name}" + (f"\n         -> {detail}" if detail != "" and not cond else ""))
    if not cond:
        FAILS.append(name)


def licence(status="VALID", ents=ALL):
    LS.LICENSE_STATUS, LS.ENTITLEMENTS = LS.LicenseStatus[status], dict(ents)


def again():
    """The 3-second memory of the trade book is over."""
    BT._DB_BOOK["ts"] = 0.0


def fresh():
    time.time, time.sleep = _time, _sleep
    BT.LEDGER._clock = lambda: time.time()
    get_conn().execute("DELETE FROM trades")
    get_conn().execute("DELETE FROM paper_trades")
    get_conn().commit()
    MODES.clear(), BINDINGS.clear(), UNREAD.clear()
    BT.LEDGER.clear()
    BT._REFUSED_SEEN.clear()
    BT._DB_BOOK.update(ts=0.0, who={}, bad=[], err="")
    for name in ("_DB_LAST", "_KILL_NOW", "_KILL_READ", "_KILL_TRIED"):
        getattr(BT, name, {}).clear()
    for f in BT._kill_dir().glob("*"):
        f.unlink()
    licence()
    RC._STATE.update(pending={}, vpending={}, last=None)
    RC._STATE.pop("on", None)
    SENT["telegram"].clear(), SENT["alerts"].clear()


_n = [0]


def holds(sid, qty, sym=X, px=100.0):
    """An open LIVE row in the trade book. qty < 0 = sold. -> its id"""
    _n[0] += 1
    insert_paper_trade(paper_trade_id=f"r{_n[0]}", strategy_name=sid, trade_mode="LIVE", symbol=sym, token=1, side="PE", entry_price=px,
                       candle_ts=int(time.time()) // 60 * 60, sl_price=70.0, tp_price=0.0, rr=0.0, lots=abs(qty) // 65, lot_size=65, qty=abs(qty),
                       trade_direction="LONG" if qty > 0 else "SHORT", group_id=sid, trade_class=None)
    again()
    return f"r{_n[0]}"


def books():
    """{contract: units} of every open LIVE row, whatever the licence says."""
    return {s: q for s, q in get_conn().execute(
        "SELECT symbol, SUM(CASE WHEN trade_direction='SHORT' THEN -qty ELSE qty END) FROM trades WHERE exit_time IS NULL GROUP BY symbol").fetchall() if q}


class Account(TK.FakeKite):
    """The fake account, with what the last look of a cancel saw, and a stop order that Zerodha does not let go."""
    stuck = False
    race = None

    def __init__(self, **net):
        super().__init__({X: 100.0, Y: 80.0})
        self.net.update(net)
        self.saw = {}

    def cancel_gtt_verified(self, gtt_id, retries=4):
        if self.race:                                                 # it fires while it is being taken off
            px, self.race = self.race, None
            self.set_px(X, px)
        g = self.gtts.get(str(gtt_id)) or {"status": "missing"}
        self.saw[str(gtt_id)] = g["status"] if g["status"] != "active" else "active" if self.stuck else "cancelled"
        return False if self.stuck and g["status"] == "active" else super().cancel_gtt_verified(gtt_id, retries)

    def gtt_last_state(self, gtt_id):
        return self.saw.get(str(gtt_id))


def orders_of(sid, kite):
    """The order layer of one strategy, as the app builds it."""
    return SE.StrategyExecutor(sid, build=lambda b: ExecutionRouter(kite), resolve=lambda: BINDINGS.get(sid, "ZERODHA"), is_open=lambda: 0,
                               pin_path=Path(tempfile.mkdtemp(prefix="strk_pin_")) / "pin.json")


def sent(kite):
    return [(o["transaction_type"], o["tradingsymbol"], o["quantity"], o["src"]) for o in kite.orders]


def tries(fn, *a, **k):
    try:
        fn(*a, **k)
        return None
    except BT.OpenRefused as e:
        return str(e)


# ── the licence ────────────────────────────────────────────────────────────
def t_licence_ends():
    bad = []
    for status, ents in (("EXPIRED", {}), ("REVOKED", {}), ("CLOCK_TAMPER", {}), ("INVALID", {}), ("VALID", {"strategies": ["VET_V1"], "ui_level": "standard"})):
        fresh()
        holds("EMC_V1", 650)
        k = Account(**{X: 650})
        licence(status, ents)
        why = tries(orders_of("VET_V1", k).place_sell_entry, X, 1, 650)
        if not why or "EMC_V1 holds" not in why or sent(k) or k.net != books():
            bad.append((status, why, sent(k), k.net, books()))
    check("TC-STRK-0180 the licence ends (4 ways), or no longer names Ember: Velvet's sale of Ember's option is refused, nothing is sent, the account holds what the books say",
          not bad, bad)


def t_licence_free():
    fresh()
    holds("EMC_V1", 650)
    k = Account(**{X: 650})
    first = tries(orders_of("VET_V1", k).place_sell_entry, X, 1, 650)
    licence("EXPIRED", {})
    why = tries(orders_of("VET_V1", k).place_sell_entry, Y, 1, 650)
    check("TC-STRK-0181 valid licence: refused as before; licence ended: the next strike is free and sold",
          first and "EMC_V1 holds" in first and why is None and sent(k) == [("SELL", Y, 650, "APP")] and k.net == {X: 650, Y: -650}, (first, why, sent(k), k.net))


def t_check_who():
    fresh()
    ids = [s for s in F.FLEET_IDS]
    full = RC.zerodha_strategies()
    licence("VALID", {"strategies": ["VET_V1", "SNX_V1"], "ui_level": "standard"})
    few = RC.zerodha_strategies()
    rid = holds("EMC_V1", 650)
    with_ember = RC.zerodha_strategies()
    licence("EXPIRED", {})
    ended = RC.zerodha_strategies()
    close_paper_trade(paper_trade_id=rid, exit_price=100.0, exit_reason="EOD")
    again()
    check("TC-STRK-0182 the broker check: every strategy on a full licence; the two of a small one; Ember too while it has an open LIVE leg, only Ember when the licence has ended, nobody once it is closed",
          full == ids and few == ["VET_V1", "SNX_V1"] and with_ember == ["VET_V1", "EMC_V1", "SNX_V1"] and ended == ["EMC_V1"] and RC.zerodha_strategies() == [],
          (full, few, with_ember, ended, RC.zerodha_strategies()))


class Kite:
    """Only what the broker check may call."""
    def __init__(self, net, day=()):
        self.net, self.day, self.calls = net, list(day), 0

    def positions(self):
        self.calls += 1
        return {"net": [{"tradingsymbol": s, "exchange": "NFO", "product": "NRML", "quantity": q} for s, q in self.net.items()], "day": self.day}

    def orders(self):
        return []


TOLD = []
RC._alert = lambda text, severity="error": TOLD.append(text)
RC.trading_day = lambda d: True


def polls(kite, n=1, at=NOON):
    """The scheduler's job, n times."""
    TOLD.clear()
    for i in range(n):
        again()
        RC.now_ts, RC.trade_kite = (lambda i=i: at + 45 * i), (lambda: kite)
        RC.recon_job()
    return list(TOLD)


def t_check_goes_on():
    fresh()
    rid = holds("EMC_V1", 650)
    bought = [{"tradingsymbol": X, "exchange": "NFO", "buy_quantity": 650, "buy_value": 65000.0}]
    k = Kite({X: 650}, bought)
    fine = polls(k)
    licence("EXPIRED", {})
    n = k.calls
    same = polls(k, 2)
    went_on = k.calls - n
    gone = polls(Kite({}, bought), 2, NOON + 300)
    close_paper_trade(paper_trade_id=rid, exit_price=100.0, exit_reason="EOD")
    k2 = Kite({Y: 65})
    rests = polls(k2, 2, NOON + 600)
    check("TC-STRK-0183 the licence ends with Ember's LIVE leg open: the broker check goes on, reports the leg that is gone, and rests once no LIVE leg is open",
          not fine and not same and went_on == 2 and len(gone) == 1 and "GHOST" in gone[0] and X in gone[0] and not rests and not k2.calls,
          (fine, same, went_on, gone, rests, k2.calls))


def t_check_standard():
    fresh()
    licence("VALID", {"strategies": ["EMC_V1"], "ui_level": "standard"})
    holds("EMC_V1", 650)
    k = Kite({})
    a = polls(k, 2)
    licence("EXPIRED", {})
    b = polls(k, 2)
    check("TC-STRK-0184 a standard licence: the broker check stays off as before, also after it has ended", not a and not b and not k.calls, (a, b, k.calls))


def t_check_fills():
    fresh()
    holds("TMA_V2", -130)
    rid = holds("IC_V4", -130)
    close_paper_trade(paper_trade_id=rid, exit_price=90.0, exit_reason="SL")
    k = Kite({X: -130}, [{"tradingsymbol": X, "exchange": "NFO", "buy_quantity": 130, "buy_value": 130 * 90.0, "sell_quantity": 260, "sell_value": 260 * 100.0}])
    polls(k)                                                          # (the licence is valid: the check is on)
    licence("EXPIRED", {})
    told = polls(k, 3, NOON + 300)
    check("TC-STRK-0185 licence ended, Timberwolf and Icefield sold one option and Icefield has closed today: nothing differs, nothing is said", not told and k.calls == 4, (told, k.calls))


def t_stop_check():
    fresh()
    k = Account(**{X: 650})
    keep = SA._executor
    SA._executor = lambda: ExecutionRouter(k)
    try:
        rid = holds("EMC_V1", 650)
        licence("EXPIRED", {})
        a = SA.run_once(NOON)
        close_paper_trade(paper_trade_id=rid, exit_price=100.0, exit_reason="EOD")
        again()
        b = SA.run_once(NOON + 240)
    finally:
        SA._executor = keep
    check("TC-STRK-0186 licence ended: the stop orders are checked while Ember holds its LIVE leg, and not once it is closed",
          a.get("ran") and a.get("ok") and not b.get("ran"), (a, b))


# ── rows that cannot be read ───────────────────────────────────────────────
def t_paper_unreadable(every=False):
    fresh()
    holds("EMC_V1", 650)
    k = Account(**{X: 650})
    v = orders_of("VET_V1", k)
    readable = tries(v.place_sell_entry, X, 1, 650)
    again()
    UNREAD.add("*" if every else "EMC_V1")                            # Ember is on PAPER by now; its real units are open
    why = tries(v.place_sell_entry, X, 1, 650)
    other = BT.open_block(Y, "VET_V1", "SELL")
    check(f"TC-STRK-{'0196 nothing at all can be read' if every else '0190 its rows cannot be read'} while Ember, set to PAPER, holds 650 real units: Velvet's sale is refused, nothing is sent, "
          "and nothing else is opened blind",
          readable and "EMC_V1 holds" in readable and why and "EMC_V1" in why and BT.is_unknown(other) and "EMC_V1" in other and not sent(k) and k.net == books() == {X: 650},
          (readable, why, other, sent(k), k.net))


def t_last_read():
    fresh()
    t = [NOON]
    time.time = lambda: float(t[0])
    holds("EMC_V1", 650)
    BT._db_holders()
    UNREAD.add("EMC_V1")
    seen = []
    for dt in (4, 99, 103, 3600):
        t[0] = NOON + dt
        seen.append((BT._db_holders().get(X), bool(BT._db_unknown("VET_V1", set()))))
    time.time = _time
    check("TC-STRK-0191 the rows of Ember (PAPER) cannot be read: for 100 s it still holds what was read last, and it stays \"not known\" as long as nothing can be read",
          seen == [({"EMC_V1": 650}, True), ({"EMC_V1": 650}, True), (None, True), (None, True)], seen)


def t_never_live():
    fresh()
    UNREAD.add("HA_V1")
    k = Account()
    why = tries(orders_of("VET_V1", k).place_sell_entry, X, 1, 650)
    a = (why, sent(k))
    MODES["HA_V1"] = "LIVE"
    again()
    check("TC-STRK-0192 Harbor is on PAPER, never had a LIVE leg and cannot be read: Velvet's sale goes out; were it on LIVE, it would not (as before)",
          a == (None, [("SELL", X, 650, "APP")]) and BT.is_unknown(BT.open_block(Y, "VET_V1", "SELL")), a)


def t_readable_again():
    fresh()
    rid = holds("EMC_V1", 650)
    BT._db_holders()
    UNREAD.add("EMC_V1"), again()
    shut = BT.open_block(X, "VET_V1", "SELL")
    close_paper_trade(paper_trade_id=rid, exit_price=100.0, exit_reason="EOD")
    UNREAD.clear(), again()
    k = Account()
    why = tries(orders_of("VET_V1", k).place_sell_entry, X, 1, 650)
    check("TC-STRK-0193 Ember has closed its trade and can be read again: the contract is free at once", shut and why is None and k.net == {X: -650}, (shut, why, k.net))
    UNREAD.add("EMC_V1"), again()
    check("TC-STRK-0193b ... and when it cannot be read once more, it stops nobody: nothing was open", BT.open_block(Y, "VET_V1", "SELL") is None, BT.open_block(Y, "VET_V1", "SELL"))


def t_four_days():
    fresh()
    holds("EMC_V1", 650)
    BT._db_holders()
    UNREAD.add("EMC_V1")
    got = []
    for days in (3, 5):
        time.time = lambda days=days: _time() + days * 86400
        again()
        got.append(BT.open_block(Y, "VET_V1", "SELL"))
    time.time = _time
    check("TC-STRK-0194 not one good read: three days later (a weekend) it is still \"not known\", after four days a strategy on PAPER stops nobody",
          BT.is_unknown(got[0]) and got[1] is None, got)


class Manager:
    def __init__(self, legs):
        self.legs = legs

    def view(self):
        return dict(self.legs)


def t_view_counts():
    fresh()
    MODES.update(VET_V1="LIVE", TMA_V2="LIVE")
    vet = Manager({X: -130})
    BT.LEDGER.register("VET_V1", vet.view)
    holds("VET_V1", -130)
    BT._db_holders()
    vet.legs = {}                                                     # Velvet has bought its 130 back; its row is closed, and cannot be read now
    UNREAD.add("VET_V1"), again()
    k = Account(**{X: -130})                                          # what is there is Timberwolf's own
    check("TC-STRK-0195 Velvet has closed its leg and says so itself: Timberwolf's 130 stay Timberwolf's, and are not taken for Velvet's by an old read",
          BT.lots_left(ExecutionRouter(k), X, "TMA_V2", True) == 130 and not BT.LEDGER.holders(X, "TMA_V2"), (BT.lots_left(ExecutionRouter(k), X, "TMA_V2", True), BT.LEDGER.holders(X, "TMA_V2")))


def t_runs_out():
    from app.engine.snx_v1 import sphinx_orders as SO
    check("TC-STRK-0197 what was read last runs out before a part that is missing is booked as gone", getattr(BT, "_DB_KEEP_S", 1e9) < min(BT.FLAT_MIN_SPAN_S, SO.NONE_S), (getattr(BT, "_DB_KEEP_S", None), SO.NONE_S))


# ── a stop order left at Zerodha ───────────────────────────────────────────
def left_by(sid, kite, side="SELL", sym=X):
    """The strategy has closed its trade; its stop order is still at Zerodha. -> (GTT id, the strategy's list)"""
    gid = kite.place_gtt_sl_only_long(sym, 650, 70.0) if side == "SELL" else kite.place_gtt_sl_only_short(sym, 650, 130.0)
    kl = BT.GttKillList(sid)
    kl.add(gid, sym, "exit")
    return gid, kl


def t_left_sells():
    fresh()
    k = Account()
    gid, _kl = left_by("EMC_V1", k)
    v = orders_of("VET_V1", k)
    why = tries(v.place_wing_buy if hasattr(ExecutionRouter(k), "place_wing_buy") else v.place_buy, X, 1, 650)
    first = sent(k)
    pick, _ = BT.open_pick([(X, 100.0), (Y, 80.0)], "VET_V1", "BUY", 650, lambda c: c[0] if c else None)
    next_ = tries(v.place_buy, pick[0], 1, 650)
    k.set_px(X, 69.0)                                                 # the old stop order fires now
    check("TC-STRK-0200 Ember's stop order could not be taken off: Velvet may not buy that option as its wing (the reason names the stop order), takes the next strike, and keeps it when the stop fires",
          why and gid in why and "EMC_V1" in why and "stop order" in why and "Kite" in why and not BT.is_unknown(why.split("refused — ", 1)[1]) and not first
          and pick == (Y, 80.0) and next_ is None and k.net.get(Y) == 650, (why, first, pick, next_, k.net))


def t_left_buys():
    fresh()
    k = Account()
    gid, _kl = left_by("IC_V4", k, "BUY")
    why = tries(orders_of("VET_V1", k).place_sell_entry, X, 1, 650)
    check("TC-STRK-0201 Icefield's stop order (it buys back) could not be taken off: Velvet may not sell that option, nothing is sent",
          why and gid in why and "IC_V4" in why and not sent(k) and not k.net.get(X), (why, sent(k)))


def t_left_own():
    fresh()
    k = Account()
    gid, kl = left_by("EMC_V1", k)
    why, none = tries(orders_of("EMC_V1", k).place_buy, X, 1, 650), sent(k)
    named = BT.leftover_stops(X, "EMC_V1")
    kl.drop(gid)
    again = tries(orders_of("EMC_V1", k).place_buy, X, 1, 650)
    # ── OWN_STOP_20270102 ── (DEF-467) until then a strategy's own list stopped only the others
    check("TC-STRK-0202 Ember's own old stop order counts for Ember too, it would sell what Ember buys there: the buy is not sent. Its order code takes the old one off before it buys, and then the buy goes out",
          why and gid in why and none == [] and named == [("EMC_V1", gid)] and again is None and k.net == {X: 650}, (why, none, named, again, k.net))


def t_left_cleared():
    fresh()
    k = Account()
    k.stuck = True
    gid, kl = left_by("EMC_V1", k)
    kl.retry(ExecutionRouter(k), force=True)
    still = BT.open_block(X, "VET_V1", "BUY")
    k.stuck = False
    kl.retry(ExecutionRouter(k), force=True)
    kl.add("777", X, "fired", spent=True)
    why = tries(orders_of("VET_V1", k).place_buy, X, 1, 650)
    check("TC-STRK-0203 refused while Zerodha does not let it go, free as soon as it is off; one that has already fired does not count",
          still and gid in still and why is None and k.net == {X: 650} and not k.active_gtts(), (still, why, k.net))


def t_left_restart():
    fresh()
    k = Account()
    gid, _kl = left_by("BB_V3", k)
    BT._KILL_NOW.clear(), BT._KILL_READ.clear()                       # the app has started again; Beacon is switched off and reads nothing
    why = BT.open_block(X, "VET_V1", "BUY")
    check("TC-STRK-0204 after a restart, by the list on the disk of a strategy that is not running: still refused", why and gid in why and "BB_V3" in why, why)


def t_left_account():
    fresh()
    k = Account()
    left_by("EMC_V1", k)
    BINDINGS["VET_V1"] = "ANGELONE"
    check("TC-STRK-0205 Velvet on the Angel One account: another position, not stopped", BT.open_block(X, "VET_V1", "BUY") is None and BT.leftover_stops(X, "VET_V1") == [], BT.leftover_stops(X, "VET_V1"))


def t_left_reads():
    fresh()
    k = Account()
    left_by("EMC_V1", k)
    BT.open_block(Y, "VET_V1", "BUY")                                 # the first question of the day
    n, real_r, real_g = [0], Path.read_text, Path.glob
    Path.read_text = lambda self, *a, **kw: (n.__setitem__(0, n[0] + 1), real_r(self, *a, **kw))[1]
    Path.glob = lambda self, *a, **kw: (n.__setitem__(0, n[0] + 1), real_g(self, *a, **kw))[1]
    BT._DB_BOOK["ts"] = 1e18
    try:
        for _ in range(200):
            BT.open_block(Y, "VET_V1", "BUY")
        hit = BT.leftover_stops(X)
    finally:
        Path.read_text, Path.glob = real_r, real_g
    check("TC-STRK-0206 200 questions: not one file read, and the list is still known", n[0] == 0 and len(hit) == 1, (n, hit))


def t_left_disk_full():
    fresh()
    k = Account()
    real = Path.write_text

    def full(self, *a, **kw):
        raise OSError(28, "No space left on device")
    Path.write_text = full
    try:
        gid, _kl = left_by("EMC_V1", k)
    finally:
        Path.write_text = real
    why = BT.open_block(X, "VET_V1", "BUY")
    check("TC-STRK-0207 the disk is full and the list cannot be written: the stop order counts all the same", why and gid in why, why)


def t_left_exits():
    fresh()
    k = Account(**{X: 650, Y: -650})
    left_by("EMC_V1", k)
    left_by("EMC_V1", k, "BUY", Y)
    v = orders_of("VET_V1", k)
    v.place_buy_exit(symbol=Y, qty=650, reason="SL")
    v.place_market_sell(symbol=X, qty=650)
    check("TC-STRK-0208 Velvet closes its short and its wing in such contracts: both exits go out", k.flat() and [s[0] for s in sent(k)] == ["BUY", "SELL"], (k.net, sent(k)))


def t_stop_fired():
    fresh()
    k = Account(**{X: 1300})
    r = ExecutionRouter(k)
    gid = k.place_gtt_sl_only_long(X, 650, 70.0)
    never = BT.stop_fired(r, gid)
    k.race = 69.0
    gone = r.cancel_gtt_verified(gid)
    fired = BT.stop_fired(r, gid)
    k.set_px(X, 100.0)
    g2 = k.place_gtt_sl_only_long(X, 650, 70.0)
    r.cancel_gtt_verified(g2)
    off = BT.stop_fired(r, g2)

    def down(_gid):
        raise RuntimeError("no session")
    check("TC-STRK-0209 the stop order fires while it is taken off: the cancel says \"gone\", stop_fired says that its own order has sold (650 are left); one that was really taken off, was never looked at, "
          "or an executor that cannot say: False",
          gone and fired is True and k.net == {X: 650} and never is False and off is False and BT.stop_fired(object(), gid) is False
          and BT.stop_fired(types.SimpleNamespace(gtt_last_state=down), gid) is False, (gone, fired, never, off, k.net))


# ── OWN_STOP_20270102 ── (DEF-494) it has fired: did it sell what belongs to nobody, or was it the exit of its trade after all?
def has_fired(*filled, booked=(), named=True, trade=False, beside=None):
    """Ember has let go of its stop order, and it fires. `filled`: the units of each order that it has sent; `booked`: the app has booked these (their places) as the exit of a trade before it looks at
    its list; `trade`: Ember still has that trade in its book ("says so": it answers for itself, its row is not written); `beside`: writes down first what else there is.
    -> (who may open something in X now, the numbers of these orders)"""
    fresh()
    k = Account(**{X: 650})
    if beside:
        beside()
    gid, kl = left_by("EMC_V1", k)
    if trade == "says so":
        says_so(X)
    elif trade:
        holds("EMC_V1", 650)
    k.set_px(X, 69.0)
    first, ids = k.orders[-1], []
    for n, units in enumerate(filled):
        ids.append(f"Z{n}")
        k.orders.append(dict(first, order_id=ids[-1], quantity=650, filled_quantity=units, status="COMPLETE" if units else "CANCELLED"))
    k.orders.remove(first)
    k.gtts[gid]["orders"] = [{"result": {"order_result": {"order_id": i}}} for i in ids] if named else [{"result": None}]
    BT.claim_orders([ids[n] for n in booked])
    left = kl.retry(ExecutionRouter(k), force=True)
    assert not left and k.gtts[gid]["status"] == "triggered", (left, k.gtts)
    return may_open(), ids


def asked_for():
    assert BT.LEDGER.claim(X, "EMC_V1", "BUY", 650) is None and BT.LEDGER._view("EMC_V1") == {X: 650}


def says_so(sym):
    VIEWS[:] = [type("Ember", (), {"legs": lambda self: {sym: 650}})()]
    BT.LEDGER.register("EMC_V1", VIEWS[0].legs)


def may_open():
    return [(who, side) for who in ("EMC_V1", "SNX_V1", "VET_V1", "TSG_V2") for side in ("BUY", "SELL") if BT.open_block(X, who, side) is None]


def books_exit(ids):
    """The app books these orders as the exit of Ember's trade. -> who may open something in X now"""
    BT.claim_orders(ids)
    get_conn().execute("DELETE FROM trades")
    BT.LEDGER.unregister("EMC_V1")
    BT.LEDGER.unclaim("EMC_V1")
    again()
    return may_open()


def t_left_booked():
    shut, ids = has_fired(650, trade=True)
    everybody = books_exit(ids)
    itself = has_fired(650, trade="says so")
    itself = itself[0], books_exit(itself[1])
    check("TC-STRK-0434 an old stop order has fired, and no strategy books what it sold: nobody opens anything in that option. When the app books it as the exit of that trade after all (Zerodha's lists were behind, "
          "the trade was still in the strategy's book), the option is free from then on", shut == [] and len(everybody) == 8 and itself == (shut, everybody), (shut, everybody, itself))
    at_once, _ = has_fired(650, booked=(0,))
    check("TC-STRK-0435 ...booked before the app looks at its list of old stop orders: free at once", at_once == everybody, at_once)
    one, ids = has_fired(130, 520, booked=(0,), trade=True)
    both = books_exit(ids[1:])
    empty, _ = has_fired(650, 0, booked=(0,))
    check("TC-STRK-0436 ...it has sent two orders: free when both are booked, not with one of them; one that has filled nothing does not count", one == [] and both == empty == everybody, (one, both, empty))
    blank, ids = has_fired(650, named=False)
    BT.claim_orders(ids + ["another one"])
    check("TC-STRK-0437 ...and Zerodha does not say which order it has sent: shut, whatever the app books", blank == [] and may_open() == [], (blank, may_open()))
    over, ids = has_fired(650)
    BT.claim_orders(ids)
    check("TC-STRK-0439 ...Ember's trade was over when it fired. Another strategy that closes its own trade in that option takes the order for its exit, and its trade was smaller: a part of it is left in the account, so it "
          "stays shut", over == [] and may_open() == [], (over, may_open()))
    others = {}
    for name, beside in (("asked for it two minutes ago, its claim is still there", asked_for), ("another strategy's trade there", lambda: holds("SNX_V1", 130)),
                         ("its row: a trade in another option", lambda: holds("EMC_V1", 650, sym=Y)), ("its own answer: a trade in another option", lambda: says_so(Y))):
        now, ids = has_fired(650, beside=beside)
        others[name] = len(now), len(books_exit(ids))
    check("TC-STRK-0449 ...only a trade of Ember's own in that very option is \"still in its book\": not one that it has only asked for, not another strategy's trade there, not its own trade in another option. Whoever books the "
          "order then, the option stays shut", set(others.values()) == {(0, 0)}, others)
    now, ids = has_fired(130, 520, booked=(0,))
    check("TC-STRK-0450 ...it has sent two orders, and the app had booked only one of them when Ember's trade was over: shut, also when somebody books the other one later", now == [] and books_exit(ids) == [], (now, may_open()))
    check("TC-STRK-0445 ...Timberwolf asks about the OTHER strategies only (its own trades it keeps apart itself): kept out of that option as well", all(
        "has fired" in (BT.open_block(X, "TMA_V2", side, False) or "") for side in ("BUY", "SELL")), BT.open_block(X, "TMA_V2", "SELL", False))


def fires(px=69.9, **gtt):
    """Ember's trade is closed, and its old stop order fires: at 69.90 its order sells everything, at 69.00 it waits at 69.80. -> (account, GTT id, the list, its order)"""
    fresh()
    k = Account(**{X: 650})
    gid, kl = left_by("EMC_V1", k)
    k.set_px(X, px)
    return k, gid, kl, k.orders[-1]


def t_left_fired():
    no = {"order_result": {"status": "failed", "order_id": "", "rejection_reason": "Your order price is lower than the current lower circuit limit of 70.65. Place an order within the daily range."}}
    got = []
    for results in ([no], [no, None], [no, {"order_result": {"status": "success", "order_id": ""}}], []):
        k, gid, kl, _o = fires()
        k.orders.clear(), k.net.update({X: 650})
        k.gtts[gid]["orders"] = [{"result": r} for r in results]
        said = []
        left = kl.retry(ExecutionRouter(k), force=True, page=lambda m, sev="error", said=said: said.append((sev, m)))
        got.append((len(may_open()), left, [(sev, "No trade resulted" in m, "unintended trade" in m) for sev, m in said]))
    unsure = (0, 0, [("error", False, True)])
    check("TC-STRK-0440 an old stop order fires, and Zerodha refuses its order (its list says \"failed\", without an order number, as Kite's documentation shows it): nothing was traded, the user is told so, and the option is free. When "
          "that is not said of all its orders, or the list names none yet, it counts as an unintended trade", got == [(8, 0, [("warning", True, False)]), unsure, unsure, unsure], got)

    k, gid, kl, o = fires(69.0)
    o.update(filled_quantity=130, pending_quantity=520)
    k.net[X] -= 130
    said = []
    left = kl.retry(ExecutionRouter(k), force=True, page=lambda m, sev="error": said.append(m))
    check("TC-STRK-0441 its order sells 130 of 650, and the app cancels the rest: the user is told of the 130, and the option is shut",
          left == 0 and o["status"] == "CANCELLED" and len(said) == 1 and "filled 130." in said[0] and may_open() == [], (left, o["status"], said, may_open()))

    k, gid, kl, _o = fires()
    seen, real = [], BT.LEDGER.note_fired
    BT.LEDGER.note_fired = lambda *a, **kw: (seen.append(("the lock", kl.ids())), real(*a, **kw))[1]
    try:
        kl.retry(ExecutionRouter(k), force=True, page=lambda m, sev="error": seen.append(("the message", may_open())))
    finally:
        del BT.LEDGER.note_fired
    check("TC-STRK-0443 the stop order is on the list until the lock is there, and the lock is there before the message goes out, which can take half a minute: at no moment can a strategy open something in that option",
          seen == [("the lock", [gid]), ("the message", [])] and not kl.ids(), (seen, kl.ids()))

    k, gid = rests("TMA_V2", **{X: 650})
    k.set_px(X, 69.9)
    job(k)
    said = [m for m in SENT["telegram"] if gid in str(m)]
    check("TC-STRK-0444 Timberwolf does not run, and the broker check's job finds that its old stop order has fired and has sold: the user is told once of the unintended trade, and the option is shut",
          len(said) == 1 and "unintended trade" in str(said[0]) and may_open() == [] and len(BT.GttKillList("TMA_V2")) == 0, (said, may_open()))


def side_by_side(fired):
    """Two tries of one list at the same time: the first waits for Zerodha's answer until the second is through. -> (what the user is told, how many may open something, what is left on the list)"""
    fresh()
    k = Account(**{X: 650})
    gid, kl = left_by("EMC_V1", k)
    said, asked, answer = [], threading.Event(), threading.Event()
    k.stuck = True
    kl.retry(ExecutionRouter(k), force=True, page=lambda m, sev="error": said.append(m))
    k.stuck = False
    if fired:
        k.set_px(X, 69.9)
    name = "get_gtts" if fired else "cancel_gtt_verified"
    real = getattr(k, name)

    def slow(*a, **kw):
        if threading.current_thread() is first:
            asked.set()
            answer.wait(20)
        return real(*a, **kw)
    setattr(k, name, slow)
    first = threading.Thread(target=lambda: kl.retry(ExecutionRouter(k), force=True, page=lambda m, sev="error": said.append(m)), daemon=True)
    first.start()
    assert asked.wait(20)
    kl.retry(ExecutionRouter(k), force=True, page=lambda m, sev="error": said.append(m))
    answer.set()
    first.join(20)
    return [next((w for w in ("STILL ARMED", "now CANCELLED", "unintended trade") if w in m), m) for m in said], len(may_open()), kl.ids()


def t_left_twice():
    off, fired = side_by_side(False), side_by_side(True)
    check("TC-STRK-0442 Zerodha answers slowly, and a second try begins while the first still waits: that the stop order is off, or that it has fired, is told once, by the try that gets there first",
          off == (["STILL ARMED", "now CANCELLED"], 8, []) and fired == (["STILL ARMED", "unintended trade"], 0, []), (off, fired))


# ── an order without an answer ─────────────────────────────────────────────
def t_relays():
    import app.execution.test_order_once as OO                        # its relays and its account (the watch runs at once, on a clock of its own)
    ZE, C = OO.ZE, OO.Clock
    from app.engine.snx_v1.sphinx_orders import SphinxOrders

    def stop(ex):
        try:
            return ex.place_gtt_sl_only_long(OO.S, 130, 70.0, last_price=100.0), None
        except Exception as e:
            return None, e

    def arrives(at):                                                  # relay A passes the stop order on all the same, at second `at`
        real, left = OO.K.get_gtts, [1]
        params = dict(trigger_type="single", tradingsymbol=OO.S, exchange="NFO", trigger_values=[70.0], last_price=100.0, orders=[{"transaction_type": "SELL", "quantity": 130}])

        def gtts():
            if left and C.t >= at:
                left.clear()
                OO.K.place_gtt(**params)
            return real()
        OO.K.get_gtts = gtts

    ex = OO.setup(("A", "B"), A="lost", B="reject")
    arrives(20.0)
    gid, err = stop(ex)
    armed = OO.K.get_gtts()
    check("TC-STRK-0215 stop order: relay 1 does not answer, relay 2 brings a refusal. It is an error, but not a sure one, and the stop order that arrives 20 s later is taken off and said once",
          gid is None and isinstance(err, ZE.RelayBrokerRejection) and getattr(err, "unclear", None) is True and len(OO.K.gtts) == 1 and not armed
          and len(OO.PAGES) == 1 and "CANCELLED" in OO.PAGES[0]["message"], (gid, repr(err), getattr(err, "unclear", None), armed, OO.PAGES))
    check("TC-STRK-0219 Ember's, Sphinx's and Beacon's order code does not take it for a sure no, and keeps its note", err is not None and SphinxOrders._sure_no(err) is False, err)

    bad = []
    for how, left, said in (("late", 0, "CANCELLED"), ("late_filled", 1, "NOT be cancelled")):
        ex = OO.setup(("A", "B"), A=how, B="reject")
        oid, err = OO.buy_back(ex)
        if oid or not isinstance(err, ZE.RelayBrokerRejection) or len(OO.live()) != left or len(OO.PAGES) != 1 or said not in OO.PAGES[0]["message"]:
            bad.append((how, oid, repr(err), OO.live(), OO.PAGES))
    check("TC-STRK-0216 an order to buy back in the same case: the late one is cancelled while it is open, and said as an error when it has filled", not bad, bad)

    ex = OO.setup(("A", "B"), A="reject", B="ok")
    gid, err = stop(ex)
    oid, err2 = OO.buy_back(ex)
    check("TC-STRK-0217 a refusal as the first answer: no second relay, nothing looked up, no waiting, no watching, and a sure no",
          gid is None and oid is None and C.t == 0.0 and not OO.K.reads and not OO.PAGES and not OO.K.gtts and not OO.K.book and getattr(err, "unclear", None) is None
          and SphinxOrders._sure_no(err) and SphinxOrders._sure_no(err2), (gid, oid, C.t, OO.K.reads, repr(err)))

    ex = OO.setup(("A",), A="lost")
    cfg = dict(ZE._load_relay_config(), allow_direct_fallback=True)
    ZE._load_relay_config = lambda: cfg
    arrives(20.0)
    real = OO.K.place_gtt

    class InputException(Exception):
        pass

    def no(**kw):
        if C.t < 20.0:
            raise InputException("Trigger already met")
        return real(**kw)
    OO.K.place_gtt = no
    gid, err = stop(ex)
    check("TC-STRK-0218 the same when the last way is the direct call: not a sure no, and the late stop order is taken off",
          gid is None and isinstance(err, InputException) and getattr(err, "unclear", None) is True and not SphinxOrders._sure_no(err) and len(OO.K.gtts) == 1 and not OO.K.get_gtts(),
          (gid, repr(err), getattr(err, "unclear", None), OO.K.gtts))


# ── Scala after a restart ──────────────────────────────────────────────────
def scala(net, average, others=()):
    """Scala is short 650 at 100; the app starts again and reads the account. -> (its slot, the account)"""
    fresh()
    k = Account(**net)
    TSM.TradeStateManager._REGISTRY.clear()
    f = Path(tempfile.mkdtemp(prefix="strk_scala_")) / "slot.json"
    m = TSM.TradeStateManager("SCALP_V1", "PE1", ExecutionRouter(k), f, None)
    m.active_trade = TSM.Trade(trade_id="s1", symbol=X, token=1, qty=650, buy_order_id="o1", buy_price=100.0, gtt_id=None, sl_price=130.0, tp_price=60.0,
                               entry_time=float(NOON), state="PROTECTED", candle_ts=NOON, trade_direction="SHORT")
    for sid, q in others:
        holds(sid, q)
    kite = types.SimpleNamespace(orders=lambda: [], positions=lambda: {"net": [{"tradingsymbol": s, "exchange": "NFO", "quantity": q, "average_price": average} for s, q in k.net.items()]})
    REC.ZerodhaManager = lambda: types.SimpleNamespace(is_ready=lambda: True, get_kite=lambda: kite)
    REC.recover_trades_from_zerodha()
    return m, k


def t_scala_shared():
    m, k = scala({X: -1300}, 92.0, [("VET_V1", -650)])
    t = m.active_trade
    got = (t.qty, t.buy_price)
    m._force_exit("MANUAL")
    check("TC-STRK-0225 Scala and Velvet are both short 650 and the app starts again: Scala keeps 650 at 100.00, buys back 650, and Velvet's 650 stay",
          got == (650, 100.0) and sent(k) == [("BUY", X, 650, "APP")] and k.net == books() == {X: -650}, (got, sent(k), k.net, books()))


def t_scala_alone():
    m, k = scala({X: -325}, 101.5)
    t = m.active_trade
    got = (t.qty, t.buy_price, t.state)
    m._force_exit("MANUAL")
    check("TC-STRK-0226 Scala alone, 325 bought back by hand: 325 are left, at the account's average price, and only they are bought back (as before)",
          got == (325, 101.5, "PROTECTED") and sent(k) == [("BUY", X, 325, "APP")] and k.flat(), (got, sent(k), k.net))
    m, k = scala({X: -1300}, 92.0)
    t = m.active_trade
    got = (t.qty, t.buy_price)
    m._force_exit("MANUAL")
    check("TC-STRK-0227 Scala alone, 650 more sold by hand in Kite: Scala stays at its 650 at 100.00 and buys back 650; the user's 650 stay",
          got == (650, 100.0) and sent(k) == [("BUY", X, 650, "APP")] and k.net == {X: -650}, (got, sent(k), k.net))


def t_scala_unknown():
    real = BT.LEDGER.holders
    BT.LEDGER.holders = lambda *a, **k: None
    try:
        m, k = scala({X: -325}, 92.0)
        got = (m.active_trade.qty, m.active_trade.buy_price)
    finally:
        BT.LEDGER.holders = real
    check("TC-STRK-0228 nobody can say who else holds the option: Scala keeps its own 650 at 100.00", got == (650, 100.0), got)


# ── an old stop order whose strategy does not run ──────────────────────────
def rests(sid, side="SELL", **acc):
    """`sid` has left a stop order at Zerodha, and the app has started again with the strategy OFF. -> (account, GTT id)"""
    fresh()
    MODES[sid] = "OFF"
    k = Account(**acc)
    gid, _kl = left_by(sid, k, side)
    del _kl
    for name in ("_KILL_NOW", "_KILL_READ", "_KILL_TRIED"):
        getattr(BT, name, {}).clear()
    EF.get_executor_for_strategy = lambda s: orders_of(s, k)
    return k, gid


def job(k, after=(0, 200), at=NOON):
    """The job of the broker check, `after` so many seconds."""
    for s in after:
        time.time = lambda s=s: _time() + s
        polls(k_idle(), 1, at + s)
    time.time = _time


def k_idle():
    return Kite({}, [])


def t_rest_off():
    bad = []
    for status, ents in (("VALID", ALL), ("VALID", {"strategies": ["EMC_V1"], "ui_level": "standard"}), ("EXPIRED", {})):
        k, gid = rests("TMA_V2", "BUY")
        licence(status, ents)
        before = BT.open_block(X, "EMC_V1", "BUY")
        job(k)
        why = tries(orders_of("EMC_V1", k).place_buy, X, 1, 650)
        k.set_px(X, 131.0)                                            # where the old stop order would have bought 650 more
        if not before or gid not in before or why or k.active_gtts() or k.net != {X: 650}:
            bad.append((status, before, why, k.active_gtts(), k.net))
    check("TC-STRK-0275 Timberwolf is OFF after a restart (full licence, one without it, one that has ended) and its stop order is still armed: the job takes it off, Ember can buy that option, and nothing fires later", not bad, bad)

    k, gid = rests("BB_V1")
    k.gtts[gid]["status"] = "deleted"
    before = BT.open_block(X, "VET_V1", "BUY")
    job(k)
    check("TC-STRK-0276 the user has deleted it in Kite, as the refusal says: the option is free at the next look", before and gid in before and BT.open_block(X, "VET_V1", "BUY") is None,
          (before, BT.open_block(X, "VET_V1", "BUY")))


def t_rest_stuck():
    k, gid = rests("TMA_V2")
    k.stuck = True
    job(k, (0, 200, 245, 290))
    why, said = BT.open_block(X, "VET_V1", "BUY"), [m for m in SENT["telegram"] if "STILL ARMED" in str(m)]
    k.stuck = False
    job(k, (335,))
    end = [m for m in SENT["telegram"] if "is now CANCELLED" in str(m)]
    check("TC-STRK-0277 Zerodha does not let it go: still refused, tried at every look, said once; then it is off, which is said too, and the option is free",
          why and gid in why and len(said) == 1 and len(end) == 1 and BT.open_block(X, "VET_V1", "BUY") is None and not k.active_gtts(), (why, said, end, k.active_gtts()))


def t_rest_runs():
    k, gid = rests("TMA_V2")
    tried = []
    k.cancel_gtt_verified = lambda g, retries=4: tried.append(g) or False
    job(k, (0, 100))
    first = list(tried)
    own = BT.GttKillList("TMA_V2")                                    # Timberwolf runs: once a minute
    for s in range(120, 720, 60):
        time.time = lambda s=s: _time() + s
        own.retry(ExecutionRouter(k))
        job(k, (s + 30,))
    check("TC-STRK-0278 after a start the job leaves the list to its strategy for two and a half minutes, and as long as that one tries once a minute, it does not", not first and len(tried) == 10, (first, len(tried)))


def t_rest_quiet():
    bad = []
    for h, m, goes in ((9, 9, False), (9, 11, True), (9, 16, False), (9, 18, True), (15, 44, True), (15, 45, False)):
        k, gid = rests("TMA_V2")
        getattr(BT, "_KILL_TRIED", {})[str(BT._kill_dir() / "TMA_V2_gtt_kill.json")] = 1.0      # (the app runs since yesterday)
        job(k, (0,), at=NOON - 12 * 3600 + h * 3600 + m * 60)
        if bool(k.active_gtts()) == goes:
            bad.append((h, m, k.active_gtts()))
    k, gid = rests("TMA_V2")
    job(k)
    asked = []
    EF.get_executor_for_strategy = lambda s: asked.append(s)
    job(k, (400, 800))
    check("TC-STRK-0279 old stop orders are tried from 09:10 to 15:45, not in the first minutes of trading, and nobody is asked when none is left", not bad and not asked, (bad, asked))

    k, gid = rests("TMA_V2")
    holds("EMC_V1", 650)

    def broken(s):
        raise RuntimeError("no executor")
    EF.get_executor_for_strategy = broken
    time.time = lambda: _time() + 200
    said = polls(Kite({}, []), 3)
    check("TC-STRK-0279b an error there does not stop the broker check: it still reports Ember's leg that is gone", any(X in m for m in said), said)


def t_rest_fired():
    k, gid = rests("TMA_V2", **{X: 650})
    k.set_px(X, 69.0)
    job(k)
    said = [m for m in SENT["telegram"] if gid in str(m) and "TRIGGERED" in str(m)]
    check("TC-STRK-0280 the old stop order has fired before anybody could take it off: the user is told once to look in Kite, and the option is free", len(said) == 1 and BT.open_block(X, "VET_V1", "BUY") is None
          and len(BT.GttKillList("TMA_V2")) == 0, (said, BT.open_block(X, "VET_V1", "BUY")))


# ── whose lots were sold, shortly after an entry ───────────────────────────
VIEWS = []                                                            # (the ledger does not keep a view alive)


def bought_both(first="EMC_V1", gap=40):
    """`first` has bought 130 of X, `gap` seconds later Velvet 130 as its wing. Each through its order layer. -> (account, clock, {strategy: units})"""
    fresh()
    VIEWS.clear()
    k, t, has = Account(), [float(NOON)], {}
    BT.LEDGER._clock = lambda: t[0]
    k.reads = 0
    real, new = k.get_open_positions_or_none, k._new_order

    def read():
        k.reads += 1
        return real()

    def stamped(*a, **kw):
        n = len(k.orders)
        out = new(*a, **kw)
        for o in k.orders[n:]:
            o["exchange_timestamp"] = int(t[0])
        return out
    k.get_open_positions_or_none, k._new_order = read, stamped
    for sid in (first, "VET_V1"):
        if sid in ("EMC_V1", "VET_V1"):                               # (Breaker has no view: its open row speaks for it)
            VIEWS.append(lambda sid=sid: {X: has[sid]} if has.get(sid) else {})
            BT.LEDGER.register(sid, VIEWS[-1])
        orders_of(sid, k).place_buy(X, 1, 130)
        has[sid] = 130
        if sid == "VET_V1":
            BT.LEDGER.unclaim(sid)                                    # (as Velvet does after its entry)
        elif sid != "EMC_V1":
            holds(sid, 130)
        t[0] += gap if sid == first else 20
    return k, t, has


def by_hand(k, t, n):
    k._new_order(X, "SELL", n, 95.0, src="HAND")
    t[0] += 20


def leaves(k, t, want=130):
    """Velvet's exit, as its code asks: what was closed by hand, and how much may go out; then its sale. -> (by hand, most, seconds slept)"""
    slept, ex = [], orders_of("VET_V1", k)
    n, _px, _ids, room = LX.closed_by_hand("VET_V1", ex, X, False, want, 130, entry_ts=NOON + 30, sleep=slept.append)
    q = want - n if room is None else min(want - n, room)
    if q:
        ex.place_market_sell(X, q)
    return n, room, sum(slept)


def t_hand_soon():
    k, t, has = bought_both()
    by_hand(k, t, 260)
    got = leaves(k, t)
    check("TC-STRK-0281 Ember bought 130 a minute ago and shows them, Velvet the same option; the user closes all 260 in Kite: Velvet counts its 130 as sold and sends nothing, the account is flat (WAS 130 short)",
          got == (130, 0, 0) and k.flat(), (got, k.net))

    k, t, has = bought_both()
    BT.LEDGER.holders(X, "EMC_V1")                                    # Ember looks at its option every few seconds ...
    by_hand(k, t, 260)
    has["EMC_V1"] = 0                                                 # ... and has booked its own 130 as sold
    shared, own = BT.LEDGER.shared(X, "VET_V1"), BT.own_net_qty(orders_of("VET_V1", k), X, "VET_V1")
    check("TC-STRK-0282 Ember has booked the sale by hand first: the option is Velvet's alone now, and its exit sees that nothing is left (WAS: shared for the rest of the 150 seconds, and 130 short)",
          shared is False and own == 0, (shared, own))


def t_still_on_its_way():
    k, t, has = bought_both()
    bad = []
    for name, units, reserved in (("nothing filled", 0, False), ("a part", 65, False), ("in the middle of its orders", 130, True)):
        BT.LEDGER.unclaim("EMC_V1")
        BT.LEDGER.release("EMC_V1")
        has["EMC_V1"] = 0
        BT.open_claim(X, "EMC_V1", "BUY", 130)
        if reserved:
            BT.LEDGER.reserve("EMC_V1", {Y: -130})
        has["EMC_V1"] = units
        if BT.LEDGER.settled(X, "VET_V1") is not None or BT.lots_left(orders_of("VET_V1", k), X, "VET_V1", False) is not None:
            bad.append((name, BT.LEDGER.settled(X, "VET_V1")))
    BT.LEDGER.release("EMC_V1")
    now = BT.LEDGER.settled(X, "VET_V1")
    check("TC-STRK-0283 Ember's buy is not filled, filled in part, or one of several orders under way: still \"cannot be told\"; then it shows all of it: 130 are Ember's", not bad and now == {"EMC_V1": 130}, (bad, now))


def t_row_speaks():
    k, t, has = bought_both("BRK_V1", gap=10)
    early = BT.LEDGER.settled(X, "VET_V1")
    t[0] += 31
    late = BT.LEDGER.settled(X, "VET_V1")
    by_hand(k, t, 260)
    got = leaves(k, t)
    check("TC-STRK-0284 Breaker is known by its open row only: nothing can be told in its first minute, then 130 are Breaker's, and after the user has closed all 260 in Kite Velvet sends nothing",
          early is None and late == {"BRK_V1": 130} and got[:2] == (130, 0) and k.flat(), (early, late, got, k.net))


def t_soon_untouched():
    k, t, has = bought_both()
    k.reads = 0
    other_side = BT.open_block(X, "IC_V4", "SELL")
    got = leaves(k, t)
    after = BT.open_block(X, "IC_V4", "SELL")
    check("TC-STRK-0285 nobody has touched anything: Velvet sells its own 130 after one look and without a pause, Ember's 130 stay, and nobody may sell that option short while Ember has it",
          got == (0, 260, 0) and k.reads == 1 and k.net == {X: 130} and other_side and after and "EMC_V1 holds" in after, (got, k.reads, k.net, other_side, after))


def t_no_time_no_proof():
    """The user's order list can hold a row without a time: where no order may count as proof, it must not either."""
    row = {"order_id": "9901", "tradingsymbol": X, "transaction_type": "BUY", "status": "COMPLETE", "filled_quantity": 130, "average_price": 90.0}
    ex = type("Ex", (), {"get_orders": lambda self: [dict(row)]})()
    t, got = [1_798_700_000.0], []
    for step in (0, 60, 61):
        t[0] += step
        got.append(BT.flat_proven(ex, X, "VET_V1", True, not_before_ts=BT.NO_ORDER_PROVES, clock=lambda: t[0]))
    alone = BT.flat_proven(ex, X, "TSG_V2", True, clock=lambda: t[0])
    check("TC-STRK-0347 a shared option reads empty once, and Kite's list has a filled order without a time (another strategy's stop): that order is no proof, "
          "the leg counts as closed only after three looks over two minutes; where orders may prove it, that row still does", got == [False, False, True] and alone is True, (got, alone))


if __name__ == "__main__":
    for fn in (t_licence_ends, t_licence_free, t_check_who, t_check_goes_on, t_check_standard, t_check_fills, t_stop_check,
               t_paper_unreadable, lambda: t_paper_unreadable(True), t_last_read, t_never_live, t_readable_again, t_four_days, t_view_counts, t_runs_out,
               t_left_sells, t_left_buys, t_left_own, t_left_cleared, t_left_restart, t_left_account, t_left_reads, t_left_disk_full, t_left_exits, t_stop_fired, t_left_booked, t_left_fired, t_left_twice,
               t_rest_off, t_rest_stuck, t_rest_runs, t_rest_quiet, t_rest_fired, t_hand_soon, t_still_on_its_way, t_row_speaks, t_soon_untouched,
               t_scala_shared, t_scala_alone, t_scala_unknown, t_relays, t_no_time_no_proof):
        try:
            fn()
        except Exception as e:
            import traceback
            traceback.print_exc()
            time.time, time.sleep = _time, _sleep
            FAILS.append(f"{getattr(fn, '__name__', fn)}: {e!r}")
    fresh()
    if FAILS:
        print(f"\n{len(FAILS)} FAILED: {FAILS}")
        sys.exit(1)
    print("\nALL SAME_STRIKE LEDGER CHECKS PASSED")
