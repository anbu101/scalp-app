# backend/app/engine/ha_options/test_ha_live_orders.py
#
# ── HA_LIVE_ORDERS_20261217 ── (DEF-207, TD-268) Harbor (HA_V1) sends its LIVE
# orders through the StrategyExecutor facade every strategy is given, never
# through executor internals. Before: the buy and the exit sell read
# executor.broker_manager (the router has none) and called
# executor._relay_call (the facade refuses any name that starts with "_"),
# so every LIVE buy was refused as "trade session not ready" and every exit
# sell failed; FLAT_GUARD could never read the broker either.
# The real chain is driven: HATradeManager → StrategyExecutor → ExecutionRouter
# → ZerodhaOrderExecutor → a raw Kite fake that records every call it gets.
#   TC-HA-0001  the facade has no _relay_call and no broker_manager: HA's old
#               order path could not work through it
#   TC-HA-0002  a LIVE buy reaches the broker: one LIMIT BUY, NRML, NFO, at HA's
#               limit (LTP × 1.03 on the 0.05 tick), tagged; monitored and booked
#   TC-HA-0003  …through the facade's public place_buy(symbol=, qty=, price=), the
#               call the open-order guard checks; the account is pinned as for an order
#   TC-HA-0004  the fill is confirmed and the TP backstop GTT placed through the facade
#   TC-HA-0005  an SL exit sells through place_market_sell: one LIMIT SELL, NRML, at
#               the REST price × 0.97; the TP GTT is cancelled first; the trade
#               closes with the sell's order id and fill
#   TC-HA-0006  FLAT_GUARD reads the broker through the facade: a book already flat
#               (the TP GTT fired) → no sell, never a naked short; closed as
#               <reason>_FLAT at the broker's own exit price, with an alert
#   TC-HA-0007  FLAT_GUARD: positions unreadable → the sell still goes
#   TC-HA-0008  exit back-off kept: a sell the broker refuses is counted, not resent
#               inside the cooldown, resent after it; 5 in a row → halted, alert and
#               page, no more sells
#   TC-HA-0009  a buy the broker refuses → no position, BUY_FAIL + DEAD_ENTRY alert
#   TC-HA-0010  Trading switch OFF → the entry is refused, nothing sent; the exit still
#               goes, and so does a retry (PAUSE_EXITS_20261224, DEF-243)
#   TC-HA-0011  no executor → refused before any order (NO_EXECUTOR), as before
#   TC-HA-0012  ha_trade_manager.py reaches no private executor name and no
#               broker_manager
#   TC-HA-0013  the open-order guard (OPEN_GUARD_20261217): a contract another
#               strategy is short → HA's own check refuses its buy before the facade
#               is called (an in-app alert, no page); a free one goes and is claimed
#   TC-HA-0028  the holdings cannot be read → nothing is sent, an alert and one page
#               (the trade is lost), never a second page that day
# Run:  cd backend && PYTHONPATH=$PWD python3 app/engine/ha_options/test_ha_live_orders.py
import ast
import atexit
import json
import os
import shutil
import sys
import tempfile
import types
import uuid
from pathlib import Path

# A throw-away HOME before anything of the app loads: config, pin, DB and logs
# all resolve under it, never under the real ~/.scalp-app.
HOME = tempfile.mkdtemp(prefix="ha_live_orders_")
atexit.register(shutil.rmtree, HOME, True)
os.environ["HOME"] = HOME
os.environ["USERPROFILE"] = HOME
for _k in ("SCALP_APP_HOME", "DB_PATH", "SCALP_DATA_DIR", "SCALP_LOG_DIR", "SCALP_STATE_DIR",
           "SCALP_CONFIG_DIR", "SCALP_ZERODHA_DIR"):
    os.environ.pop(_k, None)
