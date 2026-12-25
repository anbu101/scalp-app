# backend/app/engine/tma2/test_tma2_own_lots.py
#
# ── TMA2_OWN_LOTS_20261225 ── (DEF-302) Timberwolf's exit on a contract that another strategy holds too, after a
# close by hand in Kite; and the first exit after a stop that fired on an earlier day. The REAL Timberwolf and
# Velvet behind the real order facade on the Fleet's one Kite-shaped account (short of the same strike, long of the
# same wing). The third strategy of some cases is only its book, its stop order and its orders.
#   TC-CLOSE-0001…0010  our lots were closed by hand: nothing (or only the rest) is sent, the fill is booked
#   TC-CLOSE-0011…0022  no proof that they were ours: our own quantity goes out, as before
#   TC-CLOSE-0023…0026  weekend trade, exit after a restart, KILL
#   TC-CLOSE-0027…0034  the stop fired on an earlier day / the order book cannot be read / the book is behind
#   TC-CLOSE-0035…0042  another strategy closes in the same moment, a restart after the count, an intraday trade of
#                       the user's own, reads that hang, and one case for each remaining guard of the proof
#   TC-CLOSE-0043…0047  one order by hand for the lots of both strategies; what is counted already, and our own stop
# Run:  python3 scripts/run_suites.py backend/app/engine/tma2/test_tma2_own_lots.py
import contextlib
import io
import sqlite3
import sys
import threading
from datetime import timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_account_guard_fleet as A                               # noqa: E402
import test_fleet_live as F                                        # noqa: E402
from app.engine.tma2 import tma2_trade_manager as TM               # noqa: E402
from app.engine.tma2.tma2_common import TMA2Repo                   # noqa: E402
from app.engine.vet.vet_common import VetRepo                      # noqa: E402
from app.engine.vet.vet_manager import VetManager                  # noqa: E402
from app.execution import broker_truth as BT                       # noqa: E402
from app.execution import order_notes as ON                        # noqa: E402

IST = timezone(timedelta(hours=5, minutes=30))
FAILS = []
S, W = F.S_VT, F.W_SHARED                                          # the shared short, the shared wing
quiet = A.quiet


