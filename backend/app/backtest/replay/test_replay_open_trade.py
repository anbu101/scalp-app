# backend/app/backtest/replay/test_replay_open_trade.py
#
# ── REPLAY_OPEN_TRADE_20261228 ── (TD-403, DEF-389, DEF-390) TC-RPLV-0027 … 0033. The Dashboard's chart of an open trade. In PAPER+LIVE mode
# the paper copy of a live leg hid it: the LIVE row opened the chart without a trade. A paper Tigris 2 basket showed its noon buy alone.
# Throw-away HOME; the rows are booked by the app's own insert_trade / shadow book / paper repo and read by the pages' own loaders; no Kite.
#
#   cd backend && PYTHONPATH=$PWD python3 app/backtest/replay/test_replay_open_trade.py
import os
import sqlite3
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

TMP = Path(tempfile.mkdtemp(prefix="replay_open_"))
os.environ["HOME"] = str(TMP)
IST = timezone(timedelta(hours=5, minutes=30))
FAILS, N = [], [0]


def check(tc, name, ok, seen=""):
    N[0] += 1
    print(f"  {'PASS' if ok else 'FAIL'}  {tc} {name}" + ("" if ok else f"  [{str(seen)[:500]}]"))
    if not ok:
        FAILS.append(tc)


def at(d, h, m, s=0):
    return int(datetime(2026, 12, d, h, m, s, tzinfo=IST).timestamp())


from app.backtest.replay import live_replay as LR          # noqa: E402
from app.backtest.replay import replay_core as RC          # noqa: E402
from app.db import paper_trades_repo as PR                 # noqa: E402
from app.db import trades_repo as TR                       # noqa: E402
from app.db.migrations.runner import run_migrations        # noqa: E402
from app.db.sqlite import get_conn                         # noqa: E402
from app.event_bus.audit_logger import audit_muted         # noqa: E402
from app.risk import execution_modes as XM                 # noqa: E402
from app.trading import shadow_book as SB                  # noqa: E402

DB = TMP / "bt" / "backtest.db"
DB.parent.mkdir()
RC.runs_db_path = lambda: str(DB)
CE, PE, NOON = "NIFTY26D2926000CE", "NIFTY26D2926000PE", "NIFTY2710526100CE"          # the noon buy may be of the next expiry
c = sqlite3.connect(DB)
c.execute("CREATE TABLE backtest_candles_1m (instrument_token INTEGER, ts INTEGER, underlying TEXT, tradingsymbol TEXT, instrument_type TEXT, strike REAL,"
          " expiry TEXT, open REAL, high REAL, low REAL, close REAL, volume INTEGER, oi INTEGER, PRIMARY KEY(instrument_token, ts))")
for tok, sym, typ, k, exp, lv in ((1, "NIFTYSPOT", "SPOT", 0.0, "", 26000.0), (11, CE, "CE", 26000.0, "2026-12-29", 90.0), (12, PE, "PE", 26000.0, "2026-12-29", 90.0),
                                  (13, NOON, "CE", 26100.0, "2027-01-05", 90.0)):
    c.executemany("INSERT INTO backtest_candles_1m VALUES (?,?,?,?,?,?,?,?,?,?,?,0,0)",
                  [(tok, at(d, 9, 15) + 60 * i, "NIFTY", sym, typ, k, exp, lv, lv + 3, lv - 3, lv + i % 5) for d in (23, 24, 28) for i in range(375)])
c.commit()
c.close()
NOW = [at(28, 13, 0)]
LR._now_ts = lambda: NOW[0]
LR._dump_by_sym = lambda: {}
APP = get_conn()
with audit_muted():
    run_migrations(APP)
check("TC-RPLV-0027", "the rows of this test go into the throw-away HOME", str(TMP) in APP.execute("PRAGMA database_list").fetchone()[2])
BOTH = set()
XM.shadow_active = lambda sid: sid in BOTH


def when(table, idc, key, a, b):
    APP.execute(f"UPDATE {table} SET entry_time=? WHERE {idc}=?", (a, key))
    if b:
        APP.execute(f"UPDATE {table} SET exit_time=?, exit_price=95, exit_reason='EOD', state='CLOSED' WHERE {idc}=?", (b, key))


