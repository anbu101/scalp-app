# backend/app/recon/test_stop_audit.py
#
# ── STOP_AUDIT_20261224 ── (TD-342) the stop check at the broker, rule by rule.
# Throw-away HOME, real migrations, real rows in the trades tables, the real alert path (bell + Telegram
# router) with only the last hop captured, and a fake executor that knows the two strict reads and nothing
# else: any other call (place, modify, cancel) fails the suite. The day of the whole fleet is in
# app/engine/test_stop_audit_fleet.py.
#
#   python3 scripts/run_suites.py backend/app/recon/test_stop_audit.py

import json
import os
import re
import sys
import tempfile
import textwrap
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

FAILS = []
PASSES = [0]


def check(name, cond, detail=""):
    if cond:
        PASSES[0] += 1
        print(f"  PASS  {name}")
    else:
        FAILS.append(name)
        print(f"  FAIL  {name}  [{str(detail)[:500]}]")


TMP = tempfile.mkdtemp(prefix="stopaudit_")
os.environ["HOME"] = TMP
IST = timezone(timedelta(hours=5, minutes=30))
D = date(2026, 11, 13)                                          # a Friday
MON = date(2026, 11, 16)
EXPIRY = date(2026, 11, 17)                                     # the Tuesday the N17 contracts expire


def ts_of(d, hh, mm, ss=0):
    return int(datetime(d.year, d.month, d.day, hh, mm, ss, tzinfo=IST).timestamp())


from apscheduler.schedulers.background import BackgroundScheduler  # noqa: E402
from app.event_bus.audit_logger import audit_muted              # noqa: E402
from app.db.sqlite import get_conn                              # noqa: E402
from app.db.migrations.runner import run_migrations             # noqa: E402
from app.recon import recon_core as RC                          # noqa: E402
from app.recon import stop_audit as SA                          # noqa: E402
from app.api import fleet_today_routes as F                     # noqa: E402
from app.api import telegram_api as TG                          # noqa: E402
from app.event_bus import inapp_events as INAPP                 # noqa: E402
import app.config.account_bindings as AB                        # noqa: E402
from app.execution.execution_router import ExecutionRouter      # noqa: E402

DB = get_conn()
with audit_muted():
    run_migrations(DB)
check("throw-away HOME in force", str(SA.state_path()).startswith(TMP), SA.state_path())

MODES, CFG, ADMIN = {}, {}, [True]
F._allowed = lambda sid: True
F._mode = lambda sid: MODES.get(sid, "OFF")
AB.load_bindings = lambda: {"HA_V1": "ANGELONE"}
RC.trading_day = lambda d: d.weekday() < 5
RC.is_admin = lambda: ADMIN[0]
SA._cfg = lambda sid: CFG.get(sid, {})

BELL, PHONE = [], []                                            # what the user gets
TG._fanout = lambda key, message, **kw: PHONE.append(message)
_real_event = INAPP.record_event
INAPP.record_event = lambda etype, **kw: (BELL.append((kw.get("severity"), kw.get("code"), kw.get("message"))),
                                          _real_event(etype, **kw))[1]


class Broker:
    """The two strict reads. Any other call would be the check acting on the account."""

    def __init__(self):
        self.pos, self.gtts, self.calls, self.up = [], [], [], True
        self.gtts_up = self.pos_up = True

    def get_gtts_or_none(self):
        self.calls.append("gtts")
        return [dict(g) for g in self.gtts] if self.up and self.gtts_up else None

    def get_open_positions_or_none(self):
        self.calls.append("positions")
        return [dict(p) for p in self.pos if p["quantity"]] if self.up and self.pos_up else None

    def __getattr__(self, name):
        raise AssertionError(f"the stop check called {name}")


B = Broker()
SA._executor = lambda: ExecutionRouter(B)                     # through the real router, as in the app
_ids = iter(range(700001, 799999))


def gtt(sym, qty, side="BUY", status="active", created=None, updated=None, exch="NFO", oco=False, gid=None):
    o = {"exchange": exch, "tradingsymbol": sym, "transaction_type": side, "quantity": qty, "product": "NRML"}
    return {"id": gid or next(_ids), "type": "two-leg" if oco else "single", "status": status,
            "created_at": created or f"{D} 09:21:05", "updated_at": updated or created or f"{D} 09:21:05",
            "condition": {"exchange": exch, "tradingsymbol": sym, "trigger_values": [50.0, 140.0] if oco else [140.0]},
            "orders": [dict(o), dict(o)] if oco else [o]}


def pos(sym, q, exch="NFO"):
    return {"tradingsymbol": sym, "exchange": exch, "product": "NRML", "quantity": q}


_n = iter(range(1, 9999))


def ic(sym, qty, *, sid="IC_V2", leg="L1", at=None, sl=140.0, short=True, exit_at=None):
    """A LIVE row in `trades`, as trades_repo writes it."""
    n = next(_n)
    DB.execute("INSERT INTO trades (trade_id, strategy_id, slot, symbol, token, entry_time, entry_price, qty, "
               "buy_order_id, sl_price, tp_price, tp_mode, state, trade_direction, group_id, trade_class, "
               "exit_time, exit_price) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
               (f"T{n}", sid, f"{sid}_{leg}_{n}", sym, 1, at or ts_of(D, 9, 21), 98.0, qty, "o", sl, 0.0, "GTT",
                "PROTECTED", "SHORT" if short else "LONG", "G", leg, exit_at, 60.0 if exit_at else None))
    DB.commit()


def snx(sym, qty, *, sid="SNX_V1", at=None, sl=75.0):
    """── SNX_BROKER_STOP_20261229 ── A bought option of Sphinx or Beacon in `trades`, as live_rows writes it."""
    ic(sym, qty, sid=sid, leg="morning", at=at, sl=sl, short=False)
    DB.execute("UPDATE trades SET lots=1, lot_size=?, state='BUY_PLACED' WHERE trade_id=(SELECT trade_id FROM trades ORDER BY rowid DESC LIMIT 1)", (qty,))
    DB.commit()


def tma(sym, qty, *, tbl="tma2_trades", mode="LIVE", at=None, sl=190.0, side="SELL"):
    DB.execute(f"INSERT INTO {tbl} (group_id, mode, direction, tradingsymbol, qty, entry_ts, entry_price, sl, status) "
               "VALUES ('G', ?, ?, ?, ?, ?, 170.0, ?, 'OPEN')", (mode, side, sym, qty, at or ts_of(D, 9, 45), sl))
    DB.commit()


