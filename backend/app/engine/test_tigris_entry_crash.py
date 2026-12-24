# test_tigris_entry_crash.py
# ── TSG_CRASH_20261224 ── (DEF-245) the app dies while Tigris / Tigris 2 is placing its
# four entry legs, and starts again. Every case runs for BOTH strategies on the live-account
# harness, beside Icarus holding the same two short contracts. The oracle is the account:
# the day is entered once, what was half entered is closed once, KILL ends flat, and the
# contracts Icarus holds keep Icarus's quantity.
#   PYTHONPATH=backend python3 backend/app/engine/test_tigris_entry_crash.py
import contextlib
import io
import json
import os
import sys
import tempfile
from datetime import datetime
from pathlib import Path

ROOT = str(Path(__file__).resolve().parents[2])
sys.path.insert(0, ROOT)
sys.path.insert(0, ROOT + "/app/engine")
os.environ.setdefault("SCALP_TEST_MODE", "1")

import test_fleet_live as F                                    # noqa: E402
import app.db.sqlite as SQ                                     # noqa: E402
from app.db import paper_trades_repo, trades_repo              # noqa: E402
from app.db.migrations.runner import run_migrations            # noqa: E402
from app.engine.ic import ic_carry_store                       # noqa: E402
from app.engine.tsg import tsg_engine as TE                    # noqa: E402
from app.engine.tsg import tsg_manager as TS                   # noqa: E402
from app.engine.tsg import tsg_runtime as TR                   # noqa: E402
from app.engine.tsg import tsg_v2_manager as V2                # noqa: E402
from app.execution import broker_truth as BT                   # noqa: E402
from app.execution import kill_switch as KS                    # noqa: E402
from app.execution.execution_router import ExecutionRouter     # noqa: E402

PASSED, FAILS = [0], []
SIDS = ("TSG_V1", "TSG_V2")
NAME = {"TSG_V1": "Tigris", "TSG_V2": "Tigris 2"}
ORDER = ("L3", "L4", "L1", "L2")                               # the order the legs are sent in


def check(name, cond, detail=""):
    if cond:
        PASSED[0] += 1
        print(f"[ok  ] {name}")
    else:
        FAILS.append(name)
        print(f"[MISS] {name}\n         -> {detail}")


class Died(BaseException):
    """The app is gone: no code after this point runs (not an Exception on purpose)."""


# ── one trade book per world, kept over a restart (the harness gives each fleet a new one) ──
_ISOLATE = F.isolate
_DB = [None]


def _isolate():
    out = _ISOLATE()
    SQ.DB_PATH = _DB[0]
    if hasattr(SQ._local, "conn"):
        del SQ._local.conn
    return out


F.isolate = _isolate
AT = lambda hh, mm, ss=5: datetime(2026, 11, 13, hh, mm, ss, tzinfo=F.IST)   # noqa: E731


class World:
    """The live account, Icarus on it, one Tigris manager and its engine."""

    def __init__(self, sid, old=None, mode="LIVE", icarus=True):
        self.sid, self.mode = sid, (old.mode if old else mode)
        if old is None:
            _DB[0] = Path(tempfile.mkdtemp(prefix="tsgcr_")) / "app.db"
            BT.reset_app_orders()
        self.f = F.Fleet(**({"kite": old.k, "tmp": old.f.tmp, "restore": True} if old else {}))
        self.k, self.now = self.f.kite, (old.now if old else AT(9, 16))
        self.f.now = self.now
        BT._DB_BOOK["ts"] = 0.0                                 # the open rows of the last world are gone
        # the other side of the two short strikes, so that entry marks (IV, spot) can be worked out
        self.k.px.update({F.sym(25300, "PE"): 290.0, F.sym(24950, "CE"): 255.0})
        TS.load_strategy_config(sid).update(mtm_sl_per_lot=1500, noon_buy=True)
        if old is None:
            with contextlib.redirect_stdout(io.StringIO()):
                run_migrations(SQ.get_conn())
            if icarus:
                quiet(self.f.ic_enter)
        else:
            self.f.ic.restore_session_payload(ic_carry_store.load_session("IC_V2"))
        self.others = old.others if old else {s: q for s, q in self.k.net.items() if q}
        self.alerts = []
        me = self
        TS.TsgManager._alert = lambda s, code, msg, **kw: me.alerts.append((kw.get("severity"), code, msg))
        TS.TsgManager._start_post_abort_reconcile = lambda s: me.alerts.append(("watch", "", ""))
        TS.insert_trade, TS.close_trade = trades_repo.insert_trade, trades_repo.close_trade
        TS.insert_paper_trade = V2.insert_paper_trade = paper_trades_repo.insert_paper_trade
        TS.close_paper_trade = paper_trades_repo.close_paper_trade
        TS._now_ist = V2._now_ist = lambda: me.now
        TS._ts = V2._ts = lambda: int(me.now.timestamp())
        cls = TS.TsgManager if sid == "TSG_V1" else V2.TsgV2Manager
        # built with the clock of the fake market, as the harness does for its own managers
        self.m = cls(executor=ExecutionRouter(self.k),
                     quote_fn=lambda syms: {s: self.k.px[s] for s in syms if s in self.k.px})
        self.m._sleep, self.m._clock = self.k.clock.sleep, self.k.clock
        self.eng = TE.TsgEngine(self.m, None)
        self.eng._cfg = lambda: dict(TS.load_strategy_config(sid), entry_time="09:16", exit_time="15:26",
                                     trade_execution_mode=self.mode)
        TE.resolve_execution_mode = lambda s: (me.mode, False)
        self.eng._chain = self.chain
        TR._MANAGER, TR._MANAGER2 = (self.m, None) if sid == "TSG_V1" else (None, self.m)

    def chain(self):
        rows = [{"tradingsymbol": s, "instrument_type": s[-2:], "strike": int(s[10:15]),
                 "instrument_token": 1000 + int(s[10:15])} for s in self.k.px]
        return F.EXP, rows, dict(self.k.px)

    def step(self, hh=None, mm=None):
        """The engine's own step, once, at hh:mm (default: one minute later)."""
        if hh is None:
            hh, mm = self.now.hour + (self.now.minute + 1) // 60, (self.now.minute + 1) % 60
        self.k.clock.sleep(max(0, (AT(hh, mm) - self.now).total_seconds()))
        self.now = self.f.now = AT(hh, mm)
        quiet(self.eng._step, self.now)
        return self

    def enter_and_die(self):
        try:
            quiet(self.eng._step, self.now)
        except Died:
            return True
        return False

    def restart(self):
        return World(self.sid, old=self)

    # what the account and the books show
    def mine(self):
        """Broker quantity that is not Icarus's, by contract."""
        out = {s: self.k.net.get(s, 0) - self.others.get(s, 0) for s in set(self.k.net) | set(self.others)}
        return {s[-7:]: q for s, q in out.items() if q}

    def sent(self, txn=None):
        n0 = 4 if self.others else 0                           # Icarus's own four
        return [o for o in self.k.orders[n0:] if txn is None or o["transaction_type"] == txn]

    def open_rows(self, table="trades"):
        sid = "strategy_id" if table == "trades" else "strategy_name"
        end = "exit_time" if table == "trades" else "exit_price"
        return SQ.get_conn().execute(f"SELECT trade_class, symbol FROM {table} WHERE {sid}=? AND {end} IS NULL "
                                     "ORDER BY trade_class", (self.sid,)).fetchall()

    def crit(self):
        return [m for s, c, m in self.alerts if s == "error"]

    def file(self):
        return json.loads((self.f.tmp / f"{self.sid}_session.json").read_text())

    def legs(self):
        return {} if self.m._core is None else {i: l.state for i, l in self.m._core.legs.items()}

    def kill(self):
        return quiet(self.m.kill_all)

    def once(self):
        """No contract of ours was entered twice, or closed twice."""
        n = {}
        for o in self.sent():
            if o["filled_quantity"]:
                key = (o["tradingsymbol"][-7:], o["transaction_type"])
                n[key] = n.get(key, 0) + o["filled_quantity"]
        return all(v <= 130 for v in n.values()), n


