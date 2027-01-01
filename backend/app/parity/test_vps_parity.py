#!/usr/bin/env python3
# backend/app/parity/test_vps_parity.py
#
# ── VPS_PARITY_20261229 ── (TD-424) TC-PAR-0210…0244: Sphinx and Beacon in the parity report, on made-up markets (fixture_snx.py,
# fixture_bnf.py) through their real runners; and the daily report of another computer from a made-up copy of its files.
# Throw-away HOME; nothing is sent; no network.
#   cd backend && PYTHONPATH=$PWD python3 app/parity/test_vps_parity.py
import hashlib
import json
import os
import shutil
import sqlite3
import sys
import tempfile
from datetime import date, datetime, timedelta
from pathlib import Path

TMP = Path(tempfile.mkdtemp(prefix="vps_parity_test_"))
os.environ["HOME"] = os.environ["USERPROFILE"] = str(TMP / "home")
(TMP / "home").mkdir()
for _v in ("SCALP_APP_HOME", "DB_PATH", "SCALP_DATA_DIR", "SCALP_SUPERVISED"):
    os.environ.pop(_v, None)
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from app.parity import parity_core as PC                                 # noqa: E402
from app.backtest.bb3 import fixture_bnf as FB                           # noqa: E402
from app.backtest.bb3.backtest_bb3_runner import run_bb3_backtest        # noqa: E402
from app.backtest.snx import backtest_snx_runner as RUN                  # noqa: E402
from app.backtest.snx import fixture_snx as FX                           # noqa: E402
from app.backtest.snx import sphinx_data as SD                           # noqa: E402

FAILS, PASSES = [], [0]


def check(name, cond, detail=""):
    """cond: a value, or a function; one that breaks is a failure of this case only."""
    try:
        ok = bool(cond() if callable(cond) else cond)
    except Exception as e:
        ok, detail = False, f"{type(e).__name__}: {e}"
    if ok:
        PASSES[0] += 1
        print(f"  PASS  {name}")
    else:
        FAILS.append(name)
        print(f"  FAIL  {name}  [{str(detail)[:500]}]")


def safe(fn, *a, **k):
    try:
        return fn(*a, **k)
    except Exception as e:
        return {"broke": f"{type(e).__name__}: {e}", "trades": [], "rows": [], "summary": {}}


def raw(t, book="LIVE", **o):
    """A backtest trade as the app would have stored it."""
    return {"symbol": t.symbol, "short": False, "qty": t.qty, "entry_ts": t.entry_ts + 2, "exit_ts": t.exit_ts and t.exit_ts + 2,
            "entry": t.entry_price, "exit": t.exit_price, "reason": t.exit_reason, "book": book, "open": t.exit_ts is None, **o}


def ist(ts):
    return datetime.fromtimestamp(ts, PC.IST)


print("── names")
check("TC-PAR-0210 Sphinx and Beacon are strategies the parity report knows",
      PC.SUPPORTED.get("SNX_V1") == "Sphinx" and PC.SUPPORTED.get("BB_V3") == "Beacon", PC.SUPPORTED)
names = {"SENSEX26D3182300CE": 82300, "SENSEX26DEC82300CE": 82300, "BANKNIFTY26DEC62600CE": 62600, "SENSEX27O07100500PE": 100500,
         "SENSEX26DEC100000CE": 100000, "NIFTY26D2925300PE": 25300, "NIFTY26DEC25300CE": 25300}
check("TC-PAR-0211 the strike is read from weekly and monthly names of Sensex, BankNifty and NIFTY, also a six-digit one",
      {k: PC._strike(k) for k in names} == names, {k: PC._strike(k) for k in names})

print("── Sphinx, through its own runner")
BT = TMP / "bt"
M = FX.market(BT)
DB = M["db"]
SD.NIFTY_EARLY_DAYS, SD.RECORDER_FROM, SD.NOT_MONTHLY = M["early"], FX.REC_FROM, frozenset((FX.BAD_MONTHLY,))
DAYS = [d for d in FX.sessions() if d != FX.SHORT]
NEXT = dict(zip(DAYS, DAYS[1:]))
around = [(DAYS[0] - timedelta(days=n)).isoformat() for n in range(60, 0, -1)]
PC.session_calendar = lambda a, b: around + [d.isoformat() for d in DAYS] + [(DAYS[-1] + timedelta(days=3)).isoformat()]


def snx(a, b, db=DB, **k):
    return RUN.run_snx_backtest(db_path=db, strategy_id="SNX_V1", underlying="", date_from=a, date_to=b, **k)


full = snx(DAYS[0], DAYS[-1])["trades"]
nights = {ist(t.entry_ts).date(): t for t in full if t.leg in ("evening", "weekend")}
some = sorted(nights)[-4:]
none = [d for d in DAYS[25:-1] if d not in nights and any(ist(t.entry_ts).date() == d for t in full)][:2]
key = lambda t: (t.symbol, t.entry_ts, t.entry_price, t.qty, t.leg)      # noqa: E731
held = {d: safe(snx, d, d, held_into=NEXT[d]) for d in some + none}
opens = {d: [key(t) for t in r["trades"] if t.exit_ts is None] for d, r in held.items()}
check(f"TC-PAR-0212 an option Sphinx buys in the evening is there as open on that day already ({len(some)} evenings, and none on {len(none)} days without one)",
      len(some) >= 3 and none and all(opens[d] == [key(nights[d])] for d in some) and not any(opens[d] for d in none),
      {str(k): v for k, v in opens.items()})
