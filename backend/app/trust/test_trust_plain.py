#!/usr/bin/env python3
# backend/app/trust/test_trust_plain.py — ── SLIP_REPORT_20261229 ── (TD-407) TC-TRUST-0120…0127
#
# Beacon's and Sphinx's LIVE orders in the slippage report (their rows, their market prices, the price of the backtest),
# the words of the report, and its way to the Telegram channel. Throw-away HOME, no network, no real chat.
#
#   python3 backend/app/trust/test_trust_plain.py
import json
import os
import re
import sqlite3
import sys
import tempfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(tempfile.mkdtemp(prefix="trust_plain_test_"))
os.environ["HOME"] = os.environ["USERPROFILE"] = str(ROOT / "home")
(ROOT / "home").mkdir()
for _v in ("SCALP_APP_HOME", "DB_PATH", "SCALP_DATA_DIR", "SCALP_SUPERVISED"):
    os.environ.pop(_v, None)
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from app.trust import trust_core as TC, trust_job as TJ, trust_live as TL, trust_prices as TP, trust_words as TW  # noqa: E402

IST = timezone(timedelta(hours=5, minutes=30))
FAILS = []


def check(tc, name, cond, detail=""):
    print(f"  {'ok  ' if cond else 'FAIL'} {tc} {name}" + ("" if cond else f"  -> {str(detail)[:700]}"))
    if not cond:
        FAILS.append(tc)


def ts(day, hms):
    return int(datetime.fromisoformat(f"{day} {hms}").replace(tzinfo=IST).timestamp())


D, D2 = "2026-12-29", "2026-12-30"
S1, S2, B1 = "SENSEX26DEC85000CE", "SENSEX26DEC85200PE", "BANKNIFTY26DEC59000CE"
TREE = ROOT / "tree"
(TREE / "data").mkdir(parents=True)
RAW = TREE / "slippage" / "raw"
RAW.mkdir(parents=True)
c = sqlite3.connect(TREE / "data" / "app.db")
c.execute("CREATE TABLE paper_trades (paper_trade_id TEXT, strategy_name TEXT, trade_mode TEXT, symbol TEXT, token INT, side TEXT, entry_time INT, entry_price REAL,"
          " candle_ts INT, qty INT, exit_time INT, exit_price REAL, exit_reason TEXT, state TEXT, trade_direction TEXT, group_id TEXT, trade_class TEXT)")
row = lambda i, sid, mode, sym, leg, e, epx, sig, q, x=None, xpx=None, why=None: (  # noqa: E731
    i, sid, mode, sym, 7, sym[-2:], e, epx, sig, q, x, xpx, why, "CLOSED" if x else "OPEN", "LONG", "G", leg)
c.executemany("INSERT INTO paper_trades VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", [
    row("a", "SNX_V1", "LIVE", S1, "morning", ts(D, "10:02:30"), 101.0, ts(D, "10:00:00"), 20, ts(D, "15:02:20"), 120.0, "TIME"),
    row("b", "SNX_V1", "LIVE", S2, "evening", ts(D, "15:15:04"), 50.0, ts(D, "15:14:00"), 20, ts(D2, "09:16:05"), 60.0, "NEXT_MORNING"),
    row("c", "SNX_V1", "LIVE", S1, "break", ts(D, "11:00:04"), 90.0, ts(D, "10:59:00"), 20, ts(D, "11:20:00"), 70.0, "SL"),
    row("d", "BB_V3", "LIVE", B1, "call", ts(D, "10:31:03"), 400.0, ts(D, "10:29:00"), 30, ts(D, "11:10:03"), 420.0, "XOVER"),
    row("SHD:x", "SNX_V1", "LIVE", S1, "morning", ts(D, "10:02:30"), 1.0, ts(D, "10:00:00"), 20, ts(D, "15:02:20"), 1.0, "TIME"),
    row("p", "SNX_V1", "PAPER", S1, "morning", ts(D, "12:00:00"), 1.0, ts(D, "11:59:00"), 20, ts(D, "12:20:00"), 1.0, "TIME"),
    row("o", "SNX_V1", "LIVE", S1, "evening", ts(D2, "15:15:04"), 1.0, ts(D2, "15:14:00"), 20)])
c.commit()
c.close()

