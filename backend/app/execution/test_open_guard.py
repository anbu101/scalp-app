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
#
# ── MUT_OPEN_GUARD_20261220 ── (TD-306 / DEF-227) gaps the 19 Dec mutation run found:
#   TC-EXEC-0331  own flag reaches the ledger through open_claim / open_claim_legs / open_claim_map
#   TC-EXEC-0332  claim lifetime: ttl reaches the ledger from every wrapper; default CLAIM_TTL_S
#   TC-EXEC-0333  _cand_sym on dicts, objects, tuples and anything else; open_pick on dict candidates
#   TC-EXEC-0334  open_pick: the 'every strike blocked' text, the skip log, a failing log, the try limit
#   TC-EXEC-0335  a ledger failure reads as UNKNOWN and names the error (open_block / claim / claim_legs)
#   TC-EXEC-0336  a strategy config with no mode counts as OFF
#   TC-EXEC-0337  open_refused: alert text, severity, fields, audit line, IST day, once a day, page fields
#   TC-EXEC-0338  open_refused: the size limits of its two 'seen' lists
#   TC-EXEC-0339  open_refused: 5 s to confirm a blind spell, 120 s gap ends it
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


# ── MUT_OPEN_GUARD_20261220 ── (TD-306 / DEF-227) what the 19 Dec mutation run found nobody checking
# in the open-order guard of broker_truth.py. Each test below fails on the listed changes of the code.
S1, S2, S3, S4, S5, S6 = (f"NIFTY26DEC24{n}CE" for n in (301, 302, 303, 304, 305, 306))


def t_gap_claim_options():
    """own and ttl reach the ledger through every wrapper (open_claim, open_claim_legs, open_claim_map, open_pick)."""
    fresh()
    vet = Holder({X: -65})
    BT.LEDGER.register("VET_V1", vet.view)
    w = BT.open_claim(X, "VET_V1", "BUY", 65)
    check("TC-EXEC-0331 open_claim(): a BUY of a contract the strategy is itself short is refused by default (own)",
          bool(w) and "VET_V1 itself is short" in w, w)
    check("TC-EXEC-0331b …and own=False lets the strategy's own legs through",
          BT.open_claim(X, "VET_V1", "BUY", 65, None, False) is None)
    fresh()
    BT.LEDGER.register("VET_V1", vet.view)
    why, sym = BT.open_claim_legs("VET_V1", [(X, "BUY", 65)])
    check("TC-EXEC-0331c open_claim_legs(): the strategy's own short refuses its BUY by default, naming the contract",
          bool(why) and "VET_V1 itself is short" in why and sym == X, (why, sym))
    fresh()
    BT.LEDGER.register("VET_V1", vet.view)
    check("TC-EXEC-0331d …and own=False lets it through",
          BT.open_claim_legs("VET_V1", [(X, "BUY", 65)], None, False) == (None, None))
    fresh()
    BT.LEDGER.register("VET_V1", vet.view)
    check("TC-EXEC-0331e open_claim_map(): a negative quantity is a SELL, a positive a BUY (claims the strategy's own short)",
          BT.open_claim_map("VET_V1", {X: 65})[0] is not None and BT.open_claim_map("VET_V1", {Y: -65}) == (None, None))