one = held[some[-1]]
check("TC-PAR-0213 the open option is no money yet: not in the day's result, its number of trades or its charges",
      lambda: one["summary"]["total_trades"] == len(one["trades"]) - 1 and one["trades"][-1].exit_reason == "OPEN", one.get("summary") or one)

E = [d for d in some if DAYS.index(d) + 2 < len(DAYS)][-1]      # an evening with an option bought, sold the next session
CFG = {"trade_execution_mode": "LIVE", "lots": 1, "lot_size": 0, "weekend_on": True, "evening_on": True, "morning_on": True, "break_on": True}
prov = lambda d, sid, until=None: (dict(CFG), [])           # noqa: E731
snx(DAYS[0], DAYS[-1])                                      # fills sphinx_lines.db, as a backtest on the page does
LINES = BT / "sphinx_lines.db"
sha = lambda p: hashlib.sha256(Path(p).read_bytes()).hexdigest()         # noqa: E731
before = {p: sha(p) for p in BT.rglob("*.db")}


def app(d):
    """What an app doing the same as the backtest has stored."""
    return [raw(t) for t in full if t.qty and PC.day_start(d) - 5 * 86400 <= t.entry_ts < PC.day_start(d) + 86400]


# the same trades with the app's lots: the backtest's own numbers do not matter here, times and options do
r0 = safe(PC.run_day, "SNX_V1", E, "LIVE", main_path=DB, legs_raw=app(E), cfg_provider=prov)
r1 = safe(PC.run_day, "SNX_V1", NEXT[E], "LIVE", main_path=DB, legs_raw=app(NEXT[E]), cfg_provider=prov)
check("TC-PAR-0214 a day of Sphinx that went as the backtest has no difference, the option held overnight being open on both sides",
      lambda: r0["ok"] and r0["summary"]["verdict"] == "match" and any(x.get("open") and x["bt"] and x["app"] for x in r0["rows"]), r0)
check("TC-PAR-0215 on the next day the option bought the evening before is sold on both sides: carried in, not extra in the app",
      lambda: r1["ok"] and r1["summary"]["verdict"] == "match" and r1["replayed_from"] == E.isoformat()
      and any(x["status"] == "MATCHED" and x["bt"]["entry_day"] == E.isoformat() for x in r1["rows"]), r1)
# ── SNX_LOT25_20270101 ── (TD-437) the backtest page starts at 25 units a lot; the comparison keeps what the contract had, 20 on these days
was = {x: PC.to_runner_config("SNX_V1", {**CFG, "lot_size": x}, E)[0].get("lot_size") for x in (0, "", None, 25)}
bare = {k: v for k, v in CFG.items() if k != "lot_size"}
r3 = [safe(PC.run_day, "SNX_V1", E, "LIVE", main_path=DB, legs_raw=app(E), cfg_provider=lambda d, sid, until=None, c=c: (dict(c), [])) for c in (bare, CFG)]
check("TC-PAR-0245 the lot in the app's settings goes to the comparison as it is, and none means the contract's own: 1 lot is 20 units on both sides, not the 25 a new backtest starts with",
      lambda: was == {0: 0, "": 0, None: 0, 25: 25} and all(r["ok"] and r["summary"]["verdict"] == "match" and {x["bt"]["qty"] for x in r["rows"] if x["bt"]} == {20} for r in r3), (was, r3))
others = [t for t in full if ist(t.entry_ts).date() == E and t.leg not in ("evening", "weekend")]
r2 = safe(PC.run_day, "SNX_V1", E, "LIVE", main_path=DB, legs_raw=[], cfg_provider=prov)
check("TC-PAR-0216 trades only the backtest has, the one of the evening among them, are still shown as missed by the app",
      lambda: r2["ok"] and r2["summary"]["verdict"] == "trades differ" and nights[E].symbol in [x["bt"]["symbol"] for x in r2["rows"] if x["status"] == "MISSED" and x.get("open")], r2)
check("TC-PAR-0217 the price stores and Sphinx's memory of the option chains are the same bytes after the comparisons",
      {p: sha(p) for p in BT.rglob("*.db")} == before and LINES.is_file(), "a store was written")

BARE = TMP / "bare"
shutil.copytree(BT, BARE)
c = sqlite3.connect(BARE / "corpus" / "BANKNIFTY.db")
c.execute("DELETE FROM bt_c1m WHERE ts>=? AND ts<?", (PC.day_start(E), PC.day_start(E) + 86400))
c.commit()
c.close()
p0 = safe(PC.run_day, "SNX_V1", E, "LIVE", main_path=str(BARE / "backtest.db"), legs_raw=app(E), cfg_provider=prov)
check("TC-PAR-0218 a day whose BankNifty candles are not on this computer is \"cannot be compared yet\", with the reason, and shows no difference",
      lambda: p0["ok"] is False and p0["pending"] is True and "BankNifty candles of" in p0["error"] and "rows" not in p0 and "summary" not in p0, p0)
check("TC-PAR-0219 …and its line on the card says so, without the mark of a fault", lambda: PC.line_for({**p0}) == "Sphinx (live) — not compared yet",
      lambda: PC.line_for(p0))
