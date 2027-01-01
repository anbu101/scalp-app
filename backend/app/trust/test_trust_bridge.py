#!/usr/bin/env python3
# backend/app/trust/test_trust_bridge.py — ── TRUST_BRIDGE_20261217 ── (TD-277) TC-TRUST-0067…0080
#
# The evening job and what it is made of: the reader of a LIVE machine's copy (trust_live), the replay window
# (trust_replay, runner stubbed), fills linked by order id (trust_core), the delay / spread split and the
# booking / print checks, the whole analysis on a small made-up copy, the store (trust_store) and the job's
# gates (trust_job). Everything runs in a throw-away folder; no network, no real app folder.
#
#   python3 backend/app/trust/test_trust_bridge.py
import hashlib
import json
import os
import shutil
import sqlite3
import sys
import tempfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(tempfile.mkdtemp(prefix="trust_bridge_test_"))
os.environ["HOME"] = str(ROOT / "home")
os.environ["USERPROFILE"] = str(ROOT / "home")
(ROOT / "home").mkdir()
for _v in ("SCALP_APP_HOME", "DB_PATH", "SCALP_DATA_DIR", "SCALP_SUPERVISED"):
    os.environ.pop(_v, None)
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from app.trust import trust_core as TC, trust_job as TJ, trust_live as TL, trust_replay as TR, trust_store as TS  # noqa: E402
from app.trust import trust_mirror as TM  # noqa: E402

IST = timezone(timedelta(hours=5, minutes=30))
FAILS, PASSES = [], [0]


def check(tc, name, cond, detail=""):
    if cond:
        PASSES[0] += 1
        print(f"  ok   {tc} {name}")
    else:
        FAILS.append(f"{tc} {name}")
        print(f"  FAIL {tc} {name}  -> {str(detail)[:400]}")


def ts(day, hhmmss):
    return int(datetime.fromisoformat(f"{day} {hhmmss}").replace(tzinfo=IST).timestamp())


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


DAY = "2026-12-16"
MAIN, HEDGE = "NIFTY26D2226000PE", "NIFTY26D2225500PE"
IC1 = "NIFTY26D2226500CE"