def quiet(fn, *a, **k):
    with contextlib.redirect_stdout(io.StringIO()):
        return fn(*a, **k)


def die_after_booked(w, n):
    """The app dies right after leg n is written to the trade book."""
    real, seen = w.m._book_live_row, []

    def book(leg):
        real(leg)
        seen.append(leg.leg_id)
        if len(seen) == n:
            raise Died()
    w.m._book_live_row = book


def die_after_accept(w, n, before=False):
    """The app dies when the broker has taken order n of ours — before its answer is read
    (before=True: just before the order goes out)."""
    seen = []

    def wrap(name):
        real = getattr(w.k, name)

        def place(*a, **k):
            seen.append(name)
            if before and len(seen) == n:
                raise Died()
            r = real(*a, **k)
            if len(seen) == n:
                raise Died()
            return r
        setattr(w.k, name, place)
        return real
    names = [x for x in ("place_buy", "place_wing_buy", "place_sell_entry") if hasattr(w.k, x)]
    reals = {x: wrap(x) for x in names}
    return lambda: [setattr(w.k, x, r) for x, r in reals.items()]


# ═══ the normal day: exactly what the app did before this change ═══════════════════════════
# Recorded from the code at 7df4fe21 (the commit before the change) with golden() below.
GOLDEN_ORDERS = [
    ["OID7", "BUY", "NIFTY26N1726100CE", 130, 4.65, 4.6, "COMPLETE", 15],
    ["OID8", "BUY", "NIFTY26N1724100PE", 130, 4.75, 4.7, "COMPLETE", 15],
    ["OID9", "SELL", "NIFTY26N1725300CE", 130, 95.05, 97.0, "COMPLETE", 15],
    ["OID10", "SELL", "NIFTY26N1724950PE", 130, 95.05, 97.0, "COMPLETE", 15],
    ["OID11", "BUY", "NIFTY26N1725300CE", 130, 128.25, 127.0, "COMPLETE", 15],
    ["OID12", "BUY", "NIFTY26N1724950PE", 130, 97.95, 97.0, "COMPLETE", 15],
    ["OID13", "SELL", "NIFTY26N1726100CE", 130, 4.55, 4.6, "COMPLETE", 15],
    ["OID14", "SELL", "NIFTY26N1724100PE", 130, 4.65, 4.7, "COMPLETE", 15],
]
GOLDEN_ROWS = [                                                  # {} = the strategy id
    ["{}_L3", "NIFTY26N1726100CE", 4.6, 130, "TSG", "CLOSED", "LONG", "{}_2026-11-13", "L3", 4.6, "OID13", "MTM_SL"],
    ["{}_L4", "NIFTY26N1724100PE", 4.7, 130, "TSG", "CLOSED", "LONG", "{}_2026-11-13", "L4", 4.7, "OID14", "MTM_SL"],
    ["{}_L1", "NIFTY26N1725300CE", 97.0, 130, "TSG", "CLOSED", "SHORT", "{}_2026-11-13", "L1", 127.0, "OID11", "MTM_SL"],
    ["{}_L2", "NIFTY26N1724950PE", 97.0, 130, "TSG", "CLOSED", "SHORT", "{}_2026-11-13", "L2", 97.0, "OID12", "MTM_SL"],
]
_CORE = ("entry_date iv_armed_used iv_sl_delta_pts iv_sl_pct legs mtm_sl mtm_sl_hard_mult mtm_target peak_mtm "
         "realized skip_reason state trough_mtm wing_notes").split()
_CORE2 = ("adj_after_iv adj_after_sl adj_ce_max adj_cutoff adj_fail adj_pe_max adj_sl_expiry_only adj_sl_from "
          "adj_sl_pct adj_tp_pct adj_trail_arm_pct adj_trail_pct bank_base bank_cutoff bank_fail bank_max "
          "bank_target banks is_expiry n_new noon_be_pct noon_cap noon_check noon_done noon_min_mtm "
          "noon_move_pct noon_on noon_qty noon_stop_pct noon_time pending post_sl spot_ref spot_src stopped").split()
_LEG = ("action entry_iv entry_order_id entry_price exit_price exit_reason exit_ts expiry iv_threshold "
        "last_iv last_mark leg_id opt_type qty state strike symbol").split()
_LEG2 = ("adj adj_best be_on cap kind noon noon_chk root stop_px").split()
GOLDEN = {sid: {"orders": GOLDEN_ORDERS,
                "rows": [[x.replace("{}", sid) if isinstance(x, str) else x for x in r] for r in GOLDEN_ROWS],
                "core_keys": sorted(_CORE + (_CORE2 if sid == "TSG_V2" else [])),
                "leg_keys": sorted(_LEG + (_LEG2 if sid == "TSG_V2" else []))} for sid in SIDS}
KEYS = ["core", "entry_date", "exit_fills", "exit_settled", "exit_working", "expiry", "group_id", "live_rows",
        "meta", "paper", "paper_rows", "pending_exits", "sibling", "version"]