def t_gap_claim_ttl():
    now = [1000.0]

    def blocked(sym):
        return bool(BT.open_block(sym, "IC_V4", "BUY"))

    fresh()
    BT.LEDGER._clock = lambda: now[0]
    try:
        BT.open_claim(X, "VET_V1", "SELL", 65, 10)
        now[0] += 9
        a = blocked(X)
        now[0] += 2
        check("TC-EXEC-0332 open_claim(ttl=10): held for 9 s, free after 11 s", a and not blocked(X))
        now[0] = 2000.0
        BT.open_claim(Y, "VET_V1", "SELL", 65)
        now[0] += BT.CLAIM_TTL_S - 1
        a = blocked(Y)
        now[0] += 2
        check("TC-EXEC-0332b with no ttl the claim lasts CLAIM_TTL_S (150 s), no more",
              BT.CLAIM_TTL_S == 150 and a and not blocked(Y))
        now[0] = 3000.0
        BT.open_claim_legs("VET_V1", [(Z, "SELL", 65)], 10)
        now[0] += 9
        a = blocked(Z)
        now[0] += 2
        check("TC-EXEC-0332c open_claim_legs(ttl=10) passes the ttl on", a and not blocked(Z))
        now[0] = 4000.0
        BT.open_claim_map("TSG_V2", {S1: -65}, 10)
        now[0] += 9
        a = blocked(S1)
        now[0] += 2
        check("TC-EXEC-0332d open_claim_map(ttl=10) passes the ttl on", a and not blocked(S1))
        now[0] = 5000.0
        pick, why = BT.open_pick([(S2, 1.0)], "VET_V1", "SELL", 65, lambda p: p[0] if p else None, ttl=10)
        now[0] += 9
        a = blocked(S2)
        now[0] += 2
        check("TC-EXEC-0332e open_pick(ttl=10) claims its pick for 10 s only",
              pick == (S2, 1.0) and a and not blocked(S2), (pick, why))
    finally:
        BT.LEDGER._clock = __import__("time").time


def t_gap_cand_sym():
    class Obj:
        symbol = S1

    class Plain:
        def __str__(self):
            return "PLAIN"

    check("TC-EXEC-0333 _cand_sym: a dict's tradingsymbol", BT._cand_sym({"tradingsymbol": S1, "symbol": S2}) == S1)
    check("TC-EXEC-0333b …its symbol when there is no tradingsymbol", BT._cand_sym({"symbol": S2}) == S2)
    check("TC-EXEC-0333c …an empty string when it has neither", BT._cand_sym({"strike": 1}) == "")
    check("TC-EXEC-0333d an object's .symbol", BT._cand_sym(Obj()) == S1)
    check("TC-EXEC-0333e (strike, symbol, px) → the symbol; (symbol, px) → the first", BT._cand_sym((24300, S1, 5.0)) == S1
          and BT._cand_sym([S2, 5.0]) == S2)
    check("TC-EXEC-0333f anything else → its str()", BT._cand_sym(Plain()) == "PLAIN" and BT._cand_sym(S3) == S3)
    fresh()
    holder = Holder({S1: -65})                        # kept alive: the ledger holds weak refs
    BT.LEDGER.register("VET_V1", holder.view)
    pick, why = BT.open_pick([{"symbol": S1, "px": 9.0}, {"tradingsymbol": S2, "px": 8.0}], "TSG_V2", "BUY", 65,
                             lambda p: p[0] if p else None)
    check("TC-EXEC-0333g open_pick() on dict candidates: the blocked one is dropped by its symbol, the next taken",
          pick == {"tradingsymbol": S2, "px": 8.0} and why is None, (pick, why))


