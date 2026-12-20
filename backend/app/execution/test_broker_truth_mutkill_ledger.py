# backend/app/execution/test_broker_truth_mutkill_ledger.py
#
# ── MUT_BT_LEDGER_20261220 ── (TD-306) gaps the 19 Dec mutation run found in the
# LiveLedger, the GTT kill list, the strict reads and the blind-stop search:
#   TC-EXEC-0412  read_positions drops a position row with no contract name
#   TC-EXEC-0413  positions_strict / gtts_strict: the exact "unreadable" and "outside the session" texts
#   TC-EXEC-0414  gtts_strict reads outside the session unless asked not to; a broker without strict reads gets its list as is
#   TC-EXEC-0415  ledger view: a zero, nameless or 1-unit leg; two objects of one strategy keep the bigger leg (first on a tie)
#   TC-EXEC-0416  ledger view: a dead manager object is skipped and the live one after it still answers
#   TC-EXEC-0417  ledger view: a reservation or claim never overrides what the manager itself shows; a zero reservation is nothing
#   TC-EXEC-0418  reserve() adds up; release() of a contract never reserved is harmless; snapshot lists reserve-only strategies
#   TC-EXEC-0419  a claim runs out exactly at its expiry and is then forgotten
#   TC-EXEC-0420  reading a reserve-only strategy never makes it count as "registered" (its unreadable rows still block)
#   TC-EXEC-0421  block / claim / claim_many default to own=True: the strategy's own short blocks its own BUY
#   TC-EXEC-0422  block texts: "X is short", "X holds", "X itself holds" with the signed quantity; a 1-unit leg blocks too
#   TC-EXEC-0423  a strategy's own unreadable rows never block its own entry
#   TC-EXEC-0424  claim_many refused: the strategy's earlier claims stay; a 1-unit claim is held as 1
#   TC-EXEC-0425  opposite(): only OTHER strategies count; a 1-unit long counts
#   TC-EXEC-0426  holders(): accounts are compared with the asking strategy's account, for views and DB rows; every holder is listed
#   TC-EXEC-0427  holders(): a zero DB row is no holder; a DB row never overrides the registered view; rows after the asker's own are still read
#   TC-EXEC-0428  blind_stop_orders: no fill_pick clock → no time filter (order still found); a stop price of "0" sets no price band
#   TC-EXEC-0429  GTT kill list: add() keeps an empty reason; retry with no executor does nothing
#   TC-EXEC-0430  GTT kill list: a fired GTT whose list row is garbage → retry does not raise; an unreadable order status is not cancelled;
#                a status unreadable after the cancel → still working, filled quantity unknown (None, not 0)
#   TC-EXEC-0431  GTT kill list: a spent stop whose order status was unreadable at first is not reported as "resting, now cancelled"
#   TC-EXEC-0432  GTT kill list: two overlapping retry passes — the one that finds an item gone still goes on to the next
# Run:  cd backend && SCALP_TEST_MODE=1 HOME=$(mktemp -d) PYTHONPATH=. python3 app/execution/test_broker_truth_mutkill_ledger.py
import gc
import json
import sys
import tempfile
import types
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from app.execution import broker_truth as BT                        # noqa: E402
import app.config.account_bindings as AB                            # noqa: E402

FAILS = []
X, Y, Z, W = "NIFTY26DEC24300CE", "NIFTY26DEC24400CE", "NIFTY26DEC24500CE", "NIFTY26DEC24600CE"
AB.load_bindings = lambda: {}
_REAL = {"accounts": BT._accounts, "mode_of": BT._mode_of, "session_open": BT.session_open}
_KEEP = []                       # the ledger holds weak references: keep test holders alive