APP = Path(HOME) / ".scalp-app"
(APP / "strategies").mkdir(parents=True)
(APP / "strategies" / "HA_V1.json").write_text(json.dumps({"trade_execution_mode": "LIVE"}))

BACKEND = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(BACKEND))

import app.execution.zerodha_executor as ZE                      # noqa: E402
import app.execution.strategy_executor as SE                     # noqa: E402
from app.execution.execution_router import ExecutionRouter       # noqa: E402
import app.engine.ha_options.ha_trade_manager as HTM             # noqa: E402
from app.execution.testkit_fake_kite import isolate              # noqa: E402

SENT = isolate()                     # audit, alerts, Telegram → lists; app.db → a temp file
from app.db.sqlite import get_conn                               # noqa: E402
from app.db.migrations.runner import run_migrations              # noqa: E402
from app.db.trades_repo import insert_trade                      # noqa: E402

run_migrations(get_conn())
ZE._load_relay_config = lambda: None                             # direct to the (fake) Kite

FAILS = []
SYM = "NIFTY26D2325900CE"
LOT = 65


def check(name, cond, detail=""):
    print(f"[{'ok  ' if cond else 'MISS'}] {name}" + (f"\n         -> {detail}" if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


def trading(on: bool):
    (APP / "global_config.json").write_text(json.dumps({"trade_on": bool(on)}))


class RawKite:
    """The KiteConnect calls ZerodhaOrderExecutor makes, answered and recorded."""
    VARIETY_REGULAR, EXCHANGE_NFO, ORDER_TYPE_LIMIT = "regular", "NFO", "LIMIT"
    TRANSACTION_TYPE_BUY, TRANSACTION_TYPE_SELL = "BUY", "SELL"
    PRODUCT_NRML, PRODUCT_MIS, GTT_TYPE_SINGLE = "NRML", "MIS", "single"
    api_key, access_token = "k", "t"

    def __init__(self, px):
        self.px = dict(px)
        self.book = []                    # every order in the book (the app's and others')
        self.app_orders = []              # place_order kwargs as sent by the app
        self.attempts = 0                 # place_order calls, refused ones included
        self.net = {}
        self.gtts = {}
        self.events = []                  # ("order", side, oid) / ("gtt_delete", id) in order
        self.refuse = None                # text: the broker says no to place_order
        self.positions_down = False

    def place_order(self, **kw):
        self.attempts += 1
        if self.refuse:
            raise RuntimeError(self.refuse)
        oid = f"K{len(self.book) + 1}"
        self.app_orders.append(dict(kw))
        self._fill(oid, kw["tradingsymbol"], kw["transaction_type"], int(kw["quantity"]),
                   float(kw["price"]), tag=kw.get("tag", ""))
        self.events.append(("order", kw["transaction_type"], oid))
        return oid

    def _fill(self, oid, sym, side, qty, price, tag=""):
        self.book.append(dict(order_id=oid, tradingsymbol=sym, transaction_type=side,
                              quantity=qty, price=price, status="COMPLETE",
                              filled_quantity=qty, pending_quantity=0,
                              average_price=price, tag=tag))
        self.net[sym] = self.net.get(sym, 0) + (qty if side == "BUY" else -qty)

    def orders(self):
        return [dict(o) for o in self.book]

    def positions(self):
        if self.positions_down:
            raise RuntimeError("positions: 504 gateway timeout")
        return {"net": [{"tradingsymbol": s, "quantity": q} for s, q in self.net.items()]}

    def ltp(self, *keys):
        return {k: {"last_price": self.px[k.split(":", 1)[1]]}
                for k in keys if k.split(":", 1)[1] in self.px}

    def place_gtt(self, **kw):
        gid = 900 + len(self.gtts) + 1
        self.gtts[gid] = dict(kw, id=gid, status="active")
        return {"trigger_id": gid}

    def get_gtts(self):
        return [dict(g) for g in self.gtts.values()]

    def delete_gtt(self, gid):
        self.gtts.pop(int(gid), None)
        self.events.append(("gtt_delete", int(gid)))


CALLS = []          # (router method, args, kwargs) as the facade called them
WATCH = ("place_buy", "place_market_sell", "resolve_ltp", "get_open_positions_or_none",
         "place_gtt_tp_only_long", "cancel_gtt_verified", "get_order_fill",
         "get_last_avg_price", "get_orders")


class SpyRouter(ExecutionRouter):
    """The real ExecutionRouter; notes each public call the facade makes on it."""


def _spy(name):
    real = getattr(ExecutionRouter, name)

    def f(self, *a, **k):
        CALLS.append((name, a, dict(k)))
        return real(self, *a, **k)
    f.__name__ = name
    return f


for _n in WATCH:
    setattr(SpyRouter, _n, _spy(_n))


class Sig:
    def __init__(self):
        self.exits = []

    def notify_exit(self, side):
        self.exits.append(side)


class Rig:
    PX = 87.35                        # HA's limit: 87.35 × 1.03 = 89.9705 → 89.95

    def __init__(self, on=True):
        trading(on)
        self.k = RawKite({SYM: self.PX})
        bm = types.SimpleNamespace(is_trade_ready=lambda: True, refresh=lambda: None,
                                   get_trade_kite=lambda: self.k, get_data_kite=lambda: self.k)
        self.zx = ZE.ZerodhaOrderExecutor(bm)
        self.zx._instrument_cache[SYM] = LOT             # the real lot check, no download
        self.zx._GTT_VERIFY_GAPS = (0.0,)                 # verify the GTT cancel at once
        self.pin = Path(tempfile.mkdtemp(prefix="ha_pin_", dir=HOME)) / "active_broker.json"
        self.ex = SE.StrategyExecutor("HA_V1", build=lambda b: SpyRouter(self.zx),
                                      resolve=lambda: "ZERODHA", is_open=lambda: 0,
                                      pin_path=self.pin)
        self.sig = Sig()
        self.m = HTM.HATradeManager(strategy_id="HA_V1", trade_mode="LIVE", executor=self.ex,
                                    signal_engine=self.sig,
                                    config={"risk_reward_ratio": 2.0,
                                            "quantity": {"lots": 1, "lot_size": LOT}})
        self.spawned = []
        self.m._spawn_fill_confirm = lambda *a: self.spawned.append(a)
        get_conn().execute("DELETE FROM trades")         # one open trade per slot: start empty
        CALLS.clear()
        for v in SENT.values():
            if isinstance(v, list):
                v.clear()

    def enter(self, px=None):
        ltp = px or self.PX
        return self.m._enter_live(SYM, "CE", entry_ltp=ltp, sl_price=round(ltp - 7, 2),
                                  tp_price=round(ltp + 14, 2), qty=LOT)

    def sells(self):
        return [o for o in self.k.app_orders if o["transaction_type"] == "SELL"]

    def calls(self, name):
        return [c for c in CALLS if c[0] == name]


def seed(r, confirmed=True):
    """An open HA LIVE position as _enter_live leaves it (order E1 filled at 89.95),
    put in place directly so the exit path is tested on its own."""
    r.k._fill("E1", SYM, "BUY", LOT, 89.95)
    tid = str(uuid.uuid4())
    insert_trade(trade_id=tid, strategy_id="HA_V1", slot="CE", symbol=SYM, token=0,
                 entry_price=89.95, qty=LOT, buy_order_id="E1", sl_price=80.35,
                 tp_price=101.35, tp_mode="GTT")
    r.m._live["CE"] = HTM._LiveTrade(trade_id=tid, symbol=SYM, side="CE", qty=LOT,
                                     entry_price=89.95, sl_price=80.35, tp_price=101.35,
                                     entry_order_id="E1", fill_confirmed=confirmed)
    return r.m._live["CE"]


def st(t):
    """_LiveTrade has __slots__ (no vars())."""
    return {n: getattr(t, n, None) for n in HTM._LiveTrade.__slots__} if t else None


def alerts(code=None):
    out = []
    for a, k in SENT["alerts"]:
        c = k.get("code") if "code" in k else (a[0] if a else None)
        if code is None or c == code:
            out.append(k.get("message") or (a[1] if len(a) > 1 else ""))
    return out


def audit(tag):
    return [m for m in SENT["audit"] if tag in str(m)]


def row(trade_id):
    cur = get_conn().execute("SELECT * FROM trades WHERE trade_id=?", (trade_id,))
    r = cur.fetchone()
    return dict(r) if r else None


def pages():
    return [x for x in SENT["telegram"] if x[0] == "notify_critical"]


# ── TC-HA-0001 ────────────────────────────────────────────────────────────────
def t_facade_root_cause():
    r = Rig()
    try:
        r.ex._relay_call
        refused = False
    except AttributeError:
        refused = True
    check("TC-HA-0001 the facade every strategy gets refuses _relay_call (any name with '_')",
          refused)
    check("TC-HA-0001b …and has no broker_manager (the router does not carry one)",
          getattr(r.ex, "broker_manager", None) is None)


# ── TC-HA-0002 / 0003 ─────────────────────────────────────────────────────────
def t_buy():
    r = Rig()
    ok = r.enter()
    o = r.k.app_orders[0] if r.k.app_orders else {}
    check("TC-HA-0002 a LIVE buy reaches the broker: exactly one order",
          ok is True and len(r.k.app_orders) == 1,
          f"ok={ok} orders={r.k.app_orders} audit={audit('[HA][LIVE]')} alerts={alerts()}")
    check("TC-HA-0002b …a LIMIT BUY, NRML, regular, NFO, one lot, at HA's own limit "
          "(87.35 × 1.03 → 89.95 on the tick)",
          (o.get("transaction_type"), o.get("order_type"), o.get("product"), o.get("variety"),
           o.get("exchange"), o.get("tradingsymbol"), o.get("quantity"), o.get("price"))
          == ("BUY", "LIMIT", "NRML", "regular", "NFO", SYM, LOT, 89.95), o)
    tag = str(o.get("tag") or "")
    check("TC-HA-0002c …tagged (ORDER_ONCE), so a lost answer is looked up, never resent blind",
          tag.isalnum() and 0 < len(tag) <= 20, o)
    t = r.m._live.get("CE")
    check("TC-HA-0002d …monitored at once with the order id and the limit as provisional entry",
          t is not None and t.entry_order_id == "K1" and t.entry_price == 89.95
          and not t.fill_confirmed and len(r.spawned) == 1, st(t))
    db = row(t.trade_id) if t else None
    check("TC-HA-0002e …and booked: an open trades row for HA_V1 with the broker's order id",
          bool(db) and db["strategy_id"] == "HA_V1" and db["buy_order_id"] == "K1"
          and db["exit_time"] is None and db["qty"] == LOT, db)
    check("TC-HA-0002f …no DEAD_ENTRY alert", not alerts("DEAD_ENTRY"), alerts())
    pb = r.calls("place_buy")
    a, k = (pb[0][1], pb[0][2]) if pb else ((), {})
    check("TC-HA-0003 the buy is the facade's public place_buy, with HA's price",
          len(pb) == 1 and k.get("price") == 89.95 and k.get("token") == 0, CALLS)
    sym = k.get("symbol", a[0] if a else "")
    qty = k.get("qty", a[2] if len(a) > 2 else 0)
    check("TC-HA-0003b …symbol and qty readable the way the open-order guard reads them",
          sym == SYM and qty == LOT, (a, k))
    check("TC-HA-0003c …treated as an order call: the account is pinned (ACCT_SWITCH)",
          SE.read_pin("HA_V1", r.pin) == "ZERODHA", r.pin)
    return r


# ── TC-HA-0004 ────────────────────────────────────────────────────────────────
def protected():
    """A seeded position whose fill is confirmed and whose TP GTT is armed."""
    r = Rig()
    t = seed(r, confirmed=False)
    r.m._confirm_fill_worker("CE", t.trade_id, t.entry_order_id, SYM)
    return r, t


def t_fill_and_gtt():
    r, t = protected()
    g = list(r.k.gtts.values())
    db = row(t.trade_id)
    check("TC-HA-0004 the fill is confirmed through the facade (entry → the broker's average)",
          t.fill_confirmed and t.entry_price == 89.95 and db["entry_price"] == 89.95, (st(t), db))
    check("TC-HA-0004b …and the TP backstop GTT placed: one SELL GTT at the TP, NRML, linked",
          len(g) == 1 and g[0]["trigger_values"] == [round(Rig.PX + 14, 2)]
          and g[0]["orders"][0]["transaction_type"] == "SELL"
          and g[0]["orders"][0]["product"] == "NRML"
          and t.tp_gtt_id == str(g[0]["id"]) and db["sl_order_id"] == str(g[0]["id"])
          and db["state"] == "PROTECTED", (g, st(t), db))


# ── TC-HA-0005 ────────────────────────────────────────────────────────────────
def t_exit_sell():
    r, t = protected()
    gid = int(t.tp_gtt_id)
    r.k.px[SYM] = 84.10                      # REST price at the exit: 84.10 × 0.97 = 81.577 → 81.60
    CALLS.clear()
    r.m._exit_live("CE", "SL", exit_price_hint=84.5)
    s = r.sells()
    o = s[0] if s else {}
    check("TC-HA-0005 an SL exit sells at the broker: exactly one order",
          len(s) == 1, f"sells={s} audit={audit('[HA][LIVE]')[-6:]}")
    check("TC-HA-0005b …a LIMIT SELL, NRML, NFO, the whole lot, at the REST price × 0.97 (81.60)",
          (o.get("order_type"), o.get("product"), o.get("exchange"), o.get("quantity"),
           o.get("price"), bool(o.get("tag"))) == ("LIMIT", "NRML", "NFO", LOT, 81.6, True), o)
    ms = r.calls("place_market_sell")
    check("TC-HA-0005c …through the facade's public place_market_sell, with HA's price; "
          "the price from the public resolve_ltp",
          len(ms) == 1 and ms[0][2].get("price") == 81.6 and ms[0][2].get("qty") == LOT
          and len(r.calls("resolve_ltp")) == 1, CALLS)
    ev = r.k.events
    i_del = ev.index(("gtt_delete", gid)) if ("gtt_delete", gid) in ev else None
    i_sell = next((i for i, e in enumerate(ev) if e[:2] == ("order", "SELL")), None)
    check("TC-HA-0005d …the TP GTT is cancelled BEFORE the sell",
          i_del is not None and i_sell is not None and i_del < i_sell and not r.k.gtts, ev)
    db = row(t.trade_id)
    check("TC-HA-0005e …the trade closes with the sell's order id and fill; HA is flat in memory",
          db["exit_time"] is not None and db["exit_order_id"] == "K2" and db["exit_price"] == 81.6
          and db["exit_reason"] == "SL" and "CE" not in r.m._live and r.sig.exits == ["CE"]
          and r.k.net[SYM] == 0, db)
    check("TC-HA-0005f …the SL exit is notified", any(x[0] == "notify_sl_exit" for x in SENT["telegram"]),
          SENT["telegram"])


# ── TC-HA-0006 / 0007 ─────────────────────────────────────────────────────────
def t_flat_guard():
    r = Rig()
    t = seed(r)
    r.k._fill("G1", SYM, "SELL", LOT, 101.35)          # the TP GTT fired at the broker
    r.m._exit_live("CE", "EOD_SQUARE_OFF")
    db = row(t.trade_id)
    check("TC-HA-0006 FLAT_GUARD: a book already flat at the broker → the app sends NO sell "
          "(a sell would open a naked short)", not r.sells() and r.k.net[SYM] == 0,
          f"sells={r.sells()} audit={audit('FLAT_GUARD')}")
    check("TC-HA-0006b …read through the facade's strict positions read",
          len(r.calls("get_open_positions_or_none")) >= 1, CALLS)
    check("TC-HA-0006c …closed as EOD_SQUARE_OFF_FLAT at the broker's own exit price, flat in memory",
          db["exit_reason"] == "EOD_SQUARE_OFF_FLAT" and db["exit_price"] == 101.35
          and "CE" not in r.m._live, db)
    check("TC-HA-0006d …with a RECONCILE_NEEDED alert saying the broker was already flat",
          any("already flat" in m for m in alerts("RECONCILE_NEEDED")), alerts())

    r = Rig()
    seed(r)
    r.k.positions_down = True
    r.m._exit_live("CE", "SL", exit_price_hint=84.0)
    check("TC-HA-0007 FLAT_GUARD: positions unreadable → cannot confirm flat → the sell still goes",
          len(r.sells()) == 1 and "CE" not in r.m._live and audit("POS_READ_FAIL"),
          f"sells={r.sells()} audit={audit('FLAT_GUARD')}")


# ── TC-HA-0008 ────────────────────────────────────────────────────────────────
def t_backoff():
    r = Rig()
    seed(r)
    n0 = r.k.attempts
    r.k.refuse = "InputException: Markets are closed right now"
    r.m._exit_live("CE", "SL", exit_price_hint=84.0)
    check("TC-HA-0008 a sell the broker refuses: the broker was asked once, the failure counted, "
          "the position kept", r.k.attempts - n0 == 1 and r.m._exit_fail_count.get("CE") == 1
          and "CE" in r.m._live, f"asked={r.k.attempts - n0} fails={r.m._exit_fail_count}")
    r.m._exit_live("CE", "SL", exit_price_hint=84.0)
    check("TC-HA-0008b …not resent inside the 15 s cooldown", r.k.attempts - n0 == 1,
          r.k.attempts - n0)
    for _ in range(4):
        r.m._exit_fail_at["CE"] -= HTM._EXIT_RETRY_COOLDOWN_S + 1
        r.m._exit_live("CE", "SL", exit_price_hint=84.0)
    check("TC-HA-0008c …resent after each cooldown: 5 refusals → that side HALTED",
          r.k.attempts - n0 == HTM._EXIT_MAX_ATTEMPTS and "CE" in r.m._exit_halted,
          f"asked={r.k.attempts - n0} halted={r.m._exit_halted}")
    check("TC-HA-0008d …with a RECONCILE_NEEDED alert and one page",
          any("HALTED" in m for m in alerts("RECONCILE_NEEDED")) and len(pages()) == 1,
          (alerts(), pages()))
    r.m._exit_fail_at["CE"] -= HTM._EXIT_RETRY_COOLDOWN_S + 1
    r.m._exit_live("CE", "SL", exit_price_hint=84.0)
    check("TC-HA-0008e …and no more sells once halted", r.k.attempts - n0 == HTM._EXIT_MAX_ATTEMPTS,
          r.k.attempts - n0)


# ── TC-HA-0009 ────────────────────────────────────────────────────────────────
def t_buy_refused():
    r = Rig()
    r.k.refuse = "InputException: Insufficient funds"
    ok = r.enter()
    check("TC-HA-0009 a buy the broker refuses: asked once, no position",
          ok is False and r.k.attempts == 1 and not r.m._live and not r.spawned,
          f"ok={ok} asked={r.k.attempts} live={r.m._live}")
    check("TC-HA-0009b …BUY_FAIL logged and a DEAD_ENTRY alert naming the broker's reason",
          audit("[HA][LIVE][BUY_FAIL]") and any("Insufficient funds" in m for m in alerts("DEAD_ENTRY")),
          (audit("[HA][LIVE]"), alerts()))


# ── TC-HA-0010 ────────────────────────────────────────────────────────────────
def t_trading_switch():
    r = Rig(on=False)
    ok = r.enter()
    check("TC-HA-0010 Trading switch OFF: the entry is refused by the executor, nothing sent",
          ok is False and r.k.attempts == 0 and not r.m._live
          and any("TRADING_DISABLED" in m for m in alerts("DEAD_ENTRY")),
          f"ok={ok} asked={r.k.attempts} alerts={alerts()}")
    r = Rig(on=True)
    seed(r)
    n0 = r.k.attempts
    # ── PAUSE_EXITS_20261224 ── (DEF-243) OFF used to refuse the exit and hold back
    # its retry until the switch was ON again.
    trading(False)
    r.m._exit_live("CE", "EOD_SQUARE_OFF")
    check("TC-HA-0010b …an exit while OFF is sent and closes the position",
          r.k.attempts == n0 + 1 and len(r.sells()) == 1 and "CE" not in r.m._live,
          f"asked={r.k.attempts - n0} fails={r.m._exit_fail_count}")
    r = Rig(on=True)
    seed(r)
    n0 = r.k.attempts
    trading(False)
    r.k.refuse = "InputException: Markets are closed right now"
    r.m._exit_live("CE", "EOD_SQUARE_OFF")
    held = "CE" in r.m._live and r.m._exit_fail_count.get("CE") == 1
    r.k.refuse = None
    r.m._exit_live("CE", "EOD_SQUARE_OFF")
    early = r.k.attempts - n0
    r.m._exit_fail_at["CE"] -= HTM._EXIT_RETRY_COOLDOWN_S + 1
    r.m._exit_live("CE", "EOD_SQUARE_OFF")
    check("TC-HA-0010c …a sell the broker refused while OFF is tried again after the cooldown, still "
          "OFF, and closes the position", held and early == 1 and r.k.attempts - n0 == 2
          and "CE" not in r.m._live, f"held={held} early={early} asked={r.k.attempts - n0}")
    trading(True)


# ── TC-HA-0011 ────────────────────────────────────────────────────────────────
def t_no_executor():
    r = Rig()
    r.m.executor = None
    ok = r.enter()
    check("TC-HA-0011 no executor → refused before any order (NO_EXECUTOR + DEAD_ENTRY)",
          ok is False and r.k.attempts == 0 and audit("[HA][LIVE][NO_EXECUTOR]")
          and alerts("DEAD_ENTRY"), (audit("[HA][LIVE]"), alerts()))


# ── TC-HA-0012 ────────────────────────────────────────────────────────────────
def t_static():
    src = Path(HTM.__file__).read_text()
    bad = []
    for n in ast.walk(ast.parse(src)):
        if not isinstance(n, ast.Attribute):
            continue
        v = n.value
        on_exec = ((isinstance(v, ast.Name) and v.id == "executor")
                   or (isinstance(v, ast.Attribute) and v.attr == "executor"))
        if on_exec and (n.attr.startswith("_") or n.attr == "broker_manager"):
            bad.append(f"line {n.lineno}: executor.{n.attr}")
    probes = [n for n in ast.walk(ast.parse(src))
              if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
              and n.func.id in ("getattr", "hasattr") and len(n.args) >= 2
              and isinstance(n.args[1], ast.Constant) and n.args[1].value == "broker_manager"]
    bad += [f"line {p.lineno}: {p.func.id}(…, 'broker_manager')" for p in probes]
    check("TC-HA-0012 ha_trade_manager.py reaches no private executor name and no broker_manager",
          not bad, bad)


# ── TC-HA-0013 ────────────────────────────────────────────────────────────────
def t_open_guard():
    from app.execution import broker_truth as BT
    import app.config.account_bindings as AB
    real_bind = AB.load_bindings
    AB.load_bindings = lambda: {}
    try:
        BT.LEDGER.clear()
        BT._DB_BOOK.update(ts=1e18, who={}, bad=[], err="")
        BT._REFUSED_SEEN.clear()
        BT.LEDGER.register("TSG_V2", lambda: {SYM: -LOT})
        r = Rig()
        ok = r.enter()
        check("TC-HA-0013 OPEN_GUARD: another strategy is SHORT the contract → HA's own check refuses "
              "its buy before the facade is called", ok is False and r.k.attempts == 0 and not r.m._live
              and not r.calls("place_buy") and bool(audit("[HA][LIVE][OPEN_GUARD]")),
              f"ok={ok} asked={r.k.attempts} calls={CALLS} audit={SENT['audit'][-3:]}")
        check("TC-HA-0013c …one in-app alert naming the holder, and no page (a rule, not a fault)",
              any("TSG_V2" in m and SYM in m for m in alerts("OPEN_GUARD_BLOCKED")) and not pages(),
              f"alerts={alerts()} pages={pages()}")
        BT.LEDGER.clear()
        BT._REFUSED_SEEN.clear()
        r = Rig()
        ok = r.enter()
        held = BT.LEDGER.holders(SYM, "TSG_V2") or {}
        check("TC-HA-0013b …a free contract goes, and HA's claim is seen by the others",
              ok is True and r.k.attempts == 1 and held.get("HA_V1", 0) > 0,
              f"ok={ok} asked={r.k.attempts} holders={held}")
    finally:
        AB.load_bindings = real_bind
        BT.LEDGER.clear()


# ── TC-HA-0028 ────────────────────────────────────────────────────────────────
def t_open_guard_unreadable():
    from app.execution import broker_truth as BT
    import app.config.account_bindings as AB
    real_bind = AB.load_bindings
    AB.load_bindings = lambda: {}

    def unreadable():
        raise RuntimeError("TSG_V2 book: database is locked")
    try:
        BT.LEDGER.clear()
        BT._DB_BOOK.update(ts=1e18, who={}, bad=[], err="")
        BT._REFUSED_SEEN.clear()
        BT.LEDGER.register("TSG_V2", unreadable)
        r = Rig()
        ok = r.enter()
        check("TC-HA-0028 another strategy's legs cannot be read → HA buys nothing (never blind)",
              ok is False and r.k.attempts == 0 and not r.m._live and not r.calls("place_buy"),
              f"ok={ok} asked={r.k.attempts} calls={CALLS}")
        check("TC-HA-0028b …an alert and one page: the trade is lost",
              bool(alerts("OPEN_GUARD_UNKNOWN")) and len(pages()) == 1
              and "HA_V1" in str(pages()[0]),
              f"alerts={alerts()} pages={pages()}")
        ok2 = r.enter()
        check("TC-HA-0028c …a second refused signal the same day: no second page",
              ok2 is False and r.k.attempts == 0 and len(pages()) == 1, f"ok={ok2} pages={pages()}")
    finally:
        AB.load_bindings = real_bind
        BT.LEDGER.clear()


if __name__ == "__main__":
    for fn in (t_facade_root_cause, t_buy, t_fill_and_gtt, t_exit_sell, t_flat_guard, t_backoff,
               t_buy_refused, t_trading_switch, t_no_executor, t_static, t_open_guard,
               t_open_guard_unreadable):
        try:
            fn()
        except Exception as e:                       # a crash is a failure, never a pass
            import traceback
            traceback.print_exc()
            check(f"{fn.__name__} ran without raising", False, repr(e))
    print(f"\n{'FAIL' if FAILS else 'PASS'}: HA live orders — {len(FAILS)} failing")
    sys.exit(1 if FAILS else 0)
