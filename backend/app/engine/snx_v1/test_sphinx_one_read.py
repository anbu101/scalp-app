#!/usr/bin/env python3
# backend/app/engine/snx_v1/test_sphinx_one_read.py — ── ONE_READ_20270101 ── (TD-451, DEF-463) TC-ONEREAD-0001…0024, 0063
#
# Sphinx, Beacon and Ember buy by ONE reading of their settings. The settings are a real file, read by the app's own loader, and chosen readings of it fail as they do
# when the computer has too many files open. Each single reading of a buy fails once, then two, three … in a row: a real order has the user's size, or there is none.
# First the three managers, then Sphinx's engine on the made-up market of test_sphinx_engine.py. What is said, and when: risk/test_unread_settings.py; here it is enough
# that a trade that was left out is handed over (LEFT). Throw-away HOME, no network, no broker, never a real order.
#
#   python3 backend/app/engine/snx_v1/test_sphinx_one_read.py
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

import app.engine.snx_v1.test_sphinx_engine as T                                 # noqa: E402  (it sets the throw-away HOME first)
from app.engine.snx_v1.test_sphinx_engine import ALERTS, CLOCK, D1, LOT, Notif, at, build, check, rows      # noqa: E402
import app.config.strategy_loader as SL                                          # noqa: E402
import app.engine.snx_v1.sphinx_manager as MG                                    # noqa: E402
from app.engine.bb_v3.beacon_manager import BeaconManager                        # noqa: E402
from app.engine.emc.ember_manager import EmberManager                            # noqa: E402
from app.execution import broker_truth as BT, instance_guard as IG               # noqa: E402

assert str(SL.STRATEGY_DIR).startswith(str(T.TMP)), SL.STRATEGY_DIR              # (never the real settings: DEF-113)


class Unread:
    """Which readings of a settings file fail? bad(n) is asked at each one, n counts from 1 since again()."""

    def __init__(self):
        self.again()

    def again(self, bad=lambda n: False):
        self.n, self.bad = 0, bad


UNREAD = Unread()
LEFT = []                                                                        # what was handed over to be said: (strategy, contract, the mode known last)
MG.left_out = lambda sid, what="", was=None, daily=False: LEFT.append((sid, what, was))


class File(type(Path())):
    def open(self, *a, **k):
        UNREAD.n += 1
        if UNREAD.bad(UNREAD.n):
            raise OSError(24, "Too many open files", str(self))
        return super().open(*a, **k)


SL._get_strategy_path = lambda sid: File(SL.STRATEGY_DIR / f"{sid}.json")


def settings(sid, **cfg):
    """What the user has saved: everything else as it is built in."""
    (SL.STRATEGY_DIR / f"{sid}.json").write_text(json.dumps({**SL.DEFAULT_STRATEGY_CONFIGS[sid], **cfg}))


class Exec:
    """Zerodha: every order fills at once, at price(symbol)."""

    def __init__(self, sid, price=lambda sym: 100.0):
        self.sid, self.price, self.sent, self.orders, self.held = sid, price, [], {}, {}

    def _place(self, side, symbol, qty):
        oid = f"{self.sid}{len(self.orders) + 1}"
        self.sent.append((side, symbol, qty))
        self.held[symbol] = self.held.get(symbol, 0) + (qty if side == "BUY" else -qty)
        self.orders[oid] = {"order_id": oid, "tradingsymbol": symbol, "transaction_type": side, "quantity": qty, "filled_quantity": qty, "average_price": self.price(symbol), "status": "COMPLETE",
                            "product": "NRML", "tag": IG.take_tag_hint()}
        BT.note_order_owner(oid, self.sid, side == "BUY")
        return oid

    def place_buy(self, symbol, token, qty, **k):
        return self._place("BUY", symbol, qty), 0.0, qty

    def place_market_sell(self, symbol, qty):
        return self._place("SELL", symbol, qty)

    def get_orders(self):
        return [dict(o) for o in self.orders.values()]

    def get_order_fill(self, oid):
        o = self.orders[oid]
        return {"status": "COMPLETE", "avg_price": o["average_price"], "filled_qty": o["quantity"], "pending_qty": 0, "found": True, "status_message": ""}

    def cancel_order(self, oid, symbol=None):
        pass

    def get_open_positions_or_none(self):
        return [{"tradingsymbol": s, "product": "NRML", "quantity": n, "average_price": 100.0} for s, n in self.held.items() if n]