def make_tree(name="tree"):
    """A small copy of a LIVE machine: one Timberwolf pair, one Icarus short, a paper row and an open row."""
    t = ROOT / name / ".scalp-app"
    (t / "data").mkdir(parents=True)
    (t / "slippage" / "raw").mkdir(parents=True)
    (t / "exports").mkdir()
    c = sqlite3.connect(t / "data" / "app.db")
    c.executescript("""
    CREATE TABLE trades (trade_id TEXT, strategy_id TEXT, slot TEXT, symbol TEXT, token INT, entry_time INT,
      entry_price REAL, qty INT, buy_order_id TEXT, sl_price REAL, sl_order_id TEXT, tp_price REAL, tp_mode TEXT,
      state TEXT, exit_time INT, exit_price REAL, exit_order_id TEXT, exit_reason TEXT, created_at INT,
      trade_direction TEXT, group_id TEXT, trade_class TEXT);
    CREATE TABLE vet_trades (id INTEGER PRIMARY KEY, group_id TEXT, leg_role TEXT, mode TEXT, direction TEXT,
      tradingsymbol TEXT, qty INT, entry_ts INT, entry_price REAL, entry_order_id TEXT, exit_ts INT,
      exit_price REAL, exit_reason TEXT, exit_order_id TEXT, status TEXT);
    CREATE TABLE tma2_trades (id INTEGER PRIMARY KEY, group_id TEXT, mode TEXT, direction TEXT, tradingsymbol TEXT,
      qty INT, entry_ts INT, entry_price REAL, entry_order_id TEXT, exit_ts INT, exit_price REAL, exit_reason TEXT,
      status TEXT);
    """)
    c.executemany("INSERT INTO tma2_trades VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)", [
        (1, "G1", "LIVE", "SELL", MAIN, 65, ts(DAY, "10:00:05"), 100.5, "O1", ts(DAY, "10:30:10"), 90.0, "XOVER", "CLOSED"),
        (2, "G1", "LIVE", "BUY", HEDGE, 65, ts(DAY, "10:00:04"), 2.0, "O2", ts(DAY, "10:30:11"), 1.5, "XOVER", "CLOSED"),
        (3, "G2", "PAPER", "SELL", MAIN, 65, ts(DAY, "11:00:00"), 80.0, "", ts(DAY, "11:30:00"), 70.0, "XOVER", "CLOSED"),
        (4, "G3", "LIVE", "SELL", MAIN, 65, ts(DAY, "14:00:00"), 60.0, "O9", None, None, None, "OPEN")])
    c.executemany("INSERT INTO trades (trade_id, strategy_id, slot, symbol, entry_time, entry_price, qty, buy_order_id,"
                  " state, exit_time, exit_price, exit_order_id, exit_reason, trade_direction, group_id, trade_class)"
                  " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", [
        ("t1", "IC_V2", "IC_V2_L1", IC1, ts(DAY, "09:18:20"), 50.0, 65, "O5", "CLOSED", ts(DAY, "15:14:30"), 20.0,
         "O6", "EOD", "SHORT", "IC-1", "L1"),
        ("t2", "SCALP_V1", "CE_1", IC1, ts(DAY, "09:30:00"), 40.0, 65, "O7", "CLOSED", ts(DAY, "09:40:00"), 30.0,
         "O8", "TP", "SHORT", None, None)])
    c.commit()
    c.close()
    book = {"day": DAY, "complete": True, "orders": [{"order_id": "O1"}], "trades": [
        {"order_id": "O1", "tradingsymbol": MAIN, "transaction_type": "SELL", "quantity": 65, "average_price": 100.5,
         "fill_timestamp": f"{DAY} 10:00:06"},
        {"order_id": "X1", "tradingsymbol": MAIN, "transaction_type": "SELL", "quantity": 65, "average_price": 99.0,
         "fill_timestamp": f"{DAY} 10:00:07"},                      # another order, same contract and minute
        {"order_id": "O2", "tradingsymbol": HEDGE, "transaction_type": "BUY", "quantity": 65, "average_price": 2.0,
         "fill_timestamp": f"{DAY} 10:00:05"},
        {"order_id": "E1", "tradingsymbol": MAIN, "transaction_type": "BUY", "quantity": 65, "average_price": 90.2,
         "fill_timestamp": f"{DAY} 10:30:20"},
        {"order_id": "E2", "tradingsymbol": HEDGE, "transaction_type": "SELL", "quantity": 65, "average_price": 1.5,
         "fill_timestamp": f"{DAY} 10:30:21"},
        {"order_id": "O5", "tradingsymbol": IC1, "transaction_type": "SELL", "quantity": 65, "average_price": 50.0,
         "fill_timestamp": f"{DAY} 09:18:21"},
        {"order_id": "O6", "tradingsymbol": IC1, "transaction_type": "BUY", "quantity": 65, "average_price": 20.0,
         "fill_timestamp": f"{DAY} 15:14:31"}]}
    (t / "slippage" / "raw" / f"{DAY}.json").write_text(json.dumps(book))
    (t / "slippage" / "raw" / "2026-12-15.json").write_text("{not json")
    s = sqlite3.connect(t / "slippage" / "slippage.db")
    s.execute("CREATE TABLE order_stamps (id INTEGER PRIMARY KEY, order_id TEXT, op TEXT, side TEXT, symbol TEXT, "
              "ref_ltp REAL, ref_age_s REAL, sent_at REAL, strategy_id TEXT, status TEXT, qty INT, filled_qty INT, "
              "fill_price REAL, order_ts INT, fill_ts INT)")
    s.executemany("INSERT INTO order_stamps (order_id, side, symbol, ref_ltp, filled_qty, fill_price, fill_ts) "
                  "VALUES (?,?,?,?,?,?,?)", [
        ("O1", "SELL", MAIN, 100.8, 65, 100.5, ts(DAY, "10:00:06")),
        ("S1", "SELL", MAIN, 55.0, 65, 54.5, ts("2026-12-14", "10:00:06"))])     # a day with no day book
    s.commit()
    s.close()
    cfg = {"fence": "TRUST_KEEP_20261217", "configs": {"h1": {"s1": {"main": {"lots": 2}}, "tp": 5}},
           "sessions": [{"day": DAY, "strategy_id": "TMA_V2", "mode": "LIVE", "degraded": False, "config_hash": "h1"},
                        {"day": DAY, "strategy_id": "VET_V1", "mode": "PAPER", "degraded": False, "config_hash": "h1"},
                        {"day": "2026-12-17", "strategy_id": "TMA_V2", "mode": "LIVE", "degraded": True,
                         "config_hash": "h1"}], "changes": []}
    (t / "exports" / "trust_config.json").write_text(json.dumps(cfg))
    return t


def make_recorder():
    p = ROOT / "rec.db"
    c = sqlite3.connect(p)
    c.execute("CREATE TABLE backtest_candles_1m (tradingsymbol TEXT, ts INT, open REAL, high REAL, low REAL, "
              "close REAL, expiry TEXT)")
    rows = []
    for sym, hm, o, h, lo, cl in (
            (MAIN, "09:59:00", 101.5, 102, 100.9, 101.0), (MAIN, "10:00:00", 101.0, 101.2, 100.0, 100.4),
            (MAIN, "10:30:00", 90.5, 90.6, 89.9, 90.0),
            (HEDGE, "09:59:00", 2.0, 2.1, 1.9, 2.0), (HEDGE, "10:00:00", 2.0, 2.0, 1.95, 2.0),
            (HEDGE, "10:30:00", 1.5, 1.55, 1.5, 1.5),
            (IC1, "09:17:00", 51, 51, 49.5, 49.6), (IC1, "09:18:00", 49.6, 50.2, 49.4, 50.0),
            (IC1, "15:13:00", 20, 20.2, 19.9, 20.1), (IC1, "15:14:00", 20.1, 20.1, 19.9, 20.0)):
        rows.append((sym, ts(DAY, hm), o, h, lo, cl, "2026-12-22"))
    c.executemany("INSERT INTO backtest_candles_1m VALUES (?,?,?,?,?,?,?)", rows)
    c.commit()
    c.close()
    return p