def t_gap_open_pick_rules():
    first = lambda pool: pool[0] if pool else None                               # noqa: E731
    syms = [S1, S2, S3, S4, S5, S6]
    keep = []                                         # holders kept alive: the ledger holds weak refs

    def vet(legs):
        h = Holder(legs)
        keep.append(h)
        BT.LEDGER.register("VET_V1", h.view)

    def expect(n):
        parts = ", ".join(f"{s}: {BT.open_block(s, 'TSG_V2', 'BUY')}" for s in syms[:min(n, 4)])
        return f"every eligible strike was blocked ({parts}{' …' if n > 4 else ''})"

    for n, t in ((4, "TC-EXEC-0334"), (5, "TC-EXEC-0334b"), (6, "TC-EXEC-0334c")):
        fresh()
        vet({s: -65 for s in syms})
        pick, why = BT.open_pick([(s, 1.0) for s in syms[:n]], "TSG_V2", "BUY", 65, first)
        check(f"{t} {n} strikes all blocked → the first four named, ' …' only when more than four",
              pick is None and why == expect(n), why)
    fresh()
    vet({S1: -65, S2: -65})
    seen = []
    pick, why = BT.open_pick([(S1, 1.0), (S2, 1.0), (S3, 1.0)], "TSG_V2", "BUY", 65, first,
                             log=seen.append, tag=" [t]")
    why1, why2 = BT.open_block(S1, "TSG_V2", "BUY"), BT.open_block(S2, "TSG_V2", "BUY")
    check("TC-EXEC-0334d every skipped strike is logged '[OPEN_GUARD]<tag> <side> <symbol> skipped — <why>; next strike'",
          pick == (S3, 1.0) and seen == [f"[OPEN_GUARD] [t] BUY {S1} skipped — {why1}; next strike",
                                         f"[OPEN_GUARD] [t] BUY {S2} skipped — {why2}; next strike"], seen)
    fresh()
    check("TC-EXEC-0334g no candidates at all → (None, None), no 'blocked' text",
          BT.open_pick([], "TSG_V2", "BUY", 65, first) == (None, None))
    vet({S1: -65})
    seen = []
    BT.open_pick([(S1, 1.0), (S2, 1.0)], "TSG_V2", "BUY", 65, first, log=seen.append)
    check("TC-EXEC-0334h the skip log without a tag has no tag text",
          len(seen) == 1 and seen[0].startswith(f"[OPEN_GUARD] BUY {S1} skipped"), seen)
    fresh()
    vet({S1: -65})

    def boom(m):
        raise RuntimeError("log down")
    pick, why = BT.open_pick([(S1, 1.0), (S2, 1.0)], "TSG_V2", "BUY", 65, first, log=boom)
    check("TC-EXEC-0334e a log that raises never stops the pick", pick == (S2, 1.0) and why is None, (pick, why))
    fresh()
    vet({S1: -65})
    calls = []

    def stuck(pool):                       # a rule that keeps choosing the same blocked strike
        calls.append(1)
        return (S1, 1.0)
    pick, why = BT.open_pick([(S1, 1.0)], "TSG_V2", "BUY", 65, stuck)
    check("TC-EXEC-0334f a rule that never settles: len(pool)+1 tries, then 'no strike left'",
          pick is None and why == "no strike left" and len(calls) == 2, (pick, why, len(calls)))


def t_gap_open_errors():
    def boom(*a, **k):
        raise ValueError("boom")

    fresh()
    BT.LEDGER.block = boom
    BT.LEDGER.claim = boom
    BT.LEDGER.claim_many = boom
    try:
        msg = f"{BT.OPEN_UNKNOWN}: the open-order check failed (ValueError: boom)"
        check("TC-EXEC-0335 open_block(): a ledger failure reads as UNKNOWN and names the error", BT.open_block(X, "TSG_V2", "BUY") == msg)
        check("TC-EXEC-0335b open_claim(): the same", BT.open_claim(X, "TSG_V2", "BUY", 65) == msg)
        check("TC-EXEC-0335c open_claim_legs(): the same, with no contract named", BT.open_claim_legs("TSG_V2", [(X, "BUY", 65)]) == (msg, ""))
    finally:
        for n in ("block", "claim", "claim_many"):
            BT.LEDGER.__dict__.pop(n, None)


def t_gap_mode_default():
    from app.config import strategy_loader as SL
    real = SL.load_strategy_config
    try:
        for cfg in ({}, None):
            SL.load_strategy_config = lambda sid, cfg=cfg: cfg
            fresh(bad=["TMA_V1"])
            check(f"TC-EXEC-0336 a strategy whose config names no mode ({cfg!r}) counts as OFF: its unreadable rows do not block",
                  BT.open_block(X, "TSG_V2", "BUY") is None)
    finally:
        SL.load_strategy_config = real