# strategy -> (its manager, what the user has set, units a lot, the units of his buy, an option, one of its trades)
WHO = {"SNX_V1": (MG.SphinxManager, dict(lots=1), 25, 25, "SENSEX2710785000CE", "morning"),
       "BB_V3": (BeaconManager, dict(lots=1), 30, 30, "BANKNIFTY27JAN52000CE", "call"),
       "EMC_V1": (EmberManager, dict(lots=3, dte_lot_mult={"1": 2}), 65, 390, "NIFTY2710526000CE", "pause")}      # (3 lots, times 2 on this day)


def manager(sid, mode="LIVE", **cfg):
    T.wipe()
    LEFT.clear()
    settings(sid, **{**WHO[sid][1], "trade_execution_mode": mode, **cfg})
    UNREAD.again()
    m = WHO[sid][0](Exec(sid), notifier=Notif(), clock=CLOCK, sleep=lambda s: setattr(CLOCK, "t", CLOCK.t + s))
    m.left = 1
    m.new_day()
    return m


def buy(m, n=0, **k):
    _, _, lot, _, sym, leg = WHO[m.SID]
    return m.open_trade(symbol=sym, token=1, side="CE", leg=leg, ltp=100.0, sig_ts=int(CLOCK.t) - 60 - n, stop_frac=.12, lot=lot, **k)


def phone(m):
    return [p["message"] for f, p in m.notifier.sent if f == "notify_critical"]


