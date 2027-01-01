# backend/app/risk/test_account_guard_close.py
#
# ── ACCOUNT_GUARD_20261224 ── (TD-339) "closed" must be true. Close everything and KILL against the REAL
# kill switch, its REAL adapters and flat checks, the real trade book (SQLite) and the real order facade
# (execution/strategy_executor.py); only the broker, the clock and the modes are faked. The clock, the
# book and the prices come from test_account_guard.py.
#   TC-ACCG-0145…0149  a strategy that is not running, or not yet, is never called closed
#   TC-ACCG-0150…0152  the page follows the book, not the mode
#   TC-ACCG-0153…0159  an entry order on its way is closed when it fills, or cancelled
#   TC-ACCG-0169…0170  an entry that is booked in the instant KILL looks
#   TC-ACCG-0209       the last look at the book fails: the page is told, not only Telegram
#   TC-ACCG-0164…0168  the same for the other strategies, for one no longer LIVE, and for a leg only the broker shows
#   TC-ACCG-0269…0272  what was left open is called closed only after a look at the broker, also after a restart
# Run:  python3 scripts/run_suites.py backend/app/risk/test_account_guard_close.py
import sqlite3
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace as NS

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from app.risk import test_account_guard as T                          # noqa: E402  (fakes the clock, alerts and prices)
from app.api import kill_routes                                        # noqa: E402
from app.engine.emc import emc_runtime                                # noqa: E402
from app.engine.orb import orb_manager as OM, orb_runtime             # noqa: E402
from app.engine.tma import tma_selection_loop as L_TMA                # noqa: E402
from app.engine.tma2 import tma2_selection_loop as L_TMA2             # noqa: E402
from app.engine.vet import vet_selection_loop as L_VET                # noqa: E402
from app.execution import strategy_executor as SE                     # noqa: E402

AG, BT, CR, F, KC, KS, ON, PAGES, check, at, live = T.AG, T.BT, T.CR, T.F, T.KC, T.KS, T.ON, T.PAGES, T.check, T.at, T.live
ADAPTERS, VERIFIERS = dict(KS._ADAPTERS), dict(KS._VERIFIERS)
SE._db_path = lambda: CR._db_path()
SE.PIN_PATH = T.TMP / "pin.json"
KS.SETTLE_SECS, KS.SETTLE_POLL = 0.3, 0.02
KS._ic_live_group_open = lambda sid: False
KS._spawn = lambda fn: None
KS.record_alert = lambda *a, **k: None
KS._notify_critical = lambda m: PAGES.append(("error", m))
MODES = {}
KS._mode = lambda sid: MODES.get(sid, "OFF")
KS._flip_to_paper = lambda sid: (MODES.__setitem__(sid, "PAPER"), True)[1]
OWN = {"TMA_V1": "tma_trades", "TMA_V2": "tma2_trades", "VET_V1": "vet_trades"}
BROKERS = {}                                                          # strategy → its Broker (facade() below); the others agree with the book
KC._ex = lambda sid: BROKERS.get(sid) or T.Agrees()


def fresh(**modes):
    """A new day-book with the private tables too, the real adapters, nothing running."""
    T.fresh()
    at(hh=11)
    with sqlite3.connect(CR._db_path()) as c:
        ddl = c.execute("SELECT sql FROM sqlite_master WHERE name='tma2_trades'").fetchone()[0]
        for t in ("tma_trades", "vet_trades"):
            c.execute(ddl.replace("tma2_trades", t))
    KS._ADAPTERS.clear(), KS._ADAPTERS.update(ADAPTERS)
    KS._VERIFIERS.clear(), KS._VERIFIERS.update(VERIFIERS)
    MODES.clear(), MODES.update(modes)
    L_TMA._RUNTIME["manager"] = L_TMA2._RUNTIME["manager"] = None
    L_VET._manager = None
    orb_runtime._MANAGER = emc_runtime._MANAGER = None
    BT.LEDGER.clear()
    BROKERS.clear()


def leg(sid, sym, direction, open_=True):
    T.N[0] += 1
    ts = int(T.CLOCK[0].timestamp())
    with sqlite3.connect(CR._db_path()) as c:
        c.execute(f"INSERT INTO {OWN[sid]} (mode, status, group_id, direction, tradingsymbol, qty, entry_ts, entry_price, exit_ts, "
                  "exit_price) VALUES ('LIVE',?,?,?,?,65,?,100.0,?,?)",
                  ("OPEN" if open_ else "CLOSED", "g1", direction, sym, ts - 600, None if open_ else ts, None if open_ else 99.0))
    T.MARKS[sym] = (100.0, 0)


def book(sql, *a):
    with sqlite3.connect(CR._db_path()) as c:
        c.execute(sql, a)


def close_all(wait=20):
    AG.start_close_all("loss")
    return T.finish(wait)


def last():
    return PAGES[-1][1] if PAGES else ""


# ── a strategy that is not running ─────────────────────────────────────────
def t_not_running():
    for sid, name in (("TMA_V2", "Timberwolf"), ("VET_V1", "Velvet"), ("TMA_V1", "Tomahawk")):
        fresh(**{sid: "LIVE"})
        leg(sid, "C24800CE", "SELL")
        leg(sid, "C26000CE", "BUY")
        r = close_all()[sid]
        check(f"TC-ACCG-0145 {name} is not running and holds two LIVE legs: close everything says STILL OPEN, close it in Kite",
              r["state"] == "still_open" and "2 still open" in r["detail"] and "close it in Kite. Delete its stop order (GTT) there too" in r["detail"]
              and f"STILL OPEN: {name}" in last(), (r, PAGES))
        check(f"TC-ACCG-0145b and {name} is not switched to PAPER as if it were flat", MODES[sid] == "LIVE", MODES)
        PAGES.clear()
        k = KS.kill(sid)
        check(f"TC-ACCG-0146 the KILL button on {name}'s own card says the same: not flat, stays LIVE, close it in Kite",
              k["ok"] is False and k["remaining"] == 2 and MODES[sid] == "LIVE" and "close it in Kite" in " ".join(k["detail"])
              and "lose it in Kite" in last() and "retry KILL" not in last(), (k, PAGES))
        book(f"UPDATE {OWN[sid]} SET status='CLOSED', exit_ts=1, exit_price=1")
        k = KS.kill(sid)
        check(f"TC-ACCG-0146b {name} not running and nothing open in the book: flat, switched to PAPER as before",
              k["ok"] is True and k["remaining"] == 0 and MODES[sid] == "PAPER", k)
        fresh(**{sid: "LIVE"})
        real, SE._db_path = SE._db_path, lambda: str(T.TMP / "nothere.db")
        k = KS.kill(sid)
        SE._db_path = real
        check(f"TC-ACCG-0146c {name} not running and the book cannot be read: not called flat",
              k["ok"] is False and k["remaining"] == -1 and MODES[sid] == "LIVE", k)