def golden(sid):
    w = World(sid)
    w.step(9, 16)
    entered = sorted(w.file())
    w.step(9, 17)
    k = w.k
    for s in list(k.px):
        if s.endswith("CE") and k.px[s] > 20:
            k.px[s] = k.px[s] + 30                              # the call side runs: basket stop
    w.step(9, 18)
    w.step(9, 19)
    rows = SQ.get_conn().execute(
        "SELECT slot, symbol, entry_price, qty, buy_order_id, state, trade_direction, group_id, trade_class, "
        "exit_price, exit_order_id, exit_reason FROM trades WHERE strategy_id=? ORDER BY rowid", (sid,)).fetchall()
    return {"orders": [[o["order_id"], o["transaction_type"], o["tradingsymbol"], o["quantity"], o["price"],
                        o["average_price"], o["status"], len(o["tag"])] for o in w.sent()],
            "rows": [list(r) for r in rows],
            "entered_keys": entered, "keys": sorted(w.file()),
            "core_keys": sorted(w.file()["core"]), "leg_keys": sorted(w.file()["core"]["legs"]["L1"]),
            "state": w.m._core.state, "mine": w.mine()}


def normal_day():
    for sid in SIDS:
        g, want = golden(sid), GOLDEN[sid]
        # TC-TSGCR-0001
        check(f"0001 {NAME[sid]}: a normal LIVE day sends the same orders (count, order of legs, prices)",
              g["orders"] == want["orders"], f"{g['orders']}\n            {want['orders']}")
        # TC-TSGCR-0002
        check(f"0002 {NAME[sid]}: …and writes the same trade rows", g["rows"] == want["rows"],
              f"{g['rows']}\n            {want['rows']}")
        # TC-TSGCR-0003
        check(f"0003 {NAME[sid]}: …and the same fields in the state file, after the entry and after the exit",
              g["entered_keys"] == g["keys"] == KEYS and g["core_keys"] == want["core_keys"]
              and g["leg_keys"] == want["leg_keys"], f"{g['entered_keys']} {g['keys']}")


# ═══ on disk before the first order ════════════════════════════════════════════════════════
def on_disk_first():
    for sid in SIDS:
        w = World(sid)
        seen = []
        for name in ("place_buy", "place_wing_buy", "place_sell_entry"):
            if not hasattr(w.k, name):
                continue

            def place(*a, _r=getattr(w.k, name), **k):
                p = w.f.tmp / f"{sid}_session.json"
                d = json.loads(p.read_text()) if p.exists() else {}
                seen.append((d.get("entry_date"), {i: x["state"] for i, x in ((d.get("core") or {}).get("legs") or {}).items()}))
                return _r(*a, **k)
            setattr(w.k, name, place)
        w.step(9, 16)
        P, O = "PENDING_ENTRY", "OPEN"
        want = [("2026-11-13", {i: (O if i in ORDER[:n] else P) for i in ("L1", "L2", "L3", "L4")}) for n in range(4)]
        # TC-TSGCR-0004
        check(f"0004 {NAME[sid]}: before each order goes out, the file already says the day is entered, "
              "lists all four legs, and shows every earlier leg as open", seen == want, seen)
        # TC-TSGCR-0005
        w2 = World(sid)
        w2.m._persist = lambda: False                           # the disk refuses every write
        quiet(w2.eng._step, w2.now)
        check(f"0005 {NAME[sid]}: when the entry cannot be written down, no order is sent and the owner is told",
              not w2.sent() and w2.crit() and w2.m.latched_today(), f"sent={len(w2.sent())} {w2.crit()}")


def held_for_a_moment():
    # the file is only held for a moment (a virus scanner on Windows): six tries, then it goes on
    for sid in SIDS:
        w, real, n = World(sid), os.replace, [0]

        def held(a, b, _n=n, _r=real):
            if str(b).endswith("_session.json"):
                _n[0] += 1
                if 2 <= _n[0] < 6:                              # the note of the second leg, four times
                    raise PermissionError("in use")
            return _r(a, b)
        os.replace = held
        try:
            w.step(9, 16)
        finally:
            os.replace = real
        # TC-TSGCR-0006
        check(f"0006 {NAME[sid]}: the state file cannot be replaced for a moment in the middle of the entry: the "
              "entry waits and completes, no leg is closed again",
              len(w.mine()) == 4 and len(w.sent()) == 4 and not w.crit(), f"{w.mine()} {w.crit()}")


# ═══ the app dies after leg n ══════════════════════════════════════════════════════════════
def crash_cases():
    for sid in SIDS:
        for how, die, base in (("leg {} was booked", die_after_booked, 10),
                               ("the broker took order {}, before the app saved it", die_after_accept, 20)):
            for n in (1, 2, 3, 4):
                w = World(sid)
                undo = die(w, n)
                died = w.enter_and_die()
                if undo:
                    undo()
                at = how.format(n)
                w = w.restart()
                before = len(w.sent())
                w.step(9, 17)                                   # still inside the entry window
                w.step(9, 18)
                buys_sells = [(o["transaction_type"], o["tradingsymbol"][-7:]) for o in w.sent()[:before]]
                again = [x for x in [(o["transaction_type"], o["tradingsymbol"][-7:]) for o in w.sent()[before:]]
                         if x in buys_sells]
                ok1, cnt = w.once()
                # TC-TSGCR-0010 / 0020
                check(f"{base:04d} {NAME[sid]}: the app dies after {at}: no second entry after the restart",
                      died and not again and ok1 and w.m.latched_today(), f"died={died} again={again} {cnt}")
                if n < 4:
                    # TC-TSGCR-0011 / 0021
                    check(f"{base + 1:04d} {NAME[sid]}: …({n}) the half entry is closed again, once, and the day stays closed",
                          not w.mine() and not w.open_rows() and not w.m.has_open_day()
                          and not w.k.open_orders(), f"left={w.mine()} rows={[tuple(r) for r in w.open_rows()]} {w.legs()}")
                    # TC-TSGCR-0012 / 0022
                    msg = next((m for m in w.crit() if "middle of today's entry" in m), "")
                    check(f"{base + 2:04d} {NAME[sid]}: …({n}) one critical alert says what was found and what was done",
                          msg and "closed again" in msg and "No new entry today" in msg
                          and len([m for m in w.crit() if "middle of today's entry" in m]) == 1
                          and any(a[0] == "watch" for a in w.alerts), w.alerts)
                else:
                    # TC-TSGCR-0013 / 0023
                    check(f"{base + 3:04d} {NAME[sid]}: …(4) the entry was complete: the day goes on with four legs, "
                          "four trade rows and its entry marks",
                          len(w.mine()) == 4 and [r[0] for r in w.open_rows()] == ["L1", "L2", "L3", "L4"]
                          and w.m.has_open_day() and sorted(w.file()) == KEYS
                          and w.m._core.legs["L1"].entry_iv and w.m._sibling.get("L1")
                          and (sid == "TSG_V1" or w.m._core.spot_ref),
                          f"{w.mine()} rows={[tuple(r) for r in w.open_rows()]} {w.legs()} {sorted(w.file())}")
                r = w.kill()
                # TC-TSGCR-0014 / 0024
                check(f"{base + 4:04d} {NAME[sid]}: …({n}) KILL ends flat at the broker and says so",
                      r["flat"] is True and not w.mine() and not w.k.open_orders() and not w.open_rows(),
                      f"{r} left={w.mine()}")
                # TC-TSGCR-0015 / 0025
                net = {s: q for s, q in w.k.net.items() if q}
                check(f"{base + 5:04d} {NAME[sid]}: …({n}) Icarus keeps every contract it holds",
                      net == w.others and len(w.others) == 4, f"{net} vs {w.others}")


