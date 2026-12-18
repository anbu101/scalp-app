# backend/app/monitor/test_book_guard.py — ── FLEET_BOOK_GUARD_20261218 ── (TD-295, DEF-222) TC-MON-0043…0051
# 18 Dec 2026: Tigris 2's LIVE noon buy (VPS, 12:00:03) was in the trade book and on the broker, and
# neither the Fleet Monitor's Timeline nor its Telegram trades channel heard of it: that order path
# never called a notify_* function. The book guard sends, from the trade book, any LIVE entry / exit
# that no strategy announced — whatever the strategy, so a new one cannot trade in silence either.
#   cd backend && python3 app/monitor/test_book_guard.py
import os
import sqlite3
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parents[2]))          # .../backend
os.environ.setdefault("SCALP_TEST_MODE", "1")
os.environ["HOME"] = tempfile.mkdtemp(prefix="book_guard_home_")
TMP = Path(tempfile.mkdtemp(prefix="book_guard_"))
os.environ["SCALP_MONITOR_OUTBOX"] = str(TMP / "outbox.db")

from app.monitor import book_guard as BG, outbox, shipper   # noqa: E402

FAILS = []
G, B, M = BG.GRACE_S, BG.BEFORE_S, BG.MAX_AGE_S


def check(tc, name, cond, detail=""):
    print(("  PASS  " if cond else "  FAIL  ") + f"{tc} {name}" + ("" if cond else f"  [{str(detail)[:400]}]"))
    if not cond:
        FAILS.append(f"{tc} {name}")


def fresh(name):
    os.environ["SCALP_MONITOR_OUTBOX"] = str(TMP / f"{name}.db")
    outbox._reset_for_tests()


def ev(kind, data, ts):
    """A strategy's own event, queued at `ts` (enqueue stamps the wall clock; a test sets the moment)."""
    seq = outbox.enqueue(kind, data)
    c = sqlite3.connect(outbox.db_path())
    c.execute("UPDATE outbox SET ts=? WHERE seq=?", (float(ts), seq))
    c.commit()
    c.close()
    return seq


def leg(sid, sym, entry_ts, *, lid=None, short=False, qty=65, entry=100.0, exit_ts=None, exit_px=None,
        reason=None, gross=0.0):
    return {"id": lid or f"LIVE:{sid}:{sym}:{entry_ts}", "strategy_id": sid, "symbol": sym, "short": short,
            "qty": qty, "lots": None, "entry": entry, "exit": exit_px, "entry_ts": entry_ts, "exit_ts": exit_ts,
            "reason": reason, "open": exit_ts is None, "gross": gross, "charges": 0.0, "net": gross,
            "approx": False, "leg": f"{sid}_X"}


def guard_rows():
    return [r for r in outbox.pending(1000) if (r["data"] or {}).get("book_ref")]


T0 = 1_797_575_403.0          # 18 Dec 2026 12:00:03 IST: the noon buy's row in the VPS's trade book

print("── TC-MON-0043 a LIVE entry no strategy announced → one TRADE_ENTRY from the trade book")
fresh("a")
noon = leg("TSG_V2", "NIFTY26D2225750CE", T0, lid="LIVE:a4c22e71", entry=109.45)
n = BG.scan([noon], T0 + G + 1)
r = guard_rows()
d = r[0]["data"] if r else {}
check("TC-MON-0043", "one event queued", n == 1 and [x["kind"] for x in r] == ["TRADE_ENTRY"], (n, r))
check("TC-MON-0043", "it names the strategy, the contract, BUY, the price and the quantity",
      d.get("strategy_id") == "TSG_V2" and d.get("codename") == "Tigris 2" and d.get("symbol") == "NIFTY26D2225750CE"
      and d.get("action") == "BUY" and d.get("side") == "CE" and d.get("entry_price") == 109.45 and d.get("qty") == 65, d)
check("TC-MON-0043", "it says where it came from and when the trade was (IST)",
      d.get("book_ref") == "LIVE:a4c22e71" and "trade book" in str(d.get("note")) and "12:00:03" in str(d.get("note")), d)
check("TC-MON-0043", "a sold leg reads SELL", BG.payload("E", leg("X_V1", "NIFTY26D2225700PE", T0, short=True), T0)["action"] == "SELL")

print("── TC-MON-0044 too early or too old → nothing")
fresh("b")
check("TC-MON-0044", "inside the grace period the strategy may still speak: nothing yet",
      BG.scan([noon], T0 + G - 1) == 0 and not guard_rows())