back = DAYS[DAYS.index(E) + 2]
x0 = others[0] if others else full[-1]
move = PC.day_start(back) - PC.day_start(ist(x0.entry_ts).date())      # a trade of that day the backtest does not have
p1 = safe(PC.run_day, "SNX_V1", back, "LIVE", main_path=str(BARE / "backtest.db"),
          legs_raw=[{**raw(x0), "entry_ts": x0.entry_ts + move, "exit_ts": x0.exit_ts + move}], cfg_provider=prov)
check("TC-PAR-0220 a difference on a day whose earlier days have holes is not shown either: Sphinx reads each day against the 20 before it",
      lambda: p1.get("pending") is True and "20 before" in p1["error"] and p1["missing"].startswith(f"the BankNifty candles of {E.strftime('%d %b')} are"), p1)

print("── Beacon, through its own runner")
BDB = TMP / "bnf" / "corpus" / "BANKNIFTY.db"
BDB.parent.mkdir(parents=True)
_, BD = FB.market(str(BDB))
MAINB = str(TMP / "bnf" / "backtest.db")
from app.backtest.bb3.backtest_bb3_runner import DEFAULTS                # noqa: E402
bcfg = {**DEFAULTS, "weekend_gap_days": 1, "weekend_up": 0.0, "weekend_quiet": 99.0, "weekend_cap": 99999.0, "call_on": False, "put_on": False}     # a call before every night
bnf = lambda a, b, **k: run_bb3_backtest(db_path=MAINB, strategy_id="BB_V3", underlying="BANKNIFTY",   # noqa: E731
                                         date_from=a, date_to=b, config_override=bcfg, **k)
bfull = [t for t in bnf(BD[2], BD[-1])["trades"] if t.leg == "weekend"]
bn = {ist(t.entry_ts).date(): t for t in bfull}
bs = sorted(bn)[3:8]
bh = {d: [key(t) for t in safe(bnf, d, d, held_into=BD[BD.index(d) + 1])["trades"] if t.exit_ts is None] for d in bs}
check(f"TC-PAR-0221 a call Beacon buys before a weekend is there as open on that day already ({len(bs)} evenings)",
      len(bs) == 5 and all(bh[d] == [key(bn[d])] for d in bs), ({str(k): v for k, v in bh.items()}, [key(bn[d]) for d in bs]))

HB = bs[-1]
PC.session_calendar = lambda a, b: [(BD[0] - timedelta(days=n)).isoformat() for n in range(60, 0, -1)] + [x.isoformat() for x in BD]
bprov = lambda d, sid, until=None: ({**bcfg, "trade_execution_mode": "LIVE"}, [])      # noqa: E731
bapp = lambda d: [raw(t) for t in bfull if t.entry_ts < PC.day_start(d) + 86400]        # noqa: E731
b0, b1 = (safe(PC.run_day, "BB_V3", x, "LIVE", main_path=MAINB, legs_raw=bapp(x), cfg_provider=bprov) for x in (HB, BD[BD.index(HB) + 1]))
b2 = safe(PC.run_day, "BB_V3", BD[-1] + timedelta(days=1), "LIVE", main_path=MAINB, legs_raw=[], cfg_provider=bprov)
check("TC-PAR-0221 …the day it was bought and the day it was sold compare without a difference, and a day without BankNifty candles waits",
      lambda: b0["ok"] and any(x.get("open") and x["status"] == "MATCHED" for x in b0["rows"]) and b0["summary"]["verdict"] == "match"
      and b1["ok"] and b1["summary"]["verdict"] == "match" and b2["pending"] is True, (b0.get("summary") or b0, b1.get("summary") or b1, b2))

print("── the copy of another computer")
from app.api import closed_recent_routes as CR, trade_history_routes as TH   # noqa: E402
VP = None
try:
    from app.parity import vps_parity as VP                              # noqa: E402
    from app.parity import parity_card as CARD                           # noqa: E402
    from app.trust import trust_job as TJ, trust_mirror as TM            # noqa: E402
except Exception as e:
    print("  no vps_parity:", e)

D = date(2026, 12, 29)
Y, W = date(2026, 12, 28), date(2026, 12, 30)
T = lambda d, hm, ss=5: PC.day_start(d) + int(hm[:2]) * 3600 + int(hm[3:]) * 60 + ss      # noqa: E731
SAID, CARDS = [], []


def finish():
    print(f"\n{PASSES[0]} passed, {len(FAILS)} failed")
    shutil.rmtree(TMP, ignore_errors=True)
    sys.exit(1 if FAILS else 0)


if VP is None:
    for n, w in ((222, "the trades are read from the copy"), (223, "the day's settings of the copy are used"), (224, "the results are kept apart"),
                 (225, "one message a day"), (226, "waiting for candles"), (227, "the copy has not come"), (228, "the words of a difference"),
                 (229, "all the same is one line"), (230, "never on a VPS, admin only"), (231, "never breaks the evening job"),
                 (232, "a day left open is finished later"), (233, "the length of the message"), (234, "the page"), (235, "the picture"),
                 (236, "a result waiting for candles is worked out again"), (240, "a failed comparison is tried again"), (241, "a result that changed is told"),
                 (242, "the same minute is no difference"), (243, "the same failure is told once"), (244, "another strike, and another time out")):
        check(f"TC-PAR-0{n} {w}", False, "there is no daily report of another computer")
    finish()