def kill_first():
    """KILL straight after the restart, before the engine has looked at anything."""
    for sid in SIDS:
        for n in (1, 2, 3, 4):
            w = World(sid)
            undo = die_after_accept(w, n)
            w.enter_and_die()
            undo()
            w = w.restart()
            r = w.kill()
            net = {s: q for s, q in w.k.net.items() if q}
            # TC-TSGCR-0026
            check(f"0026 {NAME[sid]}: KILL right after the restart (order {n} taken, not saved) closes every leg, "
                  "Icarus untouched", r["flat"] is True and net == w.others, f"{r} left={w.mine()}")


def never_sent():
    for sid in SIDS:
        w = World(sid)
        undo = die_after_accept(w, 3, before=True)
        w.enter_and_die()
        undo()
        w = w.restart()
        r = w.kill()
        # TC-TSGCR-0030
        check(f"0030 {NAME[sid]}: an order noted under a minute ago and not in the order book: KILL closes the two "
              "known legs but is not flat, and names the order",
              r["flat"] is False and any(F.S_IC_CE in d for d in r["detail"]) and not w.mine(), f"{r} {w.mine()}")
        w.step(9, 18)
        # TC-TSGCR-0031
        check(f"0031 {NAME[sid]}: …a minute later it counts as never sent: flat, nothing sent for it",
              w.kill()["flat"] is True and not w.mine() and not w.sent("SELL")[2:]
              and any("never reached the broker" in m for m in w.crit()), f"{w.mine()} {w.crit()}")


def working_and_partial():
    for sid in SIDS:
        # the third order rests in the book, unfilled
        w = World(sid)
        real = w.k.place_sell_entry
        w.k.place_sell_entry = lambda symbol, token, qty: (w.k._new_order(symbol, "SELL", qty, 1e9), 1e9, qty)
        undo = die_after_accept(w, 3)
        w.enter_and_die()
        undo()
        w.k.place_sell_entry = real
        w = w.restart()
        w.step(9, 17)
        # TC-TSGCR-0032
        check(f"0032 {NAME[sid]}: an entry order still working at the broker is cancelled, the open legs are closed",
              not w.k.open_orders() and not w.mine() and w.kill()["flat"], f"{w.k.open_orders()} {w.mine()}")

        # the third order fills in part
        w = World(sid)
        w.k.partial_once[F.S_IC_CE] = 65
        undo = die_after_accept(w, 3)
        w.enter_and_die()
        undo()
        w = w.restart()
        w.step(9, 17)
        w.step(9, 18)
        # TC-TSGCR-0033
        check(f"0033 {NAME[sid]}: an entry order filled in part (65 of 130): those 65 are bought back once",
              not w.k.open_orders() and not w.mine() and w.once()[1].get((F.S_IC_CE[-7:], "BUY")) == 65
              and w.kill()["flat"], f"{w.mine()} {w.once()[1]}")

        # …and the app dies while buying them back
        w = World(sid)
        w.k.partial_once[F.S_IC_CE] = 65
        real_exit = w.k.place_buy_exit

        def dying_exit(*a, **k):
            real_exit(*a, **k)
            raise Died()
        w.k.place_buy_exit = dying_exit
        w.enter_and_die()
        w.k.place_buy_exit = real_exit
        w = w.restart()
        for _ in range(3):
            w.step()
        # TC-TSGCR-0034
        check(f"0034 {NAME[sid]}: …the app dies again during that buy-back: still bought back only once",
              not w.mine() and w.once()[1].get((F.S_IC_CE[-7:], "BUY")) == 65 and w.kill()["flat"],
              f"{w.mine()} {w.once()[1]}")


def order_not_recognised():
    """The order went through but the order book does not show the tag it was sent under."""
    for sid in SIDS:
        w = World(sid)
        undo = die_after_accept(w, 3)
        w.enter_and_die()
        undo()
        tag = w.sent()[-1]["tag"]
        w.sent()[-1]["tag"] = ""
        w = w.restart()
        w.step(9, 18)
        n, r = len(w.sent()), w.m.open_exposure()
        # TC-TSGCR-0036
        check(f"0036 {NAME[sid]}: the broker holds the short but no order carries the entry's tag: it is not called "
              "'never sent'; the owner is told and the day stays closed",
              r[0] == 3 and n == 3 and w.m.latched_today() and not w.m._core.legs["L1"].state == "DEAD"
              and any("without an order" in m and F.S_IC_CE in m for m in w.crit()), f"{r} {n} {w.crit()}")
        w.sent()[-1]["tag"] = tag
        w.step()
        # TC-TSGCR-0037
        check(f"0037 {NAME[sid]}: …recognised later: the half entry is closed, once",
              not w.mine() and w.once()[1].get((F.S_IC_CE[-7:], "BUY")) == 130, f"{w.mine()} {w.once()[1]}")


def dies_while_undoing():
    """A leg is refused in a normal entry and the app dies while it closes the others."""
    for sid in SIDS:
        w = World(sid)
        w.k.reject[F.S_IC_CE] = "Insufficient funds"
        real = w.k.place_market_sell

        def dying(*a, **k):
            real(*a, **k)
            raise Died()
        w.k.place_market_sell = dying
        died = w.enter_and_die()
        w.k.place_market_sell = real
        w.k.reject.clear()
        w = w.restart()
        for _ in range(3):
            w.step()
        # TC-TSGCR-0035
        check(f"0035 {NAME[sid]}: a leg is refused and the app dies while closing the hedges: after the restart each "
              "hedge is sold once and the day stays closed",
              died and not w.mine() and len(w.sent("SELL")) == 3 and not w.m.has_open_day()
              and w.m.latched_today() and w.kill()["flat"],
              f"died={died} {w.mine()} {[(o['tradingsymbol'][-7:], o['status']) for o in w.sent('SELL')]}")