def live(key, sid, sym, a, b=None, group=None, dirn="SHORT", late=0):
    """A real leg as the managers book it; with the mode PAPER+LIVE the shadow book books its paper copy by itself (late = seconds after it)."""
    with audit_muted():
        TR.insert_trade(trade_id=key, strategy_id=sid, slot=key, symbol=sym, token=0, entry_price=90.0, qty=65, buy_order_id="o", sl_price=0.0, tp_price=0.0,
                        tp_mode="MANUAL", state="PROTECTED", trade_direction=dirn, group_id=group, trade_class=key)
        twin = SB.link_for(key) if sid in BOTH else None
    when("trades", "trade_id", key, a, b)
    if twin:
        when("paper_trades", "paper_trade_id", twin, a + late, b)
    APP.commit()
    return twin


def paper(key, sid, sym, a, b=None, dirn="SHORT", mode="PAPER", group=None):
    with audit_muted():
        PR.insert_paper_trade(paper_trade_id=key, strategy_name=sid, trade_mode=mode, symbol=sym, token=0, side=sym[-2:], entry_price=90.0, candle_ts=a, sl_price=0.0, tp_price=0.0,
                              rr=0.0, lots=1, lot_size=65, qty=65, trade_direction=dirn, group_id=group, trade_class=key)
        twin = SB.link_for(key) if sid in BOTH and mode == "LIVE" else None
    when("paper_trades", "paper_trade_id", key, a, b)
    if twin:
        when("paper_trades", "paper_trade_id", twin, a, b)
    APP.commit()
    return twin


def clear():
    for t in ("trades", "paper_trades", "shadow_links"):
        try:
            APP.execute(f"DELETE FROM {t}")
        except sqlite3.OperationalError:                    # shadow_links comes with the first copy
            pass
    APP.commit()


def find(sid, book=None, **k):
    with audit_muted():
        return LR.find_keys(strategy=sid, book=book, **k)


def chart(key):
    with audit_muted():
        o = LR.build_live_replay({"t": "trades", "a": "analytics"}[key[0]], key[2:], fill=False)
    return o if o.get("ok") else {"group": {"ids": o.get("error"), "open_legs": None}}


print("── 1. PAPER+LIVE: the live position and its paper copy")
BOTH.add("TSG_V1")
for late in (0, 1):
    clear()
    tw = [live(k, "TSG_V1", s, at(28, 9, 16), group="TSG_V1_2026-12-28", late=late) for k, s in (("T1", CE), ("T2", PE))]
    check("TC-RPLV-0027", f"the shadow book made both copies ({late} s later)", all(tw) and all(LR.row_key(r, "trades") in tw for r in LR.load_rows("trades")), tw)
    f = find("TSG_V1", "LIVE")
    check("TC-RPLV-0028", f"the LIVE row of the Dashboard opens the live position, not 'watching for an entry' (copy {late} s later)",
          f.get("key") in ("a|T1", "a|T2") and not f.get("watch") and f["nav"] == ["a|T1", "a|T2", "w|TSG_V1"] and sorted(chart(f["key"])["group"]["ids"]) == ["T1", "T2"], f)
    f = find("TSG_V1", "PAPER")
    check("TC-RPLV-0028", f"the PAPER row opens the paper copy (copy {late} s later)", f["key"][2:] in tw and sorted(chart(f["key"])["group"]["ids"]) == sorted(tw), f)
    f = find("TSG_V1")
    check("TC-RPLV-0029", f"no book asked for (the live chart, the meters): the real position (copy {late} s later)", f["key"][:3] == "a|T" and f["book"] == "LIVE", f)
with audit_muted():
    from app.api.live_replay_routes import _meter_slim
    m = _meter_slim("TSG_V1", False)
check("TC-RPLV-0029", "… and the card's meter is that of the open position", m.get("ok") and not m["watch"] and m["key"][:3] == "a|T", m)
APP.execute("UPDATE trades SET exit_time=?, exit_price=95, state='CLOSED'", (at(28, 11, 0),))
APP.commit()
f = find("TSG_V1", "LIVE")
check("TC-RPLV-0030", "the live legs are closed, the paper ones not: LIVE watches for an entry", f.get("watch") is True, f)
check("TC-RPLV-0030", "… and without a book the paper position is shown", find("TSG_V1")["key"][2:] in tw, find("TSG_V1"))
APP.execute("UPDATE paper_trades SET exit_time=?, exit_price=95, state='CLOSED'", (at(28, 11, 0),))
APP.execute("UPDATE paper_trades SET entry_time=?", (at(28, 9, 16),))
APP.commit()
f = find("TSG_V1")
check("TC-RPLV-0030", "nothing open: Prev walks through each trade once, the live row and not its copy", f["key"] == "w|TSG_V1" and f["nav"] == ["a|T1", "a|T2", "w|TSG_V1"], f)
for book, want in (("LIVE", ["a|T1"]), ("PAPER", [f"t|{tw[0]}"]), (None, ["a|T1"])):
    f = find("TSG_V1", book, symbol=CE, entry_ts=at(28, 9, 16))
    check("TC-RPLV-0030", f"a closed trade of the panel, book {book}: that book's row", [f.get("key")] == want, f)