PC.session_calendar = lambda a, b: [(D + timedelta(days=n)).isoformat() for n in range(-120, 60) if (D + timedelta(days=n)).weekday() < 5]
MID = "a1b2c3d4e5f60718"
HOLD = TM.root() / MID
TREE = HOLD / "tree" / ".scalp-app"
(TREE / "data").mkdir(parents=True)
(TREE / "exports").mkdir()
SCHEMA = """CREATE TABLE trades (trade_id TEXT, strategy_id TEXT, slot TEXT, symbol TEXT, token INT, entry_time INT, entry_price REAL, qty INT,
  buy_order_id TEXT, sl_price REAL, sl_order_id TEXT, tp_price REAL, tp_mode TEXT, state TEXT, exit_time INT, exit_price REAL, exit_order_id TEXT,
  exit_reason TEXT, created_at INT, trade_direction TEXT, group_id TEXT, trade_class TEXT, side TEXT, lots INT, lot_size INT, pnl_value REAL,
  total_charges REAL, net_pnl REAL);
CREATE TABLE paper_trades (paper_trade_id TEXT, strategy_name TEXT, trade_mode TEXT, symbol TEXT, trade_direction TEXT, qty INT, lots INT, entry_price REAL,
  exit_price REAL, exit_reason TEXT, entry_time INT, exit_time INT, state TEXT, pnl_value REAL, total_charges REAL, net_pnl REAL, trade_class TEXT);"""


def app_db(path, rows):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).unlink(missing_ok=True)
    c = sqlite3.connect(path)
    c.executescript(SCHEMA)
    c.executemany("INSERT INTO trades (trade_id, strategy_id, slot, symbol, entry_time, entry_price, qty, buy_order_id, state, exit_time, exit_price,"
                  " exit_reason, trade_direction, trade_class) VALUES (?,?,?,?,?,?,20,'x',?,?,?,?,'LONG','break')", rows)
    c.commit()
    c.close()


ROWS = [("a", "SNX_V1", "S1", "SENSEX26DEC82700PE", T(D, "12:16"), 701.8, "CLOSED", T(D, "15:11"), 758.65, "TIME"),
        ("b", "SNX_V1", "S2", "SENSEX26DEC82200PE", T(D, "15:15"), 300.0, "BUY_PLACED", None, None, None)]
app_db(TREE / "data" / "app.db", ROWS)
from app.db.sqlite import DB_PATH                                        # noqa: E402
app_db(DB_PATH, [("own", "SNX_V1", "S1", "SENSEX26DEC80000CE", T(D, "10:00"), 10.0, "CLOSED", T(D, "10:30"), 11.0, "TP")])
SES = lambda d, sid, h, mode="LIVE": {"day": d.isoformat(), "strategy_id": sid, "mode": mode, "config_hash": h, "captured_at": T(d, "09:14"), "degraded": 0}   # noqa: E731
(TREE / "exports" / "trust_config.json").write_text(json.dumps({"version": 1, "sessions": [
    SES(Y, "SNX_V1", "h1"), SES(D, "SNX_V1", "h2"), SES(D, "BB_V3", "h3"), SES(D, "VET_V1", "h4", "OFF")],
    "configs": {"h1": {**CFG, "lots": 1}, "h2": {**CFG, "lots": 2}, "h3": {"trade_execution_mode": "LIVE"}, "h4": {"trade_execution_mode": "OFF"}},
    "changes": [{"strategy_id": "SNX_V1", "ts": T(D, "11:30"), "mode": "LIVE", "config_hash": "h1"}]}))


def meta(at):
    (HOLD / "meta.json").write_text(json.dumps({"id": MID, "label": "Test VPS", "latest_at": at}))


meta(T(D, "16:30"))
shas = {p: sha(p) for p in TREE.rglob("*") if p.is_file()}
cp = VP.Copy(TREE)
legs = PC.app_legs("SNX_V1", D, raw=cp.legs["SNX_V1"])[0]
check("TC-PAR-0222 the trades come from the copy, a bought option not sold yet among them as open; this computer's own page still reads its own; the copy is not changed",
      [(x["symbol"], x["open"], x["book"]) for x in sorted(legs, key=lambda x: x["entry_ts"])] ==
      [("SENSEX26DEC82700PE", False, "LIVE"), ("SENSEX26DEC82200PE", True, "LIVE")] and str(CR._db_path()) == str(DB_PATH) and TH.READ_DB.get() is None
      and [x["symbol"] for x in CR._legs("SNX_V1", [])] == ["SENSEX26DEC80000CE"] and {p: sha(p) for p in TREE.rglob("*") if p.is_file()} == shas, legs)
s_d, s_y, s_w = cp.settings(D, "SNX_V1"), cp.settings(Y, "SNX_V1"), cp.settings(W, "SNX_V1")
check("TC-PAR-0223 each day is replayed with the settings the other computer had that morning; settings saved during the session and a day without a record are said",
      s_d[0]["lots"] == 2 and any("saved after the open" in n for n in s_d[1]) and s_y == ({**CFG, "lots": 1}, []) and s_w[0]["lots"] == 2 and "no settings were recorded" in s_w[1][0]
      and cp.books(D, "SNX_V1") == ["LIVE"] and cp.books(D, "BB_V3") == ["LIVE"] and cp.books(D, "VET_V1") == [], (s_d, s_y, s_w))


