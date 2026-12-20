# backend/app/execution/test_zerodha_mutkill_quotes.py
#
# ── MUT_ZX_QUOTES_20261220 ── (TD-115) gaps the 19 Dec mutation run found in the
# Zerodha executor's price reads: the caller's own limit, the entry quote (LTP +
# best bid / ask), the REST LTP retry loop, the exit and GTT price reads and the
# fresh_* re-peg prices. Real ZerodhaOrderExecutor, a fake data Kite, a fake
# LTPStore and a fake clock (no real waits, no network, no credentials).
#   TC-EXEC-0344  caller limit: put on the 0.05 tick; below a rupee is kept; zero, text and inf are refused with the code, price and symbol
#   TC-EXEC-0345  entry quote: LTP, best bid and best ask read from one quote call, no LTP call, no failure line
#   TC-EXEC-0346  entry quote: prices under ₹1 are kept as they are (bid, ask)
#   TC-EXEC-0347  entry quote: one empty or price-less side of the book still gives the other side, no failure line; no depth → bid/ask 0
#   TC-EXEC-0348  entry quote: a symbol missing from the answer falls back to the REST LTP quietly
#   TC-EXEC-0349  entry quote: a failing quote call logs "depth fetch failed for <symbol>: <error>" and falls back to the LTP
#   TC-EXEC-0350  REST LTP: first good answer is used, no retry, no sleep
#   TC-EXEC-0351  REST LTP: SENSEX / BANKEX are asked on BFO
#   TC-EXEC-0352  REST LTP: empty answers are tried 3 times, 0.4 s apart, each logged as "empty quote"; then the stored price (also under ₹1) with its log line
#   TC-EXEC-0353  REST LTP: a negative price is not a price — retried
#   TC-EXEC-0354  REST LTP: no data connection → the stored price
#   TC-EXEC-0355  REST LTP: a rate-limit error waits 1.1 s, any other error 0.4 s, never after the last try
#   TC-EXEC-0356  REST LTP for an exit: a call that hung 2 s or more is not retried, is logged with its time, and the stored price is still used
#   TC-EXEC-0357  exit LTP: a live tick up to 2 s old is used (also under ₹1); older or negative ticks go to REST
#   TC-EXEC-0358  exit LTP: REST gets 3 tries by default, the number passed, 1 try when the call hung; a replaced resolver gets the symbol
#   TC-EXEC-0359  exit quote: depth answered → that quote, read on a daemon thread named exit-quote-<symbol>
#   TC-EXEC-0360  exit quote: depth failed → the live tick (up to 2 s old, also under ₹1) with its log line; none → zeros and "no fresh tick, limit kept this round"
#   TC-EXEC-0361  exit quote: a hung depth call is left after the cap
#   TC-EXEC-0362  GTT price: the caller's own price; a stored price up to 5 s old (also under ₹1); negative or stale → live
#   TC-EXEC-0363  GTT price: a stale stored price is logged with its age and the live price used; a replaced resolver gets just the symbol
#   TC-EXEC-0364  GTT price: no live price → None and "no live price, GTT not placed"; REST asked twice, no stored fallback
#   TC-EXEC-0365  fresh_* re-peg prices: exact (limit, ref, source) off bid/ask, LTP when that side is 0, None when nothing; under ₹1 still priced
# Run:  cd backend && SCALP_TEST_MODE=1 PYTHONPATH=. python3 app/execution/test_zerodha_mutkill_quotes.py
import os
import sys
import threading
import types
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
os.environ.setdefault("SCALP_TEST_MODE", "1")

import app.event_bus.audit_logger as AL                               # noqa: E402
AL.write_audit_log = lambda m: None
import app.execution.zerodha_executor as ZE                           # noqa: E402

FAILS = []
S = "NIFTY26DEC24300CE"
LOG = []
ZE.write_audit_log = LOG.append
ZE._load_relay_config = lambda: None