def check(name, cond, detail=""):
    print(f"[{'ok  ' if cond else 'MISS'}] {name}" + (f" — {detail}" if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


class Holder:
    def __init__(self, legs=None):
        self.legs = dict(legs or {})

    def view(self):
        return dict(self.legs)


def ledger(db_who=None, bad=(), err=""):
    BT._accounts = _REAL["accounts"]
    BT._mode_of = _REAL["mode_of"]
    BT._DB_BOOK.update(ts=1e18, who=dict(db_who or {}), bad=list(bad), err=err)
    L = BT.LiveLedger()
    return L


def reg(L, sid, legs):
    h = Holder(legs)
    _KEEP.append(h)
    L.register(sid, h.view)
    return h


class StrictEx:
    def __init__(self, pos=None, gtts=None):
        self.pos, self.gtts = pos, gtts

    def get_open_positions_or_none(self):
        return self.pos

    def get_gtts_or_none(self):
        return self.gtts


class PlainEx:
    def __init__(self, gtts=None, pos=None):
        self.gtts, self.pos = gtts, pos

    def get_gtts(self):
        return self.gtts

    def get_open_positions(self):
        return self.pos


# ── strict reads ──────────────────────────────────────────────────────────
def t_read_positions():
    ex = StrictEx(pos=[{"tradingsymbol": "", "quantity": 5}, {"tradingsymbol": None, "quantity": 7},
                       {"tradingsymbol": X, "quantity": -65}])
    got = BT.read_positions(ex)
    check("TC-EXEC-0412 read_positions drops a row with no contract name", got == {X: -65}, got)


def _raises(fn):
    try:
        fn()
    except BT.BrokerUnreadable as e:
        return str(e)
    return "<no raise>"


def t_strict_texts():
    try:
        BT.session_open = lambda: False
        m = _raises(lambda: BT.positions_strict(StrictEx(pos=[]), in_session_only=True))
        check("TC-EXEC-0413 positions_strict outside the session: exact text",
              m == "outside the derivatives session — nothing inferred", m)
        m = _raises(lambda: BT.gtts_strict(StrictEx(gtts=[]), in_session_only=True))
        check("TC-EXEC-0413b gtts_strict outside the session: exact text",
              m == "outside the derivatives session — nothing inferred", m)
        BT.session_open = lambda: True
        m = _raises(lambda: BT.positions_strict(StrictEx(pos=None)))
        check("TC-EXEC-0413c positions_strict unreadable: exact text",
              m == "positions unreadable (session not ready or call failed)", m)
        m = _raises(lambda: BT.gtts_strict(StrictEx(gtts=None)))
        check("TC-EXEC-0413d gtts_strict unreadable: exact text",
              m == "GTT list unreadable (session not ready or call failed)", m)
        BT.session_open = lambda: False
        g = {"id": 7}
        got = BT.gtts_strict(StrictEx(gtts=[g]))
        check("TC-EXEC-0414 gtts_strict reads outside the session unless in_session_only", got == [g], got)
        got = BT.gtts_strict(PlainEx(gtts=[g]))
        check("TC-EXEC-0414b a broker without strict reads: its GTT list as is", got == [g], got)
        check("TC-EXEC-0414c …and [] for None", BT.gtts_strict(PlainEx(gtts=None)) == [])
    finally:
        BT.session_open = _REAL["session_open"]


# ── LiveLedger ────────────────────────────────────────────────────────────
def t_view_legs():
    L = ledger()
    reg(L, "S", {X: 0, "": -5, Y: 1})
    snap = L.snapshot()
    check("TC-EXEC-0415 a zero leg and a nameless leg are nothing; a 1-unit leg counts",
          snap == {"S": {Y: 1}}, snap)
    check("TC-EXEC-0415b …so a SELL on the zero-leg contract is free", L.block(X, "T", "SELL") is None)
    L = ledger()
    reg(L, "S", {X: -130, Y: -65})
    reg(L, "S", {X: -65, Y: 65})
    snap = L.snapshot()
    check("TC-EXEC-0415c two objects of one strategy: the bigger leg stays, the first on a tie",
          snap == {"S": {X: -130, Y: -65}}, snap)


def t_view_dead_ref():
    L = ledger()
    dead = Holder({X: -65})
    L.register("S", dead.view)
    del dead
    gc.collect()
    reg(L, "S", {Y: -65})
    snap = L.snapshot()
    check("TC-EXEC-0416 a dead manager object is skipped; the live one after it still answers",
          snap == {"S": {Y: -65}}, snap)


def t_view_overrides():
    L = ledger()
    reg(L, "S", {X: -130})
    L.reserve("S", {X: -65, Y: 0})
    snap = L.snapshot()
    check("TC-EXEC-0417 a reservation never overrides the manager's own leg; a zero one is nothing",
          snap == {"S": {X: -130}}, snap)
    L = ledger()
    reg(L, "S", {X: -130})
    w = L.claim(X, "S", "SELL", 65)
    snap = L.snapshot()
    check("TC-EXEC-0417b a claim never overrides the manager's own leg", w is None and snap == {"S": {X: -130}},
          (w, snap))


def t_reserve_release_snapshot():
    L = ledger()
    L.reserve("R", {X: -65})
    L.reserve("R", {X: -65})
    snap = L.snapshot()
    check("TC-EXEC-0418 reserve() adds up, and a reserve-only strategy is in the snapshot",
          snap == {"R": {X: -130}}, snap)
    L.release("R", [Y])
    check("TC-EXEC-0418b release() of a contract never reserved is harmless", L.snapshot() == {"R": {X: -130}})
    L.reserve("R2", {Y: 0})
    check("TC-EXEC-0418c a zero reservation is nothing", "R2" not in L.snapshot(), L.snapshot())


def t_claim_expiry():
    L = ledger()
    T = [100.0]
    L._clock = lambda: T[0]
    L.claim(X, "S", "SELL", 65, ttl=10)
    T[0] = 109.9
    check("TC-EXEC-0419 a claim holds until its expiry", L.snapshot() == {"S": {X: -65}}, L.snapshot())
    T[0] = 110.0
    check("TC-EXEC-0419b …and runs out exactly at it", L.snapshot() == {} and L.block(X, "T", "BUY") is None,
          L.snapshot())
    check("TC-EXEC-0419c …and is then forgotten", "S" not in L._claims, L._claims)


def t_reserve_only_not_registered():
    L = ledger(bad=["TMA_V1"])
    BT._mode_of = lambda sid: "LIVE"
    L.reserve("TMA_V1", {Y: -65})
    w = L.block(X, "TSG_V2", "BUY")
    check("TC-EXEC-0420 a reserve-only strategy with unreadable rows still makes the entry UNKNOWN",
          w == f"{BT.OPEN_UNKNOWN}: TMA_V1's open legs could not be read", w)
    BT._mode_of = _REAL["mode_of"]


def t_own_defaults():
    L = ledger()
    reg(L, "S", {X: -65})
    w = L.block(X, "S", "BUY")
    check("TC-EXEC-0421 block() defaults to own=True", w == f"S itself is short {X} (-65)", w)
    w = L.claim(X, "S", "BUY", 65)
    check("TC-EXEC-0421b claim() defaults to own=True", w == f"S itself is short {X} (-65)", w)
    w = L.claim_many("S", [(X, "BUY", 65)])
    check("TC-EXEC-0421c claim_many() defaults to own=True", w == (f"S itself is short {X} (-65)", X), w)


def t_block_texts():
    L = ledger()
    reg(L, "T", {X: -65, Y: 65, W: 1})
    reg(L, "S", {Z: 65})
    w = L.block(X, "S", "BUY")
    check("TC-EXEC-0422 another strategy short: text", w == f"T is short {X} (-65)", w)
    w = L.block(Y, "S", "SELL")
    check("TC-EXEC-0422b another strategy long: text", w == f"T holds {Y} (+65)", w)
    w = L.block(W, "S", "SELL")
    check("TC-EXEC-0422c a 1-unit long of another strategy blocks a SELL", w == f"T holds {W} (+1)", w)
    w = L.block(Z, "S", "SELL")
    check("TC-EXEC-0422d own long: text", w == f"S itself holds {Z} (+65)", w)
    L2 = ledger()
    reg(L2, "S", {Z: 1})
    w = L2.block(Z, "S", "SELL")
    check("TC-EXEC-0422e a 1-unit own long blocks its own SELL", w == f"S itself holds {Z} (+1)", w)


def t_own_rows_unreadable():
    L = ledger(bad=["TSG_V2"])
    BT._mode_of = lambda sid: "LIVE"
    w = L.block(X, "TSG_V2", "BUY")
    check("TC-EXEC-0423 a strategy's own unreadable rows never block its own entry", w is None, w)
    BT._mode_of = _REAL["mode_of"]


def t_claim_many_keeps_prev():
    L = ledger()
    reg(L, "T", {Z: -65})
    check("claim X", L.claim(X, "S", "SELL", 65) is None)
    w = L.claim_many("S", [(Y, "SELL", 65), (Z, "BUY", 65)])
    snap = L.snapshot()
    check("TC-EXEC-0424 claim_many refused: nothing new claimed, the earlier claim stays",
          w == (f"T is short {Z} (-65)", Z) and snap.get("S") == {X: -65}, (w, snap))
    check("TC-EXEC-0424b …and the strategy can still claim afterwards", L.claim(W, "S", "SELL", 1) is None)
    check("TC-EXEC-0424c a 1-unit claim is held as 1", L.snapshot().get("S") == {X: -65, W: -1}, L.snapshot())


def t_opposite():
    L = ledger()
    reg(L, "S", {X: -65})
    reg(L, "T", {W: 1})
    check("TC-EXEC-0425 opposite(): the strategy's own leg does not count", L.opposite(X, "S", "BUY") is None)
    check("TC-EXEC-0425b a 1-unit long of another strategy counts", L.opposite(W, "S", "SELL") == "T")


def _acct(sid):
    return {"B"} if str(sid).startswith("B_") else {"A"}


def t_holders_accounts():
    L = ledger()
    BT._accounts = _acct
    reg(L, "A_1", {X: -65})
    check("TC-EXEC-0426 a view on another account is no holder", L.holders(X, "B_ME") == {}, L.holders(X, "B_ME"))
    L = ledger()
    BT._accounts = _acct
    for i in range(20):
        reg(L, f"B_{i}", {X: -65})
    for i in range(5):
        reg(L, f"A_{i}", {X: -65})
    h = L.holders(X, "B_ME")
    check("TC-EXEC-0426b every same-account holder is listed, whatever the order",
          h == {f"B_{i}": -65 for i in range(20)}, h)
    L = ledger(db_who={X: {"A_1": -65}, Y: {"B_2": -65}})
    BT._accounts = _acct
    check("TC-EXEC-0426c a DB row on another account is no holder", L.holders(X, "B_ME") == {}, L.holders(X, "B_ME"))
    check("TC-EXEC-0426d a DB row on the same account is", L.holders(Y, "B_ME") == {"B_2": -65}, L.holders(Y, "B_ME"))
    BT._accounts = _REAL["accounts"]


def t_holders_db_rows():
    L = ledger(db_who={X: {"DBZ": 0}, Y: {"V": -65}})
    reg(L, "V", {Y: -130})
    check("TC-EXEC-0427 a zero DB row is no holder", L.shared(X, "S") is False)
    h = L.holders(Y, "S")
    check("TC-EXEC-0427b a DB row never overrides the registered view", h == {"V": -130}, h)
    L = ledger(db_who={X: {"S": -65, "DB2": -65}})
    h = L.holders(X, "S")
    check("TC-EXEC-0427c the asker's own DB row is skipped and the rows after it still read", h == {"DB2": -65}, h)


# ── blind stop ─────────────────────────────────────────────────────────────
class BookEx:
    def __init__(self, orders):
        self.orders = orders

    def get_orders(self):
        return list(self.orders)


def t_blind_stop():
    import app.execution as PKG
    BT.reset_app_orders()
    o = {"order_id": "B1", "status": "COMPLETE", "tradingsymbol": X, "transaction_type": "BUY",
         "quantity": 65, "filled_quantity": 65, "average_price": 100.0}
    had = "fill_pick" in PKG.__dict__
    old_attr = PKG.__dict__.get("fill_pick")
    old_mod = sys.modules.get("app.execution.fill_pick")
    stub = types.ModuleType("app.execution.fill_pick")          # no order_ts: no clock available
    try:
        PKG.fill_pick = stub
        sys.modules["app.execution.fill_pick"] = stub
        got = BT.blind_stop_orders(BookEx([o]), X, True, qtys=[65], want_qty=65, not_before_ts=1_000_000)
        check("TC-EXEC-0428 no fill_pick clock: no time filter, the fill is still found",
              got == ([], 65, 100.0), got)
    finally:
        if had:
            PKG.fill_pick = old_attr
        else:
            PKG.__dict__.pop("fill_pick", None)
        if old_mod is not None:
            sys.modules["app.execution.fill_pick"] = old_mod
        else:
            sys.modules.pop("app.execution.fill_pick", None)
    BT.reset_app_orders()
    w = {"order_id": "B2", "status": "OPEN", "tradingsymbol": X, "transaction_type": "BUY",
         "quantity": 65, "price": 100.0}
    got = BT.blind_stop_orders(BookEx([w]), X, True, qtys=[65], want_qty=65, stop_px="0")
    check("TC-EXEC-0428b a stop price of \"0\" sets no price band: the working order is adopted",
          got == (["B2"], 0, None), got)
    BT.reset_app_orders()


# ── GTT kill list ──────────────────────────────────────────────────────────
def kill_list(tmp, name):
    return BT.GttKillList("S", path=Path(tmp) / f"{name}.json")


class KillEx:
    def __init__(self, gtts=None, fills=None, status=None, cancel=None):
        self.gtts = gtts
        self.fills = fills or {}          # oid -> list of answers (last one repeats)
        self.status = status or {}
        self.cancel = cancel or {}        # gid -> list of answers
        self.cancel_calls, self.cancel_orders = [], []
        self.hook = None

    def get_gtts_or_none(self):
        return self.gtts

    def get_gtt_status(self, gid):
        if self.hook:
            h, self.hook = self.hook, None
            h(gid)
        return self.status.get(gid, "active")

    def get_order_fill(self, oid):
        seq = self.fills.get(oid) or [{}]
        return dict(seq.pop(0) if len(seq) > 1 else seq[0])

    def cancel_order(self, oid):
        self.cancel_orders.append(oid)

    def cancel_gtt_verified(self, gid, retries=4):
        self.cancel_calls.append(gid)
        seq = self.cancel.get(gid) or [False]
        return seq.pop(0) if len(seq) > 1 else seq[0]


def _gtt(gid, oid):
    return {"id": gid, "orders": [{"result": {"order_result": {"order_id": oid}}}]}


def t_kill_add_and_no_executor(tmp):
    kl = kill_list(tmp, "a")
    kl.add("G1", X)
    on_disk = json.loads((Path(tmp) / "a.json").read_text())
    check("TC-EXEC-0429 add() keeps an empty reason", on_disk["G1"]["why"] == "", on_disk)
    pages, logs = [], []
    n = kl.retry(None, log=logs.append, page=lambda m, s="error": pages.append(m), force=True)
    on_disk = json.loads((Path(tmp) / "a.json").read_text())
    check("TC-EXEC-0429b retry with no executor does nothing (no page, no try counted)",
          n == 1 and not pages and not logs and on_disk["G1"]["tries"] == 0, (n, pages, logs, on_disk))


def t_kill_fired_garbage(tmp):
    kl = kill_list(tmp, "b")
    kl.add("G1", X)
    ex = KillEx(gtts=[None], status={"G1": "triggered"})
    pages = []
    try:
        n = kl.retry(ex, page=lambda m, s="error": pages.append((s, m)), force=True)
        ok = n == 0 and len(pages) == 1 and "has TRIGGERED" in pages[0][1]
    except Exception as e:
        ok, pages = False, repr(e)
    check("TC-EXEC-0430 a fired GTT whose list row is garbage: retry does not raise, tells the user to check Kite",
          ok, pages)
    kl = kill_list(tmp, "c")
    kl.add("G2", X)
    ex = KillEx(gtts=[_gtt("G2", "O2")], status={"G2": "triggered"}, fills={"O2": [{}]})
    pages = []
    n = kl.retry(ex, page=lambda m, s="error": pages.append(m), force=True)
    check("TC-EXEC-0430b an order whose status cannot be read is not cancelled, the GTT stays listed and paged",
          n == 1 and ex.cancel_orders == [] and len(pages) == 1 and "O2 is still OPEN" in pages[0],
          (n, ex.cancel_orders, pages))


def t_settle_unknown_after_cancel():
    ex = KillEx(gtts=[_gtt("G4", "O4")], fills={"O4": [{"status": "OPEN"}, {}]})
    got = BT.GttKillList._settle_fired(ex, "G4", lambda m: None)
    check("TC-EXEC-0430c status unreadable after the cancel: still working, filled quantity unknown",
          got == (["O4"], None) and ex.cancel_orders == ["O4"], (got, ex.cancel_orders))


def t_kill_spent_unreadable_first(tmp):
    kl = kill_list(tmp, "d")
    kl.add("G3", X, spent=True)
    ex = KillEx(gtts=[_gtt("G3", "O3")], fills={"O3": [{}, {"status": "COMPLETE", "filled_qty": 65}]})
    pages, logs = [], []
    n = kl.retry(ex, log=logs.append, page=lambda m, s="error": pages.append(m), force=True)
    check("TC-EXEC-0431 a spent stop whose order status was unreadable at first: dropped, no 'now CANCELLED' page",
          n == 0 and not pages and not any("resting order" in m for m in logs), (n, pages, logs))


def t_kill_overlap(tmp):
    for spent in (False, True):
        kl = kill_list(tmp, f"e{int(spent)}")
        kl.add("A", X, spent=spent)
        kl.add("B", Y)
        ex = KillEx(gtts=[_gtt("A", "OA")], fills={"OA": [{"status": "COMPLETE", "filled_qty": 65}]},
                    cancel={"A": [True, False], "B": [False]})
        ex.hook = lambda gid: kl.retry(ex, force=True)          # a second pass runs inside the first
        kl.retry(ex, force=True)
        check(f"TC-EXEC-0432{'b' if spent else ''} overlapping passes ({'spent stop' if spent else 'plain GTT'} "
              f"gone): the outer pass still tries the next GTT",
              ex.cancel_calls.count("B") == 2 and kl.ids() == ["B"], (ex.cancel_calls, kl.ids()))


if __name__ == "__main__":
    tmp = tempfile.mkdtemp(prefix="bt_mutkill_ledger_")
    tests = [t_read_positions, t_strict_texts, t_view_legs, t_view_dead_ref, t_view_overrides,
             t_reserve_release_snapshot, t_claim_expiry, t_reserve_only_not_registered, t_own_defaults,
             t_block_texts, t_own_rows_unreadable, t_claim_many_keeps_prev, t_opposite, t_holders_accounts,
             t_holders_db_rows, t_blind_stop, t_settle_unknown_after_cancel]
    try:
        for fn in tests + [lambda: t_kill_add_and_no_executor(tmp), lambda: t_kill_fired_garbage(tmp),
                           lambda: t_kill_spent_unreadable_first(tmp), lambda: t_kill_overlap(tmp)]:
            try:
                fn()
            except Exception as e:
                import traceback
                traceback.print_exc()
                FAILS.append(f"{getattr(fn, '__name__', 'fn')}: {e!r}")
    finally:
        import shutil
        shutil.rmtree(tmp, ignore_errors=True)
        BT._accounts, BT._mode_of, BT.session_open = _REAL["accounts"], _REAL["mode_of"], _REAL["session_open"]
        BT._DB_BOOK.update(ts=0.0, who={}, bad=[], err="")
        BT.reset_app_orders()
    if FAILS:
        print(f"\n{len(FAILS)} FAILED: {FAILS}")
        sys.exit(1)
    print("\nALL BROKER_TRUTH LEDGER MUTKILL CHECKS PASSED")
