# backend/app/engine/test_outage_catchup.py
#
# ── OUTAGE_CATCHUP_20261224 ── the internet goes away during the session
#   DEF-264  Timberwolf: what a PAPER position did inside a price gap is booked at its own minute
#   DEF-262  Tigris: a PAPER close on an old price is said so and corrected from Kite's candles
# The real coordinator, managers, chain store and paper_trades table; only Kite is made up.
# Run standalone:  python3 test_outage_catchup.py
import json
import os
import sqlite3
import sys
import tempfile
from datetime import datetime
from pathlib import Path

os.environ["HOME"] = tempfile.mkdtemp(prefix="outage_")
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from app.engine.tma2 import test_tma2_e2e as E                   # noqa: E402
from app.engine.tma2 import tma2_selection_loop as LOOP          # noqa: E402
from app.engine.tma2.tma2_tick_engine import TMA2ChainStore      # noqa: E402
from app.engine.tsg import test_tsg_v2_live as T                 # noqa: E402
from app.engine.tsg import tsg_engine as TE                      # noqa: E402
from app.db import paper_price_repair as PPR                     # noqa: E402
from app.db import paper_trades_repo as PR                       # noqa: E402
from app.db.migrations.runner import run_migrations          # noqa: E402
from app.db import sqlite as DB                                  # noqa: E402

REAL_INSERT, REAL_CLOSE = PR.insert_paper_trade, PR.close_paper_trade
FAILS = []
SELL, HEDGE = E.SELL, E.HEDGE


