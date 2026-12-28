# backend/app/engine/ha_options/test_ha_exit_fill.py
#
# ── HA_EXIT_FILL_20261217 ── (DEF-208, DEF-209, TD-272) Harbor (HA_V1)'s LIVE
# exit books only what the broker filled, and sells only HA's own lots.
#   DEF-208: after the exit sell HA waited up to 60 s for a price, then closed
#   the trade at the LTP whatever the order did: a sell still working,
#   part-filled or rejected left the position open at Zerodha while the app
#   showed HA flat, and the working order could still fill later.
#   DEF-209: FLAT_GUARD and the TP GTT reconcile counted the whole account's
#   quantity of the contract: when another strategy held it too, HA's own flat
#   (its TP GTT filled) was not seen, and HA's exit sold THAT strategy's lots.
# The real chain is driven, as in test_ha_live_orders.py: HATradeManager →
# StrategyExecutor → ExecutionRouter → ZerodhaOrderExecutor → a Kite fake whose
# orders can rest, part-fill, be rejected after placement or refuse a cancel.
# HA's clock is a fake one (nothing really waits). Other strategies' lots come
# from broker_truth's ledger (a registered view), as in the app.
#   TC-HA-0014  a sell that rests unfilled is re-pegged, then cancelled after the
#               chase; nothing filled → the trade is NOT booked, the try is counted
#               and an alert says so; the next try (after the cooldown) sells again
#               and books its fill
#   TC-HA-0015  a sell the broker accepts and then rejects → not booked, counted,
#               the broker's reason kept; 5 in a row → halted, alert and page
#   TC-HA-0016  part filled, the rest cancelled → only the rest is sold next; the
#               trade is booked once, at the average of both fills
#   TC-HA-0017  a sell that can be confirmed neither filled nor cancelled →
#               nothing booked, an alert; a page only when a second look, a
#               cooldown later, still cannot settle it; no second sell while it
#               may still fill; booked from its own fill once it completes (by the
#               next exit call, or by the GTT reconcile loop when none comes)
#   TC-HA-0018  the TP GTT fired while another strategy holds the same contract →
#               the GTT reconcile books HA's exit (GTT_TP), priced from the GTT's
#               own order (not an earlier sell of the other strategy); an EOD
#               exit sends no sell (that strategy's lot untouched)
#   TC-HA-0019  another strategy holds the contract and HA still holds its lot →
#               HA sells exactly its own lot
#   TC-HA-0020  HA's lot is gone without a fired GTT (closed by hand) while another
#               strategy holds the contract → no sell, nothing booked, an alert
#               naming that strategy; counted only once the shortfall has lasted the
#               open guard's claim time (150 s), then 5 tries → halted
#   TC-HA-0021  the broker shows fewer of HA's lots than its trade holds → only
#               those are sold (at once); booked, with an alert
#   TC-HA-0022  the account is short the contract and no strategy holds it → no
#               sell into the short, nothing booked
#   TC-HA-0023  the other strategies' lots cannot be read → HA's whole quantity is
#               sold, as before (a genuinely open position stays closable)
#   TC-HA-0024  another strategy's view still shows a short the broker no longer
#               has (a leg mid-exit) and the broker shows 65 of HA's 130 → HA sells
#               65 only: never more than the account is long, never short
#   TC-HA-0025  another strategy's entry on HA's contract is in flight (the open
#               guard's claim counts it, the broker does not show it yet) → HA waits:
#               no sell, not counted, one alert, never halted or paged while the
#               entry can still be in flight; once its claim has run out HA sells its
#               own lot and books it
#   TC-HA-0026  …that entry fills during the wait → the next check sells HA's own lot
#               only (the other strategy's stays) and books it
#   TC-HA-0027  HA's TP GTT triggered but its own sell is still open while another
#               strategy's entry is in flight → not booked (HA's lot is still at the
#               broker); booked GTT_TP once the GTT's order is COMPLETE, at its price
#   TC-HA-0029  Kite gave no answer to HA's exit (TD-396): the tries at which nothing may be
#               sent yet do not use up HA's five; then one new exit goes out
# Run:  cd backend && PYTHONPATH=$PWD python3 app/engine/ha_options/test_ha_exit_fill.py
import atexit
import json
import os
import shutil
import sys
import tempfile
import time as _real_time
import types
import uuid
from pathlib import Path

