#!/usr/bin/env python3
# backend/app/engine/bb_v3/test_beacon_orders.py — ── BB3_LIVE_20261229 ── (TD-409) TC-BB3-0129…0150, 0159…0165
#
# BB_V3 "Beacon" with real orders: the real BeaconEngine and BeaconManager (Sphinx's order code) on the made-up BankNifty market of
# test_beacon_engine.py, with a stand-in for the broker at a simulated clock. A whole stretch of days against PAPER; restarts in a call, a
# put and a weekend call; buys that fill late, in part or never; sales that are refused, filled in part or not confirmed; KILL; the mode set to
# PAPER with a real trade open; the limit of a real buy. What must hold in the end is what the ACCOUNT holds.
# Throw-away HOME and paper book; no network; no broker.
#
#   python3 backend/app/engine/bb_v3/test_beacon_orders.py
import shutil
import sys
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

import app.engine.bb_v3.test_beacon_engine as T                                  # noqa: E402  (its market, clock, paper book, throw-away HOME)
from app.engine.bb_v3.test_beacon_engine import ALERTS, BOOK, CLOCK, DAYS, EN, FLAT, KEY_OF, MG, SYM, TOK, FakeKite, at, build, check, date_of, instruments, minute, mm, rows, run, trading  # noqa: E402
from app.execution import broker_truth as BT, instance_guard as IG, order_notes as ON      # noqa: E402

BT.DB_FALLBACK = False                                     # other strategies' lots: none here
IST = 5 * 3600 + 30 * 60
L = dict(FLAT, trade_execution_mode="LIVE")
NOTES = [MG.BeaconManager._note_file(w) for w in ("buy", "sale", "kill")]
LOT, QTY = 30, 300


def wipe():
    for f in NOTES:
        f.unlink(missing_ok=True)
    BT.reset_app_orders()
    ON._reset_for_tests()
    T.wipe()