def t_not_ready():
    """The manager is there, but it has not taken its open position over yet (the seconds after a start)."""
    fresh(VET_V1="LIVE")
    leg("VET_V1", "V24000CE", "SHORT")
    L_VET._manager = NS(pos=None, kill=lambda ts: None)
    k = KS.kill("VET_V1")
    check("TC-ACCG-0147 Velvet runs but has not taken over its open position yet: KILL does not call it flat",
          k["ok"] is False and k["remaining"] == 1 and MODES["VET_V1"] == "LIVE", k)
    for sid, mod, made in (("EMC_V1", emc_runtime, {"closed": 0, "remaining": 0}), ("ORB_V1", orb_runtime, 0)):
        fresh(**{sid: "LIVE"})
        T.booked(sid, "LIVE", "E24000CE", "LONG", 100.0, at(hh=11) - 60)
        mod._MANAGER = NS(pos=None, open_left=lambda: 0)              # ── EMBER_F_20270101 ── (Ember's says itself what a KILL has to wait for)
        KS._ADAPTERS[sid] = lambda made=made: made
        k = KS.kill(sid)
        check(f"TC-ACCG-0147b the same for {AG._name(sid)}", k["ok"] is False and k["remaining"] == 1 and MODES[sid] == "LIVE", k)
        book("UPDATE paper_trades SET exit_price=1, exit_time=1, state='CLOSED'")
        k = KS.kill(sid)
        check(f"TC-ACCG-0147c and {AG._name(sid)} with nothing in the book is flat, as before", k["ok"] is True and MODES[sid] == "PAPER", k)


def t_book_decides():
    fresh(TMA_V2="LIVE", IC_V2="LIVE")
    m = NS(group={"id": 1}, kick=None)

    def kill_close(ts):                                               # closes its own group, not the older one
        book("UPDATE tma2_trades SET status='CLOSED', exit_ts=1, exit_price=1 WHERE tradingsymbol='MINE'")
        m.group = None
    m.kill_close = kill_close
    L_TMA2._RUNTIME["manager"] = m
    KS._ADAPTERS["IC_V2"], KS._VERIFIERS["IC_V2"] = lambda: {"closed": 0, "remaining": 0}, lambda: 0
    leg("TMA_V2", "MINE", "SELL")
    leg("TMA_V2", "OLDER", "SELL")
    AG._sleep, real = lambda s: None, AG._sleep
    r = close_all()
    AG._sleep = real
    check("TC-ACCG-0148 KILL reports flat, but the book still holds a LIVE leg of that strategy: STILL OPEN, not closed",
          r["TMA_V2"]["state"] == "still_open" and "1 still open" in r["TMA_V2"]["detail"] and "STILL OPEN: Timberwolf" in last(), (r, PAGES))
    # a leg nobody asked about turns up while the others are being closed
    fresh(IC_V2="LIVE")

    def ic():
        live("SCALP_V1", "S24000CE", "SHORT", 100.0, at(hh=11))
        return {"closed": 0, "remaining": 0}
    KS._ADAPTERS["IC_V2"], KS._VERIFIERS["IC_V2"] = ic, lambda: 0
    r = close_all()
    check("TC-ACCG-0149 before it says that nothing is left open, the whole book is read again and the leg is named",
          r["SCALP_V1"]["state"] == "still_open" and "STILL OPEN: Scala" in last(), (r, PAGES))
    fresh(IC_V2="LIVE")
    real_legs = F._legs_for

    def broken(sid, warns):
        warns.append("trades: database is locked")
        return []

    def ic2():
        F._legs_for = broken
        return {"closed": 0, "remaining": 0}
    KS._ADAPTERS["IC_V2"], KS._VERIFIERS["IC_V2"] = ic2, lambda: 0
    AG._sleep, real = lambda s: None, AG._sleep
    r = close_all()
    AG._sleep, F._legs_for = real, real_legs
    check("TC-ACCG-0149b the book cannot be read at the end: it says so, and does not say that nothing is left open",
          r["IC_V2"]["state"] == "still_open" and "No LIVE position is left open" not in last() and "heck Kite" in last(), (r, PAGES))