TREE = make_tree()
REC = make_recorder()

# ── TC-TRUST-0067 / 0068: LIVE legs from the copy ──
print("LIVE legs")
before = sha(TREE / "data" / "app.db")
legs, notes = TL.read_legs(TREE / "data" / "app.db")
by = {(lg["strategy"], lg["symbol"], lg["direction"]): lg for lg in legs}
m = by.get(("TMA_V2", MAIN, "SHORT"))
check("TC-TRUST-0067", "closed LIVE legs only: the paper row and the open row are left out", len(legs) == 3, legs)
check("TC-TRUST-0067", "the booked time is the minute, the second is kept beside it",
      m and m["entry_dt"] == datetime(2026, 12, 16, 10, 0) and m["entry_seen"].second == 5
      and m["exit_dt"] == datetime(2026, 12, 16, 10, 30))
check("TC-TRUST-0067", "labels: Timberwolf SELL / BUY, Icarus its leg class; order ids carried",
      m and m["leg"] == "SELL" and by[("TMA_V2", HEDGE, "LONG")]["leg"] == "BUY"
      and by[("IC_V2", IC1, "SHORT")]["leg"] == "L1" and m["entry_order_id"] == "O1"
      and by[("IC_V2", IC1, "SHORT")]["exit_order_id"] == "O6")
check("TC-TRUST-0067", "notes name the open leg and the strategy not covered",
      any("still open" in n and "TMA_V2" in n for n in notes) and any("SCALP_V1 1" in n for n in notes), notes)
check("TC-TRUST-0068", "the copy's database is not changed by reading it", sha(TREE / "data" / "app.db") == before)
check("TC-TRUST-0068", "legs entered before the window start are left out",
      TL.read_legs(TREE / "data" / "app.db", d_from="2026-12-17")[0] == [])

# ── TC-TRUST-0069: broker fills ──
print("broker fills")
fills, books, stamps = TL.read_fills(TREE)
check("TC-TRUST-0069", "a day book's trades become fills", sum(1 for f in fills if f["src"] == "day_book") == 7, fills)
check("TC-TRUST-0069", "an unreadable day book is skipped and named", books.get("2026-12-15", {}).get("unreadable") is True)
st = [f for f in fills if f["src"] == "stamp"]
check("TC-TRUST-0069", "order stamps give fills only for a day without a day book",
      len(st) == 1 and st[0]["order_id"] == "S1" and st[0]["ts"].date().isoformat() == "2026-12-14", st)
check("TC-TRUST-0069", "the stamp of an order is kept for the split", stamps.get("O1", {}).get("ref_ltp") == 100.8)

# ── TC-TRUST-0070: settings and the calendar ──
print("settings and calendar")
cfgs, sessions, cnotes = TL.read_configs(TREE / "exports" / "trust_config.json")
check("TC-TRUST-0070", "a session's settings are the ones its snapshot names",
      cfgs.get("TMA_V2", {}).get(DAY, {}).get("tp") == 5 and (DAY, "TMA_V2") in sessions)
cal = TL.build_calendar(sessions, legs)
check("TC-TRUST-0070", "a LIVE session is LIVE and clean; a degraded one is not clean",
      cal[(DAY, "TMA_V2")]["clean"] == "Y" and cal[("2026-12-17", "TMA_V2")]["clean"] == "N")
check("TC-TRUST-0070", "LIVE legs on a day with no session row: LIVE, settings unknown, not clean",
      cal[(DAY, "IC_V2")]["live_status"] == "LIVE" and cal[(DAY, "IC_V2")]["clean"] == "N"
      and cal[(DAY, "IC_V2")]["flags"] == "NO_SETTINGS")
check("TC-TRUST-0070", "a PAPER session is not LIVE", cal[(DAY, "VET_V1")]["live_status"] == "OFF")
cal2 = TL.build_calendar(sessions, legs, {(DAY, "TMA_V2"): {"clean": "N", "flags": "DEF-999", "lots": ""}})
check("TC-TRUST-0070", "the admin's own row wins field by field, empty fields change nothing",
      cal2[(DAY, "TMA_V2")]["clean"] == "N" and cal2[(DAY, "TMA_V2")]["flags"] == "DEF-999"
      and cal2[(DAY, "TMA_V2")]["live_status"] == "LIVE")
check("TC-TRUST-0070", "a missing settings record is a note, not an error",
      TL.read_configs(TREE / "exports" / "none.json")[2] != [])

# ── TC-TRUST-0071: fills linked by order id ──
print("order-id link")
links = TC.link_fills(legs, fills)
i_main = legs.index(m)
check("TC-TRUST-0071", "a leg that names its order takes that order's fill, not the other one of that minute",
      links[(i_main, "entry")]["link"] == "ORDER_ID" and links[(i_main, "entry")]["broker_px"] == 100.5, links)
