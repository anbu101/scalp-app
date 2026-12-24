# backend/app/engine/test_stop_audit_fleet.py
#
# ── STOP_AUDIT_20261224 ── (TD-342) THE STOP CHECK BESIDE THE REAL FLEET.
#
# The real managers and GTT monitors of test_fleet_live trade on the one fake Zerodha account, their trades go
# to a real trades database, and the stop check runs beside them every 4 minutes through whole days: entry, stop
# hit, stop moved to cost, adjustment, carry over a weekend, morning close, expiry day. In a normal life it must
# say NOTHING; when a stop is taken away it must say so once. It may only read.
#
# Run:  python3 scripts/run_suites.py backend/app/engine/test_stop_audit_fleet.py
from __future__ import annotations

import os
import sqlite3
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

_HERE = Path(__file__).resolve()
sys.path.insert(0, str(_HERE.parents[2]))
sys.path.insert(0, str(_HERE.parent))
os.environ.setdefault("SCALP_TEST_MODE", "1")

import test_fleet_live as FL                                          # noqa: E402
from app.api import closed_recent_routes as CR, fleet_today_routes as F, trade_history_routes as TH   # noqa: E402
from app.db.migrations.runner import run_migrations                   # noqa: E402
from app.engine.ic.ic_live_core import G_CLOSED, L_OPEN               # noqa: E402
from app.engine.tma2.tma2_common import TMA2Repo                      # noqa: E402
from app.engine.vet.vet_common import VetRepo                         # noqa: E402
from app.execution.execution_router import ExecutionRouter            # noqa: E402
from app.recon import recon_core as RC, stop_audit as SA              # noqa: E402

FAILS: list = []
PASSED = [0]
TOLD: list = []
S_VT, S_IC_CE, S_IC_PE = FL.S_VT, FL.S_IC_CE, FL.S_IC_PE


def check(name, cond, detail=""):
    if cond:
        PASSED[0] += 1
    else:
        FAILS.append(name)
    print(f"[{'ok  ' if cond else 'MISS'}] {name}" + (f" — {str(detail)[:600]}" if not cond else ""))


class AuditKite(FL.FleetKite):
    """FleetKite whose GTT and position rows carry what Kite's do: exchange, times of creation and change."""
    wall = datetime(2026, 11, 13, 9, 20)

    def _gtt_rows(self):
        out = []
        for r in super()._gtt_rows():
            g = self.gtts[str(r["id"])]
            if g.setdefault("_st", g["status"]) != g["status"]:
                g["_st"], g["_upd"] = g["status"], self.wall
            g.setdefault("_new", self.wall)
            r["condition"] = dict(r["condition"], exchange="NFO")
            out.append(dict(r, created_at=f"{g['_new']:%Y-%m-%d %H:%M:%S}", updated_at=f"{g.get('_upd', g['_new']):%Y-%m-%d %H:%M:%S}"))
        return out

    def get_open_positions_or_none(self):
        rows = super().get_open_positions_or_none()
        return None if rows is None else [dict(p, exchange="NFO", product="NRML") for p in rows]