# A throw-away HOME before anything of the app loads: config, pin, DB and logs
# all resolve under it, never under the real ~/.scalp-app.
HOME = tempfile.mkdtemp(prefix="ha_exit_fill_")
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
import app.execution.broker_truth as BT                          # noqa: E402
from app.execution.execution_router import ExecutionRouter       # noqa: E402
import app.engine.ha_options.ha_trade_manager as HTM             # noqa: E402
from app.execution.testkit_fake_kite import isolate              # noqa: E402

SENT = isolate()                     # audit, alerts, Telegram → lists; app.db → a temp file
from app.db.sqlite import get_conn                               # noqa: E402
from app.db.migrations.runner import run_migrations              # noqa: E402
from app.db.trades_repo import insert_trade                      # noqa: E402

run_migrations(get_conn())
ZE._load_relay_config = lambda: None                             # direct to the (fake) Kite
BT.DB_FALLBACK = False               # other strategies' lots: only the views registered below
BT.session_open = lambda: True       # the GTT reconcile reads positions as inside the session


class FakeTime:
    """HA's clock: sleeping moves it on, nothing really waits."""

    def __init__(self):
        self.t = 1_800_000_000.0

    def time(self):
        return self.t

    def sleep(self, s):
        self.t += max(float(s or 0), 0.001)

    def __getattr__(self, name):
        return getattr(_real_time, name)


HTM.time = FakeTime()


def later(s):
    """HA's clock (and the ledger's, see Rig) moves on `s` seconds."""
    HTM.time.t += float(s)

FAILS = []
SYM = "NIFTY26D2325900CE"
LOT = 65
OTHER = "TMA2"                       # another strategy on the same account