check("TC-TRUST-0071", "a side with no order id still links by contract, side and time",
      links[(i_main, "exit")]["broker_px"] == 90.2 and links[(i_main, "exit")]["link"] in ("ORDER", "POOLED"))
legs_wrong = [dict(lg, entry_order_id="X1" if lg is m else lg["entry_order_id"], qty=lg["qty"]) for lg in legs]
legs_wrong[i_main]["qty"] = 130
check("TC-TRUST-0071", "an order whose quantity is not the leg's is not linked by id",
      TC.link_fills(legs_wrong, fills).get((i_main, "entry"), {}).get("link") != "ORDER_ID")

# ── TC-TRUST-0072: the replay window ──
print("replay window")
check("TC-TRUST-0072", "lots are set in each strategy's own shape; the paper size is dropped",
      TR.with_lots("TMA_V2", {"s1": {"main": {"lots": 3}}, "paper_lots": 5}, 1) == {"s1": {"main": {"lots": 1}, "hedge": {"lots": 1}}}
      and TR.with_lots("VET_V1", {}, 1) == {"quantity": {"lots": 1}, "lots": 1}
      and TR.with_lots("IC_V2", {"legs": [{"lots": 3}], "adjust": {"a": {"lots": 3}, "b": 1}}, 1)
      == {"legs": [{"lots": 1}], "adjust": {"a": {"lots": 1}, "b": 1}})
from app.parity import parity_core as PC  # noqa: E402

packs, calls = [], []
_saved = (PC.build_pack, PC.to_runner_config, PC.session_calendar, TR._run)


def _fake_pack(d, main_path=None, d_from=None, **k):
    fd, p = tempfile.mkstemp(prefix="pack_", dir=str(ROOT))
    os.close(fd)
    packs.append(p)
    return p, {"special_days": []}


def _fake_run(pc, sid, d1, d2, pack, rcfg):
    calls.append(rcfg)
    tag = rcfg["tag"]
    return {"legs": [{"symbol": MAIN, "side": "SELL", "qty": 65, "entry_ts": ts(day, "10:00:00"), "exit_ts": ts(day, "10:30:00"),
                      "entry": 100.0 + tag, "exit": 90.0, "reason": "XOVER", "gross": 650.0, "charges": 50.0,
                      "condition": f"v{tag}"} for day in ("2026-12-16", "2026-12-17", "2026-12-18")],
            "aborted": None, "skip_notes": []}


PC.build_pack = _fake_pack
PC.to_runner_config = lambda sid, cfg, d: (dict(cfg), [])
PC.session_calendar = lambda a, b: ["2026-12-16", "2026-12-17", "2026-12-18"]
TR._run = _fake_run
try:
    res = TR.replay_window("TMA_V2", date(2026, 12, 16), date(2026, 12, 18),
                           {"2026-12-16": {"tag": 1}, "2026-12-18": {"tag": 2}}, lots=None)
    got = [(datetime.fromtimestamp(b["entry_ts"], IST).date().isoformat(), b["entry"]) for b in res["legs"]]
    check("TC-TRUST-0072", "one replay per distinct settings; a leg comes from the settings of its entry day",
          res["variants"] == 2 and len(calls) == 2
          and got == [("2026-12-16", 101.0), ("2026-12-17", 101.0), ("2026-12-18", 102.0)], got)
    check("TC-TRUST-0072", "the temporary pack is removed", packs and not any(os.path.exists(p) for p in packs))
    n_before = len(packs)
    res0 = TR.replay_window("TMA_V2", date(2026, 12, 16), date(2026, 12, 18), {}, lots=1)
    check("TC-TRUST-0072", "no settings: nothing is replayed and no pack is built",
          res0["legs"] == [] and len(packs) == n_before and any("no settings" in n for n in res0["notes"]))
    core = TR.to_core_legs(res)
    check("TC-TRUST-0072", "replay legs reach the engine as IST wall times with the runner's own money",
          core[0]["entry_dt"] == datetime(2026, 12, 16, 10, 0) and core[0]["direction"] == "SHORT"
          and core[0]["gross"] == 650.0 and core[0]["charges"] == 50.0)
    check("TC-TRUST-0072", "a synthetic contract never reaches the engine",
          TR.to_core_legs({"strategy_id": "VET_V1", "legs": [{"symbol": "SYN-1", "entry_ts": 1, "entry": 1}]}) == [])
finally:
    PC.build_pack, PC.to_runner_config, PC.session_calendar, TR._run = _saved


# ── TC-TRUST-0073 … 0075: the whole analysis on the small copy ──
print("analysis")