def restart():
    """A new process: nothing in memory, only the file."""
    SA._MEM.clear()
    INAPP._last_alert_ts.clear()


def fresh(**modes):
    """A clean app and account."""
    for t in ("trades", "paper_trades", "tma_trades", "tma2_trades", "vet_trades"):
        try:
            DB.execute(f"DELETE FROM {t}")
        except Exception:
            pass
    DB.commit()
    restart()
    if SA.state_path().exists():
        SA.state_path().unlink()
    for p in (Path(TMP) / ".scalp-app" / "state").glob("*_gtt_kill.json"):
        p.unlink()
    MODES.clear(); MODES.update(modes or {"IC_V2": "LIVE"})
    CFG.clear(); ADMIN[0] = True
    RC._STATE.pop("pos", None)
    B.pos, B.gtts, B.calls, B.up, B.gtts_up, B.pos_up = [], [], [], True, True, True
    BELL.clear(); PHONE.clear()


def at(hh, mm, ss=0, d=D, **kw):
    INAPP._last_alert_ts.clear()                                # real time stands still in this suite
    with audit_muted():
        return SA.run_once(ts_of(d, hh, mm, ss), **kw)


def crit():
    return [m for s, c, m in BELL if s == "error"]


def info():
    return [m for s, c, m in BELL if s == "info"]


A, C2, P, M = "NIFTY26N1725300CE", "NIFTY26N1725050CE", "NIFTY26N1724950PE", "NIFTY26NOV25500CE"

print("── 1. when it runs, and what it reads")
fresh(); ic(A, 195); B.pos = [pos(A, -195)]
for hh, mm, d, why in ((9, 19, D, "before 09:20"), (15, 45, D, "after the options close"), (11, 0, date(2026, 11, 14), "Saturday")):
    r = at(hh, mm, d=d)
    check(f"TC-SAUD-0001 {why}: no check, no call to Zerodha", not r["ran"] and not B.calls, r)
fresh(IC_V2="PAPER")
r = at(10, 0)
check("TC-SAUD-0001 no strategy LIVE and nothing held: no check, no call to Zerodha", not r["ran"] and not B.calls, r)
fresh(IC_V2="OFF"); ic(A, 195); B.pos = [pos(A, -195)]; B.gtts = [gtt(A, 195)]
r = at(10, 0)
check("TC-SAUD-0001 strategy switched off with a LIVE leg still open: checked", r["ran"] and r["ok"], r)
fresh(IC_V2="PAPER"); ic(A, 195, exit_at=ts_of(D, 9, 50)); B.gtts = [gtt(A, 195)]
r = at(10, 0), at(10, 4)
check("TC-SAUD-0041 everything was closed and set to PAPER, one stop order is still at the broker: checked all the same, and told",
      all(x["ran"] and x["ok"] for x in r) and len(crit()) == 1 and "25300" in crit()[0], (r, BELL))
fresh(IC_V2="PAPER"); ic(A, 195, at=ts_of(date(2026, 11, 5), 9, 21), exit_at=ts_of(date(2026, 11, 5), 9, 50)); B.gtts = [gtt(A, 195)]
r = at(10, 0)
check("TC-SAUD-0041 the last LIVE trade was closed eight days ago and all is on PAPER: no check, no call to Zerodha", not r["ran"] and not B.calls, r)

fresh(); ic(A, 195); B.pos = [pos(A, -195)]; B.gtts = [gtt(A, 195)]
r = at(9, 28)
check("TC-SAUD-0002 one read of the GTT list and one of the positions", B.calls == ["gtts", "positions"], B.calls)
check("TC-SAUD-0002 a covered short raises nothing", r["ok"] and not r["found"] and not BELL and not PHONE, r)
check("TC-SAUD-0002 the result says how many contracts are covered", (r["contracts"], r["covered"]) == (1, 1), r)
B.calls.clear(); RC._STATE["pos"] = (ts_of(D, 9, 31, 20), {"net": list(B.pos)})
at(9, 32)
check("TC-SAUD-0003 positions the reconciliation read less than a minute ago are used again", B.calls == ["gtts"], B.calls)
B.calls.clear(); at(9, 36)
check("TC-SAUD-0003 older ones are not", B.calls == ["gtts", "positions"], B.calls)

print("── 2. a stop that is gone")
fresh(); ic(A, 195); B.pos = [pos(A, -195)]; B.gtts = [gtt(A, 195)]
at(10, 0); B.gtts[0]["status"] = "deleted"
r = at(10, 4)
check("TC-SAUD-0004 first check: seen, nobody told", len(r["found"]) == 1 and not BELL and not PHONE, r)
at(10, 5)
check("TC-SAUD-0004 again only a minute later: still nobody told", not BELL and not PHONE, BELL)
at(10, 8)
check("TC-SAUD-0004 second check 4 minutes on: one alert, bell and phone", len(crit()) == 1 and len(PHONE) == 1, (BELL, PHONE))
check("TC-SAUD-0004 it names the contract, the quantity and what to do",
      A in crit()[0] and "195" in crit()[0] and "no active stop" in crit()[0] and "Kite" in crit()[0], crit())
for mm in (12, 16, 20):
    at(10, mm)
check("TC-SAUD-0005 the same finding is not told again that day", len(crit()) == 1 and len(PHONE) == 1, BELL)
restart(); at(10, 24); at(10, 28)
check("TC-SAUD-0005 nor after a restart", len(crit()) == 1 and len(PHONE) == 1, BELL)
B.gtts.append(gtt(A, 195))
at(10, 32)
check("TC-SAUD-0006 stop back: one good check is not enough for the note", not info(), BELL)
at(10, 36); at(10, 40)
check("TC-SAUD-0006 the second good check: one 'fixed' note", len(info()) == 1 and "fixed" in info()[0] and A in info()[0]
      and len(PHONE) == 2, BELL)
B.gtts = []
at(10, 44); at(10, 48)
check("TC-SAUD-0006 gone again after the 'fixed' note: a new alert", len(crit()) == 2, BELL)