def check(name, cond, detail=""):
    print(f"[{'ok  ' if cond else 'MISS'}] {name}" + (f" — {str(detail)[:700]}" if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


class Kite(A.RawKite):
    """Orders carry the exchange's time, as Kite's do. lag: ids the order list does not show yet."""
    lag = ()
    book_down = None                                               # "raises" | "empty"

    def _new_order(self, *a, **k):
        had = len(self.orders)
        try:
            return super()._new_order(*a, **k)
        finally:
            for o in self.orders[had:]:
                o.setdefault("exchange_timestamp", int(self.clock()))

    def get_orders(self):
        if self.book_down == "raises":
            raise RuntimeError("read timeout")
        return [] if self.book_down else [o for o in super().get_orders() if o["order_id"] not in self.lag]

    def hand(self, sym, txn, qty):
        """The user in Kite: no order of the app."""
        return self._new_order(sym, txn, qty, self.px[sym] * (1.05 if txn == "BUY" else 0.95), src="HAND")


def fleet():
    """Velvet and Timberwolf are in: each short 130 of S and long 130 of W."""
    ON._reset_for_tests()
    f = A.fleet(Kite(F.prices()))
    f.alerts = []
    TM.record_alert = lambda code, msg="", **k: f.alerts.append((code, msg))
    k = f.kite
    k.clock.t = f.ts_of(12, 50)
    quiet(f.vet_enter)
    k.clock.t = f.ts_of(12, 56)
    quiet(f.t2_enter)
    k.clock.t = f.ts_of(13, 30)
    assert k.net == {S: -260, W: 260} and f.t2.group and f.vet.pos, k.net
    f.n0 = len(k.orders)
    return f


def out(f, sym=None):
    """The orders the app has sent since the setup: [(BUY | SELL, contract, quantity)]"""
    return [(o["transaction_type"], o["tradingsymbol"], o["quantity"]) for o in f.kite.orders[f.n0:]
            if o["src"] == "APP" and sym in (None, o["tradingsymbol"])]


def booked(f, direction="SELL"):
    with contextlib.closing(sqlite3.connect(f.t2_db)) as c:
        return c.execute("SELECT status, exit_price FROM tma2_trades WHERE direction=? ORDER BY id DESC LIMIT 1", (direction,)).fetchone()


def leave(f, at=(13, 31)):
    quiet(f.t2.kill_close, f.ts_of(*at))


def minute(f, at):
    f.kite.clock.t = f.ts_of(*at)
    quiet(f.t2.on_minute, f.ts_of(*at), None, f.chain)


OURS = [("BUY", S, 130), ("SELL", W, 130)]                          # an exit of ours in full


class Third:
    """Another strategy on the same contracts: its book, and its stop order at the broker."""

    def __init__(self, f, legs, stop=None, sid="TMA_V1"):
        self.f, self.legs, self.sid = f, dict(legs), sid
        self.ex = A.facade(f.kite, sid)
        for s, q in legs.items():
            f.kite._new_order(s, "BUY" if q > 0 else "SELL", abs(q), 1e9 if q > 0 else 0.05, src="HAND")
            f.kite.orders[-1]["exchange_timestamp"] = f.ts_of(13, 0)
        BT.claim_orders([o["order_id"] for o in f.kite.orders[f.n0:]])
        f.n0 = len(f.kite.orders)
        self.view = lambda: dict(self.legs)
        BT.LEDGER.register(sid, self.view)
        self.gtt = self.ex.place_gtt_sl_only_short(symbol=S, qty=abs(legs[S]), sl_price=stop, limit_buffer=1.05) if stop else None


# ── (1) closed by hand ─────────────────────────────────────────────────────
def t_closed_by_hand():
    f = fleet(); k = f.kite
    px = k.px[S]
    k.hand(S, "BUY", 130)
    k.set_px(S, px + 20)
    leave(f)
    check("TC-CLOSE-0001 the short was bought back by hand in Kite, Velvet holds the same contract: no second buy goes out, only the hedge is sold",
          out(f) == [("SELL", W, 130)] and k.net == {S: -130, W: 130} and f.t2.group is None, (out(f), k.net))
    check("TC-CLOSE-0001b booked at the price of the user's own order", booked(f) == ("CLOSED", px), (booked(f), px))
    check("TC-CLOSE-0001c the user is told once, by the app's name, that nothing was sent for it",
          [c for c, m in f.alerts if "Timberwolf: 130 of its 130" in m and "sends no order" in m] == ["TMA_CLOSED_IN_KITE"], f.alerts)
    quiet(f.vet_exit)
    check("TC-CLOSE-0001d Velvet then closes its own lots: the account is flat", not any(k.net.values()), k.net)

    f = fleet(); k = f.kite
    k.hand(S, "BUY", 130), k.hand(W, "SELL", 130)
    leave(f)
    check("TC-CLOSE-0002 both legs were closed by hand: no order at all, both booked, Velvet's lots untouched",
          out(f) == [] and k.net == {S: -130, W: 130} and f.t2.group is None and booked(f, "BUY") == ("CLOSED", k.px[W]),
          (out(f), k.net, booked(f, "BUY")))

    f = fleet(); k = f.kite
    k.hand(W, "SELL", 130)
    leave(f)
    check("TC-CLOSE-0003 only the hedge was sold by hand: the short is bought back, the hedge is not sold a second time",
          out(f) == [("BUY", S, 130)] and k.net == {S: -130, W: 130} and f.t2.group is None, (out(f), k.net))


def t_part_by_hand():
    f = fleet(); k = f.kite
    p1 = k.px[S]
    k.hand(S, "BUY", 65)
    k.set_px(S, p1 + 10)
    k.hand(W, "SELL", 65)
    leave(f)
    check("TC-CLOSE-0004 half of each leg was closed by hand: only the other half goes out",
          out(f) == [("BUY", S, 65), ("SELL", W, 65)] and k.net == {S: -130, W: 130} and f.t2.group is None, (out(f), k.net))
    check("TC-CLOSE-0004b booked at the average of both fills", booked(f) == ("CLOSED", p1 + 5), booked(f))

    f = fleet(); k = f.kite
    k.hand(S, "BUY", 65)
    k.reject[S] = "RMS: blocked"
    leave(f)
    check("TC-CLOSE-0005 …the broker refuses the rest: nothing is booked, the trade stays open, the user is told",
          f.t2.group is not None and booked(f)[0] == "OPEN" and any("NOT FILLED" in c for c in f.crit), (booked(f), f.crit))
    k.reject.clear()
    k.hand(S, "BUY", 65)
    minute(f, (13, 33))
    check("TC-CLOSE-0005b …and the user closes the rest by hand too: the next minute sends nothing more for the short",
          [o for o in out(f, S)] == [("BUY", S, 65)] and k.net[S] == -130 and f.t2.group is None, (out(f), k.net))
    f = fleet(); k = f.kite
    k.hand(S, "BUY", 65)
    k.reject[S] = "RMS: blocked"
    leave(f)
    k.reject.clear()
    minute(f, (13, 33))
    check("TC-CLOSE-0005c …or it is sent again the next minute: the rest, once", k.net == {S: -130, W: 130} and f.t2.group is None
          and out(f, S) == [("BUY", S, 65)] * 2, (out(f), k.net))


def t_everything_by_hand():
    f = fleet(); k = f.kite
    k.hand(S, "BUY", 260), k.hand(W, "SELL", 260)                  # Kite closes a net position with one order
    leave(f)
    check("TC-CLOSE-0006 the user closed everything on both contracts in Kite, Velvet's book does not know it yet: no order goes out, both legs are booked",
          out(f) == [] and not any(k.net.values()) and f.t2.group is None and booked(f) == ("CLOSED", k.px[S]), (out(f), k.net, booked(f)))

    f = fleet(); k = f.kite
    third = Third(f, {S: -130}, stop=230.0)
    quiet(f.vet_exit)                                               # Velvet is out: ours and the third one's lots are there
    f.n0 = len(k.orders)
    k.hand(S, "BUY", 130)
    k.cancel_gtt(f.t2.group["sell"]["gtt_id"])                      # (with its stop order, as he should)
    k.set_px(S, 235.0)                                              # and in the same moment the other strategy's stop fires
    assert k.net[S] == 0 and third.legs
    leave(f)
    check("TC-CLOSE-0007 both close at once, ours by hand and the other one's by its stop (not in its book yet): nothing is sent, and the price is the hand order's, not the stop's",
          out(f) == [("SELL", W, 130)] and k.net[S] == 0 and booked(f) == ("CLOSED", 200.0), (out(f), k.net, booked(f)))

    f = fleet(); k = f.kite
    Third(f, {S: -130}, stop=230.0)
    quiet(f.vet_exit)
    f.n0 = len(k.orders)
    k.hand(S, "BUY", 130)
    k.hand(S, "BUY", 130)
    for g in list(k.gtts):                                          # the user has also deleted the stop orders, as the app asks him to
        k.cancel_gtt(g)
    leave(f)
    check("TC-CLOSE-0008 everything closed in Kite and the stop orders deleted there too: nothing is sent",
          out(f) == [("SELL", W, 130)] and k.net[S] == 0 and f.t2.group is None, (out(f), k.net))


def t_one_order_serves_once():
    f = fleet(); k = f.kite
    k.hand(S, "BUY", 130)
    leave(f)
    ids = {o["order_id"] for o in k.orders if o["src"] == "HAND"}
    check("TC-CLOSE-0009 the user's order is noted as used, for the other strategies too", ids and ids <= BT.app_order_ids())
    quiet(f.t2_enter, (13, 40))                                     # the next trade, on the same strike
    k.clock.t = f.ts_of(13, 50)
    f.n0 = len(k.orders)
    assert f.t2.group and f.t2.group["sell"]["symbol"] == S and k.net[S] == -260, k.net
    leave(f, (13, 51))
    check("TC-CLOSE-0010 the next trade on the same strike is closed with its own order", out(f) == OURS and k.net == {S: -130, W: 130},
          (out(f), k.net))


# ── not proven: as before ──────────────────────────────────────────────────
def t_not_ours():
    def case(name, before, ok=lambda f: out(f) == OURS):
        f = fleet()
        Third(f, {S: -130}, stop=230.0)
        quiet(f.vet_exit)
        f.n0 = len(f.kite.orders)
        before(f)
        leave(f)
        check(name, ok(f) and f.t2.group is None, (out(f), f.kite.net, f.alerts))
        return f

    def fires(f):
        f.kite.set_px(S, 225.0)                                     # below the stop of either one
        f.kite.set_px(S, 231.0)

    def own_trade(f):                                               # a trade the user made for himself: sold and bought back
        f.kite.hand(S, "SELL", 130), f.kite.hand(S, "BUY", 130)
    t2_stop = fleet().t2.group["sell"]["sl"]
    assert t2_stop < 225
    # (our own stop is out of the way: the question is whose order the other one's is)

    def gone(f):
        f.kite.cancel_gtt(f.t2.group["sell"]["gtt_id"])
        f.t2.group["sell"]["gtt_id"] = None

    case("TC-CLOSE-0011 the OTHER strategy's stop has fired and it has not booked that yet: that order is not ours, our short is bought back",
         lambda f: (gone(f), fires(f)))
    case("TC-CLOSE-0012 …also when the user has traded the contract for himself meanwhile",
         lambda f: (gone(f), own_trade(f), fires(f)))

    def unnamed(f):
        gone(f), fires(f)
        for g in f.kite.gtts.values():
            if g["status"] == "triggered":
                g["orders"][0]["result"] = None
    case("TC-CLOSE-0013 …also when the stop does not say yet which order is its own", unnamed)

    def vanished(f):
        gone(f), fires(f)
        for g in f.kite.gtts.values():
            if g["status"] == "triggered":
                g["status"] = "deleted"
    case("TC-CLOSE-0014 …also when the fired stop is no longer in the broker's list", vanished)

    def unreadable(f):
        gone(f), fires(f)
        f.kite.get_gtts_or_none = lambda: None
    case("TC-CLOSE-0015 …also when the list of stop orders cannot be read", unreadable)

    def its_exit(f):                                                # the other one's own exit has filled, its book still lists the lots
        ex = A.facade(f.kite, "TMA_V1")
        gone(f), own_trade(f)
        ex.place_buy_exit(symbol=S, qty=130, reason="TP")
        f.n0 = len(f.kite.orders)
    case("TC-CLOSE-0016 the other strategy is in the middle of its own exit, and the user has traded the contract for himself: our short is bought back", its_exit)


def t_cannot_tell():
    """Our lots WERE closed by hand here, but something needed for the proof is missing: as before, our quantity goes out."""
    def case(name, spoil, ok=lambda f: ("BUY", S, 130) in out(f)):
        f = fleet()
        f.kite.hand(S, "BUY", 130)
        undo = spoil(f)
        leave(f)
        if callable(undo):
            undo()
        check(name, ok(f), (out(f), f.kite.net))

    case("TC-CLOSE-0017 another strategy is sending its entry on this contract: not judged, as before",
         lambda f: BT.LEDGER.reserve("IC_V2", {S: -195}))
    case("TC-CLOSE-0017b …or has just chosen it", lambda f: BT.LEDGER.claim(S, "IC_V2", "SELL", 195) and None)
    case("TC-CLOSE-0017c …Tomahawk's way to say so (0 lots)", lambda f: BT.LEDGER.reserve("TMA_V1", {S: 0}))

    def broken():
        raise RuntimeError("no book")

    def unknown(f):
        f.keep = broken
        BT.LEDGER.register("TSG_V1", f.keep)
    case("TC-CLOSE-0018 the book of another strategy cannot be read: as before", unknown)

    def rows_down(f):
        BT._DB_BOOK["bad"] = ["TMA_V1"]
        real, BT._mode_of = BT._mode_of, lambda sid: "LIVE"
        return lambda: (BT._DB_BOOK.update(bad=[]), setattr(BT, "_mode_of", real))
    case("TC-CLOSE-0018b …nor its rows in the database", rows_down)
    case("TC-CLOSE-0019 the positions cannot be read: as before, once", lambda f: setattr(f.kite, "positions_readable", False),
         lambda f: out(f, S) == [("BUY", S, 130)])
    case("TC-CLOSE-0020 the user's order list cannot be read: as before", lambda f: setattr(f.kite, "book_down", "empty"))

    def early(f):
        f.kite.orders[-1]["exchange_timestamp"] = f.ts_of(12, 52)
    case("TC-CLOSE-0021 the only order by hand is older than our entry: it does not count", early)
    case("TC-CLOSE-0021b …or has no time", lambda f: f.kite.orders[-1].pop("exchange_timestamp") and None)
    case("TC-CLOSE-0021c …or serves another strategy already", lambda f: BT.claim_orders([f.kite.orders[-1]["order_id"]]))

    def more(f):                                                    # 65 lots more than any book explains
        f.kite.hand(S, "SELL", 130), f.kite.hand(S, "SELL", 65)
    case("TC-CLOSE-0022 the account holds more than the books say: as before", more)

    f = fleet()
    leave(f)
    check("TC-CLOSE-0022b nobody has closed anything by hand: the exit is what it was", out(f) == OURS and f.kite.net == {S: -130, W: 130}
          and not [a for a in f.alerts if a[0] == "TMA_CLOSED_IN_KITE"], (out(f), f.alerts))


# ── the weekend trade, a restart, KILL ─────────────────────────────────────
def t_weekend():
    for by_hand, name in ((65, "TC-CLOSE-0023 the weekend trade was sold by hand, another strategy holds the same option: not sold a second time, booked at that price"),
                          (0, "TC-CLOSE-0023b nobody sold it: its own lots are sold, once")):
        f = fleet(); k = f.kite
        t2, sym = f.t2, F.sym(25000, "PE")
        k._new_order(sym, "BUY", 130, 1e9, src="HAND")
        k.orders[-1]["exchange_timestamp"] = f.ts_of(15, 16) - 3 * 86400
        BT.claim_orders([k.orders[-1]["order_id"]])
        t2.kick = {"group_id": "TMAK-X", "mode": "LIVE", "symbol": sym, "qty": 65, "entry": 100.0, "entry_ts": f.ts_of(15, 16) - 3 * 86400,
                   "entry_day": TM.ist_day_start(f.ts_of(15, 16) - 3 * 86400), "side": "PE", "db_id": None, "exit_state": None,
                   "order_id": "OLD", "sell_min": 560}
        other = lambda: {sym: 65}                                   # noqa: E731
        BT.LEDGER.register("IC_V2", other)
        f.n0 = len(k.orders)
        if by_hand:
            k.hand(sym, "SELL", 65)
        got = []
        real, t2._wk_book = t2._wk_book, lambda kk, ts, px, why: (got.append(px), real(kk, ts, px, why))
        quiet(t2._wk_step, "exit", f.ts_of(13, 31), f.chain)
        check(name, out(f, sym) == ([] if by_hand else [("SELL", sym, 65)]) and k.net[sym] == 65 and t2.kick is None
              and got == [k.px[sym]], (out(f, sym), k.net, got))


def t_restart():
    for when in ("before", "after"):
        f = fleet(); k = f.kite
        if when == "before":
            k.hand(S, "BUY", 130), k.hand(W, "SELL", 130)
        m = TM.TMA2TradeManager({}, TMA2Repo(db_path=f.t2_db), executor=A.facade(k, "TMA_V2"))
        m._sleep, m._clock = k.clock.sleep, k.clock
        f.t2 = m                                                    # (the old manager is gone, and its book with it)
        quiet(m.adopt_rows, m.repo.open_legs(), kite=k)
        if when == "after":
            k.hand(S, "BUY", 130), k.hand(W, "SELL", 130)
        ok = m.group is not None and not m.disabled
        leave(f)
        check(f"TC-CLOSE-0024 closed by hand {when} a restart of the app: the trade is taken up again, and its exit sends nothing",
              ok and out(f) == [] and k.net == {S: -130, W: 130} and m.group is None, (ok, out(f), k.net))


def t_kill():
    f = fleet(); k = f.kite
    k.hand(S, "BUY", 130), k.hand(W, "SELL", 130)
    for g in list(k.gtts):
        k.cancel_gtt(g)
    with A.kill_button(f) as b:
        r = b.kill("TMA_V2")
    check("TC-CLOSE-0025 KILL after a close by hand: nothing is sent, closed, and its looks at the broker find nothing left",
          out(f) == [] and r["ok"] is True and not r["left"] and r["checked"] and k.net == {S: -130, W: 130}, (out(f), r, k.net))
    f = fleet(); k = f.kite
    k.hand(S, "BUY", 65)
    with A.kill_button(f) as b:
        r = b.kill("TMA_V2")
    check("TC-CLOSE-0026 KILL after half of the short was closed by hand: the other half and the hedge are closed, nothing is left",
          out(f) == [("BUY", S, 65), ("SELL", W, 130)] and r["ok"] is True and not r["left"] and k.net == {S: -130, W: 130}, (out(f), r, k.net))


# ── (2) the stop of an earlier day ─────────────────────────────────────────
def carried(f, *, shared, stamp=None, listed="YESTERDAY"):
    """The trade is of the day before. Its stop fired then: the order it sent is `listed`."""
    k, g = f.kite, f.t2.group
    if not shared:
        quiet(f.vet_exit)
        f.n0 = len(k.orders)
    g["sig_ts"] -= 86400
    row = k.gtts[str(g["sell"]["gtt_id"])]
    row["status"] = "triggered"
    row["orders"][0]["result"] = {"order_result": {"order_id": listed}, **({"timestamp": stamp} if stamp else {})}
    return g


def t_old_stop():
    y, t = "2026-11-12 15:29:40", "2026-11-13 13:30:59"
    for stamp in (y, None):
        f = fleet()
        carried(f, shared=False, stamp=stamp)
        leave(f)
        check(f"TC-CLOSE-0027 its stop fired on an earlier day and that order came to nothing ({'the list says when' if stamp else 'no time in the list'}): the exit goes out at once",
              out(f) == OURS and not any(f.kite.net.values()) and f.t2.group is None, (out(f), f.kite.net))
    f = fleet()
    carried(f, shared=True, stamp=y)
    leave(f)
    check("TC-CLOSE-0028 …also beside Velvet on the same contracts: our own lots, once", out(f) == OURS and f.kite.net == {S: -130, W: 130}
          and f.t2.group is None, (out(f), f.kite.net))

    for down in ("raises", "empty"):
        f = fleet(); k = f.kite
        carried(f, shared=False, stamp=y)
        k.book_down = down
        if down == "empty":
            k.positions_readable = False                            # the session is not ready: every list is empty or missing
        leave(f)
        sent = out(f)
        k.book_down, k.positions_readable = None, True
        minute(f, (13, 33))
        check(f"TC-CLOSE-0029 the order book cannot be read ({down}): nothing is sent then, the user is told, and the exit goes out as soon as it can be read",
              sent == [] and any("NOT FILLED" in c for c in f.crit) and out(f) == OURS and f.t2.group is None, (sent, out(f), f.crit))

    for same_day in (False, True):
        f = fleet(); k = f.kite
        g = carried(f, shared=False, stamp=None if same_day else t)
        if same_day:
            g["sig_ts"] += 86400
        oid = k._new_order(S, "BUY", 130, 1e9, src="GTT")
        k.gtts[str(g["sell"]["gtt_id"])]["orders"][0]["result"]["order_result"]["order_id"] = oid
        k.lag = (oid,)
        real = k.get_order_fill
        k.get_order_fill = lambda o: {"status": None, "found": False} if o in k.lag else real(o)
        leave(f)
        first = out(f)
        k.lag = ()
        minute(f, (13, 33))
        check(f"TC-CLOSE-0030 its stop has fired TODAY and the order book is behind ({'entered today' if same_day else 'a trade of the day before'}): the buy-back is not sent beside it, its fill is booked",
              first == [] and out(f) == [("SELL", W, 130)] and k.net[S] == 0 and f.t2.group is None, (first, out(f), k.net))

    f = fleet(); k = f.kite
    carried(f, shared=True, stamp=y)
    k.net[S] += 130                                                 # it had filled that day, while the app was off
    leave(f)
    minute(f, (13, 33))
    check("TC-CLOSE-0031 on a shared contract, and the order of that day had filled: nothing is sent and nothing is booked, the user is told (as before)",
          out(f) == [] and f.t2.group is not None and any("NOT FILLED" in c for c in f.crit), (out(f), f.crit))

    f = fleet(); k = f.kite
    carried(f, shared=False, stamp=y)
    k.net[S] += 130
    leave(f)
    minute(f, (13, 33)), minute(f, (13, 36))
    check("TC-CLOSE-0032 the contract is ours alone and that order had filled: no buy goes out, and the flat reading is booked once it is proven",
          out(f) == [("SELL", W, 130)] and k.net[S] == 0 and f.t2.group is None, (out(f), k.net))

    f = fleet(); k = f.kite
    carried(f, shared=True, stamp=y)
    k.hand(S, "BUY", 130)
    leave(f)
    first = out(f)
    check("TC-CLOSE-0033 an old stop order AND our lots closed by hand today, beside Velvet: no buy goes out, and it is booked",
          first == [("SELL", W, 130)] and k.net[S] == -130 and f.t2.group is None, (first, k.net))

    f = fleet(); k = f.kite
    g = carried(f, shared=False, stamp=y)
    k.cancel_gtt_verified = lambda gid, retries=4: False            # the first look at the stop fails, the exit goes on
    real = k.gtt_last_state
    k.gtt_last_state = lambda gid: "active"
    k.reject[S] = "RMS: blocked"
    leave(f)
    del k.cancel_gtt_verified
    k.gtt_last_state = real
    k.reject.clear()
    minute(f, (13, 33))
    check("TC-CLOSE-0034 the old stop is only found by the retry of the exit: the same rule", out(f, S) == [("BUY", S, 130)] * 2
          and not any(k.net.values()) and f.t2.group is None, (out(f), k.net))


# ── found by the reviews ───────────────────────────────────────────────────
def restart(f):
    """The app is started again: a new manager takes the trade up from its rows (the old one's book is gone with it)."""
    k = f.kite
    m = TM.TMA2TradeManager({}, TMA2Repo(db_path=f.t2_db), executor=A.facade(k, "TMA_V2"))
    m._sleep, m._clock = k.clock.sleep, k.clock
    f.t2 = m
    quiet(m.adopt_rows, m.repo.open_legs(), kite=k)
    return m.group is not None and not m.disabled


def app_restart(f):
    """The whole app is started again: every note in memory is gone, the day's orders are kept in their file."""
    k, v = f.kite, f.vet
    BT.LEDGER.clear(), BT._INTENTS.clear(), BT._FLAT_SEEN.clear(), ON._reset_for_tests()
    restart(f)
    f.vet = VetManager(v.cfg, repo=VetRepo(f.vet_db), chain_fn=v.chain_fn, quote_fn=v.quote_fn, executor=A.facade(k, "VET_V1"), mode="LIVE")
    f.vet._sleep, f.vet._clock, f.vet._page = k.clock.sleep, k.clock, v._page
    f.vet.notify_activity = False
    quiet(f.vet.resume_from_db)
    assert f.vet.pos


def told(f):
    return [c for c, _ in f.alerts if c == "TMA_CLOSED_IN_KITE"]


def t_same_moment():
    f = fleet(); k = f.kite
    filled, go, real = threading.Event(), threading.Event(), k.place_buy_exit

    def slow(symbol, qty, reason):                                  # Kite has filled Velvet's order, its answer is on the way
        oid = real(symbol, qty, reason)
        if threading.current_thread().name == "velvet":
            filled.set(), go.wait(20)
        return oid
    k.place_buy_exit = slow
    with contextlib.redirect_stdout(io.StringIO()):
        t = threading.Thread(target=f.vet_exit, name="velvet", daemon=True)
        t.start()
        there = filled.wait(20)
        f.t2.kill_close(f.ts_of(13, 31))
        go.set(), t.join(20)
    check("TC-CLOSE-0035 Velvet closes the same contracts in the same moment, its buy-back is filled and Kite's answer is still on the way: both send their own orders, the account is flat",
          there and out(f, S) == [("BUY", S, 130)] * 2 and not any(k.net.values()) and f.t2.group is None and f.vet.pos is None and not told(f),
          (out(f), k.net, f.alerts))

    f = fleet(); k = f.kite
    k._new_order(S, "BUY", 130, 1e9)                                # its answer was lost: nobody in the app knows this order
    k.orders[-1]["tag"] = "STZZZ" + k.orders[-1]["tag"][5:]         # (or it is the order of a second Scalp Terminal)
    f.n0 = len(k.orders)
    leave(f)
    check("TC-CLOSE-0035b an order that carries the app's tag and that nobody knows is never the user's own: our quantity goes out",
          out(f) == OURS and f.t2.group is None and not told(f), (out(f), f.alerts))


def t_restart_after_count():
    f = fleet(); k = f.kite
    px = k.px[S]
    k.hand(S, "BUY", 130)
    k.reject[W] = "RMS: blocked"
    leave(f)
    first = f.t2.group is not None and k.net[S] == -130
    k.reject.clear()
    ok = restart(f)
    k.clock.t += 90
    k.set_px(S, px + 10)
    leave(f, (13, 40)), minute(f, (13, 42))
    check("TC-CLOSE-0036 closed by hand and counted, the hedge was refused, then the app is started again: the next exit counts it again and buys nothing",
          first and ok and out(f, S) == [] and k.net == {S: -130, W: 130} and booked(f) == ("CLOSED", px), (first, ok, out(f), k.net, booked(f)))
    quiet(f.vet_exit)
    check("TC-CLOSE-0036b Velvet then closes its own lots: the account is flat", not any(k.net.values()), k.net)

    f = fleet(); k = f.kite
    k.hand(S, "BUY", 65)
    k.reject[S] = "RMS: blocked"
    leave(f)
    k.reject.clear()
    ok = restart(f)
    k.clock.t += 90
    leave(f, (13, 40)), minute(f, (13, 42))
    check("TC-CLOSE-0036c …half of it by hand, the rest refused, and a restart: only the rest is bought",
          ok and k.net == {S: -130, W: 130} and f.t2.group is None, (ok, out(f), k.net))


class Mixed(Kite):
    """The user's own intraday (MIS) lots: Kite keeps them apart from the app's (NRML)."""
    mis = 0

    def get_open_positions_or_none(self):
        rows = [dict(r, product="NRML") for r in super().get_open_positions_or_none()]
        return rows + ([{"tradingsymbol": S, "quantity": self.mis, "product": "MIS"}] if self.mis else [])

    def intraday(self, txn, qty):
        self.mis += qty if txn == "BUY" else -qty
        self.orders.append(dict(order_id=f"MIS{len(self.orders)}", tradingsymbol=S, transaction_type=txn, quantity=qty, filled_quantity=qty,
                                pending_quantity=0, price=self.px[S], average_price=self.px[S], status="COMPLETE", status_message="",
                                product="MIS", src="HAND", tag="", exchange_timestamp=int(self.clock())))


def t_intraday():
    f = fleet(); k = f.kite
    k.__class__ = Mixed
    k.intraday("BUY", 130)
    leave(f)
    check("TC-CLOSE-0037 the user has bought the same strike for himself as an intraday trade: that closes nothing of ours, our short is bought back",
          out(f) == OURS and k.net == {S: -130, W: 130} and f.t2.group is None and not told(f), (out(f), k.net, f.alerts))

    f = fleet(); k = f.kite
    k.__class__ = Mixed
    k.hand(S, "SELL", 130), k.hand(S, "BUY", 130), k.intraday("BUY", 130)
    leave(f)
    check("TC-CLOSE-0037b …also when he has traded it as a normal (NRML) trade before", out(f) == OURS and k.net == {S: -130, W: 130} and not told(f), (out(f), k.net))

    f = fleet(); k = f.kite
    k.__class__ = Mixed
    px = k.px[S]
    k.intraday("BUY", 130), k.intraday("SELL", 130)
    k.set_px(S, px + 5)
    k.hand(S, "BUY", 130)
    leave(f)
    check("TC-CLOSE-0037c an intraday trade that is over, and then our lots closed by hand: nothing is sent, booked at the price of the closing order",
          out(f) == [("SELL", W, 130)] and k.net == {S: -130, W: 130} and booked(f) == ("CLOSED", px + 5), (out(f), k.net, booked(f)))


def t_reads_hang():
    f = fleet(); k = f.kite
    sent, real, t0 = {}, k._new_order, k.clock.t

    def hangs():
        k.clock.t += 7
        return None

    def new(sym, txn, *a, **kw):
        sent.setdefault(sym, k.clock.t - t0)
        return real(sym, txn, *a, **kw)
    k.get_open_positions_or_none, k._new_order = hangs, new
    leave(f)
    check("TC-CLOSE-0038 Kite does not answer the question for the positions for 7 seconds: the exit asks once, not once for each leg, and both orders go out",
          out(f) == OURS and f.t2.group is None and sent[W] < 14, (out(f), sent))


def t_each_guard():
    f = fleet(); k = f.kite                                         # the weekend trade is LONG of the strike that Timberwolf is short of
    k.net[S] += 65                                                  # (bought on an earlier day)
    f.t2.kick = {"group_id": "TMAK-Y", "mode": "LIVE", "symbol": S, "qty": 65, "entry": 100.0, "entry_ts": f.ts_of(13, 0), "side": "CE",
                 "db_id": None, "exit_state": None, "order_id": "OLD"}
    k.hand(S, "SELL", 65), k.hand(S, "BUY", 65)                     # a trade the user made for himself
    f.n0 = len(k.orders)
    quiet(f.t2._exit_sell_leg, f.t2.group, st_new(f))
    check("TC-CLOSE-0039 the weekend trade is long of the strike that Timberwolf is short of, and the user has traded it for himself: the whole short is bought back",
          out(f) == [("BUY", S, 130)], (out(f), k.net))

    for by_hand in (195, 130, 65, 0):
        f = fleet(); k = f.kite                                     # the weekend trade and the hedge are the same option
        k.net[W] += 65
        f.t2.kick = {"group_id": "TMAK-W", "mode": "LIVE", "symbol": W, "qty": 65, "entry": 100.0, "entry_ts": f.ts_of(13, 0), "side": "CE",
                     "entry_day": TM.ist_day_start(f.ts_of(13, 0)), "db_id": None, "exit_state": None, "order_id": "OLD", "sell_min": 560}
        if by_hand:
            k.hand(W, "SELL", by_hand)
        leave(f)
        if f.t2.kick:
            quiet(f.t2._wk_sell_inner, f.t2.kick, f.ts_of(13, 32), f.chain, "KILL")
        check(f"TC-CLOSE-0039b the weekend trade and the hedge are the same option, {by_hand} of the 195 were sold by hand: only the rest is sold, Velvet's lots stay",
              sum(q for _, _, q in out(f, W)) == 195 - by_hand and k.net == {S: -130, W: 130} and f.t2.group is None and f.t2.kick is None, (out(f), k.net, f.t2.kick))

    def beside_third(name, before):
        f = fleet(); k = f.kite
        third = Third(f, {S: -130}, stop=230.0)
        quiet(f.vet_exit)
        k.cancel_gtt(f.t2.group["sell"]["gtt_id"])
        f.t2.group["sell"]["gtt_id"] = None
        f.n0 = len(k.orders)
        before(f, k, third)
        leave(f)
        check(name, out(f) == OURS and f.t2.group is None and not told(f), (out(f), k.net, f.alerts))

    def unreadable(f, k, third):
        ON._reset_for_tests()                                       # after a restart nobody knows the other one's stop order
        k.set_px(S, 231.0)
        k.get_gtts_or_none = lambda: None
    beside_third("TC-CLOSE-0040 after a restart the other strategy's stop has fired, and the list of stop orders cannot be read: our short is bought back", unreadable)

    def books(f, k, third):                                         # the user closed the OTHER one's lots, and it books that while we look
        k.hand(S, "BUY", 130)
        real = k.get_orders
        k.get_orders = lambda: (third.legs.clear(), real())[1]
    beside_third("TC-CLOSE-0041 the other strategy books its own close while we look: the order by hand was for its lots, our short is bought back", books)

    f = fleet(); k = f.kite
    sym, now = F.sym(25000, "PE"), f.ts_of(13, 30)
    k._new_order(sym, "BUY", 130, 1e9, src="HAND")
    k.orders[-1]["exchange_timestamp"] = now
    entry = k.orders[-1]["order_id"]
    BT.claim_orders([entry])
    k.hand(sym, "SELL", 65)
    k.orders[-1]["exchange_timestamp"] = now - 30                   # the user's own, half a minute before our entry
    f.t2.kick = {"group_id": "TMAK-Z", "mode": "LIVE", "symbol": sym, "qty": 65, "entry": 100.0, "entry_ts": now, "entry_day": TM.ist_day_start(now),
                 "side": "PE", "db_id": None, "exit_state": None, "order_id": entry, "sell_min": 560}
    other = lambda: {sym: 65}                                       # noqa: E731
    BT.LEDGER.register("IC_V2", other)
    f.n0 = len(k.orders)
    quiet(f.t2._wk_sell_inner, f.t2.kick, now + 60, f.chain, "KILL")
    check("TC-CLOSE-0042 the weekend trade is closed on the day it was bought: an order by hand from just before its entry does not count, its lots are sold",
          out(f, sym) == [("SELL", sym, 65)], (out(f, sym), k.net))


def both_by_one_order(f):
    """What Kite's own Exit does: one order for the net position of each contract. The stop orders are deleted too."""
    for g in list(f.kite.gtts):
        f.kite.cancel_gtt(g)
    f.kite.hand(S, "BUY", 260), f.kite.hand(W, "SELL", 260)
    f.crit.clear()


def t_one_order_for_both():
    f = fleet(); k = f.kite
    px = k.px[S]
    both_by_one_order(f)
    k.set_px(S, px + 10)
    leave(f)
    quiet(f.vet_exit)
    check("TC-CLOSE-0043 the lots of both strategies were closed in Kite with ONE order for each contract: Timberwolf counts its half, and Velvet closes at once",
          f.t2.group is None and f.vet.pos is None and booked(f) == ("CLOSED", px), (f.vet.pos and f.vet.pos.get("exit_state"), booked(f)))
    check("TC-CLOSE-0043b …nobody is told that a short is still open, and no order goes out", not f.crit and out(f) == [] and not any(k.net.values()),
          (f.crit, out(f), k.net))

    f = fleet(); k = f.kite                                         # the same, but only the shorts: the hedges are still there
    both_by_one_order(f)
    k.net[W] += 260
    k.orders.pop()
    k.reject[W] = "RMS: blocked"
    leave(f)
    first = f.t2.group is not None and out(f, S) == []
    k.reject.clear()
    app_restart(f)
    k.clock.t += 90
    leave(f, (13, 40)), minute(f, (13, 42))
    f.crit.clear()
    quiet(f.vet_exit)
    check("TC-CLOSE-0044 one order for both shorts, counted; the hedge sale was refused, then the whole app is started again: nobody buys anything, and Velvet closes at once",
          first and out(f, S) == [] and k.net[S] == 0 and f.vet.pos is None and not f.crit, (first, out(f), k.net, f.crit))

    for how in ("exit", "KILL"):                                    # his own trade is in the same order
        f = fleet(); k = f.kite
        px = k.px[S]
        k.hand(S, "SELL", 130), k.hand(S, "BUY", 260)
        k.reject[W] = "RMS: blocked"
        leave(f)
        first = f.t2.group is not None and out(f, S) == []
        k.reject.clear()
        ok = restart(f)
        k.clock.t += 90
        k.set_px(S, px + 10)
        if how == "KILL":
            with A.kill_button(f) as b:
                b.kill("TMA_V2")                                    # (with the hedge refused before, KILL asks to be pressed again: as before)
                b.now[0] += 60
                b.kill("TMA_V2")
        else:
            leave(f, (13, 40)), minute(f, (13, 42))
        ok = ok and f.t2.group is None and booked(f) == ("CLOSED", px) and out(f, S) == [] and k.net == {S: -130, W: 130}
        quiet(f.vet_exit)
        check(f"TC-CLOSE-0047 the user bought back his own 130 and Timberwolf's 130 with one order, the hedge sale was refused, a restart, and then {how}: Timberwolf buys nothing, Velvet later its own 130, once",
              first and ok and out(f, S) == [("BUY", S, 130)] and not any(k.net.values()) and f.vet.pos is None, (first, ok, out(f), k.net, booked(f)))


def t_counted_once_and_own_stop():
    f = fleet(); k = f.kite
    k.hand(S, "BUY", 65)
    k.reject[S] = "RMS: blocked"
    leave(f)                                                        # his 65 are counted, the other 65 are refused
    k.reject.clear()
    first = f.t2.group is not None and len(told(f)) == 1 and k.net[S] == -195
    A.facade(k, "VET_V1").place_buy_exit(symbol=S, qty=65, reason="TP")     # half of Velvet's own exit has filled…
    k.lag = (k.orders[-1]["order_id"],)                             # …and the order list does not show it yet
    f.n0 = len(k.orders)
    minute(f, (13, 33))
    check("TC-CLOSE-0045 an order by hand that is counted already does not count again when half of Velvet's own exit is not in the order list yet: our other 65 are bought back",
          first and out(f, S) == [("BUY", S, 65)] and k.net[S] == -65 and len(told(f)) == 1, (first, out(f), k.net, f.alerts))

    f = fleet(); k = f.kite
    row = k.gtts[str(f.t2.group["sell"]["gtt_id"])]                 # our stop has fired and filled 65; the user cancels the rest of it…
    k.partial_once[S] = 65
    oid = k._new_order(S, "BUY", 130, 1e9, src="GTT")
    k.cancel_order(oid)
    row["status"], row["orders"][0]["result"] = "triggered", {"order_result": {"order_id": oid}}
    k.hand(S, "BUY", 65)                                            # …and buys the other 65 by hand
    assert k.net[S] == -130, k.net
    leave(f)
    check("TC-CLOSE-0046 our own stop bought back half and the user the other half: the stop's order does not stand in the way, nothing more is bought",
          out(f) == [("SELL", W, 130)] and k.net == {S: -130, W: 130} and f.t2.group is None, (out(f), k.net))


def st_new(f):
    """The state of an exit that has just begun."""
    return {"reason": "TP", "exit_ts": f.ts_of(13, 31), "model_sell_px": 1.0, "sell_fills": [], "hedge_fills": [], "working": {}, "attempts": 1,
            "alerted": set()}


if __name__ == "__main__":
    for fn in (t_closed_by_hand, t_part_by_hand, t_everything_by_hand, t_one_order_serves_once, t_not_ours, t_cannot_tell,
               t_weekend, t_restart, t_kill, t_old_stop, t_same_moment, t_restart_after_count, t_intraday, t_reads_hang, t_each_guard,
               t_one_order_for_both, t_counted_once_and_own_stop):
        print(f"── {fn.__name__}")
        try:
            fn()
        except Exception as e:
            import traceback
            traceback.print_exc()
            FAILS.append(f"{fn.__name__} raised {e!r}")
    if FAILS:
        print(f"\n{len(FAILS)} FAILED: {FAILS}")
        sys.exit(1)
    print("\nALL TIMBERWOLF OWN-LOTS CHECKS PASSED")