def managers():
    CLOCK.t = at(D1, "10:00", 5)
    for sid, (_, _, lot, units, sym, leg) in WHO.items():
        name = WHO[sid][0].NAME
        m = manager(sid)
        m.mode()
        UNREAD.again()
        got = buy(m), m.executor.sent, UNREAD.n
        check("TC-ONEREAD-0001", f"{name}, LIVE: a buy of {units} units as set, and the file is read once for it", got == (100.0, [("BUY", sym, units)], 1) and [r["trade_mode"] for r in rows()] == ["LIVE"], got)
        # each reading of a buy fails, and so many after it
        wrong, late, lost = [], set(), 0
        for first in range(1, 7):
            for many in range(1, 8):
                m = manager(sid)
                t0 = CLOCK.t
                UNREAD.again(lambda n: first <= n < first + many)
                px = buy(m)
                sent, paper, asked = m.executor.sent, [r for r in rows() if r["trade_mode"] != "LIVE"], CLOCK.t - t0
                if sent:
                    late.add(asked)
                    ok = sent == [("BUY", sym, units)] and px == 100.0 and not paper and not LEFT
                else:
                    lost += 1
                    ok = px is None and not rows() and [x[:2] for x in LEFT] == [(sid, sym)] and asked == 3 and many >= 4
                if not ok or ALERTS or phone(m):
                    wrong.append((first, many, sent, paper, list(LEFT), ALERTS, asked))
        check("TC-ONEREAD-0002", f"{name}, LIVE: whichever reading fails, and up to seven in a row: a real order of {units} units or none. Never the built-in size, never a paper trade",
              not wrong, wrong[:3])
        check("TC-ONEREAD-0003", f"{name}, LIVE: a file that can be read again within three seconds costs no trade; only a longer fault does", late == {0, 1, 2, 3} and lost == 4, (late, lost))
        m = manager(sid)
        m.mode()
        UNREAD.again(lambda n: True)
        got = [buy(m, n) for n in range(5)]
        check("TC-ONEREAD-0004", f"{name}, LIVE: five signals while the file cannot be read: nothing is bought, and each is handed over to be said", got == [None] * 5 and not m.executor.sent and not rows() and LEFT == [(sid, sym, "LIVE")] * 5, (got, LEFT))
        UNREAD.again()
        px = buy(m, 9)
        check("TC-ONEREAD-0005", f"{name}: it can be read again: the next signal is bought", px == 100.0 and m.executor.sent == [("BUY", sym, units)] and len(LEFT) == 5, (px, m.executor.sent, LEFT))
        # PAPER and OFF
        bad = []
        for first in range(1, 5):
            for many in (1, 3, 4, 9):
                m = manager(sid, "PAPER")
                m.mode()
                UNREAD.again(lambda n: first <= n < first + many)
                buy(m)
                ok = [(r["trade_mode"], r["qty"]) for r in rows()] == [("PAPER", units)] and not LEFT if first > 1 or many < 4 else not rows() and LEFT == [(sid, sym, "PAPER")]
                bad += [] if ok and not m.executor.sent and not phone(m) else [(first, many, rows(), LEFT, phone(m))]
        check("TC-ONEREAD-0006", f"{name}, PAPER: a paper trade of the user's size, or none and it is handed over to be said", not bad, bad[:2])
        bad = []
        for first in range(1, 5):
            for many in (1, 3, 4, 9):
                m = manager(sid, "OFF")
                m.mode()
                UNREAD.again(lambda n: first <= n < first + many)
                buy(m)
                bad += [] if not (rows() or m.executor.sent or ALERTS or phone(m)) and {x[2] for x in LEFT} <= {"OFF"} else [(first, many, rows(), ALERTS, LEFT)]
        check("TC-ONEREAD-0007", f"{name}, OFF: nothing is bought, whichever reading fails, and it is known that it is OFF", not bad, bad[:2])
        m = manager(sid, "PAPER_LIVE")
        buy(m)
        check("TC-ONEREAD-0008", f"{name}, set to Paper and Live: a real order of the user's size", m.executor.sent == [("BUY", sym, units)], m.executor.sent)
        # the app has just started, and never read them
        m = manager(sid)
        UNREAD.again(lambda n: True)
        buy(m)
        check("TC-ONEREAD-0009", f"{name}: after a start the file could never be read, so nobody knows the mode: no trade, and it is handed over as not known", not rows() and not m.executor.sent and LEFT == [(sid, sym, None)], (rows(), LEFT))
        for what in ("[]", "{\"lots\": 1, ", "null"):
            m = manager(sid)
            m.mode()
            (SL.STRATEGY_DIR / f"{sid}.json").write_text(what)
            px, kept = buy(m), (SL.STRATEGY_DIR / f"{sid}.json").read_text()
            check("TC-ONEREAD-0010", f"{name}: the file holds no settings any more ({what!r}): nothing is bought, it is handed over to be said, and the file is left alone",
                  px is None and not m.executor.sent and not rows() and len(LEFT) == 1 and kept == what, (px, rows(), LEFT, kept))
        # switched in Settings while the buy waits for the file
        for mode, want in (("PAPER", ("PAPER", [])), ("OFF", (None, [])), ("LIVE", ("LIVE", [("BUY", sym, 2 * lot * (2 if sid == "EMC_V1" else 1))]))):
            m = manager(sid)
            m.mode()
            real = m.sleep
            m.sleep = lambda s: (settings(sid, **{**WHO[sid][1], "lots": 2, "trade_execution_mode": mode}), real(s))
            UNREAD.again(lambda n: n == 1)
            buy(m)
            check("TC-ONEREAD-0011", f"{name}: saved as {mode} with 2 lots while the buy waited a second for the file: the new settings count",
                  (rows()[0]["trade_mode"] if rows() else None, m.executor.sent) == want, (rows(), m.executor.sent))
        m = manager(sid, **{f"{leg}_on": False})
        check("TC-ONEREAD-0012", f"{name}: this kind of trade is switched off in the reading the buy goes by: not bought", buy(m, switch=f"{leg}_on") is None and not m.executor.sent and not rows(), rows())
        check("TC-ONEREAD-0012", f"{name}: …switched on: bought", buy(manager(sid), switch=f"{leg}_on") == 100.0, rows())