# ── what the page shows ────────────────────────────────────────────────────
def t_page_follows_book():
    fresh(IC_V2="PAPER")                                              # set to PAPER in Settings, its LIVE group still open
    KS._ic_live_group_open = lambda sid: sid == "IC_V2"
    live("IC_V2", "X24000CE", "SHORT", 100.0, at(hh=11) - 60)
    T.MARKS["X24000CE"] = (100.0, 0)
    KS._ADAPTERS["IC_V2"] = lambda: {"closed": 0, "remaining": 1, "detail": ["GTT 7 STILL ARMED"], "no_settle": True}
    KS._VERIFIERS["IC_V2"] = lambda: 1
    r = close_all()
    KS._ic_live_group_open = lambda sid: False
    check("TC-ACCG-0150 a LIVE group under a strategy already set to PAPER, and its KILL failed: the page keeps saying STILL OPEN",
          r["IC_V2"]["state"] == "still_open" and r["IC_V2"]["detail"], r)
    book("UPDATE trades SET exit_time=1, exit_price=1, state='CLOSED'")
    check("TC-ACCG-0150b once its legs are closed the page says closed",
          AG.status()["job"]["rows"][0]["state"] == "closed", AG.status()["job"])
    # somebody pressed KILL on the card while this strategy waited for its turn
    fresh(TMA_V2="LIVE")
    leg("TMA_V2", "C24800CE", "SELL")
    t = AG._targets()
    KS.eligibility, real = lambda: {"TMA_V2": {"eligible": True, "mode": "LIVE"}}, KS.eligibility
    MODES["TMA_V2"] = "PAPER"
    book("UPDATE tma2_trades SET status='CLOSED', exit_ts=1, exit_price=1")
    KS.eligibility = real
    job = {"day": "2026-12-17", "at": "11:00", "by": "button", "state": "running", "ended": None,
           "rows": [{"id": "TMA_V2", "legs": 1, "state": "waiting", "detail": ""}]}
    AG._S["job"] = job
    PAGES.clear()
    AG._run_close(job, t)
    check("TC-ACCG-0151 KILL on the card closed it while it waited in the queue: closed, no alarm",
          job["rows"][0]["state"] == "closed" and not [p for p in PAGES if p[0] == "error"], (job, PAGES))
    MODES["TMA_V2"] = "PAPER"
    book("UPDATE tma2_trades SET status='OPEN', exit_ts=NULL, exit_price=NULL")
    AG._run_close(job, t)
    check("TC-ACCG-0151b in PAPER already but the book still holds its leg: STILL OPEN", job["rows"][0]["state"] == "still_open", job)
    # KILL on the card during the run: what that one says is what the page says
    for left in ([], ["Still open at the broker: SELL 65 C24800CE. Close it in Kite, unless these are your own lots."]):
        fresh(IC_V2="LIVE", TMA_V2="LIVE")
        KS._REPORTS.clear()
        leg("TMA_V2", "C24800CE", "SELL")

        def card():
            KS._ADAPTERS["TMA_V2"] = lambda: (book("UPDATE tma2_trades SET status='CLOSED', exit_ts=1, exit_price=1"), 1)[1]
            KS.kill("TMA_V2")
            return {"closed": 0, "remaining": 0}
        KS._ADAPTERS["IC_V2"], KS._VERIFIERS["IC_V2"] = card, lambda: 0
        AG.CLOSE_AT_ONCE, real_n = 1, AG.CLOSE_AT_ONCE
        real_t, AG._targets = AG._targets, lambda: sorted(real_t(), key=lambda t: t["id"])      # Indica first
        real, KC.left = KC.left, lambda sid, once=False: {"left": left if sid == "TMA_V2" else [], "known": True}
        r = close_all()
        AG.CLOSE_AT_ONCE, AG._targets, KC.left = real_n, real_t, real
        check("TC-ACCG-0217 KILL on its card closed it during the run, " + ("something is left at the broker: the page names it" if left else "and nothing is left: closed"),
              r["TMA_V2"]["state"] == ("still_open" if left else "closed") and (not left or left[0] in r["TMA_V2"]["detail"]), (r, PAGES))
        got = kill_routes.kill_eligibility()
        check("TC-ACCG-0265b the list that the page asks for brings that report too, and none for a strategy without a KILL",
              got["TMA_V2"]["last"]["left"] == left and got["TMA_V2"]["last"]["id"] > 0 and got["TMA_V2"]["in_flight"] is False and got["VET_V1"]["last"] is None, got["TMA_V2"])
    # switched to PAPER before its turn came, by hand or by the watch of an older KILL: the broker says whether it is closed
    LATE = "The closing order SELL 65 C24800CE has not filled yet. Check it in Kite."
    for left, known in (([], True), ([LATE], True), ([], False)):
        fresh(IC_V2="LIVE", TMA_V2="LIVE")
        KS._REPORTS.clear()
        leg("TMA_V2", "C24800CE", "SELL")

        def watch():
            book("UPDATE tma2_trades SET status='CLOSED', exit_ts=1, exit_price=1")
            MODES["TMA_V2"] = "PAPER"
            return {"closed": 0, "remaining": 0}
        KS._ADAPTERS["IC_V2"], KS._VERIFIERS["IC_V2"] = watch, lambda: 0
        AG.CLOSE_AT_ONCE, real_n = 1, AG.CLOSE_AT_ONCE
        real_t, AG._targets = AG._targets, lambda: sorted(real_t(), key=lambda t: t["id"])
        real, KC.left = KC.left, lambda sid, once=False: {"left": left if sid == "TMA_V2" else [], "known": known or sid != "TMA_V2"}
        r = close_all()["TMA_V2"]
        AG.CLOSE_AT_ONCE, AG._targets, KC.left = real_n, real_t, real
        check("TC-ACCG-0283 on PAPER by the time its turn comes: " + ("its closing order still waits, so the page says STILL OPEN and names it" if left else
              "nothing is left at the broker: closed" if known else "the broker could not be asked: closed in the app, with \"not checked\""),
              (r["state"], r["detail"], r["unchecked"]) == (("still_open", LATE, False) if left else ("closed", "" if known else KC.NOT_CHECKED, not known)), r)
    # a failed close, repaired with the KILL button; and one cut off by a restart
    for state in ("still_open", "unknown"):
        fresh(IC_V4="LIVE")
        live("IC_V4", "Y24000CE", "SHORT", 100.0, at(hh=11) - 60)
        AG._S["job"] = {"day": "2026-12-17", "at": "11:00", "by": "button", "state": "done", "ended": "11:01",
                        "rows": [{"id": "IC_V4", "legs": 1, "state": state, "detail": "x"}]}
        row = lambda: AG.status()["job"]["rows"][0]["state"]
        before = row()
        MODES["IC_V4"] = "PAPER"
        flipped = row()
        book("UPDATE trades SET exit_time=1, exit_price=1, state='CLOSED'")
        check(f"TC-ACCG-0151c a row that said \"{state}\" turns to closed when KILL on the card has closed it, not before",
              (before, flipped, row()) == (state, state, "closed"), (before, flipped, row()))
    # the book is read without the lock every opening order needs
    fresh(IC_V4="PAPER")
    AG._S["job"] = {"day": "2026-12-17", "at": "11:00", "by": "button", "state": "done", "ended": "11:01",
                    "rows": [{"id": "IC_V4", "legs": 1, "state": "still_open", "detail": "x"}]}
    real_legs, free = F._legs_for, []

    def probe(sid, warns):
        def other():
            got = AG._lock.acquire(timeout=1)
            free.append(got)
            if got:
                AG._lock.release()
        th = threading.Thread(target=other)
        th.start(), th.join()
        return real_legs(sid, warns)
    F._legs_for = probe
    AG.status()
    F._legs_for = real_legs
    check("TC-ACCG-0152 the page's question never makes an order wait: the book is read with the lock free", free and all(free), free)