def t_gap_refused_alerts():
    import datetime as _dt
    import app.event_bus.inapp_events as IE
    import app.api.telegram_api as TG
    import app.event_bus.audit_logger as AL
    alerts, pages, audit, tzs = [], [], [], []
    day = [19]

    class FakeDT(_dt.datetime):
        @classmethod
        def now(cls, tz=None):
            tzs.append(tz)
            return _dt.datetime(2026, 12, day[0], 10, 0, tzinfo=tz)

    ra, nc, wal, rdt = IE.record_alert, TG.notify_critical, AL.write_audit_log, BT.datetime
    IE.record_alert = lambda *a, **k: alerts.append((a, k))
    TG.notify_critical = lambda d: pages.append(d)
    AL.write_audit_log = lambda m, *a, **k: audit.append(m)
    BT.datetime = FakeDT
    U = f"{BT.OPEN_UNKNOWN}: open legs could not be read (OperationalError)"
    try:
        BT._REFUSED_SEEN.clear()
        BT._UNKNOWN_SPELL.clear()
        BT.open_refused("IC_V2", "BUY", X, "VET_V1 is short", where="adjustment")
        msg = f"IC_V2: BUY {X} not opened — adjustment — VET_V1 is short"
        check("TC-EXEC-0337 a blocked contract: one in-app warning with the strategy, mode live and the full message",
              alerts == [(("OPEN_GUARD_BLOCKED", msg), {"severity": "warning", "strategy_id": "IC_V2", "mode": "live"})], alerts)
        check("TC-EXEC-0337b …audited as '[OPEN_GUARD][strategy] message', and no page", audit == [f"[OPEN_GUARD][IC_V2] {msg}"] and not pages, audit)
        check("TC-EXEC-0337c …the day is the IST day (UTC+5:30)",
              bool(tzs) and all(t is not None and t.utcoffset(None) == _dt.timedelta(hours=5, minutes=30) for t in tzs), tzs)
        alerts.clear()
        BT.open_refused("IC_V2", "BUY", X, "VET_V1 is short")
        check("TC-EXEC-0337d no 'where' → no extra dash; the same refusal again the same day → no second alert",
              not alerts and audit[-1] == f"[OPEN_GUARD][IC_V2] IC_V2: BUY {X} not opened — VET_V1 is short", (alerts, audit[-1]))
        BT.open_refused("IC_V2", "BUY", Y, "VET_V1 is short")
        BT.open_refused("IC_V2", "SELL", X, "VET_V1 is long")
        check("TC-EXEC-0337e another contract, or the other side, is a new alert", len(alerts) == 2, alerts)
        day[0] = 20
        BT.open_refused("IC_V2", "BUY", X, "VET_V1 is short")
        check("TC-EXEC-0337f the next IST day alerts again", len(alerts) == 3, alerts)
        alerts.clear()
        BT.open_refused("IC_V4", "OPEN", X, U)
        BT.open_refused("IC_V4", "OPEN", Y, U)
        check("TC-EXEC-0337g unknown holdings: one alert per strategy and side whatever the contract (the contract is not named)",
              len(alerts) == 1, alerts)
        check("TC-EXEC-0337h …as an error, and the message says it was never opened blind",
              alerts[0][1]["severity"] == "error" and alerts[0][0][1].endswith(U + " (never opened blind)"), alerts)
        check("TC-EXEC-0337i an empty contract reads '(entry)'", f"IC_V4: OPEN {X}" in alerts[0][0][1])
        alerts.clear()
        BT.open_refused("IC_V4", "OPEN", "", "VET_V1 is short")
        check("TC-EXEC-0337j …with no contract: '(entry)'", alerts[0][0][1].startswith("IC_V4: OPEN (entry) not opened"), alerts)
        alerts.clear(); pages.clear()
        BT.open_refused("TSG_V2", "BUY", X, "VET_V1 is short", page=True)
        check("TC-EXEC-0337k page=True: an error alert and one page carrying message, severity, strategy and mode",
              alerts[0][1]["severity"] == "error" and pages == [
                  {"message": f"TSG_V2: BUY {X} not opened — VET_V1 is short", "severity": "error",
                   "strategy_id": "TSG_V2", "mode": "live"}], (alerts, pages))
        pages.clear()
        BT.open_refused("TSG_V2", "BUY", X, "VET_V1 is short", page=True)
        check("TC-EXEC-0337l …and only once a day", not pages, pages)
    finally:
        IE.record_alert, TG.notify_critical, AL.write_audit_log, BT.datetime = ra, nc, wal, rdt