# ═══ the broker cannot be read after the restart ═══════════════════════════════════════════
def unreadable():
    for sid in SIDS:
        for what in ("not logged in", "positions unreadable", "order book unreadable"):
            w = World(sid)
            undo = die_after_accept(w, 4)
            w.enter_and_die()
            undo()
            w = w.restart()
            book = w.k.get_orders

            def no_book(*a, **k):
                raise RuntimeError("order book timeout")
            off = (lambda v: setattr(w.k, "logged_in", v)) if what == "not logged in" else \
                (lambda v: setattr(w.k, "positions_readable", v)) if what == "positions unreadable" else \
                (lambda v: setattr(w.k, "get_orders", book if v else no_book))
            off(False)
            n = len(w.sent())
            w.step(9, 17)
            w.step(9, 18)
            # TC-TSGCR-0040
            check(f"0040 {NAME[sid]}: {what} after the restart: nothing is sent, nothing is given up, the known legs "
                  "stay under watch and the owner is told once",
                  len(w.sent()) == n and w.m.has_open_day() and w.m.latched_today()
                  and len([m for m in w.crit() if "cannot be read" in m]) == 1, f"sent {n}->{len(w.sent())} {w.alerts}")
            # TC-TSGCR-0041
            v = KS._v_tsg() if sid == "TSG_V1" else KS._v_tsg2()
            check(f"0041 {NAME[sid]}: …the KILL check does not read flat", v != 0, v)
            for _ in range(5):
                w.step()
            # TC-TSGCR-0042
            check(f"0042 {NAME[sid]}: …it keeps asking and tells the owner again after five minutes",
                  len([m for m in w.crit() if "cannot be read" in m]) == 2, w.crit())
            off(True)
            w.step()
            # TC-TSGCR-0043
            check(f"0043 {NAME[sid]}: …readable again: order 4 is found, the day goes on with four legs",
                  len(w.mine()) == 4 and w.m.has_open_day() and len(w.sent()) == n and len(w.open_rows()) == 4,
                  f"{w.mine()} {w.legs()}")
            # TC-TSGCR-0044
            check(f"0044 {NAME[sid]}: …and KILL ends flat, Icarus untouched",
                  w.kill()["flat"] is True and {s: q for s, q in w.k.net.items() if q} == w.others, w.mine())

        # the basket stop still works on the legs that are known
        w = World(sid)
        undo = die_after_accept(w, 4)
        w.enter_and_die()
        undo()
        w = w.restart()
        w.k.positions_readable = False
        w.step(9, 17)
        w.k.px[F.S_IC_CE] = w.k.px[F.S_IC_CE] + 30              # 30 × 130 = −3,900 < −3,000
        w.step(9, 18)
        # TC-TSGCR-0045
        check(f"0045 {NAME[sid]}: …while it cannot be read, the day's stop loss still closes the known legs",
              not [q for s, q in w.mine().items() if s != F.S_IC_PE[-7:]], w.mine())
        w.k.positions_readable = True
        w.step(9, 19)
        # TC-TSGCR-0046
        check(f"0046 {NAME[sid]}: …and the leg found later is closed too, not kept alone",
              not w.mine() and w.kill()["flat"], f"{w.mine()} {w.legs()}")


# ═══ paper ═════════════════════════════════════════════════════════════════════════════════
def paper():
    for sid in SIDS:
        for n in (1, 3, 4):
            w = World(sid, mode="PAPER")
            real, seen = TS.insert_paper_trade, []

            def dying(**k):
                real(**k)
                seen.append(1)
                if len(seen) == n:
                    raise Died()
            TS.insert_paper_trade = dying
            died = w.enter_and_die()
            w = w.restart()
            w.step(9, 17)
            w.step(9, 18)
            rows = [r[0] for r in w.open_rows("paper_trades")]
            # TC-TSGCR-0050
            check(f"0050 {NAME[sid]}: PAPER, the app dies after paper leg {n}: one paper entry, four paper rows, "
                  "nothing at the broker",
                  died and rows == ["L1", "L2", "L3", "L4"] and not w.sent() and w.m.has_open_day()
                  and not w.crit(), f"died={died} {rows} sent={len(w.sent())} {w.crit()}")
            r = w.kill()
            # TC-TSGCR-0051
            check(f"0051 {NAME[sid]}: …KILL closes the four paper rows", r["flat"] is True and not w.open_rows("paper_trades"),
                  f"{r} {[tuple(x) for x in w.open_rows('paper_trades')]}")


# ═══ old and new state files ═══════════════════════════════════════════════════════════════
def files():
    for sid in SIDS:
        w = World(sid)
        w.step(9, 16)
        d = w.file()
        # TC-TSGCR-0055
        check(f"0055 {NAME[sid]}: a state file without the new field loads as before",
              "entry_wip" not in d and len(w.restart().m._core.open_ids()) == 4, sorted(d))
        w = World(sid)
        undo = die_after_accept(w, 3)
        w.enter_and_die()
        undo()
        d = w.file()
        # TC-TSGCR-0056 — an older version builds the core straight from these two dicts
        check(f"0056 {NAME[sid]}: a file from the middle of the entry has one extra top-level field only; the day "
              "and the legs keep the fields an older version knows",
              sorted(set(d) - set(KEYS)) == ["entry_wip"] and sorted(d["core"]) == GOLDEN[sid]["core_keys"]
              and sorted(d["core"]["legs"]["L1"]) == GOLDEN[sid]["leg_keys"], sorted(d))
        (w.f.tmp / f"{sid}_session.json").write_text('{"entry_date": "2026-11-13", "entry_wip": 7')
        # TC-TSGCR-0057
        w = w.restart()
        check(f"0057 {NAME[sid]}: a damaged state file does not stop the app; the open trade rows keep the day latched",
              w.m._core is None and w.m.latched_today(), (w.m._core, w.m._entry_date))


# ═══ KILL and rows nobody manages ══════════════════════════════════════════════════════════
def verifier(w):
    return KS._v_tsg() if w.sid == "TSG_V1" else KS._v_tsg2()