# ── an entry order on its way ──────────────────────────────────────────────
class Broker:
    """One order book: an entry fills when the test says so. can_cancel False: the broker refuses every cancel."""

    def __init__(self):
        self.net, self.orders, self.asked, self.n, self.can_cancel = {}, {}, 0, 0, True

    def _new(self, sym, side, qty, status):
        self.n += 1
        oid = f"O{self.n}"
        self.orders[oid] = {"symbol": sym, "side": side, "qty": qty, "status": "OPEN"}
        if status == "COMPLETE":
            self.fill(oid)
        return oid

    def fill(self, oid="O1"):
        o = self.orders[oid]
        if o["status"] == "OPEN":
            o["status"] = "COMPLETE"
            self.net[o["symbol"]] = self.net.get(o["symbol"], 0) + (o["qty"] if o["side"] == "BUY" else -o["qty"])

    def sent(self):
        return [(o["side"], o["symbol"], o["qty"], o["status"]) for o in self.orders.values()]

    def place_buy(self, symbol, token, qty):
        return self._new(symbol, "BUY", qty, "OPEN"), 0.0, qty

    def place_sell_entry(self, symbol, token, qty):
        return self._new(symbol, "SELL", qty, "OPEN"), 99.0, qty

    def place_market_sell(self, symbol, qty):
        return self._new(symbol, "SELL", qty, "COMPLETE")

    def get_order_fill(self, oid):
        self.asked += 1
        o = self.orders[oid]
        done = o["status"] == "COMPLETE"
        return {"found": True, "status": o["status"], "avg_price": 120.0 if done else 0.0, "filled_qty": o["qty"] if done else 0}

    def cancel_order(self, oid, symbol=""):
        if not self.can_cancel:
            raise RuntimeError("Order cannot be cancelled now (503)")
        if self.orders[oid]["status"] == "OPEN":
            self.orders[oid]["status"] = "CANCELLED"

    def get_orders(self):
        return [{"order_id": i, "tradingsymbol": o["symbol"], "transaction_type": o["side"], "quantity": o["qty"], "status": o["status"],
                 "filled_quantity": o["qty"] if o["status"] == "COMPLETE" else 0} for i, o in self.orders.items()]

    def get_open_positions_or_none(self):
        return [{"tradingsymbol": s, "quantity": q} for s, q in self.net.items() if q]

    def get_positions_raw_or_none(self):
        day = {}
        for o in self.orders.values():
            if o["status"] == "COMPLETE":
                day.setdefault(o["symbol"], {"BUY": 0, "SELL": 0})[o["side"]] += o["qty"]
        return {"net": [{"tradingsymbol": s, "exchange": "NFO", "quantity": self.net.get(s, 0), "day_buy_quantity": day.get(s, {}).get("BUY", 0),
                         "day_sell_quantity": day.get(s, {}).get("SELL", 0)} for s in {*self.net, *day}], "day": []}

    def get_gtts_or_none(self): return []


class Day:
    def on_entry_abandoned(self): pass

    def on_position_closed(self): pass

    def on_entry_fill(self, **k): return NS(tp_prem=200.0, sl_spot=24000.0)


def facade(sid, br):
    BROKERS[sid] = br
    BT._DB_BOOK.update(ts=1e18, who={}, bad=[], err="")
    return SE.StrategyExecutor(sid, build=lambda b: br, resolve=lambda: "ZERODHA", is_open=lambda: 0, pin_path=T.TMP / "p.json")


def orb():
    """The real Outrider manager on the real facade, writing the real book."""
    fresh(ORB_V1="LIVE")
    br = Broker()
    OM.FILL_TIMEOUT_S, OM.FILL_POLL_S = 3.0, 0.02
    OM.record_alert = lambda *a, **k: None
    OM.insert_paper_trade = lambda **k: T.booked("ORB_V1", "LIVE", k["symbol"], "LONG", k["entry_price"], int(T.CLOCK[0].timestamp()), qty=k["qty"])
    m = OM.OrbManager(executor=facade("ORB_V1", br), cfg_fn=lambda: {"trade_execution_mode": MODES["ORB_V1"], "lots": 1, "lot_size": 65},
                      notifier=NS(notify_trade_entry=lambda p: None, notify_trade_exit=lambda p: None))
    m._close_row = lambda pos, px, why: book("UPDATE paper_trades SET exit_price=?, exit_time=?, state='CLOSED' WHERE symbol=?",
                                             px, int(T.CLOCK[0].timestamp()), pos.symbol)
    m.day = Day()
    orb_runtime._MANAGER = m
    KS._ADAPTERS["ORB_V1"] = lambda: m.kill_all()
    th = threading.Thread(target=lambda: m.open_trade(symbol="N24000CE", token=1, side="CE", ltp=120.0, entry_spot=24100.0, sig_ts=1))
    th.start()
    t0 = time.time()
    while not br.orders and time.time() - t0 < 5:
        time.sleep(0.01)
    return br, m, th