class FakeExec:
    """how = what the next orders do, in turn: fill, part (a third, the rest is cancelled), half (a third, its rest cannot be cancelled), dead,
    never (stays open, cannot be cancelled), refuse, unclear (no answer, but it arrived), gone (no answer and it never arrived)."""

    def __init__(self, kite, how=()):
        self.kite, self.how, self.orders, self.held, self.blind = kite, list(how), {}, {}, False
        self.sent, self.limits, self.offer, self.closed = [], [], None, False

    def _place(self, side, symbol, qty, limit=None):
        tag, how = IG.take_tag_hint(), self.how.pop(0) if self.how else "fill"
        assert tag and IG.followed(tag), "a real order goes out under its own tag, once"
        if self.closed or how == "refuse":
            raise RuntimeError("INVALID_QTY refused by the test")
        if how == "gone":
            raise TimeoutError("read timed out")
        n = {"fill": qty, "unclear": qty, "part": qty // 90 * 30, "half": qty // 90 * 30, "dead": 0, "never": 0}[how]
        oid = f"T{len(self.orders) + 1}"
        px = self.price(symbol)
        self.sent.append((side, symbol, qty, how))
        self.limits.append(limit)
        self.held[symbol] = self.held.get(symbol, 0) + (n if side == "BUY" else -n)
        self.orders[oid] = {"status": "COMPLETE" if n == qty else "OPEN", "avg_price": px if n else 0.0, "filled_qty": n, "pending_qty": qty - n, "found": True, "status_message": "",
                            "how": how, "order_id": oid, "tradingsymbol": symbol, "transaction_type": side, "tag": tag, "quantity": qty, "at": CLOCK()}
        if how == "unclear":
            raise TimeoutError("read timed out")
        BT.note_order_owner(oid, "BB_V3", side == "BUY")
        return oid

    def price(self, symbol):
        return (self.kite.old.get(symbol) or (self.kite.price(symbol, int(CLOCK())),))[0] or 100.0

    def fills(self, oid, px=None):
        """The rest of an order fills now."""
        o = self.orders[oid]
        n = o["quantity"] - o["filled_qty"]
        px = px or self.price(o["tradingsymbol"])
        o["avg_price"] = (o["avg_price"] * o["filled_qty"] + px * n) / o["quantity"]
        o.update(filled_qty=o["quantity"], pending_qty=0, status="COMPLETE")
        self.held[o["tradingsymbol"]] = self.held.get(o["tradingsymbol"], 0) + (n if o["transaction_type"] == "BUY" else -n)

    def fresh_buy_entry_limit(self, symbol):
        return None if self.offer is None else (round(self.offer * 1.02, 2), self.offer, "ask")

    def place_buy(self, symbol, token, qty, price=None):
        assert TOK[symbol] == token and symbol.startswith("BANKNIFTY") and qty > 0 and qty % LOT == 0
        return self._place("BUY", symbol, qty, price), 0.0, qty

    def place_market_sell(self, symbol, qty):
        assert self.held.get(symbol, 0) >= qty > 0, f"sells {qty} of {self.held.get(symbol, 0)}"
        return self._place("SELL", symbol, qty)

    def get_orders(self):
        return [] if self.blind else [{**o, "filled_quantity": o["filled_qty"], "average_price": o["avg_price"], "order_timestamp": datetime(1970, 1, 1) + timedelta(seconds=int(o["at"]) + IST)}
                                      for o in self.orders.values()]

    def get_order_fill(self, oid):
        return {"found": False, "status": None, "filled_qty": 0, "avg_price": 0.0} if self.blind or oid not in self.orders else dict(self.orders[oid])

    def cancel_order(self, oid, symbol=None):
        o = self.orders[oid]
        if o["how"] not in ("never", "half") and o["status"] == "OPEN":
            o["status"] = "CANCELLED"

    def get_open_positions_or_none(self):
        return None if self.blind else [{"tradingsymbol": s, "quantity": q, "average_price": 100.0} for s, q in self.held.items() if q]

    def left(self):
        return {s: q for s, q in self.held.items() if q}


def live(cfg=L, kite=None, ex=None, how=()):
    """The app (re)starts on this account."""
    kite = kite or (ex.kite if ex else FakeKite(CLOCK))
    ex = ex or FakeExec(kite, how)
    mgr, eng, _ = build(cfg, kite=kite)
    mgr.attach_executor(ex)
    mgr.sleep = lambda x: setattr(CLOCK, "t", CLOCK.t + x)
    return mgr, eng, kite, ex


def ticks(eng, until):
    while CLOCK.t < until:
        eng.tick(CLOCK.t)
        CLOCK.t += 1


def next_day(ex):
    """Zerodha's list has the orders of the day only."""
    ex.orders.clear()
    BT.reset_app_orders()


codes = lambda: [a[0] for a in ALERTS]                                           # noqa: E731
pair = lambda rs: [(r["candle_ts"], r["trade_class"], r["symbol"], r["entry_time"], r["exit_time"], r["exit_reason"], r["entry_price"], r["exit_price"]) for r in rs]      # noqa: E731


def main():
    A = DAYS[16]
    print("BB_V3 Beacon with real orders")

    # ── whole days: LIVE is PAPER with orders ──
    loose = dict(call_stop_pct=0.0, put_stop_pct=0.0, weekend_up=0.0, weekend_quiet=5.0, weekend_cap=2000.0, put_slow_arm_pct=5.0, put_gap_filter=False, guard_on=False)
    got = {}
    for name, cfg in (("no stops, a weekend call every break", dict(L, **loose)), ("the study's settings", L)):
        res = []
        for mode in ("PAPER", "LIVE"):
            wipe()
            mgr, eng, kite, ex = live(dict(cfg, trade_execution_mode=mode))
            CLOCK.t = at(A, "09:00")
            for i in range(DAYS.index(A), len(DAYS)):
                run(eng, DAYS[i], DAYS[i])
                next_day(ex) if not ex.left() else ex.orders.clear()
            res.append((rows(), list(ALERTS), ex))
        (rp, _, xp), (rl, al, xl) = res
        got[name] = rp
        buys, sells = ([o for o in xl.sent if o[0] == s] for s in ("BUY", "SELL"))
        check("TC-BB3-0129", f"{name}: LIVE takes the same {len(rl)} trades as PAPER at the same minutes, one order of 300 units to buy and one to sell each; the account ends empty; nothing to say; PAPER sends no order",
              pair(rl) == pair(rp) and len(rl) >= 5 and {r["trade_mode"] for r in rl} == {"LIVE"} and len(buys) == len(sells) == len(rl) and {o[2] for o in xl.sent} == {QTY} and not xl.left() and al == [] and xp.sent == [],
              (len(rp), len(rl), [x for x in zip(pair(rp), pair(rl)) if x[0] != x[1]][:2], xl.sent, xl.left(), al[:4]))
    trades = got["the study's settings"]
    allt = got["no stops, a weekend call every break"]

    # ── a restart in each kind of trade ──
    print("a restart with a real trade open")
    for leg, src, cfg in (("call", allt, dict(L, **loose)), ("put", allt, dict(L, **loose)), ("weekend", allt, dict(L, **loose))):
        t = next((r for r in src if r["trade_class"] == leg and (leg == "weekend" or r["exit_time"] - r["entry_time"] >= 300)), None)
        if t is None:
            check("TC-BB3-0130", f"a {leg} long enough to restart in", False)
            continue
        wipe()
        mgr, eng, kite, ex = live(cfg)
        CLOCK.t = at(date_of(t["entry_time"]), "09:05")
        ticks(eng, t["entry_time"] + 120)
        n0, held0 = len(rows()), ex.left()
        CLOCK.t += 40
        mgr, eng, kite, ex = live(cfg, ex=ex)
        if leg == "weekend":
            ticks(eng, at(date_of(t["entry_time"]), "15:46"))
            still = ex.left()
            next_day(ex)
            mgr, eng, kite, ex = live(cfg, ex=ex)              # (and once more over the break)
            CLOCK.t = at(date_of(t["exit_time"]), "09:05")
            ticks(eng, at(date_of(t["exit_time"]), "09:20"))
            still = still == ex.left() == {t["symbol"]: QTY}
        else:
            still = True
        ticks(eng, t["exit_time"] + 5)
        r = next(x for x in rows() if x["symbol"] == t["symbol"] and x["candle_ts"] == t["candle_ts"])
        check("TC-BB3-0130", f"a restart in a {leg}: it is taken up again, not bought twice, and sold once when PAPER sells it",
              held0 == {t["symbol"]: QTY} and still and len([o for o in ex.sent if o[1] == t["symbol"]]) == 2 and not ex.left() and abs(r["exit_time"] - t["exit_time"]) <= 2
              and r["exit_reason"] == t["exit_reason"] and codes() == [], (n0, held0, still, ex.sent, r, t, ALERTS))

    # ── positions of an earlier session ──
    print("a real option of an earlier session")
    fri = next(x for x in DAYS if x.weekday() == 4 and x >= A)
    mon = DAYS[DAYS.index(fri) + 1]
    exp = T.BY_DATE[fri]["expiry"]
    ce = next(s for (e, K, side), s in SYM.items() if side == "CE" and e == exp)
    pe = next(s for (e, K, side), s in SYM.items() if side == "PE" and e == exp)

    def row(leg, s, d=fri, mode="LIVE", pid="old", qty=QTY, t="15:20"):
        BOOK.execute("INSERT INTO paper_trades (paper_trade_id, strategy_name, trade_mode, symbol, token, side, entry_price, qty, lots, sl_price, candle_ts, entry_time, state, trade_class, group_id)"
                     " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (pid, "BB_V3", mode, s, TOK[s], s[-2:], 100.0, qty, qty // LOT, 0.0 if leg == "weekend" else 90.0, at(d, t), at(d, t, 64), "OPEN", leg, "BB3"))
    for leg, s, sold_at, why in (("weekend", ce, "09:20", "WEEKEND"), ("put", pe, "09:16", "EOD"), ("call", ce, "09:16", "EOD")):
        for ready in (True, False):
            wipe()
            row(leg, s)
            mgr, eng, kite, ex = live(dict(L, weekend_on=False))
            kite.old, ex.held = {s: (80.0, 5, 79.0)}, {s: QTY}
            if not ready:
                eng.feed.index_sessions = lambda day: {}
            CLOCK.t = at(mon, "09:05")
            ticks(eng, at(mon, sold_at))
            before = ex.left()
            ticks(eng, at(mon, sold_at, 4))
            r = rows()[0]
            check("TC-BB3-0131", f"Friday's {leg} on Monday{'' if ready else ', a day that is refused'}: not sold in the first minute, not by its stop, but at {sold_at}",
                  before == {s: QTY} and not ex.left() and r["exit_reason"] == why and 0 <= r["exit_time"] - at(mon, sold_at) <= 3 and "STALE_ROW" not in codes(), (before, r, ALERTS))
    wipe()
    row("weekend", ce)
    mgr, eng, kite, ex = live()
    kite.old, ex.held, ex.closed = {ce: (80.0, 5, 79.0)}, {ce: QTY}, True
    CLOCK.t = at(mon, "09:05")
    ticks(eng, at(mon, "09:40"))
    mid = (mgr.pos is not None, rows()[0]["exit_price"])
    ex.closed = False
    ticks(eng, at(mon, "09:43"))
    check("TC-BB3-0132", "the 09:20 sale is refused for twenty minutes: the option stays the open trade, it is said loudly, nothing else is bought, and it is sold as soon as it goes through",
          mid == (True, None) and mgr.pos is None and not ex.left() and rows()[0]["exit_reason"] == "WEEKEND" and any(a[0] in ("SNX_EXIT_STUCK", "EXIT_FAIL") or "STUCK" in a[0] for a in ALERTS)
          and [o[0] for o in ex.sent] == ["SELL"], (mid, rows(), ex.sent, ALERTS[:5]))
    wipe()
    row("weekend", ce)
    mgr, eng, kite, ex = live()
    eng.feed.chain = lambda today: (None, {}) if False else (instruments()["expiry"].max(), {})
    kite.old = {}
    kite.price = lambda sym, t: None                       # its contract is gone: no price, no position, no order
    CLOCK.t = at(mon, "09:05")
    ticks(eng, at(mon, "09:26"))
    check("TC-BB3-0133", "the app was closed over the contract's end: Zerodha holds nothing of it any more, so the row is closed as closed there and no order is sent",
          mgr.pos is None and ex.sent == [] and rows()[0]["exit_price"] is not None and "BROKER_FLAT" in codes(), (rows(), ex.sent, ALERTS[:5]))

    # ── buys that do not end well ──
    print("a real buy that does not simply fill")
    c = next(r for r in trades if r["trade_class"] in ("call", "put") and r["exit_time"] - r["entry_time"] >= 600)
    d = date_of(c["entry_time"])
    cs = c["symbol"]

    def start(*how, cfg=L, to=30, t=c):
        wipe()
        out = live(cfg, how=how)
        CLOCK.t = at(date_of(t["entry_time"]), "09:05")
        ticks(out[1], t["entry_time"] + to)
        return out
    mgr, eng, kite, ex = start("part")
    p = mgr.pos
    ticks(eng, c["exit_time"] + 5)
    r = rows()[0]
    check("TC-BB3-0134", "a buy that fills a third: the rest is cancelled, the third is the trade, with its stop, and its sale has its size",
          p is not None and p.qty == 90 and p.lots == 3 and abs(p.sl - eng.gm._levels({"stop": .15 if p.side == "CE" else .10, "target": None}, p.entry_px)[0]) < 1e-6 and ex.sent[1][:3] == ("SELL", cs, 90)
          and r["qty"] == 90 and r["exit_time"] == c["exit_time"] and not ex.left() and "SNX_PART_FILL" in codes(), (p and p.__dict__, r, c, ex.sent, ALERTS))
    mgr, eng, kite, ex = start("never", to=60)
    a, un = (mgr.pos, mgr.late is not None, eng.live.hold), mgr.unsettled()
    kite.old = {cs: (200.0, 5, 199.0)}
    ex.fills("T1", 200.0)
    ticks(eng, c["entry_time"] + 120)
    p, h = mgr.pos, dict(eng.live.hold or {})
    kite.old = {cs: (150.0, 5, 149.0)}
    ticks(eng, CLOCK.t + 5)
    r = rows()[0]
    check("TC-BB3-0135", "a buy nobody can confirm and that fills a minute later: no trade is made up, the panel can say that it is open; then it is the trade, with the stop of its real price, and that stop sells it",
          a == (None, True, None) and un and p is not None and p.qty == QTY and p.entry_px == 200.0 and h.get("stop") == p.sl and h["entry"] == 200.0 and r["exit_reason"] == "SL" and not ex.left() and mgr.late is None,
          (a, un, p and p.__dict__, h, r, ex.sent, ALERTS))
    w = next(r for r in allt if r["trade_class"] == "put" and r["exit_time"] - r["entry_time"] >= 300)      # (a put: only its slow exit arms)
    mgr, eng, kite, ex = start("half", cfg=dict(L, **loose), to=60, t=w)
    p = mgr.pos
    one = p and (p.qty, p.entry_px)
    eng.live.hold["armed"] = True
    kite.old = {w["symbol"]: (one[1] * 1.3, 5, one[1] * 1.3)}
    ex.fills("T1", one[1] * 1.3)
    ticks(eng, w["entry_time"] + 130)
    p, h = mgr.pos, dict(eng.live.hold or {})
    check("TC-BB3-0136", "a buy whose rest fills later: it joins the trade (units, average price, the stop from it, the stored row); a put's slow exit that was armed stays armed; still one trade",
          one and one[0] == 90 and p.qty == QTY and abs(p.entry_px - round(one[1] * (90 + 210 * 1.3) / 300, 2)) < .02 and h["armed"] is True and h["stop"] == p.sl and len(rows()) == 1 and rows()[0]["qty"] == QTY
          and mgr.day_stats["entries"] == 1, (one, p.__dict__, h, rows()))
    mgr, eng, kite, ex = start("dead", to=90)
    check("TC-BB3-0137", "a buy that does not fill in 20 seconds is cancelled: no trade, said, and the day goes on", mgr.pos is None and mgr.late is None and rows() == [] and ex.orders["T1"]["status"] == "CANCELLED"
          and "BUY_DEAD" in codes() and eng.live.hold is None, (rows(), ALERTS))
    mgr, eng, kite, ex = start("gone", to=60)
    s1 = (mgr.pos, mgr.late is not None)
    mgr, eng, kite, ex = live(ex=ex)                       # a restart while nobody knows
    ticks(eng, CLOCK.t + 420)
    check("TC-BB3-0138", "an order without an answer that never arrived, and a restart meanwhile: nothing is bought twice, and after some minutes it is said that nothing was bought",
          s1 == (None, True) and mgr.late is None and mgr.pos is None and len(ex.sent) == 0 and "SNX_ORDER_SETTLED" in codes(), (s1, ex.sent, ALERTS))

    # ── sales ──
    print("a real sale that does not simply fill")
    mgr, eng, kite, ex = start("fill", "part", "never")
    kite.old = {cs: (50.0, 5, 49.0)}
    ticks(eng, CLOCK.t + 40)
    mid = (mgr.pos is not None, ex.left().get(cs), rows()[0]["exit_price"])
    kite.old = {cs: (500.0, 5, 499.0)}                     # the price recovers: it still has to go
    ticks(eng, CLOCK.t + 90)
    n = len(ex.sent)
    ticks(eng, CLOCK.t + 60)
    n2 = len(ex.sent)
    ex.fills(f"T{n}")
    ticks(eng, CLOCK.t + 60)
    r = rows()[0]
    check("TC-BB3-0139", "the stop's sale fills a third, the next order stays open: the rest is never sold twice, the trade goes although the price came back, the row has the average of the parts",
          mid[0] and mid[1] == 200 + 10 and mid[2] is None and n == n2 == 3 and not ex.left() and mgr.pos is None and r["exit_reason"] == "SL" and 50.0 < r["exit_price"] < 500.0, (mid, n, n2, r, ex.sent, ALERTS))
    mgr, eng, kite, ex = start("fill")
    ex.closed = True
    ticks(eng, at(d, "15:46"))
    say = [a for a in ALERTS if a[0] == "SNX_UNSOLD"]
    held = ex.left()
    nxt = DAYS[DAYS.index(d) + 1]
    ex.closed = False
    next_day(ex)
    kite.old = {cs: (77.0, 5, 76.0)}
    CLOCK.t = at(nxt, "09:05")
    ticks(eng, at(nxt, "09:16"))
    first = ex.left()
    ticks(eng, at(nxt, "09:16", 5))
    check("TC-BB3-0140", "a trade that cannot be sold the whole day is tried until 15:44 and said once as critical; the next session sells it at 09:16",
          held == {cs: QTY} and len(say) == 1 and say[0][2] == "critical" and first == held and not ex.left() and rows()[0]["exit_price"] == 77.0, (held, say, first, ex.sent, rows()))

    # ── mode, KILL, hands ──
    print("the mode, KILL, a sale by hand")
    mgr, eng, kite, ex = start("fill")
    mgr.state_cfg["cfg"]["trade_execution_mode"] = "PAPER"
    was = mgr.live_left()
    ticks(eng, c["exit_time"] + 5)
    r = rows()[0]
    check("TC-BB3-0141", "set to PAPER with a real trade open: that one is sold for real when its time comes", was and r["trade_mode"] == "LIVE" and r["exit_time"] == c["exit_time"] and not ex.left() and not mgr.live_left(), (was, r, ex.sent))
    mgr, eng, kite, ex = start("fill")
    k = mgr.kill_adapter()
    ticks(eng, CLOCK.t + 5)
    check("TC-BB3-0142", "KILL sells the real trade at once; the day's rules know that it is gone", k["closed"] == 1 and k["remaining"] == 0 and not ex.left() and rows()[0]["exit_reason"] == "KILL" and eng.live.hold is None, (k, ex.sent))
    mgr, eng, kite, ex = start("never")
    k = mgr.kill_adapter()
    ex.fills("T1", 200.0)
    kite.old = {cs: (210.0, 5, 209.0)}
    ticks(eng, CLOCK.t + 60)
    check("TC-BB3-0143", "KILL while the buy is not settled: not done yet; what it still buys is sold at once", k["remaining"] == 1 and not ex.left() and mgr.pos is None and mgr.late is None
          and [r["exit_reason"] for r in rows()] == ["KILL"], (k, rows(), ex.sent, ALERTS))
    mgr, eng, kite, ex = start("fill", cfg=dict(L, trade_execution_mode="PAPER_LIVE"))
    check("TC-BB3-0144", "PAPER + LIVE: the real order goes out (the paper twin is the trade book's work)", ex.left() == {cs: QTY} and rows()[0]["trade_mode"] == "LIVE", (ex.sent, rows()))

    import app.engine.bb_v3.beacon_runtime as RT
    from app.jobs.bb3_live_eod import bb3_live_eod_job
    import app.utils.market_hours as MH
    keep, MH.is_trading_day = MH.is_trading_day, lambda d: True
    try:
        texts = []
        for how in ((), ("refuse",)):
            mgr, eng, kite, ex = start("fill", *how)
            RT._MANAGER, RT._ENGINE = mgr, eng
            ALERTS.clear()
            bb3_live_eod_job()
            texts.append((mgr.pos is None, [a[1] for a in ALERTS if a[0] == "EOD_BACKSTOP"]))
    finally:
        MH.is_trading_day = keep
    check("TC-BB3-0145", "the 15:23 check says whether it sold the real trade or could not yet", texts[0][0] and "sold it" in texts[0][1][0] and not texts[1][0] and "could NOT sell it yet" in texts[1][1][0], texts)

    # ── the limit of a real buy ──
    print("what a real buy pays at most")
    lim = []
    for offer in (102.0, 110.0, None):
        wipe()
        mgr, eng, kite, ex = live()
        CLOCK.t = at(d, "11:30")
        kite.old, ex.offer = {cs: (100.0, 5, 99.0)}, offer
        mgr.open_trade(symbol=cs, token=TOK[cs], side=cs[-2:], leg="call", ltp=100.0, sig_ts=at(d, "11:29"), stop_frac=.15, lot=LOT)
        lim.append(ex.limits[0])
    check("TC-BB3-0146", "the limit of a real buy: 1% over the best offer; never more than 3% over the last trade; without an offer the order prices itself as before", lim == [103.0, 103.0, None], lim)

    # ── one part cannot stop another ──
    print("faults")
    mgr, eng, kite, ex = start("fill")
    eng._process_minute = lambda *a: 1 / 0                 # the decisions break
    ticks(eng, CLOCK.t + 70)
    broke = eng.diag.get("faults")
    kite.old = {cs: (1.0, 5, 0.95)}
    ticks(eng, CLOCK.t + 3)
    check("TC-BB3-0147", "an error in the day's decisions does not stop the stop of a real trade", not ex.left() and rows()[0]["exit_reason"] == "SL" and broke, (ex.sent, eng.diag))
    wipe()
    hhmm = lambda ts: f"{(555 + minute(ts)) // 60:02d}:{(555 + minute(ts)) % 60:02d}"      # noqa: E731
    row(c["trade_class"], cs, d=d, t=hhmm(c["candle_ts"]))
    mgr, eng, kite, ex = live()
    ex.held = {cs: QTY}
    kite.old = {cs: (100.0, 5, 99.0)}
    real, T.SM.get_conn = T.SM.get_conn, lambda: 1 / 0
    CLOCK.t = c["entry_time"] + 90
    try:
        ticks(eng, CLOCK.t + 70)
    finally:
        T.SM.get_conn = real
    a = (eng.phase(), [x[2] for x in ALERTS if x[0] == "RESUME_FAIL"], mgr.pos)
    ticks(eng, CLOCK.t + 70)
    check("TC-BB3-0148", "the trade book cannot be read at the start: nothing is bought, it is said, on LIVE as critical a minute later, and tried again until it can; then the open trade is taken up",
          a[0] == "NO_BOOK" and a[1] == ["error", "critical"] and a[2] is None and mgr.pos is not None and mgr.pos.mode == "LIVE" and ex.sent == [], (a, mgr.pos, ALERTS))

    # ── the kinds of trade, counted ──
    wipe()
    for i, (px, q) in enumerate(((100.0, 90), (100.0, 210))):
        BOOK.execute("INSERT INTO paper_trades (paper_trade_id, strategy_name, trade_mode, symbol, side, entry_price, exit_price, exit_reason, qty, lots, sl_price, candle_ts, entry_time, exit_time, state, trade_class)"
                     " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (f"p{i}", "BB_V3", "LIVE", cs, "CE", px, 80.0, "SL", q, q // LOT, 85.0, at(d, "09:30"), at(d, "09:31"), at(d, "09:40", i), "CLOSED", "call"))
    mgr, eng, kite, ex = live()
    CLOCK.t = at(d, "09:50")
    ticks(eng, CLOCK.t + 3)
    check("TC-BB3-0149", "a losing call that was bought in two parts counts as one losing call after a restart, not as two (two would end the day's calls)", eng.live.losing["call"] == 1 and mgr.day_stats["entries"] == 1
          and mgr.parts, (eng.live.losing, mgr.day_stats))

    # ── the state route ──
    import app.api.bb3_state_routes as SR
    import app.db.sqlite as DBS
    import sqlite3
    from app.license import license_state
    mgr, eng, kite, ex = start("never", to=60)
    RT._MANAGER, RT._ENGINE = mgr, eng
    DBS.get_conn = lambda: BOOK
    BOOK.row_factory = sqlite3.Row
    real, license_state.ui_level = license_state.ui_level, lambda: "admin"
    try:
        st = SR.bb3_state()
        off = SR.bb3_square_off()
        BOOK.row_factory = None
        sq = (off, mgr.late and mgr.late.get("leave"))
    finally:
        license_state.ui_level = real
        BOOK.row_factory = None
    check("TC-BB3-0150", "the panel's data say that a real order is not settled; \"Close this trade\" takes it back and says that it waits", bool(st.get("unsettled")) and st["mode"] == "LIVE" and sq[0].get("ok") and sq[0].get("waits") is True
          and sq[1] == "MANUAL", (st.get("unsettled"), sq))

    # ── LIVE_DAY1_20261229 ── what the review found
    print("late in the day, the clock, a second row, another strategy")

    def late_start(t, mode="LIVE", **kw):
        wipe()
        row("call", cs, d=d, t="14:00", mode=mode)
        got = live(dict(L, trade_execution_mode="LIVE"), **kw)
        got[2].old, got[3].held = {cs: (100.0, 5, 99.0)}, {cs: QTY} if mode == "LIVE" else {}
        CLOCK.t = at(d, t)
        return got
    out = []
    for t in ("15:30", "15:33", "15:40"):
        mgr, eng, kite, ex = late_start(t)
        ticks(eng, at(d, t, 45))
        out.append((ex.left(), rows()[0]["exit_time"] is not None and rows()[0]["exit_time"] - at(d, t) < 45, len(ex.sent)))
    check("TC-BB3-0159", "the app is started at 15:30, 15:33 or 15:40 with a real call open: it is taken up and sold within a minute (options trade until 15:45)", out == [({}, True, 1)] * 3, out)

    mgr, eng, kite, ex = late_start("15:20")
    ex.closed = True
    ticks(eng, at(d, "15:33"))
    held, ex.closed, real = ex.left(), False, ex.place_market_sell

    def both(symbol, qty):                                 # the user sells it in Kite in the same moment
        oid = real(symbol, qty)
        ex.held[symbol] -= qty
        return oid
    ex.place_market_sell = both
    ticks(eng, at(d, "15:40"))
    check("TC-BB3-0160", "a sale that goes through only at 15:33, when the user has just sold the same units in Kite: the account is short, and it is said the same day", held == {cs: QTY} and ex.held[cs] == -QTY and "SNX_SHORT" in codes(), (held, ex.held, codes()))

    wipe()
    row("call", cs, d=d, t=hhmm(c["candle_ts"]))            # (a minute after its buy: no exit signal yet)
    mgr, eng, kite, ex = live()
    kite.old, ex.held = {cs: (100.0, 5, 99.0)}, {cs: QTY}
    CLOCK.t = c["entry_time"] + 90
    ticks(eng, CLOCK.t + 20)
    assert ex.left() == {cs: QTY} and mgr.pos is not None, (ex.left(), rows())
    CLOCK.t -= 300
    kite.old = {cs: (60.0, 1, 59.0)}
    t0 = CLOCK.t
    ticks(eng, t0 + 4)
    check("TC-BB3-0161", "the computer's clock is set back five minutes with a real trade open: its stop still acts within seconds", not ex.left() and rows()[0]["exit_reason"] == "SL", (ex.left(), rows()))

    wipe()
    row("put", pe, d=d, t="09:16", mode="PAPER", pid="pap")
    row("call", cs, d=d, t=hhmm(c["candle_ts"]), pid="real")
    mgr, eng, kite, ex = live()
    kite.old, ex.held = {cs: (100.0, 5, 99.0), pe: (100.0, 5, 99.0)}, {cs: QTY}
    CLOCK.t = c["entry_time"] + 90
    ticks(eng, CLOCK.t + 5)
    a = (mgr.pos and mgr.pos.symbol, {r["paper_trade_id"]: r["exit_reason"] for r in rows()}, ex.left())
    kite.old[cs] = (60.0, 1, 59.0)
    ticks(eng, CLOCK.t + 4)
    check("TC-BB3-0162", "an older paper trade of the day that was never closed stands before the real one: the real one is watched, and sold at its stop",
          a == (cs, {"pap": "STALE", "real": None}, {cs: QTY}) and not ex.left() and {r["paper_trade_id"]: r["exit_reason"] for r in rows()}["real"] == "SL", (a, rows()))

    out = []
    for other in ({cs: 60}, {}):
        wipe()
        mgr, eng, kite, ex = live()
        kite.old = {cs: (100.0, 5, 99.0)}
        CLOCK.t = at(d, "11:30")
        BT.LEDGER.register("BB_V1", lambda other=other: other)
        BT._REFUSED_SEEN.clear()
        try:
            r = mgr.open_trade(symbol=cs, token=TOK[cs], side=cs[-2:], leg="call", ltp=100.0, sig_ts=at(d, "11:29"), stop_frac=.15, lot=LOT)
        finally:
            BT.LEDGER.unregister("BB_V1")
        out.append((bool(r), len(ex.sent), mgr.pos is not None))
    check("TC-BB3-0163", "a contract that Bobbin holds on the same account is not bought (a sale could not tell the units apart); without him it is", out == [(False, 0, False), (True, 1, True)], out)

    mgr, eng, kite, ex = late_start("14:10")
    mgr.cfg_fn, was = (lambda: dict(L, trade_execution_mode="OFF")), mgr.cfg_fn
    real, T.SM.get_conn = T.SM.get_conn, lambda: 1 / 0
    try:
        ticks(eng, CLOCK.t + 5)
    finally:
        T.SM.get_conn = real
    check("TC-BB3-0164", "set to OFF, the app restarts and cannot read its trade book: the bell says it, because a real trade may be open", mgr.mode() == "OFF" and "RESUME_FAIL" in codes(), (mgr.mode(), codes()))

    wipe()
    mgr, eng, kite, ex = live()
    asked = []
    eng.feed.index_sessions = lambda day: (asked.append(day), {})[1]
    CLOCK.t = at(d, "15:35")
    ticks(eng, at(d, "15:46"))
    check("TC-BB3-0165", "first started at 15:35 with nothing open: quiet, no price history is asked for, no order", ALERTS == [] and asked == [] and ex.sent == [] and rows() == [], (ALERTS[:3], len(asked)))

    print(f"\n{'FAILED: ' + ', '.join(T.FAILS) if T.FAILS else 'all passed'}")
    return 1 if T.FAILS else 0


if __name__ == "__main__":
    try:
        rc = main()
    finally:
        shutil.rmtree(T.TMP, ignore_errors=True)
    sys.exit(rc)