def unknown_rows():
    for sid in SIDS:
        w = World(sid)
        w.step(9, 16)
        (w.f.tmp / f"{sid}_session.json").unlink()              # the state is lost, the position is not
        n = len(w.sent())
        w = w.restart()
        # TC-TSGCR-0060
        check(f"0060 {NAME[sid]}: four open LIVE rows of today the app does not know: a critical alert names them",
              any("does not know" in m and F.S_IC_CE in m and F.S_IC_PE in m for m in w.crit()), w.alerts)
        w.step(9, 17)
        # TC-TSGCR-0061
        check(f"0061 {NAME[sid]}: …and the day is not entered a second time", len(w.sent()) == n, len(w.sent()) - n)
        # TC-TSGCR-0062
        check(f"0062 {NAME[sid]}: …the KILL check counts the four legs", verifier(w) == 4, verifier(w))
        w.k.positions_readable = False
        r = w.kill()
        # TC-TSGCR-0063
        check(f"0063 {NAME[sid]}: …KILL with the broker unreadable sends nothing, is not flat, and names what is open",
              r["flat"] is False and len(w.sent()) == n and any(F.S_IC_CE in d for d in r["detail"]), r)
        w.k.positions_readable = True
        r = w.kill()
        # TC-TSGCR-0064
        check(f"0064 {NAME[sid]}: …KILL with the broker readable closes exactly the strategy's own legs, Icarus untouched",
              r["flat"] is True and {s: q for s, q in w.k.net.items() if q} == w.others and not w.open_rows()
              and verifier(w) == 0, f"{r} {w.mine()}")

        # the position on the shared contract is Icarus's alone
        w = World(sid)
        w.step(9, 16)
        (w.f.tmp / f"{sid}_session.json").unlink()
        w.k.manual(F.S_IC_CE, "BUY", 130)                       # bought back by hand: only Icarus's is left
        w = w.restart()
        r = w.kill()
        # TC-TSGCR-0065
        check(f"0065 {NAME[sid]}: a row whose contract at the broker is all Icarus's: KILL does not buy it back, "
              "is not flat, and names it",
              r["flat"] is False and any(F.S_IC_CE in d for d in r["detail"])
              and {s: q for s, q in w.k.net.items() if q} == w.others, f"{r} {w.mine()}")

        # memory says closed, the broker still shows our share
        w = World(sid)
        w.step(9, 16)
        w.kill()
        v0 = verifier(w)
        w.k.manual(F.W_TS_PE, "BUY", 130)
        # TC-TSGCR-0066
        check(f"0066 {NAME[sid]}: a leg the app thinks closed but the broker still shows: KILL is not flat and names it",
              v0 == 0 and verifier(w) == 1 and w.kill()["flat"] is False
              and any(F.W_TS_PE in d for d in w.kill()["detail"]), (v0, verifier(w), w.kill()))

        # nothing at all
        w = World(sid)
        w.k.logged_in = False
        r = w.kill()
        # TC-TSGCR-0067
        check(f"0067 {NAME[sid]}: no entry today and no open row: KILL is flat even before the broker login",
              r == {"ok": True, "flat": True, "closed": []} and verifier(w) == 0, r)


def kill_button():
    """The KILL button itself (kill_switch.kill), with the settings and the waiting faked."""
    for sid in SIDS:
        w = World(sid)
        undo = die_after_accept(w, 4)
        w.enter_and_die()
        undo()
        w = w.restart()
        flips, watch = [], []
        saved = (KS._mode, KS._flip_to_paper, KS.SETTLE_SECS, KS._spawn, KS._sleep, dict(KS._ADAPTERS))
        KS._mode, KS._flip_to_paper = (lambda s: "LIVE"), (lambda s: (flips.append(s), True)[1])
        KS.SETTLE_SECS, KS._spawn, KS._sleep = 0, watch.append, (lambda s: None)
        KS.register_adapter(sid, w.m.kill_all)
        try:
            w.k.positions_readable = False
            r1, left1 = quiet(KS.kill, sid), w.mine()
            w.k.positions_readable = True
            r2 = quiet(KS.kill, sid)
        finally:
            KS._mode, KS._flip_to_paper, KS.SETTLE_SECS, KS._spawn, KS._sleep = saved[:5]
            KS._ADAPTERS.clear()
            KS._ADAPTERS.update(saved[5])
        # TC-TSGCR-0069
        check(f"0069 {NAME[sid]}: KILL while order 4 cannot be checked: the known legs are closed, the report names "
              "the open contract, the mode stays LIVE and a watch starts; KILL again when readable: flat, PAPER",
              r1["ok"] is False and left1 == {F.S_IC_PE[-7:]: -130} and any(F.S_IC_PE in d for d in r1["detail"])
              and len(watch) == 1 and r2["ok"] is True and flips == [sid] and not w.mine(),
              f"{r1} {left1} {r2} {flips}")


def verifier_without_manager():
    w = World("TSG_V1")
    w.step(9, 16)
    TR._MANAGER = None
    # TC-TSGCR-0068
    check("0068 Tigris not started in this run, four open LIVE rows: the KILL check says four, not flat",
          KS._v_tsg() == 4, KS._v_tsg())
    w = World("TSG_V2")
    w.step(9, 16)
    TR._MANAGER2 = None
    check("0068 Tigris 2 not started in this run, four open LIVE rows: the KILL check says four, not flat",
          KS._v_tsg2() == 4, KS._v_tsg2())


# ═══ an exit that is not confirmed keeps being retried by the engine ═══════════════════════
def stuck_exit_retried():
    for sid in SIDS:
        w = World(sid)
        undo = die_after_booked(w, 3)
        w.enter_and_die()
        w = w.restart()
        w.k.cancel_ok = w.k.modify_ok = False
        w.k.stale_ltp[F.S_IC_CE] = 1.0                          # the buy-back rests far below the market
        w.step(9, 17)
        # TC-TSGCR-0070
        check(f"0070 {NAME[sid]}: the half entry's short cannot be bought back yet: its hedge is kept",
              w.mine().get(F.S_IC_CE[-7:]) == -130 and w.mine().get(F.W_SHARED[-7:]) == 130, w.mine())
        w.k.stale_ltp.clear()
        w.k.cancel_ok = w.k.modify_ok = True
        for _ in range(3):
            w.step()
        # TC-TSGCR-0071
        check(f"0071 {NAME[sid]}: …the engine tries again every minute until it is closed, once",
              not w.mine() and w.once()[1].get((F.S_IC_CE[-7:], "BUY")) == 130, f"{w.mine()} {w.once()[1]}")
        assert undo is None

        # no crash at all: the day's stop loss, and one buy-back does not go through
        w = World(sid)
        w.step(9, 16)
        w.step(9, 17)
        w.k.cancel_ok = w.k.modify_ok = False
        w.k.stale_ltp[F.S_IC_PE] = 1.0
        w.k.px[F.S_IC_CE] += 30
        w.step(9, 18)
        stuck = w.mine()
        w.k.stale_ltp.clear()
        w.k.cancel_ok = w.k.modify_ok = True
        w.k.market_open = False
        w.step(9, 19)
        shut = w.mine()
        w.k.market_open = True
        for _ in range(3):
            w.step()
        # TC-TSGCR-0072
        check(f"0072 {NAME[sid]}: on a normal day a stop-loss exit that is not confirmed is tried again every minute "
              "by the engine, as its alert promises",
              stuck.get(F.S_IC_PE[-7:]) == -130 and not w.mine()
              and w.once()[1].get((F.S_IC_PE[-7:], "BUY")) == 130, f"{stuck} {w.mine()} {w.legs()}")
        if sid == "TSG_V1":
            # TC-TSGCR-0073
            check("0073 Tigris: …but not while the market is closed", shut == stuck, f"{stuck} {shut}")