def t_entry_on_its_way():
    br, m, th = orb()
    br.can_cancel = False                                             # it fills before Kite takes the cancel
    AG._sleep = lambda s: time.sleep(0.02)
    AG.start_close_all("loss")
    time.sleep(0.3)
    mid = AG.status()["job"]["rows"][0]["state"], MODES["ORB_V1"], list(PAGES)
    br.fill()
    r = T.finish(20)
    th.join(5)
    check("TC-ACCG-0153 Outrider's entry order is on its way: close everything settles that first, and says nothing yet",
          mid == ("closing", "LIVE", []), mid)
    check("TC-ACCG-0153b it fills: the new position is closed, and only then it says closed",
          r["ORB_V1"]["state"] == "closed" and m.pos is None and not br.net.get("N24000CE") and MODES["ORB_V1"] == "PAPER"
          and "STILL OPEN" not in last() and "closed Outrider" in last() and len(br.orders) == 2, (r, br.net, br.sent(), PAGES))
    br, m, th = orb()
    AG.start_close_all("loss")
    r = T.finish(20)
    th.join(5)
    check("TC-ACCG-0153c it does not fill: the order is cancelled at the broker, nothing is sold, nothing is left open",
          r["ORB_V1"]["state"] == "nothing_open" and br.sent() == [("BUY", "N24000CE", 65, "CANCELLED")] and MODES["ORB_V1"] == "PAPER"
          and "No LIVE position is left open" in last(), (r, br.sent(), PAGES))
    br, m, th = orb()
    AG.start_close_all("loss")
    time.sleep(0.05)
    br.orders["O1"]["status"] = "REJECTED"
    r = T.finish(20)
    th.join(5)
    check("TC-ACCG-0154 the broker rejects that entry: nothing open, and it is done at once",
          r["ORB_V1"]["state"] == "nothing_open" and MODES["ORB_V1"] == "PAPER" and "No LIVE position is left open" in last(), (r, PAGES))
    br, m, th = orb()
    br.can_cancel = False
    AG.start_close_all("loss")
    r = T.finish(20)
    check("TC-ACCG-0154b it neither fills nor can be cancelled: the order is named, never called closed, and Outrider stays LIVE",
          r["ORB_V1"]["state"] == "still_open" and "MAY" not in r["ORB_V1"]["detail"] and MODES["ORB_V1"] == "LIVE"
          and "STILL OPEN: Outrider" in last() and any("The entry order BUY 65 N24000CE still waits" in p[1] for p in PAGES), (r, MODES, PAGES))
    br.fill()
    th.join(5)
    br, m, th = orb()
    br.can_cancel = False
    k = KS.kill("ORB_V1")
    check("TC-ACCG-0155 the KILL button on its card in the same case: not flat, stays LIVE, and says which order to cancel in Kite",
          k["ok"] is False and MODES["ORB_V1"] == "LIVE" and "The entry order BUY 65 N24000CE still waits" in " ".join(k["detail"]) and len(br.orders) == 1, k)
    br.fill()
    th.join(5)
    k = KS.kill("ORB_V1")
    check("TC-ACCG-0155b and once it has filled, KILL closes it", k["ok"] is True and k["closed"] == 1 and not br.net.get("N24000CE")
          and MODES["ORB_V1"] == "PAPER", (k, br.net))
    AG._sleep = time.sleep


def t_second_position():
    """One position open, a second one on its way (Bobbin's other side)."""
    fresh(BB_V1="LIVE")
    AG._sleep = lambda s: time.sleep(0.02)
    br = Broker()
    ex = facade("BB_V1", br)
    live("BB_V1", "B24000CE", "LONG", 100.0, at(hh=11) - 60)
    T.MARKS["B24000CE"] = (100.0, 0)
    br.net["B24000CE"] = 65
    seen = []

    def squareoff():
        with sqlite3.connect(CR._db_path()) as c:
            mine = [r[0] for r in c.execute("SELECT symbol FROM trades WHERE exit_time IS NULL")]
        for s in mine:
            ex.place_market_sell(s, 65)
            book("UPDATE trades SET exit_time=?, exit_price=1, state='CLOSED' WHERE symbol=?", int(T.CLOCK[0].timestamp()), s)
        seen.append(mine)
        return {"closed": len(mine), "remaining": KS._open_trades_rows("BB_V1"), "detail": []}
    KS._ADAPTERS["BB_V1"] = squareoff
    KS._open_trades_rows, real = (lambda sid: SE.open_live_rows(sid)), KS._open_trades_rows
    br.can_cancel = False
    oid = ex.place_buy("B24000PE", 1, 65)[0]
    t0 = time.time()
    AG.start_close_all("button")
    while not seen and time.time() - t0 < 5:
        time.sleep(0.01)
    took = time.time() - t0
    r = T.finish(20)
    check("TC-ACCG-0156 one side open, the other side's entry cannot be cancelled: the open one is closed after ten seconds at most (here: half a one)",
          seen and seen[0] == ["B24000CE"] and took < 1.5, (seen, took))
    check("TC-ACCG-0156b Bobbin stays LIVE, and the waiting order is named",
          r["BB_V1"]["state"] == "still_open" and MODES["BB_V1"] == "LIVE" and any("The entry order BUY 65 B24000PE still waits" in p[1] for p in PAGES), (r, PAGES))
    br.fill(oid)
    live("BB_V1", "B24000PE", "LONG", 100.0, int(T.CLOCK[0].timestamp()))
    T.MARKS["B24000PE"] = (100.0, 0)
    r = close_all()
    KS._open_trades_rows, AG._sleep = real, time.sleep
    check("TC-ACCG-0156c it filled after all: Close everything once more closes it",
          r["BB_V1"]["state"] == "closed" and not any(br.net.values()) and MODES["BB_V1"] == "PAPER", (r, br.net, seen, MODES))


def t_order_path():
    """What following an entry costs the order itself: nothing."""
    fresh(ORB_V1="LIVE")
    br = Broker()
    ex = facade("ORB_V1", br)
    out = ex.place_buy("N24000CE", 1, 65)
    check("TC-ACCG-0157 the order call returns what the broker returned, and asks the broker nothing more",
          out == ("O1", 0.0, 65) and br.asked == 0 and len(br.orders) == 1, (out, br.asked))
    check("TC-ACCG-0157b it is on its way until the broker says how it ended", KC.entry_running("ORB_V1") is True)
    br.fill()
    KC._SEEN.clear()                                                  # an answer of the broker is used for half a second
    check("TC-ACCG-0157c then it is not", KC.entry_running("ORB_V1") is False)
    fresh(ORB_V1="LIVE")
    ex = facade("ORB_V1", br)
    AG.stop_new_trades("button")
    try:
        ex.place_buy("N24000CE", 1, 65)
        got = "sent"
    except RuntimeError as e:
        got = str(e)
    check("TC-ACCG-0157d an entry that was refused is not on its way", "no new trades today" in got and KC.entry_running("ORB_V1") is False, got)
    fresh(ORB_V1="LIVE")
    ex = facade("ORB_V1", br)

    def boom(*a, **k):
        raise RuntimeError("no memory")
    keep = {n: getattr(ON, n) for n in ("begin", "end", "open_refused", "close_refused")}
    for n in keep:
        setattr(ON, n, boom)
    try:
        a, b = ex.place_buy("N24000CE", 1, 65), ex.place_market_sell("N24000CE", 65)
        got = (a[1:], b)
    except Exception as e:
        got = repr(e)
    for n, fn in keep.items():
        setattr(ON, n, fn)
    check("TC-ACCG-0158 a fault in the following never stops an order, in or out", got == ((0.0, 65), "O3"), got)
    fresh(TMA_V1="LIVE")
    ex = facade("TMA_V1", br)
    oid = ex.place_buy("H24000PE", 1, 65)[0]
    br.fill(oid)
    ex.place_market_sell("H24000PE", 65)
    check("TC-ACCG-0159 an entry that was sold back (a hedge without its sale) is over, and nothing is left at the broker",
          KC.entry_running("TMA_V1") is False and KC.left("TMA_V1") == {"left": [], "known": True}, KC.left("TMA_V1"))