def stub_replay(sid, d1, d2, by_day):
    if sid != "TMA_V2":
        raise AssertionError("only Timberwolf has settings here")
    return {"strategy_id": sid, "variants": 1, "took_s": 0.0, "notes": [], "legs": [
        {"symbol": MAIN, "side": "SELL", "qty": 65, "entry_ts": ts(DAY, "10:00:00"), "exit_ts": ts(DAY, "10:30:00"),
         "entry": 101.0, "exit": 90.0, "reason": "XOVER", "condition": "E1"},
        {"symbol": HEDGE, "side": "BUY", "qty": 65, "entry_ts": ts(DAY, "10:00:00"), "exit_ts": ts(DAY, "10:30:00"),
         "entry": 2.0, "exit": 1.5, "reason": "XOVER", "condition": "E1"}]}


before = {p: sha(p) for p in (TREE / "data" / "app.db", TREE / "slippage" / "slippage.db", REC)}
out = TJ.analyse(TREE, DAY, DAY, recorder=REC, replay=stub_replay)
s = out["summary"]
S = s["S"]["TMA_V2"]["ALL"]["S"]
check("TC-TRUST-0075", "S: sell filled 0.5 under the rule price, buy-back 0.2 over it -> 0.35 a unit",
      S["n"] == 2 and abs(S["value"] - 0.35) < 1e-9, S)
check("TC-TRUST-0075", "the session is in the clean view (LIVE, settings recorded)",
      s["S"]["TMA_V2"]["CLEAN"]["S"]["n"] == 2)
g = s["G"].get("TMA_V2", {}).get("ALL", {})
days = {(r["strategy"], r["day"]): r for r in out["days"]}
d0 = days[("TMA_V2", DAY)]
check("TC-TRUST-0075", "the bridge adds up: G = LIVE net − replay net, nothing unexplained",
      abs(d0["G"] - (d0["live_net"] - d0["bt_net"])) < 0.011 and abs(d0["unexplained"]) < 0.011
      and s["unexplained_max"] < 0.011 and g.get("sessions") == 1, d0)
check("TC-TRUST-0075", "LIVE made 32.50 less on the sell (0.5 × 65) and that is the entry-price line",
      abs(d0["entry_px"] + 32.5) < 0.011, d0)
check("TC-TRUST-0075", "a strategy with no settings: S is measured, the bridge is not, and a note says so",
      "IC_V2" in s["S"] and "IC_V2" not in s["G"] and any(n.startswith("IC_V2: no settings") for n in out["notes"]),
      out["notes"])
check("TC-TRUST-0075", "rows are tagged as measured (not a study) with recorded settings",
      out["fills"][0]["study"] == 0 and out["fills"][0]["config_src"] == "RECORDED" and s["window"]["to"] == DAY)
check("TC-TRUST-0075", "nothing in the copy or the recorder is changed",
      all(sha(p) == h for p, h in before.items()))
row = next(r for r in out["fills"] if r["strategy"] == "TMA_V2" and r["symbol"] == MAIN and r["which"] == "entry")
check("TC-TRUST-0073", "delay + spread = the fill's cost (ref 100.8: delay +0.2, spread +0.3)",
      abs(row["c_delay"] - 0.2) < 1e-9 and abs(row["c_spread"] - 0.3) < 1e-9
      and abs(row["c_delay"] + row["c_spread"] - row["c"]) < 1e-9, row)
sp = s["S_split"].get("TMA_V2", {})
check("TC-TRUST-0073", "the split covers only fills whose order has a stamp",
      sp.get("n") == 1 and sp.get("S_delay") == 0.2 and sp.get("S_spread") == 0.3, sp)
check("TC-TRUST-0073", "a stamp without a price seen leaves the fill out of the split",
      TJ.split_delay_spread([dict(row, c_delay=None)], {"O1": {"ref_ltp": None}}) == {})
ck = s["checks"]["TMA_V2"]
check("TC-TRUST-0074", "a booked price that is not the broker's is counted, with its rupees (booked 90.0, paid 90.2)",
      ck["booking_diff"] == 1 and abs(ck["booking_rs"] - 13.0) < 0.011, ck)
check("TC-TRUST-0074", "every side found its broker fill; none without a recorder candle",
      ck["unlinked"] == 0 and ck["no_ref"] == 0 and ck["sides"] == 4)
odd = TJ.check_rows([dict(row, broker_px=150.0, booked_px=150.0)],
                    [{"order_id": "O1", "px": 150.0, "ts": datetime(2026, 12, 16, 10, 0, 6)}], REC)
check("TC-TRUST-0074", "a fill outside its minute's candle is an odd print", odd["TMA_V2"]["odd_print"] == 1, odd)
un = TJ.check_rows([dict(row, broker_px=None)], [], REC)
check("TC-TRUST-0074", "a side with no broker fill is counted as unlinked", un["TMA_V2"]["unlinked"] == 1)

# ── TC-TRUST-0076: the store ──
print("store")
db = ROOT / "t.db"
r1 = TS.save_run("src", "VPS", "2026-12-10", DAY, 100, "ok", 1.0, {"a": 1}, ["n"],
                 {"days": [{"strategy": "TMA_V2", "day": "2026-12-10", "G": 1.0}, {"strategy": "TMA_V2", "day": DAY, "G": 2.0}],
                  "fills": [{"strategy": "TMA_V2", "day": "2026-12-10"}, {"strategy": "TMA_V2", "day": DAY}],
                  "pairs": [{"strategy": "TMA_V2", "anchor": "2026-12-10"}, {"strategy": "TMA_V2", "anchor": DAY}]},
                 1000, path=db)