def check(name, cond, detail=""):
    print(f"[{'ok  ' if cond else 'MISS'}] {name}" + (f" — {detail}" if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


# ── fake clock (ZE.time) and fake LTPStore ────────────────────────────
class Clock:
    def __init__(self):
        self.now = 1_000_000.0
        self.sleeps = []

    def time(self):
        return self.now

    def sleep(self, dt):
        self.sleeps.append(dt)


CLK = Clock()
ZE.time = CLK


class Store:
    ticks = {}            # symbol -> (price, ts)

    @classmethod
    def get(cls, s):
        r = cls.ticks.get(s)
        return r[0] if r else None

    @classmethod
    def get_with_timestamp(cls, s):
        return cls.ticks.get(s)


ZE.LTPStore = Store


class DK:
    """Data Kite: ltp() answers come from `ltp_seq` (dict, Exception, or
    (advance_s, answer)); quote() from `quote_ans`."""
    def __init__(self, ltp_seq=None, quote_ans=None):
        self.ltp_seq = list(ltp_seq or [])
        self.quote_ans = quote_ans
        self.ltp_keys, self.quote_keys = [], []

    def ltp(self, k):
        self.ltp_keys.append(k)
        a = self.ltp_seq.pop(0) if len(self.ltp_seq) > 1 else self.ltp_seq[0]
        if isinstance(a, tuple):
            CLK.now += a[0]
            a = a[1]
        if isinstance(a, Exception):
            raise a
        return a

    def quote(self, k):
        self.quote_keys.append(k)
        if isinstance(self.quote_ans, Exception):
            raise self.quote_ans
        return self.quote_ans


def fresh(dk=None, ticks=None):
    LOG.clear()
    CLK.now, CLK.sleeps = 1_000_000.0, []
    Store.ticks = dict(ticks or {})
    bm = types.SimpleNamespace(is_trade_ready=lambda: True, refresh=lambda: None,
                               get_trade_kite=lambda: dk, get_data_kite=lambda: dk)
    return ZE.ZerodhaOrderExecutor(bm)


def raises(fn):
    try:
        fn()
    except Exception as e:
        return str(e)
    return None


def has(sub):
    return any(sub in m for m in LOG)


# ── TC-EXEC-0344 ──
def t_caller_limit():
    cl = ZE._caller_limit
    check("ZQ-01 None → no caller price", cl(None, S, "BAD") is None)
    check("ZQ-01 0.5 kept (under a rupee is a price)", cl(0.5, S, "BAD") == 0.5, cl(0.5, S, "BAD"))
    check("ZQ-01 put on the 0.05 tick", cl(86.12, S, "BAD") == 86.1 and cl(0.04, S, "BAD") == 0.05)
    check("ZQ-01 rounds to 0 → refused, named",
          raises(lambda: cl(0.02, S, "BAD_BUY_PRICE")) == f"BAD_BUY_PRICE price=0.02 SYMBOL={S}")
    check("ZQ-01 text refused", raises(lambda: cl("abc", S, "BAD")) == f"BAD price=abc SYMBOL={S}")
    check("ZQ-01 inf refused", raises(lambda: cl(float("inf"), S, "BAD")) == f"BAD price=inf SYMBOL={S}")


def book(ltp, buys, sells, sym=S):
    return {f"NFO:{sym}": {"last_price": ltp, "depth": {"buy": buys, "sell": sells}}}


# ── TC-EXEC-0345..06 ──
def t_entry_quote():
    dk = DK(ltp_seq=[{f"NFO:{S}": {"last_price": 7.0}}],
            quote_ans=book(100, [{"price": 99.5}], [{"price": 100.5}]))
    ex = fresh(dk)
    q = ex._resolve_entry_quote(S)
    check("ZQ-02 ltp/bid/ask from one quote", q == {"ltp": 100.0, "bid": 99.5, "ask": 100.5}, q)
    check("ZQ-02 asked NFO:<symbol>, no LTP call", dk.quote_keys == [f"NFO:{S}"] and dk.ltp_keys == [],
          (dk.quote_keys, dk.ltp_keys))
    check("ZQ-02 no failure line", not has("ENTRY_QUOTE"), LOG)

    ex = fresh(DK(quote_ans=book(0.55, [{"price": 0.5}], [{"price": 0.6}])))
    q = ex._resolve_entry_quote(S)
    check("ZQ-03 sub-rupee book kept", q == {"ltp": 0.55, "bid": 0.5, "ask": 0.6}, q)

    for name, buys, sells, want in (
            ("empty buy side", [], [{"price": 5.0}], {"ltp": 4.9, "bid": 0.0, "ask": 5.0}),
            ("price-less bid", [{"price": None}], [{"price": 5.0}], {"ltp": 4.9, "bid": 0.0, "ask": 5.0}),
            ("empty sell side", [{"price": 4.0}], [], {"ltp": 4.9, "bid": 4.0, "ask": 0.0}),
            ("price-less ask", [{"price": 4.0}], [{"price": None}], {"ltp": 4.9, "bid": 4.0, "ask": 0.0})):
        ex = fresh(DK(quote_ans=book(4.9, buys, sells)))
        q = ex._resolve_entry_quote(S)
        check(f"ZQ-04 {name}: other side kept", q == want, q)
        check(f"ZQ-04 {name}: no failure line", not has("ENTRY_QUOTE"), LOG)
    ex = fresh(DK(quote_ans={f"NFO:{S}": {"last_price": 5.0}}))
    q = ex._resolve_entry_quote(S)
    check("ZQ-04 no depth → bid/ask 0", q == {"ltp": 5.0, "bid": 0.0, "ask": 0.0}, q)

    ex = fresh(DK(quote_ans={}))
    seen = []
    ex._resolve_ltp = lambda s: (seen.append(s), 42.0)[1]
    q = ex._resolve_entry_quote(S)
    check("ZQ-05 missing symbol → LTP fallback", q == {"ltp": 42.0, "bid": 0.0, "ask": 0.0} and seen == [S],
          (q, seen))
    check("ZQ-05 quietly (no failure line)", not has("ENTRY_QUOTE"), LOG)

    ex = fresh(DK(quote_ans=RuntimeError("boom")))
    ex._resolve_ltp = lambda s: 41.0
    q = ex._resolve_entry_quote(S)
    check("ZQ-06 failure logged", LOG == [f"[ZERODHA][ENTRY_QUOTE] depth fetch failed for {S}: boom"], LOG)
    check("ZQ-06 LTP fallback", q == {"ltp": 41.0, "bid": 0.0, "ask": 0.0}, q)


# ── TC-EXEC-0350..13 ──
def t_resolve_ltp():
    dk = DK(ltp_seq=[{f"NFO:{S}": {"last_price": 101.5}}])
    ex = fresh(dk)
    v = ex._resolve_ltp(S)
    check("ZQ-07 first answer", v == 101.5 and len(dk.ltp_keys) == 1 and CLK.sleeps == [],
          (v, dk.ltp_keys, CLK.sleeps))

    sx = "SENSEX26DEC85000CE"
    dk = DK(ltp_seq=[{f"BFO:{sx}": {"last_price": 250.0}}])
    ex = fresh(dk)
    v = ex._resolve_ltp(sx)
    check("ZQ-08 SENSEX asked on BFO", v == 250.0 and dk.ltp_keys == [f"BFO:{sx}"], (v, dk.ltp_keys))

    dk = DK(ltp_seq=[{}])
    ex = fresh(dk)
    v = ex._resolve_ltp(S)
    check("ZQ-09 empty → None after 3 tries", v is None and len(dk.ltp_keys) == 3, (v, dk.ltp_keys))
    check("ZQ-09 0.4 s between tries, not after the last", CLK.sleeps == [0.4, 0.4], CLK.sleeps)
    check("ZQ-09 each try logged", LOG == [f"[ZERODHA][LTP_RETRY] {S} attempt {i}/3: empty quote"
                                           for i in (1, 2, 3)], LOG)
    dk = DK(ltp_seq=[{}])
    ex = fresh(dk, ticks={S: (0.5, CLK.now - 100)})
    v = ex._resolve_ltp(S)
    check("ZQ-09 then the stored price (0.5)", v == 0.5, v)
    check("ZQ-09 stored price logged", LOG[-1] == f"[ZERODHA][LTP_RETRY] {S}: REST exhausted, using LTPStore 0.5",
          LOG)
    dk = DK(ltp_seq=[{}])
    ex = fresh(dk, ticks={S: (9.0, CLK.now)})
    check("ZQ-09 store_fallback=False → None", ex._resolve_ltp(S, store_fallback=False) is None)

    dk = DK(ltp_seq=[{f"NFO:{S}": {"last_price": -5}}])
    ex = fresh(dk)
    v = ex._resolve_ltp(S)
    check("ZQ-10 negative price retried", v is None and len(dk.ltp_keys) == 3, (v, dk.ltp_keys))

    ex = fresh(None, ticks={S: (42.0, CLK.now)})
    check("ZQ-11 no data kite → stored price", ex._resolve_ltp(S) == 42.0)

    dk = DK(ltp_seq=[RuntimeError("429 Too Many Requests")])
    ex = fresh(dk)
    ex._resolve_ltp(S)
    check("ZQ-12 rate limit → 1.1 s waits", CLK.sleeps == [1.1, 1.1] and len(dk.ltp_keys) == 3,
          (CLK.sleeps, dk.ltp_keys))
    dk = DK(ltp_seq=[RuntimeError("connection reset")])
    ex = fresh(dk)
    ex._resolve_ltp(S)
    check("ZQ-12 other error → 0.4 s waits", CLK.sleeps == [0.4, 0.4], CLK.sleeps)
    check("ZQ-12 error logged with try count",
          LOG[0] == f"[ZERODHA][LTP_RETRY] {S} attempt 1/3: RuntimeError('connection reset')", LOG)

    dk = DK(ltp_seq=[(2.0, RuntimeError("Read timed out"))])
    ex = fresh(dk, ticks={S: (33.0, CLK.now - 600)})
    v = ex._resolve_ltp(S, stop_when_slow=True)
    check("ZQ-13 hung 2.0 s → not retried", len(dk.ltp_keys) == 1 and CLK.sleeps == [], (dk.ltp_keys, CLK.sleeps))
    check("ZQ-13 hang logged with its time",
          f"[ZERODHA][LTP_RETRY] {S}: price call hung 2.0s — not retried for an exit" in LOG, LOG)
    check("ZQ-13 stored price still used", v == 33.0, v)
    dk = DK(ltp_seq=[(1.9, RuntimeError("Read timed out"))])
    ex = fresh(dk)
    ex._resolve_ltp(S, stop_when_slow=True)
    check("ZQ-13 1.9 s is not a hang → retried", len(dk.ltp_keys) == 3, dk.ltp_keys)


# ── TC-EXEC-0357..15 ──
def t_exit_ltp():
    dk = DK(ltp_seq=[{f"NFO:{S}": {"last_price": 77.0}}])
    ex = fresh(dk, ticks={S: (0.5, 1_000_000.0 - 2.0)})
    check("ZQ-14 tick 2.0 s old, ₹0.5 → used, no REST", ex._exit_ltp(S) == 0.5 and dk.ltp_keys == [],
          dk.ltp_keys)
    dk = DK(ltp_seq=[{f"NFO:{S}": {"last_price": 77.0}}])
    ex = fresh(dk, ticks={S: (0.5, 1_000_000.0 - 2.01)})
    check("ZQ-14 tick 2.01 s old → REST", ex._exit_ltp(S) == 77.0)
    dk = DK(ltp_seq=[{f"NFO:{S}": {"last_price": 77.0}}])
    ex = fresh(dk, ticks={S: (-3.0, 1_000_000.0)})
    check("ZQ-14 negative tick → REST", ex._exit_ltp(S) == 77.0)

    dk = DK(ltp_seq=[{}])
    ex = fresh(dk)
    ex._exit_ltp(S)
    check("ZQ-15 3 REST tries by default", len(dk.ltp_keys) == 3, dk.ltp_keys)
    dk = DK(ltp_seq=[{}])
    ex = fresh(dk)
    ex._exit_ltp(S, attempts=2)
    check("ZQ-15 attempts passed on", len(dk.ltp_keys) == 2, dk.ltp_keys)
    dk = DK(ltp_seq=[(2.5, RuntimeError("Read timed out"))])
    ex = fresh(dk)
    ex._exit_ltp(S)
    check("ZQ-15 hung call not retried for an exit", len(dk.ltp_keys) == 1, dk.ltp_keys)
    ex = fresh(DK(ltp_seq=[{}]))
    seen = []
    ex._resolve_ltp = lambda s: (seen.append(s), 12.5)[1]
    check("ZQ-15 replaced resolver gets the symbol", ex._exit_ltp(S) == 12.5 and seen == [S], seen)


# ── TC-EXEC-0359..18 ──
def t_exit_quote():
    ex = fresh(DK())
    seen = []
    Q = {"ltp": 1.6, "bid": 1.55, "ask": 1.65}

    def rq(s):
        t = threading.current_thread()
        seen.append((s, t.name, t.daemon))
        return Q
    ex._resolve_entry_quote = rq
    q = ex._exit_quote(S)
    check("ZQ-16 depth answer returned", q is Q, q)
    check("ZQ-16 daemon thread exit-quote-<symbol>", seen == [(S, f"exit-quote-{S}", True)], seen)

    def boom(s):
        raise RuntimeError("depth down")
    ex = fresh(DK(), ticks={S: (0.5, 1_000_000.0 - 2.0)})
    ex._resolve_entry_quote = boom
    q = ex._exit_quote(S)
    check("ZQ-17 depth failed → tick 2.0 s old (₹0.5)", q == {"ltp": 0.5, "bid": 0.0, "ask": 0.0}, q)
    check("ZQ-17 re-price logged",
          LOG == [f"[ZERODHA][EXIT_QUOTE] {S}: depth call over 1.5s — re-priced from the live tick 0.5"], LOG)
    for name, ticks in (("no tick", {}), ("negative tick", {S: (-2.0, 1_000_000.0)}),
                        ("tick 2.01 s old", {S: (9.0, 1_000_000.0 - 2.01)})):
        ex = fresh(DK(), ticks=ticks)
        ex._resolve_entry_quote = boom
        q = ex._exit_quote(S)
        check(f"ZQ-17 {name} → zeros", q == {"ltp": 0.0, "bid": 0.0, "ask": 0.0}, q)
        check(f"ZQ-17 {name} → limit kept, logged",
              LOG == [f"[ZERODHA][EXIT_QUOTE] {S}: depth call over 1.5s — no fresh tick, limit kept this round"],
              LOG)

    gate = threading.Event()
    ex = fresh(DK(), ticks={S: (3.0, 1_000_000.0)})
    ex.EXIT_QUOTE_CAP_S = 0.05
    ex._resolve_entry_quote = lambda s: (gate.wait(5), Q)[1]
    q = ex._exit_quote(S)
    gate.set()
    check("ZQ-18 hung depth → left after the cap, live tick", q == {"ltp": 3.0, "bid": 0.0, "ask": 0.0}, q)


# ── TC-EXEC-0362..21 ──
def t_gtt_ltp():
    ex = fresh(DK(ltp_seq=[{}]))
    check("ZQ-19 caller's own price", ex._gtt_ltp(S, last_price=88.0) == 88.0)
    ex = fresh(DK(ltp_seq=[{}]), ticks={S: (0.5, 1_000_000.0 - 5.0)})
    check("ZQ-19 stored ₹0.5, 5.0 s old → used", ex._gtt_ltp(S) == 0.5)

    def live(v):
        seen = []
        return seen, (lambda s: (seen.append(s), v)[1])

    for name, tick in (("5.01 s old", (70.0, 1_000_000.0 - 5.01)), ("negative", (-4.0, 1_000_000.0))):
        ex = fresh(DK(), ticks={S: tick})
        seen, ex._resolve_ltp = live(86.0)
        check(f"ZQ-19 stored {name} → live", ex._gtt_ltp(S) == 86.0 and seen == [S], seen)

    ex = fresh(DK(), ticks={S: (162.4, 1_000_000.0 - 3600)})
    seen, ex._resolve_ltp = live(86.0)
    v = ex._gtt_ltp(S)
    check("ZQ-20 stale stored → live price", v == 86.0 and seen == [S], (v, seen))
    check("ZQ-20 logged with its age",
          LOG == [f"[ZERODHA][GTT_LTP] {S}: stored price 162.4 is 3600s old — using live 86.0"], LOG)
    ex = fresh(DK(), ticks={S: (162.4, 0)})
    seen, ex._resolve_ltp = live(0.5)
    v = ex._gtt_ltp(S)
    check("ZQ-20 live ₹0.5 used", v == 0.5, v)
    check("ZQ-20 no timestamp → age from 0, live 0.5 logged",
          LOG == [f"[ZERODHA][GTT_LTP] {S}: stored price 162.4 is 1000000s old — using live 0.5"], LOG)
    ex = fresh(DK(), ticks={S: (0.0, 1_000_000.0 - 3600)})
    seen, ex._resolve_ltp = live(86.0)
    ex._gtt_ltp(S)
    check("ZQ-20 no stored price → nothing logged", LOG == [], LOG)

    dk = DK(ltp_seq=[{}])
    ex = fresh(dk, ticks={S: (162.4, 1_000_000.0 - 3600)})
    v = ex._gtt_ltp(S)
    check("ZQ-21 no live → None (stale store not used)", v is None, v)
    check("ZQ-21 REST asked twice", len(dk.ltp_keys) == 2, dk.ltp_keys)
    check("ZQ-21 logged", LOG[-1] == f"[ZERODHA][GTT_LTP] {S}: stored price 162.4 is 3600s old — "
                                     f"no live price, GTT not placed", LOG)


# ── TC-EXEC-0365 ──
def t_fresh_limits():
    def run(fn_name, q):
        ex = fresh(DK())
        seen = []
        ex._resolve_entry_quote = lambda s: (seen.append(s), dict(q))[1]
        out = getattr(ex, fn_name)(S)
        return out, seen

    cases = {
        # fn: [(quote, expected)]
        "fresh_sell_entry_limit": [
            ({"ltp": 81.0, "bid": 80.0, "ask": 82.0}, (78.4, 80.0, "bid")),
            ({"ltp": 10.0, "bid": 0.0, "ask": 11.0}, (9.9, 10.0, "ltp")),
            ({"ltp": 0.6, "bid": 0.5, "ask": 0.7}, (0.5, 0.5, "bid")),
            ({"ltp": 0.5, "bid": 0.0, "ask": 0.7}, (0.5, 0.5, "ltp")),
            ({"ltp": 0.0, "bid": 0.0, "ask": 3.0}, None)],
        "fresh_buy_entry_limit": [
            ({"ltp": 81.0, "bid": 80.0, "ask": 82.0}, (83.65, 82.0, "ask")),
            ({"ltp": 10.0, "bid": 9.0, "ask": 0.0}, (10.1, 10.0, "ltp")),
            ({"ltp": 0.6, "bid": 0.4, "ask": 0.5}, (0.5, 0.5, "ask")),
            ({"ltp": 0.5, "bid": 0.4, "ask": 0.0}, (0.5, 0.5, "ltp")),
            ({"ltp": 0.0, "bid": 3.0, "ask": 0.0}, None)],
        "fresh_wing_buy_limit": [
            ({"ltp": 4.8, "bid": 4.7, "ask": 5.0}, (6.0, 5.0, "ask")),
            ({"ltp": 4.0, "bid": 3.9, "ask": 0.0}, (5.0, 4.0, "ltp")),
            ({"ltp": 0.6, "bid": 0.4, "ask": 0.5}, (1.5, 0.5, "ask")),
            ({"ltp": 0.5, "bid": 0.4, "ask": 0.0}, (1.5, 0.5, "ltp")),
            ({"ltp": 0.0, "bid": 3.0, "ask": 0.0}, None)],
    }
    cases["fresh_sell_exit_limit"] = cases["fresh_sell_entry_limit"]
    cases["fresh_buy_exit_limit"] = cases["fresh_buy_entry_limit"]
    for fn_name, rows in cases.items():
        for q, want in rows:
            out, seen = run(fn_name, q)
            check(f"ZQ-22 {fn_name} {q} → {want}", out == want and seen == [S], (out, seen))


TESTS = [t_caller_limit, t_entry_quote, t_resolve_ltp, t_exit_ltp, t_exit_quote, t_gtt_ltp, t_fresh_limits]

if __name__ == "__main__":
    for t in TESTS:
        try:
            t()
        except Exception as e:                       # a crash is a failure, not an abort
            import traceback
            traceback.print_exc()
            FAILS.append(f"{t.__name__}: {e!r}")
    if FAILS:
        print(f"\n{len(FAILS)} FAILED: {FAILS}")
        sys.exit(1)
    print("\nALL ZERODHA QUOTE / LTP MUTATION-KILL CHECKS PASSED")