fresh(); ic(A, 195); B.pos = [pos(A, -195)]; at(10, 0); at(10, 4)
B.gtts = [gtt(A, 195)]; at(10, 8); B.gtts = []; at(10, 12); B.gtts = [gtt(A, 195)]; at(10, 16)
check("TC-SAUD-0006 back, gone, back: the good checks count from the last gap, so no note yet", not info(), BELL)
at(10, 20)
check("TC-SAUD-0006 (and the note at the second one in a row)", len(info()) == 1 and len(crit()) == 1, BELL)

fresh(); ic(A, 195); B.pos = [pos(A, -195)]
at(10, 0); restart(); at(10, 4)
check("TC-SAUD-0007 a restart between the two checks does not lose the first", len(crit()) == 1, BELL)
fresh(IC_V2="LIVE", TMA_V2="LIVE"); tma(C2, 130); B.pos = [pos(C2, -130)]
at(14, 0); at(14, 4)
at(9, 20, d=MON)
check("TC-SAUD-0008 still missing the next day: first check of the day tells nobody", len(crit()) == 1, BELL)
at(9, 24, d=MON); at(9, 28, d=MON)
check("TC-SAUD-0008 and the second tells once more", len(crit()) == 2, BELL)
fresh(); ic(A, 195); B.pos = [pos(A, -195)]
at(10, 0); at(10, 40)
check("TC-SAUD-0008 two checks 40 minutes apart are not 'in a row'", not crit(), BELL)
fresh(); ic(A, 195); B.pos = [pos(A, -195)]
at(10, 0); at(10, 4); B.pos = []; DB.execute("UPDATE trades SET exit_time=?, exit_price=60", (ts_of(D, 10, 6),)); DB.commit()
at(10, 8); at(10, 12); at(10, 16)
check("TC-SAUD-0009 the position is closed: the note says so", len(info()) == 1 and "closed" in info()[0], BELL)
fresh(IC_V2="LIVE", VET_V1="LIVE"); ic(A, 195)
DB.execute("INSERT INTO vet_trades (group_id, mode, direction, tradingsymbol, qty, entry_ts, entry_price, status) "
           "VALUES ('V','LIVE','SHORT',?,130,?,200.0,'OPEN')", (A, ts_of(D, 9, 20))); DB.commit()
B.pos = [pos(A, -325)]
at(10, 0); at(10, 4)
DB.execute("UPDATE trades SET exit_time=?, exit_price=60", (ts_of(D, 10, 6),)); DB.commit(); B.pos = [pos(A, -130)]
at(10, 8); at(10, 12)
check("TC-SAUD-0035 Icarus's part is closed, Velvet still holds the contract (no stop by design): the note says closed, "
      "never 'covered'", len(crit()) == 1 and len(info()) == 1 and "closed" in info()[0] and "covered" not in info()[0], BELL)
check("TC-SAUD-0035 and it says that Zerodha still shows 130 sold", "130 sold" in info()[0], BELL)

print("── 3. a stop that covers too little")
fresh(); ic(A, 195); B.pos = [pos(A, -195)]; B.gtts = [gtt(A, 130)]
at(10, 0); at(10, 4)
check("TC-SAUD-0010 stop for 130 of 195: alert with both numbers", len(crit()) == 1 and "195" in crit()[0] and "130" in crit()[0], BELL)
B.gtts = []
at(10, 8)
check("TC-SAUD-0010 it gets worse (none left): not at the first sight", len(crit()) == 1, BELL)
at(10, 12)
check("TC-SAUD-0010 but at the second: one more alert, no 'fixed' in between", len(crit()) == 2 and not info(), BELL)
fresh(); ic(A, 2600); B.pos = [pos(A, -2600)]; B.gtts = [gtt(A, 1755), gtt(A, 845)]
at(10, 0); at(10, 4)
check("TC-SAUD-0011 a stop placed in freeze-size slices is added up", not BELL, BELL)
fresh(); ic(A, 130); B.pos = [pos(A, -130)]; B.gtts = [gtt(A, 65, oco=True)]
r = at(10, 0); at(10, 4)
check("TC-SAUD-0011 a stop-and-target GTT counts its quantity once", r["found"] and r["found"][0]["covered"] == 65 and len(crit()) == 1, r)
fresh(); ic(A, 130); B.pos = [pos(A, -130)]; B.gtts = [gtt(A, 130, side="SELL")]
r = at(10, 0)
check("TC-SAUD-0011 a SELL GTT does not protect a sold option", r["found"] and r["found"][0]["covered"] == 0, r)
fresh(); ic(A, 195); B.pos = [pos(A, -195)]; B.gtts = [gtt(A, 195)]
B.gtts[0]["condition"].update(trigger_values=[50.0], last_price=98.0)
r = at(10, 0); at(10, 4)
check("TC-SAUD-0036 a GTT that only buys back at a target, below the price, is no stop", r["found"] and r["found"][0]["covered"] == 0
      and len(crit()) == 1, r)
B.gtts[0]["condition"].update(trigger_values=[140.0]); at(10, 8); at(10, 12)
check("TC-SAUD-0036 moved above the price it is one", len(info()) == 1 and "covered" in info()[0], BELL)
fresh(); ic(A, 195); B.pos = [pos(A, -65)]; B.gtts = [gtt(A, 65)]
at(10, 0); at(10, 4)
check("TC-SAUD-0011 partly bought back: only what Zerodha still shows needs a stop", not BELL, BELL)

print("── 4. what cannot be read proves nothing")
fresh(); ic(A, 195); B.pos = [pos(A, -195)]
B.gtts_up = False
r = at(10, 0); at(10, 4); at(10, 8)
check("TC-SAUD-0012 GTT list unreadable: no alert", r["ran"] and not r["ok"] and not BELL, r)
B.gtts_up = True; at(10, 12); at(10, 16)
check("TC-SAUD-0012 (the stop really is missing: told once it can be read)", len(crit()) == 1, BELL)
B.gtts = [gtt(A, 195)]; B.pos_up = False
for mm in (20, 24, 28):
    r = at(10, mm)
check("TC-SAUD-0012 positions unreadable: no 'fixed'", not r["ok"] and not info(), (r, BELL))
B.pos_up = True; B.up = False
at(10, 32)
check("TC-SAUD-0012 logged out of Zerodha: nothing said", len(BELL) == 1, BELL)
B.up = True
_real_legs = F._legs_for
F._legs_for = lambda sid, warns: (warns.append(f"{sid} live mapper: locked"), [])[1] if sid == "TMA_V2" else _real_legs(sid, warns)
for mm in (36, 40, 44):
    r = at(10, mm)