print("their LIVE trades")
legs, notes = TL.read_legs(TREE / "data" / "app.db", d_from=D)
by = {x["src_row"] if "src_row" in x else x["src"]: x for x in legs}
snx = [x for x in legs if x["strategy"] == "SNX_V1"]
check("TC-TRUST-0120", "only closed LIVE rows of the two are read: no paper row, no paper twin, the open one is named",
      len(legs) == 4 and len(snx) == 3 and any("SNX_V1" in n and "open" in n for n in notes), (len(legs), notes))
m = next(x for x in snx if x["leg"] == "morning")
e = next(x for x in snx if x["leg"] == "evening")
check("TC-TRUST-0120", "the minutes the backtest uses: the one after the signal, and Sphinx's own fixed sale, also overnight",
      m["entry_rule_dt"].strftime("%H:%M") == "10:01" and m["exit_rule_dt"].strftime("%H:%M") == "15:01"
      and e["exit_rule_dt"].strftime("%d %H:%M") == "30 09:16", (m, e))

print("their market prices")
calls = []


def fake_candles(kite, token, lo, hi):
    calls.append(token)
    return [] if token == 3 else [{"ts": ts(D, "10:01:00"), "open": 99.0, "high": 103.0, "low": 98.0, "close": 100.0}]


import app.marketdata.kite_minutes as KM  # noqa: E402
KM.minute_candles = fake_candles
day_book = [{"tradingsymbol": S1, "instrument_token": 1}, {"tradingsymbol": S1, "instrument_token": 1},
            {"tradingsymbol": "NIFTY26D2926000PE", "instrument_token": 2}, {"tradingsymbol": B1, "instrument_token": 3}]
r1 = TP.save_prices(RAW, None, day_book, ts(D, "15:36:00"), sleep=lambda s: None)
r2 = TP.save_prices(RAW, None, day_book, ts(D, "15:41:00"), sleep=lambda s: None)
check("TC-TRUST-0121", "the LIVE machine keeps the day's candles of each BankNifty and Sensex option once; what did not come is asked for again; NIFTY is not asked for",
      r1 == {"contracts": 1, "missing": 1} and r2 == {"contracts": 1, "missing": 1} and calls == [3, 1, 3], (r1, r2, calls))
check("TC-TRUST-0121", "a day without them writes no file", TP.save_prices(ROOT, None, day_book[2:3], 0) == {"contracts": 0, "missing": 0} and not list(ROOT.glob("prices-*")))


def bars(day, **px):
    return [[ts(day, f"{k[1:3]}:{k[3:]}:00"), v, v, v, v] for k, v in px.items()]


(RAW / f"prices-{D}.json").write_text(json.dumps({"contracts": {
    S1: bars(D, t1001=100.0, t1002=105.0, t1501=121.0, t1502=119.0, t1059=88.0), S2: bars(D, t1517=49.0)}}))
asked = []


def stub_replay(ix, sid, its, want):
    asked.append((ix, sid, want))
    if ix == "BANKNIFTY":
        raise RuntimeError("no file")
    return {S2: {D2: {ts(D2, "09:16:00"): (61.0, 61.0, 61.0, 61.0)}}}


notes = []
prices = TP.gather(RAW, legs, notes, replay=stub_replay)
check("TC-TRUST-0122", "the LIVE machine's own file first, this computer only for what is not in it; the next morning too",
      ("SENSEX", "SNX_V1", [(S2, D2)]) in asked and prices[S1][D][ts(D, "10:01:00")][3] == 100.0 and D2 in prices[S2], asked)
check("TC-TRUST-0122", "a price that is nowhere is named, never filled in", B1 not in prices and any(B1 in n and "not compared" in n for n in notes), notes)

print("the price of the backtest")
REC = ROOT / "rec.db"
c = sqlite3.connect(REC)
c.execute("CREATE TABLE backtest_candles_1m (tradingsymbol TEXT, ts INT, open REAL, high REAL, low REAL, close REAL, expiry TEXT)")
c.commit()
c.close()
out = TC.compute(legs, [], {}, [], {}, str(REC), {}, prices=prices)
f = {(x["symbol"], x["strategy"], x.get("which") or x.get("side_of") or x.get("end")): x for x in out["fills"]}
F = [x for x in out["fills"]]
g = {(legs[x["leg_i"]]["leg"] if "leg_i" in x else x.get("leg"), x.get("which") or x.get("end") or x.get("side")): x for x in F}
en = next(x for x in F if x["symbol"] == S1 and x.get("leg") == "morning" and x["side"] == "BUY")
ex = next(x for x in F if x["symbol"] == S1 and x.get("leg") == "morning" and x["side"] == "SELL")
check("TC-TRUST-0123", "a late order is measured against the backtest's minute, so being late counts: ₹1 worse at the buy, ₹1 worse at the sale",
      round(en["c"], 2) == 1.0 and round(ex["c"], 2) == 1.0, (en, ex))