def leg(sym, side, d, a, b=None, px=100.0, out=110.0, reason="TIME"):
    e = T(d, a, 0)
    return {"side": side, "symbol": sym, "type": sym[-2:], "strike": PC._strike(sym), "qty": 20, "entry_ts": e, "entry": px, "entry_hhmm": a, "entry_day": d.isoformat(),
            "exit_ts": T(d, b, 0) if b else None, "exit": out if b else None, "exit_hhmm": b, "reason": reason if b else None, "synthetic": False, "book": "LIVE", "open": b is None}


def result(sid, d, rows, fp=None):
    return {"ok": True, "strategy_id": sid, "name": PC.SUPPORTED[sid], "day": d.isoformat(), "book": "LIVE", "rows": rows, "summary": PC.summarise(rows), "notes": [], "app_fp": fp}


BTL, VPL = leg("SENSEX26DEC82500PE", "BUY", D, "13:03", "15:11"), leg("SENSEX26DEC82700PE", "BUY", D, "12:16", "15:11")
MODE = {"SNX_V1": "differ", "BB_V3": "same"}
RUNS = []


def fake_run(sid, d, book="PAPER", main_path=None, legs_raw=None, cfg_provider=None, picks_root=None):
    RUNS.append((sid, d.isoformat(), book, cfg_provider(d, sid)[0].get("lots"), picks_root))
    fp, how = cp.fingerprint(d, sid, book), MODE[sid]
    if how == "boom":
        raise RuntimeError("x")
    if how == "wait":
        return PC._not_yet(sid, d, book, PC._no_candles(["BankNifty"], [d.isoformat()]), [], fp)
    return result(sid, d, PC.match([dict(BTL)], [dict(VPL if how == "differ" else BTL)]), fp)


real_run = PC.run_day
PC.run_day = fake_run
PC.store({**result("SNX_V1", D, []), "book": "LIVE"}, "daily")            # this computer's own result of the same strategy and day
res, new = VP.day_run({"id": MID, "label": "Test VPS"}, cp, D)
own = PC.history(5)
theirs = VP.history(MID, 5)
check("TC-PAR-0224 the results of the other computer are kept apart: neither changes the other's for the same strategy and day",
      len(own) == 1 and [x["strategy_id"] for x in own[0]["results"]] == ["SNX_V1"] and own[0]["results"][0]["verdict"] == "no trades on either side"
      and {(x["strategy_id"], x["verdict"]) for x in theirs[0]["results"]} == {("SNX_V1", "trades differ"), ("BB_V3", "match")}
      and RUNS[0][3] == 2 and str(RUNS[0][4]).endswith("exports/picks") and VP.machines() == [{"id": MID, "label": "Test VPS"}], (own, theirs, RUNS))
again = VP.day_run({"id": MID, "label": "Test VPS"}, cp, D)
check("TC-PAR-0224 a result that stands is not worked out a second time", len(again[0]) == 2 and not again[1] and len(RUNS) == 2, RUNS)


def wipe():
    c = VP._conn()
    c.execute("DELETE FROM parity_machine_results")
    c.execute("DELETE FROM parity_machine_sent")
    if c.execute("SELECT 1 FROM sqlite_master WHERE name='parity_machine_told'").fetchone():
        c.execute("DELETE FROM parity_machine_told")
    c.commit()
    c.close()
    SAID.clear(), CARDS.clear(), RUNS.clear()


TJ.is_admin = lambda: True
SENDER = [True]
TJ._sends = lambda: SENDER[0]
VP._send_text = lambda text: SAID.append(text) or True
CARD.send_card = lambda d, lines, machine=None, caption=None: CARDS.append((d, machine["label"], caption)) or True
wipe()
MODE.update(SNX_V1="differ", BB_V3="same")
a = [VP.evening(now=T(D, x))["state"] for x in ("17:10", "18:10", "20:10", "22:10")]
check("TC-PAR-0225 one message in the evening: the first run sends it, the later runs send nothing", a == ["sent", "done", "done", "done"] and len(CARDS) == 1 and not SAID
      and CARDS[0][:2] == (D, "Test VPS"), (a, CARDS))
words = CARDS[0][2] if CARDS else ""
check("TC-PAR-0228 a difference is told side by side in plain words, with the name of the other computer on top",
      "Test VPS against the backtest · 29 Dec" in words and "Sphinx: backtest bought 82500 PE 13:03, VPS bought 82700 PE 12:16." in words
      and "Same as the backtest: Beacon." in words and MID not in words, words)

keep, called = (TJ.run, VP.evening), []
TJ.run, VP.evening = lambda now=None: called.append("pull") or {"state": "ok"}, lambda now=None, **k: called.append("parity") or 1 / 0
from app.recorder import rec_db as RD                                    # noqa: E402
RD.connect().close()
out = TJ.evening_job(now=T(D, "17:10"))
TJ.run, VP.evening = keep
check("TC-PAR-0225 the evening job of the backtest check makes it, after the copy has come, and is not hurt by a fault in it",
      out == {"state": "ok"} and called == ["pull", "parity"], (out, called))