def t_gap_refused_limits():
    import app.event_bus.inapp_events as IE
    import app.api.telegram_api as TG
    sent, clock = [], [1000.0]
    ra, nc, mono = IE.record_alert, TG.notify_critical, BT.time.monotonic
    IE.record_alert = lambda *a, **k: sent.append("alert")
    TG.notify_critical = lambda d: sent.append("page")
    BT.time.monotonic = lambda: clock[0]
    U = f"{BT.OPEN_UNKNOWN}: open legs could not be read (OperationalError)"
    try:
        for n, size_ok in ((2000, False), (2001, True)):
            BT._REFUSED_SEEN.clear()
            BT._REFUSED_SEEN.update(("x", i) for i in range(n))
            BT.open_refused("IC_V2", "BUY", X, "VET_V1 is short")
            check(f"TC-EXEC-0338 the 'seen' list ({n} entries) is {'emptied' if size_ok else 'kept'} at {n}",
                  (len(BT._REFUSED_SEEN) == 1) == size_ok and (len(BT._REFUSED_SEEN) == n + 1) == (not size_ok),
                  len(BT._REFUSED_SEEN))
        for n, size_ok in ((500, False), (501, True)):
            BT._REFUSED_SEEN.clear()
            BT._UNKNOWN_SPELL.clear()
            BT._UNKNOWN_SPELL.update((("d", i), (1.0, 1.0)) for i in range(n))
            BT.open_refused("IC_V2", "OPEN", "", U)
            check(f"TC-EXEC-0338b the blind-spell list ({n} entries) is {'emptied' if size_ok else 'kept'} at {n}",
                  (len(BT._UNKNOWN_SPELL) == 1) == size_ok and (len(BT._UNKNOWN_SPELL) == n + 1) == (not size_ok),
                  len(BT._UNKNOWN_SPELL))
        BT._REFUSED_SEEN.clear(); BT._UNKNOWN_SPELL.clear(); sent.clear()
        BT.open_refused("IC_V4", "OPEN", "", U, where="retried")
        clock[0] += BT.UNKNOWN_CONFIRM_S
        BT.open_refused("IC_V4", "OPEN", "", U, where="retried")
        check("TC-EXEC-0339 a retried entry still blind exactly UNKNOWN_CONFIRM_S (5 s) after the first look is paged",
              BT.UNKNOWN_CONFIRM_S == 5.0 and sent == ["alert", "page"], sent)
        BT._REFUSED_SEEN.clear(); BT._UNKNOWN_SPELL.clear(); sent.clear()
        clock[0] += 1000
        BT.open_refused("VET_V1", "OPEN", "", U, where="retried")
        clock[0] += BT.UNKNOWN_SPELL_GAP_S
        BT.open_refused("VET_V1", "OPEN", "", U, where="retried")
        check("TC-EXEC-0339b a gap of exactly UNKNOWN_SPELL_GAP_S (120 s) does not end the spell: still one spell, so paged",
              BT.UNKNOWN_SPELL_GAP_S == 120.0 and "page" in sent, sent)
        BT._REFUSED_SEEN.clear(); BT._UNKNOWN_SPELL.clear(); sent.clear()
        clock[0] += 1000
        BT.open_refused("IC_V2", "OPEN", "", U, where="retried")
        clock[0] += BT.UNKNOWN_SPELL_GAP_S + 0.5
        BT.open_refused("IC_V2", "OPEN", "", U, where="retried")
        check("TC-EXEC-0339c a gap longer than that is a new spell: not paged", "page" not in sent, sent)
    finally:
        IE.record_alert, TG.notify_critical, BT.time.monotonic = ra, nc, mono
        BT._REFUSED_SEEN.clear(); BT._UNKNOWN_SPELL.clear()


if __name__ == "__main__":
    import app.event_bus.audit_logger as AL
    AL.write_audit_log = lambda *a, **k: None
    for fn in (t_cross_and_own, t_unknown, t_restart_rows, t_claims, t_claim_many, t_race, t_accounts,
               t_open_pick, t_backstop, t_backstop_unknown, t_page_confirmed,
               t_gap_claim_options, t_gap_claim_ttl, t_gap_cand_sym, t_gap_open_pick_rules,
               t_gap_open_errors, t_gap_mode_default, t_gap_refused_alerts, t_gap_refused_limits):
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