F._legs_for = _real_legs
check("TC-SAUD-0013 the app's own trades unreadable: no 'fixed', no alert", not r["ok"] and len(BELL) == 1, (r, BELL))

fresh(); ic(A, 195); B.pos = [pos(A, -195)]
at(10, 0); at(10, 4)
F._allowed = lambda sid: False                                  # the licence runs out during the day
for mm in (8, 12, 16):
    r = at(10, mm)
F._allowed = lambda sid: True
check("TC-SAUD-0038 the licence ends while the leg is open: its stop is still looked for, and a told finding is not 'fixed'",      # ── SAME_STRIKE_20270101 ── (DEF-441) WAS: no check at all
      r["ran"] and r["ok"] and len(crit()) == 1 and not info() and len(SA.view()["issues"]) == 1, (r, BELL))

print("── 5. who keeps a stop at the broker, and who does not")
fresh(TSG_V1="LIVE", TSG_V2="LIVE", VET_V1="LIVE")
ic(A, 130, sid="TSG_V1", sl=0.0); ic(P, 130, sid="TSG_V2", sl=0.0)
DB.execute("INSERT INTO vet_trades (group_id, mode, direction, tradingsymbol, qty, entry_ts, entry_price, status) "
           "VALUES ('V','LIVE','SHORT',?,130,?,200.0,'OPEN')", (C2, ts_of(D, 9, 20))); DB.commit()
B.pos = [pos(A, -130), pos(P, -130), pos(C2, -130)]
r = at(10, 0); at(10, 4)
check("TC-SAUD-0014 Tigris, Tigris 2 and Velvet keep no stop at Zerodha by design: never an alert",
      r["ok"] and not r["found"] and not BELL, (r, BELL))
ic(A, 195, sid="IC_V2"); B.pos[0] = pos(A, -325); B.gtts = [gtt(A, 195)]
r = at(10, 8); at(10, 12)
check("TC-SAUD-0014 Icarus on the same contract as Tigris: only Icarus's part needs a stop", not r["found"] and not BELL, (r, BELL))
fresh(); ic(A, 195, sl=0.0); B.pos = [pos(A, -195)]
at(10, 0); at(10, 4)
check("TC-SAUD-0014 a leg whose stop is switched off in Settings: protected by the app only, no alert", not BELL, BELL)
fresh(IC_V2="LIVE", TMA_V2="LIVE"); ic(C2, 195); tma(C2, 130); B.pos = [pos(C2, -325)]; B.gtts = [gtt(C2, 195), gtt(C2, 130)]
at(10, 0); at(10, 4)
check("TC-SAUD-0015 two strategies sold one contract, both stops there: nothing", not BELL, BELL)
B.gtts.pop()
at(10, 8); at(10, 12)
check("TC-SAUD-0015 one of the two stops gone: 325 sold, 195 covered, both named",
      len(crit()) == 1 and "325" in crit()[0] and "195" in crit()[0] and "Icarus" in crit()[0] and "Timberwolf" in crit()[0], BELL)
fresh(IC_V2="LIVE", VET_V1="LIVE"); ic(A, 130)
DB.execute("INSERT INTO vet_trades (group_id, mode, direction, tradingsymbol, qty, entry_ts, entry_price, status) "
           "VALUES ('V','LIVE','LONG',?,130,?,4.0,'OPEN')", (A, ts_of(D, 9, 20))); DB.commit()
B.pos = []; B.gtts = [gtt(A, 130)]
at(10, 0); at(10, 4)
check("TC-SAUD-0015 one sold and one bought the same contract (Zerodha shows 0): the stop is not a loose one", not BELL, BELL)
fresh(TMA_V1="LIVE", SCALP_V1="LIVE", IC_V4="LIVE", IC_V1="LIVE")
tma(C2, 65, tbl="tma_trades"); ic(A, 65, sid="SCALP_V1"); ic(P, 65, sid="IC_V4"); ic(M, 65, sid="IC_V1")
B.pos = [pos(s, -65) for s in (C2, A, P, M)]
at(10, 0); at(10, 4)
check("TC-SAUD-0016 every strategy that does keep one is watched, each with its own bell and phone message",
      len(crit()) == 4 and len(PHONE) == 4, BELL)

fresh(TSG_V1="LIVE", TMA_V2="LIVE")
for s, kw in ((A, {}), (C2, {"sl": 0}), (P, {"side": "BUY"})):
    tma(s, 130, **kw); ic(s, 130, sid="TSG_V1", sl=0.0); B.pos.append(pos(s, -130))
DB.execute("UPDATE tma2_trades SET status='CLOSED', exit_ts=? WHERE tradingsymbol=?", (ts_of(D, 9, 50), A)); DB.commit()
ic(M, 130, short=False); ic(M, 260, sid="TSG_V1", sl=0.0); B.pos.append(pos(M, -130))
r = at(10, 0); at(10, 4)
check("TC-SAUD-0040 Timberwolf's closed trade, its sold leg without a stop price, and the legs Timberwolf and Icarus bought ask "
      "for no stop, also when Tigris sold the same contracts", r["ok"] and not r["found"] and not BELL, (r, BELL))

print("── 6. positions the user opened, and paper")
fresh(); B.pos = [pos(A, -650), pos("RELIANCE", 10, exch="NSE")]
at(10, 0); at(10, 4)
check("TC-SAUD-0017 the user's own sold option without a stop: not the app's business", not BELL, BELL)
ic(A, 195); B.pos[0] = pos(A, -845); B.gtts = [gtt(A, 195)]
at(10, 8); at(10, 12)
check("TC-SAUD-0017 the user sold more of a contract the app holds: only the app's part is asked for", not BELL, BELL)
fresh(IC_V2="LIVE", TMA_V2="PAPER"); tma(C2, 130, mode="PAPER")
DB.execute("INSERT INTO paper_trades (paper_trade_id, strategy_name, trade_mode, symbol, token, side, trade_direction, qty, "
           "lots, lot_size, entry_price, entry_time, candle_ts, sl_price, tp_price, rr, created_at, state) "
           "VALUES ('P1','IC_V2','PAPER',?,1,'CE','SHORT',195,3,65,98,?,0,140,0,1,0,'OPEN')", (A, ts_of(D, 9, 21)))