r2 = TS.save_run("src", "VPS", DAY, DAY, 200, "ok", 1.0, {"a": 2}, [],
                 {"days": [{"strategy": "TMA_V2", "day": DAY, "G": 9.0}], "fills": [{"strategy": "TMA_V2", "day": DAY}],
                  "pairs": [{"strategy": "TMA_V2", "anchor": DAY}]}, 2000, path=db)
rows = TS.day_rows("src", path=db)
check("TC-TRUST-0076", "a run replaces the rows of its own window and keeps the earlier days",
      [(r["day"], r["g"], r["run_id"]) for r in rows] == [("2026-12-10", 1.0, r1), (DAY, 9.0, r2)], rows)
c = sqlite3.connect(db)
check("TC-TRUST-0076", "fills and pairs are stored once per day too",
      c.execute("SELECT count(*) FROM fills").fetchone()[0] == 2 and c.execute("SELECT count(*) FROM pairs").fetchone()[0] == 2)
c.close()
TS.save_run("src", "VPS", None, None, None, "failed", 0.1, None, ["Boom"], None, 3000, path=db)
last = TS.last_run("src", status="ok", path=db)
check("TC-TRUST-0076", "the last good run is found past a failed one, with its summary",
      last and last["id"] == r2 and last["summary"] == {"a": 2} and last["mirror_at"] == 200)
check("TC-TRUST-0076", "a failed run stores no rows and changes none", len(TS.day_rows("src", path=db)) == 2)
check("TC-TRUST-0076", "the store is this user's only", (os.stat(db).st_mode & 0o077) == 0)

# ── TC-TRUST-0077 / 0078: the job and its gates ──
print("job")
SRC = "0123456789abcdef"
home = TM.root() / SRC
(home / "tree").mkdir(parents=True)
shutil.copytree(TREE, home / "tree" / ".scalp-app")
MIRROR_AT = ts(DAY, "16:31:00")
(home / "meta.json").write_text(json.dumps({"id": SRC, "label": "VPS test", "latest_at": MIRROR_AT}))
sent, pulls = [], []
state = {"admin": True, "pull": {"state": "pulled", "id": SRC}}
TJ.is_admin = lambda: state["admin"]
TJ._notify = lambda text: sent.append(text)
SET = TM.settings_path()
SET.parent.mkdir(parents=True, exist_ok=True)
SET.write_text(json.dumps({"sender": True}))               # ── SLIP_SENDER_20261229 ──
TJ._recorder = lambda: REC
TM.pull = lambda source=None, now=None: (pulls.append(source), dict(state["pull"]))[1]
NOW = ts(DAY, "17:10:00")

state["admin"] = False
check("TC-TRUST-0077", "a standard licence: nothing is pulled, nothing is stored",
      TJ.run(now=NOW, replay=stub_replay)["state"] == "off" and pulls == [] and not TS.db_path().exists())
state["admin"] = True
state["pull"] = {"state": "failed", "message": "no network"}
check("TC-TRUST-0077", "a failed pull stores no run and sends nothing",
      TJ.run(now=NOW, replay=stub_replay)["state"] == "failed" and TS.last_run() is None and sent == [])
state["pull"] = {"state": "pulled", "id": SRC}
r = TJ.run(now=NOW, replay=stub_replay)
last = TS.last_run(SRC, status="ok")
check("TC-TRUST-0077", "a new copy is analysed, stored and one line is sent",
      r["state"] == "ok" and last and last["mirror_at"] == MIRROR_AT and last["d_from"] == DAY and last["d_to"] == DAY
      and len(sent) == 1 and len(TS.day_rows(SRC)) >= 1, r)
check("TC-TRUST-0077", "the report names the strategy, the slippage of an order and the result of a day, and on which machine the trades were",
      "\nReal-money trades on: VPS test\n" in sent[0] and "Timberwolf" in sent[0] and "Slippage per order: ₹23. Our limit is ₹32, so ₹9 under it" in sent[0] and "Result of a day: " in sent[0], sent[0])
state["pull"] = {"state": "current", "id": SRC}
r = TJ.run(now=NOW + 3600, replay=stub_replay)
check("TC-TRUST-0077", "the same copy is not worked on twice: no second run, no second line",
      r["state"] == "current" and len(sent) == 1 and TS.last_run(SRC)["id"] == last["id"])
r = TJ.run(now=NOW + 3600, replay=stub_replay, force=True, notify=False)
check("TC-TRUST-0077", "force runs it again; the day is still stored once",
      r["state"] == "ok" and len(sent) == 1
      and len([x for x in TS.day_rows(SRC) if x["strategy"] == "TMA_V2" and x["day"] == DAY]) == 1)