ev = [x for x in F if x["symbol"] == S2]
check("TC-TRUST-0123", "a minute without a trade: the next one that has one (as in the backtest), never an older price",
      [round(x["c"], 2) for x in sorted(ev, key=lambda x: x["side"])] == [1.0, 1.0], ev)
sl = next(x for x in F if x.get("leg") == "break" and x["side"] == "SELL")
bb = [x for x in F if x["symbol"] == B1]
check("TC-TRUST-0123", "a stop is not compared, and an order without a market price counts nowhere",
      sl["cls"] == "TRIGGER" and all(x["c"] is None and "NO_REF" in x["flags"] for x in bb), (sl, bb))
# ── LIVE_FILL_20261229 ── the backtest of the two buys and sells on time at the open of the minute
apart = {s: {d: {t: (o, 9000.0, 1.0, 5000.0) for t, (o, _h, _l, _c) in m.items()} for d, m in v.items()} for s, v in prices.items()}
F2 = TC.compute(legs, [], {}, [], {}, str(REC), {}, prices=apart)["fills"]
check("TC-TRUST-0129", "the backtest's price is the open of its minute: a high, low or close far away changes no comparison",
      len(F2) == len(F) and [x["c"] for x in F2] == [x["c"] for x in F] and sum(x["c"] is not None for x in F) >= 4, [(x["c"], y["c"]) for x, y in zip(F, F2)])
# ── SNX_LOT25_20270101 ── the contract of 7 Jan 2027 is bought from 1 Jan on; before it Sphinx bought contracts of 20 units a lot
bought = lambda d, q: {**m, "entry_dt": datetime.fromtimestamp(ts(d, "10:02:30"), m["entry_dt"].tzinfo), "qty": q}          # noqa: E731
later = TC.lots_by_day([bought("2026-12-31", 100), bought("2027-01-01", 100), bought("2027-01-04", 25)])
check("TC-TRUST-0123", "one lot is 30 units for Beacon and 25 for Sphinx, 20 in its trades up to 31 December 2026",
      TC.lots_by_day(legs)[("SNX_V1", D)] == 1 and TC.lots_by_day(legs)[("BB_V3", D)] == 1 and TC.lot_units("VET_V1") == 65
      and list(later.values()) == [5, 4, 1] and [TC.lot_units("SNX_V1", d) for d in (None, date(2026, 12, 31), date(2027, 1, 1))] == [25, 20, 25]
      and [TC.lot_units(s, date(2026, 12, 1)) for s in ("BB_V3", "VET_V1")] == [30, 65], later)

print("the words")
view = lambda v, n, k, lo, hi, read="x": {"CLEAN": {"S": {"value": v, "n": n, "sessions": k, "lo": lo, "hi": hi, "read": read}}}  # noqa: E731
summ = {"window": {"from": "2026-12-16", "to": D}, "live_now": ["BB_V3", "SNX_V1", "VET_V1"], "checks": {"SNX_V1": {"no_ref": 2}},
        "S": {"VET_V1": view(0.2, 40, 12, 0.1, 0.3), "IC_V4": view(0.9, 40, 12, 0.7, 1.1), "TMA_V2": view(0.4, 40, 12, 0.1, 0.9),
              "SNX_V1": view(1.2, 8, 3, None, None, "early: n 8/30, sessions 3/10")},
        "G": {"VET_V1": {"CLEAN": {"sessions": 12, "G_per_lot_session": 764.2}}, "IC_V4": {"CLEAN": {"sessions": 12, "G_per_lot_session": -354.6}}}}
t = TW.evening(summ, TJ._codename)
print("\n".join("      " + x for x in t.split("\n")))
check("TC-TRUST-0124", "good, bad, not clear and too early are said in words, with rupees for one lot",
      "Velvet\n✅ Good" in t and "Icefield\n❌ Bad" in t and "Timberwolf\n➖ Not clear yet" in t and "Sphinx\n⏳ Too early to judge: 8 of 30 orders, 3 of 10 days" in t
      and "₹30. The backtest counts ₹50, so ₹20 better than planned" in t and "₹58. Our limit is ₹32, so ₹26 over it" in t and "₹764 more than the backtest" in t and "₹355 less than the backtest" in t)