# ── who else can say "closed" ──────────────────────────────────────────────
def t_others_not_running():
    """Icarus, Scenic, Scribe, Harbor and Bobbin without their manager or engine."""
    from app.core.engine_registry import BB_ENGINE_REGISTRY
    from app.core.ha_engine_registry import HA_ENGINE_REGISTRY
    from app.db import scalp_v3_repo as R3, scalpv5_repo as R5
    assert not list(BB_ENGINE_REGISTRY) and not list(HA_ENGINE_REGISTRY)
    real = KS._open_trades_rows, R3.get_all_open_v3_trades, R5.get_all_open_v5_trades, KS._book_left
    KS._open_trades_rows = lambda sid: SE.open_live_rows(sid)
    R3.get_all_open_v3_trades = R5.get_all_open_v5_trades = lambda *a, **k: [1] * SE.open_live_rows("IC_V4")
    KS._book_left = lambda sid: SE.open_live_rows("IC_V4" if sid.startswith("SCALP") else sid)
    for sid in ("IC_V2", "HA_V1", "BB_V1", "BB_V2", "SCALP_V3", "SCALP_V5"):
        fresh(**{sid: "LIVE"})
        live("IC_V4" if sid.startswith("SCALP") else sid, "Q24000CE", "SHORT", 100.0, at(hh=11) - 60)
        PAGES.clear()
        k = KS.kill(sid)
        check(f"TC-ACCG-0164 {AG._name(sid)} is not running and holds a LIVE leg: stays LIVE, and KILL says close it in Kite, not press again",
              k["ok"] is False and k["remaining"] == 1 and MODES[sid] == "LIVE" and "close it in Kite" in last() and "retry KILL" not in last(),
              (k, PAGES))
        book("UPDATE trades SET exit_time=1, exit_price=1, state='CLOSED'")
        k = KS.kill(sid)
        check(f"TC-ACCG-0164b {AG._name(sid)} not running with nothing open: flat, as before", k["ok"] is True and MODES[sid] == "PAPER", k)
    KS._open_trades_rows, R3.get_all_open_v3_trades, R5.get_all_open_v5_trades, KS._book_left = real


def t_entry_no_longer_live():
    """The user set Outrider to PAPER while its LIVE entry was on its way: it is not on the list."""
    AG._sleep = lambda s: time.sleep(0.02)
    for how in ("fills", "waits", "cannot be cancelled"):
        br, m, th = orb()
        br.can_cancel = how == "waits"
        MODES["ORB_V1"], MODES["IC_V2"] = "PAPER", "LIVE"
        KS._ADAPTERS["IC_V2"], KS._VERIFIERS["IC_V2"] = lambda: {"closed": 0, "remaining": 0}, lambda: 0
        if how == "fills":
            threading.Timer(0.15, br.fill).start()
        AG.start_close_all("button")
        r = T.finish(20)
        row = r.get("ORB_V1") or {}
        if how == "fills":
            check("TC-ACCG-0165 the entry of a strategy that is no longer LIVE fills meanwhile: it is named as open",
                  "STILL OPEN: Outrider" in last() and row.get("state") == "still_open" and "BUY 65 N24000CE" in row["detail"], (r, PAGES))
        elif how == "waits":
            check("TC-ACCG-0165b it still waits: it is cancelled at the broker, and nothing is left open",
                  br.sent() == [("BUY", "N24000CE", 65, "CANCELLED")] and not row and "No LIVE position is left open" in T.BELLS[-1][2], (r, br.sent(), T.BELLS))
        else:
            check("TC-ACCG-0165c it cannot be cancelled: the order is named",
                  "STILL OPEN: Outrider" in last() and "The entry order BUY 65 N24000CE still waits" in row.get("detail", ""), (r, PAGES))
        br.can_cancel = True
        br.cancel_order("O1")
        th.join(5)
    AG._sleep = time.sleep


def row_job(sid, **kw):
    AG._S["job"] = {"day": "2026-12-17", "at": "11:00", "by": "button", "state": "done", "ended": "11:01",
                    "rows": [{"id": sid, "legs": 1, "state": "still_open", "detail": "x", **kw}]}
    return lambda: AG.status()["job"]["rows"][0]["state"]