class Day:
    """The fleet, its trades database and the check, on one clock."""

    def __init__(self, live, *, ic="IC_V2", rsi_hold=False, tma_carry=False, day=(2026, 11, 13)):
        self.f = FL.Fleet(kite=AuditKite(FL.prices()))
        f, self.k = self.f, self.f.kite
        self.db = str(f.tmp / "book.db")
        with sqlite3.connect(self.db) as c:
            c.row_factory = sqlite3.Row
            run_migrations(c)
        CR._db_path = lambda: self.db
        TH.DB_PATH = self.db
        FL.ICM.insert_trade = FL.TS.insert_trade = self.insert
        FL.ICM.close_trade = FL.TS.close_trade = self.close
        self.sid = ic
        if ic != "IC_V2" or rsi_hold:
            cfg = dict(FL.ICM.load_strategy_config(ic))
            if rsi_hold:
                cfg["rsi_hold"] = {"enabled": True, "rsi_level": 70, "backstop_pct": 55, "from_time": "09:30"}
            FL.ICM.load_strategy_config = lambda sid: dict(cfg)
            f.ic = FL.ICM.ICGroupManager(strategy_id=ic, executor=ExecutionRouter(self.k), ltp_resolver=lambda s: self.k.px.get(s))
            f.ic._sleep, f.ic._clock = self.k.clock.sleep, self.k.clock
            f.icmon = FL.ICMON.ICGTTMonitor(f.ic.executor, f.ic)
        f.t2.repo = TMA2Repo(db_path=self.db)
        if tma_carry:
            real = FL.SL.load_strategy_config_ex
            FL.SL.load_strategy_config_ex = lambda sid: (dict(real(sid)[0], trade_mode="POSITIONAL"), False)
        f.vet.repo = VetRepo(self.db)
        F._allowed = lambda sid: True
        F._mode = lambda sid: "LIVE" if sid in live else "OFF"
        RC.trading_day = lambda d: d.weekday() < 5
        RC.zerodha_strategies = lambda: list(F.FLEET_IDS)
        RC._STATE.pop("pos", None)
        SA._executor = lambda: ExecutionRouter(self.k)
        SA._cfg = lambda sid: {"next_open_time": "09:16"}
        SA.state_path = lambda: f.tmp / "stop_audit.json"
        SA._tell = lambda code, sym, text, severity, phone=True: TOLD.append((f"{f.now:%d %H:%M}", code, sym, text))
        SA._MEM.clear()
        TOLD.clear()
        self.runs, self.wrote = [], 0
        self.goto(day, 9, 19)

    # the trades table, on the simulated clock
    def insert(self, **kw):
        tid = kw.get("trade_id") or f"T{time.monotonic_ns()}"
        with sqlite3.connect(self.db) as c:
            c.execute("INSERT INTO trades (trade_id, strategy_id, slot, symbol, token, entry_time, entry_price, qty, buy_order_id,"
                      " sl_price, tp_price, tp_mode, state, trade_direction, group_id, trade_class)"
                      " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                      (tid, kw["strategy_id"], f"{kw['slot']}_{time.monotonic_ns()}", kw["symbol"], 1, self.ts, kw["entry_price"],
                       kw["qty"], "o", kw.get("sl_price") or 0.0, kw.get("tp_price") or 0.0, kw.get("tp_mode") or "GTT", "PROTECTED",
                       kw.get("trade_direction") or "LONG", kw.get("group_id"), kw.get("trade_class")))
        return tid

    def close(self, **kw):
        with sqlite3.connect(self.db) as c:
            c.execute("UPDATE trades SET exit_time=?, exit_price=?, exit_reason=? WHERE trade_id=?",
                      (self.ts, kw.get("exit_price"), kw.get("exit_reason"), kw.get("trade_id")))

    # the clock
    def goto(self, day, hh, mm):
        self.f.now = datetime(*day, hh, mm, tzinfo=FL.IST)
        self.k.wall = self.f.now.replace(tzinfo=None)

    @property
    def ts(self):
        return int(self.f.now.timestamp())

    def until(self, hh, mm, events=None):
        """Minute by minute to hh:mm: what happens then, both GTT monitors, and the check when it is due."""
        ev = dict(events or {})
        while (self.f.now.hour, self.f.now.minute) < (hh, mm):
            t = self.f.now + timedelta(minutes=1)
            self.goto((t.year, t.month, t.day), t.hour, t.minute)
            fn = ev.pop((t.hour, t.minute), None)
            if fn:
                fn()
            self.f.ic_sweep(); self.f.t2_sweep()
            if t.minute % SA.EVERY_MIN == 0:
                n = len(self.k.events)
                self.runs.append(SA.run_once(self.ts + 35))
                self.wrote += len(self.k.events) - n
        assert not ev, f"events not reached: {ev}"

    def quiet(self, name, most=None):
        """Nothing told, nothing written, and the check really had stops to look at."""
        ran = [r for r in self.runs if r["ran"]]
        bad = [r for r in ran if not r["ok"]]
        check(f"{name}: nothing is said", not TOLD, TOLD)
        check(f"{name}: every check could read, and none touched the account ({len(ran)} checks)", ran and not bad and not self.wrote,
              (bad[:2], self.wrote))
        if most is not None:
            check(f"{name}: up to {most} contract(s) needed a stop, each check found them covered",
                  max(r["contracts"] for r in ran) == most and all(r["contracts"] == r["covered"] for r in ran),
                  [(r["contracts"], r["covered"]) for r in ran])

    def px(self, s, p):
        return lambda: self.k.set_px(s, p)

    def due(self):
        """Move to cost, adjustment (their delays run on the machine's clock)."""
        self.f.ic.process_due(int(time.time()) + 3600)