def check(name, cond, detail=""):
    print(f"[{'ok  ' if cond else 'MISS'}] {name}" + (f" — {detail}" if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


# ── Timberwolf ──────────────────────────────────────────────────────
class Sig:
    xover = None

    def xover_ts_for(self, side, after):
        return self.xover

    def on_spot_candle(self, c):
        return []


class Rec:
    ok = True

    def before_candle(self, ts):
        return not self.ok


class Day:
    """One spread, sold 160 (stop 179.2, target 10) at 09:26, watched normally until 09:29."""
    def __init__(self, mode="PAPER"):
        self.m, self.kite, _, self.db = E.setup(mode=mode)
        self.ch, self.sig, self.rec = TMA2ChainStore(), Sig(), Rec()
        for s in list(E.CE_CHAIN) + list(E.PE_CHAIN):
            self.ch.put_meta(s, int(s[10:15]), "2026-10-27", s[-2:], 1000 + int(s[10:15]))
        self.co = LOOP.TMA2MinuteCoordinator(self.sig, self.m, 15 * 60 + 25, recovery=self.rec)
        self.kc, self.down, self.asked = {}, False, 0
        self.m._gap_fn = self.fetch
        self.t0 = E.ist(9, 26)
        self.ch.now = self.t0
        for s, p in {**E.CE_CHAIN, **E.PE_CHAIN}.items():
            self.bar(s, self.t0 - 60, p)            # the pick reads the minute before the signal
            self.bar(s, self.t0, p)
        E.enter(self.m, self.ch)
        for k in (1, 2, 3):
            self.live(k)

    def at(self, k):
        return self.t0 + 60 * k

    def bar(self, s, t, p, hi=None, lo=None):
        self.ch.put_candle(s, self.c(t, p, hi, lo))

    @staticmethod
    def c(t, p, hi=None, lo=None):
        return {"ts": t, "open": p, "high": hi or p, "low": lo or p, "close": p}

    def fetch(self, leg, lo, hi):
        self.asked += 1
        if self.down:
            raise ConnectionError("no route")
        return [c for c in self.kc.get(leg["symbol"], []) if lo <= c["ts"] <= hi]

    def live(self, k, p=160.0, h=4.5, spot=True):
        t = self.ch.now = self.at(k)
        self.bar(SELL, t, p)
        self.bar(HEDGE, t, h)
        self.co.on_minute(t, self.c(t, 22560.0) if spot else None, self.ch)

    def dead(self, a, b):
        for k in range(a, b):
            self.ch.now = self.at(k)
            self.co.on_minute(self.at(k), None, self.ch)

    def gap(self, a, b, at=None, hi=None, lo=None, hedge=4.5):
        """Kite's candles of minutes a..b-1; minute `at` spikes."""
        self.kc = {SELL: [self.c(self.at(k), 160.0, *((hi, lo) if k == at else (None, None))) for k in range(a, b)],
                   HEDGE: [self.c(self.at(k), hedge) for k in range(a, b)]}

    def rows(self):
        return sqlite3.connect(self.db).execute("SELECT status, exit_ts, exit_price, exit_reason FROM tma2_trades "
                                                "ORDER BY id").fetchall()


def t_tma_stop_in_gap():
    d = Day()
    check("TMA: a spread is open and no candles were asked for", d.m.group is not None and d.asked == 0)
    d.gap(4, 24, at=9, hi=185.0, hedge=3.0)
    d.dead(4, 24)
    d.live(24)
    r = d.rows()
    check("TMA: a stop crossed inside the gap is booked at its own minute and price",
          d.m.group is None and r[0] == ("CLOSED", d.at(9), 179.2, "SL"), str(r))
    check("TMA: the hedge is sold at its price of that minute", r[1][1:3] == (d.at(9), 3.0), str(r))


def t_tma_target_and_order():
    d = Day()
    d.gap(4, 24, at=7, lo=9.0)
    d.kc[SELL][10] = d.c(d.at(14), 160.0, 190.0)
    d.dead(4, 24)
    d.live(24)
    check("TMA: the target came before the stop, so the target is booked",
          d.rows()[0][1:] == (d.at(7), 10.0, "TP"), str(d.rows()))


def t_tma_xover_in_gap():
    d = Day()
    d.gap(4, 24, at=15, hi=190.0)
    d.dead(4, 24)
    d.sig.xover = d.at(12)
    d.live(24)
    check("TMA: a crossover inside the gap comes before a later stop", d.rows()[0][1:] == (d.at(12), 160.0, "XOVER"),
          str(d.rows()))


def t_tma_nothing_due():
    d = Day()
    d.gap(4, 24)
    d.dead(4, 24)
    d.live(24)
    n = d.asked
    d.live(25)
    check("TMA: nothing due in the gap: the trade stays open, Kite is asked once",
          d.m.group is not None and n == 1 and d.asked == 1, f"{n} {d.asked}")
    d.live(26, p=181.0)
    check("TMA: … and the stop works as before afterwards", d.rows()[0][1:] == (d.at(26), 181.0, "SL"), str(d.rows()))


def t_tma_quiet_minute():
    d = Day()
    d.gap(3, 4)                      # Kite has 09:29 and, rightly, nothing for 09:30: nobody traded
    d.dead(4, 5)
    d.live(5, p=181.0)
    check("TMA: a minute without trades delays nothing and warns nobody", d.rows()[0][1:] == (d.at(5), 181.0, "SL")
          and not any(c == "TMA_GAP_UNCHECKED" for c, _ in E.ALERTS), f"{d.rows()} {E.ALERTS}")


def t_tma_sleep_without_minutes():
    d = Day()
    d.gap(4, 24, at=9, hi=185.0)
    d.live(24)                       # the computer slept: on_minute was not even called in between
    check("TMA: a gap from sleep is caught up too", d.rows()[0][1:] == (d.at(9), 179.2, "SL"), str(d.rows()))


def t_tma_waits_for_kite():
    d = Day()
    d.gap(4, 27, at=9, hi=185.0)
    d.dead(4, 24)
    d.down = True
    d.live(24)
    check("TMA: Kite not back: the trade is not decided yet", d.m.group is not None)
    d.down, d.rec.ok = False, False
    d.live(25)
    check("TMA: indicators not rebuilt: still waiting", d.m.group is not None)
    d.rec.ok = True
    d.live(26)
    check("TMA: both back: booked at its own minute", d.rows()[0][1:] == (d.at(9), 179.2, "SL"), str(d.rows()))


def t_tma_gives_up():
    d = Day()
    d.dead(4, 24)
    d.down = True
    for k in range(24, 28):
        d.live(k)
    d.live(28, p=182.0)
    check("TMA: Kite stays away: after 5 minutes the candles seen since decide, and it is said",
          d.rows()[0][1:] == (d.at(28), 182.0, "SL") and any(c == "TMA_GAP_UNCHECKED" for c, _ in E.ALERTS),
          f"{d.rows()} {E.ALERTS}")


def t_tma_live_untouched():
    d = Day(mode="LIVE")
    check("TMA LIVE: open", d.m.group is not None and d.m.group["mode"] == "LIVE")
    d.gap(4, 24, at=9, hi=185.0)
    ev = len(d.kite.events)
    d.dead(4, 24)
    d.live(24)
    check("TMA LIVE: the gap books nothing and places nothing (the broker's stop owns it)",
          d.m.group is not None and d.asked == 0 and len(d.kite.events) == ev, str(d.kite.events[ev:]))


# ── Tigris ──────────────────────────────────────────────────────────
class KiteMinutes:
    def __init__(self):
        self.px, self.down, self.calls = {}, False, []

    def historical_data(self, token, a, b, interval):
        self.calls.append((token, a, b))
        if self.down:
            raise ConnectionError("no route")
        lo, hi = (int(datetime.fromisoformat(x).replace(tzinfo=T.TM.IST).timestamp()) for x in (a, b))
        return [{"date": datetime.fromtimestamp(t, T.TM.IST), "open": p, "high": p, "low": p, "close": p}
                for t, p in sorted(self.px.get(token, {}).items()) if lo <= t <= hi]


def tigris(mode="PAPER"):
    m, kite, _ = T.setup()
    run_migrations(DB.get_conn())
    T.TM.insert_paper_trade = T.V2M.insert_paper_trade = REAL_INSERT
    T.TM.close_paper_trade = REAL_CLOSE
    clock = [1_800_000_000.0]
    m._clock = lambda: clock[0]
    PR.time.time = T.TM.time.time = lambda: clock[0]
    if PPR._path().exists():
        PPR._path().unlink()
    ok = m.enter_day(T.chain(), mode=mode)
    check(f"TSG {mode}: day open", ok and len(m._core.open_ids()) == 4)
    m.refresh_display()
    return m, kite, clock


def paper():
    return {r[0]: r[1:] for r in DB.get_conn().execute(
        "SELECT trade_class, exit_price, net_pnl, exit_reason, exit_time, state, total_charges, pnl_value FROM paper_trades")}


def t_tsg_fresh_close():
    m, kite, clock = tigris()
    clock[0] += 4
    m.square_off_all("EOD")
    check("TSG: a close on fresh prices queues nothing and warns nobody",
          not PPR.pending("TSG_V2") and not any(c == "TSG_OLD_PRICE" for c, _ in T.ALERTS), str(T.ALERTS))


def t_tsg_quote_back_at_close():
    m, kite, clock = tigris()
    clock[0] += 900
    kite.set_px(T.CE2, 40.0)
    m.square_off_all("EOD")
    check("TSG: old marks, but Kite answers at the close: that price is used, nothing queued",
          m._core.legs["L1"].exit_price == 40.0 and not PPR.pending("TSG_V2"))


def t_tsg_outage_and_repair():
    m, kite, clock = tigris()
    m._quote_fn = lambda syms: {}
    clock[0] += 960
    m.square_off_all("EOD")
    exit_min = int(clock[0]) // 60 * 60
    a = paper()
    check("TSG: outage at the close: closed at the last price seen, warned, all four queued",
          a["L1"][0] == 84.0 and a["L1"][4] == "CLOSED" and len(json.loads(PPR._path().read_text())) == 4
          and sum(c == "TSG_OLD_PRICE" for c, _ in T.ALERTS) == 1, f"{a} {T.ALERTS}")
    k = KiteMinutes()
    tok = {l.leg_id: 1000 + int(l.symbol[10:15]) for l in m._core.legs.values()}
    real = {"L1": 45.0, "L2": 159.0, "L3": 2.0, "L4": 4.8}          # L4: the old price was right
    for lid, p in real.items():
        k.px[tok[lid]] = {exit_min - 120: 1.0, exit_min - 60: p, exit_min: 999.0}
    clock[0] = exit_min + 60
    check("TSG: not before Kite can have the exit's minute", m.repair_paper_closes(k) == 0 and not k.calls)
    clock[0], k.down = exit_min + 7200, True
    check("TSG: Kite away: nothing changes, all stay queued", m.repair_paper_closes(k) == 0 and paper() == a
          and PPR.pending("TSG_V2"))
    k.down = False
    check("TSG: another strategy's pass touches none of it", PPR.run("TSG_V1", k, now=clock[0]) == [] and paper() == a)
    before = m._core.realized
    m.repair_paper_closes(k)
    b = paper()
    check("TSG: corrected to the close of the last minute before the exit", {x: b[x][0] for x in b} == real, str(b))
    check("TSG: reason and time of the exit stay", all(b[x][2:5] == a[x][2:5] for x in a), str(b))
    check("TSG: net = gross − charges, on the new price", all(abs(r[6] - r[5] - r[1]) < 0.01 for r in b.values())
          and abs(b["L1"][6] - (84 - 45) * 65) < 0.01, str(b))
    want = sum(b[x][6] - a[x][6] for x in a)
    check("TSG: the panel's day total follows", abs(m._core.realized - before - want) < 0.01
          and m._core.legs["L1"].exit_price == 45.0, f"{m._core.realized} {before} {want}")
    check("TSG: the queue is empty, a second pass does nothing", not PPR.pending("TSG_V2") and m.repair_paper_closes(k) == 0
          and paper() == b)


def t_tsg_row_corrected_by_hand():
    m, kite, clock = tigris()
    m._quote_fn = lambda syms: {}
    clock[0] += 960
    m.square_off_all("EOD")
    c = DB.get_conn()
    c.execute("UPDATE paper_trades SET exit_price=50 WHERE trade_class='L1'")
    c.commit()
    k, em = KiteMinutes(), int(clock[0]) // 60 * 60
    k.px = {1000 + int(l.symbol[10:15]): {em - 60: 77.0} for l in m._core.legs.values()}
    clock[0] += 600
    m.repair_paper_closes(k)
    check("TSG: a row corrected by hand meanwhile is left alone", paper()["L1"][0] == 50 and paper()["L2"][0] == 77.0)


def t_tsg_gives_up():
    m, kite, clock = tigris()
    m._quote_fn = lambda syms: {}
    clock[0] += 960
    m.square_off_all("EOD")
    a = paper()
    clock[0] += 8 * 86400
    m.repair_paper_closes(KiteMinutes())
    check("TSG: no candles in 7 days: given up, the row stays", not PPR.pending("TSG_V2") and paper() == a)


def t_tsg_engine_calls_it():
    m, kite, clock = tigris()
    m._quote_fn = lambda syms: {}
    clock[0] += 960
    m.square_off_all("EOD")
    k, em = KiteMinutes(), int(clock[0]) // 60 * 60
    k.px = {1000 + int(l.symbol[10:15]): {em - 60: 77.0} for l in m._core.legs.values()}
    e = object.__new__(TE.TsgEngine)
    e.sid, e.tag, e.gm = "TSG_V2", "TSG2", m
    e.broker = type("B", (), {"get_data_kite": lambda s: k})()
    clock[0] += 600
    e._repair_paper()
    check("TSG: the engine loop runs the repair, on any day", paper()["L1"][0] == 77.0)


def t_live_row_never_repriced():
    m, kite, clock = tigris()
    c = DB.get_conn()
    c.execute("UPDATE paper_trades SET trade_mode='LIVE', state='CLOSED', exit_price=10 WHERE trade_class='L1'")
    c.commit()
    pid = c.execute("SELECT paper_trade_id FROM paper_trades WHERE trade_class='L1'").fetchone()[0]
    check("A LIVE row is never repriced", PR.reprice_closed_paper_trade(pid, 10, 20) is None and paper()["L1"][0] == 10)


ALL = [t_tma_stop_in_gap, t_tma_target_and_order, t_tma_xover_in_gap, t_tma_nothing_due, t_tma_quiet_minute, t_tma_sleep_without_minutes,
       t_tma_waits_for_kite, t_tma_gives_up, t_tma_live_untouched, t_tsg_fresh_close, t_tsg_quote_back_at_close,
       t_tsg_outage_and_repair, t_tsg_row_corrected_by_hand, t_tsg_gives_up, t_tsg_engine_calls_it,
       t_live_row_never_repriced]

if __name__ == "__main__":
    for t in ALL:
        try:
            t()
        except Exception as e:
            import traceback
            traceback.print_exc()
            check(f"{t.__name__} raised {e!r}", False)
    if FAILS:
        print(f"\n{len(FAILS)} FAILURES: {FAILS}")
        sys.exit(1)
    print(f"\nALL OUTAGE CATCH-UP CHECKS PASSED ({len(ALL)} scenarios)")