# ── LIVE_DAY1_20261229 ── "Run now" of the page: worked out again, not sent to the channel again
r = TJ.run(now=NOW + 3700, replay=stub_replay, force=True)
check("TC-TRUST-0128", "\"Run now\" on a copy whose report was sent works it out again and sends nothing", r["state"] == "ok" and len(sent) == 1, (r, sent))
meta_f = home / "meta.json"
meta_f.write_text(json.dumps({"id": SRC, "label": "VPS test", "latest_at": MIRROR_AT + 60}))
r = TJ.run(now=NOW + 3800, replay=stub_replay, force=True)
r2 = TJ.run(now=NOW + 3900, replay=stub_replay)
check("TC-TRUST-0128", "\"Run now\" before the evening run: that one sends the report, the evening run not once more", r["state"] == "ok" and r2["state"] == "current" and len(sent) == 2, (r, r2, len(sent)))
meta_f.write_text(json.dumps({"id": SRC, "label": "VPS test", "latest_at": MIRROR_AT + 120}))
TJ._notify = lambda text: (sent.append(text), False)[1]         # no such channel, or Telegram refuses
r = TJ.run(now=NOW + 4000, replay=stub_replay)
TJ._notify = lambda text: (sent.append(text), True)[1]
r2 = TJ.run(now=NOW + 4100, replay=stub_replay, force=True)
r3 = TJ.run(now=NOW + 4200, replay=stub_replay, force=True)
check("TC-TRUST-0128", "the channel did not get the evening's report: \"Run now\" sends it, once", len(sent) == 4 and r2["state"] == r3["state"] == "ok", (r, r2, r3, len(sent)))
TJ._notify = lambda text: sent.append(text)
# ── SLIP_SENDER_20261229 ── one Mac sends; a restart in between
del sent[1:]
for i, cfg in enumerate(({}, {"sender": False}, {"sender": True, "telegram": False})):
    SET.write_text(json.dumps(cfg))
    meta_f.write_text(json.dumps({"id": SRC, "label": "VPS test", "latest_at": MIRROR_AT + 180 + i}))
    r = TJ.run(now=NOW + 4300 + i, replay=stub_replay)
    check("TC-TRUST-0131", f"a Mac that is not the sender ({cfg}) works the report out and sends nothing",
          r["state"] == "ok" and len(sent) == 1 and TS.last_run(SRC)["mirror_at"] == MIRROR_AT + 180 + i, (r, len(sent)))
SET.write_text(json.dumps({"sender": True}))
meta_f.write_text(json.dumps({"id": SRC, "label": "VPS test", "latest_at": MIRROR_AT + 200}))


def closing(*a, **k):
    raise ImportError("the app was swapped")


_line = TJ.line_for
TJ.line_for = closing
r = TJ.run(now=NOW + 4400, replay=stub_replay)
TJ.line_for = _line
r2 = TJ.run(now=NOW + 4500, replay=stub_replay)
r3 = TJ.run(now=NOW + 4600, replay=stub_replay)
check("TC-TRUST-0132", "the app is restarted before the report is sent: the next try of the evening sends it, once",
      r["state"] == "failed" and r2["state"] == r3["state"] == "current" and len(sent) == 2 and "Real-money trades on: VPS test" in sent[1]
      and "Timberwolf" in sent[1], (r, r2, r3, len(sent)))
meta_f.write_text(json.dumps({"id": SRC, "label": "VPS test", "latest_at": MIRROR_AT}))
del sent[1:]


def boom(*a, **k):
    raise RuntimeError("replay broke")


_an = TJ.analyse
TJ.analyse = boom
r = TJ.run(now=NOW + 7200, force=True)
TJ.analyse = _an
check("TC-TRUST-0077", "an error inside never reaches the scheduler; the run is stored as failed",
      r["state"] == "failed" and TS.last_run()["status"] == "failed" and len(sent) == 1)

ran = []
TJ.run = lambda **k: (ran.append(k), {"state": "ok"})[1]
os.environ["SCALP_SUPERVISED"] = "systemd"
check("TC-TRUST-0078", "never on a VPS", TJ.evening_job(now=NOW) is None and ran == [])
os.environ.pop("SCALP_SUPERVISED")
state["admin"] = False
check("TC-TRUST-0078", "never on a standard licence", TJ.evening_job(now=NOW) is None and ran == [])
state["admin"] = True
check("TC-TRUST-0078", "not on a weekend", TJ.evening_job(now=ts("2026-12-19", "17:10:00")) is None and ran == [])
TM.settings_path().write_text(json.dumps({"enabled": False}))
check("TC-TRUST-0078", "switched off in the trust settings", TJ.evening_job(now=NOW) is None and ran == [])
TM.settings_path().unlink()
TJ._recorder = lambda: ROOT / "no-recorder.db"
check("TC-TRUST-0078", "not on a machine without a recorder", TJ.evening_job(now=NOW) is None and ran == [])
TJ._recorder = lambda: REC
check("TC-TRUST-0078", "an admin Mac on a trading day runs it", TJ.evening_job(now=NOW) == {"state": "ok"} and len(ran) == 1)