FRI, MON, EXPIRY = (2026, 11, 13), (2026, 11, 16), (2026, 11, 17)


def t_condor(sid, tc, **kw):
    """Entry, a stop hit, the other side moved to cost, the adjustment, carry over the weekend, the morning close."""
    d = Day({sid}, ic=sid, **kw)
    f, k = d.f, d.k
    ok = []
    d.until(15, 44, {(9, 21): lambda: ok.append(f.ic_enter()),
                     (10, 30): lambda: (k.set_px(S_IC_PE, 60.0), k.set_px(S_IC_CE, 140.0 if not kw.get("rsi_hold") else 153.0)),
                     (10, 33): d.due,
                     (15, 40): lambda: ok.append(f.ic.commit_carry("LIVE"))})
    L = f.ic_legs()
    check(f"{tc} {sid}: (the day happened: entered, one stop hit, the other side moved to cost, carried)",
          ok == [True, True] and L["L1"].state != L_OPEN and L["L2"].mtc_repinned and L["L2"].state == L_OPEN
          and any(g["symbol"] == S_IC_PE for g in k.active_gtts()), (ok, {a: (b.state, b.exit_reason) for a, b in L.items()}))
    d.goto(MON, 9, 13)
    left = []
    d.until(9, 40, {(9, 14): lambda: left.append(f.ic.premarket_cancel_gtts()), (9, 16): lambda: left.append(f.ic.morning_square_off())})
    check(f"{tc} {sid}: (the morning happened: stops taken down, every carried leg closed)",
          left == [True, 0] and k.flat() and f.ic.current_group().state == G_CLOSED, (left, k.net))
    d.quiet(f"{tc} {sid}, a stop day and the weekend after it", 2)


def t_condor_late_morning():
    d = Day({"IC_V2"})
    d.until(15, 44, {(9, 21): d.f.ic_enter, (15, 40): lambda: d.f.ic.commit_carry("LIVE")})
    d.goto(MON, 9, 13)
    d.until(9, 40, {(9, 14): d.f.ic.premarket_cancel_gtts, (9, 25): d.f.ic.morning_square_off})
    d.quiet("TC-SAUD-0103 Icarus's morning close needs until 09:25 (retries, stops already taken down)", 2)


def t_condor_expiry():
    d = Day({"IC_V2"}, day=EXPIRY)
    d.until(15, 44, {(9, 21): d.f.ic_enter, (15, 28): lambda: d.f.ic.force_square_off_all(reason="EXPIRY")})
    check("TC-SAUD-0104 (expiry day happened: entered, all closed at 15:28)", d.k.flat() and d.f.ic.current_group().state == G_CLOSED, d.k.net)
    d.quiet("TC-SAUD-0104 Icarus on expiry day", 2)


def t_timberwolf():
    d = Day({"TMA_V2"}, tma_carry=True)
    f, k = d.f, d.k
    d.until(15, 44, {(12, 55): f.t2_enter})
    check("TC-SAUD-0105 (Timberwolf entered and carries its position)", f.t2.group is not None and k.net.get(S_VT) == -130, k.net)
    d.goto(MON, 9, 13)
    d.until(11, 0, {(10, 10): d.px(S_VT, 226.0)})
    check("TC-SAUD-0105 (its stop fired on Monday and the position was booked)", f.t2.group is None and k.flat(), k.net)
    d.quiet("TC-SAUD-0105 Timberwolf: entry, a weekend with its stop at the broker, stop hit", 1)


def t_no_stop_by_design():
    d = Day({"TSG_V1", "VET_V1"})
    f, k = d.f, d.k
    d.until(15, 44, {(9, 21): lambda: (f.ts_enter(), f.vet_enter(ts=d.ts)), (13, 0): lambda: f.vet_exit(ts=d.ts),
                     (13, 10): lambda: f.vet_enter(ts=d.ts), (15, 20): lambda: f.ts.square_off_all("EOD")})
    check("TC-SAUD-0106 (Tigris traded and closed, Velvet carries a sold option with no stop at the broker)",
          k.net.get(S_VT) == -130 and not k.gtts and f.ts._core.state == FL.D_CLOSED, k.net)
    d.goto(MON, 9, 13); d.until(10, 0)
    d.quiet("TC-SAUD-0106 Tigris and Velvet keep no stop at the broker by design", 0)


