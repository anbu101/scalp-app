# backend/app/execution/test_zerodha_mutkill_orders.py
# ── MUT_ZX_ORDERS_20261220 ── (TD-115)
#
# The REAL ZerodhaOrderExecutor with a fake Kite, a fake relay and a fake clock:
# the lines the zerodha_executor mutation run found untested outside the pricing
# helpers — relay calls and their errors, GTT place / cancel / verify, lot sizes
# from Kite and from the local instrument list, the F&O exchange, the trading gate,
# the order-latency line and the late-order lookups. No network, no real broker,
# no real credentials; the instrument CSVs live in a tempfile folder.
#
#   TC-EXEC-0366  a SENSEX / BANKEX option goes out on BFO, a NIFTY one on NFO
#   TC-EXEC-0367  the local instrument list: only NFO/BFO rows with a lot above 0, bad rows skipped, first value kept, count + time logged, read once
#   TC-EXEC-0368  the local instrument list is read as UTF-8 even on a machine whose default text encoding is ASCII
#   TC-EXEC-0369  an unreadable local list is logged as such and the warm-up is still marked done
#   TC-EXEC-0370  a new executor warms the lot sizes on a daemon thread named lot-size-warm, once
#   TC-EXEC-0371  a lot size found in the local list costs no Kite download, even before the warm-up ran
#   TC-EXEC-0372  a Kite download: the right exchange, only good rows cached, count + time logged
#   TC-EXEC-0373  a Kite download that fails or lacks the symbol raises with the symbol named
#   TC-EXEC-0374  a local lot that does not divide qty is checked with Kite; a symbol Kite does not list is refused, not trusted
#   TC-EXEC-0375  the [ZERODHA][LAT] line: lot / price / send / total in ms, FAILED on an error
#   TC-EXEC-0376  relay answers: broker rejection text (empty error, Learn-more link), broker text kept whole
#   TC-EXEC-0377  the relay wire: base URL without its trailing slash, Authorization: Bearer <secret>
#   TC-EXEC-0378  the trading gate: no trade_on in the config = trading OFF: a buy is refused with
#                 its message; a GTT on a held leg is still placed (PAUSE_EXITS_20261224, DEF-243)
#   TC-EXEC-0379  an unclear GTT failure is logged with the relay and the error type; a watch that cannot start is logged
#   TC-EXEC-0380  with the slippage module unavailable an order still goes out and is still looked up by its tag
#   TC-EXEC-0381  every GTT builder accepts qty 1 when the lot is 1
#   TC-EXEC-0382  GTT answers: a bare id is the id; an answer without trigger_id is passed on whole (direct and relay)
#   TC-EXEC-0383  cancel_gtt: broker not ready message; via relay the op is logged as CANCEL_GTT with no symbol
#   TC-EXEC-0384  cancel_order via relay sends variety=regular
#   TC-EXEC-0385  margin check / limit buy with the broker not ready raise their own messages
#   TC-EXEC-0386  get_order_fill: no broker text = "" status_message
#   TC-EXEC-0387  get_orders hands its own reader to the instance-guard poll
#   TC-EXEC-0388  cancel_gtt_verified: 4 retries by default (5 attempts), STILL_ARMED logged per attempt
#   TC-EXEC-0389  cancel_gtt_verified: a GTT with no status is "unknown": read through the window, never confirmed gone
#   TC-EXEC-0390  cancel_gtt_verified: unreadable list logged per attempt and in the final count
#   TC-EXEC-0391  cancel_gtt_verified: the confirm line gives the real time waited (0.60 s on the 2nd check)
#   TC-EXEC-0392  finding a GTT after an unclear failure: triggers compared to the paisa; an order with no quantity is not ours
#
# Run: cd backend && SCALP_TEST_MODE=1 HOME=$(mktemp -d) PYTHONPATH=. python3 app/execution/test_zerodha_mutkill_orders.py
import builtins
import os
import shutil
import sys
import tempfile
import threading
import types
from pathlib import Path

os.environ.setdefault("SCALP_TEST_MODE", "1")
os.environ.setdefault("SCALP_INSTANCE_ID", "ZOT")     # no instance-id file written
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import requests                                                       # noqa: E402
import app.event_bus.audit_logger as AL                               # noqa: E402

AL.write_audit_log = lambda m: None
import app.execution.zerodha_executor as ZE                           # noqa: E402
import app.config.global_loader as GL                                 # noqa: E402
import app.execution.instance_guard as IG                             # noqa: E402
import app.slippage.slip_store as SLIP                                # noqa: E402