DB.commit(); B.pos = [pos(C2, -130), pos(A, -195)]                 # the user sold the same contracts himself
r = at(10, 0); at(10, 4)
check("TC-SAUD-0018 paper trades are never asked for a stop", r["ok"] and not r["found"] and not BELL, (r, BELL))

print("── 7. the short gaps that are normal")
fresh(); ic(A, 195, at=ts_of(D, 10, 0)); B.pos = [pos(A, -195)]
r = at(10, 2)
check("TC-SAUD-0019 just entered: the stop may still be on its way", not r["found"], r)
r = at(10, 6)
check("TC-SAUD-0019 a few minutes later it must be there", len(r["found"]) == 1, r)
fresh(); ic(A, 195, at=ts_of(D, 10, 3, 50)); B.gtts = [gtt(A, 195, created=f"{D} 10:03:48")]
RC._STATE["pos"] = (ts_of(D, 10, 3, 40), {"net": []})             # the reconciliation read the positions just before the entry
r = at(10, 4, 30)
check("TC-SAUD-0019 just entered, the positions at hand are a minute older: its new stop is not a loose one", not r["found"], r)
fresh(); ic(A, 195); B.pos = [pos(A, -195)]; B.gtts = [gtt(A, 195, status="triggered", updated=f"{D} 10:01:30")]
r = at(10, 4)
check("TC-SAUD-0020 the stop has just fired and its order is filling: nothing", not r["found"], r)
at(10, 8); at(10, 12)
check("TC-SAUD-0020 fired long ago and the position is still open: told, with the time it fired",
      len(crit()) == 1 and "10:01" in crit()[0] and "still open" in crit()[0], BELL)
fresh(IC_V2="LIVE", TMA_V2="LIVE"); ic(A, 195); B.pos = [pos(A, -195)]; B.gtts = [gtt(A, 130, status="triggered", updated=f"{D} 10:01:30")]
at(10, 8); at(10, 12)
check("TC-SAUD-0020 the stop that fired was another strategy's (other quantity): it is not said of this one",
      len(crit()) == 1 and "fired" not in crit()[0] and "no active stop" in crit()[0], BELL)
fresh(); ic(A, 195, exit_at=ts_of(D, 10, 2)); ic(A, 195, at=ts_of(D, 10, 30)); B.pos = [pos(A, -195)]
B.gtts = [gtt(A, 195, status="triggered", updated=f"{D} 10:01:30")]
at(10, 36); at(10, 40)
check("TC-SAUD-0020 the stop that fired closed the trade before this one: it is not said of this one",
      len(crit()) == 1 and "fired" not in crit()[0] and "no active stop" in crit()[0], BELL)
fresh(); ic(A, 195); B.pos = [pos(A, -195)]
at(10, 0); B.gtts = [gtt(A, 195)]; at(10, 4); B.gtts = []; at(10, 8); B.gtts = [gtt(A, 195)]; at(10, 12)
check("TC-SAUD-0021 the check falls twice into a stop being replaced, with a good one between: nothing", not BELL, BELL)
fresh(); ic(A, 195); B.pos = [pos(A, -195)]
at(9, 20, d=MON); at(9, 24, d=MON)
check("TC-SAUD-0022 Icarus carried overnight: its stops are taken down before the morning close, nothing said", not BELL, BELL)
at(9, 28, d=MON); at(9, 32, d=MON)
check("TC-SAUD-0022 but a carried leg nobody closed by 09:26 is told", len(crit()) == 1, BELL)
fresh(); CFG["IC_V2"] = {"next_open_time": "10:00"}; ic(A, 195); B.pos = [pos(A, -195)]
for mm in range(20, 60, 4):
    at(9, mm, d=MON)
at(10, 0, d=MON); at(10, 8, d=MON)
check("TC-SAUD-0022 the close time in Settings is respected", not BELL, BELL)
at(10, 12, d=MON); at(10, 16, d=MON)
check("TC-SAUD-0022 (and ten minutes after it the leg is told)", len(crit()) == 1, BELL)
fresh(IC_V2="LIVE", TMA_V2="LIVE"); tma(C2, 130); B.pos = [pos(C2, -130)]
at(9, 20, d=MON); at(9, 24, d=MON)
check("TC-SAUD-0023 Timberwolf keeps its stop overnight: missing in the morning is told by 09:24", len(crit()) == 1, BELL)
fresh(); ic(A, 195, at=ts_of(EXPIRY, 9, 21)); ic(M, 195, at=ts_of(EXPIRY, 9, 21)); B.pos = [pos(A, -195), pos(M, -195)]
r = at(15, 28, d=EXPIRY)
check("TC-SAUD-0024 expiry day before 15:30: judged as on any day", {f["symbol"] for f in r["found"]} == {A, M}, r)
r = at(15, 32, d=EXPIRY)
check("TC-SAUD-0024 after 15:30 the expiring contract is left alone, the others are not", [f["symbol"] for f in r["found"]] == [M], r)
from app.risk import gap_risk as GR                              # noqa: E402
_listed = GR._listed_expiry
GR._listed_expiry = lambda s: date(2026, 11, 24) if s == M else None
r = at(15, 36, d=date(2026, 11, 24))
GR._listed_expiry = _listed
check("TC-SAUD-0024 a monthly contract (no day in its name) expires as the exchange lists it", M not in {f["symbol"] for f in r["found"]}, r)

print("── 8. a stop order nobody needs any more")
fresh(); ic(A, 195, exit_at=ts_of(D, 10, 30)); B.gtts = [gtt(A, 195, created=f"{D} 09:20:40")]   # placed before the row is written, as the engines do
at(10, 32)
check("TC-SAUD-0025 left behind after the position closed: first check, nothing yet", not BELL, BELL)
at(10, 36); at(10, 40)
check("TC-SAUD-0025 second check: one alert that says it could open a position",
      len(crit()) == 1 and len(PHONE) == 1 and A in crit()[0] and "opens a new position" in crit()[0], BELL)