# ── TC-TRUST-0079: the line ──
print("line")
summ = {"window": {"to": DAY}, "S": {"VET_V1": {
    "CLEAN": {"S": {"value": 0.338, "n": 54, "read": "not clear of ₹0.50"}},
    "ALL": {"S": {"value": 0.762, "n": 91, "read": "above ₹0.50"}}},
    "IC_V4": {"CLEAN": {"S": {"value": None, "n": 0, "read": "no fills"}},
              "EXCL_KILL": {"S": {"value": None, "n": 0, "read": "no fills"}},
              "ALL": {"S": {"value": -0.231, "n": 8, "sessions": 2, "read": "early: n 8/30, sessions 2/10"}}}},
    "G": {"VET_V1": {"CLEAN": {"sessions": 13, "G_per_lot_session": -126.8}, "ALL": {"sessions": 24, "G_per_lot_session": -1073.4}}}}
line = TJ.line_for(summ, "VPS")
check("TC-TRUST-0079", "the clean view is shown where it has fills, in rupees for one lot",
      "Slippage per order: ₹22. Our limit is ₹32, so ₹10 under it\nResult of a day: ₹127 less than the backtest" in line, line)
check("TC-TRUST-0079", "with no clean fills the widest view is shown, marked early",
      "Icefield\n⏳ Too early to judge: 8 of 30 orders, 2 of 10 days\nSlippage per order: none, our price was ₹15 better. Our limit is ₹32" in line, line)
check("TC-TRUST-0079", "no trades: the line says so",
      "No real trades to compare yet" in TJ.line_for({"window": {"to": DAY}, "S": {}, "G": {}}))

# ── TC-TRUST-0080: the study script runs the same engine ──
print("one engine")
scripts = Path(__file__).resolve().parents[3] / "scripts"
if (scripts / "trust_first_look.py").exists():
    sys.path.insert(0, str(scripts))
    import trust_first_look as FL  # noqa: E402
    check("TC-TRUST-0080", "scripts/trust_first_look.py is the app's engine, not a copy",
          FL.bridge is TC.bridge and FL.build_fills is TC.build_fills and FL.compute is TC.compute)
else:
    check("TC-TRUST-0080", "bundled copy: no scripts folder, the engine is in the app", hasattr(TC, "compute"))

# ── TC-TRUST-0141: ── ENTRY_ON_TIME_20270101 ── (TD-298) "Other strike" told apart, through the whole calculation ──
print("another strike")
from app.engine import pick_record as PR  # noqa: E402
OTHER = "NIFTY26D2226450CE"                                            # the backtest's short; the app sold IC1
f = TREE / "exports" / "trust_config.json"
c = json.loads(f.read_text())
c["sessions"].append({"day": DAY, "strategy_id": "IC_V2", "mode": "LIVE", "degraded": False, "config_hash": "h1"})
f.write_text(json.dumps(c))
r = sqlite3.connect(REC)
r.executemany("INSERT INTO backtest_candles_1m VALUES (?,?,?,?,?,?,?)",
              [(OTHER, ts(DAY, hm), o, max(o, cl), min(o, cl), cl, "2026-12-22") for hm, o, cl in (("09:17:00", 84.0, 84.9), ("09:18:00", 85.4, 86.0), ("15:14:00", 30.0, 30.0))])
r.commit()
r.close()
PR.root = lambda: TREE / "exports" / "picks"
PR.note("IC_V2", "LIVE", "ENTRY", "L1", "SELL", "CE", 85, IC1, [(OTHER, 85.6), (IC1, 50.0)], now=ts(DAY, "09:18:01"))


def one_short(sid, d1, d2, by_day):
    legs = [] if sid != "IC_V2" else [{"symbol": OTHER, "side": "SELL", "qty": 65, "entry_ts": ts(DAY, "09:18:00"), "exit_ts": ts(DAY, "15:14:00"),
                                       "entry": 84.9, "exit": 30.0, "reason": "EOD", "condition": "L1"}]
    return {"strategy_id": sid, "variants": 1, "took_s": 0.0, "notes": [], "legs": legs}


o = TJ.analyse(TREE, DAY, DAY, recorder=REC, replay=one_short)
views = (o["summary"].get("other_strike") or {}).get("IC_V2") or {}
v = views.get("ALL") or {}
check("TC-TRUST-0141", "the cap was 85: 84.90 on the backtest's candle, 85.60 in this machine's own pick record: the saved result says one tie, with the ₹ of the table's own line",
      (v.get("n"), v.get("ties"), v.get("blocked")) == (1, 1, 0) and set(views) == set(TC.VIEWS) and v["rs"] == v["ties_rs"] == round(sum(float(x["contract"]) for x in o["pairs"] if x["line"] == "contract"), 2), (v, o["notes"]))

shutil.rmtree(ROOT, ignore_errors=True)
print(f"\n{PASSES[0]} passed, {len(FAILS)} failed")
if FAILS:
    for f in FAILS:
        print("  FAILED:", f)
    sys.exit(1)
print("ALL PASSED")