check("TC-MON-0044", "older than the limit (an app down for an hour does not replay its morning)",
      BG.scan([noon], T0 + M + 1) == 0 and not guard_rows())
check("TC-MON-0044", "at the limit it still goes", BG.scan([noon], T0 + M) == 1)

print("── TC-MON-0045 the strategy's own event covers the legs it booked around it")
fresh("c")
basket = [leg("TSG_V2", s, T0 + i, short=i < 2) for i, s in enumerate(
    ("NIFTY26D2225700CE", "NIFTY26D2225550PE", "NIFTY26D2226500CE", "NIFTY26D2224650PE"))]
ev("GROUP_ENTRY", {"strategy_id": "TSG_V2", "legs": [{"symbol": "NIFTY26D2225700CE"}]}, T0 + 4)
check("TC-MON-0045", "a basket's one event covers its four legs", BG.scan(basket, T0 + G + 10) == 0 and not guard_rows())
hedge = leg("TMA_V2", "NIFTY26D2226550CE", T0)
ev("TRADE_ENTRY", {"strategy_id": "TMA_V2", "symbol": "NIFTY26D2225500CE"}, T0 + 2)
check("TC-MON-0045", "a hedge is covered by its main leg's event (another contract)", BG.scan([hedge], T0 + G + 10) == 0)
late = leg("VET_V1", "NIFTY26D2225400CE", T0, short=True)
ev("GROUP_ENTRY", {"strategy_id": "VET_V1", "legs": []}, T0 + 77)
check("TC-MON-0045", "an event 77 s after the row (Velvet) still covers it", BG.scan([late], T0 + G + 10) == 0)
other = leg("IC_V4", "NIFTY26D2225750CE", T0, short=True)
check("TC-MON-0045", "another strategy's event does not cover this one", BG.scan([other], T0 + G + 10) == 1
      and guard_rows()[-1]["data"]["strategy_id"] == "IC_V4")
fresh("c2")
ev("GROUP_ENTRY", {"strategy_id": "TSG_V2", "legs": []}, T0 - 9839)          # the 09:16 basket
check("TC-MON-0045", "an event hours earlier (the morning basket) does not cover the noon buy", BG.scan([noon], T0 + G + 1) == 1)
fresh("c3")
closed = leg("TSG_V2", "NIFTY26D2225750CE", T0 - 600, exit_ts=T0, exit_px=66.0, reason="NOON_STOP", gross=-2824.25)
ev("TRADE_ENTRY", {"strategy_id": "TSG_V2", "symbol": "NIFTY26D2225750CE"}, T0 - 599)   # its own entry, announced
ev("TRADE_ENTRY", {"strategy_id": "TSG_V2", "symbol": "NIFTY26D2225800CE"}, T0 + 1)     # another entry, at the exit's moment
got = BG.scan([closed], T0 + G + 1)
check("TC-MON-0045", "an entry event does not cover an exit", got == 1 and guard_rows()[0]["kind"] == "TRADE_EXIT", (got, guard_rows()))

print("── TC-MON-0046 never twice")
fresh("d")
a = leg("NEW_V9", "NIFTY26D2225000CE", T0, lid="LIVE:A")
b = leg("NEW_V9", "NIFTY26D2225100CE", T0 + 200, lid="LIVE:B")
check("TC-MON-0046", "first look sends leg A", BG.scan([a, b], T0 + G + 1) == 1 and [x["data"]["book_ref"] for x in guard_rows()] == ["LIVE:A"])
check("TC-MON-0046", "the next look sends nothing more for A", BG.scan([a, b], T0 + G + 31) == 0 and len(guard_rows()) == 1)
check("TC-MON-0046", "the guard's event for A does not count as the strategy speaking for B",
      BG.scan([a, b], T0 + 200 + G + 1) == 1 and [x["data"]["book_ref"] for x in guard_rows()] == ["LIVE:A", "LIVE:B"])
outbox.mark_sent(10 ** 9)
check("TC-MON-0046", "after the rows were shipped (and after a restart: the guard keeps nothing in memory) still nothing",
      BG.scan([a, b], T0 + 200 + G + 61) == 0 and not outbox.pending(10))