check("TC-TRUST-0130", "slippage beside what is planned for it, never as worse than the backtest: under, over, just as planned, a better price",
      [TW.slippage(*a) for a in (("SNX_V1", 0.4), ("BB_V3", 3.0), ("SNX_V1", 2.0), ("VET_V1", 1.18), ("IC_V4", -0.04))] == [
          "₹10. The backtest counts ₹50, so ₹40 better than planned", "₹90. The backtest counts ₹60, so ₹30 worse than planned",
          "₹50. The backtest counts ₹50, so just as planned", "₹77. Our limit is ₹32, so ₹45 over it", "none, our price was ₹3 better. Our limit is ₹32"]
      and "backtest's" not in t)      # ── SLIP_WORDS_20261229 ──
t2 = TW.evening({**summ, "last_day": {"VET_V1": "2026-12-28", "SNX_V1": D}}, TJ._codename, "Dhivakar VPS")   # ── SLIP_SENDER_20261229 ──
check("TC-TRUST-0133", "whose trades and which days; a strategy that did not trade on the last day says when it did",
      t2.split("\n")[1] == "Real-money trades on: Dhivakar VPS" and "all these days together" in t2.split("\n")[2]
      and "Velvet\nNo trade on 29 Dec, the last one was on 28 Dec\n✅ Good" in t2 and t2.count("No trade on") == 1, t2)
check("TC-TRUST-0124", "Sphinx: the day is not compared yet, orders without a price are counted; Beacon LIVE without a trade is named",
      "Result of a day: not compared yet" in t and "No market price for 2 orders" in t and "Beacon\nTrades with real money; no finished trade" in t)
check("TC-TRUST-0124", "no word only the app's makers know, and nothing that points to an account",
      not re.search(r"lot-session|fills|early:|live − backtest|CRITICAL|VPS|VET_V1|SNX|unit|leg", t), t)
check("TC-TRUST-0124", "nothing to compare: it says so in one line", TW.evening({"window": {"to": D}}, TJ._codename).endswith("No real trades to compare yet."))

print("the channel")
from app.api import telegram_api as TA  # noqa: E402
sent, own, bell = [], [], []
chans = [{"enabled": True, "name": "", "chat_id": "-100222"}, {"enabled": True, "name": "Private", "chat_id": "555"}]
titles = {"-100222": "Market  makers", "555": "Market Makers"}
TA._bot_token = lambda: "T"
TA._channels = lambda: chans
TA.lookup_chat = lambda tok, cid: {"title": titles.get(cid)}
ok = [True]
TA.send_telegram_message = lambda tok, chat, text, **k: (sent.append((chat, text)), ok[0])[1]
TA._fanout = lambda kind, text, **k: own.append((kind, text))
import app.event_bus.inapp_events as IE  # noqa: E402
IE.record_alert = lambda *a, **k: bell.append(a)
TJ._notify("📊 Head <1>\nbody")
check("TC-TRUST-0125", "the report goes to the channel called Market Makers (its name in Telegram counts too), its first line bold, without the alert header",
      sent == [("-100222", "<b>📊 Head &lt;1&gt;</b>\nbody")] and own == [] and len(bell) == 1, (sent, own))
chans[0]["enabled"] = False
sent.clear()
TJ._notify("📊 Head\nbody")
check("TC-TRUST-0126", "channel off or not there: never another chat with that name, the user's own chat gets it with the reason",
      sent == [] and len(own) == 1 and own[0][0] == TA.NOTIF_PERSONAL_ALERTS and "not sent to Market Makers" in own[0][1], (sent, own))
chans[0]["enabled"], ok[0] = True, False
own.clear()
TJ._notify("📊 Head\nbody")
check("TC-TRUST-0126", "Telegram refuses it: the same", len(own) == 1 and "did not take it" in own[0][1], own)

print("the Slippage tab")
from app.slippage import slip_resolve as SR  # noqa: E402
check("TC-TRUST-0127", "the orders of Sphinx and the others kept in the paper table can be named there", any(x[0] == "paper_trades" for x in SR.TABLES))

print(f"\n{'FAILED: ' + ', '.join(FAILS) if FAILS else 'all passed'}")
sys.exit(1 if FAILS else 0)