B.gtts = []
at(10, 44); at(10, 48)
check("TC-SAUD-0025 deleted: one 'fixed' note", len(info()) == 1 and "fixed" in info()[0], BELL)
fresh(IC_V2="LIVE", TMA_V2="PAPER"); ic(C2, 195, exit_at=ts_of(D, 10, 30)); tma(C2, 130, mode="PAPER"); B.gtts = [gtt(C2, 195)]
at(10, 32); at(10, 36)
check("TC-SAUD-0025 a paper position in the contract is nobody's: told as an order without a position",
      len(crit()) == 1 and "Nobody holds" in crit()[0], BELL)
MODES.clear(); B.gtts = []; at(10, 40); at(10, 44)
check("TC-SAUD-0025 every strategy is switched off after the alert: the finding is still followed up to its note", len(info()) == 1, BELL)
fresh(IC_V2="LIVE", TMA_V2="LIVE"); ic(C2, 195, exit_at=ts_of(D, 9, 58)); left = gtt(C2, 195); B.gtts = [left]
at(10, 0); at(10, 4)
tma(C2, 130, at=ts_of(D, 10, 6)); B.pos = [pos(C2, -130)]; B.gtts.append(gtt(C2, 130, created=f"{D} 10:06:10"))
for mm in (8, 12, 16, 20):
    at(10, mm)
check("TC-SAUD-0037 a left-behind stop order was told, then Timberwolf sells the same contract with a stop of its own: the old "
      "order is still there, so no 'fixed'", len(crit()) == 1 and not info() and len(SA.view()["issues"]) == 1, BELL)
B.gtts.remove(left); at(10, 24); at(10, 28)
check("TC-SAUD-0037 deleted: now the note", len(info()) == 1 and len(crit()) == 1 and not SA.view()["issues"], BELL)
fresh(HA_V1="LIVE", BRK_V1="LIVE"); ic(P, 65, sid="BRK_V1", short=False, exit_at=ts_of(D, 9, 58)); left = gtt(P, 65, side="SELL"); B.gtts = [left]
at(10, 0); at(10, 4)
ic(P, 65, sid="BRK_V1", short=False, at=ts_of(D, 10, 6)); B.pos = [pos(P, 65)]; B.gtts.append(gtt(P, 65, side="SELL", created=f"{D} 10:06:10"))
at(10, 12); at(10, 16)
check("TC-SAUD-0037 the same with a sell order left behind by a strategy that buys", len(crit()) == 1 and not info(), BELL)
fresh(); ic(A, 195); B.pos = []; B.gtts = [gtt(A, 195)]
at(10, 0); at(10, 4)
check("TC-SAUD-0026 the position was closed by hand in Kite, the app still counts it: told about the stop order",
      len(crit()) == 1 and "still counts" in crit()[0], BELL)
fresh(); B.gtts = [gtt(P, 65, side="BUY"), gtt("RELIANCE", 10, exch="NSE", side="SELL")]
at(10, 0); at(10, 4); at(10, 8)
check("TC-SAUD-0027 a GTT the app did not place: one information in the bell, no phone message, nothing critical",
      len(info()) == 1 and P in info()[0] and not crit() and not PHONE, BELL)
restart(); at(10, 12); at(10, 16); at(9, 24, d=MON); at(9, 28, d=MON)
check("TC-SAUD-0027 never mentioned again, not after a restart and not the next day", len(BELL) == 1, BELL)
fresh(); ic(P, 65, exit_at=ts_of(D, 10, 0)); B.gtts = [gtt(P, 65, created=f"{D} 11:15:00")]
at(11, 20); at(11, 24)
check("TC-SAUD-0027 the user's GTT on a contract the app closed earlier: still only an information", not crit() and len(info()) == 1, BELL)
fresh(); g = gtt(P, 65); B.gtts = [g]
sd = Path(TMP) / ".scalp-app" / "state"; sd.mkdir(parents=True, exist_ok=True)
(sd / "IC_V2_gtt_kill.json").write_text(json.dumps({str(g["id"]): {"symbol": P, "why": "x"}}))
at(10, 0); at(10, 4)
check("TC-SAUD-0028 a GTT the app wrote down as its own but never booked a trade for: critical", len(crit()) == 1, BELL)
fresh(); ic(A, 195, exit_at=ts_of(EXPIRY, 15, 28), at=ts_of(EXPIRY, 9, 21)); B.gtts = [gtt(A, 195, created=f"{EXPIRY} 09:21:00")]
at(15, 32, d=EXPIRY); at(15, 36, d=EXPIRY); at(10, 0, d=date(2026, 11, 18)); at(10, 4, d=date(2026, 11, 18))
check("TC-SAUD-0028 on a contract that has expired it can open nothing: not told", not BELL, BELL)

fresh(); ic(A, 195, exit_at=ts_of(EXPIRY, 14, 50), at=ts_of(EXPIRY, 9, 21)); B.gtts = [gtt(A, 195, created=f"{EXPIRY} 09:21:00")]
at(15, 0, d=EXPIRY); at(15, 4, d=EXPIRY)
n = len(crit()); at(15, 32, d=EXPIRY); at(15, 36, d=EXPIRY)
check("TC-SAUD-0028 told before the expiry, the contract then expires: closed with a note, not left on the list",
      n == 1 and len(info()) == 1 and not SA.view()["issues"], BELL)

print("── 9. who sees what")
fresh(); ADMIN[0] = False; ic(A, 195); B.pos = [pos(A, -195)]
with audit_muted():
    RC.now_ts = lambda: ts_of(D, 10, 0); SA.stop_audit_job()
    RC.now_ts = lambda: ts_of(D, 10, 4); SA.stop_audit_job()
check("TC-SAUD-0029 on a standard licence the job runs and tells bell and phone", len(crit()) == 1 and len(PHONE) == 1, BELL)
check("TC-SAUD-0029 without the strategy's name", "Icarus" not in crit()[0] and "IC_V2" not in crit()[0] and A in crit()[0], crit())
fresh(); ic(A, 195); B.pos = [pos(A, -195)]
at(10, 0); at(10, 4)
check("TC-SAUD-0029 an admin gets the codename, not the id", "Icarus" in crit()[0] and "IC_V2" not in crit()[0], crit())