print("── TC-MON-0047 a closed leg nobody announced → TRADE_EXIT; an open leg has no exit")
fresh("e")
ev("TRADE_ENTRY", {"strategy_id": "TSG_V2", "symbol": "NIFTY26D2225750CE"}, T0 - 599)
got = BG.scan([closed], T0 + G + 1)
x = (guard_rows() or [{"data": {}}])[0]["data"]
check("TC-MON-0047", "one TRADE_EXIT with exit price, reason and the leg's P&L", got == 1 and guard_rows()[0]["kind"] == "TRADE_EXIT"
      and x.get("exit_price") == 66.0 and x.get("reason") == "NOON_STOP" and x.get("pnl") == -2824.25 and x.get("action") == "BUY", x)
fresh("e2")
ev("TRADE_ENTRY", {"strategy_id": "TSG_V2", "symbol": "NIFTY26D2225750CE"}, T0 + 1)
still_open = dict(noon, exit_ts=T0 + 60, open=True)
check("TC-MON-0047", "a leg still open sends no exit", BG.scan([still_open], T0 + 60 + G + 1) == 0 and not guard_rows())

print("── TC-MON-0048 an outbox that cannot be read, or a broken leg list → nothing sent, nothing raised")
fresh("f")
_recent = outbox.recent
outbox.recent = lambda since: 1 / 0
try:
    check("TC-MON-0048", "unreadable outbox: no event (silence is not proof)", BG.scan([noon], T0 + G + 1) == 0 and not guard_rows())
finally:
    outbox.recent = _recent
check("TC-MON-0048", "None, a dict, junk rows, a leg without id / strategy / time",
      BG.scan(None, T0) == 0 and BG.scan({"legs": 1}, T0) == 0
      and BG.scan(["x", {}, {"id": "L", "strategy_id": "A_V1", "entry_ts": "soon"}, {"id": "L", "entry_ts": T0},
                   {"strategy_id": "A_V1", "entry_ts": T0}], T0 + G + 1) == 0 and not guard_rows())

print("── TC-MON-0049 the real morning of 18 Dec on the VPS, replayed: only the noon buy is sent")
fresh("g")
D = T0 - 12 * 3600 - 3          # 00:00:00 IST of 18 Dec


def at(h, m, s=0):
    return D + h * 3600 + m * 60 + s


day = ([leg("TSG_V2", s, at(9, 16, 2 + i), short=i >= 2) for i, s in enumerate(
           ("NIFTY26D2226500CE", "NIFTY26D2224650PE", "NIFTY26D2225700CE", "NIFTY26D2225550PE"))]
       + [leg("IC_V4", s, at(9, 18, 2 + i), short=i < 2) for i, s in enumerate(
           ("NIFTY26D2225750CE", "NIFTY26D2225450PE", "NIFTY26D2226450CE", "NIFTY26D2224800PE"))]
       + [leg("VET_V1", "NIFTY26D2225400CE", at(9, 24), short=True, exit_ts=at(11, 4), exit_px=396.55, reason="FLIP"),
          leg("VET_V1", "NIFTY26D2226450CE", at(9, 24), exit_ts=at(11, 4), exit_px=3.65, reason="FLIP"),
          leg("TMA_V2", "NIFTY26D2225500CE", at(9, 26), short=True, exit_ts=at(9, 49, 15), exit_px=215.0, reason="SL"),
          leg("TMA_V2", "NIFTY26D2226550CE", at(9, 26), exit_ts=at(9, 47, 5), exit_px=2.1, reason="SL"),
          leg("TSG_V2", "NIFTY26D2225750CE", at(12, 0, 3), lid="LIVE:a4c22e71", entry=109.45)])
for kind, sid, when in (("GROUP_ENTRY", "TSG_V2", at(9, 16, 4)), ("GROUP_ENTRY", "IC_V4", at(9, 18, 4)),
                        ("GROUP_ENTRY", "VET_V1", at(9, 25, 4)), ("TRADE_ENTRY", "TMA_V2", at(9, 26, 2)),
                        ("TRADE_EXIT", "TMA_V2", at(9, 49, 16)), ("GROUP_EXIT", "VET_V1", at(11, 5, 2))):
    ev(kind, {"strategy_id": sid}, when)
sent = 0
t = at(9, 15)
while t <= at(12, 30):          # the shipper's rhythm: a look every 30 s
    sent += BG.scan(day, t)
    t += shipper.GUARD_EVERY_S
gr = guard_rows()
check("TC-MON-0049", "one event all morning, the Tigris 2 noon buy", sent == 1 and len(gr) == 1
      and gr[0]["kind"] == "TRADE_ENTRY" and gr[0]["data"]["book_ref"] == "LIVE:a4c22e71", (sent, [x["data"] for x in gr]))