def check(name, cond, detail=""):
    print(f"[{'ok  ' if cond else 'MISS'}] {name}" + (f"\n         -> {detail}" if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


def trading(on: bool):
    (APP / "global_config.json").write_text(json.dumps({"trade_on": bool(on)}))


class Kite:
    """The KiteConnect calls ZerodhaOrderExecutor makes. The app's SELLs do what
    `sells_do` says: fill | rest (open until cancelled) | reject (accepted, then
    REJECTED by RMS) | part (`part` filled, the rest open) | stuck (open, and the
    broker will not take a cancel)."""
    VARIETY_REGULAR, EXCHANGE_NFO, ORDER_TYPE_LIMIT = "regular", "NFO", "LIMIT"
    TRANSACTION_TYPE_BUY, TRANSACTION_TYPE_SELL = "BUY", "SELL"
    PRODUCT_NRML, PRODUCT_MIS, GTT_TYPE_SINGLE = "NRML", "MIS", "single"
    api_key, access_token = "k", "t"

    def __init__(self, px):
        self.px = dict(px)
        self.book = []                    # every order in the book (the app's and others')
        self.app_orders = []              # place_order kwargs as sent by the app
        self.attempts = 0
        self.net = {}
        self.gtts = {}
        self.refuse = None
        self.positions_down = False
        self.sells_do = "fill"
        self.part = 0
        self.cancels = []
        self.modifies = []

    def o(self, oid):
        return next(x for x in self.book if x["order_id"] == oid)

    def _new(self, oid, sym, side, qty, price, tag=""):
        self.book.append(dict(order_id=oid, tradingsymbol=sym, transaction_type=side,
                              quantity=int(qty), price=float(price), status="OPEN",
                              filled_quantity=0, pending_quantity=int(qty), average_price=0.0,
                              tag=tag, status_message=""))
        return self.book[-1]

    def place_order(self, **kw):
        self.attempts += 1
        if self.refuse:
            raise RuntimeError(self.refuse)
        oid = f"K{len(self.book) + 1}"
        self.app_orders.append(dict(kw))
        side = kw["transaction_type"]
        o = self._new(oid, kw["tradingsymbol"], side, kw["quantity"], kw["price"], kw.get("tag", ""))
        do = self.sells_do if side == "SELL" else "fill"
        if do == "fill":
            self.fill(oid)
        elif do == "reject":
            o.update(status="REJECTED", pending_quantity=0,
                     status_message="RMS:Margin Exceeds, Required:1,84,000.00, Available:1,60,000.00")
        elif do == "part":
            self.fill(oid, self.part)
        return oid

    def fill(self, oid, qty=None, price=None):
        o = self.o(oid)
        q = (o["quantity"] - o["filled_quantity"]) if qty is None else int(qty)
        px = o["price"] if price is None else float(price)
        done = o["filled_quantity"]
        o["average_price"] = round((o["average_price"] * done + px * q) / (done + q), 4)
        o["filled_quantity"] = done + q
        o["pending_quantity"] = o["quantity"] - o["filled_quantity"]
        o["status"] = "COMPLETE" if o["pending_quantity"] == 0 else "OPEN"
        s = o["tradingsymbol"]
        self.net[s] = self.net.get(s, 0) + (q if o["transaction_type"] == "BUY" else -q)

    def outside(self, oid, side, qty, price):
        """A filled order the app did not send: another strategy's, a GTT's, a hand's."""
        self._new(oid, SYM, side, qty, price)
        self.fill(oid)

    def cancel_order(self, variety=None, order_id=None, **kw):
        self.cancels.append(order_id)
        if self.sells_do == "stuck":
            raise RuntimeError("Order cannot be cancelled now: it is being processed (503)")
        o = self.o(order_id)
        if o["status"] == "OPEN":
            o.update(status="CANCELLED", pending_quantity=0)
        return order_id

    def modify_order(self, variety=None, order_id=None, price=None, **kw):
        self.modifies.append((order_id, price))
        self.o(order_id)["price"] = float(price)
        return order_id

    def orders(self):
        return [dict(x) for x in self.book]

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


class Sig:
    def __init__(self):
        self.exits = []

    def notify_exit(self, side):
        self.exits.append(side)


class Rig:
    PX = 87.35

    def __init__(self):
        trading(True)
        BT.LEDGER.clear()
        BT.LEDGER._clock = HTM.time.time             # claims run out on HA's (fake) clock
        self.k = Kite({SYM: self.PX})
        bm = types.SimpleNamespace(is_trade_ready=lambda: True, refresh=lambda: None,
                                   get_trade_kite=lambda: self.k, get_data_kite=lambda: self.k)
        self.zx = ZE.ZerodhaOrderExecutor(bm)
        self.zx._instrument_cache[SYM] = LOT             # the real lot check, no download
        self.zx._GTT_VERIFY_GAPS = (0.0,)
        self.pin = Path(tempfile.mkdtemp(prefix="ha_pin_", dir=HOME)) / "active_broker.json"
        self.ex = SE.StrategyExecutor("HA_V1", build=lambda b: ExecutionRouter(self.zx),
                                      resolve=lambda: "ZERODHA", is_open=lambda: 0,
                                      pin_path=self.pin)
        self.sig = Sig()
        self.m = HTM.HATradeManager(strategy_id="HA_V1", trade_mode="LIVE", executor=self.ex,
                                    signal_engine=self.sig,
                                    config={"risk_reward_ratio": 2.0,
                                            "quantity": {"lots": 1, "lot_size": LOT}})
        self.m._spawn_fill_confirm = lambda *a: None
        get_conn().execute("DELETE FROM trades")
        for v in SENT.values():
            if isinstance(v, list):
                v.clear()

    def sells(self):
        return [o for o in self.k.app_orders if o["transaction_type"] == "SELL"]

    def other_holds(self, qty, provider=None):
        """OTHER holds `qty` of the contract on this account: its own buy at the
        broker, and its view in broker_truth's ledger."""
        self.k.outside(f"T{len(self.k.book) + 1}", "BUY", qty, 70.0)
        BT.LEDGER.register(OTHER, provider or (lambda: {SYM: qty}))

    def cool(self):
        """The exit cooldown has passed."""
        self.m._exit_fail_at["CE"] = (self.m._exit_fail_at.get("CE", 0.0)
                                      - HTM._EXIT_RETRY_COOLDOWN_S - 1)

    def exit(self, reason="SL"):
        self.m._exit_live("CE", reason, exit_price_hint=84.5)


def seed(r, qty=LOT, confirmed=True):
    """An open HA LIVE position as _enter_live leaves it (order E1 filled at 89.95)."""
    r.k.outside("E1", "BUY", qty, 89.95)
    tid = str(uuid.uuid4())
    insert_trade(trade_id=tid, strategy_id="HA_V1", slot="CE", symbol=SYM, token=0,
                 entry_price=89.95, qty=qty, buy_order_id="E1", sl_price=80.35,
                 tp_price=101.35, tp_mode="GTT")
    r.m._live["CE"] = HTM._LiveTrade(trade_id=tid, symbol=SYM, side="CE", qty=qty,
                                     entry_price=89.95, sl_price=80.35, tp_price=101.35,
                                     entry_order_id="E1", fill_confirmed=confirmed)
    return r.m._live["CE"]


def protected(r):
    """A seeded position whose fill is confirmed and whose TP GTT is armed."""
    t = seed(r, confirmed=False)
    r.m._confirm_fill_worker("CE", t.trade_id, t.entry_order_id, SYM)
    return t


def fire_gtt(r, gid):
    """HA's TP GTT fired at the broker: its order G<gid> (named in the GTT's
    result, as Kite does) sold HA's lot at the trigger, 101.35."""
    g = r.k.gtts[gid]
    g["status"] = "triggered"
    g["orders"] = g.get("orders") or [{}]
    for o in g["orders"]:
        o["result"] = {"order_result": {"order_id": f"G{gid}", "status": "success"}}
    r.k.outside(f"G{gid}", "SELL", LOT, 101.35)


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
    r = get_conn().execute("SELECT * FROM trades WHERE trade_id=?", (trade_id,)).fetchone()
    return dict(r) if r else {}


def pages():
    return [x for x in SENT["telegram"] if x[0] == "notify_critical"]


# ── TC-HA-0014 ────────────────────────────────────────────────────────────────
def t_rest_unfilled():
    r = Rig()
    t = seed(r)
    r.k.sells_do = "rest"                            # the price ran away from the limit
    r.k.px[SYM] = 84.10                              # 84.10 × 0.97 = 81.577 → 81.60
    r.exit()
    db = row(t.trade_id)
    check("TC-HA-0014 a sell that rests unfilled: the trade is NOT booked (open in the app "
          "and in the database)", len(r.sells()) == 1 and db.get("exit_time") is None
          and "CE" in r.m._live and not r.sig.exits, (r.sells(), db, audit("[HA][LIVE]")[-6:]))
    check("TC-HA-0014b …the resting order is cancelled at the broker: nothing left working",
          r.k.cancels == ["K2"] and r.k.o("K2")["status"] == "CANCELLED", (r.k.cancels, r.k.book))
    check("TC-HA-0014c …the try is counted (the exit back-off); the lot is still HA's",
          r.m._exit_fail_count.get("CE") == 1 and r.k.net[SYM] == LOT,
          (r.m._exit_fail_count, r.k.net))
    check("TC-HA-0014f …it was re-pegged toward the touch first (only ever lower), and an "
          "alert says the sell ended with nothing filled", len(r.k.modifies) >= 1
          and all(p2 < p1 for (_, p1), (_, p2) in zip([("", 81.6)] + r.k.modifies, r.k.modifies))
          and any("K2" in m and "nothing filled" in m for m in alerts("RECONCILE_NEEDED")),
          (r.k.modifies, alerts()))
    r.k.sells_do = "fill"
    r.exit()
    check("TC-HA-0014d …not resent inside the cooldown", len(r.sells()) == 1, r.sells())
    r.cool()
    r.exit()
    db = row(t.trade_id)
    check("TC-HA-0014e …the next try sells again and books its own fill",
          len(r.sells()) == 2 and db.get("exit_time") is not None and db.get("exit_order_id") == "K3"
          and db.get("exit_price") == 81.6 and "CE" not in r.m._live and r.k.net[SYM] == 0, db)


# ── TC-HA-0015 ────────────────────────────────────────────────────────────────
def t_rejected():
    r = Rig()
    t = seed(r)
    r.k.sells_do = "reject"
    r.exit()
    db = row(t.trade_id)
    check("TC-HA-0015 a sell the broker accepts and then rejects (RMS margin): NOT booked, "
          "the lot still HA's", len(r.sells()) == 1 and db.get("exit_time") is None
          and "CE" in r.m._live and r.k.net[SYM] == LOT, (db, audit("[HA][LIVE]")[-6:]))
    check("TC-HA-0015b …counted as a failed try, the broker's reason in the log and in an alert",
          r.m._exit_fail_count.get("CE") == 1
          and any("Margin Exceeds" in m for m in audit("EXIT_SELL_FAIL"))
          and any("REJECTED" in m and "Margin Exceeds" in m for m in alerts("RECONCILE_NEEDED")),
          (audit("EXIT_SELL_FAIL"), alerts()))
    for _ in range(HTM._EXIT_MAX_ATTEMPTS - 1):
        r.cool()
        r.exit()
    check("TC-HA-0015c …5 rejections → that side HALTED, with a RECONCILE_NEEDED alert giving "
          "the reason, and one page", len(r.sells()) == HTM._EXIT_MAX_ATTEMPTS
          and "CE" in r.m._exit_halted and len(pages()) == 1
          and any("HALTED" in m and "Margin Exceeds" in m for m in alerts("RECONCILE_NEEDED")),
          (len(r.sells()), r.m._exit_halted, alerts(), pages()))


# ── TC-HA-0016 ────────────────────────────────────────────────────────────────
def t_part_filled():
    r = Rig()
    t = seed(r, qty=2 * LOT)
    r.k.sells_do, r.k.part = "part", LOT
    r.k.px[SYM] = 84.10                              # → 81.60
    r.exit()
    db = row(t.trade_id)
    check("TC-HA-0016 part filled (65 of 130), the rest cancelled: NOT booked; 65 still HA's",
          db.get("exit_time") is None and "CE" in r.m._live and r.k.net[SYM] == LOT
          and r.k.o("K2")["status"] == "CANCELLED", (db, r.k.book))
    r.k.sells_do = "fill"
    r.k.px[SYM] = 82.47                              # 82.47 × 0.97 = 79.9959 → 80.00
    r.cool()
    r.exit()
    s = r.sells()
    db = row(t.trade_id)
    check("TC-HA-0016b …the next sell is for the 65 left only (never a short)",
          len(s) == 2 and s[1]["quantity"] == LOT and r.k.net[SYM] == 0, (s, r.k.net))
    check("TC-HA-0016c …booked once, for the whole 130, at the average of both fills "
          "(81.60 and 80.00 → 80.80), with the last sell's id",
          db.get("exit_time") is not None and db.get("exit_price") == 80.8
          and db.get("exit_order_id") == "K3" and "CE" not in r.m._live and r.sig.exits == ["CE"], db)


# ── TC-HA-0017 ────────────────────────────────────────────────────────────────
def t_unresolved():
    r = Rig()
    t = seed(r)
    r.k.sells_do = "stuck"                           # rests, and no cancel is taken
    r.k.px[SYM] = 84.10
    r.exit()
    db = row(t.trade_id)
    check("TC-HA-0017 a sell that can be confirmed neither filled nor cancelled: NOT booked",
          len(r.sells()) == 1 and db.get("exit_time") is None and "CE" in r.m._live,
          (db, audit("[HA][LIVE]")[-6:]))
    check("TC-HA-0017b …a RECONCILE_NEEDED alert naming the order; no page on the first look",
          any("K2" in m and "may still be working" in m for m in alerts("RECONCILE_NEEDED"))
          and not pages(), (alerts(), pages()))
    r.cool()
    r.exit()
    check("TC-HA-0017c …no second sell while it may still fill; a second look that still "
          "cannot settle it pages once", len(r.sells()) == 1 and len(pages()) == 1
          and "UNCONFIRMED" in str(pages()), (r.sells(), pages()))
    r.cool()
    r.exit()
    check("TC-HA-0017c2 …a third look pages no more", len(r.sells()) == 1 and len(pages()) == 1,
          pages())
    r.k.fill("K2", price=81.0)                       # it filled after all
    r.cool()
    r.exit()
    db = row(t.trade_id)
    check("TC-HA-0017d …once the broker shows it COMPLETE: booked from its own fill, still no "
          "second sell", len(r.sells()) == 1 and db.get("exit_time") is not None
          and db.get("exit_order_id") == "K2" and db.get("exit_price") == 81.0
          and "CE" not in r.m._live and r.k.net[SYM] == 0, db)
    r = Rig()                                        # the same, and no exit call comes again
    t = seed(r)
    r.k.sells_do = "stuck"
    r.k.px[SYM] = 84.10
    r.exit()
    r.k.fill("K2", price=81.0)
    r.cool()
    r.m.reconcile_gtt_exits()                        # the tick engine's 30 s reconcile loop
    db = row(t.trade_id)
    check("TC-HA-0017e …a late fill is booked by the GTT reconcile loop when no exit call "
          "comes (price back above the SL)", len(r.sells()) == 1 and db.get("exit_time") is not None
          and db.get("exit_order_id") == "K2" and db.get("exit_price") == 81.0
          and "CE" not in r.m._live, (db, audit("EXIT_SETTLE")))


# ── TC-HA-0018 ────────────────────────────────────────────────────────────────
def t_gtt_fired_shared():
    r = Rig()
    t = protected(r)
    r.other_holds(LOT)                               # another strategy holds the same contract
    r.k.outside("T8", "SELL", LOT, 77.0)             # …and turned a lot over before (still 65):
    r.k.outside("T9", "BUY", LOT, 78.0)              # the book's first SELL is that strategy's
    fire_gtt(r, int(t.tp_gtt_id))
    r.m.reconcile_gtt_exits()
    db = row(t.trade_id)
    check("TC-HA-0018 the TP GTT fired while another strategy holds the same contract: the GTT "
          "reconcile books HA's exit (GTT_TP), at its own order's 101.35 (not the other "
          "strategy's 77.00)", db.get("exit_time") is not None
          and db.get("exit_reason") == "GTT_TP" and db.get("exit_price") == 101.35
          and "CE" not in r.m._live and not r.sells(), (db, audit("GTT_RECON")))
    r = Rig()                                        # the same, but the EOD exit comes first
    t = protected(r)
    r.other_holds(LOT)
    fire_gtt(r, int(t.tp_gtt_id))
    r.exit("EOD_SQUARE_OFF")
    db = row(t.trade_id)
    check("TC-HA-0018b …an EOD exit then sends NO sell: the other strategy's lot is untouched",
          not r.sells() and r.k.net[SYM] == LOT, (r.sells(), audit("FLAT_GUARD")))
    check("TC-HA-0018c …and HA's exit is booked from its GTT (GTT_TP)",
          db.get("exit_time") is not None and db.get("exit_reason") == "GTT_TP"
          and "CE" not in r.m._live, db)


# ── TC-HA-0019 ────────────────────────────────────────────────────────────────
def t_shared_own_lot():
    r = Rig()
    t = seed(r)
    r.other_holds(LOT)
    r.k.px[SYM] = 84.10
    r.exit()
    s = r.sells()
    db = row(t.trade_id)
    check("TC-HA-0019 another strategy holds the contract and HA still holds its lot: HA sells "
          "exactly its own lot and books it", len(s) == 1 and s[0]["quantity"] == LOT
          and r.k.net[SYM] == LOT and db.get("exit_time") is not None and db.get("exit_price") == 81.6,
          (s, db))


# ── TC-HA-0020 ────────────────────────────────────────────────────────────────
def t_gone_by_hand_shared():
    r = Rig()
    t = seed(r)
    r.other_holds(LOT)
    r.k.outside("M1", "SELL", LOT, 95.0)             # HA's lot closed by hand in Kite (no GTT)
    r.exit()
    db = row(t.trade_id)
    check("TC-HA-0020 HA's lot is gone (closed by hand) while another strategy holds the "
          "contract: NO sell (its lot untouched), nothing booked",
          not r.sells() and r.k.net[SYM] == LOT and db.get("exit_time") is None and "CE" in r.m._live,
          (r.sells(), db, audit("FLAT_GUARD")))
    check("TC-HA-0020b …a RECONCILE_NEEDED alert naming the other strategy; not counted while "
          "it could be that strategy's entry still in flight (the open guard's claim time)",
          not r.m._exit_fail_count.get("CE")
          and any(OTHER in m for m in alerts("RECONCILE_NEEDED")), (r.m._exit_fail_count, alerts()))
    later(BT.CLAIM_TTL_S + 1)
    r.exit()
    for _ in range(HTM._EXIT_MAX_ATTEMPTS - 1):
        r.cool()
        r.exit()
    check("TC-HA-0020c …once it has lasted that long: counted, 5 tries → halted, an alert and "
          "one page; still no sell", "CE" in r.m._exit_halted and not r.sells() and len(pages()) == 1
          and any("HALTED" in m for m in alerts("RECONCILE_NEEDED")),
          (r.m._exit_halted, pages(), alerts()))


# ── TC-HA-0021 ────────────────────────────────────────────────────────────────
def t_fewer_own_lots():
    r = Rig()
    t = seed(r, qty=2 * LOT)
    r.other_holds(LOT)
    r.k.outside("M1", "SELL", LOT, 95.0)             # one of HA's two lots closed by hand
    r.k.px[SYM] = 84.10
    r.exit()
    s = r.sells()
    db = row(t.trade_id)
    check("TC-HA-0021 the broker shows one of HA's two lots beyond the other strategy's: only "
          "that one is sold, at once", len(s) == 1 and s[0]["quantity"] == LOT
          and r.k.net[SYM] == LOT, (s, r.k.net))
    check("TC-HA-0021b …the trade is booked, with an alert that the app sold 65 of 130",
          db.get("exit_time") is not None and "CE" not in r.m._live
          and any("65 of 130" in m for m in alerts("RECONCILE_NEEDED")), (db, alerts()))


# ── TC-HA-0022 ────────────────────────────────────────────────────────────────
def t_broker_short():
    r = Rig()
    t = seed(r)
    r.k.outside("X1", "SELL", 2 * LOT, 90.0)         # someone sold 130: the account is SHORT 65
    r.exit()
    db = row(t.trade_id)
    check("TC-HA-0022 the account is short the contract and no strategy holds it: NO sell into "
          "the short, nothing booked", not r.sells() and r.k.net[SYM] == -LOT
          and db.get("exit_time") is None and "CE" in r.m._live, (r.sells(), r.k.net, db))


# ── TC-HA-0023 ────────────────────────────────────────────────────────────────
def t_others_unknown():
    r = Rig()
    t = seed(r)

    def broken():
        raise RuntimeError("view failed")
    r.other_holds(LOT, provider=broken)
    r.k.px[SYM] = 84.10
    r.exit()
    s = r.sells()
    check("TC-HA-0023 the other strategies' lots cannot be read: HA's whole quantity is sold, "
          "as before (a genuinely open position stays closable)",
          len(s) == 1 and s[0]["quantity"] == LOT and row(t.trade_id).get("exit_time") is not None, s)
    check("TC-HA-0023b …and the log says why", bool(audit("OTHERS_UNKNOWN")), audit("FLAT_GUARD"))


# ── TC-HA-0024 ────────────────────────────────────────────────────────────────
def t_stale_short_view():
    r = Rig()
    t = seed(r, qty=2 * LOT)
    r.k.outside("M1", "SELL", LOT, 95.0)             # one of HA's two lots closed by hand
    BT.LEDGER.register("TSG_V2", lambda: {SYM: -LOT})  # its short already bought back (stale view)
    r.k.px[SYM] = 84.10
    r.exit()
    s = r.sells()
    check("TC-HA-0024 another strategy's view shows a short the broker no longer has, the "
          "broker 65 of HA's 130: HA sells 65 only (never more than the account is long)",
          len(s) == 1 and s[0]["quantity"] == LOT and r.k.net[SYM] == 0
          and row(t.trade_id).get("exit_time") is not None, (s, r.k.net))



# ── TC-HA-0025 ────────────────────────────────────────────────────────────────
def t_entry_in_flight():
    r = Rig()
    t = seed(r)
    why = BT.open_claim(SYM, "TSG_V2", "BUY", LOT)   # its buy is sent, not filled yet
    r.k.px[SYM] = 84.10
    r.exit()
    check("TC-HA-0025 another strategy's entry on HA's contract is in flight (counted by the "
          "ledger, not at the broker yet): no sell, nothing booked, not counted as a failed try",
          why is None and not r.sells() and "CE" in r.m._live and not r.m._exit_fail_count.get("CE")
          and row(t.trade_id).get("exit_time") is None, (why, r.sells(), r.m._exit_fail_count))
    check("TC-HA-0025b …one RECONCILE_NEEDED alert naming that strategy, no page",
          len(alerts("RECONCILE_NEEDED")) == 1 and "TSG_V2" in alerts("RECONCILE_NEEDED")[0]
          and not pages(), (alerts(), pages()))
    for _ in range(8):                               # exit checks every 15 s for 120 s
        later(HTM._EXIT_RETRY_COOLDOWN_S)
        r.exit()
    check("TC-HA-0025c …while the entry can still be in flight: never halted, never paged, still "
          "no sell and still one alert", "CE" not in r.m._exit_halted and not pages()
          and not r.sells() and len(alerts("RECONCILE_NEEDED")) == 1,
          (r.m._exit_halted, pages(), alerts()))
    later(BT.CLAIM_TTL_S)                            # it never filled: its claim runs out
    r.exit()
    s = r.sells()
    db = row(t.trade_id)
    check("TC-HA-0025d …once its claim has run out, HA sells its own lot and books it",
          len(s) == 1 and s[0]["quantity"] == LOT and r.k.net[SYM] == 0
          and db.get("exit_time") is not None and "CE" not in r.m._live, (s, db))


# ── TC-HA-0026 ────────────────────────────────────────────────────────────────
def t_entry_fills_while_waiting():
    r = Rig()
    t = seed(r)
    BT.open_claim(SYM, "TSG_V2", "BUY", LOT)
    r.k.px[SYM] = 84.10
    r.exit()
    waited = not r.sells()
    later(HTM._EXIT_RETRY_COOLDOWN_S)
    r.k.outside("T7", "BUY", LOT, 84.20)             # its buy filled: the broker shows both lots
    BT.LEDGER.register("TSG_V2", lambda: {SYM: LOT})   # …and its own state shows it
    r.exit()
    s = r.sells()
    db = row(t.trade_id)
    check("TC-HA-0026 the other strategy's entry fills during the wait: the next check sells HA's "
          "own lot only (the other's stays) and books it", waited and len(s) == 1
          and s[0]["quantity"] == LOT and r.k.net[SYM] == LOT and db.get("exit_time") is not None,
          (waited, s, r.k.net, db))


# ── TC-HA-0027 ────────────────────────────────────────────────────────────────
def t_gtt_order_open_shared():
    r = Rig()
    t = protected(r)
    BT.open_claim(SYM, "TSG_V2", "BUY", LOT)         # another strategy's buy in flight
    g = r.k.gtts[int(t.tp_gtt_id)]
    g["status"] = "triggered"
    g["orders"] = [{"result": {"order_result": {"order_id": "G1", "status": "success"}}}]
    r.k._new("G1", SYM, "SELL", LOT, 101.35)         # the GTT's sell is placed, not filled yet
    r.m.reconcile_gtt_exits()
    db = row(t.trade_id)
    check("TC-HA-0027 HA's TP GTT triggered but its own sell is still open while another "
          "strategy's entry is in flight: NOT booked (HA's lot is still at the broker)",
          db.get("exit_time") is None and "CE" in r.m._live, (db, audit("GTT_RECON")))
    r.k.fill("G1", price=101.40)
    later(30)
    r.m.reconcile_gtt_exits()
    db = row(t.trade_id)
    check("TC-HA-0027b …booked GTT_TP once the GTT's order is COMPLETE, at that order's price",
          db.get("exit_reason") == "GTT_TP" and db.get("exit_price") == 101.4
          and "CE" not in r.m._live, (db, audit("GTT_RECON")))


# ── TC-HA-0029 ── NO_ANSWER_20261228 (TD-396, DEF-369)
def t_no_answer():
    from app.execution import no_answer as NA

    class NetworkException(Exception):
        code = 503
    NA._clock, NA._sleep, NA._start_bg, NA._start_page = HTM.time.time, HTM.time.sleep, (lambda fn, name: None), (lambda fn: fn())
    r = Rig()
    t = seed(r)
    real, asked, down = r.k.place_order, [], [True]

    def place_order(**kw):
        asked.append(HTM.time.t)
        if len(asked) == 1:
            raise NetworkException("Gateway timed out")
        return real(**kw)

    def orders():
        if down[0]:
            raise RuntimeError("Read timed out")
        return Kite.orders(r.k)
    r.k.place_order, r.k.orders = place_order, orders
    r.exit()
    first = dict(r.m._exit_fail_count)
    for _ in range(8):                               # more tries than HA has
        r.cool()
        later(20)
        r.exit()
    check("TC-HA-0029 Kite gave no answer to HA's exit and its list of orders cannot be read: at each next try nothing is sent, and "
          "none of these counts as one of HA's five, so it does not halt", len(asked) == 1 and first == {"CE": 1} and r.m._exit_fail_count == first
          and "CE" in r.m._live and "CE" not in r.m._exit_halted, (len(asked), first, r.m._exit_fail_count, r.m._exit_halted))
    down[0] = False
    r.cool()
    r.exit()
    check("TC-HA-0029b …the list can be read again and the first exit is not in it: a new one goes out, once, and is booked",
          len(asked) == 2 and r.k.net[SYM] == 0 and row(t.trade_id).get("exit_time") is not None, (len(asked), r.k.net, row(t.trade_id)))


if __name__ == "__main__":
    for fn in (t_rest_unfilled, t_rejected, t_part_filled, t_unresolved, t_gtt_fired_shared,
               t_shared_own_lot, t_gone_by_hand_shared, t_fewer_own_lots, t_broker_short,
               t_others_unknown, t_stale_short_view, t_entry_in_flight,
               t_entry_fills_while_waiting, t_gtt_order_open_shared, t_no_answer):
        try:
            fn()
        except Exception as e:                       # a crash is a failure, never a pass
            import traceback
            traceback.print_exc()
            check(f"{fn.__name__} ran without raising", False, repr(e))
        finally:
            BT.LEDGER.clear()
            BT.LEDGER._clock = _real_time.time
    print(f"\n{'FAIL' if FAILS else 'PASS'}: HA exit fill and own lots — {len(FAILS)} failing")
    sys.exit(1 if FAILS else 0)