def t_page_and_broker():
    fresh(ORB_V1="LIVE")
    br = Broker()
    oid = facade("ORB_V1", br).place_buy("N24000CE", 1, 65)[0]
    row = row_job("ORB_V1")
    MODES["ORB_V1"] = "PAPER"                                         # set by hand after "an entry order may still be filling"
    mid = row()
    br.orders[oid]["status"] = "CANCELLED"
    AG._look.clear(), KC._SEEN.clear()                                # half a minute later
    check("TC-ACCG-0166 set to PAPER by hand while its entry may still be filling: not closed until the broker says it died",
          (mid, row()) == ("still_open", "closed"), mid)
    # KILL found a leg at the broker that the book does not have (Tigris after a lost entry)
    fresh(TSG_V1="LIVE")
    asked, left = [], [1]
    KS._ADAPTERS["TSG_V1"] = lambda: {"closed": 0, "remaining": left[0], "detail": ["N24000CE -65 is still at the broker"]}
    KS._VERIFIERS["TSG_V1"] = lambda: (asked.append(1), left[0])[1]
    r = close_all()
    MODES["TSG_V1"] = "PAPER"
    asked.clear()
    got = [AG.status()["job"]["rows"][0]["state"] for _ in range(20)]
    check("TC-ACCG-0167 a leg only the broker shows: with PAPER set by hand and an empty book the page still says STILL OPEN",
          r["TSG_V1"]["state"] == "still_open" and set(got) == {"still_open"}, (r, got))
    check("TC-ACCG-0167b and twenty looks at the page ask the broker once", len(asked) == 1, len(asked))
    left[0] = 0
    AG._look.clear()
    check("TC-ACCG-0167c once the broker shows nothing it says closed", AG.status()["job"]["rows"][0]["state"] == "closed")
    # what was found closed is not asked again
    reads, real = [], F._legs_for
    F._legs_for = lambda *a: (reads.append(a), real(*a))[1]
    s = AG.status()
    F._legs_for = real
    check("TC-ACCG-0168 a row found closed stays closed, and the page reads nothing more for it",
          s["job"]["rows"][0]["state"] == "closed" and not reads, (s["job"], reads))


def t_page_asks_broker():
    """KILL could not finish, and the trade closed later: "closed" on the page needs a look at the broker, not only an empty book."""
    GTT = "A stop order (GTT) for Z24000CE is still active at the broker, with no position behind it. Delete it in Kite, or it opens a new position when it fires."
    said, asked = {"left": [GTT], "known": True}, []
    real, KC.left = KC.left, lambda sid, once=False: (asked.append((sid, once)), dict(said))[1]
    real_can, KC.can_ask = KC.can_ask, lambda sid: CAN[0]
    CAN, row = [True], lambda: AG.status()["job"]["rows"][0]
    try:
        fresh(IC_V4="LIVE")
        live("IC_V4", "Z24000CE", "SHORT", 100.0, at(hh=11) - 60)
        T.MARKS["Z24000CE"] = (100.0, 0)
        KS._ADAPTERS["IC_V4"], KS._VERIFIERS["IC_V4"] = lambda: {"closed": 0, "remaining": 1}, lambda: 1      # its closing order still waits
        first = close_all()["IC_V4"]
        book("UPDATE trades SET exit_time=1, exit_price=1, state='CLOSED'")
        MODES["IC_V4"] = "PAPER"                                          # the watch saw it flat
        asked.clear()
        got = [row() for _ in range(5)]
        check("TC-ACCG-0269 it closed after KILL had given up waiting, and a stop order is left at the broker: the page says STILL OPEN and names it",
              first["state"] == "still_open" and {(r["state"], r["detail"]) for r in got} == {("still_open", GTT)} and asked == [("IC_V4", True)], (first, got[-1], asked))
        said["left"] = []
        AG._look.clear()
        got = row()
        check("TC-ACCG-0269b once the broker shows nothing any more it says closed", (got["state"], got["detail"]) == ("closed", ""), got)
        asked.clear(), AG._look.clear()
        row()
        check("TC-ACCG-0269c and does not ask again", asked == [], asked)

        def restarted():
            """The app goes down after KILL has closed the strategy, while it looks at the broker, and comes up again."""
            fresh(IC_V4="PAPER")
            row_job("IC_V4", state="closing", detail="")
            AG._S["job"]["state"] = "running"
            AG._save("job")
            AG._reset_for_tests(AG.STATE_PATH)
        restarted()
        said["left"] = [GTT]
        got = row()
        check("TC-ACCG-0270 a restart in the middle: what is left at the broker is named, the page does not call it closed",
              (AG.status()["job"]["state"], got["state"], got["detail"]) == ("interrupted", "still_open", GTT), got)
        restarted()
        said.update(left=[], known=False)
        got = row()
        check("TC-ACCG-0270b the broker cannot be read just now: closed in the app, with \"not checked\"",
              (got["state"], got["detail"], got["unchecked"]) == ("closed", KC.NOT_CHECKED, True), got)
        AG._look.clear()
        said["known"] = True
        got = row()
        check("TC-ACCG-0270c half a minute later it can: the remark goes; the run itself stays \"interrupted\"",
              (got["state"], got["detail"], got["unchecked"], AG.status()["job"]["state"]) == ("closed", "", False, "interrupted"), got)

        fresh(IC_V4="PAPER")                                              # Angel One has no list that says "I could not be read"
        row_job("IC_V4")
        CAN[0], said["known"] = False, False
        first = row()
        saves, real_save, AG._save = [], AG._save, lambda *k: saves.append(k)
        AG._look.clear(), asked.clear()
        again = row()
        AG._save = real_save
        check("TC-ACCG-0271 a broker that cannot say what is left: closed in the app, with \"not checked\", and it is not asked again",
              first["state"] == again["state"] == "closed" and first["detail"] == KC.NOT_CHECKED and first["unchecked"] is True and saves == asked == [],
              (first, again, saves, asked))
        CAN[0] = True

        for held, state in (([1], "closed"), ([], "nothing_open")):       # KILL closed it, and could not check
            fresh(IC_V4="PAPER")
            row_job("IC_V4", state=state, detail=KC.NOT_CHECKED, unchecked=True)
            said.update(left=[], known=False)
            a = row()
            AG._look.clear()
            said["known"] = True
            b = row()
            check(f"TC-ACCG-0272 \"{state}\", but not checked at the broker: the page looks again until it is, then the remark goes",
                  (a["state"], a["detail"], a["unchecked"]) == (state, KC.NOT_CHECKED, True) and (b["state"], b["detail"], b["unchecked"]) == (state, "", False), (a, b))
        row_job("IC_V4", state="closed", detail=KC.NOT_CHECKED, unchecked=True)
        AG._look.clear()
        said["left"] = [GTT]
        got = row()
        check("TC-ACCG-0272b or it finds something: STILL OPEN after all", (got["state"], got["detail"], got["unchecked"]) == ("still_open", GTT, False), got)
    finally:
        KC.left, KC.can_ask = real, real_can
    BROKERS["IC_V4"] = NS(get_orders=lambda: [], get_open_positions=lambda: [])
    fresh_ex = KC.can_ask("IC_V4"), KC.can_ask("ORB_V1")
    KC._ex, ex = (lambda sid: 1 / 0), KC._ex
    fault = KC.can_ask("IC_V4")
    KC._ex = ex
    BROKERS.clear()
    check("TC-ACCG-0271b which brokers can say it: Angel One cannot, Zerodha can, and a fault is not a \"cannot\"", fresh_ex + (fault,) == (False, True, True), (fresh_ex, fault))