def t_whole_fleet():
    d = Day({"IC_V2", "TMA_V2", "TSG_V1", "VET_V1"})
    f, k = d.f, d.k
    d.until(15, 44, {(9, 21): lambda: (f.ic_enter(), f.ts_enter(), f.vet_enter(ts=d.ts)), (12, 55): f.t2_enter,
                     (13, 30): lambda: f.vet_exit(ts=d.ts), (14, 0): d.px(S_VT, 226.0),
                     (14, 30): lambda: (k.set_px(S_IC_PE, 60.0), k.set_px(S_IC_CE, 140.0)), (14, 33): d.due,
                     (15, 20): lambda: f.ts.square_off_all("EOD"), (15, 40): lambda: f.ic.commit_carry("LIVE")})
    check("TC-SAUD-0107 (all four traded, two pairs on one contract, both kinds of stop fired)",
          f.t2.group is None and f.vet.pos is None and f.ic_legs()["L1"].state != L_OPEN, k.net)
    d.quiet("TC-SAUD-0107 the whole fleet on one account, sharing contracts", 3)


def t_one_stop_taken_away():
    d = Day({"IC_V2", "TMA_V2", "TSG_V1", "VET_V1"})
    f, k = d.f, d.k
    FL.ICMON.ICGTTMonitor._sweep = lambda self: None          # the app's own monitor is not what is tested here
    gone = []

    def take():
        g = next(x for x in k.active_gtts() if x["symbol"] == S_IC_PE)
        g["status"] = "deleted"; gone.append(g)
    d.until(11, 0, {(9, 21): lambda: (f.ic_enter(), f.ts_enter(), f.vet_enter(ts=d.ts)), (10, 42): take})
    check("TC-SAUD-0108 one of Icarus's stops vanishes at 10:42: told at 10:48, the second check, once",
          [(t, c, s) for t, c, s, _ in TOLD] == [("13 10:48", "STOP_MISSING", S_IC_PE)], TOLD)
    check("TC-SAUD-0108 the quantity is Icarus's 195, not the 325 it shares with Tigris", "195 sold" in TOLD[0][3], TOLD)
    SA._MEM.clear()                                           # the app is restarted
    d.until(12, 0)
    check("TC-SAUD-0108 a restart does not repeat it", len(TOLD) == 1, TOLD)
    d.k.logged_in = False; d.until(12, 30)
    check("TC-SAUD-0109 logged out for half an hour: nothing is said, nothing counts as fixed", len(TOLD) == 1, TOLD)
    d.k.logged_in = True
    d.until(13, 0, {(12, 33): lambda: gone[0].update(status="active")})
    check("TC-SAUD-0109 the stop is back: one note", [c for _, c, _, _ in TOLD] == ["STOP_MISSING", "STOP_FIXED"], TOLD)
    n = len(k.active_gtts())
    d.until(13, 30, {(13, 5): lambda: k.manual(S_IC_CE, "BUY", 325)})
    check("TC-SAUD-0110 the sold options are bought back by hand in Kite: told that the stop order left could open a position",
          [(c, s) for _, c, s, _ in TOLD[2:]] == [("GTT_LOOSE", S_IC_CE)] and len(k.active_gtts()) == n, TOLD)
    check("TC-SAUD-0110 in all of this the check only read", d.wrote == 0, d.wrote)


if __name__ == "__main__":
    for name, fn in (("Icarus", lambda: t_condor("IC_V2", "TC-SAUD-0101")),
                     ("Icefield", lambda: t_condor("IC_V4", "TC-SAUD-0102", rsi_hold=True)),
                     ("Icarus, slow morning", t_condor_late_morning), ("Icarus, expiry day", t_condor_expiry),
                     ("Timberwolf", t_timberwolf), ("Tigris and Velvet", t_no_stop_by_design),
                     ("the whole fleet", t_whole_fleet), ("a stop taken away", t_one_stop_taken_away)):
        print(f"\n── {name} ──")
        try:
            fn()
        except Exception as e:
            import traceback
            traceback.print_exc()
            FAILS.append(f"{name} raised {e!r}")
    FAILS += FL.FAILS
    print(f"\n{PASSED[0]} passed, {len(FAILS)} failed")
    for x in FAILS:
        print("  FAILED:", x)
    sys.exit(1 if FAILS else 0)