def other_things():
    CLOCK.t = at(D1, "10:30", 5)
    m = manager("EMC_V1", dte_lot_mult={"1": 0})
    check("TC-ONEREAD-0013", "Ember on a day without trades (DTE × lots 0): open_trade itself buys nothing", buy(m) is None and not m.executor.sent and not rows(), (m.executor.sent, rows()))
    for sid in WHO:
        name = WHO[sid][0].NAME
        for mode in ("LIVE", "PAPER", "OFF"):
            m = manager(sid, mode)
            first, lots = m.mode(), m.qty(25)[0]
            UNREAD.again(lambda n: True)
            check("TC-ONEREAD-0014", f"{name}, {mode}: while the file cannot be read, the mode stays what it was", (first, m.mode()) == (mode, mode) and lots == WHO[sid][3] // WHO[sid][2], (first, m.mode(), lots))
        # KILL waits for an order without an end: no new real buy, whatever a failed reading says
        m = manager(sid)
        m.kill_pressed()
        UNREAD.again(lambda n: n <= 4)
        over = [m._kill_is_over() for _ in range(4)]
        check("TC-ONEREAD-0015", f"{name}: KILL is not finished, and the file cannot be read for some seconds: the KILL is not forgotten, no new real buy",
              over == [False] * 4 and m.killed is not None and m._note_file("kill").exists() and buy(m) is None and not m.executor.sent, (over, m.killed, m.executor.sent))
        m.killed = 0.0                                                           # (the app was started again)
        check("TC-ONEREAD-0015", f"{name}: …flat after a restart and the file can be read: the KILL is over, the mode goes to PAPER", m._kill_is_over() and m.killed is None, m.killed)
        hidden = [a for a in vars(m) if callable(getattr(type(m), a, None))]
        check("TC-ONEREAD-0063", f"{name}: nothing the manager keeps has the name of one of its own functions (\"_dark\" once did: an exit that waits for another strategy's book then never came)", not hidden, hidden)
    m = manager("SNX_V1")
    m.mode()
    sym = WHO["SNX_V1"][4]
    BT.LEDGER.register("EMC_V1", lambda: {sym: 25})
    try:
        UNREAD.again(lambda n: True)
        check("TC-ONEREAD-0016", "Sphinx, LIVE: another strategy holds the option, and the file cannot be read while the strike is chosen: still not taken", m.alone(sym) is False, m.alone(sym))
    finally:
        BT.LEDGER.unregister("EMC_V1") if hasattr(BT.LEDGER, "unregister") else BT.LEDGER.register("EMC_V1", lambda: {})


# ───────────────────────────── Sphinx's engine: the minute 09:17 of D1, a morning breakout ─────────────────────────────
DECIDED = at(D1, "09:18", 3)                                                     # when that minute is decided


def day(bad=None, since="09:12", until=None, mode="LIVE", **cfg):
    """The app runs on D1 over the morning breakout of 09:17. bad(n, t) = does this reading fail? n counts from the second that decides. -> manager, engine, readings in that second"""
    T.wipe()
    LEFT.clear()
    settings("SNX_V1", **{"lots": 1, "trade_execution_mode": mode, **cfg})
    UNREAD.again()
    kite = T.FakeKite()
    m, eng, _ = build(D1, kite, executor=Exec("SNX_V1", lambda sym: kite.price(sym, CLOCK())[0]))
    m.cfg_fn = None                                                              # (the real file, not the harness's dict)
    n = [0, 0]

    def asked(_):
        n[0] += CLOCK.t >= DECIDED and n[1] == 0
        return bool(bad and bad(n[0], CLOCK.t))
    UNREAD.bad = asked
    CLOCK.t = at(D1, since)
    while CLOCK.t < (until or DECIDED + 40):
        eng.tick(CLOCK.t)
        n[1] += n[0] > 0
        CLOCK.t += 1
    return m, eng, n[0]


def engine():
    want = [("BUY", T.M.sym("S", D1, *T.strike_of(D1, 2, "morning", 0)[:1], 0), LOT["S"])]
    m, eng, n = day()
    check("TC-ONEREAD-0017", f"Sphinx's engine, LIVE with 1 lot: the morning breakout of 09:17 is bought with {LOT['S']} units ({n} readings in the second that decides)", m.executor.sent == want and n >= 3, (m.executor.sent, want, n))
    wrong = []
    for k in range(1, n + 2):
        for many in (1, 2, 30):
            m, eng, _ = day(lambda i, t: k <= i < k + many if i else False)
            if m.executor.sent not in ([], want) or [r for r in rows() if r["trade_mode"] != "LIVE"] or (not m.executor.sent and (many < 30 or len(LEFT) != 1)) or ALERTS:
                wrong.append((k, many, m.executor.sent, rows(), LEFT, ALERTS[:3]))
    check("TC-ONEREAD-0018", "…whichever reading of that second fails: bought with the user's size, or (the file stays away) not at all, and handed over to be said", not wrong, wrong[:3])
    wrong = []
    for k in range(1, n + 2):
        m, eng, _ = day(lambda i, t: i == k, morning_on=False)
        wrong += [(k, m.executor.sent, rows(), eng.live.signals)] if m.executor.sent or rows() or eng.live.signals else []
    check("TC-ONEREAD-0019", "the morning breakout is switched off in Settings: no signal of it and no buy, whichever reading fails (the built-in settings have it on)", not wrong, wrong[:3])
    m, eng, _ = day(lambda i, t: t < at(D1, "09:30"), until=at(D1, "09:30", 30), morning_on=False)
    check("TC-ONEREAD-0020", "the app starts with a file that cannot be read before 09:30: nothing is bought; then the engine has the user's switches", not m.executor.sent and not rows() and not eng.live.legs["morning"]["on"]
          and eng.live.legs["break"]["on"], (m.executor.sent, eng.live.legs))
    buying, real = [False], MG.SphinxManager.open_trade

    def only_then(self, **k):
        buying[0] = True
        try:
            return real(self, **k)
        finally:
            buying[0] = False
    MG.SphinxManager.open_trade = only_then
    try:
        off = day(lambda i, t: not buying[0], morning_on=False)[0]
        got = off.executor.sent, rows()
        on = day(lambda i, t: not buying[0])[0]
        check("TC-ONEREAD-0021", "the file can be read for the first time by the buy itself: a trade that is switched off is not bought, one that is on is, with the user's size",
              got == ([], []) and on.executor.sent == want, (got, on.executor.sent))
    finally:
        MG.SphinxManager.open_trade = real
    wrong = []
    for k in range(0, n + 2):
        m, eng, _ = day(lambda i, t: i == k if k else t >= DECIDED - 60, mode="OFF")
        wrong += [(k, rows(), ALERTS, phone(m))] if m.executor.sent or rows() or ALERTS or LEFT or phone(m) else []
    check("TC-ONEREAD-0022", "Sphinx is OFF: it stays OFF, no paper trade and no message, whichever reading fails and when they all do", not wrong, wrong[:3])
    # what is open is sold as before
    m, eng, _ = day(lambda i, t: t > DECIDED + 20, until=at(D1, "15:02"))
    got = [(s, q) for s, _, q in m.executor.sent][:2]
    check("TC-ONEREAD-0023", "bought, then the file cannot be read for the rest of the day: the trade is still sold by its own rules", got == [("BUY", LOT["S"]), ("SELL", LOT["S"])] and m.pos is None
          and rows()[0]["exit_reason"] in ("SL", "TP", "TIME"), (m.executor.sent, rows()))
    check("TC-ONEREAD-0024", "…and its later signals of the day are not bought, and handed over to be said", len(m.executor.sent) == 2 and len(LEFT) >= 1 and {x[2] for x in LEFT} == {"LIVE"}, (m.executor.sent, LEFT))


def main():
    print("One reading of the settings for a buy: the three managers")
    managers()
    other_things()
    print("Sphinx's engine")
    engine()
    print("FAILED: " + ", ".join(T.FAILS) if T.FAILS else "ALL PASSED")
    return 1 if T.FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