print("── TC-MON-0050 the shipper looks every GUARD_EVERY_S and ships what the guard queued at the next tick")
fresh("h")


class R:
    status_code = 200

    def __init__(self, body):
        self._b = body

    def json(self):
        return self._b


posted, looks, clk = [], [], [T0 + G + 1]


def poster(body):
    posted.append(body)
    ev_ = body.get("events") or []
    return R({"ok": True, "acked": max([e["seq"] for e in ev_]) if ev_ else None, "enabled": True})


def guard(legs, now):
    looks.append(now)
    return BG.scan(legs, now)


class NoLedger:
    pending = False

    def take(self, now):
        return []


sh = shipper.Shipper(clock=lambda: clk[0], poster=poster, ident=lambda: {"key": "K", "machine_id": "m"},
                     snap=lambda: {"market_open": True, "totals": {}, "rows": [], "legs": [noon]},
                     broker=lambda now: None, ledger=NoLedger(), guard=guard)
sh.step()
check("TC-MON-0050", "the first snapshot's legs are checked; the event is queued, not yet in that POST",
      len(looks) == 1 and not posted[0]["events"] and len(guard_rows()) == 1, (looks, posted[0].get("events")))
clk[0] += shipper.TICK_S
sh.step()
e2 = posted[1]["events"]
check("TC-MON-0050", "the next tick ships it", [x["kind"] for x in e2] == ["TRADE_ENTRY"] and e2[0]["data"]["book_ref"] == "LIVE:a4c22e71", e2)
check("TC-MON-0050", "no second look inside GUARD_EVERY_S", len(looks) == 1 and shipper.GUARD_EVERY_S > shipper.TICK_S)
clk[0] += shipper.GUARD_EVERY_S
sh.step()
check("TC-MON-0050", "a look again after GUARD_EVERY_S, and nothing new is sent", len(looks) == 2 and not posted[-1]["events"]
      and not outbox.pending(10), (looks, posted[-1]["events"]))
boom = shipper.Shipper(clock=lambda: clk[0], poster=poster, ident=lambda: {"key": "K", "machine_id": "m"},
                       snap=lambda: {"market_open": True, "totals": {}, "legs": [noon]}, broker=lambda now: None,
                       ledger=NoLedger(), guard=lambda legs, now: 1 / 0)
n0 = len(posted)
boom.step()
check("TC-MON-0050", "a guard that raises does not stop the snapshot", len(posted) == n0 + 1 and "snapshot" in posted[-1])
check("TC-MON-0050", "the app's shipper uses the real guard", shipper.Shipper().guard is BG.scan)

print("── TC-MON-0051 every strategy the Dashboard's fleet feed lists is covered, with no list kept here")
fresh("i")
from app.api import fleet_today_routes as F   # noqa: E402
from app.config.strategy_display import codename   # noqa: E402
ids = list(F.FLEET_IDS)
silent = [leg(sid, "NIFTY26D2225000CE", T0 + i, lid=f"LIVE:{sid}") for i, sid in enumerate(ids)]
got = BG.scan(silent, T0 + len(ids) + G + 1)
by = {x["data"]["strategy_id"]: x["data"] for x in guard_rows()}
check("TC-MON-0051", f"{len(ids)} strategies, each silent entry sent under its codename", got == len(ids) and set(by) == set(ids)
      and all(by[s]["codename"] == codename(s) for s in ids), (got, sorted(set(ids) - set(by))))
check("TC-MON-0051", "Tigris 2 is one of them", "TSG_V2" in ids)
src = (HERE.parent / "book_guard.py").read_text(encoding="utf-8")
code = "\n".join(l for l in src.splitlines() if not l.lstrip().startswith("#"))
check("TC-MON-0051", "the guard's code names no strategy (a new one needs no edit here)",
      not [s for s in ids if s in code], [s for s in ids if s in code])
check("TC-MON-0051", "an id nobody has heard of is sent too (its id stands in for a codename)",
      BG.scan([leg("ZED_V7", "NIFTY26D2225000PE", T0, lid="LIVE:Z")], T0 + G + 1) == 1
      and guard_rows()[-1]["data"]["strategy_id"] == "ZED_V7")

print()
if FAILS:
    print(f"{len(FAILS)} FAILED: {FAILS}")
    sys.exit(1)
print("ALL PASSED")