print("── 10. it never disturbs the app")
fresh(); ic(A, 195); B.pos = [pos(A, -195)]
_g = B.get_gtts_or_none
B.get_gtts_or_none = lambda: (_ for _ in ()).throw(ValueError("odd answer"))
RC.now_ts = lambda: ts_of(D, 10, 0)
try:
    with audit_muted():
        SA.stop_audit_job()
    boom = None
except Exception as e:
    boom = e
del B.get_gtts_or_none
check("TC-SAUD-0030 an error inside the check stays inside it", boom is None and not BELL, boom)
r = at(10, 4); r = at(10, 8)
check("TC-SAUD-0030 and the next check works", r["ok"] and len(crit()) == 1, r)
SA._lock.acquire()
r = at(10, 12)
SA._lock.release()
check("TC-SAUD-0030 two checks never overlap", not r["ran"], r)
SA.state_path().write_text('{"issues": {"x"')
restart(); r = at(10, 16); r = at(10, 20)
check("TC-SAUD-0031 a damaged state file: the check starts afresh and still works", r["ok"] and len(crit()) == 2, (r, BELL))
check("TC-SAUD-0031 the file is whole again and nothing half-written is left",
      isinstance(json.loads(SA.state_path().read_text()), dict) and [p.name for p in SA.state_path().parent.glob("*stop_audit*")]
      == [SA.state_path().name], list(SA.state_path().parent.glob("*")))
SA.state_path().write_text('{"v": 1, "issues": [1, 2], "own": 5}')
restart(); r = at(10, 24)
check("TC-SAUD-0031 a file of the wrong shape too", r["ok"], r)
SA.state_path().write_text(json.dumps({"v": 1, "own": [], "issues": {"STOP:" + A: {
    "kind": "NO_STOP", "symbol": A, "since": ts_of(D, 10, 0), "seen": ts_of(D, 10, 24), "told": 5}}}))
restart(); r = at(10, 28)
check("TC-SAUD-0031 and one with a single entry of the wrong shape", r["ok"], r)
fresh(); ic(A, 195); B.pos = [pos(A, -195)]
_rep = os.replace
SA.os.replace = lambda *a: (_ for _ in ()).throw(OSError("disk full"))
at(10, 0); at(10, 4); at(10, 8)
SA.os.replace = _rep
check("TC-SAUD-0031 the file cannot be written (disk full): told once all the same", len(crit()) == 1, BELL)

fresh(); ic(A, 195); B.pos = [pos(A, -195)]; at(10, 0); restart()
_path, first = SA.state_path, []


def _page_first():                                              # the page asks for the status while the check is still loading
    if not first:
        first.append(None); first[0] = SA._state()
    return _path()


SA.state_path = _page_first
got = SA._state()
SA.state_path = _path
check("TC-SAUD-0039 the page and the check load the memory at the same moment after a start: both keep the same one",
      got is first[0] and got is SA._MEM["st"] and len(got["issues"]) == 1, (got, first))

print("── 11. the wiring")
from app.recon import recon_routes as RR                         # noqa: E402
fresh(); ic(A, 195); B.pos = [pos(A, -195)]
at(10, 0)
s = RR.status()["stop_check"]
check("TC-SAUD-0032 the reconciliation view lists nothing before the alert", s["issues"] == [] and s["last"]["ok"], s)
at(10, 4)
s = RR.status()["stop_check"]
check("TC-SAUD-0032 and the finding once it was told", len(s["issues"]) == 1 and s["issues"][0]["symbol"] == A
      and s["issues"][0]["kind"] == "NO_STOP" and s["issues"][0]["who"] == {"IC_V2": 195}, s)
json.dumps(s)
B.calls.clear(); INAPP._last_alert_ts.clear(); RC.now_ts = lambda: ts_of(D, 10, 6)
_tk, RC.trade_kite = RC.trade_kite, lambda: None
with audit_muted():
    r = RR.run_now()
RC.trade_kite = _tk
check("TC-SAUD-0032 'Check now' answers as before and also looks at the stops", "ran" in r and B.calls == ["gtts", "positions"], (r, B.calls))
_ro, SA.run_once, _tk, RC.trade_kite = SA.run_once, lambda now=None: 1 / 0, RC.trade_kite, lambda: None
try:
    with audit_muted():
        r2 = RR.run_now()
except Exception as e:
    r2 = repr(e)
SA.run_once, RC.trade_kite = _ro, _tk
check("TC-SAUD-0032 an error in the stop check does not spoil that answer", r2 == r, r2)
B.gtts = [gtt(A, 195)]; at(10, 8)
s = RR.status()["stop_check"]
check("TC-SAUD-0032 one good check: the finding is marked as probably fixed", len(s["issues"]) == 1 and s["issues"][0]["clear"], s)
B.up = False; at(10, 12)
s = RR.status()["stop_check"]
check("TC-SAUD-0032 a failed check says so and keeps the finding", not s["last"]["ok"] and len(s["issues"]) == 1, s)
APP = Path(SA.__file__).resolve().parents[1]
src = (APP / "api_server.py").read_text()
job = re.search(r"scheduler\.add_job\(\s*stop_audit_job[^#]*?id=\"([a-z_]+)\"[^#]*?max_instances=1", src)
check("TC-SAUD-0033 the job is scheduled for every install, under its own name", bool(job) and src.count(f'"{job.group(1)}"') == 1, job)
check("TC-SAUD-0033 the reconciliation view stays behind the admin check", re.search(r"recon_router[^\n]*_require_admin_ui", src))
block, sched, said = re.search(r"# ── STOP_AUDIT_20261224 ──.*?\n( +try:\n.*?_stop_job_err!r}\"\))", src, re.S).group(1), BackgroundScheduler(), []
exec(textwrap.dedent(block), {"scheduler": sched, "write_audit_log": said.append})
jobs, t, inside = sched.get_jobs(), RC.ist(ts_of(D, 9, 20)), []
while jobs and t is not None and t < RC.ist(ts_of(D, 15, 45)):
    t = jobs[0].trigger.get_next_fire_time(None, t)
    inside.append(t.strftime("%H:%M:%S"))
    t += timedelta(seconds=1)
check("TC-SAUD-0033 the real start-up block gives one job: every 4 minutes from 09:20:35 to 15:44:35 IST",
      len(jobs) == 1 and not said and len(inside) == 98 and inside[0] == "09:20:35" and inside[96] == "15:44:35",
      (said, len(jobs), inside[:3], len(inside)))