# ═══ Tigris 2's orders during the day ══════════════════════════════════════════════════════
def landing_world():
    w = World("TSG_V2")
    w.step(9, 16)
    # an IV stop has queued a CE buy: it lands at the next minute
    w.m._core.pending.append({"kind": "IV", "src": "L1", "root": "L1", "opt_type": "CE", "cap": 40.0,
                              "qty": 130, "action": "BUY"})
    w.m._persist()
    return w


ADJ = F.sym(25600, "CE")


def landing_crash():
    for how in ("taken", "booked", "before"):
        w = landing_world()
        undo = None
        if how == "booked":
            die_after_booked(w, 1)
        else:
            undo = die_after_accept(w, 1, before=(how == "before"))
        w.now = w.f.now = AT(9, 17)
        died = w.enter_and_die()
        if undo:
            undo()
        w = w.restart()
        w.step(9, 18)
        w.step(9, 19)
        got = w.mine().get(ADJ[-7:], 0)
        want = 0 if how == "before" else 130
        # TC-TSGCR-0080
        check(f"0080 Tigris 2: the app dies on a buy during the day ({how}): after the restart it is there "
              f"{'not at all' if how == 'before' else 'once'}, never twice, and the basket stays open",
              died and got == want and len([o for o in w.sent("BUY") if o["tradingsymbol"] == ADJ]) == want // 130
              and all(w.m._core.legs[i].state == "OPEN" for i in ("L1", "L2", "L3", "L4"))
              and len(w.open_rows()) == 4 + want // 130, f"died={died} {got} {w.legs()} {w.alerts}")
        # TC-TSGCR-0081
        check(f"0081 Tigris 2: …({how}) KILL ends flat, Icarus untouched",
              w.kill()["flat"] is True and {s: q for s, q in w.k.net.items() if q} == w.others and not w.open_rows(),
              w.mine())


def landing_unreadable():
    w = landing_world()
    undo = die_after_accept(w, 1)
    w.now = w.f.now = AT(9, 17)
    w.enter_and_die()
    undo()
    w = w.restart()
    w.k.positions_readable = False
    w.m._core.pending.append({"kind": "IV", "src": "L2", "root": "L2", "opt_type": "CE", "cap": 70.0,
                              "qty": 130, "action": "BUY"})
    n = len(w.sent())
    w.step(9, 18)
    # TC-TSGCR-0082
    check("0082 Tigris 2: while that buy cannot be checked, no further order is opened and the basket stays under watch",
          len(w.sent()) == n and w.m.has_open_day() and not w.m._core.pending
          and any("cannot be read" in m for m in w.crit()), f"{n}->{len(w.sent())} {w.alerts}")
    w.k.positions_readable = True
    w.k.partial_once.clear()
    w.step(9, 19)
    # TC-TSGCR-0083
    check("0083 Tigris 2: …readable again: the buy is found and kept, once",
          w.mine().get(ADJ[-7:]) == 130 and len(w.sent()) == n and len(w.open_rows()) == 5, f"{w.mine()} {w.alerts}")


def landing_two_at_once():
    """Two orders of the same minute (a bank re-entry sells a call and a put): the app dies in the first."""
    for how in ("taken", "booked"):
        w = landing_world()
        w.m._core.pending.append({"kind": "IV", "src": "L2", "root": "L2", "opt_type": "PE", "cap": 40.0,
                                  "qty": 130, "action": "BUY"})
        w.m._persist()
        undo = die_after_booked(w, 1) if how == "booked" else die_after_accept(w, 1)
        w.now = w.f.now = AT(9, 17)
        died = w.enter_and_die()
        if undo:
            undo()
        w = w.restart()
        w.step(9, 18)
        w.step(9, 19)
        # TC-TSGCR-0084
        check(f"0084 Tigris 2: two buys are due in one minute and the app dies in the first ({how}): after the restart "
              "both are there, once each",
              died and len(w.sent("BUY")) == 4 and len(w.open_rows()) == 6 and w.once()[0],
              f"died={died} {w.once()[1]} {[tuple(r) for r in w.open_rows()]}")
        # TC-TSGCR-0085
        check(f"0085 Tigris 2: …({how}) KILL ends flat and opens nothing more, Icarus untouched",
              w.kill()["flat"] is True and {s: q for s, q in w.k.net.items() if q} == w.others and not w.open_rows(),
              w.mine())
        # …and KILL straight after the restart: the second one is not sent any more
    w = landing_world()
    w.m._core.pending.append({"kind": "IV", "src": "L2", "root": "L2", "opt_type": "PE", "cap": 40.0,
                              "qty": 130, "action": "BUY"})
    w.m._persist()
    undo = die_after_accept(w, 1)
    w.now = w.f.now = AT(9, 17)
    w.enter_and_die()
    undo()
    w = w.restart()
    r = w.kill()
    for _ in range(2):
        w.step()
    # TC-TSGCR-0086
    check("0086 Tigris 2: …KILL straight after the restart closes everything; the second buy is never sent",
          r["flat"] is True and not w.mine() and len(w.sent("BUY")) == 5, f"{r} {w.mine()} {len(w.sent('BUY'))}")


def landing_basket_gone():
    """The app dies while a bank re-entry sells its call; the broker cannot be read after the restart, and the day's
    stop loss closes the basket in the meantime. The short found later has no hedge any more."""
    w = World("TSG_V2")
    w.step(9, 16)
    w.step(9, 17)
    quiet(w.m._execute_exits, ["L1", "L2"], "MTM_BANK")
    w.m._core.pending.append({"kind": "BANK", "src": "L1", "root": "L1", "opt_type": "CE", "cap": 100.0,
                              "qty": 130, "action": "SELL", "n": 1})
    w.m._persist()
    undo = die_after_accept(w, 1)
    w.now = w.f.now = AT(9, 18)
    died = w.enter_and_die()
    undo()
    w = w.restart()
    w.k.positions_readable = False
    w.step(9, 19)
    w.m._core.realized = -9000.0                                # the day's stop loss is through
    w.step(9, 20)
    hedges = [q for q in w.mine().values() if q > 0]
    w.m._core.realized = 0.0                                    # …and the found leg alone would not trip it again
    w.k.positions_readable = True
    w.step(9, 21)
    w.step(9, 22)
    # TC-TSGCR-0087
    check("0087 Tigris 2: a bank re-entry's short is found after a restart, but the day's stop loss has closed the "
          "basket meanwhile: the short is bought back, not kept without its hedge",
          died and not hedges and not w.mine() and w.kill()["flat"]
          and w.once()[1].get((F.S_IC_CE[-7:], "SELL")) == w.once()[1].get((F.S_IC_CE[-7:], "BUY")) == 260
          and any("was closed again" in m for m in w.crit()),
          f"died={died} hedges={hedges} {w.mine()} {w.legs()} {w.alerts}")


def landing_much_later():
    """Two orders of one minute, the app dies in the first, and the broker cannot be read for two hours."""
    w = landing_world()
    w.m._core.pending.append({"kind": "IV", "src": "L2", "root": "L2", "opt_type": "PE", "cap": 40.0,
                              "qty": 130, "action": "BUY"})
    w.m._persist()
    undo = die_after_accept(w, 1)
    w.now = w.f.now = AT(9, 17)
    w.enter_and_die()
    undo()
    w = w.restart()
    w.k.positions_readable = False
    w.step(9, 18)
    w.step(11, 30)
    n = len(w.sent())
    w.k.positions_readable = True
    for _ in range(3):
        w.step()
    # TC-TSGCR-0088
    check("0088 Tigris 2: the second order of 09:17 is dropped, not sent two hours late; the first one is found and kept",
          len(w.sent()) == n and w.mine().get(ADJ[-7:]) == 130 and w.m.has_open_day() and w.kill()["flat"],
          f"{len(w.sent()) - n} sent {w.legs()}")


def given_up_without_proof():
    """No crash: the broker takes the call sale but its answer is lost, so the entry is given up with the short open."""
    for sid in SIDS:
        w = World(sid)
        real = w.k.place_sell_entry

        def lost(*a, _r=real, **k):
            _r(*a, **k)
            raise RuntimeError("Read timed out")
        w.k.place_sell_entry = lost
        w.step(9, 16)
        w.k.place_sell_entry = real
        open_ = w.mine()
        w.k.positions_readable = False
        r = w.kill()
        # TC-TSGCR-0074
        check(f"0074 {NAME[sid]}: a leg was given up as not filled but is open, and the broker cannot be read: KILL is "
              "not flat and names the contract",
              open_ == {F.S_IC_CE[-7:]: -130} and r["flat"] is False and verifier(w) == -1
              and any(F.S_IC_CE in d for d in r["detail"]), f"{open_} {r} {verifier(w)}")
        w.k.positions_readable = True
        # TC-TSGCR-0075
        check(f"0075 {NAME[sid]}: …readable again and closed by hand in Kite: KILL is flat",
              w.kill()["flat"] is False and (w.k.manual(F.S_IC_CE, "BUY", 130), w.kill()["flat"])[1] is True, w.mine())

        # every leg closed on a confirmed fill: an unreadable broker does not turn that into "not flat"
        w = World(sid)
        w.step(9, 16)
        w.kill()
        w.k.positions_readable = False
        # TC-TSGCR-0076
        check(f"0076 {NAME[sid]}: all four legs were closed on confirmed fills: KILL stays flat when the broker cannot be read",
              w.kill()["flat"] is True and verifier(w) == 0, (w.kill(), verifier(w)))


def both_strategies():
    """Tigris and Tigris 2 enter in the same minute, on the same contracts: the app dies in both entries at once."""
    def share(*ws):                                             # one app: both managers answer for what they hold
        for x in ws:
            BT.LEDGER.register(x.sid, x.m._ledger_view)
        TR._MANAGER, TR._MANAGER2 = ws[0].m, ws[1].m
    for a, b in ((1, 4), (2, 2), (3, 3), (4, 1), (4, 3), (4, 4)):
        w1 = World("TSG_V1")
        undo = die_after_accept(w1, a)
        w1.enter_and_die()
        undo()
        w2 = World("TSG_V2", old=w1)
        undo = die_after_accept(w2, b)
        w2.enter_and_die()
        undo()
        r1 = World("TSG_V1", old=w2)
        r2 = World("TSG_V2", old=r1)
        share(r1, r2)
        for mm in (17, 18, 19):
            r1.step(9, mm)
            r2.step(9, mm)
        want = {}
        for x, n in ((r1, a), (r2, b)):
            for leg in x.m._core.legs.values() if n == 4 else ():
                want[leg.symbol[-7:]] = want.get(leg.symbol[-7:], 0) + (-leg.qty if leg.is_short else leg.qty)
        got, k1 = r1.mine(), r1.kill()
        left, k2 = r1.mine(), r2.kill()
        # TC-TSGCR-0090
        check(f"0090 Tigris dies at order {a} and Tigris 2 at order {b}, same contracts: each complete entry goes on, "
              "each half one is closed, neither touches the other's legs",
              got == want and len(r1.m._core.legs) == len(r2.m._core.legs) == 4, f"{got} vs {want}")
        # TC-TSGCR-0091
        check(f"0091 …({a}, {b}) KILL of Tigris leaves Tigris 2 whole; KILL of both ends flat, Icarus untouched",
              k1["flat"] and k2["flat"] and len(left) == (4 if b == 4 else 0) and not r1.mine(), f"{k1} {left} {k2} {r1.mine()}")


if __name__ == "__main__":
    for part in (normal_day, on_disk_first, held_for_a_moment, crash_cases, kill_first, never_sent, working_and_partial,
                 order_not_recognised, dies_while_undoing, unreadable, paper, files, unknown_rows, kill_button, verifier_without_manager, stuck_exit_retried,
                 landing_crash, landing_unreadable, landing_two_at_once,
                 landing_basket_gone, landing_much_later, given_up_without_proof,
                 both_strategies):
        try:
            part()
        except Exception as e:                                  # one broken part must not hide the others
            check(f"{part.__name__} ran to its end", False, repr(e))
    print(f"\n{PASSED[0]} passed, {len(FAILS)} failed")
    sys.exit(1 if FAILS else 0)