def t_dialog_unread():
    """No strategy LIVE, and the book cannot be read: the dialog must not learn "nothing is open" from an empty list."""
    fresh()
    a = AG.close_list()
    real, F._legs_for = F._legs_for, lambda sid, w: (w.append("trades: database is locked"), [])[1]
    b = AG.close_list()
    F._legs_for = lambda sid, w: (_ for _ in ()).throw(sqlite3.OperationalError("disk I/O error"))
    c = AG.close_list()
    F._legs_for = real
    check("TC-ACCG-0176 the close list says whether the open positions could be read, also when it is empty",
          [(x["rows"], x.get("known")) for x in (a, b, c)] == [([], True), ([], False), ([], False)], (a, b, c))


def t_last_look_unread():
    """Every strategy is closed, but the whole book cannot be read once more: the page must not say "everything was closed"."""
    fresh(ORB_V1="LIVE")
    KS._ADAPTERS["ORB_V1"], KS._VERIFIERS["ORB_V1"] = (lambda: 0), (lambda: 0)
    real, again = AG._live_legs, AG._read_book_again
    AG._read_book_again = lambda job: (setattr(AG, "_live_legs", lambda: ([], ["trades: database is locked"])), again(job))[1]
    close_all()
    AG._live_legs, AG._read_book_again = real, again
    job = AG.status()["job"]
    check("TC-ACCG-0209 the last look at the open positions fails: Telegram says it and the job tells the page",
          "could not read its open positions at the end" in last() and job["state"] == "done" and job.get("known") is False, (last(), job))
    AG._reset_for_tests(AG.STATE_PATH)
    job = AG.status()["job"]
    check("TC-ACCG-0209b and the page still says so after a restart", job["state"] == "done" and job.get("known") is False, job)
    fresh(ORB_V1="LIVE")
    close_all()
    check("TC-ACCG-0209c read as usual: known", AG.status()["job"].get("known") is True and "No LIVE position is left open" in last(), AG.status()["job"])


def t_filled_while_looking():
    """The entry's row is written in the instant between KILL's two questions (is the book empty? is an order on its way?)."""
    def begin():
        fresh(BB_V1="LIVE")
        br = Broker()
        br.fill(facade("BB_V1", br).place_buy("R24000CE", 1, 65)[0])

        def count():                                                  # the row appears right after the book was read
            n = SE.open_live_rows("BB_V1")
            if not n:
                live("BB_V1", "R24000CE", "LONG", 100.0, int(T.CLOCK[0].timestamp()))
            return n
        return count
    count = begin()
    KS._ADAPTERS["BB_V1"], KS._VERIFIERS["BB_V1"] = (lambda: {"closed": 1, "remaining": count()}), lambda: SE.open_live_rows("BB_V1")
    k = KS.kill("BB_V1")
    check("TC-ACCG-0169 an entry is booked in the instant after KILL has counted: not called closed, and the leg is named",
          k["ok"] is False and any("Still open: BUY 65 R24000CE" in x for x in k["left"]) and "BUY 65 R24000CE" in last(), (k, PAGES))
    count = begin()
    KS._ADAPTERS["BB_V1"], KS._VERIFIERS["BB_V1"] = (lambda: 0), count
    k = KS.kill("BB_V1")
    check("TC-ACCG-0169b the same in the instant after its flat check", k["ok"] is False and any("Still open: BUY 65 R24000CE" in x for x in k["left"]), k)
    count = begin()
    row = row_job("BB_V1")
    MODES["BB_V1"] = "PAPER"
    real, AG._held = AG._held, lambda sid: count()
    got = row()
    AG._held = real
    check("TC-ACCG-0169c and on the page: not closed", got == "still_open", got)
    # it has just filled, and its strategy takes it over a moment later
    fresh(BB_V1="LIVE")
    br = Broker()
    ex = facade("BB_V1", br)
    oid = ex.place_buy("R24000CE", 1, 65)[0]
    holds, seen = [], []

    def entry_thread():
        ex.get_order_fill(oid)                                        # it sees the fill here,
        time.sleep(0.08)
        live("BB_V1", "R24000CE", "LONG", 100.0, int(T.CLOCK[0].timestamp()))      # and has it in its book and its hands here
        holds.append(1)

    def adapter():
        seen.append(len(holds))
        if holds:
            ex.place_market_sell("R24000CE", 65)
            book("UPDATE trades SET exit_time=?, exit_price=1, state='CLOSED'", int(T.CLOCK[0].timestamp()))
        return len(holds)
    T.MARKS["R24000CE"] = (100.0, 0)
    KS._ADAPTERS["BB_V1"], KS._VERIFIERS["BB_V1"] = adapter, lambda: SE.open_live_rows("BB_V1")
    br.fill(oid)
    threading.Thread(target=entry_thread).start()
    r = close_all()
    check("TC-ACCG-0170 an entry has filled and its strategy is still taking it over: KILL gives it the time, then closes it",
          r["BB_V1"]["state"] == "closed" and seen == [1] and not any(br.net.values()), (r, seen, br.net))


if __name__ == "__main__":
    for fn in (t_not_running, t_not_ready, t_book_decides, t_page_follows_book, t_entry_on_its_way, t_second_position, t_order_path,
               t_others_not_running, t_entry_no_longer_live, t_page_and_broker, t_page_asks_broker, t_dialog_unread, t_last_look_unread,
               t_filled_while_looking):
        print(f"── {fn.__name__}")
        try:
            fn()
        except Exception as e:
            import traceback
            traceback.print_exc()
            T.FAILS.append(f"{fn.__name__} raised {e!r}")
    if T.FAILS:
        print(f"\n{len(T.FAILS)} FAILED: {T.FAILS}")
        sys.exit(1)
    print("\nALL CLOSE EVERYTHING CHECKS PASSED")