print("── 2. a strategy that keeps its LIVE rows in the paper table (they are on both pages)")
clear()
BOTH.add("EMC_V1")
tw = paper("E1", "EMC_V1", CE, at(28, 10, 5), mode="LIVE", dirn="LONG", group="EMC")
check("TC-RPLV-0031", "the shadow book made the copy", bool(tw), tw)
f, g = find("EMC_V1", "LIVE"), find("EMC_V1", "PAPER")
check("TC-RPLV-0031", "LIVE opens the live row, PAPER the copy, and the live row is listed once although both pages have it",
      (f.get("key"), f.get("nav")) == ("t|E1", ["t|E1", "w|EMC_V1"]) and g.get("key") == f"t|{tw}", (f, g))
check("TC-RPLV-0031", "no book asked for: the live row", find("EMC_V1")["key"] == "t|E1", find("EMC_V1"))

print("── 3. the paper basket of Tigris 2")
BOTH.clear()
clear()
paper("L0", "TSG_V2", CE, at(24, 9, 16), at(24, 15, 15))
paper("L1", "TSG_V2", CE, at(28, 9, 16))
paper("L2", "TSG_V2", PE, at(28, 9, 16))
paper("X1", "TSG_V1", CE, at(28, 9, 16))
paper("NB", "TSG_V2", NOON, at(28, 12, 1), dirn="LONG")
f = find("TSG_V2")
o = chart(f["key"])
check("TC-RPLV-0032", "after the noon buy the chart of the open position holds the strangle too, and no leg of another day or of Tigris 1",
      f["key"] == "t|NB" and sorted(o["group"]["ids"]) == ["L1", "L2", "NB"] and o["group"]["open_legs"] == 3, (f, o["group"]))
w = o.get("waiting") or {}
check("TC-RPLV-0032", "… and the exit meter counts the money of the whole basket", o.get("live", {}).get("open") is True and any(i["text"].startswith("basket MTM") for i in w.get("items", []))
      and all(x[-7:] in (w.get("action") or "").replace(" ", "") for x in ("26000CE", "26000PE", "26100CE")), w)
APP.execute("UPDATE paper_trades SET exit_time=?, exit_price=80, exit_reason='SL', state='CLOSED' WHERE paper_trade_id='L1'", (at(28, 12, 30),))
APP.commit()
o = chart(find("TSG_V2")["key"])
check("TC-RPLV-0032", "a leg that is closed since stays on the chart; two are open", sorted(o["group"]["ids"]) == ["L1", "L2", "NB"] and o["group"]["open_legs"] == 2, o["group"])
got = {k: sorted(chart(f"t|{k}")["group"]["ids"]) for k in ("L0", "L1", "L2", "X1")}
check("TC-RPLV-0032", "opened from any leg the basket is the same; the other day and Tigris 1 stand alone", got == {"L0": ["L0"], "L1": ["L1", "L2", "NB"], "L2": ["L1", "L2", "NB"], "X1": ["X1"]}, got)
clear()
live("V1", "TSG_V2", CE, at(28, 9, 16), group="TSG_V2_2026-12-24")
live("V2", "TSG_V2", NOON, at(28, 12, 1), group="TSG_V2_2026-12-24", dirn="LONG")
live("V0", "TSG_V2", CE, at(24, 9, 16), at(24, 15, 15), group="TSG_V2_2026-12-24")
check("TC-RPLV-0032", "live and paper of the same day give the same basket", sorted(chart(find("TSG_V2")["key"])["group"]["ids"]) == ["V1", "V2"], find("TSG_V2"))
clear()
for k, s, a in (("H1", CE, at(28, 10, 5)), ("H2", PE, at(28, 10, 5)), ("H3", CE, at(28, 12, 1))):
    paper(k, "HA_V1", s, a, dirn="LONG")
check("TC-RPLV-0033", "the others without a group are joined by the minute as before", sorted(chart("t|H1")["group"]["ids"]) == ["H1", "H2"] and chart("t|H3")["group"]["ids"] == ["H3"], "")

print(f"\n{N[0] - len(FAILS)} passed, {len(FAILS)} failed")
sys.exit(1 if FAILS else 0)
