# backend/app/execution/test_open_guard.py
#
# ── OPEN_GUARD_20261217 ── (TD-266) one account-wide rule for every OPENING
# order: never take the other side of a contract this account holds (another
# strategy's leg or the same strategy's), never open while who-holds-what
# cannot be read, and a same-instant pick by two strategies can never cross.
#   TC-EXEC-0310  another strategy SHORT → a BUY is blocked (named); the same side adds up
#   TC-EXEC-0311  another strategy LONG → a SELL is blocked
#   TC-EXEC-0312  the strategy's OWN short blocks its own BUY of that contract
#   TC-EXEC-0313  a holder that cannot be read → UNKNOWN (opposite() let that through)
#   TC-EXEC-0314  rows unreadable for a LIVE strategy on this account → UNKNOWN;
#                 OFF / another account / readable → free
#   TC-EXEC-0315  restart: an unregistered strategy's open LIVE row blocks; the
#                 strategy's own open row blocks its own opposite open
#   TC-EXEC-0316  claims: seen by others, run out (TTL), survive release(), unclaim frees
#   TC-EXEC-0317  claim_many is all or nothing; one basket never sells and buys one contract
#   TC-EXEC-0318  same instant: 2 threads × 400 rounds, a SELL and a BUY claim of one
#                 contract never both succeed
#   TC-EXEC-0319  accounts: a strategy on another account never blocks — unless its
#                 executor is still pinned to this account by an open position
#   TC-EXEC-0320  open_pick(): the next strike; unknown stops; paper = the rule alone
#   TC-EXEC-0321  StrategyExecutor backstop: an opening BUY / SELL the rule refuses raises
#                 OpenRefused and nothing reaches the broker; free ones go and are claimed;
#                 exits on a shared contract are never refused
#   TC-EXEC-0322  backstop with unreadable holdings → refused (never opened blind), paged once
#   TC-EXEC-0323  CL-06: unreadable holdings on a retried entry page only when still blind
#                 5 s later; a final refusal pages at once; blips minutes apart never
# Run:  PYTHONPATH=backend python3 backend/app/execution/test_open_guard.py
import sys
import tempfile
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from app.execution import broker_truth as BT                        # noqa: E402
from app.execution import strategy_executor as SE                   # noqa: E402
import app.config.account_bindings as AB                            # noqa: E402

FAILS = []
X, Y, Z = "NIFTY26DEC24300CE", "NIFTY26DEC24400CE", "NIFTY26DEC24500CE"
BINDINGS = {}
AB.load_bindings = lambda: dict(BINDINGS)