wipe()
SENDER[0] = False
a = [VP.evening(now=T(D, x))["state"] for x in ("17:10", "22:10")]
kept = VP.history(MID, 5)
meta(T(Y, "16:30"))
wipe()
a.append(VP.evening(now=T(D, "22:10"))["state"])
meta(T(D, "16:30"))
SENDER[0] = True
check("TC-PAR-0239 a Mac that is not the one that sends the evening reports works the day out for its own page and sends nothing",
      a == ["kept", "kept", "waiting"] and len(kept[0]["results"]) == 2 and not CARDS and not SAID, (a, kept, CARDS, SAID))

wipe()
MODE.update(SNX_V1="wait", BB_V3="same")
a = [VP.evening(now=T(D, x))["state"] for x in ("17:10", "18:10", "20:10")]
quiet = len(CARDS)
z = VP.evening(now=T(D, "22:10"))["state"]
check("TC-PAR-0226 while candles are missing the message waits for the later runs; the last run sends it and says what cannot be compared yet and why",
      a == ["waiting"] * 3 and quiet == 0 and z == "sent" and len(CARDS) == 1 and "Cannot be compared yet: Sphinx, because the BankNifty candles of 29 Dec are not on this computer." in CARDS[0][2]
      and "Sphinx: backtest" not in CARDS[0][2], (a, z, CARDS))
MODE.update(SNX_V1="differ")
meta(T(W, "16:30"))
z = VP.evening(now=T(W, "17:10"))["state"]
check("TC-PAR-0232 on the next evening the day that waited is compared, and told once under \"Earlier days\"",
      z == "sent" and "Earlier days:\n29 Dec · Sphinx ✗" in CARDS[-1][2] and "Beacon ✓" not in CARDS[-1][2].split("Earlier days:")[1] and VP.evening(now=T(W, "18:10"))["state"] == "done" and len(CARDS) == 2, CARDS[-1:])

wipe()
meta(T(Y, "16:30"))
a = [VP.evening(now=T(D, x))["state"] for x in ("17:10", "18:10", "20:10", "22:10", "22:20")]
check("TC-PAR-0227 when the day's copy has not come by the last run the message says that, once, and nothing is compared",
      a == ["waiting"] * 3 + ["sent", "done"] and len(SAID) == 1 and "has not come" in SAID[0] and not CARDS and not RUNS, (a, SAID))
meta(T(D, "12:00"))
wipe()
check("TC-PAR-0227 a copy made during the session is not taken for the whole day", VP.evening(now=T(D, "17:10"))["state"] == "waiting" and not RUNS)
meta(T(D, "16:30"))

MODE.update(SNX_V1="same", BB_V3="same")
text = VP.message("Test VPS", D, VP.day_run({"id": MID, "label": "Test VPS"}, cp, D)[0])
check("TC-PAR-0229 when every trade is the same, one line says so", text.split("\n")[1:] == ["Every trade is the same as in the backtest: Sphinx, Beacon."], text)
N = PC.match([leg("SENSEX26DEC82500PE", "BUY", D, "13:03", "15:11")], [leg("SENSEX26DEC82500PE", "BUY", D, "13:03")])
N = [{**N[0], "open_side": "app"}]                          # as run_day marks it (pair_across_open)
S = [{"status": "MISSED", "bt": leg("NIFTY26DEC25300CE", "SELL", D, "09:16", "15:15"), "app": None}]
w = [VP.differences({"day": D.isoformat(), "rows": x}) for x in (N, S)]
check("TC-PAR-0228 an option one side still holds, and a sold one the VPS did not trade, are in plain words too",
      any("82500 PE: backtest sold it 15:11, VPS still holds it" in x for x in w[0]) and w[1] == ["backtest sold 25300 CE 09:16, VPS did not"], w)

many = [{"status": "EXTRA", "bt": None, "app": leg("NIFTY26DEC25300CE", "SELL", D, f"{10 + i // 6}:{i % 6}5", "15:15"), "app_pnl": 0, "bt_pnl": 0} for i in range(30)]
long_ = [result("IC_V4", D, many), result("TSG_V2", D, many), PC._not_yet("SNX_V1", D, "LIVE", "a <b> & c", [], "")]
t = VP.message("Test VPS", D, long_)
check("TC-PAR-0233 a long message is cut to what Telegram takes under a picture: every strategy keeps its line and the number left out is said, no sign Telegram trips over",
      len(t) <= 960 and "Icefield: " in t and "Tigris 2: " in t and "and 2" in t and "Cannot be compared yet: Sphinx" in t and not set("<>&") & set(t), t)

wipe()
os.environ["SCALP_SUPERVISED"] = "systemd"
v = VP.evening(now=T(D, "17:10"))["state"]
os.environ.pop("SCALP_SUPERVISED")
TJ.is_admin = lambda: False
v2 = VP.evening(now=T(D, "17:10"))["state"]
TJ.is_admin = lambda: True
HOLD.rename(HOLD.with_name("away"))
aside = TM.root().parent / "aside"
(TM.root() / "away").rename(aside)
v3 = VP.evening(now=T(D, "22:10"))["state"]
aside.rename(HOLD)
check("TC-PAR-0230 nothing on a VPS, nothing without the admin licence, and not a word on a computer that holds no copy",
      (v, v2, v3) == ("off", "off", "none") and not RUNS and not SAID and not CARDS, (v, v2, v3))