LOG = []
ZE.write_audit_log = LOG.append
ZE._LOT_CSV_DONE.set()                    # no warm-up thread unless a test asks for one
SLIP.record_send = lambda *a: None
sys.modules.setdefault("app.api.telegram_api", types.ModuleType("app.api.telegram_api"))
sys.modules["app.api.telegram_api"].notify_critical = lambda d: None
ZE._start_bg = lambda fn, name: None      # late-order watches: not run here
REAL_RC = ZE.RelayClient
TMP = tempfile.mkdtemp(prefix="zo_mutkill_")
S = "NIFTY26D0225000CE"
FAILS = []


def check(name, cond, detail=""):
    print(f"[{'ok  ' if cond else 'MISS'}] {name}" + (f" — {detail}" if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


class Clock:
    """ZE's own clock: time() can step by itself, sleep() advances it."""

    def __init__(self):
        self.t, self.step = 1_800_000_000.0, 0.0

    def time(self):
        v = self.t
        self.t += self.step
        return v

    def sleep(self, s):
        self.t += float(s)


CLK = Clock()
ZE.time = CLK


class Kite:
    VARIETY_REGULAR, EXCHANGE_NFO, ORDER_TYPE_LIMIT = "regular", "NFO", "LIMIT"
    TRANSACTION_TYPE_BUY, TRANSACTION_TYPE_SELL, PRODUCT_NRML = "BUY", "SELL", "NRML"
    GTT_TYPE_SINGLE, GTT_TYPE_OCO = "single", "two-leg"
    api_key, access_token = "k", "t"

    def __init__(self):
        self.book, self.sent, self.cancelled, self.deleted = [], [], [], []
        self.gtts, self.gtt_sent, self.gtt_answer = [], [], None
        self.inst, self.inst_calls, self.inst_raise, self.inst_cost = {}, [], None, 0.0
        self.gtt_reads, self.gtt_raise, self.gtt_script = 0, False, None

    def place_order(self, **kw):
        oid = f"O{len(self.book) + 1}"
        self.book.append(dict(kw, order_id=oid, status="OPEN"))
        self.sent.append(kw)
        return oid

    def orders(self):
        return [dict(o) for o in self.book]

    def cancel_order(self, variety=None, order_id=None):
        self.cancelled.append((variety, order_id))

    def instruments(self, exch):
        self.inst_calls.append(exch)
        CLK.t += self.inst_cost
        if self.inst_raise:
            raise Exception(self.inst_raise)
        return list(self.inst.get(exch, []))

    def place_gtt(self, **kw):
        self.gtt_sent.append(kw)
        return self.gtt_answer if self.gtt_answer is not None else {"trigger_id": 900 + len(self.gtt_sent)}

    def get_gtts(self):
        self.gtt_reads += 1
        if self.gtt_raise:
            raise Exception("TokenException: Incorrect `api_key` or `access_token`.")
        if self.gtt_script:
            return self.gtt_script.pop(0)
        return [dict(g) for g in self.gtts]

    def delete_gtt(self, gid):
        self.deleted.append(gid)


RELAY = {"mode": "ok", "calls": [], "gtt_answer": None}
K = None


class Relay:
    """The relay as the executor's RelayClient is used (the wire itself: TC-EXEC-0377)."""

    def __init__(self, url, secret, api_key, access_token):
        self.url = url

    def place_order(self, **kw):
        RELAY["calls"].append(("place_order", kw))
        oid = K.place_order(**kw)
        if RELAY["mode"] == "timeout_after_send":
            raise requests.exceptions.ReadTimeout("Read timed out. (read timeout=10)")
        return oid

    def place_gtt(self, **kw):
        RELAY["calls"].append(("place_gtt", kw))
        if RELAY["mode"] == "timeout":
            raise requests.exceptions.ReadTimeout("Read timed out. (read timeout=10)")
        a = RELAY["gtt_answer"]
        return a if a is not None else {"trigger_id": 700}

    def cancel_gtt(self, trigger_id):
        RELAY["calls"].append(("cancel_gtt", trigger_id))

    def cancel_order(self, variety, order_id):
        RELAY["calls"].append(("cancel_order", variety, order_id))


ZE.RelayClient = Relay


def setup(relay=False, ready=True, gate=False, lot=None):
    global K
    K = Kite()
    LOG.clear()
    RELAY.update(mode="ok", calls=[], gtt_answer=None)
    CLK.step = 0.0
    cfg = {"relays": [{"url": "http://A", "host": "A", "secret": "s", "is_primary": True}]} if relay else None
    ZE._load_relay_config = lambda: cfg
    bm = types.SimpleNamespace(is_trade_ready=lambda: ready, refresh=lambda: None,
                               get_trade_kite=lambda: K, get_data_kite=lambda: K)
    ex = ZE.ZerodhaOrderExecutor(bm)
    if not gate:
        ex._ensure_trading_enabled = lambda: None
    if lot is not None:
        ex._get_lot_size = lambda kite, symbol, qty=None: lot
    ex._gtt_ltp = lambda symbol, last_price=None: 100.0
    return ex


def reset_lots(done=True):
    ZE._LOT_CACHE.clear()
    ZE._LOT_SRC.clear()
    if done:
        ZE._LOT_CSV_DONE.set()
    else:
        ZE._LOT_CSV_DONE.clear()


CSV_ROWS = [
    "exchange,tradingsymbol,lot_size,name",
    "NSE,RELIANCE,1,RELIANCE",            # not F&O: skipped (and the rows after it still read)
    "NFO,BADLOT,abc,NIFTY",               # unreadable lot: skipped
    "NFO,NIFTYA,75,NIFTY",
    "NFO,ZEROLOT,0,NIFTY",                # lot 0: never cached
    "NFO,NOLOT,,NIFTY",                   # no lot: never cached
    "NFO,NIFTYB,65,Łódź index",           # a non-ASCII name
    "BFO,SENSEXC,20,SENSEX",
    "NFO,NIFTYA,99,NIFTY",                # duplicate: the first value stays
]


def write_csv(name="instruments.csv", rows=CSV_ROWS):
    d = tempfile.mkdtemp(dir=TMP)
    p = Path(d) / name
    p.write_text("\n".join(rows) + "\n", encoding="utf-8")
    return p


def raises(fn):
    try:
        fn()
    except Exception as e:
        return e
    return None


# ── TC-EXEC-0366 ──────────────────────────────────────────────────────────────
def t_fo_exchange():
    for sym, want in (("SENSEX24D2080000CE", "BFO"), ("BANKEX24D2060000PE", "BFO"), (S, "NFO")):
        ex = setup(lot=20)
        ex.place_market_sell(sym, 20, price=100.0)
        got = K.sent[-1]["exchange"] if K.sent else None
        check(f"{sym[:6]} option: the sell goes out on {want}", got == want, f"exchange={got}")


# ── TC-EXEC-0367 ──────────────────────────────────────────────────────────────
def t_csv_load():
    setup()
    reset_lots(done=False)
    p = write_csv()
    CLK.step = 2.0
    n = ZE._load_lot_sizes_from_csv(p)
    CLK.step = 0.0
    check("local list: 3 F&O lot sizes added (NSE row, bad / 0 / empty lots and the duplicate skipped)",
          n == 3 and dict(ZE._LOT_CACHE) == {"NIFTYA": 75, "NIFTYB": 65, "SENSEXC": 20},
          f"n={n} cache={dict(ZE._LOT_CACHE)}")
    check("…each marked as coming from the local list",
          dict(ZE._LOT_SRC) == {"NIFTYA": "csv", "NIFTYB": "csv", "SENSEXC": "csv"}, str(ZE._LOT_SRC))
    check("…count and time logged",
          "[ZERODHA][LOT_SIZE] 3 F&O lot sizes loaded from instruments.csv in 2000 ms" in LOG, str(LOG))
    n2 = ZE._load_lot_sizes_from_csv(p)
    check("…read once: a second call adds 0 and changes nothing",
          n2 == 0 and ZE._LOT_CACHE["NIFTYA"] == 75 and ZE._LOT_CSV_DONE.is_set(), f"n2={n2}")
    reset_lots()


# ── TC-EXEC-0368 ──────────────────────────────────────────────────────────────
def t_csv_utf8_on_ascii_machine():
    setup()
    reset_lots(done=False)
    p = write_csv()
    # a machine whose default text encoding is ASCII (POSIX "C" locale on a bare server)
    ZE.open = lambda f, *a, encoding=None, **k: builtins.open(f, *a, encoding=encoding or "ascii", **k)
    try:
        n = ZE._load_lot_sizes_from_csv(p)
    finally:
        del ZE.open
    check("ASCII-default machine: the list (with a non-ASCII name) is still read as UTF-8",
          n == 3 and ZE._LOT_CACHE.get("NIFTYB") == 65, f"n={n} log={LOG[-1:]}")
    reset_lots()


# ── TC-EXEC-0369 ──────────────────────────────────────────────────────────────
def t_csv_unreadable():
    setup()
    reset_lots(done=False)
    d = tempfile.mkdtemp(dir=TMP)           # a folder where the file should be
    n = ZE._load_lot_sizes_from_csv(Path(d))
    line = LOG[-1] if LOG else ""
    check("unreadable local list: 0 added, logged as unreadable with the error, warm-up marked done",
          n == 0 and line.startswith("[ZERODHA][LOT_SIZE] local list unreadable (")
          and line.endswith(") — Kite download on demand") and ZE._LOT_CSV_DONE.is_set(), line)
    reset_lots()


# ── TC-EXEC-0370 ──────────────────────────────────────────────────────────────
def t_warm_thread():
    started = []

    class RecThread(threading.Thread):
        def start(self):
            started.append(self)
            super().start()

    real_threading, real_path = ZE.threading, ZE._LOT_CSV_PATH
    ZE.threading = types.SimpleNamespace(Thread=RecThread)
    ZE._LOT_CSV_PATH = write_csv()
    try:
        reset_lots(done=False)
        setup()
        th = started[0] if started else None
        if th:
            th.join(5)
        check("new executor, lot sizes not loaded yet: ONE warm-up thread, daemon, named lot-size-warm",
              len(started) == 1 and th.daemon is True and th.name == "lot-size-warm",
              f"threads={[(t.name, t.daemon) for t in started]}")
        check("…and it loads the local list", ZE._LOT_CACHE.get("NIFTYA") == 75 and ZE._LOT_CSV_DONE.is_set(),
              str(dict(ZE._LOT_CACHE)))
        setup()
        check("…a second executor once it is loaded: no thread", len(started) == 1, f"threads={len(started)}")
    finally:
        ZE.threading, ZE._LOT_CSV_PATH = real_threading, real_path
        reset_lots()


# ── TC-EXEC-0371 ──────────────────────────────────────────────────────────────
def t_lot_from_csv_before_warmup():
    real_path = ZE._LOT_CSV_PATH
    ZE._LOT_CSV_PATH = write_csv()
    try:
        ex = setup()
        reset_lots(done=False)
        try:
            v = ex._get_lot_size(K, "NIFTYA", 150)
        except Exception as e:
            v = e
        check("first order before the warm-up ran: lot from the local list, no Kite download",
              v == 75 and K.inst_calls == [], f"lot={v!r} kite downloads={K.inst_calls}")
    finally:
        ZE._LOT_CSV_PATH = real_path
        reset_lots()


KITE_BFO = [
    {"tradingsymbol": "BAD", "lot_size": "abc"},       # unreadable: skipped, the rest still read
    {"tradingsymbol": "SENSEXA", "lot_size": 20},
    {"tradingsymbol": "SENSEXB", "lot_size": 10},
    {"tradingsymbol": "ZERO", "lot_size": 0},
    {"tradingsymbol": "NOLOT"},
    {"tradingsymbol": None, "lot_size": 5},
    {"tradingsymbol": "ONE", "lot_size": 1},
]


# ── TC-EXEC-0372 ──────────────────────────────────────────────────────────────
def t_lot_from_kite():
    ex = setup()
    reset_lots()
    K.inst = {"BFO": KITE_BFO}
    K.inst_cost = 3.0
    v = ex._get_lot_size(K, "SENSEXB", 10)
    check("SENSEX symbol not known locally: the BFO list is downloaded, lot 10",
          v == 10 and K.inst_calls == ["BFO"], f"lot={v} calls={K.inst_calls}")
    check("…only rows with a symbol and a lot above 0 cached (lot 1 included)",
          dict(ZE._LOT_CACHE) == {"SENSEXA": 20, "SENSEXB": 10, "ONE": 1}
          and set(ZE._LOT_SRC.values()) == {"kite"}, str(dict(ZE._LOT_CACHE)))
    check("…count and time logged",
          "[ZERODHA][LOT_SIZE] BFO list downloaded for SENSEXB in 3000 ms — 3 symbols cached" in LOG, str(LOG))
    reset_lots()


# ── TC-EXEC-0373 ──────────────────────────────────────────────────────────────
def t_lot_kite_errors():
    ex = setup()
    reset_lots()
    K.inst_raise = "boom"
    e = raises(lambda: ex._get_lot_size(K, "SENSEXB", 10))
    check("Kite list download fails: raised with the symbol and the error",
          str(e) == "INSTRUMENT_FETCH_FAILED SYMBOL=SENSEXB ERR=boom", repr(e))
    K.inst_raise = None
    K.inst = {"BFO": KITE_BFO}
    e = raises(lambda: ex._get_lot_size(K, "SENSEXZ", 10))
    check("symbol not in Kite's list: LOT_SIZE_NOT_FOUND with the symbol",
          str(e) == "LOT_SIZE_NOT_FOUND SYMBOL=SENSEXZ", repr(e))
    reset_lots()


# ── TC-EXEC-0374 ──────────────────────────────────────────────────────────────
def t_lot_revision():
    ex = setup()
    reset_lots(done=False)
    ZE._load_lot_sizes_from_csv(write_csv())          # NIFTYA = 75 locally
    e = raises(lambda: ex._get_lot_size(K, "NIFTYA", 65))
    check("qty 65 vs local lot 75: checked with Kite, which does not list it → refused, local lot NOT trusted",
          str(e) == "LOT_SIZE_NOT_FOUND SYMBOL=NIFTYA" and K.inst_calls == ["NFO"], repr(e))
    check("…logged as a verification",
          any("NIFTYA: qty 65 is not a multiple of the local lot 75 — verifying with Kite" in m for m in LOG))
    K.inst = {"NFO": [{"tradingsymbol": "NIFTYA", "lot_size": 65}]}
    v = ex._get_lot_size(K, "NIFTYA", 65)
    check("…Kite lists the revised lot 65: used", v == 65, f"lot={v}")
    reset_lots()


# ── TC-EXEC-0375 ──────────────────────────────────────────────────────────────
@ZE._order_timed
def _timed_op(ex, with_lot=True, fail=False):
    CLK.t += 1.0                                   # pricing work
    if with_lot:
        ex._get_lot_size(K, "SENSEXB", 10)          # a 2 s Kite download
    else:
        CLK.t += 2.0

    def direct():
        CLK.t += 2.0                               # the broker takes 2 s
        if fail:
            raise RuntimeError("rejected")
        return "OID9"
    return ex._relay_call(relay_fn=None, direct_fn=direct, op_name="CANCEL_ORDER", symbol="SENSEXB")


def t_latency_line():
    ex = setup()
    reset_lots()
    K.inst = {"BFO": KITE_BFO}
    K.inst_cost = 2.0
    LOG.clear()
    _timed_op(ex)
    lat = [m for m in LOG if m.startswith("[ZERODHA][LAT]")]
    check("latency line: lot 2000 ms, price 1000 ms, send 2000 ms, total 5000 ms",
          lat == ["[ZERODHA][LAT] CANCEL_ORDER SENSEXB lot=2000ms price=1000ms send=2000ms total=5000ms"], str(lat))
    LOG.clear()
    _timed_op(ex, with_lot=False)
    lat = [m for m in LOG if m.startswith("[ZERODHA][LAT]")]
    check("…no lot lookup in this order: no lot= part, price is all the time before the send",
          lat == ["[ZERODHA][LAT] CANCEL_ORDER SENSEXB price=3000ms send=2000ms total=5000ms"], str(lat))
    LOG.clear()
    e = raises(lambda: _timed_op(ex, with_lot=False, fail=True))
    lat = [m for m in LOG if m.startswith("[ZERODHA][LAT]")]
    check("…the order failed: the line ends FAILED and the error still reaches the caller",
          str(e) == "rejected"
          and lat == ["[ZERODHA][LAT] CANCEL_ORDER SENSEXB price=3000ms send=2000ms total=5000ms FAILED"], str(lat))
    reset_lots()


# ── TC-EXEC-0376 / 12 ─────────────────────────────────────────────────────────
class _Resp:
    def __init__(self, status, body, text=""):
        self.status_code, self.ok, self._b, self.text = status, 200 <= status < 300, body, text

    def json(self):
        if isinstance(self._b, Exception):
            raise self._b
        return self._b


def _with_wire(answer):
    sent = []
    real = ZE.requests

    def post(url, json=None, headers=None, timeout=None):
        sent.append(("POST", url, dict(json or {}), dict(headers or {})))
        return answer

    def delete(url, params=None, headers=None, timeout=None):
        sent.append(("DELETE", url, dict(params or {}), dict(headers or {})))
        return answer
    ZE.requests = types.SimpleNamespace(post=post, delete=delete, exceptions=requests.exceptions)
    return sent, real


def t_relay_answers():
    e = raises(lambda: ZE._raise_relay_error("/relay/place_order", _Resp(422, {"kite_exception": "InputException"})))
    check("broker rejection with no error text: 'InputException: ' (nothing made up)",
          isinstance(e, ZE.RelayBrokerRejection) and str(e) == "InputException: ", repr(e))
    e = raises(lambda: ZE._raise_relay_error("/relay/place_order", _Resp(
        502, {"kite_exception": "InputException",
              "error": "Insufficient funds. Learn more - https://support.zerodha.com/x"})))
    check("…Kite's text, without its Learn-more link", str(e) == "InputException: Insufficient funds", repr(e))
    e = ZE.RelayBrokerRejection("", "Order blocked by RMS")
    check("a rejection with no exception name is just the message", str(e) == "Order blocked by RMS", str(e))
    txt = "Xtreme price band breached for MAX"
    check("broker text that starts / ends with X is kept whole", ZE._clean_broker_text(txt) == txt,
          ZE._clean_broker_text(txt))


def t_relay_wire():
    sent, real = _with_wire(_Resp(200, {"order_id": 42}))
    try:
        rc = REAL_RC("http://RELAY-BOX/", "sek", "k", "t")
        oid = rc.place_order(tradingsymbol=S)
        rc.cancel_gtt(5)
    finally:
        ZE.requests = real
    sent2, real = _with_wire(_Resp(422, {"kite_exception": "InputException", "error": "Xtreme price"}))
    try:
        e = raises(lambda: REAL_RC("http://RELAY-BOX", "sek", "k", "t").place_order(tradingsymbol=S))
    finally:
        ZE.requests = real
    check("relay base URL keeps its host and drops only the trailing slash",
          [s[1] for s in sent] == ["http://RELAY-BOX/relay/place_order", "http://RELAY-BOX/relay/gtt/5"],
          str([s[1] for s in sent]))
    check("…every call carries Authorization: Bearer <secret>",
          all(s[3] == {"Authorization": "Bearer sek"} for s in sent), str([s[3] for s in sent]))
    check("…the order id comes back as text", oid == "42", repr(oid))
    check("…a broker rejection through the wire keeps Kite's text", str(e) == "InputException: Xtreme price", repr(e))


# ── TC-EXEC-0378 ──────────────────────────────────────────────────────────────
def t_trading_gate():
    real = GL.load_global_config
    try:
        GL.load_global_config = lambda: {}
        ex = setup(gate=True, lot=65)
        # ── PAUSE_EXITS_20261224 ── (DEF-243) a buy; the GTT used to be refused too
        e = raises(lambda: ex.place_buy(S, 0, 65, price=100.0))
        check("config without trade_on: trading is OFF — a buy is refused with its message, nothing sent",
              isinstance(e, ZE.TradingDisabledError) and str(e) == "TRADING_DISABLED (executor gate)"
              and not K.sent, repr(e))
        gid = ex.place_gtt_tp_only_long(S, 65, 120.0)
        check("…a GTT on a leg already held is still placed", gid == "901" and len(K.gtt_sent) == 1, repr(gid))
        GL.load_global_config = lambda: {"trade_on": True}
        ex = setup(gate=True, lot=65)
        out = ex.place_buy(S, 0, 65, price=100.0)
        check("…trade_on true: the buy is sent", len(K.sent) == 1, repr(out))
    finally:
        GL.load_global_config = real


# ── TC-EXEC-0379 ──────────────────────────────────────────────────────────────
def t_unclear_logged():
    ex = setup(relay=True, lot=65)
    RELAY["mode"] = "timeout"

    def no_thread(fn, name):
        raise RuntimeError("no thread")
    ZE._start_bg = no_thread
    try:
        e = raises(lambda: ex.place_gtt_sl_only_short(S, 65, 140.0))
    finally:
        ZE._start_bg = lambda fn, name: None
    check("GTT answer lost, not at the broker, one relay: RelayUnavailableError",
          isinstance(e, ZE.RelayUnavailableError), repr(e))
    check("…the lookup is logged with the relay and the error type",
          any(m.startswith(f"[ORDER_ONCE][GTT_SL_ONLY_SHORT] {S} via A: outcome UNCLEAR (ReadTimeout)") for m in LOG),
          str([m for m in LOG if "UNCLEAR" in m]))
    check("…a late-arrival watch that cannot start is logged with its error",
          "[ORDER_ONCE][WATCH_ERR] RuntimeError('no thread')" in LOG, str([m for m in LOG if "WATCH" in m]))


# ── TC-EXEC-0380 ──────────────────────────────────────────────────────────────
def t_slippage_unavailable():
    ex = setup(relay=True)
    RELAY["mode"] = "timeout_after_send"
    saved = sys.modules.get("app.slippage.slip_store")
    sys.modules["app.slippage.slip_store"] = None          # import fails
    try:
        oid = ex.place_limit_buy(S, 65, 100.0)
    except Exception as e:
        oid = e
    finally:
        sys.modules["app.slippage.slip_store"] = saved
    check("slippage module unavailable, answer lost after the send: the order at the broker is found by its tag",
          oid == "O1" and len(K.book) == 1, repr(oid))


# ── TC-EXEC-0381 ──────────────────────────────────────────────────────────────
def t_gtt_qty_one():
    ex = setup(lot=1)
    out = {}
    for name, fn in (("oco", lambda: ex.place_gtt_oco(S, 1, 90.0, 110.0)),
                     ("sl_only_long", lambda: ex.place_gtt_sl_only_long(S, 1, 90.0)),
                     ("sl_only_short", lambda: ex.place_gtt_sl_only_short(S, 1, 110.0)),
                     ("tp_only_long", lambda: ex.place_gtt_tp_only_long(S, 1, 110.0))):
        try:
            out[name] = fn()
        except Exception as e:
            out[name] = e
    check("lot 1: every GTT builder accepts qty 1",
          all(isinstance(v, str) for v in out.values()) and len(K.gtt_sent) == 4, str(out))


# ── TC-EXEC-0382 ──────────────────────────────────────────────────────────────
def _all_gtts(ex):
    out = []
    for fn in (lambda: ex.place_gtt_oco(S, 65, 90.0, 110.0), lambda: ex.place_gtt_sl_only_long(S, 65, 90.0),
               lambda: ex.place_gtt_sl_only_short(S, 65, 110.0), lambda: ex.place_gtt_tp_only_long(S, 65, 110.0)):
        try:
            out.append(fn())
        except Exception as e:
            out.append(e)
    return out


def t_gtt_answer_shapes():
    ex = setup(lot=65)
    K.gtt_answer = 77
    got = _all_gtts(ex)
    check("direct: a bare id answer is the GTT id (all four builders)", got == ["77"] * 4, str(got))
    odd = {"status": "success"}
    K.gtt_answer = odd
    got = _all_gtts(ex)
    check("direct: an answer without trigger_id is passed on whole, never the id 'None'",
          got == [str(odd)] * 4, str(got))
    ex = setup(relay=True, lot=65)
    RELAY["gtt_answer"] = odd
    got = _all_gtts(ex)
    check("relay: an answer without trigger_id is passed on whole, never the id 'None'",
          got == [str(odd)] * 4, str(got))
    RELAY["gtt_answer"] = 78
    got = _all_gtts(ex)
    check("relay: a bare id answer is the GTT id", got == ["78"] * 4, str(got))


# ── TC-EXEC-0383 ──────────────────────────────────────────────────────────────
def t_cancel_gtt():
    ex = setup(ready=False)
    e = raises(lambda: ex.cancel_gtt("123"))
    check("cancel_gtt, broker not ready: BROKER_NOT_READY_FOR_GTT_CANCEL",
          str(e) == "BROKER_NOT_READY_FOR_GTT_CANCEL", repr(e))
    ex = setup(relay=True)
    ex.cancel_gtt("123")
    check("cancel_gtt via relay: id sent as a number", RELAY["calls"] == [("cancel_gtt", 123)], str(RELAY["calls"]))
    check("…logged as CANCEL_GTT, with no made-up symbol",
          "[RELAY][CANCEL_GTT]  - SUCCESS via A" in LOG and "[ZERODHA-GTT-CANCELLED] GTT_ID=123" in LOG,
          str(LOG))


# ── TC-EXEC-0384 ──────────────────────────────────────────────────────────────
def t_cancel_order_variety():
    ex = setup(relay=True)
    ex.cancel_order("O5", "SYM")
    check("cancel_order via relay: variety regular, the order id",
          RELAY["calls"] == [("cancel_order", "regular", "O5")], str(RELAY["calls"]))


# ── TC-EXEC-0385 ──────────────────────────────────────────────────────────────
def t_not_ready_messages():
    ex = setup(ready=False)
    e = raises(lambda: ex.get_basket_margin([{"symbol": S, "qty": 65, "transaction_type": "SELL"}]))
    check("margin check, broker not ready: BROKER_NOT_READY_FOR_MARGIN", str(e) == "BROKER_NOT_READY_FOR_MARGIN",
          repr(e))
    e = raises(lambda: ex.place_limit_buy(S, 65, 100.0))
    check("limit buy, broker not ready: its own message", str(e) == "place_limit_buy: no trade kite", repr(e))


# ── TC-EXEC-0386 ──────────────────────────────────────────────────────────────
def t_order_fill_no_message():
    ex = setup()
    K.book.append({"order_id": "O7", "status": "COMPLETE", "average_price": 101.5,
                   "filled_quantity": 65, "pending_quantity": 0})
    f = ex.get_order_fill("O7")
    check("order fill with no broker text: status_message is empty",
          f["found"] and f["status_message"] == "" and f["avg_price"] == 101.5, str(f))


# ── TC-EXEC-0387 ──────────────────────────────────────────────────────────────
def t_get_orders_poll():
    ex = setup()
    seen = []
    real = IG.observe, IG.start_poll
    IG.observe = lambda orders, now=None: seen.append(("observe", len(orders)))
    IG.start_poll = lambda reader: seen.append(("poll", reader))
    try:
        ex.get_orders()
    finally:
        IG.observe, IG.start_poll = real
    polls = [x[1] for x in seen if x[0] == "poll"]
    check("get_orders: the book is shown to the instance guard, which polls with this executor's reader",
          ("observe", 0) in seen and len(polls) == 1 and polls[0] == ex.get_orders, str(seen))


# ── TC-EXEC-0388..26 ──────────────────────────────────────────────────────────
def t_verify_default_retries():
    ex = setup()
    K.gtts = [{"id": 21, "status": "active"}]
    ok = ex.cancel_gtt_verified("21")
    check("delete ack'd but GTT stays active: default = 5 attempts, then False",
          ok is False and len(K.deleted) == 5
          and "[GTT_VERIFY][CRITICAL] GTT_ID=21 STILL ARMED after 5 attempts" in LOG, f"deletes={len(K.deleted)}")
    check("…each attempt logged STILL_ARMED",
          "[GTT_VERIFY] STILL_ARMED GTT_ID=21 attempt=0 — retrying" in LOG, str(LOG[:4]))


def t_verify_unknown_status():
    ex = setup()
    K.gtts = [{"id": 31, "status": None}]
    ok = ex.cancel_gtt_verified("31", retries=0)
    check("GTT listed with no status: never confirmed gone (False)", ok is False
          and not any("CONFIRMED_GONE" in m for m in LOG), str(LOG))
    check("…and read again at every check of the window (4 reads)", K.gtt_reads == 4, f"reads={K.gtt_reads}")


def t_verify_unreadable():
    ex = setup()
    K.gtt_raise = True
    t0 = CLK.t
    ok = ex.cancel_gtt_verified("41", retries=2)
    check("GTT list unreadable: False after 3 attempts, the full 1.5 s window each",
          ok is False and abs(CLK.t - t0 - 4.5) < 1e-6, f"waited={CLK.t - t0}")
    check("…each attempt logged UNVERIFIED (not STILL_ARMED)",
          "[GTT_VERIFY] UNVERIFIED GTT_ID=41 attempt=0 — GTT list unreadable (session / token / network) — retrying"
          in LOG and not any("STILL_ARMED" in m for m in LOG), str(LOG[:3]))
    check("…final line counts the attempts",
          "[GTT_VERIFY][CRITICAL] GTT_ID=41 NOT VERIFIED after 3 attempts — GTT list unreadable; "
          "treating it as STILL ARMED" in LOG, str(LOG[-1:]))


def t_verify_confirm_time():
    ex = setup()
    K.gtt_script = [[{"id": 51, "status": "active"}], []]
    ok = ex.cancel_gtt_verified("51")
    check("gone on the 2nd check: confirmed with the real time waited (0.60 s)",
          ok is True and "[GTT_VERIFY] CONFIRMED_GONE GTT_ID=51 status=missing attempt=0 after 0.60s" in LOG,
          str(LOG))


# ── TC-EXEC-0392 ──────────────────────────────────────────────────────────────
def t_find_gtts_like():
    ex = setup()
    want = {"tradingsymbol": S, "trigger_values": [140.0], "orders": [{"quantity": 65}]}
    K.gtts = [{"id": 61, "status": "active", "condition": {"tradingsymbol": S, "trigger_values": [140.001]},
               "orders": [{"quantity": 65}]}]
    got = ex._find_gtts_like(want)
    check("GTT lookup: broker trigger 140.001 is our 140.00 (compared to the paisa)", got == ["61"], str(got))
    K.gtts = [{"id": 62, "status": "active", "condition": {"tradingsymbol": S, "trigger_values": [140.0]},
               "orders": [{}]}]
    got = ex._find_gtts_like(dict(want, orders=[{"quantity": 1}]))
    check("…a GTT whose order shows no quantity is not taken for our qty-1 GTT", got == [], str(got))


TESTS = (t_fo_exchange, t_csv_load, t_csv_utf8_on_ascii_machine, t_csv_unreadable, t_warm_thread,
         t_lot_from_csv_before_warmup, t_lot_from_kite, t_lot_kite_errors, t_lot_revision, t_latency_line,
         t_relay_answers, t_relay_wire, t_trading_gate, t_unclear_logged, t_slippage_unavailable,
         t_gtt_qty_one, t_gtt_answer_shapes, t_cancel_gtt, t_cancel_order_variety, t_not_ready_messages,
         t_order_fill_no_message, t_get_orders_poll, t_verify_default_retries, t_verify_unknown_status,
         t_verify_unreadable, t_verify_confirm_time, t_find_gtts_like)


if __name__ == "__main__":
    try:
        for fn in TESTS:
            try:
                fn()
            except Exception as e:
                import traceback
                traceback.print_exc()
                FAILS.append(f"{fn.__name__}: {e!r}")
    finally:
        shutil.rmtree(TMP, ignore_errors=True)
    if FAILS:
        print(f"\n{len(FAILS)} FAILED: {FAILS}")
        sys.exit(1)
    print("\nALL ZERODHA MUTKILL ORDERS CHECKS PASSED")