hit = set()
for p in sorted(APP.rglob("*.py")):
    rel = p.relative_to(APP).as_posix()
    if rel.split("/")[0] in ("backtest", "execution") or p.name.startswith(("test_", "testkit_")):
        continue
    if re.search(r"place_gtt_sl_only_short\(|place_gtt_oco\([^)]*direction=\"SHORT\"|_place_oco\([^)]*direction=\"SHORT\"",
                 p.read_text(encoding="utf-8", errors="ignore"), re.S):
        hit.add(rel)
KNOWN = {"engine/ic/ic_group_manager.py": {"IC_V1", "IC_V2", "IC_V4"}, "engine/tma/tma_trade_manager.py": {"TMA_V1"},
         "engine/tma2/tma2_trade_manager.py": {"TMA_V2"}, "trading/trade_state_manager.py": {"SCALP_V1"}}
check("TC-SAUD-0034 every engine that puts a stop for a sold option at the broker is known here "
      "(a new one: add its strategy to stop_audit.AT_BROKER and to this list)", hit == set(KNOWN), hit ^ set(KNOWN))
check("TC-SAUD-0034 and the check watches exactly those strategies", set(SA.AT_BROKER) == set().union(*KNOWN.values()), SA.AT_BROKER)

print("── the stop of a BOUGHT option (Sphinx, Beacon) ──")                    # ── SNX_BROKER_STOP_20261229 ──
S, BN = "SENSEX26N1785000CE", "BANKNIFTY26NOV56000PE"


def low(sym, qty, exch="BFO", trig=75.0, last=100.0, **kw):
    g = gtt(sym, qty, side="SELL", exch=exch, **kw)
    g["condition"].update(trigger_values=[trig], last_price=last)
    return g


LIVE2 = dict(SNX_V1="LIVE", BB_V3="LIVE")
fresh(**LIVE2); snx(S, 20); snx(BN, 30, sid="BB_V3"); B.pos = [pos(S, 20, "BFO"), pos(BN, 30)]; B.gtts = [low(S, 20), low(BN, 30, "NFO")]
r = at(10, 0), at(10, 4)
check("TC-SAUD-0042 a bought option of Sphinx and one of Beacon, each with its selling stop: covered, nobody told", all(x["ok"] and not x["found"] for x in r) and (r[1]["contracts"], r[1]["covered"]) == (2, 2)
      and not BELL, (r, BELL))
B.gtts = [low(S, 20)]; at(10, 8); at(10, 12)
check("TC-SAUD-0043 Beacon's stop is gone: told once, as a BOUGHT option, with its contract and quantity", len(crit()) == 1 and BN in crit()[0] and "30 bought" in crit()[0] and "no active stop" in crit()[0], BELL)
B.gtts.append(low(BN, 30, "NFO")); at(10, 16); at(10, 20)
check("TC-SAUD-0043 and when it is back: fixed", len(info()) == 1 and BN in info()[0], BELL)
fresh(**LIVE2); snx(S, 40); B.pos = [pos(S, 40, "BFO")]; B.gtts = [low(S, 20)]; at(10, 0); at(10, 4)
check("TC-SAUD-0044 the stop covers only half of the units: told", len(crit()) == 1 and "40 bought" in crit()[0] and "20" in crit()[0], BELL)
fresh(**LIVE2); snx(S, 20); B.pos = [pos(S, 20, "BFO")]; B.gtts = [low(S, 20, trig=200.0)]; at(10, 0); at(10, 4)
check("TC-SAUD-0044 a selling order at a target far above is no stop: told", len(crit()) == 1, BELL)
fresh(**LIVE2); snx(S, 20, sl=0.0); B.pos = [pos(S, 20, "BFO")]; r = at(10, 0), at(10, 4)
check("TC-SAUD-0045 a trade without a stop by design (evening, weekend) is never asked for one", not r[1]["found"] and not BELL, (r, BELL))
fresh(**LIVE2); snx(S, 20, at=ts_of(date(2026, 11, 12), 14, 0)); B.pos = [pos(S, 20, "BFO")]; r = at(9, 24), at(9, 28)
check("TC-SAUD-0045 nor is a trade of yesterday that is sold in the first minutes", not BELL, (r, BELL))
fresh(**LIVE2); snx(S, 20); B.pos = [pos(S, 20, "BFO")]; B.gtts = [low(S, 20, status="triggered", updated=f"{D} 10:03:30")]; at(10, 4)
check("TC-SAUD-0046 its stop has fired a moment ago, and the sale is being booked: left alone", not BELL and not SA.view()["issues"], SA.view())
fresh(**LIVE2); snx(S, 20, sid="SNX_V1"); DB.execute("UPDATE trades SET exit_time=?, exit_price=99", (ts_of(D, 10, 0),)); DB.commit(); B.gtts = [low(S, 20)]
at(10, 10); at(10, 14)
check("TC-SAUD-0047 the trade is closed and its stop still active: it would open a new position, told", len(crit()) == 1 and S in crit()[0], BELL)
check("TC-SAUD-0048 who buys and keeps a stop at the broker is known here", SA.BOUGHT_AT_BROKER == ("SNX_V1", "BB_V3", "EMC_V1"))
N = "NIFTY26N1726000PE"                                                       # ── EMBER_F_20270101 ── Ember buys in NIFTY (NFO) or in Sensex (BFO)
for sym, exch, n in ((N, "NFO", 65), (S, "BFO", 20)):
    fresh(EMC_V1="LIVE"); snx(sym, n, sid="EMC_V1"); B.pos = [pos(sym, n, exch)]; B.gtts = [low(sym, n, exch)]; r = at(10, 0), at(10, 4)
    ok = r[1]["ok"] and not r[1]["found"] and (r[1]["contracts"], r[1]["covered"]) == (1, 1) and not BELL
    B.gtts = []; at(10, 8); at(10, 12)
    check(f"TC-EMF-0627 Ember's bought option on {exch}: with its selling stop nobody is told, without it once, with the contract and the units",
          ok and len(crit()) == 1 and sym in crit()[0] and f"{n} bought" in crit()[0], (r, BELL))

print(f"\n{PASSES[0]} passed, {len(FAILS)} failed")
if FAILS:
    print("FAILED:", *FAILS, sep="\n  - ")
sys.exit(1 if FAILS else 0)