def check(name, cond, detail=""):
    print(f"[{'ok  ' if cond else 'MISS'}] {name}" + (f" — {detail}" if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


class Holder:
    def __init__(self, legs=None, boom=False):
        self.legs, self.boom = dict(legs or {}), boom

    def view(self):
        if self.boom:
            raise RuntimeError("provider down")
        return dict(self.legs)


def fresh(db_who=None, bad=(), err=""):
    BT.LEDGER.clear()
    BT.LEDGER._clock = __import__("time").time
    BINDINGS.clear()
    BT._DB_BOOK.update(ts=1e18, who=dict(db_who or {}), bad=list(bad), err=err)
    BT._REFUSED_SEEN.clear()


def t_cross_and_own():
    fresh()
    vet, tsg = Holder({X: -65}), Holder({Y: 65})
    BT.LEDGER.register("VET_V1", vet.view)
    BT.LEDGER.register("TSG_V2", tsg.view)
    w = BT.open_block(X, "TSG_V2", "BUY")
    check("TC-EXEC-0310 a BUY on a contract another strategy is short is blocked, and names it",
          bool(w) and "VET_V1" in w and "short" in w and not BT.is_unknown(w), w)
    check("TC-EXEC-0310b …a SELL on it is not (the same side adds up)", BT.open_block(X, "TSG_V2", "SELL") is None)
    w = BT.open_block(Y, "VET_V1", "SELL")
    check("TC-EXEC-0311 a SELL on a contract another strategy holds long is blocked",
          bool(w) and "TSG_V2" in w, w)
    check("TC-EXEC-0311b …a BUY on it is not", BT.open_block(Y, "VET_V1", "BUY") is None)
    w = BT.open_block(X, "VET_V1", "BUY")
    check("TC-EXEC-0312 the strategy's OWN short blocks its own BUY of that contract",
          bool(w) and "VET_V1 itself is short" in w, w)
    check("TC-EXEC-0312b a free contract is free", BT.open_block(Z, "VET_V1", "BUY") is None)


def t_unknown():
    fresh()
    bad = Holder(boom=True)
    BT.LEDGER.register("IC_V4", bad.view)
    check("TC-EXEC-0313 (the old rule) opposite() lets an unreadable holder through",
          BT.LEDGER.opposite(X, "TSG_V2", "BUY") is None)
    w = BT.open_block(X, "TSG_V2", "BUY")
    check("TC-EXEC-0313b open_block(): a holder that cannot be read → UNKNOWN", BT.is_unknown(w), w)
    fresh(bad=["TMA_V1"])
    from app.config import strategy_loader as SL
    real = SL.load_strategy_config
    try:
        SL.load_strategy_config = lambda sid: {"trade_execution_mode": "LIVE"}
        w = BT.open_block(X, "TSG_V2", "BUY")
        check("TC-EXEC-0314 rows unreadable for a LIVE strategy on this account → UNKNOWN",
              BT.is_unknown(w) and "TMA_V1" in w, w)
        SL.load_strategy_config = lambda sid: {"trade_execution_mode": "PAPER_LIVE"}
        check("TC-EXEC-0314b …PAPER_LIVE counts as live", BT.is_unknown(BT.open_block(X, "TSG_V2", "BUY")))
        BINDINGS.update({"TMA_V1": "ANGELONE"})
        check("TC-EXEC-0314c …on ANOTHER account it does not block", BT.open_block(X, "TSG_V2", "BUY") is None)
        BINDINGS.clear()
        SL.load_strategy_config = lambda sid: {"trade_execution_mode": "OFF"}
        check("TC-EXEC-0314d …an OFF strategy's unreadable rows do not block",
              BT.open_block(X, "TSG_V2", "BUY") is None)
        SL.load_strategy_config = lambda sid: (_ for _ in ()).throw(RuntimeError("cfg"))
        check("TC-EXEC-0314e …a mode that cannot be read is treated as live",
              BT.is_unknown(BT.open_block(X, "TSG_V2", "BUY")))
        fresh(err="ImportError: fleet")
        SL.load_strategy_config = lambda sid: {"trade_execution_mode": "LIVE" if sid == "EMC_V1" else "OFF"}
        check("TC-EXEC-0314f the whole row read failing → UNKNOWN while a strategy is LIVE",
              BT.is_unknown(BT.open_block(X, "TSG_V2", "BUY")))
        SL.load_strategy_config = lambda sid: {"trade_execution_mode": "OFF"}
        check("TC-EXEC-0314g …and free when none is", BT.open_block(X, "TSG_V2", "BUY") is None)
    finally:
        SL.load_strategy_config = real


def t_restart_rows():
    fresh(db_who={X: {"TMA_V2": -65}, Y: {"TSG_V2": -65}})
    check("TC-EXEC-0315 restart: an unregistered strategy's open LIVE row blocks the opposite open",
          "TMA_V2" in (BT.open_block(X, "IC_V4", "BUY") or ""))
    tsg = Holder({})                                  # registered, not restored yet
    BT.LEDGER.register("TSG_V2", tsg.view)
    w = BT.open_block(Y, "TSG_V2", "BUY")
    check("TC-EXEC-0315b …and the strategy's own open row blocks its own opposite open",
          bool(w) and "TSG_V2 itself is short" in w, w)


def t_claims():
    fresh()
    now = [1000.0]
    BT.LEDGER._clock = lambda: now[0]
    check("TC-EXEC-0316 a free contract is claimed", BT.open_claim(X, "VET_V1", "SELL", 65) is None)
    w = BT.open_block(X, "IC_V4", "BUY")
    check("TC-EXEC-0316b …and another strategy's BUY of it is blocked meanwhile", "VET_V1" in (w or ""), w)
    BT.LEDGER.release("VET_V1")
    check("TC-EXEC-0316c release() keeps the claim (it bridges to the manager's own state)",
          bool(BT.open_block(X, "IC_V4", "BUY")))
    now[0] += BT.CLAIM_TTL_S + 1
    check("TC-EXEC-0316d a claim runs out by itself", BT.open_block(X, "IC_V4", "BUY") is None)
    BT.open_claim(X, "VET_V1", "SELL", 65)
    BT.LEDGER.unclaim("VET_V1", [X])
    check("TC-EXEC-0316e unclaim() frees it", BT.open_block(X, "IC_V4", "BUY") is None)
    BT.LEDGER._clock = __import__("time").time


def t_claim_many():
    fresh()
    tma = Holder({Z: -65})
    BT.LEDGER.register("TMA_V2", tma.view)
    why, sym = BT.open_claim_legs("TSG_V2", [(X, "SELL", 65), (Y, "SELL", 65), (Z, "BUY", 65)])
    check("TC-EXEC-0317 a basket with one blocked leg claims NOTHING",
          sym == Z and "TMA_V2" in why and BT.open_block(X, "IC_V4", "BUY") is None, (why, sym))
    why, sym = BT.open_claim_legs("TSG_V2", [(X, "SELL", 65), (X, "BUY", 65)])
    check("TC-EXEC-0317b one basket never sells and buys the same contract",
          sym == X and "TSG_V2 itself" in (why or ""), (why, sym))
    check("TC-EXEC-0317c a clean basket is claimed whole",
          BT.open_claim_legs("TSG_V2", [(X, "SELL", 65), (Y, "BUY", 65)]) == (None, None)
          and bool(BT.open_block(X, "VET_V1", "BUY")) and bool(BT.open_block(Y, "VET_V1", "SELL")))


def t_race():
    fresh()
    both, lock = [0], threading.Lock()
    for _ in range(400):
        BT.LEDGER.clear()
        bar = threading.Barrier(2)
        got = {}

        def go(sid, side):
            bar.wait()
            got[sid] = BT.open_claim(X, sid, side, 65)
        a = threading.Thread(target=go, args=("VET_V1", "SELL"))
        b = threading.Thread(target=go, args=("TSG_V2", "BUY"))
        a.start(); b.start(); a.join(); b.join()
        if got.get("VET_V1") is None and got.get("TSG_V2") is None:
            with lock:
                both[0] += 1
    check("TC-EXEC-0318 same instant: a SELL and a BUY claim of one contract never both succeed (400 rounds)",
          both[0] == 0, both[0])


def t_accounts():
    fresh()
    tma = Holder({X: -65})
    BT.LEDGER.register("TMA_V2", tma.view)
    BINDINGS.update({"TMA_V2": "ANGELONE", "TSG_V2": "ZERODHA"})
    check("TC-EXEC-0319 a strategy on ANOTHER account never blocks", BT.open_block(X, "TSG_V2", "BUY") is None)
    import types
    ef = types.ModuleType("app.execution.executor_factory")
    ef._strategy_executors = {"TMA_V2": types.SimpleNamespace(broker="ZERODHA")}
    real = sys.modules.get("app.execution.executor_factory")
    sys.modules["app.execution.executor_factory"] = ef
    try:
        check("TC-EXEC-0319b …unless its executor is still on THIS account (open position pinned)",
              "TMA_V2" in (BT.open_block(X, "TSG_V2", "BUY") or ""))
    finally:
        if real is not None:
            sys.modules["app.execution.executor_factory"] = real
        else:
            sys.modules.pop("app.execution.executor_factory", None)


def t_open_pick():
    fresh()
    vet = Holder({X: -65})
    BT.LEDGER.register("VET_V1", vet.view)
    cands = [(X, 118.0), (Y, 84.0), (Z, 55.0)]
    dearest = lambda pool: max(pool, key=lambda c: c[1]) if pool else None     # noqa: E731
    pick, why = BT.open_pick(cands, "TSG_V2", "BUY", 65, dearest)
    check("TC-EXEC-0320 open_pick(): the blocked dearest is skipped, the next strike taken and claimed",
          pick == (Y, 84.0) and why is None and bool(BT.open_block(Y, "VET_V1", "SELL")), (pick, why))
    pick, why = BT.open_pick(cands, "TSG_V2", "BUY", 65, dearest, live=False)
    check("TC-EXEC-0320b paper: the strategy's own rule alone, nothing claimed", pick == (X, 118.0) and why is None)
    pick, why = BT.open_pick([(X, 118.0)], "TSG_V2", "BUY", 65, dearest)
    check("TC-EXEC-0320c every eligible strike blocked → (None, why)", pick is None and "blocked" in (why or ""), why)
    down = Holder(boom=True)                            # kept alive: the ledger holds weak refs
    BT.LEDGER.register("IC_V4", down.view)
    pick, why = BT.open_pick(cands, "TSG_V2", "BUY", 65, dearest)
    check("TC-EXEC-0320d unreadable holdings stop the pick (never opened blind)",
          pick is None and BT.is_unknown(why), why)


class Router:
    def __init__(self):
        self.calls = []

    def _rec(self, name):
        def f(*a, **k):
            self.calls.append((name, a[0] if a else k.get("symbol")))
            return ("OID", 0.0, 65)
        return f

    def __getattr__(self, name):
        if name.startswith("_"):
            raise AttributeError(name)
        return self._rec(name)


def facade(sid):
    r = Router()
    se = SE.StrategyExecutor(sid, build=lambda b: r, resolve=lambda: "ZERODHA", is_open=lambda: 0,
                             pin_path=Path(tempfile.mkdtemp(prefix="og_pin_")) / "pin.json")
    return se, r


def t_backstop():
    fresh()
    vet, tsg = Holder({X: -65}), Holder({Y: 65})
    BT.LEDGER.register("VET_V1", vet.view)
    BT.LEDGER.register("TSG_V2", tsg.view)
    se, r = facade("EMC_V1")
    try:
        se.place_buy(X, 1, 65)
        refused = False
    except BT.OpenRefused as e:
        refused = "VET_V1" in str(e)
    check("TC-EXEC-0321 the order layer refuses a BUY on a contract another strategy is short; nothing sent",
          refused and not r.calls, r.calls)
    try:
        se.place_sell_entry(symbol=Y, token=1, qty=65)
        refused = False
    except BT.OpenRefused:
        refused = True
    check("TC-EXEC-0321b …and a SELL on a contract another holds long", refused and not r.calls, r.calls)
    try:
        se.place_wing_buy(X, 1, 65)
        refused = False
    except RuntimeError:
        refused = True
    check("TC-EXEC-0321c …and a hedge-wing BUY (a RuntimeError, as every caller expects)", refused and not r.calls)
    se.place_buy(Z, 1, 65)
    check("TC-EXEC-0321d a free contract is sent, and claimed for the strategy",
          r.calls == [("place_buy", Z)] and "EMC_V1" in (BT.open_block(Z, "VET_V1", "SELL") or ""), r.calls)
    se2, r2 = facade("VET_V1")
    se2.place_buy_exit(symbol=X, qty=65, reason="SL")
    se2.place_market_sell(symbol=Z, qty=65)
    check("TC-EXEC-0321e exits on a shared contract are never refused",
          [c[0] for c in r2.calls] == ["place_buy_exit", "place_market_sell"], r2.calls)


def t_backstop_unknown():
    fresh()
    down = Holder(boom=True)
    BT.LEDGER.register("IC_V4", down.view)
    sent = []
    import app.event_bus.inapp_events as IE
    import app.api.telegram_api as TG
    ra, nc = IE.record_alert, TG.notify_critical
    IE.record_alert = lambda *a, **k: sent.append(("alert", a))
    TG.notify_critical = lambda d: sent.append(("page", d.get("message")))
    try:
        se, r = facade("TSG_V2")
        for _ in range(3):
            try:
                se.place_buy(X, 1, 65)
            except BT.OpenRefused:
                pass
        check("TC-EXEC-0322 unreadable holdings: the opening order is refused, never sent",
              not r.calls, r.calls)
        check("TC-EXEC-0322b …one alert and one page a day, not one per attempt",
              [k for k, _ in sent] == ["alert", "page"], sent)
    finally:
        IE.record_alert, TG.notify_critical = ra, nc


def t_page_confirmed():
    """CL-06: a refusal for unreadable holdings that a retry follows pages only
    once the blindness is confirmed; a final one (the trade is lost) at once."""
    sent, clock = [], [1000.0]
    import app.event_bus.inapp_events as IE
    import app.api.telegram_api as TG
    ra, nc, mono = IE.record_alert, TG.notify_critical, BT.time.monotonic
    IE.record_alert = lambda *a, **k: sent.append(("alert", a[0]))
    TG.notify_critical = lambda d: sent.append(("page", d.get("strategy_id")))
    BT.time.monotonic = lambda: clock[0]
    U = f"{BT.OPEN_UNKNOWN}: open legs could not be read (OperationalError)"
    try:
        BT._REFUSED_SEEN.clear()
        BT._UNKNOWN_SPELL.clear()
        BT.open_refused("IC_V4", "OPEN", "", U, where="condor entry — retried")
        clock[0] += 3
        BT.open_refused("IC_V4", "OPEN", "", U, where="condor entry — retried")
        first = list(sent)
        clock[0] += 3                                  # still blind 6 s after the first look
        BT.open_refused("IC_V4", "OPEN", "", U, where="condor entry — retried")
        clock[0] += 3
        BT.open_refused("IC_V4", "OPEN", "", U, where="condor entry — retried")
        check("TC-EXEC-0323 a retried entry: no page at the first look (one in-app alert)",
              first == [("alert", "OPEN_GUARD_UNKNOWN")], first)
        check("TC-EXEC-0323b …paged once, when still blind 5 s later; not again",
              sent == [("alert", "OPEN_GUARD_UNKNOWN"), ("page", "IC_V4")], sent)
        sent.clear()
        BT.open_refused("TSG_V2", "BUY", "", U, where="noon buy", final=True)
        check("TC-EXEC-0323c a final refusal (the trade is lost) pages at once", ("page", "TSG_V2") in sent, sent)
        sent.clear()
        BT.open_refused("VET_V1", "OPEN", "", U, where="entry")       # one blip at 10:00 …
        clock[0] += 600
        BT.open_refused("VET_V1", "OPEN", "", U, where="entry")       # … another 10 minutes later
        check("TC-EXEC-0323d two blips minutes apart are two spells: never paged",
              ("page", "VET_V1") not in sent, sent)
        sent.clear()
        BT.open_refused("IC_V2", "BUY", X, "VET_V1 is short " + X + " (-65)", where="adjustment")
        check("TC-EXEC-0323e a contract held by another strategy: an in-app warning, no page",
              sent == [("alert", "OPEN_GUARD_BLOCKED")], sent)
    finally:
        IE.record_alert, TG.notify_critical, BT.time.monotonic = ra, nc, mono


if __name__ == "__main__":
    import app.event_bus.audit_logger as AL
    AL.write_audit_log = lambda *a, **k: None
    for fn in (t_cross_and_own, t_unknown, t_restart_rows, t_claims, t_claim_many, t_race, t_accounts,
               t_open_pick, t_backstop, t_backstop_unknown, t_page_confirmed):
        try:
            fn()
        except Exception as e:
            import traceback
            traceback.print_exc()
            FAILS.append(f"{fn.__name__}: {e!r}")
    BT.LEDGER.clear()
    BT._DB_BOOK.update(ts=0.0, who={}, bad=[], err="")
    if FAILS:
        print(f"\n{len(FAILS)} FAILED: {FAILS}")
        sys.exit(1)
    print("\nALL OPEN_GUARD CHECKS PASSED")