MODE.update(SNX_V1="boom", BB_V3="same")
v = VP.evening(now=T(D, "22:10"))
CARD.send_card = lambda *a, **k: 1 / 0
wipe()
v4 = VP.evening(now=T(D, "22:10"))
real_read, VP.Copy = VP.Copy, lambda *a, **k: 1 / 0
wipe()
v5 = VP.evening(now=T(D, "17:10"))
VP.Copy = real_read
check("TC-PAR-0231 a fault in one strategy is told in one line, a picture that fails goes as text, and nothing ever breaks the evening job",
      v["state"] == "sent" and v4["state"] == "sent" and v5["state"] == "failed", (v, v4, v5))
VP._send_text = lambda text: False
wipe()
MODE.update(SNX_V1="differ")
v6 = [VP.evening(now=T(D, x))["state"] for x in ("17:10", "18:10")]
check("TC-PAR-0231 a message that did not get out is tried again at the next run", v6 == ["failed", "failed"], v6)

VP._send_text = lambda text: SAID.append(text) or True
CARD.send_card = lambda d, lines, machine=None, caption=None: CARDS.append((d, machine["label"], caption)) or True
Z = date(2026, 12, 31)


def eve(d, hm):
    meta(T(d, "16:30"))
    return VP.evening(now=T(d, hm))["state"]


def told():
    return [(d.strftime("%d %b"), x.split("Earlier days:\n")[1].split("\n") if "Earlier days:" in x else []) for d, _, x in CARDS]


wipe()
MODE.update(SNX_V1="boom", BB_V3="same")
a = [eve(D, "17:10")]
quiet = len(CARDS)
MODE.update(SNX_V1="differ")
a += [eve(D, x) for x in ("18:10", "20:10")]
check("TC-PAR-0240 a comparison that failed is tried once more before the message goes, and the message has the result of the second try",
      a == ["waiting", "sent", "done"] and quiet == 0 and len(CARDS) == 1 and "Sphinx: backtest bought 82500 PE 13:03" in CARDS[0][2]
      and "could not be compared" not in CARDS[0][2], (a, CARDS))

wipe()
MODE.update(SNX_V1="boom")
a = [eve(D, x) for x in ("17:10", "18:10")]
MODE.update(SNX_V1="differ")
a += [eve(D, "20:10"), eve(W, "17:10"), eve(Z, "17:10")]
check("TC-PAR-0241 a result that came right after the day's message is told on the next evening, once",
      a == ["waiting", "sent", "done", "sent", "sent"] and "Sphinx could not be compared" in CARDS[0][2]
      and [len(e) for _, e in told()] == [0, 1, 0] and told()[1][1][0].startswith("29 Dec · Sphinx ✗"), (a, told()))

wipe()
MODE.update(SNX_V1="wait")
a = [eve(D, "22:10")]
MODE.update(SNX_V1="differ")
VP.run_one(MID, "SNX_V1", D, "LIVE")
a += [eve(W, "17:10")]
check("TC-PAR-0241 …also when it was worked out by hand on the page in between", a == ["sent", "sent"] and [x[:18] for x in told()[1][1]] == ["29 Dec · Sphinx ✗ "], (a, told()))
VP.store(MID, "Test VPS", result("SNX_V1", W, [], cp.fingerprint(W, "SNX_V1", "LIVE")), "manual")
real_limit, VP.message = VP.message, lambda *a, **k: real_limit(*a, **{**k, "limit": 165})
a = eve(Z, "17:10")
VP.message = real_limit
cut = CARDS[-1][2]
n = eve(date(2027, 1, 1), "17:10")
check("TC-PAR-0241 …and a line that had no room in the message comes on the next evening", (a, n) == ("sent", "sent") and "30 Dec" not in cut and "Earlier days" not in cut
      and told()[-1][1] == ["30 Dec · Sphinx — no trades"], (a, n, cut, told()[-1]))

wipe()
MODE.update(SNX_V1="boom", BB_V3="same")
a, n = [], []
for x in (Y, D, W, Z, date(2027, 1, 1), date(2027, 1, 4)):
    a += [eve(x, h) for h in ("17:10", "18:10", "20:10", "22:10")]
    n.append(sum(1 for z in RUNS if z[0] == "SNX_V1" and z[1] == "2026-12-28"))
check("TC-PAR-0243 a strategy that fails the same way every day is told once for each day and not again under \"Earlier days\"",
      a == ["waiting", "sent", "done", "done"] * 6 and [e for _, e in told()] == [[]] * 6 and all("Sphinx could not be compared" in x[2] for x in CARDS), (a, told()))
check("TC-PAR-0243 …and after its own evening and one more try that day is left alone; by hand it is still worked out", n == [4, 5, 5, 5, 5, 5]
      and VP.run_one(MID, "SNX_V1", Y, "LIVE")["ok"] is False and len(RUNS) and RUNS[-1][1] == "2026-12-28", n)

sec = lambda l, a=0, b=0: {**l, "entry_ts": l["entry_ts"] + a, "exit_ts": l["exit_ts"] + b}      # noqa: E731
P1 = leg("NIFTY26DEC25200PE", "BUY", D, "10:25", "10:40")
s59, s60, m59 = (PC.match([dict(P1)], [sec(P1, x, y)]) for x, y in ((59, 58), (60, 0), (0, -59)))
w = [VP.differences({"day": D.isoformat(), "rows": x}) for x in (s59, s60, m59)]
check("TC-PAR-0242 the same option in the same minute on both sides is no difference, 59 seconds apart either; one minute is",
      PC.summarise(s59)["verdict"] == "match" and w[0] == [] and w[1] == ["backtest bought 25200 PE 10:25, VPS bought 25200 PE 10:26"]
      and PC.summarise(s60)["verdict"] == "same trades, timing differs" and m59[0]["exit_delta_min"] == -0.9 and s60[0]["entry_delta_min"] == 1.0, (s59, w))

K1, K2 = leg("NIFTY26DEC25400PE", "SELL", D, "09:16", "12:27"), leg("NIFTY26DEC25450PE", "SELL", D, "09:16", "12:16")
w = [VP.differences({"day": D.isoformat(), "rows": PC.match([dict(K1)], [x])}) for x in (K2, sec(K2, 0, 11 * 60 + 30))]
check("TC-PAR-0244 with another strike the time out is told too when it was not the same minute, and not when it was",
      w == [["backtest sold 25400 PE 09:16, VPS sold 25450 PE 09:16", "25400 PE / 25450 PE: backtest bought it back 12:27, VPS 12:16"],
            ["backtest sold 25400 PE 09:16, VPS sold 25450 PE 09:16"]], w)
w = []                                                                    # ── ENTRY_ON_TIME_20270101 ── (DEF-445)
for tie in ("yes", "likely", "blocked", "no", None):
    x = PC.match([dict(K1)], [sec(K2, 0, 11 * 60 + 30)])
    x[0]["cap_tie"] = {"tie": tie}
    w += VP.differences({"day": D.isoformat(), "rows": x})
base = "backtest sold 25400 PE 09:16, VPS sold 25450 PE 09:16"
check("TC-PAR-0246 another strike says why when that is known: the price was on either side of the limit, or the backtest's strike was not free",
      w == [f"{base} (one price was within the limit, the other over it)"] * 2 + [f"{base} (the backtest's strike was not free on its account)", base, base], w)
MODE.update(SNX_V1="differ", BB_V3="same")
meta(T(D, "16:30"))

import app.parity.parity_routes as R                                     # noqa: E402
wipe()
MODE.update(SNX_V1="differ")
r = R.run(R.RunReq(day=D.isoformat(), strategy_id="SNX_V1", book="LIVE", machine=MID))
h, mine = R.history(10, MID), R.history(10)
check("TC-PAR-0234 on the page: the other computer's days, one comparison on request, its result opened again; without a choice this computer's own, as before",
      r["ok"] and h["days"][0]["results"][0]["name"] == "Sphinx" and h["machines"] == mine["machines"] == [{"id": MID, "label": "Test VPS"}]
      and R.result(D.isoformat(), "SNX_V1", "LIVE", MID)["summary"]["verdict"] == "trades differ" and mine["days"][0]["results"][0]["verdict"] == "no trades on either side"
      and R.days(20, MID)["days"][0]["day"] == D.isoformat() and "error" in R.run(R.RunReq(day=W.isoformat(), strategy_id="SNX_V1", book="LIVE", machine=MID))
      and R.run(R.RunReq(day=D.isoformat(), strategy_id="SNX_V1", book="LIVE", machine="nope"))["ok"] is False, (r.get("error"), h))
VP.store(MID, "Test VPS", {**PC._not_yet("BB_V3", D, "LIVE", "x", [], "")}, "daily")
data = CARD.card_data(D, machine={"id": MID, "label": "Test VPS"})
png = CARD.build_parity_card_png(D, machine={"id": MID, "label": "Test VPS"})
check("TC-PAR-0235 the picture has the other computer's name and its strategies only; one that waits for candles is on it and not in the sums",
      data["machine"] == "Test VPS" and [x["name"] for x in data["today"]] == ["Beacon", "Sphinx"] or [x["name"] for x in data["today"]] == ["Sphinx", "Beacon"]
      and [x["name"] for x in data["hist"]] == ["Sphinx"] and (png or b"")[:4] == b"\x89PNG", data)

VP.store(MID, "Test VPS", result("BB_V3", D, []), "daily")
quiet = CARD.card_data(D, machine={"id": MID, "label": "Test VPS"})["hist"]
check("TC-PAR-0235 a day without a trade on either side is not counted as a difference on it", [(x["matched"], x["days"]) for x in quiet if x["name"] == "Beacon"] == [(1, 1)], quiet)

print("── this computer's own report")
import app.api.fleet_today_routes as F                                   # noqa: E402
F._legs_for = lambda sid, warns: []
c = PC._res_conn()
c.execute("DELETE FROM parity_results")
c.commit()
c.close()
PC.store(PC._not_yet("BB_V3", D, "PAPER", "x", [], PC.leg_fp([])), "daily")
PC._earlier_days = lambda d, *a, **k: []
state = {"gone": ["BankNifty"]}
PC.candles_missing = lambda *a, **k: state["gone"]
PC.run_day = lambda sid, d, book="PAPER", **k: {**result(sid, d, []), "book": book}
x0 = PC.recheck(D)
state["gone"] = []
x1, x2 = PC.recheck(D), PC.recheck(D)
check("TC-PAR-0236 a result of this computer that waited for candles is worked out when they are here, once, and not before",
      x0 == [] and len(x1) == 1 and "its candles came later" in x1[0] and x2 == [], (x0, x1, x2))
finish()
